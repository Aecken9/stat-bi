"""Runtime settings, read from environment variables prefixed with STATLENS_."""

from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

_REPO_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="STATLENS_")

    # Built SPA served by FastAPI in production. Missing in dev (Vite serves it).
    static_dir: Path = _REPO_ROOT / "frontend" / "dist"
    # Git SHA baked in at image build time, shown in the UI footer and /healthz.
    build_sha: str = "dev"


settings = Settings()
