<script setup>
import { computed, ref } from 'vue'
import { state, activeVersion, newProject, openProject, deleteProject, exportActiveVersion } from '../store'

const totalTokens = computed(() =>
  state.items.filter((i) => i.kind === 'run').reduce((s, r) => s + (r.tokens || 0), 0),
)
const statusText = computed(() => (state.running ? '生成中' : state.versions.length ? '已就绪' : '空闲'))
const statusClass = computed(() => (state.running ? 'accent' : state.versions.length ? 'green' : ''))
const fmt = (n) => (n >= 1000 ? (n / 1000).toFixed(1) + 'k' : String(n))

function exportActive() {
  if (activeVersion.value) exportActiveVersion()
}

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
</script>

<template>
  <aside class="sidebar">
    <button class="brand" title="回到首页" @click="newProject">
      <span class="mark"><i></i></span>
      <span class="brand-name">Atoms</span>
    </button>

    <template v-if="state.view === 'workspace'">
      <div class="divider"></div>

      <button class="btn new-chat" type="button" title="新建对话" @click="newProject">
        <svg class="icon-svg" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"><path d="M8 3v10M3 8h10"/></svg>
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
      <button class="btn" :disabled="!activeVersion" title="导出 ZIP" @click="exportActive">
        <svg class="icon-svg" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="M8 2v8m0 0L5 7m3 3 3-3M2.5 12.5v.5a1 1 0 0 0 1 1h9a1 1 0 0 0 1-1v-.5"/></svg>
        <span class="label">导出 ZIP</span>
      </button>
    </template>
  </aside>
</template>

<style scoped>
.sidebar {
  width: 196px; flex: none; min-height: 0; overflow: hidden;
  display: flex; flex-direction: column; gap: 10px;
  padding: 14px 12px 16px;
  background: #0e1016;
}
.brand {
  display: inline-flex; align-items: center; gap: 8px; align-self: flex-start;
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

.sidebar .new-chat { width: 100%; height: 34px; justify-content: center; padding: 0 10px; font-weight: 500; }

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

.sidebar .btn { width: 100%; height: 34px; justify-content: center; padding: 0 10px; }
.spinning { animation: spin 1s linear infinite; width: 8px; height: 8px; border: 1.5px solid currentColor; border-top-color: transparent; background: transparent; }

@media (max-width: 860px) {
  .sidebar { width: 56px; padding: 14px 10px 12px; align-items: center; }
  .brand { align-self: center; padding: 0; }
  .brand-name, .section-label, .proj, .st-text, .tokens, .sidebar .btn .label, .hist { display: none; }
  .divider { margin: 2px 0; width: 100%; }
  .proj-block { align-items: center; padding: 0; }
  .pill.status { padding: 5px 6px; }
  .sidebar .btn { width: 34px; padding: 0; gap: 0; }
}
</style>
