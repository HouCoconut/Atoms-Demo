# MVP 功能清单（Atoms-Demo）

> 角色范围（已定）：**Mike（规划/协调）+ Emma（需求 Spec，可选搜索）+ Alex（工程）+ Verifier（确定性校验步骤，非角色）**。
> 部署形态：Vue3 静态前端部署公网服务器；FastAPI 后端 + SQLite + 现有本地沙箱运行在本地，经隧道由服务器 Nginx 同源反代 `/api`、`/preview`。
> 目标：面试可演示的完整纵向切片——一句话生成 → 多角色协作 → 预览 → 多轮修改 → 自修复 → 版本回滚。

---

## 一、P0 必做（构成 Demo 闭环，缺一不可）

| ID | 功能 | 说明 | 验收标准 | 预估 |
|---|---|---|---|---|
| F01 | 工作台框架 | 单页三栏：左对话 / 右上预览 / 右代码（可切换 tab）；项目顶栏（名称、版本号、导出） | 1440 与 1280 宽度下布局不破；移动端至少可看对话与预览 | 4h |
| F02 | 项目与预设 | 新建项目、项目列表、删除；3 条预设 prompt 一键填入（落地页 / 待办应用 / 数据看板） | 刷新后项目仍在；预设点选即可发送 | 2h |
| F03 | 流式对话 + Working Process | SSE 推送 token 与事件；左侧时间线实时显示各步骤（Mike 规划中 / Emma 写需求 / Alex 生成中 / 校验中）及状态；首 token < 3s | 断线后刷新可看到该 run 的完整历史与最终状态 | 6h |
| F04 | Mike 规划 + Plan 卡片 | Mike 输出结构化计划（步骤、负责角色、验收标准）→ 渲染 Plan 卡片；用户 Approve 后才继续 | Approve 前后状态可区分；点 Decline 可重新规划（1 次） | 4h |
| F05 | Emma 产出 Spec 卡片 | 输出结构化 Spec：页面区块、功能点、文案要点；以卡片/面板呈现并传给 Alex 作为上下文 | Spec 出现在对话流且被 Alex 实际使用（改 Spec 重跑结果不同） | 3h |
| F06 | Alex 生成代码 | 工具：`write_file / read_file / list_files / run_command`；按模板生成自包含页面（静态 HTML/JS 或 Vite 构建均可，以预览稳定为先） | 给定任一预设 prompt 能产出可交互页面，无外部请求失败 | 8h |
| F07 | 预览服务 | `/preview/{project_id}/{version}/...` 由后端提供静态产物；iframe 内嵌；刷新按钮 + 新窗口打开 | 版本切换后 iframe 1s 内更新；经公网域名可访问，不出现 localhost 地址 | 3h |
| F08 | Verifier 校验与修复循环 | 运行构建/静态检查；从预览页捕获 `window.onerror`、console error、未处理 Promise 回传后端；有错则带上错误日志回到 Alex 修复，最多 2 轮；全部失败则标记失败并展示原因 | 人为注入一个错误，系统能自动修好并生成新版本；日志在 Working Process 可见 | 6h |
| F09 | 多轮修改（核心体验） | 同一会话继续发指令：携带当前版本代码 + 最近对话 + Spec，要求增量修改而非重写；每次修改产生新版本 | “把按钮改成红色并加月付卡片”类指令一次成功且其他区块不丢 | 5h |
| F10 | 版本历史 / 回滚 / 导出 | 版本列表（v1、v2…，标注触发指令与时间）、回滚到任意版本、导出单文件/zip | 回滚后预览立即变；导出 zip 解压可本地直接打开运行 | 3h |
| F11 | 运行控制与失败态 | 停止生成（取消 run）；模型/工具失败时的错误提示与“重试”；超时保护（单 run 上限 5 分钟） | 点停止后 2s 内状态变为已取消，不产生脏版本 | 2h |
| F12 | 联调与部署 | 服务器 Nginx 静态前端 + 反代 `/api`、`/preview`；隧道常驻；SSE 关缓冲 + 心跳；公网 4G 手机实测全流程 | 手机关 Wi-Fi 用蜂窝网络跑通「生成 → 预览 → 修改」 | 4h |
| F13 | 演示资产 | README（架构图 + 取舍 + 演进路线）、3 分钟录屏、演示讲稿（4 个瞬间 + 3 个追问应答） | 录屏可独立播放并覆盖全部 4 个瞬间 | 2h |

**P0 合计约 52 小时**（按 3–5 天节奏，含联调 buffer 需再留 20%）。

---

## 二、P1 加分项（P0 全绿后按此顺序挑做）

| 顺序 | 功能 | 价值 | 预估 |
|---|---|---|---|
| 1 | 评测页：8–10 条固定 prompt 一键批跑，展示成功率 / 平均耗时 / token 成本，并与上次结果对比 | 最高信号：证明你在意质量与回归，不是抽卡 | 5h |
| 2 | 给 Emma 挂 `web_search`（Tavily/Bocha 等外部搜索）+ 结果带来源链接 | 让 Emma 独立成景，演示“搜竞品 → 出 Spec” | 3h |
| 3 | 代码查看：文件树 + Monaco 高亮（只读），Alex 写文件时文件树实时出现 | 增强“真的在写工程”的可信度 | 3h |
| 4 | 命令执行日志面板（build/校验输出折叠展示） | 让自修复过程可被看见 | 2h |
| 5 | 三个模板可选（落地页 / SaaS 仪表盘 / 待办应用） | 提升首次生成成功率与观感 | 3h |
| 6 | 历史版本 diff 高亮 | 讲清“增量修改而非重写” | 3h |
| 7 | 预览设备尺寸切换（桌面/手机） | 演示视觉加分项 | 1h |
| 8 | 简单访问口令（保护公网 demo 站点） | 防无关访问与额度消耗 | 1h |

---

## 三、明确不做（写进 README 的 Out of Scope，答辩时主动讲）

- 账号体系 / 多租户 / 组织权限（单演示账号 + 可选口令）
- 积分与支付计费（仅记录 token 与耗时用于展示）
- 可视化拖拽编辑器（DOM ↔ JSX 双向同步）
- 指令队列 Queue 与断点续跑（停止/重试已有，不做排队）
- Race Mode、Goal 模式、深度研究独立工作流
- Iris / Bob / Sarah / Adrian / David 角色（Bob 能力并入 Mike 的规划摘要；SEO 仅保留“生成时自带 title/meta”的规则）
- 连接器 OAuth 生态（GitHub / Supabase / Stripe / GA4 / GSC / Google Ads）
- 模板社区、Remix、自定义域名发布、GitHub 同步
- 自研沙箱（复用现有本地沙箱，抽象成 `SandboxProvider` 接口留演进口）

---

## 四、最小数据模型（SQLite）

| 表 | 关键字段 | 用途 |
|---|---|---|
| `projects` | id, name, created_at, active_version | 项目 |
| `messages` | id, project_id, role(user/mike/emma/alex/system), content, created_at | 对话与卡片内容（卡片 JSON 存 meta） |
| `runs` | id, project_id, status(queued/planning/waiting_approval/running/verifying/fixing/succeeded/failed/cancelled), trigger_message_id, plan_json, error, tokens_in/out, cost, started_at, ended_at | 一次执行与预算/成本 |
| `steps` | id, run_id, seq, agent, title, status, detail_json, started_at, ended_at | Working Process 时间线 |
| `events` | id, run_id, seq, type, payload_json | 事件流（SSE 重放与审计） |
| `versions` | id, project_id, number, files_dir, summary, parent_version_id, created_at | 版本快照与回滚 |
| `evals`（P1） | id, suite, prompt, project_id, version_id, status, duration_ms, tokens, score, created_at | 评测批跑结果 |

> 关键约束：`runs` 上同项目仅允许一个活跃 run（唯一部分索引）；`events` 以 `(run_id, seq)` 唯一；版本目录只增不改。

---

## 五、Demo 验收（Definition of Done）

在**公网地址、手机蜂窝网络**下，连续完成以下三遍，成功率 ≥ 2/3 视为通过：

1. 选「落地页」预设 → 约 60–90s 内出现 Plan → Approve → 出现可交互预览与 Spec 卡片；
2. 追问“把主按钮改成红色，并加一个三栏价格卡片” → 约 40–60s 内出现 v2，原内容不丢失；
3. 版本面板回滚到 v1 再切回 v2，预览正确；导出 zip 可离线打开；
4. 演示「错误自修复」：注入一段坏代码或错误回调，Working Process 出现校验失败 → 修复 → v3 成功。
