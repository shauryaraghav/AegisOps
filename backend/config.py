import os
import tempfile
from dataclasses import dataclass, field
from typing import List


def _parse_bool(raw_value: str, default: bool) -> bool:
    if raw_value == "":
        return default
    normalized = raw_value.strip().lower()
    if normalized in ("1", "true", "yes", "on"):
        return True
    if normalized in ("0", "false", "no", "off"):
        return False
    return default


def _parse_int(raw_value: str, default: int) -> int:
    if raw_value == "":
        return default
    try:
        return int(raw_value.strip())
    except ValueError:
        return default


def _parse_float(raw_value: str, default: float) -> float:
    if raw_value == "":
        return default
    try:
        return float(raw_value.strip())
    except ValueError:
        return default


def _default_sandbox_dir() -> str:
    env_dir = os.getenv("SANDBOX_BASE_DIR", "").strip()
    if env_dir:
        return env_dir
    if os.name == "nt":
        return os.path.join(tempfile.gettempdir(), "aegis_sandboxes")
    return "/tmp/aegis_sandboxes"


def _parse_csv(raw_value: str, default: List[str]) -> List[str]:
    if not raw_value.strip():
        return default
    items: List[str] = []
    for part in raw_value.split(","):
        cleaned = part.strip()
        if cleaned:
            items.append(cleaned)
    return items


@dataclass
class Settings:
    dry_run: bool = field(
        default_factory=lambda: _parse_bool(os.getenv("DRY_RUN", "true"), True)
    )
    llm_provider: str = field(
        default_factory=lambda: os.getenv("LLM_PROVIDER", "openai").strip().lower()
    )
    llm_model: str = field(
        default_factory=lambda: os.getenv("LLM_MODEL", "gpt-4o-mini").strip()
    )
    llm_temperature: float = field(
        default_factory=lambda: _parse_float(os.getenv("LLM_TEMPERATURE", "0.1"), 0.1)
    )
    llm_fallback_to_heuristic: bool = field(
        default_factory=lambda: _parse_bool(
            os.getenv("LLM_FALLBACK_TO_HEURISTIC", "true"), True
        )
    )
    openai_api_key: str = field(
        default_factory=lambda: os.getenv("OPENAI_API_KEY", "").strip()
    )
    anthropic_api_key: str = field(
        default_factory=lambda: os.getenv("ANTHROPIC_API_KEY", "").strip()
    )
    ollama_base_url: str = field(
        default_factory=lambda: os.getenv(
            "OLLAMA_BASE_URL", "http://localhost:11434"
        ).strip()
    )
    github_token: str = field(
        default_factory=lambda: os.getenv("GITHUB_TOKEN", "").strip()
    )
    github_repo: str = field(
        default_factory=lambda: os.getenv("GITHUB_REPO", "").strip()
    )
    github_base_branch: str = field(
        default_factory=lambda: os.getenv("GITHUB_BASE_BRANCH", "main").strip()
    )
    docker_monitor_label: str = field(
        default_factory=lambda: os.getenv(
            "DOCKER_MONITOR_LABEL", "aegis.monitor=true"
        ).strip()
    )
    watcher_cooldown_seconds: int = field(
        default_factory=lambda: _parse_int(
            os.getenv("WATCHER_COOLDOWN_SECONDS", "60"), 60
        )
    )
    log_buffer_size: int = field(
        default_factory=lambda: _parse_int(os.getenv("LOG_BUFFER_SIZE", "100"), 100)
    )
    sandbox_base_dir: str = field(default_factory=_default_sandbox_dir)
    sandbox_cpu_quota: int = field(
        default_factory=lambda: _parse_int(
            os.getenv("SANDBOX_CPU_QUOTA", "50000"), 50000
        )
    )
    sandbox_mem_limit: str = field(
        default_factory=lambda: os.getenv("SANDBOX_MEM_LIMIT", "512m").strip()
    )
    sandbox_timeout_seconds: int = field(
        default_factory=lambda: _parse_int(
            os.getenv("SANDBOX_TIMEOUT_SECONDS", "120"), 120
        )
    )
    demo_service_container_name: str = field(
        default_factory=lambda: os.getenv(
            "DEMO_SERVICE_CONTAINER_NAME", "aegis-demo-service"
        ).strip()
    )
    demo_service_url: str = field(
        default_factory=lambda: os.getenv(
            "DEMO_SERVICE_URL", "http://localhost:8001"
        ).strip()
    )
    demo_repo_path: str = field(
        default_factory=lambda: os.getenv("DEMO_REPO_PATH", "").strip()
    )
    backend_host: str = field(
        default_factory=lambda: os.getenv("BACKEND_HOST", "0.0.0.0").strip()
    )
    backend_port: int = field(
        default_factory=lambda: _parse_int(os.getenv("BACKEND_PORT", "8000"), 8000)
    )
    cors_origins: List[str] = field(
        default_factory=lambda: _parse_csv(
            os.getenv("CORS_ORIGINS", ""),
            [
                "http://localhost:5173",
                "http://localhost:3000",
                "http://127.0.0.1:5173",
            ],
        )
    )


def get_settings() -> Settings:
    return Settings()
