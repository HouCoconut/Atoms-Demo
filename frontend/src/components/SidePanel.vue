<script setup>
import { computed, ref, watch } from 'vue'
import { state, activeVersion, setActiveVersion, closeDrawer } from '../store'

// 当前页签直接由右侧抽屉状态决定：null（关闭）时保持默认「代码」
const tab = computed(() => state.drawer || 'code')
const copyState = ref('') // '' | 'ok' | 'fail'
let copyTimer = null

function setTab(t) {
  state.drawer = t
}

const fileNames = computed(() => {
  const v = activeVersion.value
  if (!v) return []
  const files = v.files && Object.keys(v.files).length ? v.files : null
  if (!files) return v.html ? ['index.html'] : []
  const rank = (n) =>
    n === 'index.html' ? 0 : n === 'src/main.jsx' ? 1 : n === 'src/App.jsx' ? 2 : n === 'src/styles.css' ? 3 : n === 'package.json' ? 8 : n === 'vite.config.js' ? 9 : 5
  return Object.keys(files).sort((a, b) => rank(a) - rank(b) || a.localeCompare(b))
})
const picked = ref('')
const currentFile = computed(() => {
  const names = fileNames.value
  if (!names.length) return ''
  return names.includes(picked.value) ? picked.value : names[0]
})
const currentCode = computed(() => {
  const v = activeVersion.value
  if (!v) return ''
  if (v.files && currentFile.value && typeof v.files[currentFile.value] === 'string') return v.files[currentFile.value]
  return v.html || ''
})
const lines = computed(() => currentCode.value.split('\n'))
const sizeKb = computed(() => Math.max(1, Math.round(new Blob([currentCode.value]).size / 1024)))
const totalKb = computed(() => {
  const v = activeVersion.value
  if (!v) return 0
  if (v.files && Object.keys(v.files).length) {
    return Math.max(1, Math.round(Object.values(v.files).reduce((a, s) => a + new Blob([s || '']).size, 0) / 1024))
  }
  return Math.max(1, Math.round(new Blob([v.html || '']).size / 1024))
})
watch(() => activeVersion.value?.id, () => {
  picked.value = ''
})

/** 非安全上下文（http://IP）或未授权时 navigator.clipboard 不可用 → 隐藏 textarea + execCommand 兜底 */
function legacyCopy(text) {
  let ta = null
  try {
    ta = document.createElement('textarea')
    ta.value = text
    ta.setAttribute('readonly', '')
    ta.style.cssText = 'position:fixed;top:0;left:-9999px;opacity:0'
    document.body.appendChild(ta)
    ta.focus()
    ta.select()
    ta.setSelectionRange(0, text.length)
    return document.execCommand('copy')
  } catch (e) {
    return false
  } finally {
    if (ta && ta.parentNode) ta.parentNode.removeChild(ta)
  }
}

async function copy() {
  const code = currentCode.value
  if (!code) return
  let ok = false
  if (window.isSecureContext && navigator.clipboard?.writeText) {
    try {
      await navigator.clipboard.writeText(code)
      ok = true
    } catch (e) {
      ok = legacyCopy(code)
    }
  } else {
    ok = legacyCopy(code)
  }
  clearTimeout(copyTimer)
  copyState.value = ok ? 'ok' : 'fail'
  copyTimer = setTimeout(() => {
    copyState.value = ''
  }, ok ? 1400 : 2800)
}

const timeOf = (ts) => new Date(ts).toLocaleTimeString('zh-CN', { hour12: false })
</script>

<template>
  <aside class="side">
    <div class="tabs">
      <button :class="{ on: tab === 'code' }" @click="setTab('code')">代码</button>
      <button :class="{ on: tab === 'versions' }" @click="setTab('versions')">
        版本<span v-if="state.versions.length" class="count">{{ state.versions.length }}</span>
      </button>
      <button class="close-btn" type="button" title="关闭面板 (Esc)" aria-label="关闭面板" @click="closeDrawer">
        <svg viewBox="0 0 12 12" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"><path d="M3 3l6 6M9 3l-6 6"/></svg>
      </button>
    </div>

    <div v-if="tab === 'code'" class="pane">
      <div class="filebar">
        <span class="file">
          <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="M9 2.5H5a1 1 0 0 0-1 1v9a1 1 0 0 0 1 1h6a1 1 0 0 0 1-1V5.5L9 2.5z"/><path d="M9 2.5v3h3"/></svg>
          {{ currentFile || 'index.html' }}
        </span>
        <span class="size mono">{{ sizeKb }} KB<span v-if="fileNames.length > 1"> / {{ totalKb }} KB</span></span>
        <span v-if="copyState === 'fail'" class="copy-tip">请手动选中代码复制（Ctrl+C）</span>
        <button class="btn sm ghost" :class="{ failed: copyState === 'fail' }" :disabled="!activeVersion" @click="copy">{{ copyState === 'ok' ? '已复制' : copyState === 'fail' ? '复制失败' : '复制' }}</button>
      </div>
      <div v-if="fileNames.length > 1" class="filelist">
        <button v-for="n in fileNames" :key="n" class="fchip mono" :class="{ on: n === currentFile }" :title="n" @click="picked = n">{{ n }}</button>
      </div>
      <div v-if="activeVersion" class="code-scroll">
        <div class="code mono">
          <div v-for="(ln, i) in lines" :key="i" class="ln">
            <span class="no">{{ i + 1 }}</span><span class="tx">{{ ln }}</span>
          </div>
        </div>
      </div>
      <div v-else class="blank">
        <p>生成代码后，可以在这里查看 React 工程源码（<code>index.html</code> / <code>src/*.jsx</code> / <code>src/styles.css</code> / <code>package.json</code>）。</p>
      </div>
    </div>

    <div v-else class="pane">
      <div v-if="state.versions.length" class="versions">
        <p class="note">每次生成或修改都会产生一个不可变版本；回滚即切换当前版本。</p>
        <div v-for="v in [...state.versions].reverse()" :key="v.id" class="ver" :class="{ active: v.id === state.activeVersionId }">
          <div class="ver-top">
            <span class="vbadge mono">{{ v.label }}</span>
            <span v-if="v.id === state.activeVersionId" class="pill green"><span class="dot"></span>当前</span>
            <button v-else class="btn sm" @click="setActiveVersion(v.id)">回滚到此版本</button>
          </div>
          <p class="ver-sum">{{ v.summary }}</p>
          <div class="ver-meta mono">{{ timeOf(v.createdAt) }} · {{ Math.round((v.size || 0) / 1024) || 1 }} KB · {{ Object.keys(v.files || {}).length || 1 }} 个文件 · 源 {{ v.parentId ? 'v' + state.versions.find(x => x.id === v.parentId)?.number : '—' }}</div>
        </div>
      </div>
      <div v-else class="blank">
        <p>还没有版本。完成一次生成后会出现 v1。</p>
      </div>
    </div>
  </aside>
</template>

<style scoped>
.side { width: 100%; height: 100%; min-height: 0; display: flex; flex-direction: column; background: var(--bg-soft); border-left: 1px solid var(--line); }
.tabs { flex: none; height: 46px; display: flex; align-items: center; gap: 4px; padding: 0 8px 0 10px; border-bottom: 1px solid var(--line); }
.tabs button {
  height: 30px; padding: 0 11px; border-radius: 8px; border: none; background: transparent;
  color: var(--dim); font-size: 12.5px; display: inline-flex; align-items: center; gap: 6px;
}
.tabs button:hover { color: var(--sub); }
.tabs button.on { background: var(--panel-3); color: var(--text); font-weight: 500; }
.count { font-size: 10px; background: #262c3b; color: #a9b2c6; border-radius: 6px; padding: 1px 5px; font-family: var(--mono); }
.close-btn {
  margin-left: auto; width: 26px; height: 26px; flex: none; display: grid; place-items: center; padding: 0;
  border: none; border-radius: 7px; background: transparent; color: var(--dim); transition: 0.14s;
}
.close-btn svg { width: 10px; height: 10px; }
.close-btn:hover { background: var(--panel-3); color: var(--text); }

.pane { flex: 1; min-height: 0; display: flex; flex-direction: column; }
.filebar { flex: none; display: flex; align-items: center; gap: 8px; padding: 8px 12px; border-bottom: 1px solid var(--line); }
.filebar + .filelist { border-top: none; }
.filelist { flex: none; display: flex; gap: 5px; padding: 6px 12px; overflow-x: auto; border-bottom: 1px solid var(--line); scrollbar-width: thin; }
.fchip {
  flex: none; height: 24px; padding: 0 8px; border-radius: 6px; border: 1px solid var(--line);
  background: transparent; color: var(--dim); font-size: 10.5px; white-space: nowrap; cursor: pointer; transition: 0.14s;
}
.fchip:hover { color: var(--text); border-color: var(--line-2); }
.fchip.on { background: var(--panel-3); color: var(--text); border-color: var(--line-2); }
.file { display: inline-flex; align-items: center; gap: 6px; font-size: 12px; color: var(--text); flex: 1; }
.file svg { width: 13px; height: 13px; color: #8f9ab0; }
.size { font-size: 10.5px; color: var(--dim); }
.copy-tip { font-size: 10.5px; color: #ffb4b4; white-space: nowrap; }
.btn.failed { color: #ffb4b4; border-color: rgba(248, 113, 113, 0.35); }

.code-scroll { flex: 1; overflow: auto; padding: 8px 0 16px; }
.code { font-size: 11px; line-height: 1.65; color: #b6c0d4; min-width: max-content; }
.ln { display: flex; }
.ln:hover { background: rgba(255, 255, 255, 0.03); }
.no { flex: none; width: 42px; text-align: right; padding-right: 12px; color: #414a5e; user-select: none; }
.tx { white-space: pre; padding-right: 16px; }

.versions { flex: 1; overflow-y: auto; padding: 12px; display: flex; flex-direction: column; gap: 8px; }
.note { margin: 0 0 2px; font-size: 11.5px; color: var(--dim); line-height: 1.6; }
.ver { border: 1px solid var(--line); background: var(--panel); border-radius: 10px; padding: 10px 11px; }
.ver.active { border-color: rgba(74, 222, 128, 0.32); background: rgba(74, 222, 128, 0.04); }
.ver-top { display: flex; align-items: center; justify-content: space-between; gap: 8px; }
.vbadge { font-size: 11.5px; font-weight: 600; color: #cfd5e4; background: var(--panel-3); border: 1px solid var(--line-2); border-radius: 6px; padding: 2px 8px; }
.ver-sum { margin: 8px 0 4px; font-size: 12px; color: var(--text); line-height: 1.5; }
.ver-meta { font-size: 10.5px; color: var(--dim); }

.blank { flex: 1; display: grid; place-items: center; padding: 24px; text-align: center; color: var(--dim); font-size: 12px; line-height: 1.7; }
.blank code { font-family: var(--mono); color: #a9b2c6; }
</style>
