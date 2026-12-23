import { reactive, computed } from 'vue'
import { todoHtml, landingHtml, portfolioHtml } from './mock/templates'

export const PRESETS = [
  {
    id: 'todo',
    title: '极简待办应用',
    desc: '添加、勾选、筛选，键盘即可完成',
    prompt: '做一个极简待办应用：可以添加、勾选完成、删除任务，顶部有全部 / 进行中 / 已完成筛选。',
  },
  {
    id: 'landing',
    title: 'SaaS 落地页',
    desc: 'Hero、卖点卡片与三档定价',
    prompt: '为数据看板产品 Flux 做一个 SaaS 落地页：包含导航、Hero、三个卖点卡片和三档价格。',
  },
  {
    id: 'portfolio',
    title: '个人作品集',
    desc: '编辑感排版，展示作品与联系方式',
    prompt: '做一个产品设计师的个人作品集页面：包含个人介绍、作品卡片和联系方式。',
  },
]

let seq = 0
const uid = (p) => p + '_' + (++seq) + '_' + Math.random().toString(36).slice(2, 6)

export const state = reactive({
  view: 'welcome',
  project: null,
  items: [],
  versions: [],
  activeVersionId: null,
  running: false,
  injectError: false,
  mobileTab: 'chat',
})

export const activeVersion = computed(
  () => state.versions.find((v) => v.id === state.activeVersionId) || null,
)

const sleep = (ms) => new Promise((r) => setTimeout(r, ms))
const now = () => performance.now()

/* ---------------- 项目 ---------------- */

function deriveName(text) {
  const map = [
    [/待办|todo/i, '极简待办应用'],
    [/落地页|landing|saas|flux/i, 'SaaS 落地页'],
    [/作品集|portfolio|设计师/i, '个人作品集'],
  ]
  for (const [re, name] of map) if (re.test(text)) return name
  return text.trim().slice(0, 12) || '未命名项目'
}

export function newProject() {
  state.view = 'welcome'
  state.project = null
  state.items = []
  state.versions = []
  state.activeVersionId = null
  state.running = false
  state.mobileTab = 'chat'
}

/* ---------------- 发送与运行 ---------------- */

export async function sendMessage(rawText) {
  const text = (rawText || '').trim()
  if (!text || state.running) return
  if (state.view === 'welcome') {
    state.view = 'workspace'
    state.project = { id: uid('p'), name: deriveName(text) }
  }
  state.mobileTab = 'chat'
  state.items.push({ id: uid('m'), kind: 'user', text })

  const run = reactive({
    id: uid('r'),
    kind: 'run',
    mode: 'normal',
    intent: state.versions.length ? 'modify' : 'create',
    phase: 'planning',
    steps: [],
    plan: null,
    errorLog: [],
    versionId: null,
    tokens: 0,
    cancelled: false,
    startedAt: Date.now(),
    endedAt: null,
    _resolve: null,
  })
  state.items.push(run)
  state.running = true
  try {
    await executeRun(run, text)
  } finally {
    if (run.phase !== 'waiting') state.running = false
  }
}

function addStep(run, agent, title) {
  const step = reactive({
    id: uid('s'),
    agent,
    title,
    state: 'run',
    detail: [],
    open: false,
    startedAt: Date.now(),
    ms: null,
  })
  run.steps.push(step)
  return step
}

function endStep(step, ok = true) {
  step.ms = Math.max(120, Math.round(now() - (step._t || (step._t = now()))))
  step.state = ok ? 'done' : 'fail'
}
// 记录步骤开始时间（供耗时展示）
function tickStep(step) {
  step._t = now()
}

function wait(ms, run) {
  return new Promise((res) => setTimeout(() => res(!run || !run.cancelled), ms))
}

function cancelRun(run) {
  run.cancelled = true
  if (run._resolve) {
    const r = run._resolve
    run._resolve = null
    r(false)
  }
}

export function stopRun() {
  const run = [...state.items].reverse().find((i) => i.kind === 'run' && ['planning', 'running', 'verifying', 'fixing', 'waiting'].includes(i.phase))
  if (!run) return
  cancelRun(run)
  run.phase = 'cancelled'
  run.endedAt = Date.now()
  state.running = false
}

export function approveRun(runId) {
  const run = state.items.find((i) => i.id === runId)
  if (!run || !run._resolve) return
  const r = run._resolve
  run._resolve = null
  r(true)
}

export function declineRun(runId) {
  const run = state.items.find((i) => i.id === runId)
  if (!run || !run._resolve) return
  const r = run._resolve
  run._resolve = null
  r(false)
}

async function executeRun(run, text) {
  if (run.mode === 'incident') return executeIncident(run)

  /* ---- 1. Mike 规划 ---- */
  run.phase = 'planning'
  const mike = addStep(run, 'mike', '理解需求，产出计划与 Spec')
  tickStep(mike)
  if (!(await wait(900, run))) return
  const plan = buildPlan(text, run.intent)
  mike.detail = [
    '意图识别：' + (run.intent === 'create' ? '新建应用' : '增量修改'),
    'Spec：' + plan.spec.sections.map((s) => s.name).join(' / '),
  ]
  endStep(mike, true)
  run.plan = plan
  run.phase = 'waiting'

  if (run.intent === 'create') {
    const approved = await new Promise((res) => (run._resolve = res))
    if (run.cancelled) return
    if (!approved) {
      run.phase = 'declined'
      run.endedAt = Date.now()
      state.running = false
      return
    }
  } else {
    await wait(300, run)
    if (run.cancelled) return
  }

  await generate(run, text)
}

async function generate(run, text) {
  /* ---- 2. Alex 生成 / 修改 ---- */
  run.phase = 'running'
  if (run.intent === 'modify') {
    const read = addStep(run, 'alex', '读取当前版本并应用修改')
    tickStep(read)
    read.detail = ['read_file("index.html")', '分析改动范围：局部修改，不重写其余区块']
    if (!(await wait(900, run))) return
    endStep(read, true)
  }

  const write = addStep(run, 'alex', run.intent === 'create' ? '编写页面并写入 index.html' : '写入修改后的 index.html')
  tickStep(write)
  write.detail = ['write_file("index.html", ...)']
  if (!(await wait(run.intent === 'create' ? 1500 : 1300, run))) return
  const html = buildHtml(text, run.intent)
  const v = createVersion(run, run.intent === 'create' ? '首版生成：' + summarize(text) : '按指令修改：' + summarize(text), html)
  write.detail.push('已生成 ' + v.label + ' · ' + Math.round(html.length / 1024) + ' KB')
  endStep(write, true)

  /* ---- 3. Verifier 校验 ---- */
  await verify(run)
}

async function verify(run, round = 1) {
  run.phase = 'verifying'
  const v = addStep(run, 'verifier', round === 1 ? '构建与运行时检查' : '二次校验')
  tickStep(v)
  if (!(await wait(950, run))) return

  if (state.injectError && round === 1) {
    state.injectError = false
    v.detail = [
      '✕ Uncaught TypeError: Cannot read properties of null (reading \'addEventListener\')',
      '    at index.html:214:18',
      '✕ 捕获到 1 个运行时错误，交由 Alex 修复',
    ]
    endStep(v, false)
    run.errorLog = [...v.detail]
    await repair(run)
    return
  }

  v.detail = ['静态检查：HTML 结构完整', '运行时捕获：0 个错误']
  endStep(v, true)
  finishRun(run)
}

async function repair(run) {
  run.phase = 'fixing'
  const fix = addStep(run, 'alex', '根据错误日志自动修复')
  tickStep(fix)
  fix.detail = ['定位到初始化顺序问题：DOM 尚未就绪时绑定事件', '将事件绑定移入 DOMContentLoaded 回调']
  if (!(await wait(1500, run))) return
  const html = buildHtml('修正空引用与事件绑定时机', 'repair')
  const v = createVersion(run, '自动修复运行时错误（空引用保护）', html)
  fix.detail.push('已写入 ' + v.label + '，准备重新校验')
  endStep(fix, true)
  await verify(run, 2)
}

function finishRun(run) {
  const elapsed = Date.now() - run.startedAt
  run.phase = 'done'
  run.endedAt = Date.now()
  run.tokens = 1600 + Math.round(elapsed / 8) + Math.round(Math.random() * 260)
  state.running = false
}

/* ---------------- 演示：注入运行时错误 ---------------- */
export async function simulateIncident() {
  if (state.running || !state.versions.length) return
  state.items.push({ id: uid('m'), kind: 'user', text: '（演示）页面好像报错了，帮我看看并处理一下' })
  const run = reactive({
    id: uid('r'),
    kind: 'run',
    mode: 'incident',
    intent: 'repair',
    phase: 'verifying',
    steps: [],
    plan: null,
    errorLog: [],
    versionId: null,
    tokens: 0,
    cancelled: false,
    startedAt: Date.now(),
    endedAt: null,
  })
  state.items.push(run)
  state.running = true
  state.mobileTab = 'chat'
  await executeIncident(run)
  state.running = false
}

async function executeIncident(run) {
  const v = addStep(run, 'verifier', '检测到运行时异常')
  tickStep(v)
  if (!(await wait(800, run))) return
  v.detail = [
    "Uncaught TypeError: Cannot read properties of null (reading 'addEventListener')",
    '    at index.html:214:18',
    '错误计数：1',
  ]
  endStep(v, false)
  run.errorLog = [...v.detail]
  await repair(run)
}

/* ---------------- 版本 ---------------- */
function createVersion(run, summary, html) {
  const number = state.versions.length + 1
  const version = {
    id: uid('v'),
    number,
    label: 'v' + number,
    summary,
    html,
    parentId: state.activeVersionId,
    createdAt: Date.now(),
    runId: run.id,
  }
  state.versions.push(version)
  state.activeVersionId = version.id
  run.versionId = version.id
  if (typeof window !== 'undefined' && window.innerWidth < 860) state.mobileTab = 'preview'
  return version
}

export function setActiveVersion(id) {
  if (state.versions.some((v) => v.id === id)) state.activeVersionId = id
}

export function exportActiveVersion() {
  const v = activeVersion.value
  if (!v) return
  const blob = new Blob([v.html], { type: 'text/html;charset=utf-8' })
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = (state.project?.name || 'atoms-app') + '-' + v.label + '.html'
  a.click()
  URL.revokeObjectURL(url)
}

/* ---------------- 内容构造（Mock） ---------------- */
function summarize(text) {
  const t = text.replace(/\s+/g, ' ').trim()
  return t.length > 22 ? t.slice(0, 22) + '…' : t
}

function pickKind(text) {
  if (/待办|todo|任务/i.test(text)) return 'todo'
  if (/作品集|设计师|portfolio/i.test(text)) return 'portfolio'
  return 'landing'
}

function buildPlan(text, intent) {
  if (intent === 'modify') {
    return {
      intent: 'modify',
      title: '修改计划',
      steps: [
        { title: '读取当前版本并确认改动范围', owner: 'alex', detail: '只修改指令涉及的区块，保留其余功能' },
        { title: '应用修改并写入新版本', owner: 'alex', detail: '生成新版本，不改写无关代码' },
        { title: '重新校验并预览', owner: 'verifier', detail: '静态检查 + 运行时错误捕获' },
      ],
      spec: {
        summary: summarize(text),
        sections: [{ name: '局部修改', goal: '精确命中指令提到的元素与样式' }],
        features: [summarize(text)],
        style: { vibe: '保持原风格', palette: /深色|暗/.test(text) ? '切换为暗色' : '沿用当前', font: '沿用当前' },
        acceptance: ['指令涉及的改动生效', '原有功能保持可用', '无新增运行时错误'],
      },
    }
  }
  const kind = pickKind(text)
  if (kind === 'todo') {
    return {
      intent: 'create',
      title: '极简待办应用',
      steps: [
        { title: '搭建页面结构：标题、输入区、列表、统计', owner: 'alex', detail: '单文件自包含 HTML' },
        { title: '实现交互：添加 / 勾选 / 删除 / 筛选', owner: 'alex', detail: '纯原生 JS，无外部依赖' },
        { title: '校验与预览', owner: 'verifier', detail: '检查结构完整性与运行时错误' },
      ],
      spec: {
        summary: '一个打开即用的极简待办工具，专注当下三件事',
        sections: [
          { name: 'Header', goal: '标题与剩余数量统计' },
          { name: 'Composer', goal: '输入框 + 添加按钮（回车提交）' },
          { name: 'List', goal: '任务列表，支持勾选、删除' },
          { name: 'Filter', goal: '全部 / 进行中 / 已完成' },
        ],
        features: ['添加任务（按钮或回车）', '勾选完成并划线', '悬停删除任务', '三种筛选视图切换'],
        style: { vibe: 'minimal', palette: '靛蓝 + 浅灰', font: 'system sans' },
        acceptance: ['可添加、勾选、删除任务', '筛选切换正确', '页面无运行时报错'],
      },
    }
  }
  if (kind === 'portfolio') {
    return {
      intent: 'create',
      title: '个人作品集',
      steps: [
        { title: '搭建个人介绍与作品区结构', owner: 'alex', detail: '编辑感杂志排版' },
        { title: '填充作品卡片与联系信息', owner: 'alex', detail: '响应式两栏/单栏切换' },
        { title: '校验与预览', owner: 'verifier', detail: '检查结构完整性与运行时错误' },
      ],
      spec: {
        summary: '面向产品设计师的单页作品集，克制、有呼吸感',
        sections: [
          { name: 'Hero', goal: '姓名、一句话定位、接单状态' },
          { name: 'Works', goal: '4 个作品卡片（含封面与一句话说明）' },
          { name: 'About', goal: '简介与联系邮箱' },
        ],
        features: ['作品卡片悬停反馈', '移动端单栏适配', '邮箱直达链接'],
        style: { vibe: 'editorial', palette: '暖白 + 墨黑', font: 'sans + serif 标题感' },
        acceptance: ['作品与联系方式完整展示', '窄屏不溢出'],
      },
    }
  }
  return {
    intent: 'create',
    title: 'SaaS 落地页',
    steps: [
      { title: '搭建导航与 Hero 区', owner: 'alex', detail: '主张、副文案、双 CTA' },
      { title: '编写卖点卡片与三档定价', owner: 'alex', detail: 'Pro 档高亮展示' },
      { title: '校验与预览', owner: 'verifier', detail: '检查结构完整性与运行时错误' },
    ],
    spec: {
      summary: '为数据看板产品 Flux 打造的转化型落地页',
      sections: [
        { name: 'Nav', goal: '品牌、锚点导航、试用按钮' },
        { name: 'Hero', goal: '一句话价值主张 + 双 CTA + 数据预览' },
        { name: 'Features', goal: '三张卖点卡片' },
        { name: 'Pricing', goal: '三档价格，Pro 高亮' },
      ],
      features: ['锚点平滑滚动', 'CTA 跳转到定价区', '响应式卡片布局'],
      style: { vibe: 'modern-dark', palette: '深空黑 + 电光紫 + 薄荷绿', font: 'system sans' },
      acceptance: ['导航、Hero、卖点、定价区块完整', 'CTA 可点击并滚动到目标区'],
    },
  }
}

function currentHtml() {
  return state.versions.find((v) => v.id === state.activeVersionId)?.html || ''
}

function buildHtml(text, intent) {
  const name = state.project?.name || ''
  const isTodo = name.includes('待办') || pickKind(text) === 'todo'
  const isPortfolio = name.includes('作品集') || pickKind(text) === 'portfolio'
  if (intent === 'repair') {
    if (isTodo) return todoHtml({ dark: currentHtml().includes('#0f1115'), fixed: currentHtml().includes('position:fixed'), repaired: true })
    if (isPortfolio) return portfolioHtml()
    return landingHtml()
  }
  if (isTodo) {
    const cur = currentHtml()
    return todoHtml({
      dark: /深色|暗/.test(text) || cur.includes('#0f1115'),
      fixed: /固定|底部/.test(text) || cur.includes('position:fixed'),
    })
  }
  if (isPortfolio) return portfolioHtml()
  return landingHtml()
}
