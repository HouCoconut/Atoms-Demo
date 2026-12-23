<script setup>
import { computed } from 'vue'
import { state, activeVersion, newProject, exportActiveVersion } from '../store'

const totalTokens = computed(() =>
  state.items.filter((i) => i.kind === 'run').reduce((s, r) => s + (r.tokens || 0), 0),
)
const statusText = computed(() => (state.running ? '生成中' : state.versions.length ? '已就绪' : '空闲'))
const statusClass = computed(() => (state.running ? 'accent' : state.versions.length ? 'green' : ''))
const fmt = (n) => (n >= 1000 ? (n / 1000).toFixed(1) + 'k' : String(n))

function exportActive() {
  if (activeVersion.value) exportActiveVersion()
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

      <div class="proj-block">
        <span class="section-label">当前项目</span>
        <span class="proj" :title="state.project?.name">{{ state.project?.name }}</span>
        <span class="pill status" :class="statusClass">
          <span class="dot" :class="{ spinning: state.running }"></span>
          <span class="st-text">{{ statusText }}</span>
        </span>
      </div>

      <div class="spacer"></div>

      <span v-if="totalTokens" class="pill mono tokens" :title="'本次会话累计 tokens：' + totalTokens">
        <span class="t-label">tokens</span><span class="t-num">{{ fmt(totalTokens) }}</span>
      </span>
      <button class="btn" :disabled="!activeVersion" title="导出 ZIP" @click="exportActive">
        <svg class="icon-svg" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="M8 2v8m0 0L5 7m3 3 3-3M2.5 12.5v.5a1 1 0 0 0 1 1h9a1 1 0 0 0 1-1v-.5"/></svg>
        <span class="label">导出 ZIP</span>
      </button>
      <button class="btn" title="新建项目" @click="newProject">
        <svg class="icon-svg" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"><path d="M8 3v10M3 8h10"/></svg>
        <span class="label">新建</span>
      </button>
    </template>
  </aside>
</template>

<style scoped>
.sidebar {
  width: 184px; flex: none; min-height: 0; overflow: hidden;
  display: flex; flex-direction: column; gap: 10px;
  padding: 14px 12px 16px;
  border-right: 1px solid var(--line); background: #0c0e13;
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

.proj-block { display: flex; flex-direction: column; align-items: flex-start; gap: 6px; min-width: 0; padding: 0 4px; }
.section-label { font-size: 10.5px; color: var(--dim); letter-spacing: 0.04em; }
.proj {
  font-size: 13px; font-weight: 500; color: var(--text); line-height: 1.45; word-break: break-word;
  display: -webkit-box; -webkit-line-clamp: 3; -webkit-box-orient: vertical; overflow: hidden;
}
.pill.status { align-self: flex-start; }
.pill.tokens { align-self: flex-start; gap: 5px; font-size: 10.5px; }
.t-label { color: var(--dim); }

.spacer { flex: 1; }
.sidebar .btn { width: 100%; height: 34px; justify-content: center; padding: 0 10px; }
.spinning { animation: spin 1s linear infinite; width: 8px; height: 8px; border: 1.5px solid currentColor; border-top-color: transparent; background: transparent; }

@media (max-width: 860px) {
  .sidebar { width: 56px; padding: 14px 10px 12px; align-items: center; }
  .brand { align-self: center; padding: 0; }
  .brand-name, .section-label, .proj, .st-text, .tokens, .sidebar .btn .label { display: none; }
  .divider { margin: 2px 0; width: 100%; }
  .proj-block { align-items: center; padding: 0; }
  .pill.status { padding: 5px 6px; }
  .sidebar .btn { width: 34px; padding: 0; gap: 0; }
}
</style>
