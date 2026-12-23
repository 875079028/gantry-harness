<div align="center">
  <img src="frontend/logo.png" alt="Gantry" width="120" />
  <h1>Gantry Harness</h1>
  <h2>最小最精简功能完善轻量级Harness平台</h2>
</div>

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

## 更新计划
1. 专家团员工
2. 多消息通知通道
3. 内置知识库模型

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

# 使用
1. 进入设置->模型配置->添加大模型并测试连通性
2. 新建会话开始任务

## 加群讨论
![输入图片说明](https://foruda.gitee.com/images/1701135401148608923/1ced4513_1451768.png "屏幕截图")

