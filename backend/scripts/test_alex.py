"""Alex CLI 冒烟（不落库，直接调 Agent）。

用法：
    python scripts/test_alex.py create            # 从零生成一个待办应用
    python scripts/test_alex.py modify <html路径> # 读入已有 index.html 做修改
    python scripts/test_alex.py repair <html路径> # 带一条错误日志做修复
"""
from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.agents.alex import AlexError, run_alex  # noqa: E402
from app.schemas import AlexRequest  # noqa: E402

SPEC = {
    "summary": "极简待办工具",
    "sections": [{"name": "Header", "goal": "标题"}, {"name": "List", "goal": "任务列表"}],
    "features": ["添加任务", "勾选完成", "筛选"],
    "style": {"vibe": "minimal", "palette": "靛蓝 + 浅灰", "font": "system sans"},
    "acceptance": ["可添加、勾选", "筛选正确"],
}


async def main() -> None:
    mode = sys.argv[1] if len(sys.argv) > 1 else "create"
    current: dict[str, str] = {}
    if mode in ("modify", "repair"):
        if len(sys.argv) < 3:
            raise SystemExit("modify / repair 需要传入 index.html 路径")
        current = {"index.html": Path(sys.argv[2]).read_text(encoding="utf-8")}

    if mode == "create":
        req = AlexRequest(kind="create", instruction="做一个极简待办应用：可以添加、勾选完成、删除任务，顶部有全部/进行中/已完成筛选。", project_name="极简待办应用", spec=SPEC)
    elif mode == "modify":
        req = AlexRequest(kind="modify", instruction="改成深色主题，并把输入框固定到底部", project_name="极简待办应用", spec=SPEC, current_files=current)
    else:
        req = AlexRequest(
            kind="repair", instruction="页面运行时出错，请定位并修复", project_name="极简待办应用", spec=SPEC,
            current_files=current,
            error_log=["Uncaught TypeError: Cannot read properties of null (reading 'addEventListener')", "    at index.html:214:18"],
        )

    try:
        res = await run_alex(req)
    except AlexError as exc:
        print("ALEX ERROR:", exc)
        raise SystemExit(1) from exc
    html = res.files.get("index.html", "")
    print(json.dumps({
        "summary": res.summary,
        "files": {k: len(v) for k, v in res.files.items()},
        "meta": res.meta.model_dump(),
    }, ensure_ascii=False, indent=2))
    out = Path("alex_preview.html")
    out.write_text(html, encoding="utf-8")
    print(f"index.html 已写入 {out.resolve()}（{len(html)} 字符）")


if __name__ == "__main__":
    asyncio.run(main())
