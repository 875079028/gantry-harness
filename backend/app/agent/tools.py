"""Custom agent tools."""

from datetime import timezone
from typing import Literal

from langchain_core.tools import tool
from langgraph.types import interrupt
from sqlalchemy import func, select

from app.core.exceptions import DomainError
from app.db import SessionLocal
from app.models import ScheduledTask
from app.services.knowledge import search as knowledge_search
from app.services.scheduling import is_too_frequent, is_valid_cron, next_run

MAX_TASKS_PER_USER = 20


@tool
def ask_user(questions: list[str]) -> str:
    """当缺少关键信息、需要用户在多个方案中做选择、或需要用户确认时，
    调用此工具向用户提问。questions 是问题列表，每个元素为一个独立完整的问题，
    前端会为每个问题单独显示输入框；只有一个问题时也传长度为 1 的列表。
    工具返回值是用户的回答（多个问题时按题号编号对应）。
    不要用它询问可以自行合理推断的细节。"""
    items = [q.strip() for q in questions if q and q.strip()] or ["请补充必要信息"]
    prompt = (
        "\n".join(f"{i + 1}. {q}" for i, q in enumerate(items))
        if len(items) > 1
        else items[0]
    )
    return interrupt({"kind": "user_input", "prompt": prompt, "questions": items})


def _local_time(dt) -> str:
    return dt.replace(tzinfo=timezone.utc).astimezone().strftime("%Y-%m-%d %H:%M")


def _task_line(task: ScheduledTask) -> str:
    state = "运行中" if task.enabled else "已暂停"
    rule = task.schedule_text or task.cron
    nxt = f"，下次执行 {_local_time(task.next_run_at)}" if task.next_run_at else ""
    once = "，一次性" if task.run_once else ""
    return f"#{task.id}「{task.name}」{state}，规则 {rule}{once}{nxt}"


def make_schedule_tool(user_id: int, conversation_id: int):
    """Build the schedule tool bound to one (user, conversation) pair.

    Tasks fire as backend-triggered chats in the creating conversation, so
    the tool must never touch another user's or conversation's rows.
    """

    @tool
    async def manage_scheduled_task(
        action: Literal["create", "list", "update", "delete"],
        task_id: int | None = None,
        name: str | None = None,
        prompt: str | None = None,
        cron: str | None = None,
        schedule_text: str | None = None,
        run_once: bool = False,
        enabled: bool | None = None,
    ) -> str:
        """管理当前会话的定时任务。到点后系统会在本会话自动发送任务提示词并执行，结果留在聊天记录中。
        action 取值：
        - create：创建任务，必填 name、prompt、cron（5 段 cron 表达式，服务器本地时区，
          如 "0 9 * * *" 表示每天 09:00）；可选 schedule_text（人类可读规则，如"每天 09:00"）、
          run_once（true 表示执行一次后自动暂停）。prompt 是到点自动执行的完整指令，要自包含。
        - list：列出当前会话的全部任务。
        - update：按 task_id 修改，可改 name / prompt / cron / enabled（false 暂停，true 恢复）。
        - delete：按 task_id 删除任务（不影响会话本身）。"""
        async with SessionLocal() as db:
            if action == "create":
                if not (name and prompt and cron):
                    return "创建失败：create 需要同时提供 name、prompt、cron"
                if not is_valid_cron(cron):
                    return f"创建失败：cron 表达式 {cron!r} 无效，需为 5 段（分 时 日 月 周）"
                if is_too_frequent(cron):
                    return "创建失败：调度频率过高，最小间隔 1 小时，秒级/分钟级任务被禁止"
                count = await db.scalar(
                    select(func.count())
                    .select_from(ScheduledTask)
                    .where(ScheduledTask.user_id == user_id)
                )
                if (count or 0) >= MAX_TASKS_PER_USER:
                    return f"创建失败：任务数已达上限 {MAX_TASKS_PER_USER}，请先删除不用的任务"
                task = ScheduledTask(
                    user_id=user_id,
                    conversation_id=conversation_id,
                    name=name.strip()[:64],
                    prompt=prompt,
                    cron=cron,
                    schedule_text=(schedule_text or "").strip()[:64],
                    run_once=run_once,
                    next_run_at=next_run(cron),
                )
                db.add(task)
                await db.commit()
                return f"已创建定时任务 {_task_line(task)}"

            if action == "list":
                tasks = (
                    await db.scalars(
                        select(ScheduledTask)
                        .where(
                            ScheduledTask.user_id == user_id,
                            ScheduledTask.conversation_id == conversation_id,
                        )
                        .order_by(ScheduledTask.id)
                    )
                ).all()
                if not tasks:
                    return "当前会话还没有定时任务"
                return "当前会话的定时任务：\n" + "\n".join(_task_line(t) for t in tasks)

            # update / delete both need an owned task first.
            task = await db.get(ScheduledTask, task_id) if task_id else None
            if (
                task is None
                or task.user_id != user_id
                or task.conversation_id != conversation_id
            ):
                return f"任务 #{task_id} 不存在或不属于当前会话，可先用 list 查看"

            if action == "delete":
                name = task.name
                await db.delete(task)
                await db.commit()
                return f"已删除定时任务 #{task_id}「{name}」"

            # action == "update"
            if name is not None:
                task.name = name.strip()[:64] or task.name
            if prompt is not None:
                task.prompt = prompt or task.prompt
            if schedule_text is not None:
                task.schedule_text = schedule_text.strip()[:64]
            if cron is not None and cron != task.cron:
                if not is_valid_cron(cron):
                    return f"修改失败：cron 表达式 {cron!r} 无效，需为 5 段（分 时 日 月 周）"
                if is_too_frequent(cron):
                    return "修改失败：调度频率过高，最小间隔 1 小时，秒级/分钟级任务被禁止"
                task.cron = cron
                if schedule_text is None:
                    task.schedule_text = ""  # stale description; card falls back to cron
            if enabled is not None:
                task.enabled = enabled
            task.next_run_at = next_run(task.cron) if task.enabled else None
            await db.commit()
            return f"已更新定时任务 {_task_line(task)}"

    return manage_scheduled_task


def make_knowledge_tool(user_id: int):
    """Bind knowledge retrieval to one user.

    Bases are file-backed and read live at call time, so uploading documents
    never requires an agent rebuild; only base create/rename/delete bumps
    the factory cache (the prompt lists base names).
    """

    @tool
    async def search_knowledge(query: str, knowledge_base: str = "") -> str:
        """检索当前用户的私有知识库，返回最相关的文档片段及来源。
        当回答可能依赖用户的私有资料（产品文档、规章制度、技术文档等）时先调用此工具；
        query 用完整问题或关键词，knowledge_base 可选填知识库名称（缺省检索全部库）。
        回答时基于返回片段并注明来源文档名；结果不相关时可换措辞再检索一次。
        片段可能附带「关联关系」（实体间的三元组），标注（图谱扩展）的片段来自知识图谱的
        关联扩展；回答实体间关系、多跳类问题时可结合这些关系作答。"""
        async with SessionLocal() as db:
            try:
                hits, notes = await knowledge_search(
                    db, user_id, query, kb_name=knowledge_base.strip() or None
                )
            except DomainError as exc:
                return str(exc)
        lines = list(notes)
        if hits:
            lines.append(f"检索到 {len(hits)} 个相关片段（按相关度降序）：")
            for i, hit in enumerate(hits, 1):
                tag = "（图谱扩展）" if hit.get("via") == "graph" else ""
                lines.append(
                    f"\n[{i}] 知识库「{hit['base']}」· 文档「{hit['document']}」"
                    f"· 相关度 {hit['score']}{tag}\n{hit['text']}"
                )
                if hit.get("relations"):
                    lines.append("关联关系：" + "；".join(hit["relations"]))
        elif not notes:
            lines.append("未检索到相关内容，可换措辞重试或如实告知用户知识库中无此信息")
        return "\n".join(lines)

    return search_knowledge