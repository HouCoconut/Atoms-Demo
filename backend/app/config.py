"""应用配置：从 backend/.env 读取，不提交真实密钥。"""
from __future__ import annotations

import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from dotenv import load_dotenv

BACKEND_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BACKEND_DIR / ".env")


@dataclass(frozen=True)
class Settings:
    deepseek_api_key: str
    deepseek_base_url: str = "https://api.deepseek.com"
    mike_model: str = "deepseek-flash"
    mike_reasoning_effort: str = "low"
    mike_temperature: float = 0.1
    mike_timeout_s: float = 120.0
    allowed_origins: tuple[str, ...] = ("http://localhost:5173", "http://127.0.0.1:5173")


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    origins = os.getenv(
        "ALLOWED_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173"
    )
    return Settings(
        deepseek_api_key=os.getenv("DEEPSEEK_API_KEY", ""),
        deepseek_base_url=os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com"),
        mike_model=os.getenv("MIKE_MODEL", "deepseek-flash"),
        mike_reasoning_effort=os.getenv("MIKE_REASONING_EFFORT", "low"),
        mike_temperature=float(os.getenv("MIKE_TEMPERATURE", "0.1")),
        mike_timeout_s=float(os.getenv("MIKE_TIMEOUT_S", "120")),
        allowed_origins=tuple(o.strip() for o in origins.split(",") if o.strip()),
    )
