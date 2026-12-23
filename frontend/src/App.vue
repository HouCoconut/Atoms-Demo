<script setup>
import { onMounted } from 'vue'
import { state, bootstrap } from './store'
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
          </div>
          <div class="pane pane-side">
            <SidePanel />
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
  display: grid; grid-template-columns: 404px minmax(0, 1fr) 336px;
}
.pane { min-width: 0; min-height: 0; overflow: hidden; }
.pane-chat { border-right: 1px solid var(--line); }
.pane-side { border-left: 1px solid var(--line); }

.mobile-bar { display: none; }

@media (max-width: 1240px) {
  .workspace { grid-template-columns: 380px minmax(0, 1fr); }
  .pane-side { display: none; }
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
