<script setup>
import { computed, ref, watch } from 'vue'
import { state, activeVersion, setActiveVersion, closeDrawer, downloadSourceZip } from '../store'

// 当前页签直接由右侧抽屉状态决定：null（关闭）时保持默认「代码」
const tab = computed(() => state.drawer || 'code')
const copyState = ref('') // '' | 'ok' | 'fail'
const zipState = ref('') // '' | 'busy' | 'ok' | 'fail'
let copyTimer = null
let zipTimer = null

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
  collapsed.value = {}
})

/* ---------------- 工程文件树：按目录层级展示（类似 IDE 的资源管理器） ---------------- */
const treeOpen = ref(true)
const collapsed = ref({}) // 目录 path -> true 表示折叠
const rootName = computed(() => {
  const raw = activeVersion.value?.files?.['package.json']
  if (raw) {
    try {
      const name = JSON.parse(raw).name
      if (name) return String(name)
    } catch (e) {
      /* package.json 解析失败用默认名 */
    }
  }
  return 'atoms-app'
})
const fileTree = computed(() => {
  const root = { children: {} }
  for (const path of fileNames.value) {
    const parts = path.split('/')
    let cur = root
    parts.forEach((part, i) => {
      const isLeaf = i === parts.length - 1
      if (!cur.children[part]) {
        cur.children[part] = { name: part, path: parts.slice(0, i + 1).join('/'), dir: !isLeaf, children: {} }
      }
      cur = cur.children[part]
    })
  }
  return root
})
const countFiles = (node) => Object.values(node.children).reduce((n, c) => n + (c.dir ? countFiles(c) : 1), 0)
const treeRows = computed(() => {
  const rows = []
  const walk = (node, depth) => {
    // 目录在前、文件在后，同级按名称排序（与常见 IDE 一致）
    const kids = Object.values(node.children).sort((a, b) => (a.dir === b.dir ? a.name.localeCompare(b.name) : a.dir ? -1 : 1))
    for (const k of kids) {
      if (k.dir) {
        const open = !collapsed.value[k.path]
        rows.push({ type: 'dir', name: k.name, path: k.path, depth, open, count: countFiles(k) })
        if (open) walk(k, depth + 1)
      } else {
        rows.push({ type: 'file', name: k.name, path: k.path, depth })
      }
    }
  }
  walk(fileTree.value, 0)
  return rows
})
watch(fileNames, (names) => {
  if (picked.value && !names.includes(picked.value)) picked.value = ''
})
function toggleDir(path) {
  collapsed.value = { ...collapsed.value, [path]: !collapsed.value[path] }
}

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

async function downloadZip() {
  if (zipState.value === 'busy' || !activeVersion.value) return
  zipState.value = 'busy'
  clearTimeout(zipTimer)
  try {
    await downloadSourceZip(activeVersion.value)
    zipState.value = 'ok'
    zipTimer = setTimeout(() => {
      zipState.value = ''
    }, 1800)
  } catch (e) {
    zipState.value = 'fail'
    zipTimer = setTimeout(() => {
      zipState.value = ''
    }, 2800)
  }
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
      <div class="codepane">
        <!-- 左：工程文件树（目录可折叠） -->
        <div v-if="activeVersion" class="tree" :class="{ collapsed: !treeOpen }">
          <div class="tree-head">
            <span>工程结构</span>
            <span v-if="activeVersion" class="vlabel mono" :title="`当前代码版本：${activeVersion.label}`">{{ activeVersion.label }}</span>
            <span class="tree-count mono" :title="`${fileNames.length} 个源文件`">{{ fileNames.length }} 文件</span>
            <button
              class="tree-dl"
              :class="{ ok: zipState === 'ok', fail: zipState === 'fail' }"
              :disabled="!activeVersion || zipState === 'busy'"
              :title="zipState === 'busy' ? '下载中…' : zipState === 'ok' ? `已下载 ${activeVersion?.label || ''} 源码` : zipState === 'fail' ? '下载失败，请重试' : `下载 ${activeVersion?.label || ''} 的完整工程源码 ZIP`"
              @click="downloadZip"
            >
              <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round"><path d="M8 2.2v8m0 0 3-3m-3 3-3-3"/><path d="M2.6 11.4v1.3a1.3 1.3 0 0 0 1.3 1.3h8.2a1.3 1.3 0 0 0 1.3-1.3v-1.3"/></svg>
            </button>
          </div>
          <div class="tree-scroll" role="tree">
            <div class="trow root" title="工程根目录">
              <svg class="ticon chev" viewBox="0 0 12 12" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><path d="M3.5 2.5L7.5 6l-4 3.5" /></svg>
              <svg class="ticon folder" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linejoin="round"><path d="M2 4.2a1 1 0 0 1 1-1h3.1l1.3 1.5H13a1 1 0 0 1 1 1v6.1a1 1 0 0 1-1 1H3a1 1 0 0 1-1-1V4.2z" /></svg>
              <span class="tname">{{ rootName }}</span>
            </div>
            <div
              v-for="r in treeRows"
              :key="r.path"
              class="trow"
              :class="{ dir: r.type === 'dir', on: r.type === 'file' && r.path === currentFile }"
              :style="{ paddingLeft: 10 + r.depth * 14 + 'px' }"
              :title="r.path"
              role="treeitem"
              @click="r.type === 'dir' ? toggleDir(r.path) : (picked = r.path)"
            >
              <template v-if="r.type === 'dir'">
                <svg class="ticon chev" :class="{ closed: !r.open }" viewBox="0 0 12 12" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><path d="M3.5 2.5L7.5 6l-4 3.5" /></svg>
                <svg class="ticon folder" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linejoin="round"><path d="M2 4.2a1 1 0 0 1 1-1h3.1l1.3 1.5H13a1 1 0 0 1 1 1v6.1a1 1 0 0 1-1 1H3a1 1 0 0 1-1-1V4.2z" /></svg>
                <span class="tname">{{ r.name }}</span>
                <span class="tcount mono">{{ r.count }}</span>
              </template>
              <template v-else>
                <svg class="ticon fileicon" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round"><path d="M9 2.5H5a1 1 0 0 0-1 1v9a1 1 0 0 0 1 1h6a1 1 0 0 0 1-1V5.5L9 2.5z" /><path d="M9 2.5v3h3" /></svg>
                <span class="tname">{{ r.name }}</span>
              </template>
            </div>
          </div>
        </div>

        <!-- 右：代码查看区 -->
        <div class="viewer">
          <div class="filebar">
            <button v-if="activeVersion" class="tree-toggle" type="button" :title="treeOpen ? '收起工程结构' : '展开工程结构'" aria-label="切换工程结构显示" @click="treeOpen = !treeOpen">
              <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linejoin="round"><rect x="2" y="2.5" width="12" height="11" rx="1.6" /><path d="M6 2.5v11" /></svg>
            </button>
            <span class="file">
              <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="M9 2.5H5a1 1 0 0 0-1 1v9a1 1 0 0 0 1 1h6a1 1 0 0 0 1-1V5.5L9 2.5z"/><path d="M9 2.5v3h3"/></svg>
              {{ currentFile || 'index.html' }}
            </span>
            <span class="size mono">{{ sizeKb }} KB<span v-if="fileNames.length > 1"> / {{ totalKb }} KB</span></span>
            <span v-if="copyState === 'fail'" class="copy-tip">请手动选中代码复制（Ctrl+C）</span>
            <span v-if="zipState === 'fail'" class="copy-tip">下载失败，请重试</span>
            <button class="btn sm ghost" :class="{ failed: copyState === 'fail' }" :disabled="!activeVersion" @click="copy">{{ copyState === 'ok' ? '已复制' : copyState === 'fail' ? '复制失败' : '复制' }}</button>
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

/* 代码页签：左侧工程文件树 + 右侧代码区 */
.codepane { flex: 1; min-height: 0; display: flex; }
.tree {
  flex: none; width: 196px; min-width: 0; display: flex; flex-direction: column;
  border-right: 1px solid var(--line); background: rgba(8, 10, 16, 0.35);
}
.tree.collapsed { display: none; }
.tree-head {
  flex: none; display: flex; align-items: center; gap: 7px;
  padding: 8px 8px 6px 12px; font-size: 10.5px; color: var(--dim); letter-spacing: 0.4px;
}
.tree-head .vlabel { padding: 0 6px; font-size: 10px; line-height: 17px; letter-spacing: 0; }
.tree-count { margin-left: auto; font-size: 9.5px; color: var(--dim); opacity: 0.85; white-space: nowrap; }
.tree-dl {
  flex: none; width: 24px; height: 24px; display: grid; place-items: center; padding: 0;
  border: 1px solid var(--line-2); border-radius: 6px; background: var(--panel-2);
  color: var(--sub); cursor: pointer; transition: 0.14s;
}
.tree-dl:hover { color: var(--text); background: var(--panel-3); border-color: #3a4156; }
.tree-dl:disabled { opacity: 0.5; cursor: not-allowed; }
.tree-dl.ok { color: #6ee7a0; border-color: rgba(74, 222, 128, 0.4); }
.tree-dl.fail { color: #ffb4b4; border-color: rgba(248, 113, 113, 0.4); }
.tree-dl svg { width: 13px; height: 13px; }
.tree-scroll { flex: 1; overflow: auto; padding: 0 4px 14px 4px; scrollbar-width: thin; }
.trow {
  display: flex; align-items: center; gap: 4px; height: 25px; padding-right: 8px;
  border-radius: 6px; font-size: 11.5px; color: #a7b0c4; white-space: nowrap; cursor: pointer; user-select: none;
  transition: background 0.1s, color 0.1s;
}
.trow:hover { background: rgba(255, 255, 255, 0.045); color: var(--text); }
.trow.root { padding-left: 9px; font-weight: 600; color: #cfd5e4; cursor: default; }
.trow.root:hover { background: transparent; color: #cfd5e4; }
.trow.dir { color: #b4bdd2; }
.trow.on { background: rgba(123, 119, 238, 0.18); color: #eef1fa; }
.trow.on:hover { background: rgba(123, 119, 238, 0.24); }
.tname { overflow: hidden; text-overflow: ellipsis; }
.tcount { margin-left: auto; padding-left: 6px; font-size: 9.5px; color: #566077; }
.ticon { flex: none; width: 12px; height: 12px; color: #7c869d; }
.ticon.chev { width: 9px; height: 9px; transition: transform 0.12s; transform: rotate(90deg); }
.ticon.chev.closed { transform: rotate(0deg); }
.ticon.folder { color: #8b90e6; }
.ticon.fileicon { color: #7f8aa3; }
.trow.on .ticon.fileicon { color: #c3c7ff; }

.viewer { flex: 1; min-width: 0; display: flex; flex-direction: column; }
.filebar { flex: none; display: flex; align-items: center; gap: 8px; padding: 8px 12px; border-bottom: 1px solid var(--line); }
.tree-toggle {
  flex: none; width: 24px; height: 24px; display: grid; place-items: center; padding: 0;
  border: none; border-radius: 6px; background: transparent; color: var(--dim); cursor: pointer; transition: 0.14s;
}
.tree-toggle:hover { background: var(--panel-3); color: var(--text); }
.tree-toggle svg { width: 13px; height: 13px; }
.file { display: inline-flex; align-items: center; gap: 6px; font-size: 12px; color: var(--text); flex: 1; }
.file svg { width: 13px; height: 13px; color: #8f9ab0; }
.vlabel {
  flex: none; padding: 1px 7px; border-radius: 6px; font-size: 10.5px;
  color: #c7c9ff; background: rgba(123, 119, 238, 0.14); border: 1px solid rgba(123, 119, 238, 0.28);
}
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
