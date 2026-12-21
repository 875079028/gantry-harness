"""Translate LangGraph astream_events (v2) into the frontend SSE protocol.

The translator also accumulates the ordered ``blocks`` representation of the
assistant message, so history replay renders exactly like live streaming.
"""

import time
from typing import Any

from app.core.config import settings

PLAN_TOOL = "write_todos"
SUBAGENT_TOOL = "task"


class EventTranslator:
    def __init__(self, blocks: list[dict] | None = None) -> None:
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
        self._task_stack: list[dict] = []
        # Rehydrate in-flight cards so a resumed run can close them again.
        for block in self.blocks:
            if block["type"] in ("tool", "subagent") and block.get("status") == "running":
                run_id = block.get("tool_call_id")
                if run_id:
                    self._tool_blocks[run_id] = block
                if block["type"] == "subagent":
                    self._task_stack.append(block)

    # ---------- block helpers ----------

    def _new_block(self, block_type: str, **fields: Any) -> dict:
        block = {"id": f"b{len(self.blocks) + 1}", "type": block_type, **fields}
        if self._task_stack:
            block["parent_block_id"] = self._task_stack[-1]["id"]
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

    def mark_unfinished(self, status: str = "stopped") -> None:
        for block in self.blocks:
            if block["type"] in ("tool", "subagent") and block.get("status") == "running":
                block["status"] = status
            elif block["type"] == "plan":
                # A stopped run must not leave an in-progress todo spinning in
                # the persisted history: demote it back to pending.
                for todo in block.get("todos") or []:
                    if todo.get("status") == "in_progress":
                        todo["status"] = "pending"

    # ---------- stream translation ----------

    def translate(
        self, event: dict, namespace: tuple = ()
    ) -> list[tuple[str, dict]]:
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
        if not pieces:
            # Fallback for providers without content_blocks support.
            reasoning = (getattr(chunk, "additional_kwargs", {}) or {}).get(
                "reasoning_content"
            )
            if reasoning:
                pieces.append(("reasoning", reasoning))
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
                self._task_stack.append(block)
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
        if name == SUBAGENT_TOOL and self._task_stack:
            self._task_stack.pop()

        output = event.get("data", {}).get("output")
        result = getattr(output, "content", output)
        result_text = result if isinstance(result, str) else str(result)
        status = "error" if getattr(output, "status", None) == "error" else "ok"
        started = self._tool_started.pop(tool_run_id, None)
        duration_ms = int((time.perf_counter() - started) * 1000) if started else 0

        preview = result_text[: settings.tool_result_preview_chars]
        block.update(
            status=status,
            result=preview,
            result_truncated=len(result_text) > len(preview),
            duration_ms=duration_ms,
        )
        return [
            (
                "tool_call_end",
                {
                    "block_id": block["id"],
                    "status": status,
                    "result_summary": preview,
                    "duration_ms": duration_ms,
                },
            )
        ]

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
        self._close_streams()
        # Upsert by interrupt_id: an interrupt still pending after a partial
        # resume must not append a duplicate block to the persisted history.
        block = next(
            (
                b
                for b in self.blocks
                if b["type"] == "interrupt" and b.get("interrupt_id") == interrupt_id
            ),
            None,
        )
        if block is None:
            self._new_block("interrupt", **payload, resolved=False, decision=None)
        else:
            block.update(payload, resolved=False, decision=None)
            block.pop("answer", None)
        return payload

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