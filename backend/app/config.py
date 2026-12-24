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
    # Alex（工程 Agent）
    alex_model: str = "deepseek-flash"
    alex_temperature: float = 0.2
    alex_timeout_s: float = 180.0
    # 首次生成预算（思考模式下 max_tokens 同时约束思维链与回答，官方默认 64K）
    alex_max_tokens: int = 65536
    # 阶梯重试时的预算：第二次、第三次用 128K；第三次额外启用降规模策略
    alex_retry_max_tokens: int = 131072
    repair_max_rounds: int = 1
    # 意图路由 / 对话回复 / DeepSeek 联网搜索
    router_timeout_s: float = 45.0
    reply_timeout_s: float = 60.0
    search_timeout_s: float = 60.0
    search_model: str = "deepseek-flash"
    search_max_sources: int = 6
    suggest_timeout_s: float = 25.0
    allowed_origins: tuple[str, ...] = ("http://localhost:5173", "http://127.0.0.1:5173")
    # PostgreSQL
    pg_host: str = "127.0.0.1"
    pg_port: int = 5432
    pg_user: str = "postgres"
    pg_password: str = ""
    pg_db: str = "atoms_demo"
    # Redis
    redis_host: str = "127.0.0.1"
    redis_port: int = 6379
    redis_db: int = 0
    redis_prefix: str = "atoms:"
    # 后端自访问地址（运行时验证用 headless Chromium 打开预览 URL）
    self_base_url: str = "http://127.0.0.1:8000"
    # 直连 Agent 调试接口令牌：留空即默认关闭 /api/agents/*（公网无鉴权会消耗 DeepSeek 额度）
    debug_api_token: str = ""
    # React 工程构建（Vite）：Node 可执行文件、共享工具链（react / react-dom / vite / @vitejs/plugin-react）、临时目录、超时
    node_bin: str = "node"
    react_toolchain_dir: str = "/opt/atoms/react-toolchain"
    build_tmp_dir: str = "/tmp/atoms-build"
    build_timeout_s: float = 75.0


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    origins = os.getenv("ALLOWED_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173")
    return Settings(
        deepseek_api_key=os.getenv("DEEPSEEK_API_KEY", ""),
        deepseek_base_url=os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com"),
        mike_model=os.getenv("MIKE_MODEL", "deepseek-flash"),
        mike_reasoning_effort=os.getenv("MIKE_REASONING_EFFORT", "low"),
        mike_temperature=float(os.getenv("MIKE_TEMPERATURE", "0.1")),
        mike_timeout_s=float(os.getenv("MIKE_TIMEOUT_S", "120")),
        alex_model=os.getenv("ALEX_MODEL", "deepseek-flash"),
        alex_temperature=float(os.getenv("ALEX_TEMPERATURE", "0.2")),
        alex_timeout_s=float(os.getenv("ALEX_TIMEOUT_S", "180")),
        alex_max_tokens=int(os.getenv("ALEX_MAX_TOKENS", "65536")),
        alex_retry_max_tokens=int(os.getenv("ALEX_RETRY_MAX_TOKENS", "131072")),
        repair_max_rounds=int(os.getenv("REPAIR_MAX_ROUNDS", "1")),
        router_timeout_s=float(os.getenv("ROUTER_TIMEOUT_S", "45")),
        reply_timeout_s=float(os.getenv("REPLY_TIMEOUT_S", "60")),
        search_timeout_s=float(os.getenv("SEARCH_TIMEOUT_S", "60")),
        search_model=os.getenv("SEARCH_MODEL", "deepseek-flash"),
        search_max_sources=int(os.getenv("SEARCH_MAX_SOURCES", "6")),
        suggest_timeout_s=float(os.getenv("SUGGEST_TIMEOUT_S", "25")),
        allowed_origins=tuple(o.strip() for o in origins.split(",") if o.strip()),
        pg_host=os.getenv("POSTGRESQL_HOST", "127.0.0.1"),
        pg_port=int(os.getenv("POSTGRESQL_PORT", "5432")),
        pg_user=os.getenv("POSTGRESQL_USER", "postgres"),
        pg_password=os.getenv("POSTGRESQL_PASSWORD", ""),
        pg_db=os.getenv("POSTGRESQL_DB", "atoms_demo"),
        redis_host=os.getenv("REDIS_HOST", "127.0.0.1"),
        redis_port=int(os.getenv("REDIS_PORT", "6379")),
        redis_db=int(os.getenv("REDIS_DB", "0")),
        redis_prefix=os.getenv("REDIS_PREFIX", "atoms:"),
        self_base_url=os.getenv("ATOMS_SELF_BASE_URL", "http://127.0.0.1:8000"),
        debug_api_token=os.getenv("ATOMS_DEBUG_API_TOKEN", "").strip(),
        node_bin=os.getenv("ATOMS_NODE_BIN", "node"),
        react_toolchain_dir=os.getenv("ATOMS_REACT_TOOLCHAIN", "/opt/atoms/react-toolchain"),
        build_tmp_dir=os.getenv("ATOMS_BUILD_TMP", "/tmp/atoms-build"),
        build_timeout_s=float(os.getenv("ATOMS_BUILD_TIMEOUT_S", "75")),
    )
