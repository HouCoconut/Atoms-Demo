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
    files: dict[str, str] = Field(default_factory=dict, description="最终工作区文本文件（至少含 index.html）")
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
