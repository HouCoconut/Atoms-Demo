# 类 Atoms 多智能体开发系统：功能地图 · 扩展性 · 高并发架构

> 定位：一句话/一次对话驱动多智能体团队完成「研究 → 规划 → 生成 → 预览 → 迭代 → 发布」的应用生成平台。
> 本文同时给出三个视角：**已实现的 Atoms-Demo（单机 FastAPI + PostgreSQL + Redis）**、**目标线上形态**、以及二者之间的**演进路径**；三者共用同一套抽象，不推倒重来。
>
> **现状对齐（2026-12-23）**：Demo 已不是「SQLite + 进程内队列」——现状是 **FastAPI + PostgreSQL 16（唯一真相源）+ Redis（Pub/Sub 推 SSE、run 锁与轮次锁）**，事件表在 PG、推送走 Redis、run 只允许同项目串行。下文用「现状」标注已落地的实现，其余为演进设计。接口与运行细节以 `README.md` 为准。

---

## 一、应该实现哪些功能

### 1.1 功能地图（按交付优先级）

| 层级 | 功能 | 说明 | 现状（已落地） | 线上目标 |
|---|---|---|---|---|
| 工作台 | 项目/会话 CRUD、预设提示词 | 一个项目 = 一份代码库 + 版本历史 + 对话 | ✅ 会话列表/新建/删除、3 张预设卡 | P0 |
| 工作台 | 对话流：事件流消息、停止/重试、指令排队 Queue | 运行中继续发指令不打断当前步骤，按序执行 | ✅ SSE 推送；停止；失败卡片「重试」（重发原指令）；忙碌时可排队（前端队列，支持暂停/编辑/拖拽排序） | P1 |
| 工作台 | Working Process 时间线 | 每个 Agent 的步骤、工具调用、耗时、token 实时展示 | ✅ 步骤列表 + 耗时 + 可展开详情 + tokens | P0 |
| 工作台 | Plan 卡片（Approve/Decline）、问题卡片、Version 卡片 | 人工在环节点与版本入口 | ✅ Plan+Spec 卡片（新建/修改都需批准）；位置确认卡片；版本卡片 | P0 |
| 工作台 | 三栏布局：对话 / 预览 / 代码 | iframe 预览 + 文件树 + Monaco 代码查看 | ◐ 侧栏 + 对话 + iframe 预览 + 右侧「代码/版本」抽屉（带行号纯文本代码，无文件树/Monaco，因产物是单文件 `index.html`） | P0 |
| 工作台 | 版本面板：历史、diff、回滚、导出 zip、GitHub 同步 | 每轮生成产生一个不可变版本 | ◐ 版本列表 + 回滚 + ZIP 导出接口保留（界面入口已移除）；无 diff / GitHub 同步 | P1 |
| 工作台 | Assets 素材面板、@提及角色、附件上传 | 复用对话中生成的图片/文件 | ❌ | P1 |
| Agent | 单工程 Agent（Alex）：读写文件、执行命令、构建校验 | 基准能力，所有体验的地基 | ✅ `deepagents` 文件工具（read/write/edit/ls）在虚拟工作区产出单文件 `index.html` | P0 |
| Agent | 规划协调（Mike）：拆解、委派、汇总、请求批准 | 多阶段任务由它编排 | ✅ 单次规划调用，输出 `Plan + Spec`，停在 `waiting_approval` | P0 |
| Agent | 意图路由 / 对话回复 / 联网搜索 | 不是所有消息都要生成应用 | ✅ Router（build/chat/search/clarify）+ Responder；`deepseek_web_search` 带来源列表 | P1 |
| Agent | 产品（Emma）：需求澄清、PRD、竞品/需求调研 | 唯一强依赖 web_search 的角色 | ❌（需求能力并入 Mike 的 Plan+Spec） | P1 |
| Agent | 架构（Bob）：技术选型、数据模型、目录结构 | 输出结构化架构决策，供工程 Agent 消费 | ❌ | P2 |
| Agent | 增长：Sarah SEO / Adrian 广告 / David 数据分析 | 依赖页面抓取、SERP、GSC/GA4、Google Ads API | ❌ | P2 |
| Agent | 深度研究（Iris）：多步搜索、网页精读、引用报告 | 独立工作流，锁定为单一角色 | ❌ | P2 |
| Agent | Race Mode：同一提示并行多模型对比择优 | 并行运行 + 并排结果 | ❌ | P2 |
| Agent | Goal 模式：围绕目标自主连续执行 | 需要预算/步数熔断与人工阈值 | ❌ | P2 |
| 验证 | 静态检查 / 运行时 console 错误回灌 / 自动修复（≤N 轮） | **质量护城河**，决定多轮迭代是否可用 | ✅ 确定性静态检查 + 预览注入脚本捕获 `error/unhandledrejection` 回传；修复 ≤1 轮；扩展脚本噪音三层过滤不计轮次 | P0 |
| 验证 | 评测集：固定任务自动跑分（构建通过率、成功率、耗时、token） | 每次改 prompt/模型先跑回归 | ◐ 有冒烟脚本 `backend/scripts/e2e_smoke.py`；固定评测集未做 | P1 |
| 沙箱 | 项目隔离环境：创建、复用、快照、TTL 回收、并发配额 | 生成、构建、校验都发生在这里 | ◐ 产物落 `versions.files`（JSONB），无独立沙箱进程；同项目串行 + 全局一份工作区约束 | P0 |
| 发布 | 预览路由 `/preview/{project}/{version}/`、可选一键发布与自定义域名 | 预览必须浏览器可达（经服务器反代） | ✅ `/preview/{project_id}/{version_id}/index.html`（响应期注入上报脚本）；发布/自定义域名 ❌ | P1 |
| 平台 | 账号、项目隔离、积分/配额（token + 沙箱时长） | 计量是成本控制与商业模式的基础 | ❌（按约定 Demo 不做登录/多租户） | P0 |
| 平台 | 可观测：每次 run 的 trace（LLM/工具 span、耗时、token、成本） | 定位慢与贵，支撑毛利 | ◐ run 级 `tokens_in/out`、`duration_ms`、步骤耗时；无 span 级 trace | P0 |
| 平台 | 连接器（OAuth/MCP：GitHub、Supabase、Stripe、搜索） | 工具生态，按需接入 | ❌（搜索走 DeepSeek 服务端工具） | P2 |
| 平台 | 模板库、Remix、社区画廊 | 内容与增长飞轮 | ❌ | P2 |

### 1.2 一次 run 的核心链路（事件序列）

**现状真实事件序列**（事件名与 backend `emit_event` 一致）：

```
用户消息 POST /api/projects/{id}/messages
  → turn.started(stage=routing) → 位置解析 + 意图路由
     ├─ chat / clarify / search → turn.stage → message.created(assistant)（不建 run、不占生成锁）
     ├─ build → run.created(status=queued, message_id) → turn 结束
     │    → planning：step.started(mike) … step.finished → card.plan
     │    → waiting_approval ──Approve──▶ approved → running(step.started alex … step.finished)
     │                           └─Decline──▶ declined
     │    → verifying（静态检查，verify.result）
     │         ├─ 通过 → card.version → card.suggestion → run.status(succeeded)
     │         └─ 有错 → fixing(≤REPAIR_MAX_ROUNDS) → 再 verifying → succeeded / failed
     └─ 任何异常 → message.failed（或 run.status(failed, error)）
  → 预览页运行时错误 → POST /api/runs/{id}/runtime-errors → 重新进入 fixing 链路（超限 409）
```

**目标形态的事件序列**（更细的流式/多 Agent 版本，用于说明演进方向）：

```
用户消息 → 创建 run(queued) → 入队
  → run.started → 规划(plan.created) → [人工批准 approval.requested/resolved]
  → 循环：step.started → 模型调用(llm.delta...) → 工具调用(tool.called/finished)
           → 产物写入(artifact.created) → step.finished
  → 校验(build / runtime error) → 若有错则进入修复循环(≤N)
  → version.created → run.finished / failed / cancelled
```

要点：
- **一切皆事件**：run 的过程是 append-only 事件流（`events` 表），前端只订阅事件；持久化后可重放、可审计、可断线续传（现状：PG 落库 + Redis Pub/Sub 实时分发，SSE 按 `Last-Event-ID` 续传）。
- **一切产物皆版本**：版本不可变，绑定 `project_id + number`；Agent 交接传的是产物引用（`versions.files` + `runs.plan`）而不是对话全文。
- **人工在环是第一等公民**：Plan 审批（新建与修改都要 Approve）、Decline、停止、失败重试都是状态机里的合法状态，不是补丁。

---

## 二、扩展性设计：用契约代替硬编码

一句话原则：**角色、工具、工作流、沙箱、模型、模板六类扩展点全部面向接口/配置，核心引擎不含任何具体角色或供应商的名字。**（以下 2.1–2.2 为目标设计；现状是三段式角色：Router / Mike / Alex + 确定性 Verifier，见 README。）

### 2.1 六类扩展点

| 扩展点 | 契约（接口/配置） | 新增一个的成本 |
|---|---|---|
| **Agent 角色** | 声明式配置 `AgentSpec`：name/avatar/system_prompt/model_policy/allowed_tools/handoffs/output_schema/budget(max_steps, max_tokens, max_seconds) | 加一条 YAML/DB 记录，不改代码 |
| **工具** | `Tool`：JSON Schema 参数 + async handler + 超时/重试/权限标签；原生兼容 **MCP** 协议 | 写一个函数并注册；外部能力直接接 MCP Server |
| **工作流** | 编排与执行解耦：工作流描述「节点 + 边 + 人工门」，引擎负责调度；内置三种原语：`llm_step` / `tool_step` / `handoff`（+`parallel`、`human_gate`） | 新增流程 = 新增一张流程图，引擎复用 |
| **沙箱** | `SandboxProvider`：create/exec/read_file/write_file/snapshot/destroy/get_url + 资源规格 | 本地实现与云端（E2B/Daytona/容器池）实现可互换 |
| **模型** | `ModelProvider`：chat(messages, tools, stream) → deltas + usage；统一 tool-calling 与流式语义 | 接一个新供应商只加适配器；路由/降级/缓存/计价在网关层 |
| **模板** | `TemplateRegistry`：stack_id → 脚手架文件集 + 构建命令 + 校验命令 + 预览策略 | 新栈一个插件目录 |
| **存储/发布** | `ArtifactStore`（对象存储+Git 快照）、`Publisher`（反代/对象存储/CDN） | 可替换后端不影响上层 |

### 2.2 关键设计决策

1. **双层状态**：控制状态（run/step 记录、审批、配额）进关系库；过程流（事件、工具输出、步骤明细）进 append-only 事件表（现状：同一 PG 库的 `events` 表，按 `project_id + id` 回放）。
2. **工具权限按角色白名单**：`web_search` 只给搜索链路，文件工具只给工程角色；每个工具带 `risk_level`，高风险（写文件、执行命令、外发请求）默认记审计日志。
3. **提示词与代码分离**：Prompt 模板集中在 `agents/`，模型/温度/超时可配（`backend/.env`），改模型不需要改业务代码。
4. **上下文工程组件化**：`ContextBuilder = 项目摘要 + 当前文件 + Spec + 最近消息`，预算化裁剪；不把整个代码库塞窗口。
5. **外部内容一律视为不可信数据**：网页/附件/用户上传内容在 prompt 中用明确边界标记，不让其中的指令改变 Agent 的工具权限或系统指令（Prompt Injection 防护）。
6. **预算硬约束**：每个 run 有 `max_tokens / 超时 / 修复轮数上限`（现状：`ALEX_MAX_TOKENS`、各角色 `*_TIMEOUT_S`、`REPAIR_MAX_ROUNDS=1`），超限进入 `failed` 或 409，而不是无限循环。

### 2.3 目录形态

**目标形态建议**（用于说明演进后的模块边界）：

```
backend/
  app/
    api/            # 路由：projects, chat(SSE), versions, preview, admin
    core/           # 配置、鉴权、事件总线、队列抽象、租约
    domain/         # 实体：Project / Run / Step / Artifact / Version / CreditLedger
    agents/         # AgentSpec 定义与加载器、上下文构建、工具调用循环
    tools/          # 内置工具 + MCP 适配 + 权限标签
    workflows/      # 工作流原语与内置流程（build_v1, modify, research）
    providers/
      models/       # deepseek / openai / anthropic / router
      sandbox/      # local / e2b / ...
      publish/      # local_preview / ...
    runner/         # Worker：消费队列、执行 run、写检查点、发事件
    obs/            # trace、用量与成本计量
```

**现状实际目录**（单进程 FastAPI，按职责分层，便于对照）：

```
backend/app/
  main.py           # FastAPI 入口 + lifespan（建表、连 Redis、启动恢复孤儿 run 与孤锁）
  api.py            # REST + SSE + 预览路由 + 预览注入脚本
  config.py         # .env 配置（Settings）
  db.py / cache.py  # asyncpg 连接池 + schema.sql；Redis（Pub/Sub、run 锁、轮次锁、缓存）
  sql/schema.sql    # PostgreSQL 表结构（幂等）
  services/
    turns.py        # 一轮对话：位置解析 → Router → chat/search/clarify 回复 或 建 run
    runs.py         # run 状态机：Mike 规划 / Alex 生成 / 校验 / 修复 / 审批 / 取消 / 启动恢复
    verifier.py     # 确定性静态检查
    geo.py          # 经纬度反查 / IP 估算城市
  agents/           # router / responder / mike / alex / suggester（deepagents + deepseek）
backend/scripts/    # e2e_smoke.py、test_mike.py、test_alex.py
frontend/src/       # Vue 3：App.vue + components/（TopBar / ChatPanel / PreviewPanel / RunCard / SidePanel / WelcomeView / LocationCard）+ store.js
```

---

## 三、高并发架构设计

### 3.1 先认清瓶颈（Agent 系统的并发特征）

- **长时 IO 密集**：一次 run 几十秒到几十分钟，95% 时间在等模型与等待构建，**绝不能在 API 请求线程里同步执行**（现状：`/messages` 202 立即返回，后台任务执行）；当前单进程用 FastAPI 后台任务，长任务与 API 同进程，这是后续要拆 Worker 的原因。
- **真正的容量瓶颈是外部配额**：模型 RPM/TPM、沙箱并发数、构建 CPU，而不是 Web 框架。
- **每用户并发天然低**、单次成本高：典型峰值是「晚高峰 + 评测批跑」，需要的是**排队与公平性**，不是极限 QPS。
- **状态多且必须可恢复**：Worker 被杀、模型超时、用户关闭页面，run 都要能续上或安全失败（现状：状态每步落 PG；进程重启时 `recover_interrupted_runs` 把孤儿 run 置 failed 并补事件，清理 Redis 孤锁，见 README）。

### 3.2 架构：控制面 / 执行面 / 资源面 三层分离

```
接入层（无状态、可任意扩）
  浏览器 ──HTTPS/SSE──▶ Nginx/SLB ──▶ API 实例 ×N（鉴权、CRUD、创建 run、SSE 网关）
                                      │  提交 run            ▲ 订阅事件
                                      ▼                      │
执行层（异步、按队列深度扩缩）          队列 + 事件总线（Redis Streams → Kafka/NATS）
                                      │ 消费
                                      ▼
                                 Runner 池 ×N ──▶ 模型网关（路由/限流/计量/缓存）
                                      │ 工具调用
                                      ▼
资源层：沙箱池（预热/配额/TTL/快照） · 元数据库(PG) · 对象存储+Git 快照 · 发布/预览
```

**现状对应**（单机版，已用上 3.2 的一半）：

```
浏览器 ──▶ FastAPI（单进程，端口 8000）+ 生产静态 dist（同源）
              │ BackgroundTasks（asyncio）
              ▼
        PostgreSQL 16（projects/messages/runs/steps/events/versions，唯一真相源）
        Redis（PUBLISH atoms:events:{project_id} 推 SSE；atoms:lock:project:* 生成锁；atoms:turn:project:* 轮次锁）
```

### 3.3 核心机制

| 问题 | 方案 | 现状 |
|---|---|---|
| 请求不阻塞 | 发消息只做「校验 → 落 user 消息 → 占轮次锁 → 返回」；执行在后台；SSE 只读事件流 | ✅ `POST /messages` 202 + BackgroundTasks |
| SSE 水平扩展 | SSE 连接不绑定某个 Runner：任一 API 实例订阅事件总线即可推流；配合 `Last-Event-ID` 断线续传；网关对 SSE 关缓冲、长超时、15s 心跳 | ◐ 单机；已是「先订阅 Redis → 回放 PG 中 `id > Last-Event-ID` → 再消费实时事件按 id 去重」的结构，多实例可直接复用；心跳 15s 已有 |
| 同项目串行、跨项目并行 | 同一项目同时只允许一个活跃 run（分布式锁 + 活跃 run 唯一索引）；不同项目充分并行 | ✅ Redis 锁 `atoms:lock:project:{id}` + 部分唯一索引 `uq_active_run_per_project` 双保险；另加轮次锁保证同项目消息串行 |
| 公平与配额 | 租户级令牌桶：并发 run 数上限、每分钟 run 数上限、token 配额；交互式 run 优先于批量评测 | ❌（Demo 不做登录/配额，按约定裸页面开放） |
| Worker 可恢复 | 状态机每一步落库（checkpoint）+ `lease` 租约心跳；Worker 崩溃后任务重新投递并从最近检查点恢复 | ◐ 每步落库 + 实例心跳 / run 归属 + 启动恢复（只收尾归属实例已失联的 run、清对应孤锁，多实例安全）；无租约重投/断点续跑 |
| 幂等 | step 级幂等键 `(run_id, seq)`；副作用工具先落幂等表再执行 | ◐ `steps(run_id, seq)` 自增顺序 + 活跃 run 唯一索引防重复创建 |
| 背压 | 队列深度超阈值：新交互 run 降级排队；批量暂停入队 | ❌（冲突直接 409，由前端队列缓冲用户输入） |
| 沙箱不被打爆 | 全局 + 每机准入信号量；预热池；TTL 回收 | ❌（单文件虚拟工作区，无进程沙箱） |
| 成本与熔断 | 模型网关统一记 usage；单 run 预算硬上限；失败熔断降级 | ◐ run 级 token/耗时统计；超时/修复轮数上限；无多供应商熔断 |
| 多租户隔离 | 沙箱网络隔离、存储按 tenant 前缀、密钥只在服务端 | ❌（单租户 Demo） |

### 3.4 容量估算（Little's Law）

`并发 run 数 ≈ 每秒新 run 数 × 平均 run 时长`

- 例：峰值 2 run/s、平均 2 分钟 → 约 240 并发 run。
- 若每次 run 平均 15 次模型调用、每次约 8k token → 约 29M token/分钟，通常会先撞到模型 TPM 配额。
- 结论：**系统扩容顺序是 模型配额 → 沙箱池 → Runner 数 → API/SSE**；API 节点（4c8g）单实例可承载数千 SSE 长连接，不是瓶颈。
- 以 token 预算而不是用户数来定容量：每租户配额 = 模型池容量 ÷ 活跃租户数 × 公平权重。
- 单机 Demo 的现实瓶颈：一次 run 占住单个 uvicorn 进程的事件循环与项目锁，并发 ≈ 活跃项目数；长任务多时需拆 Worker + 独立队列。

### 3.5 演进路径（Demo → 线上，不改接口）

| 阶段 | 执行 / 队列 | 事件与推送 | 状态存储 | 沙箱 | 规模量级 |
|---|---|---|---|---|---|
| **现状（单机 Demo）** | FastAPI `BackgroundTasks`（asyncio，同进程），同项目串行（Redis 锁 + 唯一索引），无独立队列 | 事件先写 PG `events` 表，再 `PUBLISH atoms:events:{project_id}`；SSE 订阅 → 回放 → 去重 | **PostgreSQL 16**（唯一真相源）+ Redis（Pub/Sub、锁、缓存） | 单文件虚拟工作区（`versions.files` JSONB），无进程沙箱 | 1 机、单用户演示 / 少量并发项目 |
| 小规模线上 | Redis Streams 消费组 + 独立 Worker 进程（API 与执行分离） | 同上（PG 事件表 + Redis 推流），API 可多实例 | PostgreSQL + 对象存储 + 每项目 Git | 独立沙箱节点池，预热 + TTL | 十级并发 run |
| 规模化 | Kafka/NATS 分区队列 + 消费者组；SSE 网关独立部署 | 事件表冷热分层 + 独立事件总线 | PG 读写分离 + 对象存储 | K8s + 微 VM 池（E2B/Daytona 或自建 Firecracker） | 百~千级并发 run，多地域 |

迁移关键：现状已经用 **PG 事件表 + Redis Pub/Sub + 服务层（`services/runs.py`、`services/turns.py`、`cache.py`）** 隔开了状态机与传输；演进时**接口不变**：
- 加队列：把 `BackgroundTasks` 改为投递 Redis Streams，新增 Worker 消费 `run_id` 调同一套 `execute_*_run`（外部行为与事件不变）；
- 多实例：API 已无进程内状态（锁在 Redis、事件在 PG、SSE 走 Pub/Sub），可直接横向扩；
- 换存储/沙箱：只替换 `cache.py` / 产物读写模块，`runs.py` 状态机不动。

### 3.6 可观测与回归（高并发系统的安全带）

- 每个 run 记录：模型、`tokens_in/out`、`duration_ms`、每步耗时与明细、修复轮数（`runs.repair_rounds`）、错误原因；
- 看板四指标：**run 成功率、P95 完成时长、单 run 平均成本、修复循环触发率**；
- 冒烟脚本 `backend/scripts/e2e_smoke.py` 覆盖主链路；模型/prompt 变更对比基线再上线（固定评测集为目标项）。

---

## 四、面试可讲的取舍（一句话版）

- **为什么不是 8 个角色全上**：角色是产品包装，价值在「规划→生成→校验→修复」的闭环；先把闭环做深，再用配置加角色。
- **为什么现状用 PostgreSQL 事件表 + Redis Pub/Sub，而不是一开始就上 Kafka**：单机 Demo 下 Kafka 是纯负债；但事件先落库再广播、SSE 可回放去重、锁放 Redis，这些已经按多实例形态写好，后面只把后台任务换成队列消费，不推倒重来。
- **为什么 Demo 仍然需要真数据库和分布式锁**：进程重启 / 热重载 / 生成中被杀都会留下「活跃 run」卡住项目（唯一索引导致永久 409），所以启动恢复与孤锁清理不是锦上添花，是 Demo 可用性的一部分。
- **高并发的关键不在 Web 层**：是控制面/执行面分离 + 事件驱动 + 租约检查点 + 外部配额（模型/sandbox）治理。
