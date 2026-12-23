# V1 范围定义（ROOT 笔试 · 6–8 小时版）

> 目标：交付「可测试在线链接 + 公开 GitHub 仓库 + 说明文档」的 Atoms-Demo。
> 核心闭环：一句话 → Mike 规划 → 人工批准 → Alex 生成 → 预览 → 多轮修改 → 校验 / 自修复 → 版本回滚 / 导出。
> 延展能力（选定的唯一亮点）：**可见的自动修复回路**——预览运行时错误回传 → Alex 自动修复 → 新版本 → 重新校验。
>
> **现状对齐（2026-12-23）**：本文档已按当前仓库实现校对——存储是 **PostgreSQL 16 + Redis**（不是 SQLite），事件表列 `id` 自增（`Last-Event-ID` 续传），不再有 `/retry` 接口（失败重试由前端重发原指令实现）。标注 ✅/◐/❌ 的是「现已实现 / 部分实现 / 未做」；实现细节以 `README.md` 为准。

---

## 一、Agent 决策：3 个 LLM 环节 + 1 个系统步骤

| 角色 | 形态 | 职责 | 工具 | 关键产出 |
|---|---|---|---|---|
| **Router / Responder** | LLM（`deepseek-flash`） | 判断意图 `build / chat / search / clarify`；chat/clarify 直接回复，search 走 `deepseek_web_search` 带来源 | 搜索（服务端工具） | `route.decided` 事件；assistant 消息（`meta.intent / sources`） |
| **Mike** | 真 Agent（单次规划调用，无工具） | 理解意图（新建/修改）、拆解计划、产出结构化 Spec（页面区块 / 功能点 / 设计风格 / 验收标准） | 无 | `Plan+Spec` JSON → 渲染为卡片，落 `runs.plan` + 卡片消息 |
| **Alex** | 真 Agent（带工具循环） | 写代码、改代码、修复错误；新建时一次写出完整 `index.html`，修改/修复时先读后改 | `write_file` / `read_file` / `edit_file` / `ls`（deepagents 虚拟文件工具） | 版本文件（单文件自包含 `index.html`）→ Version 卡片 |
| **Verifier** | 系统步骤（非角色、非 LLM） | 确定性静态检查 + 预览运行时错误采集；不通过则触发 Alex 修复（≤1 轮） | 无 | `verify.result` 事件（通过 / 错误列表） |
| **Suggester** | LLM（`deepseek-flash`，异步） | 版本产出后生成一句 ≤30 字的下一步修改建议 | 无 | `versions.suggestion` → SSE `card.suggestion` |

明确不做：Emma/Bob/Iris/Sarah/Adrian/David 独立角色、可视化拖拽编辑器、Race/Goal 模式、连接器 OAuth、账号/登录/计费/多租户、模板社区、发布自定义域名、GitHub 同步。

### Agent 预算与模型（现状配置见 `backend/.env.example`）

| 项 | 约束 |
|---|---|
| Router | `MIKE/ROUTER_TIMEOUT_S=45`；输出 `RouteDecision {intent, reason, queries[], needs_location}`；位置未知且问题依赖位置时 `needs_location=true`（走位置确认卡片） |
| 对话回复 | `chat_reply` / `clarify_reply` 直接生成；`REPLY_TIMEOUT_S=60` |
| 联网搜索 | 直接 `POST {DEEPSEEK_BASE_URL}/chat/completions` 带 `tools:[deepseek_web_search]`；`SEARCH_TIMEOUT_S=60`，来源上限 `SEARCH_MAX_SOURCES=6` |
| Mike 调用 | 1 次/run，输出严格 JSON（`raw_decode` 兜底 + 重试 1 次）；`temperature=0.1`、`reasoning_effort=low`、超时 120s |
| Alex 调用 | `deepagents` 工具循环；`max_tokens=8192`、`temperature=0.2`、超时 180s；新建单次写 `index.html`，修改/修复先读后改 |
| 修复调用 | ≤`REPAIR_MAX_ROUNDS=1` 轮，携带当前文件 + 错误日志 + 原指令；启动恢复中断的 run 不自动续跑而是置 `failed` 可重试 |
| 建议生成 | 版本成功后异步，`SUGGEST_TIMEOUT_S=25`；失败静默跳过 |
| 模型路由 | 环境变量可配；默认 `deepseek-flash`（速度优先），质量要求高时可切 `deepseek-v4-pro` |
| 计量 | 每次 run 记录 `tokens_in/out`、`duration_ms`；chat/search 的用量记在 assistant 消息 `meta` |

### 结构化契约（核心 JSON）

Mike 输出：
```json
{
  "intent": "create | modify",
  "title": "页面/应用标题",
  "plan": [{ "title": "步骤名", "owner": "alex", "detail": "要做什么" }],
  "spec": {
    "summary": "一句话产品说明",
    "sections": [{ "name": "Hero", "goal": "目的", "blocks": ["headline", "cta"] }],
    "features": ["可交互功能点"],
    "style": { "vibe": "modern-minimal", "palette": "深色+荧光绿", "font": "sans" },
    "acceptance": ["可验证的验收点"]
  }
}
```

Router 输出：
```json
{ "intent": "build | chat | search | clarify", "reason": "...", "queries": ["..."], "needs_location": false }
```

Alex 工具：
```json
write_file(path, content)   // 新建/覆盖产物
read_file(path)             // 修改/修复前读取
edit_file(path, old, new)   // 增量修改
ls()                        // 查看当前版本文件
```

---

## 二、V1 功能清单（按演示链路排序）

| 编号 | 功能 | 说明 | 优先级 | 现状 |
|---|---|---|---|---|
| V01 | 单页工作台 | 左侧栏（历史会话/新建对话）+ 对话列（可拖拽调宽）+ 预览区 + 右侧「代码/版本」抽屉；移动端（≤860px）隐藏侧栏，页签切换「对话 / 预览 N / ＋新建」 | P0 | ✅ |
| V02 | 预设 prompt | 欢迎页 3 张示例卡：极简待办应用 / SaaS 落地页 / 个人作品集，点选直接发送 | P0 | ✅ |
| V03 | 对话 + SSE 事件流 | 发消息走「位置解析 → 意图路由」；build 建 run 规划，chat/search/clarify 直接回助手消息；SSE 断线按 `Last-Event-ID` 补齐 | P0 | ✅ |
| V04 | Working Process 时间线 | 每一步展示：角色（Mike/Alex/Verifier）、标题、状态（进行中/完成/失败）、耗时；工具调用与错误明细可折叠；顶部 tokens 与总耗时 | P0 | ✅ |
| V05 | Plan + Spec 卡片 + Approve | Mike 产出后渲染计划与 Spec 卡片；**新建与修改都停在此处等人工 Approve**；Decline 直接结束本轮（`declined`），不自动重规划 | P0 | ✅ |
| V06 | 新建生成 | Approve 后 Alex 写文件，产出 v1，自动切到预览并生成「下一步修改建议」 | P0 | ✅ |
| V07 | 预览服务 | `/preview/{project}/{version}/index.html` 静态托管 + 响应期注入错误上报脚本；工具条：版本下拉 / 版本 pill / 代码 / 版本 / 刷新 / 新窗口 | P0 | ✅ |
| V08 | 多轮修改 | 继续发消息 → Router 判 build → Mike 产出**修改计划** → **Approve** → Alex 读旧文件增量修改 → 新版本 | P0 | ✅（与 V05 一致，修改同样需要批准） |
| V09 | Verifier + 自动修复回路（延展能力） | 静态检查 + 预览 `error`/`unhandledrejection` 回传；有错则 `fixing`（≤1 轮）→ 再校验 → `succeeded / failed`；浏览器扩展脚本噪音（`*-extension://`、MetaMask）三层过滤不计轮次；超限 409 静默 | P0 | ✅ |
| V10 | 版本历史 + 回滚 | 版本下拉 + 版本抽屉（摘要、时间、大小、源版本）；点击切换当前版本并同步服务端 `active_version_id`（后续修改基于当前版本） | P0 | ✅ |
| V11 | 导出 | `GET /api/versions/{id}/download` 下载单文件 `index.html`（ZIP 接口保留）；**界面上的导出入口已移除** | P0 | ◐ 仅接口 |
| V12 | 运行控制 | 停止生成（cancel run）；失败卡片「重试」（重发触发该 run 的原始指令）；服务重启中断的 run 启动时标记 failed 并补事件；单 run 各阶段超时 | P0 | ✅ |
| V13 | 代码查看 | 右侧「代码」抽屉：带行号只读 `index.html`，随版本切换；顶部「复制」（非 HTTPS 自动降级 `execCommand`，仍失败提示手动复制）；无文件树/语法高亮（产物是单文件） | P1 | ✅（简化版） |
| V14 | 评测脚本（第二延展，加分） | 固定 5 条 prompt 跑分并出 `docs/eval-report.md` | P1 | ❌（仅有冒烟脚本 `backend/scripts/e2e_smoke.py`） |
| V15 | 体验细节 | 空态、加载/思考气泡、顶部错误条、移动端页签、禁用重复发送、队列面板、消息队列（忙碌时 Return 排队，支持暂停/编辑/拖拽排序/发送） | P0 | ✅ |
| V16 | 意图路由 + 对话 / 搜索 / 澄清 | 非生成类消息不建 run：chat 直接答、search 带来源、clarify 反问；不占生成锁 | P1 | ✅ |
| V17 | 位置确认卡片 | 依赖位置的问题先在对话流里出卡片（IP 估算城市 / 浏览器精确定位 / 手动输入 / 不用了），确认后按同一消息重放 | P1 | ✅ |
| V18 | 会话列表管理 | 历史会话（最近活跃倒序前 50）、当前高亮、折叠标题、点两次确认删除（级联删消息/run/版本，生成中 409） | P1 | ✅ |

不做：账号/登录（入口直接进工作台、裸页面开放）、多租户、计费、深度研究、SEO/广告/数据分析 Agent、连接器、模板社区、自定义域名发布、GitHub 同步、固定评测集。

---

## 三、一次 run 的状态机与事件

```
POST /api/projects/{id}/messages
  └─ 位置解析 + Router
       ├─ chat / search / clarify → message.created(assistant)
       └─ build → run.created(queued) → planning(Mike)
            → waiting_approval ──Approve──▶ approved → running(Alex)
            │                       └─Decline──▶ declined
            → verifying(Verifier) ──通过──▶ succeeded
                 │ 有错
                 ▼
               fixing(Alex, ≤REPAIR_MAX_ROUNDS) → verifying(二次校验) → succeeded / failed
旁路终态：failed（模型/解析/超时/重启中断）、cancelled（用户停止）、declined（用户拒绝）
```

`runs.status` 取值：`queued / planning / waiting_approval / approved / running / verifying / fixing / succeeded / failed / cancelled / declined`；同一项目同一时刻只允许一个活跃 run（`uq_active_run_per_project` 部分唯一索引 + Redis 锁 `atoms:lock:project:{id}`）。

事件（`events` 表 append-only，`id BIGSERIAL`，实时经 Redis `atoms:events:{project_id}` 推送，SSE 的 `id:` 即事件 id）：

| 事件 | 说明 |
|---|---|
| `turn.started` / `turn.stage` | 一轮消息开始（路由/搜索/澄清/回答阶段） |
| `route.decided` | 意图判定结果 `{intent, reason, queries}` |
| `message.created` | 新消息：user / assistant（回复）/ card（位置确认卡片） |
| `message.failed` | 路由或回复失败（含原因） |
| `run.created` / `run.status` | run 创建与状态变化（含 `tokens`、`error`、修复轮次 `round`） |
| `step.started` / `step.finished` | 步骤开始/结束（含 agent、标题、明细、状态） |
| `card.plan` | Plan + Spec 卡片 |
| `card.version` | 新版本产出 |
| `card.suggestion` | 版本完成后的下一步修改建议 |
| `card.location` | 位置确认卡片状态变化（确认/跳过/过期） |
| `verify.result` | 校验结果（通过与否、错误列表） |

接口一览（现状；完整参数说明见 README）：

- `POST /api/projects` / `GET /api/projects` / `GET /api/projects/{id}` / `DELETE /api/projects/{id}`
- `POST /api/projects/{id}/messages` → 202 `{turn_id, message_id, status:"routing"}`
- `GET  /api/projects/{id}/stream` → SSE（`Last-Event-ID` 或 `?after=` 续传；`GET /api/projects/{id}/events` 非 SSE 回放）
- `POST /api/runs/{id}/approve` / `decline` / `cancel`（无独立 `/retry`：失败重试由前端重发原指令）
- `POST /api/runs/{id}/runtime-errors` ← 预览 iframe 回传（响应期注入捕获脚本）
- `GET  /preview/{project_id}/{version_id}/{path}` → 静态产物（HTML 注入上报脚本、`no-store`）
- `POST /api/projects/{id}/rollback` `{version_id}`
- `GET  /api/versions/{id}` / `GET /api/versions/{vid}/download` → 源码 / ZIP
- 位置：`POST /api/location-cards/{card_id}/confirm`、`POST /api/projects/{id}/location/request`、`GET /api/geo/reverse`、`GET /api/geo/ip`
- 调试：`GET /health`、`POST /api/agents/mike/plan`

---

## 四、数据模型（PostgreSQL 16，`backend/app/sql/schema.sql` 幂等建表）

| 表 | 字段 |
|---|---|
| `projects` | id (uuid), name, active_version_id, created_at |
| `messages` | id (uuid), project_id, role (`user / assistant / card`), content, meta (jsonb：意图/来源/位置/卡片状态等), created_at |
| `runs` | id (uuid), project_id, status, intent (`create / modify`), trigger_message_id, model, tokens_in, tokens_out, duration_ms, plan (jsonb), repair_rounds (int, 默认 0), error, created_at, ended_at |
| `steps` | id (uuid), run_id, seq, agent (`mike / alex / verifier`), title, status (`running / done / failed`), detail (jsonb), started_at, ended_at |
| `events` | id (bigserial), project_id, run_id (可空), type, payload (jsonb), created_at |
| `versions` | id (uuid), project_id, number, label, files (jsonb), summary, run_id, parent_version_id, suggestion, created_at；唯一 `(project_id, number)` |

约束与机制：
- 同项目仅一个活跃 run：`CREATE UNIQUE INDEX uq_active_run_per_project ON runs(project_id) WHERE status IN ('queued','planning','waiting_approval','approved','running','verifying','fixing')`；
- Redis：`atoms:lock:project:{project_id}`（生成锁，值为 run_id）、`atoms:turn:project:{project_id}`（轮次锁，防并发消息）、`atoms:events:{project_id}`（Pub/Sub 频道）、地理反查缓存；
- 版本只增不改（回滚只改 `projects.active_version_id`）；预览直接读 `versions.files['index.html']`；
- 进程启动时做恢复：按实例心跳（`atoms:instance:{id}`）与 run 归属（`atoms:runowner:{run_id}`）判断，只把「归属实例已失联」的活跃 run 置 `failed` 并补 `step.finished` + `run.status` 事件，清理值已无效的生成锁与持有实例已失联的轮次锁；多实例 / 多 Worker 下不会互相误杀。

---

## 五、AI 辅助下的时间预算（6–8 小时，含增量）

| 时段 | 目标 |
|---|---|
| 0:00–0:30 | 范围冻结、仓库/骨架、**先把可访问地址部署上线** |
| 0:30–1:30 | 后端基座：PostgreSQL + Redis、projects/messages/events 表、SSE 推送与重放、读写锁 |
| 1:30–3:00 | Mike/Alex 调用与工具循环、预览静态路由、版本落库 |
| 3:00–4:00 | 前端三栏、对话流、Working Process、Plan/Spec 与 Version 卡片 |
| 4:00–5:00 | Approve/Decline、多轮修改、版本回滚、停止/重试 |
| 5:00–6:00 | **自修复回路**：iframe 错误捕获 → 回传 → 修复 → 新版本 → 校验通过 |
| 6:00–7:00 | 预设 prompt、空态/加载/错误态、移动端适配、4G 真机全链路实测 |
| 7:00–8:00 | README、录屏、提交文档副本、链接检查（评测脚本可选） |

冻结策略：6:00 前达到「可提交状态」并打 tag；之后增量只做加法，出问题立即回滚。

---

## 六、验收（向评审证明"不是 PoC"）

在公网地址、手机蜂窝网络下连续完成：

1. 点「极简待办应用」预设 → Mike 规划卡片出现 → Approve → 60–90s 内出可交互预览（v1）；
2. 追问「改成深色主题并把输入框固定在底部」→ Mike 修改计划 → Approve → 40–60s 内出 v2，原有功能不丢；
3. 预览页触发运行时错误（或静态校验不过）→ 时间线出现「校验失败 → 修复中 → 校验通过」并生成 v3；超 1 轮则标记失败，失败卡片可点「重试」用原指令重跑；
4. 版本切回 v1 → 预览正确；切回 v3 → 抽屉里可复制代码、可下载源码（ZIP 接口）；
5. 刷新页面（或重启后端）→ 历史对话、卡片、版本列表完整恢复；被重启中断的 run 显示失败原因而不是一直转圈。
