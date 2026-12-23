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
  <header class="topbar">
    <button class="brand" @click="newProject" title="回到首页">
      <span class="mark"><i></i></span>
      <span class="brand-name">Atoms</span>
      <span class="brand-tag">Demo</span>
    </button>

    <template v-if="state.view === 'workspace'">
      <span class="sep">/</span>
      <span class="proj">{{ state.project?.name }}</span>
      <span class="pill" :class="statusClass">
        <span class="dot" :class="{ spinning: state.running }"></span>{{ statusText }}
      </span>
      <div class="spacer"></div>
      <span v-if="totalTokens" class="pill mono" title="本次会话累计 tokens">tokens {{ fmt(totalTokens) }}</span>
      <button class="btn" :disabled="!activeVersion" @click="exportActive">
        <svg class="icon-svg" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="M8 2v8m0 0L5 7m3 3 3-3M2.5 12.5v.5a1 1 0 0 0 1 1h9a1 1 0 0 0 1-1v-.5"/></svg>
        导出 HTML
      </button>
      <button class="btn" @click="newProject">
        <svg class="icon-svg" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"><path d="M8 3v10M3 8h10"/></svg>
        新建
      </button>
    </template>

    <template v-else>
      <div class="spacer"></div>
      <span class="pill">Multi-Agent App Builder</span>
    </template>
  </header>
</template>

<style scoped>
.topbar {
  height: 52px; flex: none; display: flex; align-items: center; gap: 10px;
  padding: 0 16px; border-bottom: 1px solid var(--line); background: #0c0e13;
}
.brand {
  display: inline-flex; align-items: center; gap: 8px;
  background: none; border: none; color: var(--text); padding: 0;
}
.mark {
  width: 22px; height: 22px; border-radius: 7px; display: grid; place-items: center;
  background: radial-gradient(circle at 30% 25%, #c7bdff, #7c6cf6 55%, #3b2fa8);
  box-shadow: 0 0 0 1px rgba(157, 140, 255, 0.35), 0 0 18px rgba(124, 108, 246, 0.35);
}
.mark i { width: 6px; height: 6px; border-radius: 50%; background: #0b0c10; display: block; }
.brand-name { font-weight: 600; letter-spacing: -0.01em; font-size: 15px; }
.brand-tag {
  font-size: 10.5px; color: var(--accent); border: 1px solid rgba(157, 140, 255, 0.35);
  background: var(--accent-soft); padding: 2px 6px; border-radius: 6px; letter-spacing: 0.02em;
}
.sep { color: #333a4b; }
.proj { font-size: 13px; color: var(--text); font-weight: 500; max-width: 220px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.spacer { flex: 1; }
.spinning { animation: spin 1s linear infinite; width: 8px; height: 8px; border: 1.5px solid currentColor; border-top-color: transparent; background: transparent; }

@media (max-width: 720px) {
  .proj { max-width: 110px; }
  .topbar .btn span { display: none; }
}
</style>
