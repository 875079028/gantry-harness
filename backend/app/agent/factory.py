"""Build and cache deep agents per (user, conversation, model config).

User isolation is injected here:
- thread_id (set by the chat service) = "{user_id}:{conversation_id}"
- /memories/ routes to a per-user namespace in the SQLite store
- /workspace/ and /uploads/ route to per-user directories on disk
Global capabilities (admin-managed):
- /skills/ routes to the enabled-skills view; skills=["/skills/"] loads them
- enabled MCP servers contribute tools via langchain-mcp-adapters
"""

from collections import OrderedDict
from typing import Any

from deepagents import FilesystemPermission, create_deep_agent
from deepagents.backends import (
    CompositeBackend,
    FilesystemBackend,
    LocalShellBackend,
    StoreBackend,
)
from deepagents.middleware.summarization import create_summarization_tool_middleware
from langchain.agents.middleware import TodoListMiddleware
from langchain_openai import ChatOpenAI

from app.agent.tools import ask_user
from app.core.config import settings
from app.core.crypto import decrypt_secret
from app.models import McpServer, ModelConfig
from app.services.mcp import load_enabled_tools
from app.services.skills import enabled_view_dir

SYSTEM_PROMPT = """你是 Gantry 平台上的智能助手，能够规划任务、调用工具、读写工作区文件并回答用户问题。

行为准则：
- 使用与用户相同的语言回答，回答简洁、准确。
- 复杂任务先用 write_todos 制定计划，执行过程中及时更新任务状态。
- 缺少关键信息或需要用户决策时，调用 ask_user 工具提问，不要自行假设。
- 值得长期记住的用户偏好或重要结论，写入 /memories/AGENTS.md（跨会话记忆，写入需用户审批）。
- 工作文件一律放在 /workspace/ 目录下，在其中读写文件无需审批。
- 用户上传的原始文件在 /uploads/ 目录（只读），可用 read_file 回读；图片与文档内容已随消息提供，无需重复读取。
- /skills/ 是只读技能目录，不要尝试修改其中的文件。
- 删除文件（delete）与执行 shell 命令（execute）需要用户审批。
- execute 工具在真实 shell 中执行命令，工作目录就是用户工作区的真实磁盘目录。
  注意：/workspace/、/uploads/ 等虚拟路径在 shell 命令中不存在，shell 里一律使用相对路径
  （如 ls、cat note.txt）；文件读写工具则继续使用虚拟路径。"""

# Path-level write rules, first match wins; unmatched paths are allowed and
# served by the default backend rooted at the user's workspace. Every rule
# must stay inside a CompositeBackend route prefix: with a shell-capable
# default backend, deepagents rejects rules that span the default namespace.
PERMISSIONS = [
    FilesystemPermission(
        operations=["write"], paths=["/uploads/**", "/skills/**"], mode="deny"
    ),
    FilesystemPermission(
        operations=["write"], paths=["/memories/**"], mode="interrupt"
    ),
]

# Shell commands and file deletion always pause for human approval (HITL
# interrupt). write_file / edit_file interrupts are generated from PERMISSIONS
# (only /memories/ writes); user entries below win per tool name.
INTERRUPT_ON = {"execute": True, "delete": True}


class AgentFactory:
    def __init__(self, checkpointer: Any, store: Any, max_cached: int = 64) -> None:
        self.checkpointer = checkpointer
        self.store = store
        self.max_cached = max_cached
        self.capabilities_version = 0
        self._cache: OrderedDict[tuple, Any] = OrderedDict()

    def bump_capabilities(self) -> None:
        """Invalidate cached agents after skill / MCP changes."""
        self.capabilities_version += 1

    async def get(
        self,
        user_id: int,
        conversation_id: int,
        config: ModelConfig,
        skills_enabled: bool = False,
        mcp_servers: list[McpServer] | None = None,
    ) -> Any:
        key = (
            user_id,
            conversation_id,
            config.id,
            config.updated_at.isoformat() if config.updated_at else "",
            self.capabilities_version,
        )
        agent = self._cache.get(key)
        if agent is not None:
            self._cache.move_to_end(key)
            return agent
        agent = await self._build(user_id, config, skills_enabled, mcp_servers or [])
        self._cache[key] = agent
        while len(self._cache) > self.max_cached:
            self._cache.popitem(last=False)
        return agent

    async def _build(
        self,
        user_id: int,
        config: ModelConfig,
        skills_enabled: bool,
        mcp_servers: list[McpServer],
    ) -> Any:
        model = ChatOpenAI(
            base_url=config.base_url,
            api_key=decrypt_secret(config.api_key_enc),
            model=config.model_name,
            streaming=True,
            **(config.params_json or {}),
        )
        workspace = settings.workspace_dir(user_id)
        workspace.mkdir(parents=True, exist_ok=True)
        uploads = settings.uploads_dir(user_id)
        uploads.mkdir(parents=True, exist_ok=True)
        backend = CompositeBackend(
            # Shell execution is not path-routable: CompositeBackend always
            # delegates execute() to the default backend, so it must be the
            # LocalShellBackend. Its cwd is the user's real workspace dir.
            default=LocalShellBackend(
                root_dir=str(workspace),
                virtual_mode=True,
                inherit_env=True,
            ),
            routes={
                "/memories/": StoreBackend(
                    store=self.store,
                    namespace=lambda rt: ("memories", str(user_id)),
                ),
                "/workspace/": FilesystemBackend(
                    root_dir=str(workspace), virtual_mode=True
                ),
                "/uploads/": FilesystemBackend(
                    root_dir=str(uploads), virtual_mode=True
                ),
                "/skills/": FilesystemBackend(
                    root_dir=str(enabled_view_dir()), virtual_mode=True
                ),
            },
        )
        tools = [ask_user, *await load_enabled_tools(mcp_servers)]
        return create_deep_agent(
            model=model,
            tools=tools,
            system_prompt=SYSTEM_PROMPT,
            # write_todos is opt-in since deepagents 0.7; the frontend plan
            # blocks and EventTranslator depend on it being present.
            middleware=[
                TodoListMiddleware(),
                create_summarization_tool_middleware(model, backend),
            ],
            memory=["/memories/AGENTS.md"],
            skills=["/skills/"] if skills_enabled else None,
            backend=backend,
            store=self.store,
            checkpointer=self.checkpointer,
            permissions=PERMISSIONS,
            interrupt_on=INTERRUPT_ON,
        )