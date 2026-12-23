# Atoms-Demo

类 Atoms 的多智能体应用生成系统（ROOT 笔试 Demo）。

> 一句话 → **Mike** 规划并产出 Spec → 人工 Approve → **Alex** 写代码 → **Verifier** 校验（静态检查 + 预览页运行时错误上报，有错则触发 Alex 自动修复 1 轮）→ 预览 → 多轮修改 → 版本回滚 / 导出 ZIP。

前后端已全链路接入真实环境：**DeepSeek**（Mike / Alex）、**PostgreSQL**（项目、消息、run、步骤、事件、版本）、**Redis**（事件 Pub/Sub 与项目锁），前端不再包含 Mock 引擎或示例模板。

## 目录

```
frontend/                   Vue 3 + Vite 工作台（真实 /api + SSE 驱动）
  src/store.js              状态 + API 调用 + EventSource 事件归约 + 预览错误桥接
  src/components/           TopBar / WelcomeView / ChatPanel / RunCard / PreviewPanel / SidePanel
backend/                    FastAPI + deepagents + LangChain + LangGraph
  app/main.py               lifespan 初始化 PG（建表）+ Redis；CORS；/health
  app/api.py                /api 路由 + /preview 静态产物路由（注入运行时错误上报脚本）
  app/agents/               mike.py（规划）、alex.py（工程）、prompts.py
  app/services/runs.py      run 编排 / 状态机 / 事件 / 版本
  app/services/verifier.py  Verifier 确定性静态校验
  app/db.py, cache.py, config.py, schemas.py
  app/sql/schema.sql        projects / messages / runs / steps / events / versions
  scripts/                  test_mike.py、test_alex.py、e2e_smoke.py
docs/
  business-requirements.md  业务需求与用户任务
  mvp-scope.md              V1 功能范围（Agent 决策、状态机、数据模型、时间预算）
  architecture-design.md    扩展性与高并发架构设计（演进用）
```

## 本地启动

```bash
# 1) 后端（需 PostgreSQL / Redis 可达；库不存在先 CREATE DATABASE atoms_demo，表在启动时自动建）
cd backend
python -m pip install -r requirements.txt
cp .env.example .env              # 填 DEEPSEEK_API_KEY 与 POSTGRESQL_* / REDIS_*
python -m uvicorn app.main:app --reload --port 8000
curl http://127.0.0.1:8000/health

# 2) 前端（Vite 已把 /api、/preview 代理到 127.0.0.1:8000）
cd frontend
npm install
npm run dev                       # http://localhost:5173
npm run build                     # 产物在 frontend/dist

# 3) 冒烟脚本（后端目录下）
python scripts/test_mike.py "做一个极简待办应用"
python scripts/test_alex.py create
python scripts/e2e_smoke.py       # 全链路：规划→审批→生成→自修复→修改→回滚→取消
```

## 已实现的能力（全部走真实后端）

- **欢迎页**：提示词输入 + 3 个预设（待办 / SaaS 落地页 / 个人作品集）；发送即创建项目并进入三栏工作台
- **Mike 规划**：`deepagents + deepseek-flash + ToolStrategy` 输出 `Plan + Spec`，落库为 `runs.plan` 与卡片消息，SSE 推 `card.plan`；新建与修改都停在 `waiting_approval` 等人工 **Approve / Decline**
- **Alex 编码**：`deepagents` 文件工具（`ls / read_file / write_file / edit_file`）在虚拟工作区产出单文件自包含 `/index.html`（无外链、无 localStorage 等沙箱禁用 API）；首版一次写完，修改/修复先读后改
- **Verifier 校验**：确定性静态检查（HTML 结构、script/style 配对、受限存储 API、外部资源）；预览 iframe 注入脚本捕获 `error` 与 `unhandledrejection`，经 `postMessage` 上报后端
- **自动修复闭环（≤1 轮）**：静态检查不过自动进入 `fixing`；运行时错误上报触发同一修复链路（`检测到运行时异常` → `根据错误日志自动修复` → 新版本 → `二次校验` → `succeeded / failed`）；超限返回 409
- **多轮修改**：带上一版文件 + Spec + 最近对话；每轮产出不可变新版本 `v1, v2, ...`
- **预览**：iframe 加载 `/preview/{project}/{version}/index.html`（响应期注入上报脚本，落库文件保持干净）；支持版本切换、桌面/手机尺寸、刷新、新窗口
- **版本 / 导出 / 回滚**：代码与版本面板（行号、复制）、导出 ZIP（`/api/versions/{id}/download`）、回滚同步更新服务端 `active_version_id`
- **实时与恢复**：SSE 事件流（`Last-Event-ID` 断点续传、15s 心跳）；刷新页面后按 `localStorage` 中的项目 id 从后端完整恢复对话、Plan、步骤与版本
- **「演示自修复」按钮**：向当前版本上报一条模拟运行时错误，走与真实报错完全相同的修复链路（不是前端假动画）

## 前端如何消费后端

| SSE 事件 | 前端表现 |
| --- | --- |
| `message.created` | 用户气泡 |
| `run.created` / `run.status` | 运行卡片阶段（规划中 / 等待批准 / 生成中 / 校验中 / 自动修复中 / 已完成 / 已停止 / 失败）与 tokens |
| `step.started` / `step.finished` | Working Process 步骤（含耗时、可展开明细） |
| `card.plan` | Plan + Spec 卡片与 Approve / Decline |
| `card.version` | 版本卡片、预览切换、代码面板、版本列表 |
| `verify.result` | 错误日志框（修复期间展示）与步骤明细 |

- 发送：`POST /api/projects` → `POST /api/projects/{id}/messages`；审批/停止：`POST /api/runs/{id}/approve|decline|cancel`
- 预览错误：iframe 内脚本 `parent.postMessage({source:'atoms-preview', type:'runtime-error', payload})` → 前端 `POST /api/runs/{id}/runtime-errors`
- 导出：`GET /api/versions/{id}/download`；回滚：`POST /api/projects/{id}/rollback`

## 后端设计要点

- **PostgreSQL 是真相源**：`projects / messages / runs / steps / events / versions`；同一项目只允许一个活跃 run（Redis 锁 `atoms:lock:project:{id}` + 部分唯一索引 `uq_active_run_per_project` 双保险）
- **Redis 只做实时分发**：事件先 `INSERT INTO events` 拿到自增 `id`，再 `PUBLISH atoms:events:{project_id}`；SSE 连接「先订阅 → 回放 PG 中 `id > Last-Event-ID` 的历史 → 再消费实时事件并按 id 去重」，断线重连不丢事件，多实例任一节点都能推送
- **Run 状态机**：`queued → planning → waiting_approval → approved → running → verifying → fixing → succeeded`；旁路终态 `declined / failed / cancelled`；修复轮数记录在 `runs.repair_rounds`（上限 `REPAIR_MAX_ROUNDS=1`）
- **版本不可变**：`versions(id, project_id, number, label, summary, files JSONB, run_id, parent_version_id)`；回滚只改 `projects.active_version_id`
- **事件类型**：`message.created`、`run.created`、`run.status`、`step.started`、`step.finished`、`card.plan`、`card.version`、`verify.result`；统一形状 `{id, project_id, run_id, type, payload, created_at}`

### API 一览

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/health` | PG / Redis / 模型配置状态 |
| POST | `/api/projects` | 创建项目 `{name}` |
| GET | `/api/projects` / `/{id}` | 列表；详情（messages、runs 含 steps、versions 含 html） |
| POST | `/api/projects/{id}/messages` | `{content}` → 202 `{run_id, message_id, status}`；后台执行 Mike；同项目并发 409 |
| GET | `/api/projects/{id}/stream?after=` | SSE：`id:` + `data:`(JSON)；支持 `Last-Event-ID` / `?after=` 续传 |
| GET | `/api/projects/{id}/events?after=&limit=` | 事件回放（非 SSE） |
| POST | `/api/projects/{id}/rollback` | `{version_id}` 切换当前版本 |
| GET | `/api/runs/{id}` | run 详情（含 steps） |
| POST | `/api/runs/{id}/approve` / `decline` / `cancel` | 审批：approve 后自动后台生成；非法状态 409 |
| POST | `/api/runs/{id}/runtime-errors` | 预览页上报运行时错误 → 202 `{accepted, repair_round}`；状态不符或超修复上限 409 |
| GET | `/api/versions/{id}` / `/api/versions/{id}/download` | 版本详情；下载 ZIP（干净源码） |
| GET | `/preview/{project_id}/{version_id}/{path}` | 预览产物（HTML 响应期注入错误上报脚本，`no-store`） |
| POST | `/api/agents/mike/plan` | 直连 Mike（不落库，调试用） |

### Agent 说明

- **Mike（Team Leader）**：`deepseek-flash`、`reasoning_effort=low`、`ToolStrategy(MikePlan)`；对 DeepSeek 偶发的函数参数 JSON 尾部多余字符有 `raw_decode` 兜底 + 重试 1 次
- **Alex（Engineer）**：`deepseek-flash`、`reasoning_effort=low`、`max_tokens=8192`；`create_deep_agent` 自带文件工具，产物从 `state["files"]` 提取（缺失时从 `write_file / edit_file` 工具调用参数抢救），要求最后输出一行版本说明
- **Verifier（确定性步骤，非 LLM）**：静态检查见 `services/verifier.py`；运行时错误由预览页上报
- 模型、超时、修复轮数均可在 `backend/.env` 调整（见 `.env.example`）

## 已知边界与后续优先级

- 生成产物限定单文件 `index.html`（无多页路由 / 构建步骤），多文件与框架工程化是后续演进方向
- 运行时校验依赖预览页上报（用户打开预览才触发），无头浏览器端到端校验（Playwright）列为 P1
- 尚未做登录与多租户隔离；高并发演进（执行面独立 Worker、Redis Streams、对象存储、沙箱池）见 `docs/architecture-design.md` 与 `docs/mvp-scope.md`
