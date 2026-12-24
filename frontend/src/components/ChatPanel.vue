<script setup>
import { computed, nextTick, ref, watch } from 'vue'
import { state, busy, activeVersion, sendMessage, retryFailedTurn, stopRun, enqueueMessage, removeQueueItem, clearQueue, reorderQueue, toggleQueuePause, sendQueueItemNow, editQueueItem } from '../store'
import RunCard from './RunCard.vue'
import LocationCard from './LocationCard.vue'
import StackCard from './StackCard.vue'

const draft = ref('')
const scroller = ref(null)
const input = ref(null)
const editingId = ref('')
const editText = ref('')
const dragId = ref('')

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

// 位置只在后台记录（store.geo / localStorage），不在界面上展示

// 「试试」：后端在版本完成后用模型生成的下一步修改建议（≤30 字，按当前版本存取）；没有建议就不显示
// 用户点 × 关掉后按版本 id 记住（localStorage），该版本不再显示；新版本的建议照常出现
const SG_KEY = 'atoms.sgDismissed'
const dismissed = ref(new Set())
try {
  const saved = JSON.parse(localStorage.getItem(SG_KEY) || '[]')
  if (Array.isArray(saved)) dismissed.value = new Set(saved.slice(-300))
} catch {
  /* ignore */
}
function dismissSuggestion() {
  const v = activeVersion.value
  if (!v) return
  dismissed.value.add(v.id)
  try {
    localStorage.setItem(SG_KEY, JSON.stringify([...dismissed.value].slice(-300)))
  } catch {
    /* ignore */
  }
}

const suggestion = computed(() => {
  if (!state.project || busy.value) return ''
  const v = activeVersion.value
  if (!v || !state.versions.length) return ''
  if (dismissed.value.has(v.id)) return ''
  return v.suggestion || ''
})

const runningLabel = computed(() => {
  const last = [...state.items].reverse().find((i) => i.kind === 'run' && i.phase !== 'done' && i.phase !== 'declined' && i.phase !== 'cancelled')
  return state.running ? '停止生成' : ''
})

function submit() {
  const t = draft.value.trim()
  if (!t) return
  if (busy.value) enqueueMessage(t) // 忙碌时不打断当前任务，按 Return 进入队列
  else sendMessage(t)
  draft.value = ''
  if (input.value) input.value.style.height = 'auto'
}

/* ---------------- 队列面板 ---------------- */

function startEdit(q) {
  editingId.value = q.id
  editText.value = q.text
  nextTick(() => {
    const el = document.querySelector('.q-edit')
    if (el) {
      el.focus()
      el.select()
    }
  })
}

function commitEdit(q) {
  if (editingId.value !== q.id) return
  if (!editText.value.trim()) return
  editQueueItem(q.id, editText.value)
  editingId.value = ''
}

function cancelEdit() {
  editingId.value = ''
}

function onDragStart(e, q) {
  dragId.value = q.id
  try {
    e.dataTransfer.effectAllowed = 'move'
    e.dataTransfer.setData('text/plain', q.id)
  } catch {
    /* ignore */
  }
}

function onDragOver(e) {
  if (!dragId.value) return
  e.preventDefault()
  try {
    e.dataTransfer.dropEffect = 'move'
  } catch {
    /* ignore */
  }
}

function onDrop(e, q) {
  e.preventDefault()
  let from = dragId.value
  if (!from) {
    try {
      from = e.dataTransfer.getData('text/plain')
    } catch {
      from = ''
    }
  }
  if (from && from !== q.id) reorderQueue(from, q.id)
  dragId.value = ''
}

function onDragEnd() {
  dragId.value = ''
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
              <button
                class="a-src-toggle"
                type="button"
                :aria-expanded="!!item.showSources"
                :title="item.showSources ? '收起参考来源' : '展开参考来源'"
                @click="item.showSources = !item.showSources"
              >
                <svg class="a-src-chev" :class="{ open: item.showSources }" viewBox="0 0 12 12" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><path d="M4.5 2.5L8 6l-3.5 3.5"/></svg>
                <span>参考来源</span>
                <span class="a-src-count">{{ item.sources.length }}</span>
              </button>
              <div v-if="item.showSources" class="a-src-list">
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
        </div>
        <LocationCard v-else-if="item.kind === 'location'" :card="item" />
        <StackCard v-else-if="item.kind === 'stack'" :card="item" />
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
        <button
          v-if="state.failedTurn?.text"
          class="err-retry"
          type="button"
          :disabled="busy"
          :title="'重新发送：' + state.failedTurn.text"
          @click="retryFailedTurn"
        >{{ busy ? '处理中…' : '重试' }}</button>
        <button class="err-x" title="关闭" @click="state.error = ''">×</button>
      </div>
      <div v-if="suggestion" class="suggest" :class="{ disabled: busy }">
        <button class="sg-main" type="button" :disabled="busy" title="发送这条建议" @click="useSuggestion">
          <svg class="icon-svg" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="M8 2l1.6 4.4L14 8l-4.4 1.6L8 14l-1.6-4.4L2 8l4.4-1.6L8 2z"/></svg>
          <span class="sg-label">试试</span>
          <span class="sg-text">{{ suggestion }}</span>
          <svg class="sg-arrow" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><path d="M4 12L12 4M6 4h6v6"/></svg>
        </button>
        <button class="sg-close" type="button" title="关闭这条建议" aria-label="关闭建议" @click="dismissSuggestion">
          <svg viewBox="0 0 12 12" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round"><path d="M3 3l6 6M9 3l-6 6"/></svg>
        </button>
      </div>

      <div v-if="state.queue.length" class="queue-panel" :class="{ paused: state.queuePaused }">
        <div class="q-head">
          <button
            class="q-collapse"
            type="button"
            :aria-expanded="!state.queueCollapsed"
            :title="state.queueCollapsed ? '展开队列' : '折叠队列'"
            @click="state.queueCollapsed = !state.queueCollapsed"
          >
            <svg class="q-chev" :class="{ open: !state.queueCollapsed }" viewBox="0 0 12 12" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><path d="M2.5 4.5L6 8l3.5-3.5" /></svg>
            <span class="q-title">队列</span>
            <span class="q-count">{{ state.queue.length }}</span>
          </button>
          <div class="q-actions">
            <button class="q-act" type="button" :title="state.queuePaused ? '继续处理队列（P）' : '暂停处理队列（P）'" @click="toggleQueuePause">{{ state.queuePaused ? '继续' : '暂停' }}</button>
            <button class="q-act" type="button" title="清空队列" @click="clearQueue">清空</button>
          </div>
        </div>
        <ul v-if="!state.queueCollapsed" class="q-list">
          <li
            v-for="q in state.queue"
            :key="q.id"
            class="q-item"
            :class="{ paused: state.queuePaused, drag: dragId === q.id }"
            draggable="true"
            @dragstart="onDragStart($event, q)"
            @dragover="onDragOver"
            @drop="onDrop($event, q)"
            @dragend="onDragEnd"
          >
            <span class="q-grip" aria-hidden="true">⋮⋮</span>
            <template v-if="editingId === q.id">
              <input
                v-model="editText"
                class="q-edit"
                aria-label="编辑排队消息"
                @keydown.enter.prevent="commitEdit(q)"
                @keydown.esc.prevent="cancelEdit"
              />
              <button class="q-act" type="button" @click="commitEdit(q)">保存</button>
              <button class="q-act" type="button" @click="cancelEdit">取消</button>
            </template>
            <template v-else>
              <span class="q-text" :title="q.text">{{ q.text }}</span>
              <button
                class="q-act"
                type="button"
                :disabled="busy"
                :title="busy ? '当前任务结束后会自动发送' : '立即发送这条消息'"
                @click="sendQueueItemNow(q.id)"
              >发送</button>
              <button class="q-act" type="button" @click="startEdit(q)">编辑</button>
              <button class="q-act danger" type="button" @click="removeQueueItem(q.id)">移除</button>
            </template>
          </li>
        </ul>
      </div>

      <div class="composer" :class="{ busy: busy }">
        <textarea
          ref="input"
          v-model="draft"
          rows="1"
          :placeholder="busy ? '按 Return 排队…' : '描述你想修改的地方，或直接提问…'"
          @keydown="onKey"
          @input="autoGrow"
        ></textarea>
        <div class="composer-row">
          <!-- 发送 / 队列 / 停止合并为一个按钮：忙碌且输入框为空时显示「停止」，否则显示「发送（空闲）/ 加入队列（忙碌）」 -->
          <button
            v-if="busy && !draft.trim()"
            class="send-btn stop"
            type="button"
            title="停止生成"
            aria-label="停止生成"
            @click="stopRun"
          >
            <svg viewBox="0 0 16 16" fill="currentColor"><rect x="4" y="4" width="8" height="8" rx="1.8" /></svg>
          </button>
          <button
            v-else
            class="send-btn"
            :class="{ queue: busy }"
            :disabled="!draft.trim()"
            :title="busy ? '加入队列（Return）' : '发送'"
            @click="submit"
          >
            <svg v-if="!busy" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M8 12.5V4m0 0L4.2 7.8M8 4l3.8 3.8"/></svg>
            <svg v-else viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="M3 4h10M3 8h6M3 12h4M11.5 9.5l2 2-2 2"/></svg>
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
.a-sources { margin-top: 8px; padding-top: 5px; border-top: 1px dashed var(--line); }
.a-src-toggle {
  display: inline-flex; align-items: center; gap: 4px; padding: 2px 6px 2px 3px; margin-left: -4px;
  border: none; border-radius: 6px; background: transparent; color: var(--sub); font-size: 11.5px; line-height: 1.5;
  transition: 0.14s;
}
.a-src-toggle:hover { background: #1a1e2b; color: var(--text); }
.a-src-chev { width: 10px; height: 10px; flex: none; transition: transform 0.16s ease; }
.a-src-chev.open { transform: rotate(90deg); }
.a-src-count {
  min-width: 16px; padding: 0 4px; border-radius: 999px; background: #1a1e2b; color: #9d8cff;
  font-size: 10px; line-height: 15px; text-align: center;
}
.a-src-list { display: flex; flex-direction: column; gap: 2px; margin-top: 4px; animation: fadeUp 0.18s ease both; }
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
.err-retry {
  flex: none; height: 22px; padding: 0 9px; border-radius: 6px; font-size: 11.5px; cursor: pointer;
  color: #ffd0d0; background: rgba(248, 113, 113, 0.16); border: 1px solid rgba(248, 113, 113, 0.38);
}
.err-retry:hover:not(:disabled) { background: rgba(248, 113, 113, 0.26); color: #fff; }
.err-retry:disabled { opacity: 0.5; cursor: not-allowed; }
.err-x { flex: none; border: none; background: transparent; color: #ffb4b4; font-size: 15px; line-height: 1; padding: 0 2px; cursor: pointer; }
.err-x:hover { color: #fff; }
.suggest {
  width: 100%; display: flex; align-items: center; gap: 2px; margin-bottom: 8px;
  padding: 0 4px 0 0; border-radius: 9px; background: rgba(157, 140, 255, 0.07);
  border: 1px dashed rgba(157, 140, 255, 0.35); color: #c9c1ff; font-size: 12px;
  transition: 0.15s;
}
.suggest:hover { background: rgba(157, 140, 255, 0.13); }
.sg-main {
  flex: 1; min-width: 0; display: flex; align-items: center; gap: 7px;
  padding: 7px 4px 7px 10px; border: none; border-radius: 9px 0 0 9px; background: transparent;
  color: inherit; font-size: 12px; text-align: left; cursor: pointer;
}
.suggest.disabled .sg-main { opacity: 0.4; cursor: not-allowed; }
.sg-close {
  flex: none; width: 22px; height: 22px; display: grid; place-items: center; padding: 0;
  border: none; border-radius: 6px; background: transparent; color: var(--dim); transition: 0.14s;
}
.sg-close svg { width: 9px; height: 9px; }
.sg-close:hover { background: rgba(248, 113, 113, 0.16); color: #ffb4b4; }
.sg-label { flex: none; color: var(--dim); font-size: 11px; }
.sg-text { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.sg-arrow { width: 12px; height: 12px; flex: none; opacity: 0.7; }
.suggest .icon-svg { flex: none; }

.composer { background: var(--panel); border: 1px solid var(--line-2); border-radius: var(--r-md); padding: 8px 10px 7px; transition: 0.15s; }
.composer:focus-within { border-color: rgba(157, 140, 255, 0.5); box-shadow: 0 0 0 3px rgba(124, 108, 246, 0.1); }
.composer.busy { opacity: 0.92; }

/* 消息队列面板（忙碌时按 Return 排队，当前任务结束后自动发送） */
.queue-panel { margin-bottom: 8px; border: 1px solid var(--line); border-radius: 10px; background: var(--panel); overflow: hidden; }
.queue-panel.paused { border-color: rgba(251, 191, 36, 0.35); }
.q-head { display: flex; align-items: center; gap: 6px; padding: 4px 6px 4px 4px; }
.q-collapse {
  display: inline-flex; align-items: center; gap: 4px; flex: none; padding: 2px 5px 2px 3px;
  border: none; border-radius: 6px; background: transparent; color: var(--sub); font-size: 11.5px; line-height: 1.5; transition: 0.14s;
}
.q-collapse:hover { background: #1a1e2b; color: var(--text); }
.q-chev { width: 11px; height: 11px; flex: none; transform: rotate(-90deg); transition: transform 0.16s ease; }
.q-chev.open { transform: rotate(0deg); }
.q-title { color: var(--text); }
.q-count { min-width: 16px; padding: 0 4px; border-radius: 999px; background: #1a1e2b; color: #9d8cff; font-size: 10px; line-height: 15px; text-align: center; }
.q-actions { display: flex; gap: 2px; flex: none; margin-left: auto; }
.q-act {
  border: none; background: transparent; color: var(--sub); font-size: 11px; line-height: 1.5;
  padding: 2px 6px; border-radius: 6px; transition: 0.14s; white-space: nowrap;
}
.q-act:hover:not(:disabled) { background: #1a1e2b; color: var(--text); }
.q-act:disabled { opacity: 0.38; cursor: not-allowed; }
.q-act.danger:hover:not(:disabled) { color: #ffb4b4; background: var(--red-soft); }
.q-list { list-style: none; margin: 0; padding: 0 6px 4px; display: flex; flex-direction: column; gap: 3px; max-height: 156px; overflow-y: auto; }
.q-item {
  display: flex; align-items: center; gap: 4px; padding: 3px 3px 3px 2px;
  border-radius: 7px; background: #171a24; border: 1px solid transparent; transition: border-color 0.14s, opacity 0.14s;
  animation: fadeUp 0.18s ease both;
}
.q-item:hover { border-color: var(--line); }
.q-item.paused { opacity: 0.72; }
.q-item.drag { opacity: 0.4; }
.q-grip { flex: none; color: #4d5568; font-size: 10px; line-height: 1; letter-spacing: -1px; padding: 0 2px; cursor: grab; user-select: none; }
.q-text { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; color: var(--text); font-size: 12px; }
.q-edit {
  flex: 1; min-width: 0; background: #0f1117; border: 1px solid rgba(157, 140, 255, 0.45);
  border-radius: 6px; color: var(--text); font-size: 12px; line-height: 1.5; padding: 2px 6px; outline: none;
}
.send-btn.queue { background: var(--panel-3); color: #c9c1ff; }
.send-btn.queue:hover:not(:disabled) { background: #232838; filter: none; }
textarea {
  width: 100%; resize: none; border: none; outline: none; background: transparent;
  color: var(--text); font-size: 13px; line-height: 1.55; padding: 2px; max-height: 120px;
}
textarea::placeholder { color: #5b6376; }
.composer-row { display: flex; align-items: center; justify-content: flex-end; margin-top: 4px; }
.send-btn {
  width: 30px; height: 30px; border-radius: 9px; border: none; display: grid; place-items: center;
  background: linear-gradient(180deg, #a99bff, #8b78ff); color: #0b0c10; transition: 0.15s;
}
.send-btn svg { width: 15px; height: 15px; }
.send-btn:hover:not(:disabled) { filter: brightness(1.08); }
.send-btn:disabled { background: var(--panel-3); color: #4d5568; cursor: not-allowed; }
.send-btn.stop { background: rgba(157, 140, 255, 0.16); color: #c9c1ff; border: 1px solid rgba(157, 140, 255, 0.42); }
.send-btn.stop:hover { filter: brightness(1.12); background: rgba(157, 140, 255, 0.26); }
</style>
