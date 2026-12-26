"""Translate LangGraph astream_events (v2) into the frontend SSE protocol.

The translator also accumulates the ordered ``blocks`` representation of the
assistant message, so history replay renders exactly like live streaming.
"""

import asyncio
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from app.agent.snapshot import diff_snapshot, snapshot_workspace
from app.core.config import settings

PLAN_TOOL = "write_todos"
SUBAGENT_TOOL = "task"
EXECUTE_TOOL = "execute"
# File tools whose file_path argument names the file they produce.
WRITE_TOOLS = ("write_file", "edit_file")


def _file_ref(virtual_path: str) -> dict | None:
    """Virtual agent path (/workspace/out/a.png) -> file space reference."""
    for root in ("workspace", "uploads"):
        prefix = f"/{root}/"
        if virtual_path.startswith(prefix):
            rel = virtual_path[len(prefix):].strip("/")
            if rel and ".." not in rel.split("/"):
                return {"root": root, "path": rel, "name": rel.rsplit("/", 1)[-1]}
    return None


class EventTranslator:
    def __init__(
        self,
        blocks: list[dict] | None = None,
        workspace: Path | None = None,
        activity: Callable[[], tuple[int, bool]] | None = None,
    ) -> None:
        self.blocks: list[dict] = list(blocks or [])
        self.usage: dict[str, int] = {
            "input_tokens": 0,
            "output_tokens": 0,
            "total_tokens": 0,
        }
        self.finish_reason: str | None = None
        self._text_block: dict | None = None
        self._reasoning_block: dict | None = None
        self._tool_blocks: dict[str, dict] = {}
        self._tool_started: dict[str, float] = {}
        # Workspace for execute snapshots; None disables file tracking.
        self._workspace = workspace
        # (start epoch, other run of this user active) probe; None disables
        # the cross-conversation suppression below.
        self._activity = activity
        # Per tool run_id: parallel execute calls (incl. subagents) each keep
        # their own before-snapshot / diff so they never overwrite or consume
        # each other's results.
        self._execute_before: dict[str, dict] = {}
        self._execute_epoch: dict[str, int] = {}
        self._execute_changes: dict[str, list[dict]] = {}
        self._execute_suppressed: set[str] = set()
        # Subagent card that new blocks belong to, resolved per event from
        # its parent_ids chain (correct even for parallel subagents).
        self._current_parent: dict | None = None
        # Rehydrate in-flight cards so a resumed run can close them again.
        for block in self.blocks:
            if block["type"] in ("tool", "subagent") and block.get("status") == "running":
                run_id = block.get("tool_call_id")
                if run_id:
                    self._tool_blocks[run_id] = block

    # ---------- block helpers ----------

    def _new_block(self, block_type: str, **fields: Any) -> dict:
        block = {"id": f"b{len(self.blocks) + 1}", "type": block_type, **fields}
        if self._current_parent is not None:
            block["parent_block_id"] = self._current_parent["id"]
        self.blocks.append(block)
        return block

    def _close_streams(self) -> None:
        self._text_block = None
        self._reasoning_block = None

    def content_text(self) -> str:
        return "\n\n".join(
            b["text"] for b in self.blocks if b["type"] == "text" and b.get("text")
        )

    def empty_reply_notice(self) -> str | None:
        """Friendly hint when a run ends normally without any reply text
        (typically a provider-side content safety filter returning nothing)."""
        if self.content_text().strip():
            return None
        if self.finish_reason in ("content_filter", "sensitive"):
            return "回答内容被模型的内容安全审查拦截，未能生成回复。请调整提问方式或换个话题后重试。"
        if self.finish_reason == "length":
            return "模型输出达到长度上限，未生成有效内容。请重试或在模型设置中调大输出长度。"
        return "模型未返回任何内容，可能触发了内容安全过滤或服务临时异常。请稍后重试或换个问法。"

    def add_notice(self, text: str) -> dict:
        return self._new_block("notice", text=text)

    def mark_unfinished(
        self, status: str = "stopped", *, expire_interrupts: bool = False
    ) -> None:
        # In-flight execute snapshots die with the run: drop their bookkeeping.
        self._execute_before.clear()
        self._execute_epoch.clear()
        self._execute_changes.clear()
        self._execute_suppressed.clear()
        for block in self.blocks:
            if block["type"] in ("tool", "subagent") and block.get("status") == "running":
                block["status"] = status
            elif block["type"] == "plan":
                # A stopped run must not leave an in-progress todo spinning in
                # the persisted history: demote it back to pending.
                for todo in block.get("todos") or []:
                    if todo.get("status") == "in_progress":
                        todo["status"] = "pending"
            elif (
                expire_interrupts
                and block["type"] == "interrupt"
                and not block.get("resolved")
            ):
                # Pending approvals die with the process: invalidate the card
                # so the frontend hides its action buttons.
                block["resolved"] = True
                block["decision"] = "expired"

    # ---------- stream translation ----------

    async def atranslate(self, event: dict, namespace: tuple = ()) -> list[tuple[str, dict]]:
        """translate() plus the off-loop work it needs: workspace snapshots
        around ``execute`` run in a thread so a large tree never blocks the
        event loop serving SSE."""
        if self._workspace is not None and event.get("name") == EXECUTE_TOOL:
            kind = event.get("event")
            rid = event.get("run_id", "")
            if kind == "on_tool_start":
                await self._execute_start(rid)
            elif kind == "on_tool_end":
                await self._execute_end(rid)
        return self.translate(event, namespace)

    async def _execute_start(self, rid: str) -> None:
        # Another active run of the same user may write into this snapshot
        # window: report nothing rather than misattribute its files.
        if self._activity is not None:
            epoch, others = self._activity()
            if others:
                self._execute_suppressed.add(rid)
                return
            self._execute_epoch[rid] = epoch
        self._execute_before[rid] = await asyncio.to_thread(
            snapshot_workspace, self._workspace
        )

    async def _execute_end(self, rid: str) -> None:
        if rid in self._execute_suppressed:
            self._execute_suppressed.discard(rid)
            return
        before = self._execute_before.pop(rid, None)
        if before is None:
            return
        epoch = self._execute_epoch.pop(rid, None)
        after = await asyncio.to_thread(snapshot_workspace, self._workspace)
        if self._activity is not None:
            epoch_now, others = self._activity()
            # A run active now, or one that started (even if it already ended)
            # during the window, could have written files we'd misattribute.
            if others or (epoch is not None and epoch_now != epoch):
                return
        self._execute_changes[rid] = diff_snapshot(before, after)

    def _parent_for(self, event: dict) -> dict | None:
        """Nearest subagent ancestor of this event's run, via parent_ids.

        parent_ids is root-first / immediate-parent-last; walking it backwards
        finds the innermost subagent card, so blocks land under the right card
        even when several task calls run in parallel or nest.
        """
        for run_id in reversed(event.get("parent_ids") or []):
            block = self._tool_blocks.get(run_id)
            if block is not None and block["type"] == "subagent":
                return block
        return None

    def translate(
        self, event: dict, namespace: tuple = ()
    ) -> list[tuple[str, dict]]:
        self._current_parent = self._parent_for(event)
        kind = event.get("event")
        if kind == "on_chat_model_stream":
            if namespace:
                return []  # subagent model output is surfaced via its tool card
            return self._on_model_stream(event["data"].get("chunk"))
        if kind == "on_chat_model_end":
            self._collect_usage(event["data"].get("output"))
            return []
        if kind == "on_tool_start":
            return self._on_tool_start(event)
        if kind == "on_tool_end":
            return self._on_tool_end(event)
        return []

    def _on_model_stream(self, chunk: Any) -> list[tuple[str, dict]]:
        if chunk is None:
            return []
        reason = (getattr(chunk, "response_metadata", {}) or {}).get("finish_reason")
        if reason:
            self.finish_reason = reason
        out: list[tuple[str, dict]] = []
        pieces: list[tuple[str, str]] = []  # (block_type, text)

        content_blocks = getattr(chunk, "content_blocks", None) or []
        for block in content_blocks:
            btype = block.get("type")
            if btype == "reasoning":
                text = block.get("reasoning") or block.get("text") or ""
                if text:
                    pieces.append(("reasoning", text))
            elif btype == "text":
                text = block.get("text") or ""
                if text:
                    pieces.append(("text", text))
        if not any(t == "reasoning" for t, _ in pieces):
            # OpenAI-compatible providers (GLM / DashScope / Ark / vLLM) stream
            # thinking as delta.reasoning_content, which ChatOpenAICompat keeps
            # in additional_kwargs; content_blocks never surfaces it, so pick
            # it up even when the same chunk also carries text.
            reasoning = (getattr(chunk, "additional_kwargs", {}) or {}).get(
                "reasoning_content"
            )
            if reasoning:
                pieces.insert(0, ("reasoning", reasoning))
        if not any(t == "text" for t, _ in pieces):
            # Fallback for providers without content_blocks support.
            content = getattr(chunk, "content", "")
            if isinstance(content, str) and content:
                pieces.append(("text", content))

        for block_type, text in pieces:
            if block_type == "reasoning":
                if self._reasoning_block is None:
                    self._reasoning_block = self._new_block("reasoning", text="")
                self._reasoning_block["text"] += text
                out.append(
                    ("reasoning_delta", {"block_id": self._reasoning_block["id"], "text": text})
                )
            else:
                if self._text_block is None:
                    self._text_block = self._new_block("text", text="")
                self._text_block["text"] += text
                out.append(
                    ("content_delta", {"block_id": self._text_block["id"], "text": text})
                )
        return out

    def _collect_usage(self, output: Any) -> None:
        usage = getattr(output, "usage_metadata", None)
        if usage:
            for key in self.usage:
                self.usage[key] += usage.get(key, 0) or 0
        reason = (getattr(output, "response_metadata", {}) or {}).get("finish_reason")
        if reason:
            self.finish_reason = reason

    def _on_tool_start(self, event: dict) -> list[tuple[str, dict]]:
        name = event.get("name", "")
        tool_run_id = event.get("run_id", "")
        args = event.get("data", {}).get("input") or {}
        if not isinstance(args, dict):
            args = {"input": args}
        self._close_streams()
        self._tool_started[tool_run_id] = time.perf_counter()

        if name == PLAN_TOOL:
            todos = args.get("todos", [])
            block = next(
                (b for b in reversed(self.blocks) if b["type"] == "plan"), None
            )
            if block is None:
                block = self._new_block("plan", todos=[])
            block["todos"] = todos
            return [("plan_update", {"block_id": block["id"], "todos": todos})]

        if name == SUBAGENT_TOOL:
            sub_name = args.get("subagent_type") or "subagent"
            description = args.get("description", "")
            block = next(
                (
                    b
                    for b in reversed(self.blocks)
                    if b["type"] == "subagent"
                    and b.get("status") == "running"
                    and b.get("name") == sub_name
                    and b.get("description") == description
                ),
                None,
            )
            if block is None:
                block = self._new_block(
                    "subagent",
                    tool_call_id=tool_run_id,
                    name=sub_name,
                    description=description,
                    status="running",
                )
            else:
                block["tool_call_id"] = tool_run_id
            self._tool_blocks[tool_run_id] = block
            return [
                (
                    "subagent_start",
                    {
                        "block_id": block["id"],
                        "name": block["name"],
                        "description": block["description"],
                    },
                )
            ]

        block = next(
            (
                b
                for b in reversed(self.blocks)
                if b["type"] == "tool"
                and b.get("status") == "running"
                and b.get("name") == name
                and b.get("args") == args
            ),
            None,
        )
        if block is None:
            block = self._new_block(
                "tool",
                tool_call_id=tool_run_id,
                name=name,
                kind="tool",
                args=args,
                status="running",
            )
        else:
            # Resumed re-execution of the same call: reuse its card.
            block["tool_call_id"] = tool_run_id
        self._tool_blocks[tool_run_id] = block
        return [
            (
                "tool_call_start",
                {
                    "block_id": block["id"],
                    "tool_call_id": tool_run_id,
                    "name": name,
                    "kind": "tool",
                    "args": args,
                },
            )
        ]

    def _on_tool_end(self, event: dict) -> list[tuple[str, dict]]:
        name = event.get("name", "")
        tool_run_id = event.get("run_id", "")
        if name == PLAN_TOOL:
            return []
        block = self._tool_blocks.pop(tool_run_id, None)
        if block is None:
            return []

        output = event.get("data", {}).get("output")
        result = getattr(output, "content", output)
        result_text = result if isinstance(result, str) else str(result)
        status = "error" if getattr(output, "status", None) == "error" else "ok"
        started = self._tool_started.pop(tool_run_id, None)
        duration_ms = int((time.perf_counter() - started) * 1000) if started else 0

        preview = result_text[: settings.tool_result_preview_chars]
        # Files this call produced: write/edit tools name the file directly;
        # execute reports what the command created or changed in the workspace
        # (kept even on error: a failed command may still have written output).
        files: list[dict] = []
        if name in WRITE_TOOLS and status == "ok":
            ref = _file_ref(str((block.get("args") or {}).get("file_path") or ""))
            if ref:
                files = [ref]
        elif name == EXECUTE_TOOL:
            files = self._execute_changes.pop(tool_run_id, [])
        block.update(
            status=status,
            result=preview,
            result_truncated=len(result_text) > len(preview),
            duration_ms=duration_ms,
        )
        if files:
            block["files"] = files
        payload = {
            "block_id": block["id"],
            "status": status,
            "result_summary": preview,
            "duration_ms": duration_ms,
        }
        if files:
            payload["files"] = files
        return [("tool_call_end", payload)]

    # ---------- interrupts ----------

    def add_interrupt(self, interrupt_id: str, value: Any) -> dict:
        """Normalize an interrupt value into the frontend payload + a block."""
        if isinstance(value, dict) and value.get("kind") == "user_input":
            payload = {
                "interrupt_id": interrupt_id,
                "kind": "user_input",
                "prompt": value.get("prompt", ""),
                "questions": value.get("questions") or [],
            }
        else:
            per_call = False
            if isinstance(value, dict) and value.get("type") == "tool_approval":
                # langchain HITL per_call mode: one ToolApprovalRequest per interrupt.
                requests = [value]
                per_call = True
            elif isinstance(value, dict) and "action_requests" in value:
                # langchain HITL batched mode: HITLRequest.
                requests = value["action_requests"]
            else:
                requests = value if isinstance(value, list) else [value]
            payload = {
                "interrupt_id": interrupt_id,
                "kind": "tool_approval",
                "requests": [self._normalize_approval(r) for r in requests],
            }
            if per_call:
                payload["per_call"] = True
        self._upsert_interrupt_block(payload)
        return payload

    def add_recursion_limit(self, interrupt_id: str, limit: int) -> dict:
        """Step budget exhausted: surfaced as a continue / cancel card instead
        of a run error. ``tool_calls`` counts every tool card so far (nested
        subagent calls included) for the card's summary."""
        payload = {
            "interrupt_id": interrupt_id,
            "kind": "recursion_limit",
            "limit": limit,
            "tool_calls": sum(1 for b in self.blocks if b["type"] == "tool"),
        }
        self._upsert_interrupt_block(payload)
        return payload

    def _upsert_interrupt_block(self, payload: dict) -> None:
        self._close_streams()
        # Upsert by interrupt_id: an interrupt still pending after a partial
        # resume must not append a duplicate block to the persisted history.
        block = next(
            (
                b
                for b in self.blocks
                if b["type"] == "interrupt"
                and b.get("interrupt_id") == payload["interrupt_id"]
            ),
            None,
        )
        if block is None:
            self._new_block("interrupt", **payload, resolved=False, decision=None)
        else:
            block.update(payload, resolved=False, decision=None)
            block.pop("answer", None)

    @staticmethod
    def _normalize_approval(request: Any) -> dict:
        if not isinstance(request, dict):
            return {"tool_name": str(request), "args": {}}
        tool_call = request.get("tool_call") or request.get("action_request") or request
        return {
            "tool_name": tool_call.get("name") or request.get("tool_name") or "",
            "args": tool_call.get("args") or request.get("args") or {},
            "description": request.get("description", ""),
        }

    def resolve_interrupt(
        self, interrupt_id: str, decision: str, detail: str | None = None
    ) -> None:
        for block in self.blocks:
            if block["type"] == "interrupt" and block.get("interrupt_id") == interrupt_id:
                block["resolved"] = True
                block["decision"] = decision
                if detail:
                    block["answer"] = detail

    # ---------- replay ----------

    def replay_events(self) -> list[tuple[str, dict]]:
        """Events that rebuild the current blocks on the frontend.

        Used when a run is resumed without its original live buffer (a legacy
        step-limit error): seeding the new handle with these makes an SSE
        (re)attach replay the whole message, not just the continued segment.
        """
        out: list[tuple[str, dict]] = []
        for b in self.blocks:
            kind = b["type"]
            if kind in ("reasoning", "text"):
                if b.get("text"):
                    out.append(
                        (
                            "reasoning_delta" if kind == "reasoning" else "content_delta",
                            {"block_id": b["id"], "text": b["text"]},
                        )
                    )
            elif kind == "notice":
                out.append(("notice", {"block_id": b["id"], "text": b["text"]}))
            elif kind == "tool":
                out.append(
                    (
                        "tool_call_start",
                        {
                            "block_id": b["id"],
                            "tool_call_id": b.get("tool_call_id", ""),
                            "name": b["name"],
                            "kind": b.get("kind", "tool"),
                            "args": b.get("args") or {},
                        },
                    )
                )
                if b.get("status") != "running":
                    out.append(self._end_event(b))
            elif kind == "subagent":
                out.append(
                    (
                        "subagent_start",
                        {
                            "block_id": b["id"],
                            "name": b["name"],
                            "description": b.get("description", ""),
                        },
                    )
                )
                if b.get("status") != "running":
                    out.append(self._end_event(b))
            elif kind == "plan":
                out.append(
                    ("plan_update", {"block_id": b["id"], "todos": b.get("todos") or []})
                )
            elif kind == "interrupt":
                # Card fields only; resolution state travels as its own event.
                payload = {
                    k: v
                    for k, v in b.items()
                    if k not in ("id", "type", "parent_block_id", "resolved", "decision", "answer")
                }
                out.append(("interrupt", payload))
                if b.get("resolved"):
                    out.append(
                        (
                            "interrupt_resolved",
                            {
                                "interrupt_id": b["interrupt_id"],
                                "decision": b.get("decision"),
                                "answer": b.get("answer"),
                            },
                        )
                    )
        return out

    @staticmethod
    def _end_event(b: dict) -> tuple[str, dict]:
        # tool cards and subagent cards share the same closing event.
        payload = {
            "block_id": b["id"],
            "status": b.get("status", "ok"),
            "result_summary": b.get("result", ""),
            "duration_ms": b.get("duration_ms", 0),
        }
        if b.get("files"):
            payload["files"] = b["files"]
        return ("tool_call_end", payload)