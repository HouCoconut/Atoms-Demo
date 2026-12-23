# Atoms-Demo

类 Atoms 的多智能体应用生成系统（ROOT 笔试 Demo）。

> 一句话 → **Mike** 规划并产出 Spec → 人工 Approve → **Alex** 写代码 → **Verifier** 校验（有错则触发 Alex 自动修复）→ 预览 → 多轮修改 → 版本回滚 / 导出。

## 目录

```
frontend/          Vue 3 + Vite 工作台（当前为可交互 Mock，视觉与交互完整）
  src/store.js     状态 + Mock 运行引擎（接后端时替换为 API / SSE）
  src/mock/        三个示例产物模板（待办 / 落地页 / 作品集）
docs/
  business-requirements.md   业务需求与用户任务
  mvp-scope.md               V1 功能范围（Agent 决策、状态机、数据模型、时间预算）
  architecture-design.md     扩展性与高并发架构设计（演进用）
```

## 前端启动

```bash
cd frontend
npm install
npm run dev        # http://localhost:5173
npm run build      # 产物在 frontend/dist
```

## 当前已实现的界面与交互（Mock）

- 欢迎页：提示词输入 + 3 个预设（待办 / SaaS 落地页 / 个人作品集）
- 三栏工作台：对话与 Working Process / 预览 / 代码与版本
- 完整状态流：Mike 规划 → Plan + Spec 卡片 → Approve / Decline → Alex 生成 → Verifier 校验 → Version 卡片
- 多轮修改：追问后增量修改并生成新版本
- 延展能力「可见的自动修复回路」：预览工具栏「演示自修复」触发运行时错误 → 校验失败 → Alex 自动修复 → v3 通过
- 版本历史、回滚、导出 HTML、桌面/手机预览尺寸切换、宽屏三栏与移动端适配
- 所有产物为自包含 HTML；真实后端接入后由后端生成，前端仅通过 `/api` 与 `/preview` 消费

## 后续接入后端

`frontend/src/store.js` 中的 `sendMessage / approveRun / declineRun / stopRun / simulateIncident`
将替换为对 `POST /api/projects/{id}/messages`、`GET /api/projects/{id}/stream`(SSE) 等接口的调用；
`activeVersion.html` 改由 `/preview/{project}/{version}/` 提供（iframe 改为 `src`）。

## 后端（FastAPI + deepagents + LangChain + LangGraph）

```
backend/
  app/
    main.py               FastAPI 入口（CORS、/health、/api/agents/mike/plan）
    config.py             读取 backend/.env
    schemas.py            Mike 的结构化输出契约（Plan + Spec）与 API 模型
    agents/
      prompts.py          Mike 的 system prompt
      mike.py             主 Agent：deepagents.create_deep_agent + ChatDeepSeek + ToolStrategy
  scripts/test_mike.py    CLI 冒烟
  requirements.txt
  .env.example            复制为 .env 填 DEEPSEEK_API_KEY
```

启动：

```bash
cd backend
pip install -r requirements.txt
cp .env.example .env        # 填 DEEPSEEK_API_KEY
python -m uvicorn app.main:app --reload --port 8000
# 冒烟：python scripts/test_mike.py "做一个极简待办应用..."
```

当前主 Agent（Mike）：输入用户需求（可带 `project_name / current_files / current_spec / history` 用于修改场景），
输出 `{ plan: { intent, title, plan[], spec{summary, sections, features, style, acceptance} }, meta{model, elapsed_ms, input_tokens, output_tokens, tool_calls} }`。

- 模型：`deepseek-flash`（`MIKE_MODEL` 可切 `deepseek-v4-pro`），`reasoning_effort=low` 控延迟（默认 high 会明显变慢）
- 结构化输出：`ToolStrategy(MikePlan)`；对 DeepSeek 偶发的函数参数 JSON 尾部多余字符有 `raw_decode` 兜底 + 最多重试 1 次
- 待接入：`Alex` 工程 Agent、`Verifier` 校验步骤、项目/运行/事件/版本持久化与 SSE
