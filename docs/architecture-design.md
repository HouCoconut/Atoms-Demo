# 类 Atoms 多智能体开发系统：功能地图 · 扩展性 · 高并发架构

> 定位：一句话/一次对话驱动多智能体团队完成「研究 → 规划 → 生成 → 预览 → 迭代 → 发布」的应用生成平台。
> 本文同时给出两个视角：**面试 Demo（单机 + 隧道）** 与 **可演进的线上形态**，两者共用同一套抽象，不推倒重来。

---

## 一、应该实现哪些功能

### 1.1 功能地图（按交付优先级）

| 层级 | 功能 | 说明 | Demo | 线上 |
|---|---|---|---|---|
| 工作台 | 项目/会话 CRUD、预设提示词 | 一个项目 = 一份代码库 + 版本历史 + 对话 | P0 | P0 |
| 工作台 | 对话流：流式消息、停止/重试、指令排队 Queue | 运行中继续发指令不打断当前步骤，按序执行 | P0 | P1 |
| 工作台 | Working Process 时间线 | 每个 Agent 的步骤、工具调用、耗时、token 实时展示 | P0 | P0 |
| 工作台 | Plan 卡片（Approve/Decline）、问题卡片、Version 卡片 | 人工在环节点与版本入口 | P0 | P0 |
| 工作台 | 三栏布局：对话 / 预览 / 代码 | iframe 预览 + 文件树 + Monaco 代码查看 | P0 | P0 |
| 工作台 | 版本面板：历史、diff、回滚、导出 zip、GitHub 同步 | 每轮生成产生一个不可变版本 | P0 | P1 |
| 工作台 | Assets 素材面板、@提及角色、附件上传 | 复用对话中生成的图片/文件 | P1 | P1 |
| Agent | 单工程 Agent（Alex）：读写文件、执行命令、构建校验 | 基准能力，所有体验的地基 | P0 | P0 |
| Agent | 规划协调（Mike）：拆解、委派、汇总、请求批准 | 多阶段任务由它编排 | P0 | P0 |
| Agent | 产品（Emma）：需求澄清、PRD、竞品/需求调研 | 唯一强依赖 web_search 的角色 | P1 | P0 |
| Agent | 架构（Bob）：技术选型、数据模型、目录结构 | 输出结构化架构决策，供工程 Agent 消费 | P2 | P1 |
| Agent | 增长：Sarah SEO / Adrian 广告 / David 数据分析 | 依赖页面抓取、SERP、GSC/GA4、Google Ads API | P2 | P2 |
| Agent | 深度研究（Iris）：多步搜索、网页精读、引用报告 | 独立工作流，锁定为单一角色 | — | P2 |
| Agent | Race Mode：同一提示并行多模型对比择优 | 并行运行 + 并排结果 | P2 | P2 |
| Agent | Goal 模式：围绕目标自主连续执行 | 需要预算/步数熔断与人工阈值 | — | P2 |
| 验证 | 构建 / 类型检查 / Lint / 运行时 console 错误回灌 / 自动修复（≤N 轮） | **质量护城河**，决定多轮迭代是否可用 | P0 | P0 |
| 验证 | 评测集：固定任务自动跑分（构建通过率、成功率、耗时、token） | 每次改 prompt/模型先跑回归 | P1 | P0 |
| 沙箱 | 项目隔离环境：创建、复用、快照、TTL 回收、并发配额 | 生成、构建、校验都发生在这里 | P0 | P0 |
| 发布 | 预览路由 `/preview/{project}/{version}/`、可选一键发布与自定义域名 | 预览必须浏览器可达（经服务器反代） | P0 | P1 |
| 平台 | 账号、项目隔离、积分/配额（token + 沙箱时长） | 计量是成本控制与商业模式的基础 | P1 | P0 |
| 平台 | 可观测：每次 run 的 trace（LLM/工具 span、耗时、token、成本） | 定位慢与贵，支撑毛利 | P1 | P0 |
| 平台 | 连接器（OAuth/MCP：GitHub、Supabase、Stripe、搜索） | 工具生态，按需接入 | — | P2 |
| 平台 | 模板库、Remix、社区画廊 | 内容与增长飞轮 | P2 | P2 |

### 1.2 一次 run 的核心链路（事件序列）

```
用户消息 → 创建 run(queued) → 入队
  → run.started → 规划(plan.created) → [人工批准 approval.requested/resolved]
  → 循环：step.started → 模型调用(llm.delta...) → 工具调用(tool.called/finished)
           → 产物写入(artifact.created) → step.finished
  → 校验(build / runtime error) → 若有错则进入修复循环(≤N)
  → version.created → run.finished / failed / cancelled
```

要点：
- **一切皆事件**：run 的过程是 append-only 事件流，前端只订阅事件；持久化后可重放、可审计、可断线续传。
- **一切产物皆版本**：PRD、架构决策、代码文件、预览版本都绑定 `artifact_id + version`；Agent 交接传的是产物引用而不是对话全文。
- **人工在环是第一等公民**：Plan 审批、追问、取消、重试都是状态机里的合法状态，不是补丁。

---

## 二、扩展性设计：用契约代替硬编码

一句话原则：**角色、工具、工作流、沙箱、模型、模板六类扩展点全部面向接口/配置，核心引擎不含任何具体角色或供应商的名字。**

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

1. **双层状态**：控制状态（run/step 记录、审批、配额）进关系库；过程流（delta、工具输出）进事件存储。二者用同一个 `run_id + seq` 关联，便于重放与排障。
2. **工具权限按角色白名单**：`web_search` 只给 Emma/Sarah/Iris，`bash` 只给工程角色；每个工具带 `risk_level`，高风险（写文件、执行命令、外发请求）默认记审计日志。
3. **提示词与代码分离**：Prompt 模板版本化存放，支持 A/B 与回归评测；改提示词不需要发版。
4. **上下文工程组件化**：`ContextBuilder = 项目摘要 + 产物索引 + 相关文件检索(grep/embedding) + 最近消息`，预算化裁剪；不把整个代码库塞窗口。
5. **外部内容一律视为不可信数据**：网页/附件/用户上传内容在 prompt 中用明确边界标记，不让其中的指令改变 Agent 的工具权限或系统指令（Prompt Injection 防护）。
6. **预算硬约束**：每个 run 有 `max_steps / max_tokens / max_wall_time / max_cost`，超限进入 `budget_exceeded` 而不是无限循环。

### 2.3 目录形态建议（后端）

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

---

## 三、高并发架构设计

### 3.1 先认清瓶颈（Agent 系统的并发特征）

- **长时 IO 密集**：一次 run 几十秒到几十分钟，95% 时间在等模型与等待构建，**绝不能在 API 请求线程里同步执行**。
- **真正的容量瓶颈是外部配额**：模型 RPM/TPM、沙箱并发数、构建 CPU，而不是 Web 框架。
- **每用户并发天然低**、单次成本高：典型峰值是「晚高峰 + 评测批跑」，需要的是**排队与公平性**，不是极限 QPS。
- **状态多且必须可恢复**：Worker 被杀、模型超时、用户关闭页面，run 都要能续上或安全失败。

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

### 3.3 核心机制

| 问题 | 方案 |
|---|---|
| 请求不阻塞 | 发消息只做「校验 → 建 run(queued) → 入队 → 返回 run_id」；执行全在 Runner；SSE 只读事件流 |
| SSE 水平扩展 | SSE 连接不绑定某个 Runner：任一 API 实例订阅事件总线即可推流；配合 `Last-Event-ID` 断线续传；网关对 SSE 关缓冲、长超时、15s 心跳 |
| 同项目串行、跨项目并行 | 队列按 `project_id` 分区/哈希，同一项目同时只允许一个活跃 run（分布式锁 + 活跃 run 唯一索引）；不同项目充分并行 |
| 公平与配额 | 租户级令牌桶：并发 run 数上限、每分钟 run 数上限、token 配额；交互式 run 优先于批量评测 |
| Worker 可恢复 | 状态机每一步落库（checkpoint）+ `lease` 租约心跳；Worker 崩溃后租约过期，任务重新投递并从最近检查点恢复 |
| 幂等 | step 级幂等键 `(run_id, step_no)`；副作用工具（写文件/发布/扣费）先落幂等表再执行，避免重投导致重复扣费 |
| 背压 | 队列深度超阈值：新交互 run 降级排队并返回排位；批量任务暂停入队；宁可排队也不雪崩 |
| 沙箱不被打爆 | 全局 + 每机准入信号量；预热池复用；空闲 TTL 自动休眠/回收；每项目 cgroup 限额；用完即销毁或快照 |
| 成本与熔断 | 模型网关统一记 usage；单 run 预算硬上限；同模型失败熔断降级到备用供应商；上下文缓存减少重复输入 |
| 多租户隔离 | 沙箱网络隔离、存储按 tenant 前缀与权限校验；密钥只在服务端、日志脱敏 |

### 3.4 容量估算（Little's Law）

`并发 run 数 ≈ 每秒新 run 数 × 平均 run 时长`

- 例：峰值 2 run/s、平均 2 分钟 → 约 240 并发 run。
- 若每次 run 平均 15 次模型调用、每次约 8k token → 约 29M token/分钟，通常会先撞到模型 TPM 配额。
- 结论：**系统扩容顺序是 模型配额 → 沙箱池 → Runner 数 → API/SSE**；API 节点（4c8g）单实例可承载数千 SSE 长连接，不是瓶颈。
- 以 token 预算而不是用户数来定容量：每租户配额 = 模型池容量 ÷ 活跃租户数 × 公平权重。

### 3.5 演进路径（Demo → 线上，不改接口）

| 阶段 | 队列/事件 | 状态存储 | 沙箱 | 规模量级 |
|---|---|---|---|---|
| Demo（现状：本地+隧道） | 进程内 asyncio 队列 + SQLite 事件表（内存事件总线推 SSE） | SQLite + 本地文件快照 | 现有本地沙箱，进程池信号量限流 | 1 机、单用户演示 |
| 小规模线上 | Redis Streams + Redis Pub/Sub 推 SSE；单机多 Worker 进程 | PostgreSQL + 对象存储 + 每项目 Git | 独立沙箱节点池，预热 + TTL | 十级并发 run |
| 规模化 | Kafka/NATS 分区队列 + 消费者组；SSE 网关独立部署 | PG 读写分离 + 事件表冷热分层 | K8s + 微 VM 池（E2B/Daytona 或自建 Firecracker） | 百~千级并发 run，多地域 |

迁移关键：从第一天起就用 **`RunService` / `EventBus` / `Queue` / `SandboxProvider` 四个接口**写业务，Demo 用 SQLite+进程内实现，线上换 Redis/PG/Kafka 只替换实现类。

### 3.6 可观测与回归（高并发系统的安全带）

- 每个 run 一棵 trace：LLM 调用（模型、token、延迟、是否缓存）、工具调用、构建耗时、重试次数；
- 看板四指标：**run 成功率、P95 完成时长、单 run 平均成本、修复循环触发率**；
- 评测集每日定时批跑，模型/prompt 变更必须对比基线才能上线。

---

## 四、面试可讲的取舍（一句话版）

- **为什么不是 8 个角色全上**：角色是产品包装，价值在「规划→生成→校验→修复」的闭环；先把闭环做深，再用配置加角色。
- **为什么 Demo 用进程内队列 + SQLite**：单用户演示下引入 Kafka 是负债；但接口按线上形态抽象，替换成本为零。
- **高并发的关键不在 Web 层**：是控制面/执行面分离 + 事件驱动 + 租约检查点 + 外部配额（模型/sandbox）治理。
