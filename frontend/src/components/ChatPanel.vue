<script setup>
import { computed, nextTick, ref, watch } from 'vue'
import { state, busy, geo, clearGeo, requestLocationCard, sendMessage, stopRun } from '../store'
import RunCard from './RunCard.vue'
import LocationCard from './LocationCard.vue'

const draft = ref('')
const scroller = ref(null)
const input = ref(null)

const hasVersions = computed(() => state.versions.length > 0)

const INTENT_LABEL = { search: '联网搜索', chat: '咨询解答', clarify: '需要你补充' }
function intentLabel(intent) {
  return INTENT_LABEL[intent] || ''
}

// 轻量安全渲染：先转义 HTML，再把 **加粗**、`行内代码` 与「- 列表」转成排版元素
function escapeHtml(s) {
  return String(s || '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
}
function inlineMd(s) {
  return s
    .replace(/\*\*(.+?)\*\*/g, '<strong>$1</strong>')
    .replace(/`([^`]+)`/g, '<code>$1</code>')
}
function renderRich(text) {
  const out = []
  for (const raw of escapeHtml(text).split(/\r?\n/)) {
    const line = raw.trim()
    if (!line) continue
    const m = line.match(/^[-*•]\s+(.*)$/)
    if (m) out.push(`<div class="li"><span class="li-dot">•</span><span>${inlineMd(m[1])}</span></div>`)
    else out.push(`<div class="ln">${inlineMd(line)}</div>`)
  }
  return out.join('')
}

function hostOf(url) {
  try {
    return new URL(url).hostname.replace(/^www\./, '')
  } catch {
    return ''
  }
}

const THINK_LABEL = {
  routing: '正在理解你的意图…',
  planning: '正在生成执行计划…',
  chat: '正在思考…',
  search: '正在联网搜索…',
  clarify: '正在整理回复…',
}
const thinkingLabel = computed(() => THINK_LABEL[state.thinkStage] || '正在处理…')

const geoShort = computed(() => (geo.city || geo.label || '').replace(/市$/, ''))
const geoSet = computed(() => !!(geo.label || geo.city))
const geoAccurate = computed(() => geoSet.value && geo.source === 'gps' && geo.lat != null)
const geoManual = computed(() => geoSet.value && geo.source === 'manual')
const geoText = computed(() => {
  if (!geoSet.value) return '设置位置'
  const s = geoShort.value || '已定位'
  if (geoAccurate.value) return s
  return s + (geoManual.value ? ' · 手动' : ' · 近似')
})
const geoClass = computed(() => ({
  ok: geoAccurate.value,
  ip: geoSet.value && !geoAccurate.value,
}))
const geoTitle = computed(() => {
  if (geoAccurate.value) return `当前位置：${geo.label || geo.city}（点击重新设置）`
  if (geoSet.value) return `位置：${geo.label || geo.city}（点击重新设置）`
  return '设置位置，用于「我这里」的天气、本地资讯等查询'
})
function onGeoClick() {
  // 在对话流中放一张位置确认卡片（不直接弹浏览器授权）
  requestLocationCard()
}
function onGeoClear() {
  clearGeo()
}

const suggestion = computed(() => {
  if (!state.project || busy.value) return ''
  const name = state.project.name || ''
  if (!state.versions.length) return ''
  if (name.includes('待办')) return '改成深色主题，并把输入框固定到底部'
  if (name.includes('作品集')) return '把整体配色换成暖色，并加上工作经历时间线'
  return '把主按钮改成更醒目的颜色，并在定价下方加一行客户评价'
})

const runningLabel = computed(() => {
  const last = [...state.items].reverse().find((i) => i.kind === 'run' && i.phase !== 'done' && i.phase !== 'declined' && i.phase !== 'cancelled')
  return state.running ? '停止生成' : ''
})

function submit() {
  const t = draft.value.trim()
  if (!t || busy.value) return
  draft.value = ''
  sendMessage(t)
  if (input.value) input.value.style.height = 'auto'
}

function useSuggestion() {
  if (!suggestion.value || busy.value) return
  sendMessage(suggestion.value)
}

function onKey(e) {
  if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) {
    e.preventDefault()
    submit()
  }
}

function autoGrow(e) {
  const el = e.target
  el.style.height = 'auto'
  el.style.height = Math.min(120, el.scrollHeight) + 'px'
}

watch(
  () => state.items,
  async () => {
    await nextTick()
    const el = scroller.value
    if (el) el.scrollTo({ top: el.scrollHeight, behavior: 'smooth' })
  },
  { deep: true },
)
</script>

<template>
  <section class="chat">
    <div ref="scroller" class="chat-scroll">
      <template v-for="item in state.items" :key="item.id">
        <div v-if="item.kind === 'user'" class="user-row">
          <div class="user-bubble">{{ item.text }}</div>
        </div>
        <div v-else-if="item.kind === 'assistant'" class="assistant-row">
          <div class="assistant-bubble">
            <span
              v-if="item.intent"
              class="a-tag"
              :class="'t-' + item.intent"
              :title="item.reason || (item.queries.length ? '检索：' + item.queries.join(' / ') : '')"
            >{{ intentLabel(item.intent) }}</span>
            <div class="a-text" v-html="renderRich(item.text)"></div>
            <div v-if="item.sources && item.sources.length" class="a-sources">
              <a
                v-for="s in item.sources"
                :key="s.url"
                class="a-src"
                :href="s.url"
                target="_blank"
                rel="noopener noreferrer"
                :title="s.snippet || s.title"
              >
                <span class="a-src-site">{{ s.site_name || hostOf(s.url) }}</span>
                <span class="a-src-title">{{ s.title }}</span>
              </a>
            </div>
          </div>
        </div>
        <LocationCard v-else-if="item.kind === 'location'" :card="item" />
        <RunCard v-else :run="item" />
      </template>
      <div v-if="state.thinking" class="assistant-row">
        <div class="assistant-bubble thinking">
          <span class="dots"><i></i><i></i><i></i></span>
          <span>{{ thinkingLabel }}</span>
        </div>
      </div>
    </div>

    <footer class="composer-wrap">
      <div v-if="state.error" class="err-banner" role="alert">
        <span>{{ state.error }}</span>
        <button class="err-x" title="关闭" @click="state.error = ''">×</button>
      </div>
      <button v-if="suggestion" class="suggest" :disabled="busy" @click="useSuggestion">
        <svg class="icon-svg" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="M8 2l1.6 4.4L14 8l-4.4 1.6L8 14l-1.6-4.4L2 8l4.4-1.6L8 2z"/></svg>
        <span class="sg-label">试试</span>
        <span class="sg-text">{{ suggestion }}</span>
        <svg class="sg-arrow" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><path d="M4 12L12 4M6 4h6v6"/></svg>
      </button>

      <div class="composer" :class="{ busy: busy }">
        <textarea
          ref="input"
          v-model="draft"
          rows="1"
          placeholder="描述你想修改的地方，或直接提问…"
          @keydown="onKey"
          @input="autoGrow"
        ></textarea>
        <div class="composer-row">
          <div class="geo-box">
            <button class="geo-chip" :class="geoClass" type="button" :title="geoTitle" @click="onGeoClick">
              <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="M8 14s4.5-3.9 4.5-7.5a4.5 4.5 0 1 0-9 0C3.5 10.1 8 14 8 14z"/><circle cx="8" cy="6.5" r="1.6"/></svg>
              <span>{{ geoText }}</span>
            </button>
            <button v-if="geoSet" class="geo-x" type="button" title="取消定位" aria-label="取消定位" @click="onGeoClear">
              <svg viewBox="0 0 12 12" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"><path d="M3 3l6 6M9 3l-6 6"/></svg>
            </button>
          </div>
          <button v-if="state.running" class="btn sm danger stop" @click="stopRun">
            <svg class="icon-svg" viewBox="0 0 16 16" fill="currentColor"><rect x="4" y="4" width="8" height="8" rx="1.5"/></svg>
            停止
          </button>
          <button v-else class="send-btn" :disabled="!draft.trim() || busy" title="发送" @click="submit">
            <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M8 12.5V4m0 0L4.2 7.8M8 4l3.8 3.8"/></svg>
          </button>
        </div>
      </div>
    </footer>
  </section>
</template>

<style scoped>
.chat { height: 100%; display: flex; flex-direction: column; min-height: 0; background: var(--bg-soft); }
.chat-scroll { flex: 1; overflow-y: auto; padding: 16px 14px 8px; display: flex; flex-direction: column; gap: 12px; scroll-behavior: smooth; }

.user-row { display: flex; justify-content: flex-end; animation: fadeUp 0.22s ease both; }
.user-bubble {
  max-width: 88%; background: #1d2130; border: 1px solid #2a3044; color: #e6e9f2;
  padding: 9px 12px; border-radius: 12px 12px 4px 12px; font-size: 13px; line-height: 1.55;
  white-space: pre-wrap; word-break: break-word;
}

.assistant-row { display: flex; justify-content: flex-start; animation: fadeUp 0.22s ease both; }
.assistant-bubble {
  max-width: 92%; background: var(--panel); border: 1px solid var(--line); color: #dfe3ee;
  padding: 9px 12px 10px; border-radius: 12px 12px 12px 4px; font-size: 13px; line-height: 1.62;
}
.a-tag {
  display: inline-block; margin-bottom: 5px; padding: 1px 7px; border-radius: 999px;
  font-size: 10.5px; line-height: 1.55; border: 1px solid transparent; user-select: none;
}
.a-tag.t-search { color: #8fc7ff; background: rgba(96, 165, 250, 0.1); border-color: rgba(96, 165, 250, 0.28); }
.a-tag.t-chat { color: #c9c1ff; background: rgba(157, 140, 255, 0.1); border-color: rgba(157, 140, 255, 0.3); }
.a-tag.t-clarify { color: #f4c553; background: rgba(251, 191, 36, 0.1); border-color: rgba(251, 191, 36, 0.28); }
.a-text { word-break: break-word; }
.a-text :deep(.ln) { margin: 0 0 3px; }
.a-text :deep(.ln:last-child), .a-text :deep(.li:last-child) { margin-bottom: 0; }
.a-text :deep(.li) { display: flex; gap: 6px; margin: 0 0 3px; }
.a-text :deep(.li-dot) { flex: none; color: #8b78ff; }
.a-text :deep(strong) { color: #f2f4fb; font-weight: 600; }
.a-text :deep(code) {
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; font-size: 12px;
  padding: 1px 4px; border-radius: 4px; background: #1a1e2b; color: #c9c1ff;
}
.a-sources { display: flex; flex-direction: column; gap: 2px; margin-top: 8px; padding-top: 7px; border-top: 1px dashed var(--line); }
.a-src {
  display: flex; align-items: center; gap: 7px; padding: 3px 6px; margin: 0 -4px; border-radius: 6px;
  text-decoration: none; font-size: 11.5px; color: var(--sub); transition: 0.14s; min-width: 0;
}
.a-src:hover { background: #1a1e2b; color: var(--text); }
.a-src-site { flex: none; max-width: 96px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; color: #9d8cff; font-size: 11px; }
.a-src-title { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.assistant-bubble.thinking { display: flex; align-items: center; gap: 8px; padding: 10px 13px; color: var(--sub); font-size: 12.5px; }
.dots { display: inline-flex; gap: 3px; }
.dots i { width: 5px; height: 5px; border-radius: 50%; background: #8b78ff; animation: dotPulse 1.2s infinite ease-in-out; }
.dots i:nth-child(2) { animation-delay: 0.18s; }
.dots i:nth-child(3) { animation-delay: 0.36s; }
@keyframes dotPulse { 0%, 80%, 100% { opacity: 0.25; transform: translateY(0); } 40% { opacity: 1; transform: translateY(-2px); } }

.composer-wrap { flex: none; padding: 8px 12px 12px; border-top: 1px solid var(--line); background: linear-gradient(180deg, rgba(15, 17, 23, 0), var(--bg-soft) 28%); }
.err-banner {
  display: flex; align-items: flex-start; gap: 8px; margin-bottom: 8px; padding: 7px 10px;
  border-radius: 9px; border: 1px solid rgba(248, 113, 113, 0.3); background: var(--red-soft);
  color: #ffc2c2; font-size: 12px; line-height: 1.5; word-break: break-word;
}
.err-banner span { flex: 1; min-width: 0; }
.err-x { flex: none; border: none; background: transparent; color: #ffb4b4; font-size: 15px; line-height: 1; padding: 0 2px; cursor: pointer; }
.err-x:hover { color: #fff; }
.suggest {
  width: 100%; display: flex; align-items: center; gap: 7px; margin-bottom: 8px;
  padding: 7px 10px; border-radius: 9px; background: rgba(157, 140, 255, 0.07);
  border: 1px dashed rgba(157, 140, 255, 0.35); color: #c9c1ff; font-size: 12px; text-align: left;
  transition: 0.15s;
}
.suggest:hover:not(:disabled) { background: rgba(157, 140, 255, 0.13); }
.suggest:disabled { opacity: 0.4; cursor: not-allowed; }
.sg-label { flex: none; color: var(--dim); font-size: 11px; }
.sg-text { flex: 1; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.sg-arrow { width: 12px; height: 12px; flex: none; opacity: 0.7; }
.suggest .icon-svg { flex: none; }

.composer { background: var(--panel); border: 1px solid var(--line-2); border-radius: var(--r-md); padding: 8px 10px 7px; transition: 0.15s; }
.composer:focus-within { border-color: rgba(157, 140, 255, 0.5); box-shadow: 0 0 0 3px rgba(124, 108, 246, 0.1); }
.composer.busy { opacity: 0.92; }
textarea {
  width: 100%; resize: none; border: none; outline: none; background: transparent;
  color: var(--text); font-size: 13px; line-height: 1.55; padding: 2px; max-height: 120px;
}
textarea::placeholder { color: #5b6376; }
.composer-row { display: flex; align-items: center; justify-content: flex-end; margin-top: 4px; }
.geo-box { display: inline-flex; align-items: center; gap: 2px; margin-right: auto; min-width: 0; }
.geo-chip {
  display: inline-flex; align-items: center; gap: 4px; height: 24px; padding: 0 8px 0 6px;
  max-width: 150px; border-radius: 999px; border: 1px solid var(--line); background: transparent;
  color: var(--dim); font-size: 11px; line-height: 1; white-space: nowrap; transition: 0.15s;
}
.geo-chip svg { width: 11px; height: 11px; flex: none; }
.geo-chip span { overflow: hidden; text-overflow: ellipsis; }
.geo-chip:hover { color: var(--sub); border-color: var(--line-2); background: rgba(255, 255, 255, 0.025); }
.geo-chip.ok { color: #7ee7a8; border-color: rgba(74, 222, 128, 0.25); background: rgba(74, 222, 128, 0.06); }
.geo-chip.ip { color: #f4c553; border-color: rgba(251, 191, 36, 0.25); background: rgba(251, 191, 36, 0.06); }
.geo-x {
  width: 20px; height: 20px; flex: none; display: grid; place-items: center; padding: 0;
  border-radius: 50%; border: none; background: transparent; color: var(--dim); transition: 0.15s;
}
.geo-x svg { width: 9px; height: 9px; }
.geo-x:hover { color: #ffb4b4; background: rgba(248, 113, 113, 0.12); }
.send-btn {
  width: 30px; height: 30px; border-radius: 9px; border: none; display: grid; place-items: center;
  background: linear-gradient(180deg, #a99bff, #8b78ff); color: #0b0c10; transition: 0.15s;
}
.send-btn svg { width: 15px; height: 15px; }
.send-btn:hover:not(:disabled) { filter: brightness(1.08); }
.send-btn:disabled { background: var(--panel-3); color: #4d5568; cursor: not-allowed; }
.stop { height: 28px; }
</style>
