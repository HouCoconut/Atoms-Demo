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
    main.py               FastAPI 入口（lifespan 初始化 PG 建表 + Redis、CORS、/health）
    api.py                /api 路由：项目 / 消息→run / SSE / 审批 / 取消 / Mike 直连
    config.py             读取 backend/.env（模型、PostgreSQL、Redis）
    schemas.py            Mike 的结构化输出契约（Plan + Spec）与 API 模型
    db.py                 asyncpg 连接池 + jsonb codec + 启动时执行 schema.sql
    cache.py              Redis：事件 Pub/Sub、项目级运行锁（SET NX EX + Lua 释放）
    sql/schema.sql        projects / messages / runs / steps / events / versions（幂等）
    services/runs.py      Run 编排：落库、状态机、emit_event（写 PG 再推 Redis）、后台执行 Mike
    agents/
      prompts.py          Mike 的 system prompt
      mike.py             主 Agent：deepagents.create_deep_agent + ChatDeepSeek + ToolStrategy
  scripts/
    test_mike.py          Mike CLI 冒烟
    e2e_smoke.py          端到端冒烟（建项目 → SSE → 审批/冲突/取消 → 回放）
  requirements.txt
  .env.example            复制为 .env 填 DEEPSEEK_API_KEY / PostgreSQL / Redis 配置
```

启动（需 PostgreSQL 与 Redis 可达；库不存在时先 `CREATE DATABASE atoms_demo`，表在启动时自动创建）：

```bash
cd backend
python -m pip install -r requirements.txt
cp .env.example .env        # 填 DEEPSEEK_API_KEY 与 POSTGRESQL_* / REDIS_*
python -m uvicorn app.main:app --reload --port 8000
curl http://127.0.0.1:8000/health
# Mike 冒烟：python scripts/test_mike.py "做一个极简待办应用..."
# 全链路冒烟：python scripts/e2e_smoke.py
```

### 数据与事件模型

- **PostgreSQL 是真相源**：`projects / messages / runs / steps / events / versions`；同一项目只允许一个活跃 run
  （路由层 Redis 锁 `atoms:lock:project:{id}` + 数据库部分唯一索引 `uq_active_run_per_project` 双保险）。
- **Redis 只做实时分发**：事件先 `INSERT INTO events` 拿到自增 `id`，再 `PUBLISH atoms:events:{project_id}`；
  SSE 连接「先订阅 → 回放 PG 中 `id > Last-Event-ID` 的历史 → 再消费实时事件并按 id 去重」，断线重连不丢事件，
  多实例部署时任一实例都能推送。
- **Run 状态机**：`queued → planning → waiting_approval → approved | declined`，旁路终态 `cancelled / failed`；
  后续 Alex 接入后继续 `approved → running → verifying → fixing → succeeded`。

### API 一览

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/health` | PG / Redis / 模型配置状态 |
| POST | `/api/projects` | 创建项目 `{name}` → `{id, name, ...}` |
| GET | `/api/projects` / `/{id}` | 列表；详情（含 messages / runs / versions） |
| POST | `/api/projects/{id}/messages` | `{content}` → 202 `{run_id, message_id, status}`；后台异步执行 Mike，同项目并发返回 409 |
| GET | `/api/projects/{id}/stream?after=` | SSE：`id:` + `data:`(JSON 事件)；支持 `Last-Event-ID` / `?after=` 断点续传，15s 心跳 |
| GET | `/api/projects/{id}/events?after=&limit=` | 事件回放（非 SSE） |
| GET | `/api/runs/{id}` | run 详情（含 steps） |
| POST | `/api/runs/{id}/approve` / `decline` / `cancel` | 审批或取消，非法状态 409 |
| POST | `/api/agents/mike/plan` | 直连 Mike（不落库，调试用） |

事件类型：`message.created`、`run.created`、`run.status`、`step.started`、`step.finished`、`card.plan`；
每个事件形如 `{id, project_id, run_id, type, payload, created_at}`。

### Mike（主 Agent）

输入用户需求（可带 `project_name / current_files / current_spec / history` 用于修改场景），
输出 `{ plan: { intent, title, plan[], spec{summary, sections, features, style, acceptance} }, meta{model, elapsed_ms, input_tokens, output_tokens, tool_calls} }`。

- 模型：`deepseek-flash`（`MIKE_MODEL` 可切 `deepseek-v4-pro`），`reasoning_effort=low` 控延迟（默认 high 会明显变慢）
- 结构化输出：`ToolStrategy(MikePlan)`；对 DeepSeek 偶发的函数参数 JSON 尾部多余字符有 `raw_decode` 兜底 + 最多重试 1 次
- 待接入：`Alex` 工程 Agent（写文件 → `versions`）、`Verifier` 校验与自动修复、预览/导出/回滚接口、前端由 Mock 切换到真实 API/SSE
