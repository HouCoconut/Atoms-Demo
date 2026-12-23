/**
 * 前端状态：全部由真实后端驱动（/api + SSE）。
 * - sendMessage → POST /api/projects/{id}/messages（首次先建项目），后端先做意图识别：
 *   build → 走 Mike 规划 → 审批 → Alex 生成；chat / search / clarify → 直接回一条 assistant 消息
 * - EventSource 订阅 /api/projects/{id}/stream，事件到达即更新助手回复 / Working Process / Plan 卡片 / 版本
 * - 预览 iframe 指向 /preview/{project}/{version}/index.html，页面 onerror 经 postMessage 上报 → POST /runtime-errors 触发真实修复
 */
import { reactive, computed } from 'vue'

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

const API = '/api'
const LS_KEY = 'atoms.activeProjectId'
const ACTIVE = ['queued', 'planning', 'waiting_approval', 'approved', 'running', 'verifying', 'fixing']
const PHASE = {
  queued: 'planning',
  planning: 'planning',
  waiting_approval: 'waiting',
  approved: 'running',
  running: 'running',
  verifying: 'verifying',
  fixing: 'fixing',
  succeeded: 'done',
  failed: 'failed',
  cancelled: 'cancelled',
  declined: 'declined',
}

export const state = reactive({
  view: 'welcome',
  project: null,
  items: [],
  versions: [],
  activeVersionId: null,
  running: false,
  thinking: false, // 已发出消息、等待回复/路由结果（chat/search/clarify 或 build 的规划阶段）
  thinkStage: '', // routing | planning | chat | search | clarify
  mobileTab: 'chat',
  connected: false,
  booted: false,
  error: '',
})

export const activeVersion = computed(
  () => state.versions.find((v) => v.id === state.activeVersionId) || null,
)

export const busy = computed(() => state.running || state.thinking)

/* ---------------- 地理位置（浏览器定位 → IP 估算兜底） ---------------- */

const GEO_KEY = 'atoms.geo'
const GEO_DENIED_KEY = 'atoms.geoDenied'
const GEO_FRESH_MS = 12 * 3600 * 1000

export const geo = reactive({
  status: 'idle', // idle | requesting | ok(精确) | ip(近似) | none
  label: '',
  city: '',
  lat: null,
  lon: null,
  source: '', // gps | ip
  ts: 0,
  denied: false, // 浏览器定位权限被拒绝（持久化，避免反复弹窗）
  tried: false, // 本次页面生命周期内是否已尝试过浏览器定位
})

function initGeoCache() {
  try {
    const raw = JSON.parse(localStorage.getItem(GEO_KEY) || 'null')
    const hasPlace = raw && (raw.lat != null || raw.label || raw.city)
    if (hasPlace && Date.now() - (raw.ts || 0) < GEO_FRESH_MS) {
      Object.assign(geo, {
        status: raw.source === 'ip' ? 'ip' : 'ok',
        label: raw.label || '',
        city: raw.city || '',
        lat: raw.lat ?? null,
        lon: raw.lon ?? null,
        source: raw.source || 'gps',
        ts: raw.ts,
      })
    }
  } catch {
    /* ignore */
  }
  try {
    geo.denied = localStorage.getItem(GEO_DENIED_KEY) === '1'
  } catch {
    /* ignore */
  }
}
initGeoCache()

function saveGeoCache() {
  try {
    if (geo.lat == null && !geo.label && !geo.city) return
    localStorage.setItem(
      GEO_KEY,
      JSON.stringify({ label: geo.label, city: geo.city, lat: geo.lat, lon: geo.lon, source: geo.source, ts: geo.ts }),
    )
  } catch {
    /* ignore */
  }
}

function markDenied(denied) {
  geo.denied = denied
  try {
    localStorage.setItem(GEO_DENIED_KEY, denied ? '1' : '0')
  } catch {
    /* ignore */
  }
}

/** 浏览器精确定位（需要安全上下文 + 用户授权），失败返回错误码：1=拒绝 2=不可用 3=超时 */
function browserPosition() {
  return new Promise((resolve) => {
    if (typeof navigator === 'undefined' || !navigator.geolocation) return resolve({ ok: false, code: 2 })
    let settled = false
    const done = (v) => {
      if (!settled) {
        settled = true
        resolve(v)
      }
    }
    try {
      navigator.geolocation.getCurrentPosition(
        (p) => done({ ok: true, lat: p.coords.latitude, lon: p.coords.longitude }),
        (e) => done({ ok: false, code: (e && e.code) || 2 }),
        { enableHighAccuracy: false, timeout: 8000, maximumAge: 10 * 60 * 1000 },
      )
    } catch {
      done({ ok: false, code: 2 })
    }
  })
}

let locatePromise = null

/**
 * 获取当前位置：浏览器定位（经纬度 → 后端反查城市）→ 被拒/不可用时退回服务端按 IP 估算城市。
 * force=true 用于点击定位胶囊时强制重新获取（忽略缓存与历史拒绝）。
 */
export async function locate(force = false) {
  const hasPlace = geo.lat != null || geo.label || geo.city
  const fresh = hasPlace && Date.now() - geo.ts < GEO_FRESH_MS
  if (!force && fresh && (geo.source === 'gps' || geo.denied || geo.tried)) return geo
  if (locatePromise) return locatePromise
  locatePromise = (async () => {
    try {
      // 1) 浏览器定位
      if (force || (!geo.denied && !geo.tried)) {
        geo.tried = true
        geo.status = 'requesting'
        const pos = await browserPosition()
        if (pos.ok) {
          let info = null
          try {
            info = await api(`/geo/reverse?lat=${pos.lat}&lon=${pos.lon}`)
          } catch {
            /* 反查失败仍保留坐标，由消息接口再解析 */
          }
          Object.assign(geo, {
            status: 'ok',
            lat: pos.lat,
            lon: pos.lon,
            label: info?.label || '',
            city: info?.city || '',
            source: 'gps',
            ts: Date.now(),
          })
          markDenied(false)
          saveGeoCache()
          return geo
        }
        if (pos.code === 1) markDenied(true)
      }
      // 2) 兜底：服务端按 IP 估算（城市级，可能没有经纬度）
      try {
        const info = await api('/geo/ip')
        if (info && info.resolved !== false && (info.city || info.label)) {
          Object.assign(geo, {
            status: 'ip',
            lat: info.lat ?? null,
            lon: info.lon ?? null,
            label: info.label || info.city,
            city: info.city || '',
            source: 'ip',
            ts: Date.now(),
          })
          saveGeoCache()
          return geo
        }
      } catch {
        /* ignore */
      }
      if (!hasPlace) geo.status = 'none'
      return geo
    } finally {
      locatePromise = null
    }
  })()
  return locatePromise
}

/* ---------------- 基础设施 ---------------- */

let es = null
const seenEv = new Set()

async function api(path, { method = 'GET', body } = {}) {
  let res
  try {
    res = await fetch(API + path, {
      method,
      headers: body !== undefined ? { 'Content-Type': 'application/json' } : undefined,
      body: body !== undefined ? JSON.stringify(body) : undefined,
    })
  } catch (e) {
    const err = new Error('无法连接后端服务，请确认 FastAPI 已启动')
    err.status = 0
    throw err
  }
  let data = null
  try {
    data = await res.json()
  } catch {
    /* 非 JSON 响应 */
  }
  if (!res.ok) {
    const detail = data && data.detail
    const msg = Array.isArray(detail) ? detail.map((d) => d.msg || '').join('；') : detail || `请求失败（${res.status}）`
    const err = new Error(msg)
    err.status = res.status
    throw err
  }
  return data
}

function persistProject(id) {
  try {
    if (id) localStorage.setItem(LS_KEY, id)
    else localStorage.removeItem(LS_KEY)
  } catch {
    /* 隐私模式忽略 */
  }
}

function deriveName(text) {
  const map = [
    [/待办|todo/i, '极简待办应用'],
    [/落地页|landing|saas|flux/i, 'SaaS 落地页'],
    [/作品集|portfolio|设计师/i, '个人作品集'],
  ]
  for (const [re, name] of map) if (re.test(text)) return name
  return text.trim().slice(0, 12) || '未命名项目'
}

function closeStream() {
  if (es) {
    es.close()
    es = null
  }
  state.connected = false
}

function openStream(projectId) {
  closeStream()
  seenEv.clear()
  es = new EventSource(`${API}/projects/${projectId}/stream`)
  es.onopen = () => {
    state.connected = true
  }
  es.onerror = () => {
    state.connected = false // EventSource 会自动重连，并携带 Last-Event-ID 续传
  }
  es.onmessage = (e) => {
    try {
      applyEvent(JSON.parse(e.data))
    } catch (err) {
      console.error('[sse] 事件处理失败', err, e.data)
    }
  }
}

/* ---------------- 事件 → 视图模型 ---------------- */

function mapStep(s) {
  const st = s.status === 'running' ? 'run' : s.status === 'done' ? 'done' : 'fail'
  const startedAt = s.started_at ? new Date(s.started_at).getTime() : Date.now()
  const endedAt = s.ended_at ? new Date(s.ended_at).getTime() : null
  return reactive({
    id: s.id,
    agent: s.agent,
    title: s.title,
    state: st,
    detail: Array.isArray(s.detail) ? s.detail : [],
    open: false,
    startedAt,
    endedAt,
    ms: endedAt ? Math.max(1, endedAt - startedAt) : null,
  })
}

/** 对话型回复（chat / search / clarify）的视图模型 */
function toAssistantItem(m) {
  const meta = m.meta || {}
  return {
    id: m.id,
    kind: 'assistant',
    text: m.content || '',
    intent: meta.intent || '',
    reason: meta.reason || '',
    sources: Array.isArray(meta.sources) ? meta.sources.filter((s) => s && s.url) : [],
    queries: Array.isArray(meta.queries) ? meta.queries : [],
  }
}

function ensureRun(runId, init = {}) {
  let run = state.items.find((i) => i.kind === 'run' && i.id === runId)
  if (run) return run
  run = reactive({
    id: runId,
    kind: 'run',
    phase: init.phase || 'planning',
    status: init.status || 'queued',
    intent: init.intent || (state.versions.length ? 'modify' : 'create'),
    steps: [],
    plan: null,
    errorLog: [],
    versionId: null,
    tokens: 0,
    startedAt: Date.now(),
    endedAt: null,
    approving: false,
  })
  state.items.push(run)
  return run
}

function refreshRunning() {
  state.running = state.items.some((i) => i.kind === 'run' && ACTIVE.includes(i.status))
}

function applyEvent(ev) {
  if (!ev || seenEv.has(ev.id)) return
  seenEv.add(ev.id)
  const p = ev.payload || {}
  switch (ev.type) {
    case 'message.created': {
      const m = p.message
      if (!m) break
      if (m.role === 'user') {
        if (state.items.some((i) => i.kind === 'user' && i.id === m.id)) break
        state.items.push({ id: m.id, kind: 'user', text: m.content })
      } else if (m.role === 'assistant') {
        state.thinking = false
        state.thinkStage = ''
        if (state.items.some((i) => i.kind === 'assistant' && i.id === m.id)) break
        state.items.push(toAssistantItem(m))
      }
      break
    }
    case 'turn.started':
      state.thinking = true
      state.thinkStage = p.stage || 'routing'
      break
    case 'turn.stage':
      state.thinking = true
      if (p.stage) state.thinkStage = p.stage
      break
    case 'route.decided':
      // build：继续等待 run.created（仍在规划）；其余意图等待 assistant 消息
      state.thinkStage = p.intent === 'build' ? 'planning' : p.intent || state.thinkStage
      break
    case 'message.failed': {
      state.thinking = false
      state.thinkStage = ''
      // SSE 重连会回放历史事件：只对近期的失败弹提示，避免刷新页面后被旧错误刷屏
      const ts = ev.created_at ? new Date(ev.created_at).getTime() : 0
      if (!ts || Date.now() - ts < 120000) state.error = `处理失败：${p.error || '未知错误'}`
      break
    }
    case 'run.created':
      state.thinking = false
      state.thinkStage = ''
      ensureRun(ev.run_id, { phase: 'planning', status: 'queued' })
      refreshRunning()
      break
    case 'run.status':
      onRunStatus(ev.run_id, p)
      break
    case 'step.started': {
      if (!p.step) break
      const run = ensureRun(ev.run_id)
      if (run.steps.some((s) => s.id === p.step.id)) break
      run.steps.push(mapStep(p.step))
      break
    }
    case 'step.finished': {
      const run = ensureRun(ev.run_id)
      const step = run.steps.find((s) => s.id === p.step_id)
      if (!step) break
      step.state = p.status === 'done' ? 'done' : 'fail'
      step.detail = Array.isArray(p.detail) ? p.detail : []
      step.endedAt = Date.now()
      step.ms = Math.max(1, step.endedAt - step.startedAt)
      if (p.status !== 'done') step.open = true
      break
    }
    case 'card.plan':
      onPlan(ev.run_id, p)
      break
    case 'card.version':
      onVersion(ev.run_id, p.version)
      break
    case 'verify.result':
      onVerify(ev.run_id, p)
      break
  }
}

function onRunStatus(runId, p) {
  const run = ensureRun(runId)
  if (p.status) {
    run.status = p.status
    run.phase = PHASE[p.status] || run.phase
  }
  if (p.intent) run.intent = p.intent
  if (typeof p.tokens === 'number' && p.tokens > 0) run.tokens = p.tokens
  if (p.error) run.errorLog = [p.error]
  if (p.status === 'succeeded' || p.status === 'failed' || p.status === 'cancelled' || p.status === 'declined') {
    run.endedAt = run.endedAt || Date.now()
  }
  refreshRunning()
}

function onPlan(runId, p) {
  const run = ensureRun(runId)
  const plan = p.plan || {}
  if (plan.intent) run.intent = plan.intent
  run.plan = { intent: plan.intent, title: plan.title, steps: plan.plan || [], spec: plan.spec }
  const meta = p.meta || {}
  const tokens = (meta.input_tokens || 0) + (meta.output_tokens || 0)
  if (tokens) run.tokens = tokens
}

function onVersion(runId, v) {
  if (!v) return
  const run = ensureRun(runId)
  if (!state.versions.some((x) => x.id === v.id)) {
    state.versions.push({
      id: v.id,
      number: v.number,
      label: v.label,
      summary: v.summary || '',
      html: v.html || '',
      createdAt: v.created_at,
      parentId: v.parent_version_id,
      runId: v.run_id || runId,
      size: v.size || 0,
    })
  }
  state.activeVersionId = v.id
  run.versionId = v.id
  if (typeof window !== 'undefined' && window.innerWidth < 860) state.mobileTab = 'preview'
}

function onVerify(runId, p) {
  const run = ensureRun(runId)
  run.verifyRound = p.round || 1
  if (p.passed === false && Array.isArray(p.errors) && p.errors.length) run.errorLog = p.errors
}

/* ---------------- 项目 / 发送 ---------------- */

export async function bootstrap() {
  if (state.booted) return
  state.booted = true
  let pid = null
  try {
    pid = localStorage.getItem(LS_KEY)
  } catch {
    /* ignore */
  }
  if (!pid) return
  try {
    await loadProject(pid)
  } catch {
    persistProject(null)
    state.view = 'welcome'
  }
}

async function loadProject(pid) {
  const proj = await api(`/projects/${pid}`)
  state.project = { id: proj.id, name: proj.name }
  state.items = []
  state.versions = []
  state.activeVersionId = null
  state.error = ''
  seenEv.clear()

  for (const v of [...(proj.versions || [])].reverse()) {
    state.versions.push({
      id: v.id,
      number: v.number,
      label: v.label,
      summary: v.summary || '',
      html: v.html || '',
      createdAt: v.created_at,
      parentId: v.parent_version_id,
      runId: v.run_id,
      size: v.size || 0,
    })
  }
  state.activeVersionId = proj.active_version_id || state.versions[state.versions.length - 1]?.id || null

  const runsAsc = [...(proj.runs || [])].reverse()
  const runById = {}
  for (const r of runsAsc) {
    const run = reactive({
      id: r.id,
      kind: 'run',
      phase: PHASE[r.status] || 'planning',
      status: r.status,
      intent: r.intent || 'create',
      steps: [],
      plan: null,
      errorLog: r.status === 'failed' && r.error ? [r.error] : [],
      versionId: null,
      tokens: (r.tokens_in || 0) + (r.tokens_out || 0),
      startedAt: r.created_at ? new Date(r.created_at).getTime() : Date.now(),
      endedAt: r.ended_at ? new Date(r.ended_at).getTime() : null,
      approving: false,
    })
    for (const s of r.steps || []) run.steps.push(mapStep(s))
    const rv = [...state.versions].reverse().find((v) => v.runId === r.id)
    if (rv) run.versionId = rv.id
    runById[r.id] = run
  }

  // 按消息时间线重组：用户气泡 + 助手回复 + 携带 Plan 的 run 卡片
  for (const m of proj.messages || []) {
    if (m.role === 'user') {
      state.items.push({ id: m.id, kind: 'user', text: m.content })
    } else if (m.role === 'assistant') {
      state.items.push(toAssistantItem(m))
    } else if (m.role === 'card' && m.meta && m.meta.type === 'plan' && runById[m.meta.run_id]) {
      const run = runById[m.meta.run_id]
      const plan = m.meta.plan || {}
      if (plan.intent) run.intent = plan.intent
      run.plan = { intent: plan.intent, title: plan.title, steps: plan.plan || [], spec: plan.spec }
      if (!state.items.includes(run)) state.items.push(run)
    }
  }
  for (const r of runsAsc) {
    const run = runById[r.id]
    if (!state.items.includes(run)) state.items.push(run)
  }

  state.view = 'workspace'
  refreshRunning()
  openStream(pid)
}

export function newProject() {
  closeStream()
  persistProject(null)
  state.view = 'welcome'
  state.project = null
  state.items = []
  state.versions = []
  state.activeVersionId = null
  state.running = false
  state.thinking = false
  state.thinkStage = ''
  state.mobileTab = 'chat'
  state.error = ''
}

export async function sendMessage(rawText) {
  const text = (rawText || '').trim()
  if (!text || state.running || state.thinking) return
  state.error = ''
  if (state.view === 'welcome') {
    state.view = 'workspace'
    state.project = { id: null, name: deriveName(text) }
  }
  state.mobileTab = 'chat'
  state.thinking = true
  state.thinkStage = 'locating'
  try {
    if (!state.project?.id) {
      const proj = await api('/projects', { method: 'POST', body: { name: deriveName(text) } })
      state.project = { id: proj.id, name: proj.name }
      persistProject(proj.id)
      openStream(proj.id)
    }
    // 附带当前位置（浏览器定位优先，失败退回 IP 城市估算）；拿不到位置也不阻塞发送
    let g = null
    try {
      g = await locate()
    } catch {
      /* ignore */
    }
    state.thinkStage = 'routing'
    state.thinking = true
    const body = { content: text }
    if (g && g.source === 'gps' && g.lat != null && g.lon != null) {
      body.location = { lat: g.lat, lon: g.lon, source: 'gps' }
    } else if (g && (g.label || g.city)) {
      body.location = {
        source: 'ip',
        label: g.label || g.city,
        city: g.city || undefined,
        ...(g.lat != null && g.lon != null ? { lat: g.lat, lon: g.lon } : {}),
      }
    } else if (g && g.lat != null && g.lon != null) {
      body.location = { lat: g.lat, lon: g.lon, source: 'gps' }
    }
    // 后端先落库并做意图识别：run.created / message.created(assistant) / message.failed 经 SSE 回来再更新视图
    await api(`/projects/${state.project.id}/messages`, { method: 'POST', body })
  } catch (err) {
    state.thinking = false
    state.thinkStage = ''
    state.error = err.status === 409 ? err.message : `发送失败：${err.message}`
    if (!state.project?.id) {
      state.view = 'welcome'
      state.project = null
    }
  }
}

/* ---------------- 审批 / 停止 ---------------- */

export async function approveRun(runId) {
  const run = state.items.find((i) => i.kind === 'run' && i.id === runId)
  if (!run || run.approving) return
  run.approving = true
  state.error = ''
  try {
    await api(`/runs/${runId}/approve`, { method: 'POST' })
    if (run.phase === 'waiting') {
      run.phase = 'running'
      run.status = 'approved'
    }
    state.running = true
  } catch (err) {
    state.error = `批准失败：${err.message}`
  } finally {
    run.approving = false
  }
}

export async function declineRun(runId) {
  const run = state.items.find((i) => i.kind === 'run' && i.id === runId)
  if (!run || run.approving) return
  run.approving = true
  state.error = ''
  try {
    await api(`/runs/${runId}/decline`, { method: 'POST' })
    run.phase = 'declined'
    run.status = 'declined'
    run.endedAt = Date.now()
    refreshRunning()
  } catch (err) {
    state.error = `操作失败：${err.message}`
  } finally {
    run.approving = false
  }
}

export async function stopRun() {
  const run = [...state.items].reverse().find((i) => i.kind === 'run' && ['planning', 'waiting', 'running', 'verifying', 'fixing'].includes(i.phase))
  if (!run) return
  state.error = ''
  try {
    await api(`/runs/${run.id}/cancel`, { method: 'POST' })
    run.phase = 'cancelled'
    run.status = 'cancelled'
    run.endedAt = Date.now()
    refreshRunning()
  } catch (err) {
    state.error = `停止失败：${err.message}`
  }
}

/* ---------------- 运行时错误 → 真实自动修复 ---------------- */

async function postRuntimeError(runId, payload) {
  state.error = ''
  try {
    await api(`/runs/${runId}/runtime-errors`, { method: 'POST', body: payload })
    state.running = true
  } catch (err) {
    state.error = err.status === 409 ? err.message : `上报运行时错误失败：${err.message}`
  }
}

function reportFromPreview(payload) {
  if (state.running || !payload || !payload.message) return
  const v = activeVersion.value
  if (!v?.runId) return
  const run = state.items.find((i) => i.kind === 'run' && i.id === v.runId)
  if (!run || run.phase !== 'done') return
  postRuntimeError(v.runId, {
    message: String(payload.message).slice(0, 500),
    source: payload.source ? String(payload.source).slice(0, 200) : 'index.html',
    lineno: Number(payload.lineno) || 0,
    colno: Number(payload.colno) || 0,
    stack: payload.stack ? String(payload.stack).slice(0, 1500) : undefined,
  })
}

if (typeof window !== 'undefined') {
  // 预览 iframe（sandbox，无 same-origin）里注入的脚本通过 postMessage 上报 onerror / unhandledrejection
  window.addEventListener('message', (e) => {
    const d = e.data
    if (!d || d.source !== 'atoms-preview' || d.type !== 'runtime-error') return
    reportFromPreview(d.payload)
  })
}

/** 工具栏「演示自修复」：上报一条模拟运行时错误，走真实 Verifier → Alex 修复链路 */
export async function simulateIncident() {
  const v = activeVersion.value
  if (!v || !v.runId || state.running) return
  const run = state.items.find((i) => i.kind === 'run' && i.id === v.runId)
  if (!run || run.phase !== 'done') return
  await postRuntimeError(v.runId, {
    message: "TypeError: Cannot read properties of null (reading 'addEventListener')",
    source: 'index.html',
    lineno: 214,
    colno: 18,
  })
}

/* ---------------- 版本 / 预览 / 导出 ---------------- */

export function setActiveVersion(id) {
  if (!state.versions.some((v) => v.id === id)) return
  state.activeVersionId = id
  if (state.project?.id) {
    api(`/projects/${state.project.id}/rollback`, { method: 'POST', body: { version_id: id } }).catch(() => {})
  }
}

export function previewSrc(v = activeVersion.value) {
  if (!v || !state.project?.id) return ''
  return `/preview/${state.project.id}/${v.id}/index.html`
}

export function exportActiveVersion() {
  const v = activeVersion.value
  if (!v) return
  const a = document.createElement('a')
  a.href = `${API}/versions/${v.id}/download`
  a.download = ''
  document.body.appendChild(a)
  a.click()
  a.remove()
}
