<script setup>
import { onMounted } from 'vue'
import {
  state,
  bootstrap,
  closeDrawer,
  toggleSidebar,
  setChatWidth,
  resetChatWidth,
  setDrawerWidth,
  resetDrawerWidth,
  fitLayout,
  persistLayout,
} from './store'
import TopBar from './components/TopBar.vue'
import WelcomeView from './components/WelcomeView.vue'
import ChatPanel from './components/ChatPanel.vue'
import PreviewPanel from './components/PreviewPanel.vue'
import SidePanel from './components/SidePanel.vue'

onMounted(() => {
  fitLayout()
  bootstrap()
})

/* 拖动对话列右缘调整宽度（双击恢复默认） */
function startChatDrag(e) {
  if (e.button !== undefined && e.button !== 0) return
  e.preventDefault()
  const startX = e.clientX
  const startW = state.chatWidth
  document.body.classList.add('col-resizing')
  const move = (ev) => setChatWidth(startW + ev.clientX - startX, false)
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

/* 拖动右侧抽屉左缘调整宽度（双击恢复默认） */
function startDrawerDrag(e) {
  if (e.button !== undefined && e.button !== 0) return
  e.preventDefault()
  const startX = e.clientX
  const startW = state.drawerWidth
  document.body.classList.add('col-resizing')
  const move = (ev) => setDrawerWidth(startW - (ev.clientX - startX), false)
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
  <div class="app">
    <TopBar v-if="!state.sideHidden" />
    <!-- 侧栏折叠后的恢复条：点按钮展开 -->
    <aside v-else class="side-restore" aria-label="侧栏已折叠">
      <button class="restore-btn" type="button" title="展开侧栏" aria-label="展开侧栏" @click="toggleSidebar()">
        <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="M2 3.5h12v9H2zM6 3.5v9M10.6 6.4L8.9 8l1.7 1.6" /></svg>
      </button>
    </aside>
    <div class="main">
      <WelcomeView v-if="state.view === 'welcome'" />
      <template v-else>
        <nav class="mobile-bar">
          <button :class="{ on: state.mobileTab === 'chat' }" @click="state.mobileTab = 'chat'">对话</button>
          <button :class="{ on: state.mobileTab === 'preview' }" @click="state.mobileTab = 'preview'">
            预览
            <i v-if="state.versions.length">{{ state.versions.length }}</i>
          </button>
        </nav>
        <div class="workspace" :style="{ '--chat-w': state.chatWidth + 'px' }">
          <div class="pane pane-chat" :class="{ hidden: state.mobileTab !== 'chat' }">
            <ChatPanel />
          </div>
          <div class="pane pane-preview" :class="{ hidden: state.mobileTab !== 'preview' }">
            <PreviewPanel />
            <!-- 右侧抽屉：代码 / 版本，默认关闭，按需从右侧滑出盖在预览上 -->
            <transition name="fade">
              <div v-if="state.drawer" class="drawer-mask" @click="closeDrawer"></div>
            </transition>
            <transition name="drawer">
              <aside
                v-if="state.drawer"
                class="drawer"
                :style="{ width: state.drawerWidth + 'px' }"
                :aria-label="state.drawer === 'code' ? '代码' : '版本'"
              >
                <SidePanel />
                <div
                  class="drawer-resizer"
                  role="separator"
                  aria-orientation="vertical"
                  aria-label="调整右侧面板宽度"
                  title="拖动调整面板宽度（双击恢复默认）"
                  @pointerdown="startDrawerDrag"
                  @dblclick="resetDrawerWidth"
                ></div>
              </aside>
            </transition>
          </div>
          <!-- 对话列右缘的拖拽条 -->
          <div
            class="resizer resizer-chat"
            role="separator"
            aria-orientation="vertical"
            aria-label="调整对话区宽度"
            title="拖动调整对话区宽度（双击恢复默认）"
            @pointerdown="startChatDrag"
            @dblclick="resetChatWidth"
          ></div>
        </div>
      </template>
    </div>
  </div>
</template>

<style scoped>
.app { height: 100%; display: flex; flex-direction: row; min-height: 0; background: var(--bg); }
.main { flex: 1; min-width: 0; min-height: 0; display: flex; flex-direction: column; }
.workspace {
  position: relative;
  flex: 1; min-height: 0;
  display: grid; grid-template-columns: var(--chat-w, 392px) minmax(0, 1fr);
}
.pane { min-width: 0; min-height: 0; overflow: hidden; }
.pane-chat { border-right: 1px solid var(--line); }
.pane-preview { position: relative; }

/* ---- 侧栏折叠后的恢复条 ---- */
.side-restore {
  flex: none; width: 36px; display: flex; flex-direction: column; align-items: center;
  padding-top: 13px; background: #0e1016; border-right: 1px solid var(--line);
}
.restore-btn {
  width: 24px; height: 24px; display: grid; place-items: center; padding: 0;
  border: none; border-radius: 7px; background: transparent; color: var(--dim); transition: 0.14s;
}
.restore-btn:hover { background: #1a1e2b; color: var(--text); }
.restore-btn svg { width: 15px; height: 15px; }

/* ---- 列宽拖拽条 ---- */
.resizer {
  position: absolute; top: 0; bottom: 0; z-index: 12; width: 9px;
  cursor: col-resize; touch-action: none;
}
.resizer::after {
  content: ''; position: absolute; top: 0; bottom: 0; left: 50%; width: 1px;
  transform: translateX(-50%); background: transparent; transition: background 0.15s, width 0.15s;
}
.resizer:hover::after, .resizer:active::after { background: rgba(157, 140, 255, 0.6); width: 2px; }
.resizer-chat { left: var(--chat-w, 392px); transform: translateX(-50%); }

:global(body.col-resizing), :global(body.col-resizing *) { cursor: col-resize !important; user-select: none !important; }

/* ---- 右侧抽屉（代码 / 版本） ---- */
.drawer {
  position: absolute; top: 0; right: 0; bottom: 0; z-index: 30;
  width: 560px; max-width: 100%;
  box-shadow: -18px 0 44px rgba(0, 0, 0, 0.5);
  will-change: transform;
}
/* 抽屉左缘拖拽条 */
.drawer-resizer {
  position: absolute; left: 0; top: 0; bottom: 0; width: 7px; z-index: 3;
  cursor: col-resize; touch-action: none;
}
.drawer-resizer::after {
  content: ''; position: absolute; top: 0; bottom: 0; left: 1px; width: 1px;
  background: transparent; transition: background 0.15s, width 0.15s;
}
.drawer-resizer:hover::after, .drawer-resizer:active::after { background: rgba(157, 140, 255, 0.6); width: 2px; }
.drawer-mask {
  position: absolute; left: 0; right: 0; top: 46px; bottom: 0; z-index: 20;
  background: rgba(4, 6, 10, 0.45);
}
.drawer-enter-active, .drawer-leave-active { transition: transform 0.2s ease; }
.drawer-enter-from, .drawer-leave-to { transform: translateX(100%); }
.fade-enter-active, .fade-leave-active { transition: opacity 0.2s ease; }
.fade-enter-from, .fade-leave-to { opacity: 0; }

.mobile-bar { display: none; }

@media (max-width: 860px) {
  .workspace { grid-template-columns: 1fr; grid-template-rows: 1fr; }
  .pane-chat, .pane-preview { grid-area: 1 / 1; }
  .pane.hidden { display: none; }
  .pane-chat { border-right: none; }
  .resizer-chat { display: none; }
  .mobile-bar {
    display: flex; gap: 6px; padding: 6px 12px; border-bottom: 1px solid var(--line); background: #0c0e13;
  }
  .mobile-bar button {
    flex: 1; height: 32px; border-radius: 8px; border: 1px solid transparent; background: transparent;
    color: var(--dim); font-size: 12.5px; display: inline-flex; align-items: center; justify-content: center; gap: 6px;
  }
  .mobile-bar button.on { background: var(--panel-3); color: var(--text); border-color: var(--line-2); }
  .mobile-bar i { font-style: normal; font-size: 10px; font-family: var(--mono); background: #2a3044; border-radius: 6px; padding: 1px 5px; color: #b6c0d6; }
}
</style>
