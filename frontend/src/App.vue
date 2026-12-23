<script setup>
import { onMounted } from 'vue'
import { state, bootstrap, closeDrawer } from './store'
import TopBar from './components/TopBar.vue'
import WelcomeView from './components/WelcomeView.vue'
import ChatPanel from './components/ChatPanel.vue'
import PreviewPanel from './components/PreviewPanel.vue'
import SidePanel from './components/SidePanel.vue'

onMounted(() => {
  bootstrap()
})
</script>

<template>
  <div class="app">
    <TopBar />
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
        <div class="workspace">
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
              <aside v-if="state.drawer" class="drawer" :aria-label="state.drawer === 'code' ? '代码' : '版本'">
                <SidePanel />
              </aside>
            </transition>
          </div>
        </div>
      </template>
    </div>
  </div>
</template>

<style scoped>
.app { height: 100%; display: flex; flex-direction: row; min-height: 0; background: var(--bg); }
.main { flex: 1; min-width: 0; min-height: 0; display: flex; flex-direction: column; }
.workspace {
  flex: 1; min-height: 0;
  display: grid; grid-template-columns: 392px minmax(0, 1fr);
}
.pane { min-width: 0; min-height: 0; overflow: hidden; }
.pane-chat { border-right: 1px solid var(--line); }
.pane-preview { position: relative; }

/* ---- 右侧抽屉（代码 / 版本） ---- */
.drawer {
  position: absolute; top: 0; right: 0; bottom: 0; z-index: 30;
  width: 360px; max-width: 100%;
  box-shadow: -18px 0 44px rgba(0, 0, 0, 0.5);
  will-change: transform;
}
.drawer-mask {
  position: absolute; left: 0; right: 0; top: 46px; bottom: 0; z-index: 20;
  background: rgba(4, 6, 10, 0.45);
}
.drawer-enter-active, .drawer-leave-active { transition: transform 0.2s ease; }
.drawer-enter-from, .drawer-leave-to { transform: translateX(100%); }
.fade-enter-active, .fade-leave-active { transition: opacity 0.2s ease; }
.fade-enter-from, .fade-leave-to { opacity: 0; }

.mobile-bar { display: none; }

@media (max-width: 1240px) {
  .workspace { grid-template-columns: 360px minmax(0, 1fr); }
}
@media (max-width: 860px) {
  .workspace { grid-template-columns: 1fr; grid-template-rows: 1fr; }
  .pane-chat, .pane-preview { grid-area: 1 / 1; }
  .pane.hidden { display: none; }
  .pane-chat { border-right: none; }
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
