/**
 * 前端状态：全部由真实后端驱动（/api + SSE）。
 * - sendMessage → POST /api/projects/{id}/messages（首次先建项目），后端先做意图识别：
 *   build → 走 Mike 规划 → 审批 → Alex 生成；chat / search / clarify → 直接回一条 assistant 消息
 * - EventSource 订阅 /api/projects/{id}/stream，事件到达即更新助手回复 / Working Process / Plan 卡片 / 版本
 * - 预览 iframe 指向 /preview/{project}/{version}/index.html，页面 onerror 经 postMessage 上报 → POST /runtime-errors 触发真实修复
 */
import { reactive, computed, watch } from 'vue'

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

/* ---------------- 面板布局（侧栏宽度 / 对话列宽度 / 侧栏折叠，记在 localStorage） ---------------- */

const LAYOUT_KEY = 'atoms.layout'
const SIDE_DEFAULT = 196
const SIDE_MIN = 168
const SIDE_MAX = 340
const CHAT_DEFAULT_WIDE = 392
const CHAT_DEFAULT_NARROW = 360
const CHAT_MIN = 300
const CHAT_MAX = 760
const PREVIEW_MIN = 320 // 预览区至少保留的宽度
const RESTORE_W = 36 // 侧栏折叠后左侧恢复条的宽度
const DRAWER_DEFAULT = 840 // 右侧抽屉（代码 / 版本）默认宽度
const DRAWER_MIN = 360
const DRAWER_MAX = 1200
const DRAWER_LEGACY_DEFAULT = 560 // 上一版默认宽度：只存过这个值（没手动拖过）的用户按新默认处理

function readLayout() {
  try {
    return JSON.parse(localStorage.getItem(LAYOUT_KEY) || 'null') || {}
  } catch {
    return {}
  }
}

function saveLayout() {
  try {
    localStorage.setItem(
      LAYOUT_KEY,
      JSON.stringify({
        sideW: state.sideWidth,
        chatW: state.chatWidth,
        sideHidden: state.sideHidden,
        drawerW: state.drawerWidth,
      }),
    )
  } catch {
    /* ignore */
  }
}

const _layout = readLayout()
const _savedDrawerW = Number(_layout.drawerW)
const _drawerW =
  _savedDrawerW && _savedDrawerW !== DRAWER_LEGACY_DEFAULT ? _savedDrawerW : DRAWER_DEFAULT
/** 默认值：窄屏（≤1240）对话列默认 360，宽屏 392 */
export const LAYOUT_DEFAULT = {
  sideW: SIDE_DEFAULT,
  chatW: typeof window !== 'undefined' && window.innerWidth <= 1240 ? CHAT_DEFAULT_NARROW : CHAT_DEFAULT_WIDE,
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
  drawer: null, // 右侧抽屉：null | 'code'（代码）| 'versions'（版本）
  sideWidth: Math.round(Math.min(SIDE_MAX, Math.max(SIDE_MIN, Number(_layout.sideW) || SIDE_DEFAULT))),
  chatWidth: Math.round(Math.min(CHAT_MAX, Math.max(CHAT_MIN, Number(_layout.chatW) || LAYOUT_DEFAULT.chatW))),
  sideHidden: !!_layout.sideHidden,
  drawerWidth: Math.round(Math.min(DRAWER_MAX, Math.max(DRAWER_MIN, _drawerW))),
  connected: false,
  booted: false,
  error: '',
  failedTurn: null, // 最近一次路由/回复失败的消息：{ messageId, text } —— 错误条上可一键重发
  history: [], // 历史会话列表：[{id, name, createdAt, updatedAt, versions, firstMessage}]
  queue: [], // 消息队列：[{id, text}] —— 忙碌时按 Return 排队，当前轮次结束后自动接着发
  queuePaused: false, // 暂停自动处理队列（P 键 / 面板按钮）
  queueCollapsed: false, // 队列面板折叠状态
})

export const activeVersion = computed(
  () => state.versions.find((v) => v.id === state.activeVersionId) || null,
)

export const busy = computed(() => state.running || state.thinking)

/* ---------------- 布局：拖拽调宽 / 折叠侧栏 ---------------- */

export function clampSideWidth(w) {
  const vw = typeof window !== 'undefined' ? window.innerWidth : 1440
  const max = Math.max(SIDE_MIN, Math.min(SIDE_MAX, vw - 520))
  return Math.round(Math.min(max, Math.max(SIDE_MIN, w)))
}

export function clampChatWidth(w) {
  const vw = typeof window !== 'undefined' ? window.innerWidth : 1440
  const side = state.sideHidden ? RESTORE_W : state.sideWidth
  const max = Math.max(CHAT_MIN, Math.min(CHAT_MAX, vw - side - PREVIEW_MIN))
  return Math.round(Math.min(max, Math.max(CHAT_MIN, w)))
}

export function clampDrawerWidth(w) {
  const vw = typeof window !== 'undefined' ? window.innerWidth : 1440
  const max = Math.max(DRAWER_MIN, Math.min(DRAWER_MAX, vw - 200)) // 左侧至少露出 200px
  return Math.round(Math.min(max, Math.max(DRAWER_MIN, w)))
}

/** persist=false 用于拖拽过程中（松手时统一 persistLayout） */
let sidePref = state.sideWidth // 用户最近一次设定的宽度（窗口临时变窄时只夹显示值，不丢设定）
let chatPref = state.chatWidth
let drawerPref = state.drawerWidth

export function setDrawerWidth(w, persist = true) {
  drawerPref = w
  state.drawerWidth = clampDrawerWidth(w)
  if (persist) saveLayout()
}

export function resetDrawerWidth() {
  setDrawerWidth(DRAWER_DEFAULT)
}

export function setSideWidth(w, persist = true) {
  sidePref = w
  state.sideWidth = clampSideWidth(w)
  state.chatWidth = clampChatWidth(chatPref ?? state.chatWidth) // 侧栏变宽时预览区至少留 PREVIEW_MIN
  if (persist) saveLayout()
}

export function setChatWidth(w, persist = true) {
  chatPref = w
  state.chatWidth = clampChatWidth(w)
  if (persist) saveLayout()
}

export function resetSideWidth() {
  setSideWidth(SIDE_DEFAULT)
}

export function resetChatWidth() {
  setChatWidth(LAYOUT_DEFAULT.chatW)
}

export function persistLayout() {
  saveLayout()
}

/** 折叠 / 展开最左侧侧栏（隐藏后左侧留一条 36px 恢复条） */
export function toggleSidebar(force) {
  state.sideHidden = typeof force === 'boolean' ? force : !state.sideHidden
  state.chatWidth = clampChatWidth(chatPref ?? state.chatWidth)
  saveLayout()
}

/** 窗口尺寸变化后把两列宽度重新夹回合法范围（保留用户设定，窗口恢复后回到原宽度） */
export function fitLayout() {
  state.sideWidth = clampSideWidth(sidePref ?? state.sideWidth)
  state.chatWidth = clampChatWidth(chatPref ?? state.chatWidth)
  state.drawerWidth = clampDrawerWidth(drawerPref ?? state.drawerWidth)
}

/* ---------------- 右侧抽屉：代码 / 版本（按需滑出，默认关闭） ---------------- */

export function openDrawer(tab) {
  if (tab !== 'code' && tab !== 'versions') return
  state.drawer = state.drawer === tab ? null : tab
}

export function closeDrawer() {
  state.drawer = null
}

/* ---------------- 地理位置（在对话流卡片中确认，不直接弹浏览器授权） ---------------- */

const GEO_KEY = 'atoms.geo'

export const geo = reactive({
  label: '',
  city: '',
  lat: null,
  lon: null,
  source: '', // gps | ip | manual
  ts: 0,
})

function initGeoCache() {
  try {
    const raw = JSON.parse(localStorage.getItem(GEO_KEY) || 'null')
    if (raw && (raw.label || raw.city)) {
      Object.assign(geo, {
        label: raw.label || '',
        city: raw.city || '',
        lat: raw.lat ?? null,
        lon: raw.lon ?? null,
        source: raw.source || 'ip',
        ts: raw.ts || 0,
      })
    }
  } catch {
    /* ignore */
  }
}
initGeoCache()

function saveGeoCache() {
  try {
    if (!geo.label && !geo.city) return
    localStorage.setItem(
      GEO_KEY,
      JSON.stringify({ label: geo.label, city: geo.city, lat: geo.lat, lon: geo.lon, source: geo.source, ts: geo.ts }),
    )
  } catch {
    /* ignore */
  }
}

/** 取消定位：清掉已确认的位置（之后的本地类提问会重新在对话里请你确认） */
export function clearGeo() {
  Object.assign(geo, { label: '', city: '', lat: null, lon: null, source: '', ts: 0 })
  try {
    localStorage.removeItem(GEO_KEY)
    localStorage.removeItem('atoms.geoDenied')
  } catch {
    /* ignore */
  }
}

function applyGeo(loc) {
  if (!loc || !(loc.label || loc.city)) return
  Object.assign(geo, {
    label: loc.label || loc.city,
    city: loc.city || '',
    lat: loc.lat ?? null,
    lon: loc.lon ?? null,
    source: loc.source || 'ip',
    ts: Date.now(),
  })
  saveGeoCache()
}

/** 浏览器精确定位：只在用户点击「浏览器精确定位」后调用（浏览器此时才会弹授权）。失败返回错误码：1=拒绝 2=不可用 3=超时 */
export function requestBrowserPosition() {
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
        { enableHighAccuracy: false, timeout: 10000, maximumAge: 10 * 60 * 1000 },
      )
    } catch {
      done({ ok: false, code: 2 })
    }
  })
}

/** 对话流中的位置确认卡片（消息驱动；status: pending | resolved | skipped | expired） */
function toLocationCard(m) {
  const meta = m.meta || {}
  return reactive({
    id: m.id,
    kind: 'location',
    status: meta.status || 'pending',
    text: meta.text || '',
    messageId: meta.message_id || null,
    location: meta.location || null,
    input: '',
    busy: false,
    error: '',
  })
}

function upsertLocationCard(m) {
  const meta = m.meta || {}
  let card = state.items.find((i) => i.kind === 'location' && i.id === m.id)
  if (card) {
    if (meta.status) card.status = meta.status
    card.location = meta.location || null
    return card
  }
  card = toLocationCard(m)
  state.items.push(card)
  return card
}

/** 对话流中的技术栈确认卡片（status: pending | accepted | declined | expired） */
function toStackCard(m) {
  const meta = m.meta || {}
  return reactive({
    id: m.id,
    kind: 'stack',
    status: meta.status || 'pending',
    text: meta.text || '',
    messageId: meta.message_id || null,
    stack: meta.stack || '',
    notice: meta.notice || '',
    busy: false,
    error: '',
  })
}

function upsertStackCard(m) {
  const meta = m.meta || {}
  let card = state.items.find((i) => i.kind === 'stack' && i.id === m.id)
  if (card) {
    if (meta.status) card.status = meta.status
    return card
  }
  card = toStackCard(m)
  state.items.push(card)
  return card
}

/** 提交技术栈确认卡片：confirm=同意改用 React + Vite 并重放原消息；cancel=放弃本次生成 */
export async function confirmStack(card, action) {
  if (!card || card.busy) return
  card.busy = true
  card.error = ''
  try {
    const res = await api(`/stack-cards/${card.id}/confirm`, { method: 'POST', body: { action } })
    card.status = res.status
    if (res.replaying) {
      state.thinking = true
      state.thinkStage = 'routing'
    }
  } catch (err) {
    const msg = err.message || '操作失败，请重试'
    if (/已失效|已处理/.test(msg)) {
      card.status = 'expired'
      card.error = ''
    } else {
      card.error = msg
    }
  } finally {
    card.busy = false
    setTimeout(dispatchQueue, 0) // 取消技术栈确认后若队列里还有消息，继续自动发送
  }
}

/** 从定位胶囊发起：在对话流里放一张位置确认卡片（已有待确认的卡片则复用） */
export async function requestLocationCard() {
  if (!state.project?.id) return null
  const existing = state.items.find((i) => i.kind === 'location' && i.status === 'pending')
  if (existing) return existing
  state.error = ''
  try {
    const m = await api(`/projects/${state.project.id}/location/request`, { method: 'POST' })
    return m && m.id ? upsertLocationCard(m) : null
  } catch (err) {
    state.error = `无法发起位置确认：${err.message}`
    return null
  }
}

/** 提交位置确认卡片里的选择：{action:'ip'} | {action:'gps',lat,lon} | {action:'manual',label} | {action:'skip'} */
export async function confirmLocation(card, payload) {
  if (!card || card.busy) return
  card.busy = true
  card.error = ''
  try {
    const res = await api(`/location-cards/${card.id}/confirm`, { method: 'POST', body: payload })
    card.status = res.status
    card.location = res.location || null
    if (res.location) {
      // 浏览器定位的经纬度只在本地保存（服务端只落城市级信息）
      if (payload.action === 'gps' && payload.lat != null && payload.lon != null) {
        res.location.lat = payload.lat
        res.location.lon = payload.lon
      }
      applyGeo(res.location)
    }
    if (res.replaying) {
      state.thinking = true
      state.thinkStage = 'routing'
    }
  } catch (err) {
    const msg = err.message || '操作失败，请重试'
    if (/已失效|已处理/.test(msg)) {
      card.status = 'expired'
      card.error = ''
    } else {
      card.error = msg
    }
  } finally {
    card.busy = false
    setTimeout(dispatchQueue, 0) // 跳过位置卡片后若队列里还有消息，继续自动发送
  }
}

/* ---------------- 消息队列 ---------------- */
// 智能体忙碌时输入框仍可打字：Return 不打断当前任务，而是把这条指令排进输入框上方的「队列」面板，
// 当前轮次结束（busy 变回 false）后按顺序自动发出。支持暂停 / 继续（P）、编辑、移除、拖动排序、清空。

let queueSeq = 0

/** 有待确认的卡片（位置 / 技术栈）时先不自动发队列消息（否则新消息会让卡片过期） */
function hasPendingCard() {
  return state.items.some(
    (i) => (i.kind === 'location' || i.kind === 'stack') && i.status === 'pending',
  )
}

export function enqueueMessage(rawText) {
  const text = (rawText || '').trim()
  if (!text) return null
  const wasEmpty = state.queue.length === 0
  const item = { id: `q${++queueSeq}`, text }
  state.queue.push(item)
  if (wasEmpty) state.queueCollapsed = false // 第一条进入时自动展开面板
  return item
}

export function editQueueItem(id, rawText) {
  const text = (rawText || '').trim()
  const item = state.queue.find((q) => q.id === id)
  if (!item || !text) return false
  item.text = text
  return true
}

export function removeQueueItem(id) {
  state.queue = state.queue.filter((q) => q.id !== id)
}

export function clearQueue() {
  state.queue = []
  state.queuePaused = false
}

/** 拖动排序：把 fromId 移到 toId 的位置 */
export function reorderQueue(fromId, toId) {
  const from = state.queue.findIndex((q) => q.id === fromId)
  const to = state.queue.findIndex((q) => q.id === toId)
  if (from < 0 || to < 0 || from === to) return
  const [moved] = state.queue.splice(from, 1)
  state.queue.splice(to, 0, moved)
}

export function toggleQueuePause() {
  if (!state.queue.length) return
  state.queuePaused = !state.queuePaused
  if (!state.queuePaused) dispatchQueue()
}

/** 立即发送某一条队列消息（仅空闲时可用；忙碌时由轮次结束自动发送） */
export async function sendQueueItemNow(id) {
  const idx = state.queue.findIndex((q) => q.id === id)
  if (idx < 0 || busy.value) return
  const [item] = state.queue.splice(idx, 1)
  const ok = await sendMessage(item.text)
  if (!ok) {
    state.queue.splice(Math.min(idx, state.queue.length), 0, item)
    state.queuePaused = true
  }
}

let dispatching = false

async function dispatchQueue() {
  if (dispatching || !state.queue.length) return
  if (state.queuePaused || busy.value || hasPendingCard()) return
  dispatching = true
  const item = state.queue.shift()
  let ok = false
  try {
    ok = await sendMessage(item.text)
  } finally {
    dispatching = false
    if (!ok) {
      state.queue.unshift(item)
      state.queuePaused = true
      if (!state.error) state.error = '队列消息发送失败，已暂停自动发送'
    } else if (!busy.value && state.queue.length && !state.queuePaused && !hasPendingCard()) {
      setTimeout(dispatchQueue, 0)
    }
  }
}

// 当前轮次结束（回复到达 / run 终态 / 停止）后自动接着发下一条
watch(busy, (b) => {
  if (!b) dispatchQueue()
})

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
    showSources: false, // 参考来源默认折叠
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
    triggerMessageId: init.triggerMessageId || null, // 触发本次 run 的用户消息（失败重试时用它取原文）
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

function isFreshEvent(ev) {
  const ts = ev && ev.created_at ? new Date(ev.created_at).getTime() : 0
  return !ts || Date.now() - ts < 15000
}

let histTimer = null
function refreshHistorySoon() {
  clearTimeout(histTimer)
  histTimer = setTimeout(() => {
    loadHistory()
  }, 250)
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
        if (isFreshEvent(ev)) refreshHistorySoon()
        if (state.items.some((i) => i.kind === 'assistant' && i.id === m.id)) break
        state.items.push(toAssistantItem(m))
      } else if (m.role === 'card' && m.meta && m.meta.type === 'location') {
        // 对话流中的位置确认卡片（等待用户选择，不再有「思考中」占位）
        state.thinking = false
        state.thinkStage = ''
        upsertLocationCard(m)
      } else if (m.role === 'card' && m.meta && m.meta.type === 'stack') {
        // 技术栈不支持：先如实告知并等用户确认是否改用 React + Vite
        state.thinking = false
        state.thinkStage = ''
        upsertStackCard(m)
      }
      break
    }
    case 'card.stack': {
      const card = state.items.find((i) => i.kind === 'stack' && i.id === p.card_id)
      if (card && p.status) card.status = p.status
      break
    }
    case 'card.location': {
      const card = state.items.find((i) => i.kind === 'location' && i.id === p.card_id)
      if (card) {
        if (p.status) card.status = p.status
        card.location = p.location || null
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
      if (!ts || Date.now() - ts < 120000) {
        state.error = `处理失败：${p.error || '未知错误'}`
        const u = state.items.find((i) => i.kind === 'user' && i.id === p.message_id)
        state.failedTurn = u?.text ? { messageId: p.message_id, text: u.text } : null
      }
      break
    }
    case 'run.created':
      state.thinking = false
      state.thinkStage = ''
      ensureRun(ev.run_id, { phase: 'planning', status: 'queued', triggerMessageId: p.message_id || null })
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
      if (isFreshEvent(ev)) refreshHistorySoon()
      onVersion(ev.run_id, p.version)
      break
    case 'card.suggestion': {
      // 版本完成后模型生成的一句修改建议 → 挂到对应版本上，「试试」按钮直接用它
      const v = state.versions.find((x) => x.id === p.version_id)
      if (v && p.suggestion) v.suggestion = p.suggestion
      break
    }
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
      suggestion: v.suggestion || '', // 版本完成后模型生成的下一步修改建议（≤30 字）
      html: v.html || '',
      files: v.files || null,
      built: !!v.built,
      bundleFiles: v.bundle_files || [],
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
  loadHistory()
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

/* ---------------- 历史会话 ---------------- */

export async function loadHistory() {
  try {
    const res = await api('/projects')
    state.history = (res.items || []).map((p) => ({
      id: p.id,
      name: p.name || '未命名会话',
      createdAt: p.created_at || '',
      updatedAt: p.updated_at || p.created_at || '',
      versions: p.version_count || 0,
      firstMessage: p.first_message || '',
    }))
  } catch {
    /* 列表拉取失败不影响当前会话 */
  }
}

export async function openProject(id) {
  if (!id) return
  if (state.view === 'workspace' && state.project?.id === id) return
  if (state.running || state.thinking) {
    state.error = '当前会话仍在处理中，请等待完成或先停止后再切换会话'
    return
  }
  state.error = ''
  state.mobileTab = 'chat'
  try {
    await loadProject(id)
    persistProject(id)
  } catch (err) {
    state.error = `打开会话失败：${err.message}`
    if (err.status === 404) {
      try {
        if (localStorage.getItem(LS_KEY) === id) persistProject(null)
      } catch {
        /* ignore */
      }
      if (state.project?.id === id) {
        state.project = null
        state.view = 'welcome'
      }
      loadHistory()
    }
  }
}

export async function deleteProject(id) {
  if (!id) return
  state.error = ''
  try {
    await api(`/projects/${id}`, { method: 'DELETE' })
    state.history = state.history.filter((h) => h.id !== id)
    if (state.project?.id === id) newProject()
    loadHistory()
  } catch (err) {
    state.error = err.status === 409 ? err.message : `删除失败：${err.message}`
  }
}

async function loadProject(pid) {
  const proj = await api(`/projects/${pid}`)
  state.project = { id: proj.id, name: proj.name }
  state.items = []
  state.versions = []
  state.activeVersionId = null
  state.drawer = null
  state.error = ''
  state.failedTurn = null
  seenEv.clear()

  for (const v of [...(proj.versions || [])].reverse()) {
    state.versions.push({
      id: v.id,
      number: v.number,
      label: v.label,
      summary: v.summary || '',
      suggestion: v.suggestion || '',
      html: v.html || '',
      files: v.files || null,
      built: !!v.built,
      bundleFiles: v.bundle_files || [],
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
      triggerMessageId: r.trigger_message_id || null,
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

  // 按消息时间线重组：用户气泡 + 助手回复 + 位置确认卡片 + 携带 Plan 的 run 卡片
  for (const m of proj.messages || []) {
    if (m.role === 'user') {
      state.items.push({ id: m.id, kind: 'user', text: m.content })
    } else if (m.role === 'assistant') {
      state.items.push(toAssistantItem(m))
    } else if (m.role === 'card' && m.meta && m.meta.type === 'location') {
      state.items.push(toLocationCard(m))
    } else if (m.role === 'card' && m.meta && m.meta.type === 'stack') {
      state.items.push(toStackCard(m))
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
  state.thinking = false
  state.thinkStage = ''
  state.queue = []
  state.queuePaused = false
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
  state.drawer = null
  state.error = ''
  state.failedTurn = null
  state.queue = []
  state.queuePaused = false
}

export async function sendMessage(rawText) {
  const text = (rawText || '').trim()
  if (!text || state.running || state.thinking) return false
  state.error = ''
  state.failedTurn = null
  if (state.view === 'welcome') {
    state.view = 'workspace'
    state.project = { id: null, name: deriveName(text) }
  }
  state.mobileTab = 'chat'
  state.thinking = true
  state.thinkStage = 'routing'
  try {
    if (!state.project?.id) {
      const proj = await api('/projects', { method: 'POST', body: { name: deriveName(text) } })
      state.project = { id: proj.id, name: proj.name }
      persistProject(proj.id)
      openStream(proj.id)
      loadHistory()
    }
    // 只附带「用户已在对话中确认过」的位置；没有位置时后端会在对话流里发位置确认卡片，不会直接弹浏览器授权
    const body = { content: text }
    if (geo.label || geo.city) {
      if (geo.lat != null && geo.lon != null && geo.source === 'gps') {
        body.location = { lat: geo.lat, lon: geo.lon, source: 'gps' }
      } else if (geo.source === 'manual') {
        body.location = { source: 'manual', label: geo.label || geo.city, city: geo.city || undefined }
      } else {
        body.location = { source: 'ip', label: geo.label || geo.city, city: geo.city || undefined }
      }
    }
    // 后端先落库并做意图识别：run.created / message.created(assistant/位置卡片) / message.failed 经 SSE 回来再更新视图
    await api(`/projects/${state.project.id}/messages`, { method: 'POST', body })
    return true
  } catch (err) {
    state.thinking = false
    state.thinkStage = ''
    state.error = err.status === 409 ? err.message : `发送失败：${err.message}`
    if (!state.project?.id) {
      state.view = 'welcome'
      state.project = null
    }
    return false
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

/* ---------------- 失败重试：用触发该 run 的原始指令重新发送 ---------------- */

/** 取触发某次 run 的用户消息原文（优先按 triggerMessageId，缺失时回退到它之前最近的一条用户消息） */
export function runPromptText(run) {
  if (!run) return ''
  if (run.triggerMessageId) {
    const m = state.items.find((i) => i.kind === 'user' && i.id === run.triggerMessageId)
    if (m && m.text) return m.text
  }
  const idx = state.items.indexOf(run)
  for (let i = (idx < 0 ? state.items.length : idx) - 1; i >= 0; i--) {
    const it = state.items[i]
    if (it.kind === 'user' && it.text) return it.text
  }
  return ''
}

/** 重试失败的 run：把原始指令重新发一遍（走正常的意图路由 → 规划/审批/生成流程） */
export async function retryRun(runId) {
  if (busy.value) return false
  const run = state.items.find((i) => i.kind === 'run' && i.id === runId)
  if (!run) return false
  const text = runPromptText(run)
  if (!text) {
    state.error = '找不到这条失败记录对应的原始指令，请在输入框重新描述后再发送'
    return false
  }
  return sendMessage(text)
}

/** 路由 / 对话回复失败后，在错误条上一键重新发送上一条用户消息 */
export async function retryFailedTurn() {
  const text = state.failedTurn?.text
  if (!text || busy.value) return false
  state.error = ''
  state.failedTurn = null
  return sendMessage(text)
}

/* ---------------- 运行时错误 → 真实自动修复 ---------------- */

async function postRuntimeError(runId, payload) {
  try {
    const res = await api(`/runs/${runId}/runtime-errors`, { method: 'POST', body: payload })
    // 服务端可能忽略（过期版本 / 扩展噪音）：只有真正受理（会转 fixing）才进入 running
    if (res && res.accepted) state.running = true
  } catch (err) {
    // 已达自动修复上限 / 状态已变化（409）：静默结束，不再弹红色横幅（继续修改请直接在对话框发消息）
    if (err.status === 409) return
    state.error = `上报运行时错误失败：${err.message}`
  }
}

// 浏览器扩展（MetaMask 等）注入脚本的报错不属于页面自身缺陷，直接忽略
const EXT_NOISE_RE = /[a-z0-9-]+-extension:\/\/|Failed to connect to MetaMask/i

function reportFromPreview(payload) {
  if (state.running || !payload || !payload.message) return
  if (EXT_NOISE_RE.test(`${payload.message}\n${payload.source || ''}\n${payload.stack || ''}`)) return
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

let storageSyncTimer = null
let pendingStorage = null

// 预览页注入的 localStorage 兼容层把变更 postMessage 出来 → 防抖回写后端（按项目保存，刷新/重开工作台后恢复）
function scheduleStorageSync(payload) {
  const pid = state.project?.id
  if (!pid || !payload || typeof payload !== 'object') return
  pendingStorage = { pid, local: payload.local || {} }
  if (storageSyncTimer) return
  storageSyncTimer = setTimeout(async () => {
    storageSyncTimer = null
    const job = pendingStorage
    pendingStorage = null
    if (!job) return
    try {
      await api(`/projects/${job.pid}/storage`, { method: 'POST', body: { data: { local: job.local } } })
    } catch {
      /* 回写失败不打扰用户：下次写入会再试 */
    }
  }, 600)
}

if (typeof window !== 'undefined') {
  // 预览 iframe（sandbox，无 same-origin）里注入的脚本通过 postMessage 上报 onerror / unhandledrejection 与存储变更
  window.addEventListener('message', (e) => {
    const d = e.data
    if (!d || d.source !== 'atoms-preview') return
    if (d.type === 'runtime-error') reportFromPreview(d.payload)
    else if (d.type === 'storage-sync') scheduleStorageSync(d.payload)
  })
  window.addEventListener('resize', () => fitLayout())
  // Esc 关闭右侧代码/版本抽屉；P 暂停 / 继续处理队列（输入框内打字时不触发）
  window.addEventListener('keydown', (e) => {
    if (e.key === 'Escape' && state.drawer) closeDrawer()
    if ((e.key === 'p' || e.key === 'P') && !e.ctrlKey && !e.metaKey && !e.altKey) {
      const t = e.target
      const tag = t && t.tagName
      if (tag === 'INPUT' || tag === 'TEXTAREA' || (t && t.isContentEditable)) return
      if (state.queue.length) toggleQueuePause()
    }
  })
}

/* ---------------- 版本 / 预览 / 导出 ---------------- */

/** 下载某一版本的完整工程源码 ZIP（后端提供干净源码：package.json / index.html / src/** / vite.config.js）。 */
export async function downloadSourceZip(version) {
  if (!version?.id) return ''
  const res = await fetch(`${API}/versions/${version.id}/download`, { method: 'GET' })
  if (!res.ok) throw new Error(`下载失败（HTTP ${res.status}）`)
  const blob = await res.blob()
  const cd = res.headers.get('content-disposition') || ''
  const m = /filename="?([^";]+)"?/i.exec(cd)
  const filename = (m && decodeURIComponent(m[1])) || `atoms-${version.label || 'source'}.zip`
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = filename
  document.body.appendChild(a)
  a.click()
  a.remove()
  setTimeout(() => URL.revokeObjectURL(url), 30000)
  return filename
}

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
