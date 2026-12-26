"""Regression checks for two run-edge paths (no real model needed).

A. Stop on a pending approval, then send a new message: the model must never
   receive AIMessage tool_calls without paired ToolMessages (OpenAI-compatible
   endpoints reject such sequences). deepagents' PatchToolCallsMiddleware is
   expected to patch the abandoned call before the next model call.

B. Parallel subagents: EventTranslator must attach inner tool blocks to the
   subagent card that actually spawned them (parent_ids based), even when the
   faster subagent finishes first.

C. Execute file attribution: parallel execute calls keep per-run_id snapshots
   (no overwrite / stolen diff), and a concurrent run of the same user
   suppresses attribution at the window edges or via a mid-window epoch bump.

Run: backend/.venv/bin/python backend/scripts/test_run_edges.py
"""

import asyncio
import sys
import tempfile
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.tools import tool
from langgraph.checkpoint.memory import MemorySaver
from langgraph.store.memory import InMemoryStore
from pydantic import Field

from deepagents import create_deep_agent

from app.agent.events import EXECUTE_TOOL, EventTranslator


class ScriptedModel(BaseChatModel):
    """Fake chat model: replies from a per-call script, records every input."""

    script: list[Any]  # list of AIMessage or callable(messages) -> AIMessage
    calls: list[list[BaseMessage]] = Field(default_factory=list)

    def __init__(self, script: list[Any]) -> None:
        super().__init__(script=script)

    @property
    def _llm_type(self) -> str:
        return "scripted-fake"

    def bind_tools(self, tools: Any, **kwargs: Any) -> "ScriptedModel":
        return self

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: Any = None,
        run_manager: Any = None,
        **kwargs: Any,
    ) -> ChatResult:
        self.calls.append(list(messages))
        step = self.script[min(len(self.calls) - 1, len(self.script) - 1)]
        message = step(messages) if callable(step) else step
        return ChatResult(generations=[ChatGeneration(message=message)])


def _tool_call(name: str, args: dict, call_id: str) -> dict:
    return {"name": name, "args": args, "id": call_id, "type": "tool_call"}


def _assert_valid_sequence(messages: list[BaseMessage]) -> None:
    answered = {m.tool_call_id for m in messages if isinstance(m, ToolMessage)}
    for m in messages:
        if isinstance(m, AIMessage):
            for tc in m.tool_calls or []:
                assert tc["id"] in answered, f"dangling tool_call {tc['name']} ({tc['id']})"


async def case_a_stop_on_approval_then_new_message() -> None:
    @tool
    def danger(command: str) -> str:
        """A sensitive command that requires approval."""
        return f"ran {command}"

    model = ScriptedModel([
        AIMessage(content="", tool_calls=[_tool_call("danger", {"command": "rm x"}, "call-1")]),
        AIMessage(content="done"),
    ])
    agent = create_deep_agent(
        model=model,
        tools=[danger],
        interrupt_on={"danger": True},
        checkpointer=MemorySaver(),
        store=InMemoryStore(),
    )
    config = {"configurable": {"thread_id": "case-a"}}

    async for _ in agent.astream_events(
        {"messages": [HumanMessage(content="first")]}, config, version="v2"
    ):
        pass
    state = await agent.aget_state(config)
    interrupts = list(state.interrupts) + [
        i for t in state.tasks for i in (t.interrupts or ())
    ]
    assert interrupts, "expected a pending approval interrupt"

    # The app's stop only finalizes DB records; the checkpoint keeps the
    # dangling tool_call. A brand-new message must still produce a valid history.
    result = await agent.ainvoke({"messages": [HumanMessage(content="second")]}, config)
    assert result["messages"][-1].content == "done"
    assert len(model.calls) >= 2, "second run never reached the model"
    _assert_valid_sequence(model.calls[-1])
    patched = [
        m for m in model.calls[-1]
        if isinstance(m, ToolMessage) and m.tool_call_id == "call-1"
    ]
    assert patched and patched[0].status == "error", "abandoned call not patched"
    print("A PASS: stop-on-approval -> new message keeps a valid tool_call sequence")


async def case_b_parallel_subagent_parentage() -> None:
    @tool
    async def echo(text: str) -> str:
        """Echo text after a delay (beta is faster, so it finishes first)."""
        await asyncio.sleep(0.3 if text == "alpha" else 0.05)
        return f"echo:{text}"

    def subagent_model(tag: str) -> ScriptedModel:
        return ScriptedModel([
            AIMessage(content="", tool_calls=[_tool_call("echo", {"text": tag}, f"echo-{tag}")]),
            AIMessage(content=f"{tag} finished"),
        ])

    main_model = ScriptedModel([
        AIMessage(content="", tool_calls=[
            _tool_call("task", {"description": "jobA", "subagent_type": "alpha"}, "task-a"),
            _tool_call("task", {"description": "jobB", "subagent_type": "beta"}, "task-b"),
        ]),
        AIMessage(content="all done"),
    ])
    agent = create_deep_agent(
        model=main_model,
        tools=[echo],
        subagents=[
            {
                "name": "alpha",
                "description": "slow worker",
                "system_prompt": "You are ALPHA. Call echo once, then answer.",
                "tools": [echo],
                "model": subagent_model("alpha"),
            },
            {
                "name": "beta",
                "description": "fast worker",
                "system_prompt": "You are BETA. Call echo once, then answer.",
                "tools": [echo],
                "model": subagent_model("beta"),
            },
        ],
        checkpointer=MemorySaver(),
        store=InMemoryStore(),
    )
    config = {"configurable": {"thread_id": "case-b"}}

    translator = EventTranslator()
    async for item in agent.astream_events(
        {"messages": [HumanMessage(content="run both")]},
        config,
        version="v2",
        subgraphs=True,
    ):
        namespace, event = item if isinstance(item, tuple) else ((), item)
        translator.translate(event, namespace)

    cards = {b["name"]: b for b in translator.blocks if b["type"] == "subagent"}
    assert set(cards) == {"alpha", "beta"}, f"missing subagent cards: {cards.keys()}"
    echoes = [
        b for b in translator.blocks
        if b["type"] == "tool" and b["name"] == "echo"
    ]
    assert len(echoes) == 2, f"expected 2 echo blocks, got {len(echoes)}"
    for block in echoes:
        tag = block["args"]["text"]
        parent = block.get("parent_block_id")
        assert parent == cards[tag]["id"], (
            f"echo({tag}) attached to {parent}, expected {cards[tag]['id']}"
        )
    assert all(b["status"] == "ok" for b in echoes)
    print("B PASS: parallel subagent children attach to the correct parent cards")


async def case_c_execute_file_attribution() -> None:
    gate = {"epoch": 0, "others": False}

    def activity() -> tuple[int, bool]:
        return gate["epoch"], gate["others"]

    def start_ev(rid: str) -> dict:
        return {
            "event": "on_tool_start", "name": EXECUTE_TOOL, "run_id": rid,
            # Distinct commands: identical args would reuse one card (the
            # translator's resumed-reexecution dedupe), hiding the parallelism.
            "data": {"input": {"command": f"true #{rid}"}},
        }

    def end_ev(rid: str) -> dict:
        return {
            "event": "on_tool_end", "name": EXECUTE_TOOL, "run_id": rid,
            "data": {"output": "ok"},
        }

    def tool_block(rid: str) -> dict:
        return next(
            b for b in translator.blocks
            if b["type"] == "tool" and b["tool_call_id"] == rid
        )

    with tempfile.TemporaryDirectory() as tmp:
        ws = Path(tmp)
        translator = EventTranslator(workspace=ws, activity=activity)

        # C1: interleaved executes each keep their own diff -- the second
        # start must not overwrite the first's before-snapshot, and the first
        # end must not consume the second's files. Overlapping windows share
        # the files written inside both (same message; the summary dedupes).
        await translator.atranslate(start_ev("x1"))
        (ws / "a.txt").write_text("a")
        await translator.atranslate(start_ev("x2"))
        (ws / "b.txt").write_text("b")
        await translator.atranslate(end_ev("x1"))
        (ws / "c.txt").write_text("c")
        await translator.atranslate(end_ev("x2"))
        f1 = {f["path"] for f in tool_block("x1").get("files", [])}
        f2 = {f["path"] for f in tool_block("x2").get("files", [])}
        assert f1 == {"a.txt", "b.txt"}, f"x1 files wrong: {f1}"
        assert f2 == {"b.txt", "c.txt"}, f"x2 files wrong: {f2}"

        # C2: another run active at the window start -> no files reported.
        gate["others"] = True
        await translator.atranslate(start_ev("s1"))
        (ws / "leak-start.txt").write_text("x")
        await translator.atranslate(end_ev("s1"))
        assert "files" not in tool_block("s1")
        gate["others"] = False

        # C3: another run active only at the window end -> suppressed too.
        await translator.atranslate(start_ev("s2"))
        (ws / "leak-end.txt").write_text("x")
        gate["others"] = True
        await translator.atranslate(end_ev("s2"))
        assert "files" not in tool_block("s2")
        gate["others"] = False

        # C4: a run starts AND ends inside the window (edges both clean):
        # the epoch bump must still suppress.
        await translator.atranslate(start_ev("s3"))
        gate["epoch"] += 1
        (ws / "leak-mid.txt").write_text("x")
        await translator.atranslate(end_ev("s3"))
        assert "files" not in tool_block("s3")

        # C5: write_file attribution comes from args, never suppressed.
        gate["others"] = True
        await translator.atranslate({
            "event": "on_tool_start", "name": "write_file", "run_id": "w1",
            "data": {"input": {"file_path": "/workspace/note.txt", "content": "hi"}},
        })
        await translator.atranslate({
            "event": "on_tool_end", "name": "write_file", "run_id": "w1",
            "data": {"output": "ok"},
        })
        wf = tool_block("w1").get("files", [])
        assert [f["path"] for f in wf] == ["note.txt"], f"write_file files: {wf}"

        # C6: a stopped run drops in-flight snapshot bookkeeping.
        await translator.atranslate(start_ev("s4"))
        translator.mark_unfinished("stopped")
        assert not translator._execute_before and not translator._execute_suppressed
    print("C PASS: execute attribution is per-run_id and suppressed under concurrency")


async def main() -> None:
    await case_a_stop_on_approval_then_new_message()
    await case_b_parallel_subagent_parentage()
    await case_c_execute_file_attribution()
    print("ALL PASS")


if __name__ == "__main__":
    asyncio.run(main())