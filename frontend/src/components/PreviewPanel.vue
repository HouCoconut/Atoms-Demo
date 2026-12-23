<script setup>
import { computed, ref } from 'vue'
import { state, activeVersion, setActiveVersion, simulateIncident, previewSrc, openDrawer } from '../store'

const device = ref('desktop')
const refreshKey = ref(0)
const mobileFrame = computed(() => device.value === 'mobile')
const src = computed(() => previewSrc(activeVersion.value))
const iframeKey = computed(() => (activeVersion.value ? activeVersion.value.id + ':' + refreshKey.value + ':' + device.value : 'none'))

function refresh() {
  refreshKey.value++
}

function openNew() {
  if (!src.value) return
  window.open(src.value, '_blank', 'noopener')
}
</script>

<template>
  <section class="preview">
    <div class="toolbar">
      <span class="tb-title">预览</span>
      <div v-if="state.versions.length" class="ver-select">
        <select :value="state.activeVersionId" @change="setActiveVersion($event.target.value)">
          <option v-for="v in [...state.versions].reverse()" :key="v.id" :value="v.id">{{ v.label }} · {{ v.summary.slice(0, 16) }}{{ v.summary.length > 16 ? '…' : '' }}</option>
        </select>
        <svg class="sel-ic" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><path d="M4.5 6.5L8 10l3.5-3.5"/></svg>
      </div>
      <span v-if="activeVersion" class="pill green"><span class="dot"></span>{{ activeVersion.label }}</span>

      <div class="drawer-btns" role="group" title="代码 / 版本面板">
        <button
          type="button"
          :class="{ on: state.drawer === 'code' }"
          :aria-pressed="state.drawer === 'code'"
          :title="state.drawer === 'code' ? '收起代码面板' : '查看代码'"
          @click="openDrawer('code')"
        >
          <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="M5.6 4.6L2.2 8l3.4 3.4M10.4 4.6L13.8 8l-3.4 3.4"/></svg>
          代码
        </button>
        <button
          type="button"
          :class="{ on: state.drawer === 'versions' }"
          :aria-pressed="state.drawer === 'versions'"
          :title="state.drawer === 'versions' ? '收起版本面板' : '查看版本历史'"
          @click="openDrawer('versions')"
        >
          <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="M2.5 8a5.5 5.5 0 1 0 1.6-3.9M2.5 2.6v2.6H5.1"/><path d="M8 5.2V8l2 1.3"/></svg>
          版本<span v-if="state.versions.length" class="vb-count">{{ state.versions.length }}</span>
        </button>
      </div>

      <span class="flex" />

      <div class="device-toggle" role="group" title="预览尺寸">
        <button :class="{ on: device === 'desktop' }" title="桌面" @click="device = 'desktop'">
          <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><rect x="2" y="3" width="12" height="8" rx="1.5"/><path d="M6 13.5h4M8 11v2.5"/></svg>
        </button>
        <button :class="{ on: device === 'mobile' }" title="手机" @click="device = 'mobile'">
          <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><rect x="4.5" y="2" width="7" height="12" rx="1.8"/><path d="M7.2 12h1.6"/></svg>
        </button>
      </div>

      <button class="btn sm repair" :disabled="!state.versions.length || state.running" title="向当前版本上报一条模拟运行时错误，触发 Verifier 与 Alex 真实自动修复" @click="simulateIncident">
        <svg class="icon-svg" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="M8 2.5l1.1 2.4 2.6.3-1.9 1.8.5 2.6L8 8.3 5.7 9.6l.5-2.6L4.3 5.2l2.6-.3L8 2.5z"/><path d="M3 13.5h10"/></svg>
        演示自修复
      </button>
      <button class="icon-btn" title="刷新预览" @click="refresh">
        <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="M13 8a5 5 0 1 1-1.5-3.5M13 2.8v2.7h-2.7"/></svg>
      </button>
      <button class="icon-btn" title="新窗口打开" :disabled="!activeVersion" @click="openNew">
        <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="M9.5 2.5h4v4M13.5 2.5L7 9M11 9.5v3a1 1 0 0 1-1 1H3.5a1 1 0 0 1-1-1V6a1 1 0 0 1 1-1h3"/></svg>
      </button>
    </div>

    <div class="stage">
      <template v-if="activeVersion">
        <div class="frame" :class="{ mobile: mobileFrame }">
          <div class="browser-bar">
            <span class="lights"><i></i><i></i><i></i></span>
            <span class="url mono">preview.local/{{ state.project?.name }} · {{ activeVersion.label }}</span>
          </div>
          <iframe
            :key="iframeKey"
            :src="src"
            :title="'预览 ' + activeVersion.label"
            sandbox="allow-scripts allow-forms allow-modals allow-popups"
          ></iframe>
        </div>
      </template>

      <div v-else class="empty">
        <div class="empty-visual">
          <div class="ev-bar"><i></i><i></i><i></i></div>
          <div class="ev-body">
            <div class="ev-line w40"></div>
            <div class="ev-line w70"></div>
            <div class="ev-blocks"><span></span><span></span><span></span></div>
          </div>
        </div>
        <div class="empty-title">生成的应用会出现在这里</div>
        <p class="empty-sub">批准 Mike 的计划后，Alex 会写好页面并自动加载预览；后续每次修改都会生成新版本。</p>
        <div class="empty-steps">
          <span><i class="av mike">M</i>Mike 拆解计划</span>
          <b>→</b>
          <span><i class="av alex">A</i>Alex 编写代码</span>
          <b>→</b>
          <span><i class="av verifier">V</i>Verifier 校验</span>
        </div>
      </div>
    </div>
  </section>
</template>

<style scoped>
.preview { height: 100%; min-width: 0; min-height: 0; display: flex; flex-direction: column; background: var(--bg); }
.toolbar {
  flex: none; height: 46px; display: flex; align-items: center; gap: 8px; padding: 0 12px; min-width: 0;
  border-bottom: 1px solid var(--line); background: #0d0f15;
}
.tb-title { flex: none; font-size: 12.5px; font-weight: 600; color: var(--sub); white-space: nowrap; }
.flex { flex: 1 1 0; min-width: 4px; }

.ver-select { position: relative; flex: 0 1 210px; min-width: 0; }
.ver-select select {
  appearance: none; -webkit-appearance: none; width: 100%; height: 28px; padding: 0 24px 0 9px;
  background: var(--panel-2); color: var(--text); border: 1px solid var(--line-2); border-radius: 8px;
  font-size: 11.5px; outline: none; cursor: pointer; text-overflow: ellipsis;
}
.ver-select select:focus { border-color: rgba(157, 140, 255, 0.5); }
.sel-ic { position: absolute; right: 7px; top: 50%; transform: translateY(-50%); width: 12px; height: 12px; color: var(--dim); pointer-events: none; }

.device-toggle { flex: none; display: inline-flex; background: var(--panel-2); border: 1px solid var(--line-2); border-radius: 8px; padding: 2px; gap: 2px; }
.device-toggle button {
  width: 26px; height: 24px; border: none; border-radius: 6px; background: transparent; color: var(--dim);
  display: grid; place-items: center;
}
.device-toggle button svg { width: 13px; height: 13px; }
.device-toggle button.on { background: var(--panel-3); color: var(--text); }
.device-toggle button:hover:not(.on) { color: var(--sub); }

.drawer-btns { flex: none; display: inline-flex; background: var(--panel-2); border: 1px solid var(--line-2); border-radius: 8px; padding: 2px; gap: 2px; }
.drawer-btns button {
  height: 24px; padding: 0 8px; border: none; border-radius: 6px; background: transparent; color: var(--dim);
  display: inline-flex; align-items: center; gap: 4px; font-size: 11.5px; line-height: 1; white-space: nowrap; transition: 0.14s;
}
.drawer-btns button svg { width: 12px; height: 12px; flex: none; }
.drawer-btns button:hover:not(.on) { color: var(--sub); }
.drawer-btns button.on { background: var(--panel-3); color: var(--text); }
.vb-count { font-size: 10px; font-family: var(--mono); color: #9d8cff; }

.repair { flex: none; height: 28px; white-space: nowrap; color: #c9c1ff; border-color: rgba(157, 140, 255, 0.28); background: rgba(157, 140, 255, 0.08); }
.repair:hover:not(:disabled) { background: rgba(157, 140, 255, 0.16); border-color: rgba(157, 140, 255, 0.45); }
.toolbar .pill { flex: none; white-space: nowrap; }
.icon-btn {
  flex: none; width: 28px; height: 28px; border-radius: 8px; border: 1px solid transparent; background: transparent;
  color: var(--sub); display: grid; place-items: center; transition: 0.15s;
}
.icon-btn svg { width: 14px; height: 14px; }
.icon-btn:hover:not(:disabled) { background: var(--panel-3); color: var(--text); }
.icon-btn:disabled { opacity: 0.35; cursor: not-allowed; }

.stage {
  flex: 1; min-height: 0; padding: 14px; overflow: hidden; position: relative;
  background-color: #090a0e;
  background-image: radial-gradient(rgba(255, 255, 255, 0.055) 1px, transparent 1px);
  background-size: 18px 18px;
  display: flex;
}
.frame {
  flex: 1; min-width: 0; min-height: 0; display: flex; flex-direction: column;
  background: #fff; border-radius: 12px; overflow: hidden;
  box-shadow: 0 20px 60px rgba(0, 0, 0, 0.55), 0 0 0 1px rgba(255, 255, 255, 0.08);
  transition: 0.2s;
}
.frame.mobile { flex: none; width: 372px; max-width: 100%; margin: 0 auto; }
.browser-bar {
  flex: none; height: 30px; display: flex; align-items: center; gap: 10px; padding: 0 10px;
  background: #14161c; border-bottom: 1px solid #1f2330;
}
.lights { display: inline-flex; gap: 5px; }
.lights i { width: 7px; height: 7px; border-radius: 50%; background: #2c3242; display: block; }
.url { font-size: 10px; color: #6c7488; background: #0d0f14; border: 1px solid #1f2330; border-radius: 5px; padding: 2px 8px; flex: 1; text-align: center; overflow: hidden; white-space: nowrap; text-overflow: ellipsis; }
iframe { flex: 1; width: 100%; border: none; background: #fff; min-height: 0; }

.empty { margin: auto; max-width: 420px; text-align: center; padding: 20px; }
.empty-visual { width: 190px; margin: 0 auto 22px; border-radius: 12px; border: 1px solid var(--line-2); background: var(--panel); overflow: hidden; }
.ev-bar { height: 22px; display: flex; align-items: center; gap: 4px; padding: 0 8px; border-bottom: 1px solid var(--line); background: var(--panel-2); }
.ev-bar i { width: 5px; height: 5px; border-radius: 50%; background: #333b4d; }
.ev-body { padding: 14px 12px 16px; display: flex; flex-direction: column; gap: 7px; }
.ev-line { height: 6px; border-radius: 4px; background: #232838; }
.ev-line.w40 { width: 40%; }
.ev-line.w70 { width: 70%; }
.ev-blocks { display: flex; gap: 6px; margin-top: 6px; }
.ev-blocks span { flex: 1; height: 34px; border-radius: 6px; background: #1b2030; border: 1px solid var(--line); }
.empty-title { font-size: 14px; font-weight: 600; margin-bottom: 6px; }
.empty-sub { font-size: 12.5px; color: var(--sub); line-height: 1.7; margin: 0 0 18px; }
.empty-steps { display: flex; align-items: center; justify-content: center; gap: 7px; flex-wrap: wrap; font-size: 11.5px; color: var(--sub); }
.empty-steps span { display: inline-flex; align-items: center; gap: 5px; background: var(--panel); border: 1px solid var(--line); padding: 5px 8px; border-radius: 8px; }
.empty-steps b { color: #414a5e; font-weight: 400; }
.av { width: 16px; height: 16px; border-radius: 50%; display: inline-grid; place-items: center; font-style: normal; font-size: 8.5px; font-weight: 700; color: #0b0c10; }
.av.mike { background: linear-gradient(135deg, #c9bfff, #8b78ff); }
.av.alex { background: linear-gradient(135deg, #9ef0be, #3ecf84); }
.av.verifier { background: linear-gradient(135deg, #ffd98a, #f0a726); }

@media (max-width: 1180px) {
  .ver-select { display: none; }
}
@media (max-width: 900px) {
  .repair { padding: 0 8px; }
  .frame.mobile { width: 320px; }
}
@media (max-width: 860px) {
  .tb-title, .repair { display: none; }
}
</style>
