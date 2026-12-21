<div align="center">
  <img src="frontend/logo.png" alt="Gantry" width="120" />
  <h1>Gantry Harness</h1>
</div>

### 最小最精简非AI开发的轻量级Harness平台：
-   :two_men_holding_hands: 多用户隔离的流式对话（思考/工具调用/规划/人工审批全状态展示）
-  :fireworks: 多模态文件上传（图片直接视觉理解、文档自动提取注入）
-  :date: 跨会话长期记忆
-  :lock: 沙箱隔离执行（每用户独立容器，不可用时自动回退本机执行）
-  :octopus: Skill（zip 安装）与 MCP 服务管理
-  :closed_book: 大模型与 Embedding 模型配置管理。
-  :books: 知识库 / 定时任务菜单已预留，后续版本实现。
-   :sailboat: 子agent，上下文不爆炸。

![图片说明](docs/demo.png)
![图片说明](docs/demo2.png)

### 底层入门原理：https://gitee.com/ai-agents/minimal-harness.git

## 部署资源

- **资源要求**：2 核 CPU / 2 GB 内存即可部署运行，轻量低耗。
- **支持平台**：Linux、Windows、macOS、开发板（如树莓派等 ARM 设备）。


## 环境要求

- Python **3.11+**
- Node.js **18+**（推荐 20+，可用 [nvm](https://github.com/nvm-sh/nvm) 安装管理）
- Docker（可选）：启用命令执行沙箱需要；未安装时自动回退本机执行，其余功能不受影响


## 默认账号
体验地址：http://42.192.5.192:7777/

| 账号 | 密码 | 角色 |
|---|---|---|
| `admin` | `admin123456` | 管理员 |

- **初始化时机**：后端首次启动（用户表为空）时自动创建，幂等，不会覆盖已有账号。
- 可通过环境变量覆盖初始值：`GANTRY_DEFAULT_ADMIN_USERNAME` / `GANTRY_DEFAULT_ADMIN_PASSWORD`（仅首次初始化生效）。
- **安全提示**：管理员账号为共享账号，**演示模式下密码不支持在页面修改**（个人设置仅可改昵称），如需变更请直接更新数据库 `users.password_hash`（Argon2 哈希）；对外部署前建议通过环境变量 `GANTRY_DEFAULT_ADMIN_PASSWORD` 设置新初始密码。非演示部署（`GANTRY_DEMO_MODE=false`）管理员可在个人设置中正常改密。
- 其他用户通过登录页注册（普通成员）；管理员可在「设置 → 系统设置」关闭注册。演示模式下注册强制关闭且不可开启。

## 技术栈

| 层 | 技术 |
|---|---|
| 后端框架 | Python 3.13 + FastAPI + Uvicorn |
| Agent | deepagents（LangChain / LangGraph runtime） |
| 模型接入 | OpenAI 兼容协议（langchain-openai，base_url + api_key） |
| 数据库 | SQLite（WAL 模式）+ SQLAlchemy 2 async（aiosqlite）+ Alembic 迁移 |
| 会话状态 | LangGraph AsyncSqliteSaver（checkpoints.db） |
| 长期记忆 | LangGraph AsyncSqliteStore（memory.db），按用户 namespace 隔离 |
| 认证 | JWT 双 token（PyJWT）+ Argon2 密码哈希，API key 用 Fernet 加密落库 |
| 流式 | SSE（后端 astream_events → 自定义事件协议） |
| 前端 | React 18 + TypeScript + Vite |
| UI | Ant Design 5 + Ant Design X（AI 对话组件）+ Zustand |
| SSE 客户端 | @microsoft/fetch-event-source（支持 Authorization header） |

## 目录结构

```
gantry/
├── backend/
│   ├── app/
│   │   ├── api/        # auth / model_configs / conversations / settings 路由
│   │   ├── agent/      # AgentFactory / RunManager / EventTranslator / tools
│   │   ├── core/       # 配置 / JWT / Fernet / 依赖注入
│   │   ├── models/     # SQLAlchemy 模型
│   │   ├── schemas/    # Pydantic 模型
│   │   └── main.py
│   ├── alembic/        # 数据库迁移
│   ├── sandbox/        # 沙箱镜像 Dockerfile（首次使用自动构建）
│   ├── requirements.txt
│   └── data/           # 运行时生成：app.db / checkpoints.db / memory.db / workspace/
└── frontend/
    └── src/
        ├── api/        # REST 客户端 + SSE
        ├── stores/     # Zustand（auth / chat）
        ├── pages/      # 登录 / 对话 / 设置 / 占位页
        └── components/ # 布局 + 聊天 blocks 渲染器
```


## 后端安装与运行

```bash
cd backend

# 1. 创建虚拟环境
python3 -m venv .venv

# 2. 安装依赖
.venv/bin/pip install -r requirements.txt

# 3. 初始化数据库（首次及模型变更后执行）
.venv/bin/alembic upgrade head

# 4. 启动开发服务（端口 8000）
.venv/bin/uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

- 接口文档：http://localhost:8000/docs
- 健康检查：http://localhost:8000/api/health
- 首次启动自动在 `backend/data/` 生成 JWT 密钥与 Fernet 密钥文件，请妥善保管该目录。
- 首次启动自动完成数据库迁移，并初始化默认管理员账号（见下节）。



## 前端安装与运行

```bash
cd frontend

# 1. 安装依赖
npm install

# 2. 开发模式（端口 5173，/api 自动代理到后端 8000）
npm run dev

# 3. 类型检查 + 生产构建（产物在 dist/）
npm run build
```

浏览器访问 http://localhost:5173 。

## 生产部署（前后端分离）

```bash
# 前端构建
cd frontend && npm run build   # 产物 dist/ 交给 Nginx

# 后端生产启动
cd backend && .venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000 --workers 1
```

Nginx 要点：

```nginx
location / {
    root /path/to/gantry/frontend/dist;   # 改为实际部署路径
    try_files $uri $uri/ /index.html;
}
location /api/ {
    proxy_pass http://127.0.0.1:8000;
    proxy_buffering off;          # SSE 必须关闭缓冲
    proxy_read_timeout 3600s;
    proxy_set_header Connection "";
    proxy_http_version 1.1;
}
```

> 注意：RunManager 为进程内状态，后端请以 **单 worker** 运行；多 worker 需改造为共享运行状态（后续版本）。

## 配置项

后端通过环境变量或 `backend/.env` 覆盖（前缀 `GANTRY_`）：

| 变量 | 默认值 | 说明 |
|---|---|---|
| `GANTRY_DATA_DIR` | `backend/data` | 数据目录 |
| `GANTRY_ACCESS_TOKEN_EXPIRE_MINUTES` | `120` | access token 有效期 |
| `GANTRY_REFRESH_TOKEN_EXPIRE_DAYS` | `7` | refresh token 有效期 |
| `GANTRY_CORS_ORIGINS` | localhost:5173 | CORS 白名单（JSON 数组） |
| `GANTRY_DEFAULT_ADMIN_USERNAME` | `admin` | 首次初始化创建的管理员账号 |
| `GANTRY_DEFAULT_ADMIN_PASSWORD` | `admin123456` | 首次初始化创建的管理员密码 |
| `GANTRY_DEMO_MODE` | `true` | 演示模式：锁定管理员密码修改、强制开启沙箱且不可关闭、强制关闭注册且不可开启；页面不可切换，正常部署设 `false` 解锁（改后需重启） |
| `GANTRY_SANDBOX_IMAGE` | `registry.cn-beijing.aliyuncs.com/changkang/gantry-sandbox:latest` | 沙箱镜像；默认拉取预构建镜像，失败自动本地构建；设 `gantry-sandbox:latest` 强制本地构建 |
| `GANTRY_SANDBOX_APT_MIRROR` | `deb.debian.org` | 镜像构建用 apt 源（国内可填 `mirrors.ustc.edu.cn` 等） |
| `GANTRY_SANDBOX_MEMORY` | `2g` | 每用户沙箱容器内存上限 |
| `GANTRY_SANDBOX_CPUS` | `2.0` | 每用户沙箱容器 CPU 上限 |
| `GANTRY_SANDBOX_PIDS_LIMIT` | `512` | 每用户沙箱容器进程数上限 |

大模型 / Embedding 的 base_url、api_key、模型名在**前端设置页**配置（加密存储），无需环境变量。

## 文件上传（多模态）

聊天输入框左侧回形针按钮可上传附件（单条消息最多 8 个）：

| 类型 | 格式 | 大小限制 | 处理方式 |
|---|---|---|---|
| 图片 | png / jpg / jpeg / webp / gif | 10 MB | base64 图像块直接进多模态消息，模型直接“看”（需模型支持视觉） |
| 文档 | pdf / txt / md / docx | 20 MB | 后端提取文本随消息注入（兼容所有提供商），截断上限 6 万字符 |

- 原件按用户隔离存储在 `backend/data/uploads/{user_id}/`，并挂载到 agent 的 `/uploads/` 虚拟目录，模型可用 `read_file` 回读。
- 图片理解需要所选模型支持视觉（如 qwen-vl、gpt-4o、gemini 等）；纯文本模型传图会报错，文档不受影响。

## 命令执行沙箱

助手的 `execute`（shell 命令）默认在每用户独立的 Docker 容器内执行，与宿主机硬隔离：

- 容器挂载与文件工具一致的目录：工作区 `/workspace`（可写）、上传 `/uploads` 与技能 `/skills`（只读）；长期记忆不进容器。
- 容器丢弃全部 capabilities、禁止提权，并受内存 / CPU / 进程数限额；不继承宿主机环境变量。
- 镜像分发：默认自动拉取预构建镜像 `registry.cn-beijing.aliyuncs.com/changkang/gantry-sandbox:latest`（公开仓库、免登录）；拉取失败自动回退 `backend/sandbox/Dockerfile` 本地构建（Node 20 + python3 + git，基础镜像来自 Docker Hub，国内建议配 Docker 加速器；apt 源可设 `GANTRY_SANDBOX_APT_MIRROR=mirrors.ustc.edu.cn`）。设 `GANTRY_SANDBOX_IMAGE=gantry-sandbox:latest` 跳过拉取直接本地构建；也可指向自己的镜像（仅 pull，不代构建）。
- 管理员在「设置 → 安全设置 → 沙箱隔离」可开关沙箱与容器网络（技能安装依赖需要网络）；演示模式下沙箱强制开启、开关置灰不可关闭。
- Docker 不可用或镜像构建失败时自动回退本机执行（后端记录警告）；回退模式下建议保持命令审批开启。
- 文件读写工具与审批流程不受沙箱开关影响；沙箱与审批互为纵深防御，定时任务等免审批场景尤其依赖沙箱。

## Skill 与 MCP 管理

两者均为全局能力（管理员维护），启用后注入所有用户的对话；变更即时生效（agent 缓存自动失效）。

**Skill**（`/skills` 页面）：
- 上传 zip 安装，压缩包内必须包含 `SKILL.md`（根目录或单层文件夹内），否则拒绝；安装后删除压缩包内容只保留解压目录。
- skill 名取自 SKILL.md frontmatter 的 `name`（小写字母/数字/连字符），**同名自动替换**。
- 存储：`data/skills/{name}/`；启用视图 `data/skills-enabled/`（符号链接）挂载到 agent 的 `/skills/`，禁用即对模型不可见。
- 卡片支持启用/禁用、删除（连同目录）。

**MCP**（`/mcp` 页面）：
- 添加时选择协议：`stdio`（必填 command，可选 args/env）、`sse` / `streamable_http`（必填 http(s) url，可选 headers）。
- 卡片支持连接测试（列出发现的工具）、启用/禁用、编辑、删除。
- 单个 MCP 服务连接失败不会阻塞聊天（降级为无该服务工具，后端记录警告）。