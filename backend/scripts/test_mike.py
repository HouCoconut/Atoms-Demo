"""命令行冒烟：直接调用 Mike 主 Agent，打印 Plan + usage。

用法：python scripts/test_mike.py "做一个极简待办应用..."
"""
from __future__ import annotations

import asyncio
import json
import sys

sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parent.parent))

from app.agents.mike import run_mike  # noqa: E402
from app.schemas import MikePlanRequest  # noqa: E402


async def main() -> None:
    message = sys.argv[1] if len(sys.argv) > 1 else (
        "做一个极简待办应用：可以添加、勾选完成、删除任务，顶部有全部 / 进行中 / 已完成筛选。"
    )
    resp = await run_mike(MikePlanRequest(message=message, project_name="极简待办应用"))
    print(json.dumps(resp.model_dump(), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    asyncio.run(main())
