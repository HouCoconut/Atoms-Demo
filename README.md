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
