# V1 范围定义（ROOT 笔试 · 6–8 小时版）

> 目标：8 小时内交付「可测试在线链接 + 公开 GitHub 仓库 + 说明文档」的 Atoms-Demo。
> 核心闭环：一句话 → Mike 规划 → 人工批准 → Alex 生成 → 预览 → 多轮修改 → 校验 / 自修复 → 版本回滚 / 导出。
> 延展能力（选定的唯一亮点）：**可见的自动修复回路**——预览运行时错误回传 → Alex 自动修复 → 新版本 → 重新校验。

---

## 一、Agent 决策：2 个真 Agent + 1 个系统步骤

| 角色 | 形态 | 职责 | 工具 | 关键产出 |
|---|---|---|---|---|
| **Mike** | 真 Agent（单次规划调用，无工具） | 理解意图（新建/修改）、拆解计划、产出结构化 Spec（页面区块 / 功能点 / 设计风格 / 验收标准） | 无 | `Plan+Spec` JSON → 渲染为卡片 |
| **Alex** | 真 Agent（带工具循环） | 写代码、改代码、修复错误；新建时从模板结构出发，修改时读现有文件做增量改动 | `write_file` / `read_file` / `list_files` | 版本文件（`index.html` 等）→ Version 卡片 |
| **Verifier** | 系统步骤（非角色、非 LLM） | 静态检查 + 预览运行时错误采集；不通过则触发 Alex 修复（≤1 轮） | 无 | 校验结果事件（通过 / 错误列表） |

明确不做（写进 README "Out of Scope"）：
- ❌ Emma 独立角色（需求能力并入 Mike 的 Plan+Spec，不再单设头像）
- ❌ Bob（架构/选型）、Iris（深度研究）、Sarah（SEO）、Adrian（广告）、David（数据分析）
- ❌ 可视化拖拽编辑器、Race/Goal 模式、连接器 OAuth、计费/账号/多租户、模板社区、发布自定义域名
- ⏸ web_search：不进 V1（时间富余且 key 就绪时作为可选加分，只挂给 Mike）

### Agent 预算与模型

| 项 | 约束 |
|---|---|
| Mike 调用 | 1 次/run，输出严格 JSON（解析失败重试 1 次）；`temperature=0.2` |
| Alex 调用 | 工具循环 ≤5 步；新建时 1 次写文件（单文件自包含 HTML/CSS/JS）；修改时按需 `read_file` + `write_file` |
| 修复调用 | ≤1 轮（可配置 2），携带：当前文件 + 错误日志 + 原指令 |
| 模型路由 | 环境变量可配；默认 `deepseek-flash`（速度优先），若 JSON 不稳/质量差则 Mike 切 `deepseek-v4-pro` |
| 计量 | 每次 LLM 调用记录 tokens in/out、耗时 → run 维度汇总展示 |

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

Alex 工具：
```json
write_file(path: string, content: string)  // 唯一副作用工具
read_file(path: string)                    // 修改/修复前读取
list_files()                               // 查看当前版本文件
```

---

## 二、V1 功能清单（按演示链路排序）

| 编号 | 功能 | 说明 | 优先级 |
|---|---|---|---|
| V01 | 单页工作台 | 首页即工作台：左对话 420px / 中预览 / 右代码（或 tab 切换）；顶栏项目名 + 新建 | P0 |
| V02 | 预设 prompt | 首屏 3 张示例卡：极简待办应用 / SaaS 落地页 / 个人作品集，点选填入 | P0 |
| V03 | 对话 + SSE 事件流 | 发消息创建 run，SSE 实时推送；刷新/重连按 `Last-Event-ID` 补齐 | P0 |
| V04 | Working Process 时间线 | 每一步展示：角色（Mike/Alex/Verifier）、标题、状态（进行中/完成/失败）、耗时；工具调用与校验错误可折叠查看 | P0 |
| V05 | Plan + Spec 卡片 + Approve | Mike 产出后渲染计划与 Spec 卡片；点 **Approve** 才进入生成；点 Decline 则重新规划（1 次） | P0 |
| V06 | 新建生成 | Approve 后 Alex 写文件，产出 v1，自动切到预览 | P0 |
| V07 | 预览服务 | `/preview/{project}/{version}/index.html` 静态托管 + iframe 内嵌；工具栏：刷新、新窗口打开 | P0 |
| V08 | 多轮修改 | 继续发消息 → Mike 产出修改计划（自动继续，不再拦 Approve）→ Alex 读旧文件增量修改 → 新版本 | P0 |
| V09 | Verifier + 自动修复回路（延展能力） | 预览页注入错误捕获，`onerror`/`unhandledrejection` 回传；若有错：时间线出现「校验失败(错误列表) → Alex 修复中 → 新版本 → 校验通过」；最多 1 轮，仍失败则如实标记 | P0 |
| V10 | 版本历史 + 回滚 | 版本下拉（v1/v2… + 摘要 + 时间）；点击切换预览与当前版本（后续修改基于所选版本） | P0 |
| V11 | 导出 | 下载当前版本 zip（或单文件 index.html） | P0 |
| V12 | 运行控制 | 停止生成（取消 run）、失败提示 + 重试、单 run 超时 120s | P0 |
| V13 | 代码查看 | 文件树 + 只读高亮代码，随版本切换 | P1（有余力） |
| V14 | 评测脚本（第二延展，加分） | `scripts/eval.py`：5 条固定 prompt 跑通后端，输出成功率 / 平均耗时 / 平均 tokens → `docs/eval-report.md` | P1（有余力） |
| V15 | 体验细节 | 空态、骨架屏/加载态、错误 toast、移动端 tab 切换、禁用重复发送 | P0 |

不做：账号/登录（入口直接进工作台）、多租户、计费、Queue 排队、深度研究、SEO/广告/数据分析 Agent、连接器、模板社区、自定义域名发布、GitHub 同步。

---

## 三、一次 run 的状态机与事件

```
queued → planning(Mike) → waiting_approval ──Approve──▶ running(Alex)
                                 ▲                          │
                                 └──Decline(重规划1次)       ▼
                                                     verifying(Verifier)
                                                       │ 通过    │ 有错
                                                       ▼         ▼
                                                   succeeded ◀── fixing(Alex, ≤1轮) → verifying(二次)
失败分支：failed（模型/解析/超时）、cancelled（用户停止）
```

事件类型（`events` 表 append-only，SSE 按 `seq` 推送）：
`run.started` / `step.started` / `step.finished` / `message.delta`(可选流式) / `card.plan` / `card.version` / `verify.result` / `run.finished`

关键交互事件接口：
- `POST /api/projects/{id}/messages` → 建 user message + run(queue) → 返回 `run_id`
- `GET  /api/projects/{id}/stream` → SSE（`id: seq`，支持 `Last-Event-ID` 重放）
- `POST /api/runs/{id}/approve` / `decline` / `cancel` / `retry`
- `POST /api/runs/{id}/runtime-errors` ← 预览 iframe 回传（`?capture=1&run_id=` 注入捕获脚本）
- `GET  /preview/{project_id}/{version_id}/...` → 静态产物
- `POST /api/projects/{id}/rollback` {version_id}
- `GET  /api/versions/{vid}/download` → zip

---

## 四、最小数据模型（SQLite）

| 表 | 字段 |
|---|---|
| `projects` | id, name, active_version_id, created_at |
| `messages` | id, project_id, role(user/assistant/card), content, meta_json, created_at |
| `runs` | id, project_id, status, intent, trigger_message_id, model, tokens_in, tokens_out, duration_ms, error, created_at |
| `steps` | id, run_id, seq, agent(mike/alex/verifier), title, status, detail_json, started_at, ended_at |
| `events` | id, run_id, seq, type, payload_json, created_at |
| `versions` | id, project_id, number, files_json, summary, parent_version_id, created_at |

约束：同项目仅一个活跃 run；`(run_id, seq)` 唯一；版本只增不改；预览直接读 `files_json` 落盘目录。

---

## 五、AI 辅助下的时间预算（6–8 小时，含增量）

| 时段 | 目标 |
|---|---|
| 0:00–0:30 | 范围冻结、仓库/骨架、**先把可访问地址部署上线** |
| 0:30–1:30 | 后端基座：SQLite、projects/messages、events 表、SSE 推送与重放 |
| 1:30–3:00 | Mike/Alex 调用与工具循环、预览静态路由、版本落盘 |
| 3:00–4:00 | 前端三栏、对话流、Working Process、Plan/Spec 与 Version 卡片 |
| 4:00–5:00 | Approve/Decline、多轮修改、版本回滚、zip 导出、停止/重试 |
| 5:00–6:00 | **自修复回路**：iframe 错误捕获 → 回传 → 修复 → 新版本 → 校验通过 |
| 6:00–7:00 | 预设 prompt、空态/加载/错误态、移动端适配、4G 真机全链路实测 |
| 7:00–8:00 | 评测脚本（可选）、README、录屏、提交文档副本、链接检查 |

冻结策略：6:00 前达到「可提交状态」并打 tag；之后增量只做加法，出问题立即回滚。

---

## 六、验收（向评审证明"不是 PoC"）

在公网地址、手机蜂窝网络下连续完成：

1. 点「极简待办应用」预设 → Mike 规划卡片出现 → Approve → 60–90s 内出可交互预览（v1）；
2. 追问「改成深色主题并把输入框固定在底部」→ 40–60s 内出 v2，原有功能不丢；
3. 注入一段会抛错的代码（或触发校验错误）→ 时间线出现「校验失败 → 修复中 → 校验通过」并生成 v3；
4. 版本切回 v1 → 预览正确；切回 v3 → 再导出 zip 可离线打开运行；
5. 刷新页面 → 历史对话、卡片、版本列表完整恢复。
