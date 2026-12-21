"""Application settings.

Secrets (JWT signing key, Fernet key) are auto-generated on first run and
persisted under the data directory so tokens survive restarts.
"""

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parents[2]

# Sandbox image names: the registry image is the prebuilt distribution (auto
# pulled, public repo); the local tag is what a from-source build produces.
# Both fall back to building backend/sandbox/Dockerfile when unavailable.
SANDBOX_LOCAL_IMAGE = "gantry-sandbox:latest"
SANDBOX_REGISTRY_IMAGE = (
    "registry.cn-beijing.aliyuncs.com/changkang/gantry-sandbox:latest"
)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="GANTRY_", env_file=".env", extra="ignore"
    )

    app_name: str = "Gantry"
    data_dir: Path = BACKEND_DIR / "data"

    # Demo mode locks the shared admin password and forces the sandbox on.
    # Set GANTRY_DEMO_MODE=false for regular self-hosted deployments.
    demo_mode: bool = True

    access_token_expire_minutes: int = 120
    refresh_token_expire_days: int = 7

    # Seeded on first startup when no users exist. Change after first login.
    default_admin_username: str = "admin"
    default_admin_password: str = "admin123456"

    cors_origins: list[str] = [
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    ]

    # Max chars kept for a tool result preview / oversized history fields
    # (tool args, reasoning text); full blocks are fetched lazily on expand.
    tool_result_preview_chars: int = 2000

    # LangGraph super-step ceiling. deepagents' middleware chain (todos,
    # summarization, HITL, ...) makes each tool round cost several steps, so
    # the framework default of 25 is far too low for multi-step tasks.
    recursion_limit: int = 100

    # Sandbox (Docker) execution: per-user container resource limits. The
    # default prebuilt image is pulled on first use (local build as fallback);
    # set sandbox_image to SANDBOX_LOCAL_IMAGE to force a local build, or to a
    # custom image name to pull that instead.
    sandbox_image: str = SANDBOX_REGISTRY_IMAGE
    sandbox_apt_mirror: str = "deb.debian.org"
    sandbox_memory: str = "2g"
    sandbox_cpus: float = 2.0
    sandbox_pids_limit: int = 512

    # Uploads: per-user isolated storage, injected into multimodal messages.
    max_image_mb: int = 10
    max_document_mb: int = 20
    max_document_chars: int = 60000

    @property
    def app_db_url(self) -> str:
        return f"sqlite+aiosqlite:///{self.data_dir / 'app.db'}"

    @property
    def app_db_sync_url(self) -> str:
        return f"sqlite:///{self.data_dir / 'app.db'}"

    @property
    def checkpoints_db_path(self) -> str:
        return str(self.data_dir / "checkpoints.db")

    @property
    def memory_db_path(self) -> str:
        return str(self.data_dir / "memory.db")

    def workspace_dir(self, user_id: int) -> Path:
        return self.data_dir / "workspace" / str(user_id)

    def uploads_dir(self, user_id: int) -> Path:
        return self.data_dir / "uploads" / str(user_id)


@lru_cache
def get_settings() -> Settings:
    settings = Settings()
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    return settings


settings = get_settings()