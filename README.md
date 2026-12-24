# Atoms-Demo

类 Atoms 的多智能体应用生成系统（ROOT 笔试 Demo）。

> 一句话 → **意图路由（Router）** 判断你要做什么：想生成/修改页面 → **Mike** 规划并产出 Spec → 人工 Approve → **Alex** 写多文件 React 工程（Vite + React 18）→ **Verifier** 校验（Vite 构建 → 静态检查 → headless Chromium 后端运行验证 → 预览页运行时错误上报，有错则触发 Alex 自动修复 1 轮）→ 预览 → 多轮修改 → 版本回滚；咨询问题 → 直接如实回答；要查实时信息 → **DeepSeek 联网搜索**并附来源；意图不明确 → 反问澄清。

前后端已全链路接入真实环境：**DeepSeek**（Router / Mike / Alex / 对话回复 / `deepseek_web_search` 联网搜索）、**PostgreSQL**（项目、消息、run、步骤、事件、版本）、**Redis**（事件 Pub/Sub、项目锁与轮次锁），前端不再包含 Mock 引擎或示例模板。

## 目录

```
frontend/                   Vue 3 + Vite 工作台（真实 /api + SSE 驱动）
  src/store.js              状态 + API 调用 + EventSource 事件归约 + 预览错误桥接
  src/components/           TopBar / WelcomeView / ChatPanel / RunCard / LocationCard / PreviewPanel / SidePanel
backend/                    FastAPI + deepagents + LangChain + LangGraph
  app/main.py               lifespan 初始化 PG（建表）+ Redis；CORS；/health
  app/api.py                /api 路由 + /preview 静态产物路由（注入运行时错误上报脚本）
  app/agents/               mike.py（规划）、alex.py（工程）、router.py（意图路由）、responder.py（对话/澄清/联网搜索）、suggester.py（版本完成后的下一步修改建议）、prompts.py
  app/services/runs.py      run 编排 / 状态机 / 事件 / 版本
  app/services/turns.py     消息轮次：位置解析 → 意图路由 → build 分流到 run，chat/search/clarify 直接回复
  app/services/geo.py       地理位置：经纬度反向地理编码（BigDataCloud）+ IP 城市估算（pconline → ipwho.is → ipinfo.io）
  app/services/stack_guard.py 技术栈护栏（确定性识别不支持的框架 / 组件库）
  app/services/verifier.py  Verifier 确定性静态校验（多文件 React 工程结构 / 入口挂载 / 依赖白名单 / 持久化 / 外链）
  app/services/builder.py   构建步骤：Vite 打包生成的多文件 React 工程 → dist 产物（失败错误交给 Alex 自动修复）
  app/services/runtime_check.py  Verifier 后端运行时验证（headless Chromium 真实加载预览页）
  app/db.py, cache.py, config.py, schemas.py
  app/sql/schema.sql        projects / messages / runs / steps / events / versions
  scripts/                  test_mike.py、test_alex.py、e2e_smoke.py
docs/
  business-requirements.md  业务需求与用户任务
  mvp-scope.md              V1 功能范围（Agent 决策、状态机、数据模型）
  architecture-design.md    扩展性与高并发架构设计（演进用）
deploy/
  DEPLOY.md                 单机部署步骤（nginx + systemd + PG/Redis 调参 + certbot）
  atoms.service             systemd 单元
  nginx-atoms.conf          nginx 站点配置（静态前端 + /api /preview /health 反代）
```

## 本地启动

```bash
# 0) 生成产物的构建工具链（Node 18+）：生成结果是 Vite + React 工程，后端构建步骤需要共享 node_modules
#    生产环境装在 /opt/atoms/react-toolchain；本地开发可用 ATOMS_REACT_TOOLCHAIN 指向任意目录
mkdir -p /opt/atoms/react-toolchain && cd /opt/atoms/react-toolchain
npm init -y && npm i react@18.3.1 react-dom@18.3.1 && npm i -D vite@5.4.11 @vitejs/plugin-react@4.3.4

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
python scripts/e2e_smoke.py       # 全链路：规划→审批→生成→自修复→修改→回滚→取消；意图路由与位置确认卡片
```

## 线上部署

线上地址：<https://atoms.stargaze.com.cn>（nginx + uvicorn 单进程 + 本机 PostgreSQL / Redis，2 核 2G 机器加 2G swap 即可跑）。

交付说明在线版：<https://atoms.stargaze.com.cn/delivery.html>（源文件 `frontend/public/delivery.html`，随 `npm run build` 进入 `dist`）。

完整步骤、PG/Redis 内存调参、systemd 与 nginx 配置见 [`deploy/DEPLOY.md`](deploy/DEPLOY.md)。要点：

- 前端本地 `npm run build`，把 `backend/app` + `frontend/dist` 打包上传，服务器不需要访问 GitHub
- nginx 对 `/api/` 必须 `proxy_buffering off` 且长超时，否则 SSE 事件会被缓冲、长连接被切断
- 后端单 worker；重启（`systemctl restart atoms`）时 `KillSignal=SIGINT` 触发优雅退出，重启后按 Redis 实例心跳/run 归属恢复被中断的 run
- 运行时验证依赖 headless Chromium：`pip install playwright` + `playwright install chromium`（装到 `PLAYWRIGHT_BROWSERS_PATH=/opt/ms-playwright`，Debian 系还需 `libxkbcommon0 libgbm1 libnss3` 等系统库）；未安装时校验步骤自动降级为「跳过」，不影响静态校验与生成
- 构建步骤依赖 Node 20 + 预装工具链 `/opt/atoms/react-toolchain`（react / react-dom / vite / @vitejs/plugin-react，`node_modules` 共享、构建时软链，不联网不跑 npm install）；同时只跑一个 vite build（`NODE_OPTIONS=--max-old-space-size=384`，超时 75s）；未安装时构建步骤自动降级为「跳过」

## 已实现的能力（全部走真实后端）

- **欢迎页**：提示词输入 + 3 个预设（待办 / SaaS 落地页 / 个人作品集）；发送即创建项目并进入工作台
- **布局（三列常驻 + 右侧抽屉，列宽可拖拽、侧栏可折叠）**：侧栏默认 196px ｜ 对话列默认 392px（≤1240px 窗口初次打开默认 360px）｜ 预览自适应剩余宽度（1440 视口约 852px）；
  - **拖拽调宽**：侧栏右缘与对话列右缘各有一条分隔线（悬停变紫色竖线），按住拖动即可调整宽度 —— 侧栏 168–340px，对话列 300–760px 且预览区至少保留 320px（超出自动夹住），拖动时全局显示 `col-resize` 光标且不选中文字（拖动期间屏蔽预览 iframe 与抽屉遮罩的指针事件、并对拖动条做 pointer capture，松手 / 指针取消 / 窗口失焦立即结束拖动，鼠标拖进预览区松手也不会继续跟随）；**双击**任一分隔线恢复默认宽度；窗口缩小时只压缩显示宽度，窗口恢复后回到用户设定的宽度
  - **侧栏折叠**：侧栏右上角按钮一键折叠隐藏最左列（隐藏后左侧只留 36px 恢复条，点其中的按钮展开），欢迎页与工作台都可用；折叠状态、侧栏宽度、对话列宽度都记在 `localStorage` 的 `atoms.layout`（刷新 / 重开保持）
  - **右侧抽屉**：默认收起，点预览工具条上的「代码」「版本」按钮后从右侧滑出抽屉盖在预览右缘（**默认宽 840px**，约为最初的 2.3 倍，1440 视口下几乎铺满右侧预览区；左缘有拖拽条可调宽 360–1200px，受预览区宽度上限约束，**双击**左缘恢复默认宽度，宽度记在 `atoms.layout` 的 `drawerW`，旧版默认值 560 会被忽略并按新默认 840 生效；带半透明遮罩，点遮罩 / 点 × / 按 Esc / 再点一次按钮关闭；无版本时也能打开看空态提示；切换会话或新建自动关闭）；≤1080px 侧栏自动收成 56px 图标栏（此时隐藏折叠按钮与侧栏拖拽条），≤1180px 工具条隐藏版本下拉（改由版本抽屉切换），≤860px 退化为「对话 / 预览 / ＋新建」页签并关闭列宽拖拽，同时**整条左侧栏（含折叠后的恢复条）在手机端直接隐藏**（欢迎页与工作台都占满全宽；新建对话入口移到页签栏右侧的「＋新建」，手机端不提供历史会话列表）
- **意图识别与分流（四分类）**：每条用户消息先经 Router 判断，结果以 `route.decided` 事件推送，前端在回复气泡上标注类型：
  - `build`：生成或修改页面 → 进入下方 Mike → 审批 → Alex 流程（已有版本时描述改动也归为 build）
  - `chat`：建站 / 产品 / 技术咨询 → 模型如实回答（不确定就明说），纯文本 ≤180 字
  - `search`：新闻、价格、行情等实时信息 → 调用 DeepSeek 服务端联网搜索工具 `deepseek_web_search`（非思考模式），回答下方附**可折叠的「参考来源 N」**（默认收起，点击展开站点 + 标题链接列表）
  - `clarify`：消息含糊或缺关键信息 → 反问一句并给出 2–3 个选项让用户补充；同一会话里聊天、搜索、建站可自由切换
- **地理位置（「我这里」类查询，对话流卡片确认）**：不在发送消息时自动弹浏览器授权框，也不会在用户未确认时附带位置。流程是：
  - 发送普通消息 → Router 判断 `needs_location`（问题依赖用户所在位置，如「今天我这里天气怎么样？」，且尚无已确认位置、用户未跳过）→ 后端在对话流中写入一张**位置确认卡片**（`messages.role='card', meta.type='location'`，SSE `message.created`），本轮结束、不创建 run、不调用任何定位 API
  - 用户在卡片里选择：**使用当前城市**（服务端按客户端 IP 估算，仅到城市，不弹浏览器授权，标注「基于 IP 估算」）/ **浏览器精确定位**（只在点这个按钮时才调用 `navigator.geolocation`，经纬度经 `/api/geo/reverse` 反查中文城市）/ **手动输入城市** / **不用了**（本次不提供位置，重放时 Router 收到 `location_declined`，回复不会假定你的城市）
  - 确认或跳过后，后端用同一 `message_id` 自动重放原消息继续路由（带位置则直接回答 `杭州今天…`；跳过则说明不知道你所在城市并请告知城市名）
  - 位置只以城市级信息 `{label, city, province, country, source}` 写入消息 `meta.location`，不保存原始坐标（浏览器定位的经纬度只留在前端本地缓存）
  - 已确认的位置静默记录在前端本地缓存（`localStorage` 的 `atoms.geo`）并在后续消息里自动附带，**界面不展示位置胶囊**；清掉该缓存（`clearGeo()`）后，下一个位置类提问会重新在对话流里出卡片请你确认
  - 新的用户消息会让尚未处理的位置卡片自动过期（`expired`），过期/已处理的卡片不能再提交（409）
- **技术栈确认（指定不支持的框架时，对话流卡片确认）**：平台产物固定为 `React 18 + Vite 5`（服务端共享工具链只预装这一套依赖、构建不联网不跑 `npm install`）。Router 判为 `build` 后、创建 run 前，用 `services/stack_guard.py` 的确定性正则（非 LLM）识别 Vue / Angular / Svelte / Next.js / Nuxt / jQuery / 小程序 / 原生 HTML / Tailwind / Element Plus 等不支持的框架与组件库：命中则在对话流写一张**技术栈确认卡片**（`meta.type='stack'`，文案「当前不支持创建 Vue 3 项目，但可以用 React + Vite 实现你要的页面。」），本轮结束、**不创建 run**；用户点「用 React + Vite 构建」后后端用同一 `message_id` 重放原消息（标记 `stack_confirmed`，不再重复拦截），点「取消」则放弃本次生成。Mike 提示词同时要求 Spec 不承诺其它框架，避免出现「Spec 写 Vue3、产物是 React」的自相矛盾。新的用户消息会让尚未处理的卡片自动过期（`expired`）。`chat` / `search` / `clarify` 不走此检查，React + Vite 指令不误伤
- **Mike 规划**：`deepagents + deepseek-flash + ToolStrategy` 输出 `Plan + Spec`，落库为 `runs.plan` 与卡片消息，SSE 推 `card.plan`；新建与修改都停在 `waiting_approval` 等人工 **Approve / Decline**
- **Alex 编码**：`deepagents` 文件工具（`ls / read_file / write_file / edit_file`）在虚拟工作区产出**多文件 Vite + React 18 工程**：`/package.json`、`/index.html`（`#root` + `<script type="module" src="/src/main.jsx">`）、`/src/main.jsx`（`createRoot` + 引入全局样式）、`/src/App.jsx`、`/src/styles.css`，页面复杂时拆 `/src/components/*.jsx` 与自定义 hooks（如 `/src/hooks/useTodos.js`）；只允许 `react` / `react-dom` 与相对导入（禁止其它包与 CDN），用 `localStorage` 持久化（兼容层已接管）；首版一次写出全部文件，修改/修复先 `ls` / `read_file` 再最小化 `edit_file` / `write_file`，改完输出一行版本说明
- **生成应用的持久化（不只存在内存里）**：预览响应在页面脚本之前注入一层本地存储兼容层（`api.py` 的 `_STORAGE_SHIM`）——在 sandbox iframe（opaque origin，原生 `localStorage` 会抛 SecurityError）里用 `Object.defineProperty` 接管 `window.localStorage` / `window.sessionStorage`：初始值来自服务端按项目保存的快照（`project_storage` 表），`setItem/removeItem/clear` 经 `postMessage` 发给主站，前端防抖 600ms 调 `POST /api/projects/{id}/storage` 回写（键 ≤100 个、单值 ≤8KB、总量 ≤64KB），刷新页面 / 重开工作台后再打开预览自动恢复。**不改沙箱、不给 `allow-same-origin`**；Alex 提示词同时禁止生成「仅保存在本机浏览器」「数据不会上传」等与事实不符的界面文案，统一写「自动保存，刷新不丢失」
- **Verifier 校验（三层确定性校验，非 LLM）**：① **构建**（`services/builder.py`）：把工程写入临时目录、软链共享 `node_modules`，执行真实 `vite build`（`base: './'`，esbuild 编译 JSX + 打包 + CSS 抽取），收集 `dist` 产物（`index.html` + `assets/*.js|css`）；构建失败（JSX 语法错误、导入不存在、缺入口文件等）把错误信息（工程内相对路径 + 行号）直接交给 Alex 自动修复。② **静态检查**（`services/verifier.py`）：工程结构完整（`index.html / src/main.jsx / src/App.jsx` + `package.json` 声明 react / react-dom）、入口挂载（`#root` + module 入口 + `createRoot` 挂载 App）、依赖白名单（仅 `react` / `react-dom` 与相对导入）、数据持久化（使用 `localStorage` 记为 ✓ 数据自动存到服务器；集合型 state + 可输入控件却未用 `localStorage` 则判失败进自动修复链路，纯展示页豁免；`indexedDB` / `document.cookie` 判失败）、无外部资源依赖。③ **后端运行验证**：构建与静态检查通过后，用 headless Chromium 真实打开预览 URL（与 iframe 相同的 CSP sandbox）：页面可加载（HTTP 200）、页面已渲染内容（可见文本 / 可交互元素 / 图形）、无未捕获异常、无 console.error、基础交互无异常（点击一个安全的主按钮后仍无报错）。后端以非 root 用户运行并显式启用 Chromium 原生沙箱（不加 `--no-sandbox`），每任务独立 profile 目录与 V8 堆上限（256MB），叠加 45s 超时、并发 1 与浏览器关闭回收；任一项不过都会带着具体错误进入同一修复链路；预览 iframe 仍保留 `error` / `unhandledrejection` 上报作为兜底
- **自动修复闭环（≤1 轮）**：静态检查不过自动进入 `fixing`；运行时错误上报触发同一修复链路（`检测到运行时异常` → `根据错误日志自动修复` → 新版本 → `二次校验` → `succeeded / failed`）；超限返回 409。**浏览器扩展噪音不计入**：预览注入的上报脚本、前端 `reportFromPreview` 与后端 `submit_runtime_errors` 三层都会丢弃来源 / 调用栈 / 消息指向 `*-extension://`（如 MetaMask 的 `Failed to connect to MetaMask`）的报错，不占用修复轮次、不会在生成完正常版本后又自动多生成一个「修复版」，所以一次生成就是最终版本；超限的 409 前端静默处理，不再弹红色提示横幅。**修复目标版本正确**：只有当前预览版本（`projects.active_version_id`）正好是该 run 产出时才受理上报，否则返回 `{accepted:false, ignored:"stale-version"}` 静默忽略（回滚到旧版本后旧预览页的报错不会触发修复）；修复基于 active 版本而不是最新版本，回滚后不会去改最新版
- **多轮修改**：带上一版文件 + Spec + 最近对话；每轮产出不可变新版本 `v1, v2, ...`
- **预览**：iframe 加载 `/preview/{project}/{version}/index.html`——新版多文件版本服务的是 `versions.bundle` 构建产物（`index.html` + `assets/*.js|css`），旧版单文件版本（bundle 为空）回退到 `files`；HTML 响应期注入 localStorage 兼容层与上报脚本（落库源码保持干净；`Access-Control-Allow-Origin: *` 让不透明源下的 module script / `crossorigin` 样式能加载 `./assets/*`）；响应头带 `Content-Security-Policy: sandbox allow-scripts allow-forms allow-modals allow-popups`，即使「新窗口打开」也在独立不透明源里运行，生成页无法以应用同源身份调用 `/api`；构建未通过的 React 版本给出「暂无预览」提示页；支持版本切换、刷新、新窗口（原「桌面 / 手机」尺寸切换与模拟地址条已移除，预览区就是一块干净的应用画布）
- **版本 / 回滚**：右侧抽屉内的「代码 / 版本」面板（**代码面板以工程文件树展示多文件**：左侧可折叠目录树（`src/`、`src/components/`、`src/hooks/` 按真实目录层级，目录在前文件在后并显示文件计数，根目录名取 `package.json` 的 name），右侧代码区带行号与单文件复制，文件栏可一键收起 / 展开文件树；版本列表显示文件数与体积并支持回滚）、回滚同步更新服务端 `active_version_id`；用户点停止后即使 Alex 刚好跑完也不会再写出版本（`_create_version` 在事务内对 run 状态 `FOR UPDATE` 校验，已取消则跳过）；复制优先用 `navigator.clipboard`（仅在 HTTPS / localhost 可用），不可用或写入失败时降级为隐藏 textarea + `document.execCommand('copy')`，仍失败则按钮变红显示「复制失败」并在旁边提示「请手动选中代码复制（Ctrl+C）」，不再静默无反应；代码面板「工程结构」头部右侧提供下载按钮（调用 `GET /api/versions/{id}/download`，图标按钮带下载中 / 已下载 / 失败三态反馈与悬停提示）：导出的是**当前版本完整工程源码**（含 `package.json` / `vite.config.js` / `src/**`，`npm i && npm run build` 即可），不含构建产物与注入脚本
- **实时与恢复**：SSE 事件流（`Last-Event-ID` 断点续传、15s 心跳）；刷新页面后按 `localStorage` 中的项目 id 从后端完整恢复对话、Plan、步骤与版本
- **历史会话列表**：左侧栏「新建对话」入口做成**幽灵行**（位于品牌栏下方、**欢迎页与工作台都常驻显示**，与会话条目同为透明行、悬停才出底色；左侧是淡紫圆底的 ＋ 图标 + 「新建对话」文字，不再用整行描边按钮；≤1080px 图标栏下只留圆形 ＋；顶部的 Atoms 品牌标志仅作标识、**不再可点击**，新建对话统一走这一行），侧栏已去掉原有的「当前会话」名称与状态胶囊（当前会话由历史列表高亮标识），下方「历史会话」展示最近 50 个会话（按最近活跃时间倒序，每条只显示会话名称，悬停显示首条提问；标题行可点击**折叠/展开**，折叠状态记在 `localStorage` `atoms.histCollapsed`），点击切换会话（关闭旧 SSE、加载该项目全部消息 / 位置卡片 / run / 版本并重连事件流，当前会话高亮）；欢迎页也能直接回到历史会话；条目右侧 × 需**点两次确认**后删除（`DELETE /api/projects/{id}` 级联删除消息/run/步骤/事件/版本，正在处理或生成中的会话返回 409，仅停在「等待批准」的规划可随会话一起删除）；新建会话或收到新回复 / 新版本后列表自动刷新
- **消息队列（忙碌时排队，类 Atoms Queue）**：智能体正在处理（规划中 / 生成中 / 等审批 / 思考中）时输入框仍可打字，占位提示变为「按 Return 排队…」，输入框右下角**只有一个按钮**（发送 / 队列 / 停止三合一）：空闲时是紫色 ↑ 发送；忙碌且输入框有字时变成队列按钮，按 Return 或点它**不打断当前任务**，把这条指令放进输入框上方的**队列面板**；忙碌且输入框为空时变成紫色 ■ 停止（淡紫底 + 紫色描边与方块，点一下即停止当前任务）：
  - 面板在第一条消息入队时自动出现，标题行只有「折叠箭头 + 队列 + 条数」与右侧的「暂停 / 清空」，面板内只列消息条目（不显示排队提示语 / 暂停说明文字）
  - 每条队列消息支持 **拖动排序**（按住整行拖拽）、**编辑**（行内输入框，Enter 保存 / Esc 取消）、**移除**、**发送**（立即发出，仅当前空闲时可用，忙碌时置灰等自动发送）
  - 标题行有 **暂停 / 继续** 与 **清空**；空闲时按 **P** 键可切换暂停（在输入框里打字不会误触发；暂停时按钮文字变为「继续」、面板描边变琥珀色）；暂停时即使当前轮次结束也不会自动发下一条
  - 当前轮次结束（回复到达 / run 进入终态 / 停止）且队列未暂停、没有待确认的位置卡片时，**自动按顺序发出队首**，一条一条串行处理；发送失败会把消息放回队首并暂停，顶部错误条提示
  - 队列只存在于前端内存（不落库），切换 / 新建会话时清空；后端仍保持「同一项目串行轮次」（忙碌时并发提交依旧 409），队列只是把用户输入先攒下来
- **下一步修改建议（「试试」条，模型生成，不再是前端硬编码）**：每当一个版本产出并成功收尾（首次生成 / 修改 / 自动修复成功，`_mark_succeeded` 之后），后端在后台异步调 `deepseek-flash`（`app/agents/suggester.py`）生成**一句 ≤30 字的下一步修改建议**：输入是项目名、本版 `summary`、当前版本 HTML 的精简摘要（`<title>`、h1–h3、按钮文案、输入框 placeholder、前 10 个 CSS 变量、可见文字前 600 字）、最近 6 条对话与核心需求；输出要求动词开头、只提一个点、不要建议页面已有的东西；结果清洗（去编号/引号/前缀/句末标点，超 30 字截断）后写入 `versions.suggestion`，并推 SSE `card.suggestion {version_id, suggestion}`（同时写 events 表可重放）
  - 前端「试试」条显示**当前版本**（`activeVersion`）的 `suggestion`：新版本到达时先空、约 3 秒后由 SSE 填充为建议文案，点（主体区域）即把这句话发出去走真实修改流程；回滚到旧版本时显示旧版本自己的建议；右侧的 **× 可关闭**这条建议（按版本 id 记在 `localStorage` 的 `atoms.sgDismissed`，刷新后仍隐藏，仅对本版本生效，新版本 / 其他未关闭的版本建议照常出现）
  - 旧版本（该功能上线前生成的）没有建议 → 不显示「试试」条；模型超时（默认 `SUGGEST_TIMEOUT_S=25`）或调用失败 → 静默跳过，不影响版本产出与 `succeeded` 状态
- **工具栏**：预览工具条已移除「演示自修复」按钮（含 store 的 `simulateIncident`），只保留 版本下拉 / 版本 pill / 代码·版本抽屉按钮 / 刷新 / 新窗口打开；自动修复仍由真实运行时错误上报触发（`POST /api/runs/{id}/runtime-errors`，见上一条的扩展噪音过滤与 409 静默）
- **路由 / 回复失败重试**：`message.failed`（意图识别超时、联网搜索失败、对话回复失败等不产生 run 的失败）除顶部红色错误条外，错误条上还有「重试」按钮，一键重新发送上一条用户消息（`store.retryFailedTurn`），处理中置灰
- **失败重试**：任意阶段的运行卡片进入 `failed`（规划失败、编码失败、校验/修复后仍失败、服务重启被中断等）时，错误日志框下方出现 **「重试」** 按钮与提示「用同一句指令重新执行」。点击后取触发该 run 的原始用户消息（`runs.trigger_message_id`，刷新后由 `GET /api/projects/{id}` 带回；缺失时回退到该卡片之前最近的一条用户消息），通过正常的 `POST /api/projects/{id}/messages` 重新走一遍意图路由 → Mike 规划 → 审批 → 生成流程，原失败卡片保留在对话里作为记录（计划卡片头部对应显示红色「未完成」）。当前有任务在跑（`busy`：思考中 / 规划中 / 生成中 / 等待批准）时按钮置灰，鼠标悬停提示原始指令；找不到原始指令时顶部错误条提示到输入框重新描述。后端无需新增接口（失败 run 已是终态，不占用活跃 run 唯一索引）

## 前端如何消费后端

| SSE 事件 | 前端表现 |
| --- | --- |
| `message.created` | `role=user` → 用户气泡；`role=assistant` → 助手回复气泡（含意图标签、联网搜索的来源列表）；`role=card, meta.type=location` → 位置确认卡片（待确认 / 已确认 / 已跳过 / 已过期） |
| `card.location` | 位置确认卡片状态变化（确认、跳过，或被新消息置为 `expired`） |
| `turn.started` / `turn.stage` | 助手侧「正在理解你的意图… / 正在思考… / 正在联网搜索… / 正在整理回复…」占位气泡 |
| `route.decided` | 意图判定结果（`build / chat / search / clarify`、理由、检索词），决定后续是出运行卡片还是直接回复 |
| `message.failed` | 路由或回复失败 → 顶部错误条（重连回放时只提示 2 分钟内的失败） |
| `run.created` / `run.status` | 运行卡片阶段（规划中 / 等待批准 / 生成中 / 校验中 / 自动修复中 / 已完成 / 已停止 / 失败）与 tokens |
| `step.started` / `step.finished` | Working Process 步骤（含耗时、可展开明细） |
| `card.plan` | Plan + Spec 卡片与 Approve / Decline |
| `card.version` | 版本卡片、预览切换、代码面板、版本列表 |
| `card.suggestion` | 版本完成后模型生成的下一步修改建议 → 挂到对应版本，更新「试试」条 |
| `verify.result` | 错误日志框（修复期间展示）与步骤明细 |

- 发送：`POST /api/projects` → `POST /api/projects/{id}/messages`（后端先路由：build 才创建 run，其余意图直接回一条 assistant 消息）；审批/停止：`POST /api/runs/{id}/approve|decline|cancel`
- 预览错误：iframe 内脚本 `parent.postMessage({source:'atoms-preview', type:'runtime-error', payload})` → 前端 `POST /api/runs/{id}/runtime-errors`
- 导出：`GET /api/versions/{id}/download`；回滚：`POST /api/projects/{id}/rollback`

## 后端设计要点

- **PostgreSQL 是真相源**：`projects / messages / runs / steps / events / versions`；同一项目只允许一个活跃 run（Redis 锁 `atoms:lock:project:{id}` + 部分唯一索引 `uq_active_run_per_project` 双保险）
- **Redis 只做实时分发**：事件先 `INSERT INTO events` 拿到自增 `id`，再 `PUBLISH atoms:events:{project_id}`；SSE 连接「先订阅 → 回放 PG 中 `id > Last-Event-ID` 的历史 → 再消费实时事件并按 id 去重」，断线重连不丢事件，多实例任一节点都能推送
- **Run 状态机**：`queued → planning → waiting_approval → approved → running → verifying → fixing → succeeded`；旁路终态 `declined / failed / cancelled`；修复轮数记录在 `runs.repair_rounds`（上限 `REPAIR_MAX_ROUNDS=1`）
- **启动恢复（进程重启不留死锁）**：`main.py` 的 lifespan 在建表 / 连 Redis 之后调用 `runs.recover_interrupted_runs()` —— 把上次进程异常退出时仍停在 `queued / planning / approved / running / verifying / fixing` 的孤儿 run 统一置为 `failed`（error=「服务已重启，本次生成被中断，请重新发送消息」），仍在 `running` 的步骤置 `failed`，补写 `step.finished` + `run.status` 事件（SSE 重放后前端直接显示「失败」而不是一直转圈）；随后 `cache.sweep_run_locks` 清掉值已不是活跃 run 的 `atoms:lock:project:*` 孤锁、`cache.clear_turn_locks` 清掉 `atoms:turn:project:*` 轮次孤锁。**多实例 / 多 Worker 安全**：每个进程启动生成实例 id 并在 Redis 维持心跳（`atoms:instance:{id}`，TTL 20s、5s 续期，退出时删除）；创建 run、审批通过、运行时修复会把 run 归属到当前实例（`atoms:runowner:{run_id}`），轮次锁值也带实例前缀 —— 启动恢复只收尾「归属实例已失联」的 run、只清持有实例已失联的轮次锁，不会误杀同一部署里其它存活实例正在跑的任务（run 锁的清理本来就按「库里仍活跃的 run id」判断，同样安全）。停在 `waiting_approval` 的 run 不动（计划已落库，仍可 Approve / Decline）。这样即使生成中途发版 / 热重载 / 进程被杀，也不会因为部分唯一索引 `uq_active_run_per_project` 把该会话永久卡在 409「已有正在进行的生成」；被中断的卡片在界面上直接显示失败原因与「重试」按钮（见前端「失败重试」）
- **版本不可变**：`versions(id, project_id, number, label, summary, files JSONB 工程源码, bundle JSONB 构建产物, run_id, parent_version_id)`；`bundle` 为 Vite `dist` 产物（`index.html` + `assets/*.js|css`），预览优先服务它；回滚只改 `projects.active_version_id`
- **事件类型**：`message.created`、`card.location`、`turn.started`、`turn.stage`、`route.decided`、`message.failed`、`run.created`、`run.status`、`step.started`、`step.finished`、`card.plan`、`card.version`、`card.suggestion`、`verify.result`、`build.result`；统一形状 `{id, project_id, run_id, type, payload, created_at}`
- **消息轮次（turns）**：`POST /messages` 先落库 user 消息并占轮次锁（`atoms:turn:project:{id}`，与生成锁 `atoms:lock:project:{id}` 分离），返回 `{turn_id, message_id, status:"routing"}`；后台 `execute_turn` 调 Router：
  - `build` → 以同一 `message_id` 创建 run（`runs.trigger_message_id`），后续完全复用 Mike → 审批 → Alex 流程
  - `chat / search / clarify` → 不建 run、不占生成锁，回复写入 `messages(role='assistant', meta={intent, reason, queries, sources, reply_meta, route_meta, tokens})` 并推 `message.created`
  - 任何一步失败 → `message.failed`（含原因）；同一项目已有活跃 run 或上一轮尚未结束时返回 409
- **位置确认卡片与位置上下文**：`turns.execute_turn` 先解析 `location`（经纬度 → `services/geo.py` 反查城市；仅城市标签则直接采用），把 `{label, city, province, country, source}` 写回 user 消息 `meta.location`；Router 输入带三态位置（已确认的城市 / 未知但可询问 / 用户已跳过 `location_declined`），输出 `needs_location`。当 `needs_location=true` 且无位置、未跳过时，写入位置确认卡片（`role='card', meta={type:'location', status:'pending', message_id, text, location}`）并结束本轮；`confirm_location` 在轮次锁内把卡片置为 `resolved / skipped`、写 user 消息 `meta.location`、推 `card.location`，并返回 `replay` 由 API 后台用同一消息重放 `execute_turn`（`skip_location=true` 时不会写入位置）。位置作为「用户当前位置」注入 chat / clarify / search 的 system prompt；位置未知时 prompt 明确要求不得把历史对话里的城市当作用户所在地，跳过时还会过滤历史里的助手回答，避免模型沿用之前回答中的城市。`begin_turn` 会把该项目里仍为 `pending` 的旧卡片置为 `expired` 并推 `card.location`

### API 一览

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/health` | PG / Redis / 模型配置状态 |
| POST | `/api/projects` | 创建项目 `{name}` |
| GET | `/api/projects` / `/{id}` | 列表（最近活跃倒序前 50 条：`id, name, created_at, updated_at, version_count, message_count, first_message, active_version_id`）；详情（messages、runs 含 steps、versions 含 html） |
| DELETE | `/api/projects/{id}` | 删除会话（级联删除 messages / runs / steps / events / versions）→ `{ok, id}`；消息处理中或生成中 409，不存在 404 |
| POST | `/api/projects/{id}/messages` | `{content, location?:{lat,lon,source}\|{source:"ip"\|"manual",label,city}}` → 202 `{turn_id, message_id, status:"routing"}`；后台先做位置解析与意图路由：build 创建 run 并规划，chat/search/clarify 直接回复，问题依赖位置但尚未确认时改为写入位置确认卡片；同项目并发 / 已有活跃 run → 409 |
| POST | `/api/projects/{id}/location/request` | （可选，当前界面未使用）新建或复用一张不绑定消息的位置确认卡片（`meta.message_id=null`，确认后不重放消息）；同一会话若已有 pending 卡片则直接复用 |
| POST | `/api/location-cards/{card_id}/confirm` | 提交位置卡片 `{action:"ip"\|"gps"\|"manual"\|"skip", lat?, lon?, label?}` → `{card_id, status, location, replaying}`；`gps` 需 `lat/lon`（反查失败 / IP 定位失败 409），非 pending 卡片 409；`replaying=true` 表示后台会重放原消息（SSE 会推 `card.location` 与 `turn.started`） |
| GET | `/api/geo/reverse?lat=&lon=` | 经纬度 → 中文城市 `{lat, lon, country, province, city, district, label, source, resolved}`（Redis 缓存 24h；服务不可用时 `resolved=false` 降级） |
| GET | `/api/geo/ip` | 按客户端 IP（`X-Forwarded-For` / 连接地址）估算城市，浏览器定位不可用时的兜底；失败 503 |
| GET | `/api/projects/{id}/stream?after=` | SSE：`id:` + `data:`(JSON)；支持 `Last-Event-ID` / `?after=` 续传 |
| GET | `/api/projects/{id}/events?after=&limit=` | 事件回放（非 SSE） |
| POST | `/api/projects/{id}/rollback` | `{version_id}` 切换当前版本 |
| POST | `/api/projects/{id}/storage` | 生成应用的 localStorage 状态回写（`{data:{local:{k:v}}}`，按项目 upsert 到 `project_storage`，限制键数/体积）→ `{ok, keys}`；删除项目时级联删除 |
| GET | `/api/runs/{id}` | run 详情（含 steps） |
| POST | `/api/runs/{id}/approve` / `decline` / `cancel` | 审批：approve 后自动后台生成；非法状态 409 |
| POST | `/api/runs/{id}/runtime-errors` | 预览页上报运行时错误 → 202 `{accepted, repair_round}`；扩展脚本噪音返回 `{accepted:false, ignored:"browser-extension"}`（不占轮次、不修）；状态不符或超修复上限 409 |
| GET | `/api/versions/{id}` / `/api/versions/{id}/download` | 版本详情（`files` 工程源码、`built`、`bundle_files`、`size`）；下载 ZIP（可运行的 Vite 工程源码） |
| GET | `/preview/{project_id}/{version_id}/{path}` | 预览产物：新版服务 `versions.bundle` 构建产物（`index.html` + `assets/*`），旧版单文件回退 `files`；HTML 响应期注入 localStorage 兼容层快照 + 错误上报脚本，`no-store`、`CSP sandbox`、`ACAO *` |
| POST | `/api/agents/mike/plan` | 直连 Mike（不落库，调试用；默认关闭，需 `ATOMS_DEBUG_API_TOKEN` + `X-Debug-Token`，公网由 nginx 拒绝） |

### Agent 说明

- **Router（意图路由）**：`deepagents + deepseek-flash + ToolStrategy(RouteDecision)` 输出 `{intent, reason, queries[], needs_location}`；输入附带当前日期（北京时间）、项目是否有版本、最近 4 条对话与位置三态（已确认城市 / 未知 / 用户已跳过）；只会给 search 意图生成 1–3 个检索词，规则强调「看用户想要什么结果而不是字面有没有『做/写』」「拿不准优先 clarify」；`needs_location` 仅在问题依赖用户所在位置且位置未知、未跳过、且非 build 时为 `true`
- **Responder（对话 / 澄清 / 搜索）**：`chat_reply` / `clarify_reply` 用 `ChatDeepSeek` 直接生成（system prompt 约束简洁、如实、不编造 Markdown 标题）；`web_search_reply` 直接 `POST {DEEPSEEK_BASE_URL}/chat/completions`，带 `tools:[{"type":"deepseek_web_search"}]` 与 `thinking:{"type":"disabled"}`（非思考模式，约 2–5s），从响应 `server_tool_calls[].calls[].sources` 与 `annotations[].url_citation` 汇总来源（去重、上限 `SEARCH_MAX_SOURCES=6`）；服务端工具不计费，仅计 token
- **Mike（Team Leader）**：`deepseek-flash`、`reasoning_effort=low`、`ToolStrategy(MikePlan)`；对 DeepSeek 偶发的函数参数 JSON 尾部多余字符有 `raw_decode` 兜底 + 重试 1 次
- **Alex（Engineer）**：`deepseek-flash`、`reasoning_effort=low`；`create_deep_agent` 自带文件工具，产物从 `state["files"]` 提取（缺失时从 `write_file / edit_file` 工具调用参数抢救），要求最后输出一行版本说明。产物必须是完整的 Vite + React 工程：入口文件 `index.html`（`#root` + module 脚本）、`src/main.jsx`（`createRoot` 挂载 App）、`src/App.jsx` 缺一即判未完成。**阶梯式自动重试**（`run_alex`）：首次 `max_tokens=65536`（官方思考模式默认值，思考 token 与回答共用预算）→ 第二次 `131072` → 第三次 `131072` + 降规模提示词（最多 4 区块 / 每区 3 卡片、不复述代码与思考过程、允许分文件先写骨架再 `edit_file` 分块补齐）。三次都用同一份用户消息与 Spec，按 `(预算, 是否降规模)` 缓存 agent；任一次产出完整工程即结束，用量累计所有尝试。失败后 run 进入 `failed`，前端还有「重试」按钮可用原指令重跑
- **Verifier（确定性步骤，非 LLM）**：构建见 `services/builder.py`（Vite + React 工程打包，失败错误交给 Alex）；静态检查见 `services/verifier.py`（工程结构 / 入口挂载 / 依赖白名单 / 数据持久化 / 无外链）；后端运行时验证见 `services/runtime_check.py`（headless Chromium 加载 `/preview/{project}/{version}/index.html`，实测 React 渲染与报错，Playwright 未安装时降级跳过）；运行时错误另有预览页上报
- 模型、超时、修复轮数、搜索来源数、建议生成超时均可在 `backend/.env` 调整（见 `.env.example` 的 `ROUTER_* / REPLY_* / SEARCH_* / SUGGEST_TIMEOUT_S`）

## 已知边界与后续优先级

- 生成产物为**单页**多文件 Vite + React 18 工程（一个 `index.html` 入口，无多页路由）；依赖只有预装的 react / react-dom（不支持引入其它 npm 包或 TypeScript / Tailwind 等需要额外构建插件的方案）；构建为服务端共享工具链离线执行，版本产物即 `dist`，不做多页面路由或运行时 SSR
- 运行时验证为「加载 + 渲染 + 异常捕获 + 单个主按钮点击探测」，不是完整的交互用例回放；运行时错误上报仍保留为用户打开预览后的兜底
- chat / search / clarify 不创建 run：用量（路由 + 回复 tokens）记在 assistant 消息的 `meta` 里，不出现在 runs 统计中；联网搜索的内容与时效由 DeepSeek 服务端工具决定，Router 产生的 `queries` 仅作记录，实际检索词由搜索模型自行改写
- 地理位置：浏览器定位只在用户点击卡片里的「浏览器精确定位」时才调用，且需要安全上下文（HTTPS 或 localhost）并授权；被拒绝/不可用时卡片内提示改用「使用当前城市」或手动输入。「使用当前城市」由服务端按 IP 估算——IP 取 `X-Forwarded-For` 首个地址，若部署在反向代理后需由代理透传该头，否则会落到服务器出口 IP；反查依赖 BigDataCloud / pconline 等公开免费服务，不可用时降级为「无位置」而不阻塞对话；手输城市按用户给的城市名直接使用，不做行政区划校验
- 下一步修改建议：异步生成（不阻塞版本完成），用 `deepseek-flash` 且有 `reasoning_effort=low` + 较大 `max_tokens`（模型偶尔会先输出一段思考，预算过小会被思考吃满导致正文为空）；只对「该功能上线后」新产出的版本生成，旧版本无建议；建议的话语权完全在模型，可能与页面已有能力轻微重复
- 生成应用数据按项目整份回写、后写覆盖先写：`POST /api/projects/{id}/storage` 把整份快照 upsert 进 `project_storage`（`ON CONFLICT DO UPDATE SET data = EXCLUDED.data`），同一项目在多标签页 / 多设备同时打开时以最后一次写入为准，不做按键合并或 version/CAS 冲突检测；该接口目前也无鉴权，不做跨账号隔离
- 尚未做登录与多租户隔离：题目要求无需注册，故未做鉴权与限流，**除已关闭的调试接口外 `/api` 接口均公开可调用**；除 `POST /api/projects/{project_id}/storage` 外，`GET /api/versions/{version_id}/download`、`POST /api/stack-cards/{card_id}/confirm`、`POST /api/location-cards/{card_id}/confirm`、`POST /api/runs/{run_id}/approve|decline|cancel|runtime-errors` 等以 UUID 作为唯一凭证（知道 id 即可读写或操作对应资源）；`POST /api/agents/mike/plan` 这类直连 Agent 的调试接口已默认关闭并由 nginx 拒绝公网访问，未配置 `ATOMS_DEBUG_API_TOKEN` 时一律返回 404，不会消耗 DeepSeek 额度；其余接口仍需自行收敛访问面；高并发演进（执行面独立 Worker、Redis Streams、对象存储、沙箱池）见 `docs/architecture-design.md` 与 `docs/mvp-scope.md`
- 消息队列仅在前端串行接力：不持久化（刷新页面 / 切换会话后清空），也不能像 Atoms 那样并发插话或「立即发送」抢占正在跑的任务（后端一个项目同一时刻只允许一个轮次 / 一个活跃 run，需要抢占得先「停止」当前生成）
