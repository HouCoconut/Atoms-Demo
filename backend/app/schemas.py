"""Pydantic 契约：Agent 结构化输出与 API 请求/响应。"""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


# ---------- Agent 结构化输出（Mike 的 Plan + Spec） ----------

class PlanStep(BaseModel):
    """计划中的一步，由 Alex 执行。"""

    title: str = Field(description="一步可执行的工作项，动词开头，15 字内")
    owner: Literal["alex"] = Field(default="alex", description="负责执行的角色，目前固定为 alex")
    detail: str = Field(description="这一步做什么、边界在哪，一句话")


class SpecSection(BaseModel):
    """页面的一个区块。"""

    name: str = Field(description="区块名，如 Hero / Composer / List / Pricing")
    goal: str = Field(description="区块的目的，一句话")
    blocks: list[str] = Field(default_factory=list, description="区块内的关键元素，2-4 个")


class SpecStyle(BaseModel):
    vibe: str = Field(description="整体气质，如 minimal / modern-dark / editorial")
    palette: str = Field(description="配色描述，颜色词 + 用途")
    font: str = Field(description="字体/排版倾向")


class Spec(BaseModel):
    """Mike 产出的产品规格。"""

    summary: str = Field(description="一句话产品说明（≤40 字）")
    sections: list[SpecSection] = Field(min_length=1, max_length=6, description="页面区块列表，按页面从上到下顺序")
    features: list[str] = Field(min_length=1, max_length=6, description="可交互功能清单，每条一句话")
    style: SpecStyle
    acceptance: list[str] = Field(min_length=1, max_length=5, description="可验证的验收标准，每条一句话")


class MikePlan(BaseModel):
    """主 Agent（Mike）的最终产出：意图 + 执行计划 + Spec。"""

    intent: Literal["create", "modify"] = Field(description="新建应用用 create，基于现有版本修改用 modify")
    title: str = Field(description="应用/页面标题，10 字内")
    plan: list[PlanStep] = Field(min_length=2, max_length=5, description="执行计划，2-5 步")
    spec: Spec


# ---------- API 契约 ----------

class MikePlanRequest(BaseModel):
    message: str = Field(min_length=1, description="用户最新一条需求")
    project_name: str | None = None
    current_spec: dict | None = Field(default=None, description="修改场景：上一版 Spec")
    current_files: list[str] | None = Field(default=None, description="修改场景：当前版本的文件名列表（可选含摘要）")
    history: list[str] | None = Field(default=None, description="最近的对话摘要（可选）")


class UsageMeta(BaseModel):
    model: str
    elapsed_ms: int
    input_tokens: int = 0
    output_tokens: int = 0
    tool_calls: list[str] = Field(default_factory=list)


class MikePlanResponse(BaseModel):
    plan: MikePlan
    meta: UsageMeta


# ---------- Alex（工程 Agent） ----------

class AlexRequest(BaseModel):
    kind: Literal["create", "modify", "repair"] = Field(description="create 首版 / modify 按指令修改 / repair 按错误日志修复")
    instruction: str = Field(min_length=1, description="用户需求或修改指令（repair 时为错误说明）")
    project_name: str | None = None
    spec: dict | None = Field(default=None, description="Mike 产出的 Spec")
    plan: dict | None = Field(default=None, description="Mike 产出的 MikePlan（可含 spec / plan）")
    current_files: dict[str, str] = Field(default_factory=dict, description="当前版本文件（path → 文本内容），modify/repair 时作为工作区初始文件")
    error_log: list[str] = Field(default_factory=list, description="repair 时的错误日志行")
    prev_summary: str | None = Field(default=None, description="上一版版本说明（可选）")


class AlexResult(BaseModel):
    files: dict[str, str] = Field(default_factory=dict, description="最终工作区文本文件（多文件 React 工程源码）")
    summary: str = Field(default="", description="一句话版本说明（≤30 字）")
    message: str = Field(default="", description="Alex 最后一条自然语言消息")
    meta: UsageMeta


# ---------- API 请求：运行时错误上报 / 回滚 ----------

class RuntimeErrorReport(BaseModel):
    message: str = Field(min_length=1, max_length=500)
    source: str | None = Field(default=None, max_length=200)
    lineno: int | None = Field(default=None, ge=0)
    colno: int | None = Field(default=None, ge=0)
    stack: str | None = Field(default=None, max_length=1500)


class RollbackRequest(BaseModel):
    version_id: str


# ---------- 意图路由（Router）与对话回复（Responder） ----------

class RouteDecision(BaseModel):
    """意图识别结果：build 生成页面 / chat 咨询回答 / search 联网查询 / clarify 反问澄清。"""

    intent: Literal["build", "chat", "search", "clarify"] = Field(
        description="build=要生成或修改页面/应用；chat=咨询或概念解释，可直接回答；search=需要联网查询实时/外部信息；clarify=意图不明确，需要反问用户"
    )
    reason: str = Field(description="一句话判断理由，30 字内")
    queries: list[str] = Field(
        default_factory=list,
        max_length=3,
        description="仅 search 时填写 1-3 个简洁检索词（保留关键实体与时间）；其它意图必须为空数组",
    )
    needs_location: bool = Field(
        default=False,
        description="答案是否依赖用户当前所在位置（如「我这里天气」「附近有什么好吃的」）且上下文里用户位置未知；位置已知或与位置无关时为 false",
    )


class GeoPoint(BaseModel):
    """前端上报的位置：浏览器定位给经纬度（source=gps）；IP 估算/手动输入只给城市标签（source=ip/manual）。"""

    lat: float | None = Field(default=None, ge=-90, le=90, description="纬度（gps 定位时必填）")
    lon: float | None = Field(default=None, ge=-180, le=180, description="经度（gps 定位时必填）")
    source: Literal["gps", "ip", "manual"] = Field(default="gps", description="gps=浏览器定位，ip=IP 估算，manual=用户手动输入城市")
    label: str | None = Field(default=None, max_length=60, description="前端已解析的城市标签（IP 估算/手动输入时直接给出，如「浙江省杭州市」）")
    city: str | None = Field(default=None, max_length=40, description="城市名（可选）")


class LocationConfirm(BaseModel):
    """对话流位置确认卡片的操作：ip=使用当前城市（IP 估算）/ gps=浏览器精确定位 / manual=手动输入城市 / skip=不用了。"""

    action: Literal["ip", "gps", "manual", "skip"]
    lat: float | None = Field(default=None, ge=-90, le=90)
    lon: float | None = Field(default=None, ge=-180, le=180)
    label: str | None = Field(default=None, max_length=40)


class StackConfirm(BaseModel):
    """对话流技术栈确认卡片的操作：confirm=同意改用 React + Vite / cancel=放弃本次生成。"""

    action: Literal["confirm", "cancel"]


class RouterRequest(BaseModel):
    message: str = Field(min_length=1)
    project_name: str | None = None
    has_app: bool = Field(default=False, description="当前项目是否已有生成过的版本（有版本时的修改诉求优先 build）")
    history: list[str] = Field(default_factory=list, description="最近对话（role: content 形式）")
    location: str | None = Field(default=None, description="用户当前位置的中文标签，如「浙江省杭州市」；未知为空")
    location_declined: bool = Field(default=False, description="用户已明确跳过位置确认：本次不得再请求位置，needs_location 必须为 false")


class ReplyResult(BaseModel):
    """对话型回复（chat / clarify / search）的产物。"""

    content: str
    sources: list[dict] = Field(default_factory=list, description="search 时的来源：[{title,url,site_name,snippet}]")
    queries: list[str] = Field(default_factory=list, description="search 时实际执行的检索词")
    meta: UsageMeta
