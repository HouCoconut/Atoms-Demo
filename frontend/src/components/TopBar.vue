<script setup>
import { computed, ref } from 'vue'
import { state, newProject, openProject, deleteProject, toggleSidebar, setSideWidth, resetSideWidth, persistLayout } from '../store'

const totalTokens = computed(() =>
  state.items.filter((i) => i.kind === 'run').reduce((s, r) => s + (r.tokens || 0), 0),
)
const statusText = computed(() => (state.running ? '生成中' : state.versions.length ? '已就绪' : '空闲'))
const statusClass = computed(() => (state.running ? 'accent' : state.versions.length ? 'green' : ''))
const fmt = (n) => (n >= 1000 ? (n / 1000).toFixed(1) + 'k' : String(n))

/* ---------------- 历史会话列表 ---------------- */

const activeId = computed(() => (state.view === 'workspace' ? state.project?.id : null))
const armed = ref('') // 二次确认删除的会话 id
let armedTimer = null

// 折叠状态记在本地（默认展开）
const HIST_KEY = 'atoms.histCollapsed'
const histOpen = ref(true)
try {
  histOpen.value = localStorage.getItem(HIST_KEY) !== '1'
} catch {
  /* ignore */
}
function toggleHist() {
  histOpen.value = !histOpen.value
  try {
    localStorage.setItem(HIST_KEY, histOpen.value ? '0' : '1')
  } catch {
    /* ignore */
  }
}

function onOpen(h) {
  armed.value = ''
  openProject(h.id)
}

function onDelete(h) {
  if (armed.value !== h.id) {
    armed.value = h.id
    clearTimeout(armedTimer)
    armedTimer = setTimeout(() => {
      armed.value = ''
    }, 5000)
    return
  }
  armed.value = ''
  clearTimeout(armedTimer)
  deleteProject(h.id)
}
/* ---------------- 侧栏宽度拖拽（双击恢复默认） ---------------- */

function startSideDrag(e) {
  if (e.button !== undefined && e.button !== 0) return
  e.preventDefault()
  const startX = e.clientX
  const startW = state.sideWidth
  document.body.classList.add('col-resizing')
  const move = (ev) => setSideWidth(startW + ev.clientX - startX, false)
  const stop = () => {
    window.removeEventListener('pointermove', move)
    window.removeEventListener('pointerup', stop)
    window.removeEventListener('pointercancel', stop)
    document.body.classList.remove('col-resizing')
    persistLayout()
  }
  window.addEventListener('pointermove', move)
  window.addEventListener('pointerup', stop)
  window.addEventListener('pointercancel', stop)
}
</script>

<template>
  <aside class="side" :style="{ '--side-w': state.sideWidth + 'px' }">
    <div class="sidebar">
    <div class="side-head">
      <button class="brand" title="回到首页" @click="newProject">
        <span class="mark"><i></i></span>
        <span class="brand-name">Atoms</span>
      </button>
      <button class="side-toggle" type="button" title="折叠侧栏" aria-label="折叠侧栏" @click="toggleSidebar()">
        <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="M2 3.5h12v9H2zM6 3.5v9M10.6 6.4L8.9 8l1.7 1.6" /></svg>
      </button>
    </div>

    <template v-if="state.view === 'workspace'">
      <div class="divider"></div>

      <button class="new-chat" type="button" title="新建对话" @click="newProject">
        <span class="nc-plus" aria-hidden="true">
          <svg viewBox="0 0 12 12" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round"><path d="M6 2.2v7.6M2.2 6h7.6" /></svg>
        </span>
        <span class="label">新建对话</span>
      </button>

      <div class="proj-block">
        <span class="section-label">当前会话</span>
        <span class="proj" :title="state.project?.name">{{ state.project?.name }}</span>
        <span class="pill status" :class="statusClass">
          <span class="dot" :class="{ spinning: state.running }"></span>
          <span class="st-text">{{ statusText }}</span>
        </span>
      </div>
    </template>

    <div class="divider"></div>

    <div class="hist">
      <button
        class="hist-head"
        type="button"
        :aria-expanded="histOpen"
        :title="histOpen ? '收起历史会话' : '展开历史会话'"
        @click="toggleHist"
      >
        <svg class="hist-chev" :class="{ open: histOpen }" viewBox="0 0 12 12" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><path d="M4.5 2.5L8 6l-3.5 3.5"/></svg>
        <span class="section-label">历史会话</span>
        <span class="hist-count">{{ state.history.length }}</span>
      </button>
      <div v-if="histOpen && state.history.length" class="hist-list">
        <div
          v-for="h in state.history"
          :key="h.id"
          class="hist-item"
          :class="{ active: h.id === activeId }"
          :title="h.firstMessage || h.name"
          @click="onOpen(h)"
        >
          <div class="hist-main">
            <span class="hist-name">{{ h.name }}</span>
          </div>
          <button
            class="hist-del"
            :class="{ armed: armed === h.id }"
            type="button"
            :title="armed === h.id ? '再点一次确认删除' : '删除会话'"
            @click.stop="onDelete(h)"
          >
            <template v-if="armed === h.id">删除?</template>
            <svg v-else viewBox="0 0 12 12" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"><path d="M3 3l6 6M9 3l-6 6"/></svg>
          </button>
        </div>
      </div>
      <p v-else-if="histOpen" class="hist-empty">还没有历史会话</p>
    </div>

    <template v-if="state.view === 'workspace'">
      <span v-if="totalTokens" class="pill mono tokens" :title="'本次会话累计 tokens：' + totalTokens">
        <span class="t-label">tokens</span><span class="t-num">{{ fmt(totalTokens) }}</span>
      </span>
    </template>
    </div>
    <div
      class="side-resizer"
      role="separator"
      aria-orientation="vertical"
      aria-label="调整侧栏宽度"
      title="拖动调整侧栏宽度（双击恢复默认）"
      @pointerdown="startSideDrag"
      @dblclick="resetSideWidth"
    ></div>
  </aside>
</template>

<style scoped>
.side {
  position: relative; flex: none; width: var(--side-w, 196px); min-height: 0; display: flex;
}
.sidebar {
  flex: 1; min-width: 0; min-height: 0; overflow: hidden;
  display: flex; flex-direction: column; gap: 10px;
  padding: 14px 12px 16px;
  background: #0e1016;
}
.side-head { display: flex; align-items: center; justify-content: space-between; gap: 4px; min-width: 0; }
.side-toggle {
  flex: none; width: 22px; height: 22px; display: grid; place-items: center; padding: 0;
  border: none; border-radius: 6px; background: transparent; color: var(--dim); transition: 0.14s;
}
.side-toggle:hover { background: #1a1e2b; color: var(--text); }
.side-toggle svg { width: 14px; height: 14px; }
/* 侧栏右缘拖拽条 */
.side-resizer { position: absolute; top: 0; right: -4px; bottom: 0; z-index: 10; width: 8px; cursor: col-resize; touch-action: none; }
.side-resizer::after {
  content: ''; position: absolute; top: 0; bottom: 0; left: 50%; width: 1px;
  transform: translateX(-50%); background: transparent; transition: background 0.15s, width 0.15s;
}
.side-resizer:hover::after, .side-resizer:active::after { background: rgba(157, 140, 255, 0.6); width: 2px; }
.brand {
  display: inline-flex; align-items: center; gap: 8px; min-width: 0;
  background: none; border: none; color: var(--text); padding: 2px 4px;
}
.mark {
  width: 22px; height: 22px; border-radius: 7px; display: grid; place-items: center; flex: none;
  background: radial-gradient(circle at 30% 25%, #c7bdff, #7c6cf6 55%, #3b2fa8);
  box-shadow: 0 0 0 1px rgba(157, 140, 255, 0.35), 0 0 18px rgba(124, 108, 246, 0.35);
}
.mark i { width: 6px; height: 6px; border-radius: 50%; background: #0b0c10; display: block; }
.brand-name { font-weight: 600; letter-spacing: -0.01em; font-size: 15px; }

.divider { height: 1px; flex: none; background: var(--line); margin: 2px -12px 2px; }

/* ---- 新建对话：幽灵行（与会话条目同款的透明行，悬停才出底色） ---- */
.new-chat {
  display: flex; align-items: center; gap: 7px; width: calc(100% + 8px); height: 32px;
  margin: 0 -4px; padding: 0 4px 0 8px;
  border: none; border-radius: 8px; background: transparent; color: var(--text);
  font-size: 12.5px; line-height: 1.45; text-align: left; transition: 0.14s;
}
.new-chat:hover { background: #141823; }
.new-chat:active { background: #1a1e2b; }
.nc-plus {
  flex: none; width: 18px; height: 18px; border-radius: 50%; display: grid; place-items: center;
  background: rgba(124, 108, 246, 0.16); color: #b6a8ff; transition: 0.14s;
}
.new-chat:hover .nc-plus { background: rgba(124, 108, 246, 0.3); color: #d6ceff; }
.nc-plus svg { width: 10px; height: 10px; }

.proj-block { display: flex; flex-direction: column; align-items: flex-start; gap: 6px; min-width: 0; padding: 0 4px; }
.section-label { font-size: 10.5px; color: var(--dim); letter-spacing: 0.04em; white-space: nowrap; }
.proj {
  font-size: 13px; font-weight: 500; color: var(--text); line-height: 1.45; word-break: break-word;
  display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden;
}
.pill.status { align-self: flex-start; }
.pill.tokens { align-self: flex-start; gap: 5px; font-size: 10.5px; }

/* ---- 历史会话（可折叠） ---- */
.hist { flex: 1; min-height: 0; display: flex; flex-direction: column; gap: 3px; margin: 0 -4px; }
.hist-head {
  display: flex; align-items: center; gap: 3px; width: 100%; padding: 3px 6px 3px 3px;
  border: none; border-radius: 6px; background: transparent; color: var(--dim); text-align: left; transition: 0.14s;
}
.hist-head:hover { background: #141823; color: var(--sub); }
.hist-chev { width: 10px; height: 10px; flex: none; transition: transform 0.16s ease; }
.hist-chev.open { transform: rotate(90deg); }
.hist-head .section-label { color: inherit; }
.hist-count { margin-left: auto; font-size: 10px; color: var(--dim); font-family: var(--mono); }
.hist-list { flex: 1; min-height: 0; overflow-y: auto; display: flex; flex-direction: column; gap: 2px; padding: 0 2px 2px 0; }
.hist-item {
  display: flex; align-items: center; gap: 4px; min-width: 0;
  padding: 7px 4px 7px 8px; border-radius: 8px; border: 1px solid transparent; cursor: pointer; transition: 0.14s;
}
.hist-item:hover { background: #141823; }
.hist-item.active { background: rgba(124, 108, 246, 0.12); border-color: rgba(157, 140, 255, 0.28); }
.hist-main { flex: 1; min-width: 0; display: flex; flex-direction: column; }
.hist-name { font-size: 12.5px; color: var(--text); line-height: 1.45; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.hist-del {
  flex: none; width: 18px; height: 18px; display: grid; place-items: center; padding: 0;
  border: none; border-radius: 5px; background: transparent; color: var(--dim);
  opacity: 0; transition: 0.14s;
}
.hist-del svg { width: 9px; height: 9px; }
.hist-item:hover .hist-del, .hist-del:focus-visible, .hist-del.armed { opacity: 1; }
.hist-del:hover { color: #ffb4b4; background: rgba(248, 113, 113, 0.12); }
.hist-del.armed {
  width: auto; padding: 0 5px; font-size: 10px; line-height: 18px; white-space: nowrap;
  color: #ffb4b4; background: rgba(248, 113, 113, 0.16);
}
.hist-empty { margin: 4px 8px; font-size: 11px; color: var(--dim); }

.spinning { animation: spin 1s linear infinite; width: 8px; height: 8px; border: 1.5px solid currentColor; border-top-color: transparent; background: transparent; }

@media (max-width: 1080px) {
  .side { width: 56px; }
  .sidebar { padding: 14px 10px 12px; align-items: center; }
  .side-head { justify-content: center; }
  .side-toggle, .side-resizer { display: none; }
  .brand { align-self: center; padding: 0; }
  .brand-name, .section-label, .proj, .st-text, .tokens, .new-chat .label, .hist { display: none; }
  .divider { margin: 2px 0; width: 100%; }
  .proj-block { align-items: center; padding: 0; }
  .pill.status { padding: 5px 6px; }
  .new-chat { width: 34px; height: 32px; margin: 0; padding: 0; justify-content: center; }
}
</style>
