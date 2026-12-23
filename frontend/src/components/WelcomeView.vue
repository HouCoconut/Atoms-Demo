<script setup>
import { ref } from 'vue'
import { PRESETS, sendMessage } from '../store'

const draft = ref('')
const box = ref(null)

function submit() {
  const t = draft.value.trim()
  if (!t) return
  draft.value = ''
  sendMessage(t)
}

function usePreset(p) {
  sendMessage(p.prompt)
}

function onKey(e) {
  if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) {
    e.preventDefault()
    submit()
  }
}

function focusBox() {
  box.value?.focus()
}
</script>

<template>
  <main class="welcome">
    <div class="glow"></div>
    <div class="inner">
      <span class="pill accent"><span class="dot"></span>Multi-Agent App Builder</span>
      <h1>把想法，<span>变成可运行的应用</span></h1>
      <p class="lead">描述你想要的页面或小工具。Mike 拆解需求，Alex 编写代码，Verifier 校验并自动修复——你只需要批准计划、查看预览。</p>

      <div class="composer">
        <textarea
          ref="box"
          v-model="draft"
          rows="2"
          placeholder="描述你想做的应用，例如：做一个极简待办应用…"
          @keydown="onKey"
        ></textarea>
        <div class="composer-bar">
          <div class="hints">
            <span>Enter 发送</span><span>Shift + Enter 换行</span>
          </div>
          <button class="btn primary send" :disabled="!draft.trim()" @click="submit">
            开始生成
            <svg class="icon-svg" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M8 12V4m0 0L4.5 7.5M8 4l3.5 3.5"/></svg>
          </button>
        </div>
      </div>

      <div class="presets">
        <button v-for="p in PRESETS" :key="p.id" class="preset" @click="usePreset(p)">
          <span class="p-icon" :class="p.id">
            <svg v-if="p.id === 'todo'" viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="3.5" width="14" height="13" rx="3"/><path d="M6.5 10l2.2 2.2 4.6-4.7"/></svg>
            <svg v-else-if="p.id === 'landing'" viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="3.5" width="14" height="13" rx="3"/><path d="M3 7.5h14M6.5 11h4M6.5 13.5h7"/></svg>
            <svg v-else viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><circle cx="10" cy="7" r="2.6"/><path d="M4.5 16.5c.6-2.8 2.8-4.3 5.5-4.3s4.9 1.5 5.5 4.3"/></svg>
          </span>
          <span class="p-text">
            <strong>{{ p.title }}</strong>
            <small>{{ p.desc }}</small>
          </span>
          <svg class="p-arrow" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><path d="M4 12L12 4M6 4h6v6"/></svg>
        </button>
      </div>

      <div class="team">
        <span class="team-label">你的 AI 团队</span>
        <span class="member"><i class="av mike">M</i>Mike<span>规划</span></span>
        <span class="member"><i class="av alex">A</i>Alex<span>工程</span></span>
        <span class="member"><i class="av verifier">V</i>Verifier<span>校验 · 自动修复</span></span>
      </div>
    </div>
  </main>
</template>

<style scoped>
.welcome {
  position: relative; flex: 1; overflow-y: auto;
  display: flex; align-items: center; justify-content: center;
  padding: 40px 24px 56px;
}
.glow {
  position: absolute; inset: 0; pointer-events: none;
  background:
    radial-gradient(600px 300px at 50% 8%, rgba(124, 108, 246, 0.16), transparent 70%),
    radial-gradient(500px 260px at 78% 70%, rgba(74, 222, 128, 0.05), transparent 70%);
}
.inner { position: relative; width: 100%; max-width: 760px; text-align: center; animation: fadeUp 0.4s ease both; }
h1 { font-size: 40px; line-height: 1.18; letter-spacing: -0.035em; margin: 18px 0 14px; font-weight: 650; }
h1 span { background: linear-gradient(95deg, #b7abff 10%, #8f7dff 45%, #7ee7a8 100%); -webkit-background-clip: text; background-clip: text; color: transparent; }
.lead { color: var(--sub); font-size: 14.5px; line-height: 1.75; max-width: 560px; margin: 0 auto 28px; }

.composer {
  text-align: left; background: var(--panel); border: 1px solid var(--line-2);
  border-radius: var(--r-lg); padding: 14px 14px 10px;
  box-shadow: 0 18px 50px rgba(0, 0, 0, 0.35), 0 0 0 4px rgba(124, 108, 246, 0.06);
  transition: 0.18s;
}
.composer:focus-within { border-color: rgba(157, 140, 255, 0.55); box-shadow: 0 18px 50px rgba(0, 0, 0, 0.4), 0 0 0 4px rgba(124, 108, 246, 0.14); }
textarea {
  width: 100%; resize: none; border: none; outline: none; background: transparent;
  color: var(--text); font-size: 14.5px; line-height: 1.6; padding: 2px 4px;
}
textarea::placeholder { color: #5d6578; }
.composer-bar { display: flex; align-items: center; justify-content: space-between; margin-top: 6px; padding: 0 2px; }
.hints { display: flex; gap: 14px; font-size: 11.5px; color: var(--dim); }
.send { height: 34px; padding: 0 14px; }

.presets { display: grid; grid-template-columns: repeat(3, 1fr); gap: 10px; margin-top: 18px; text-align: left; }
.preset {
  display: flex; align-items: center; gap: 10px; padding: 12px;
  background: var(--panel-2); border: 1px solid var(--line); border-radius: var(--r-md);
  color: var(--text); transition: 0.16s; text-align: left;
}
.preset:hover { border-color: #3a3358; background: #171a25; transform: translateY(-1px); }
.p-icon { width: 34px; height: 34px; flex: none; border-radius: 10px; display: grid; place-items: center; }
.p-icon svg { width: 18px; height: 18px; }
.p-icon.todo { background: rgba(157, 140, 255, 0.14); color: #b3a7ff; }
.p-icon.landing { background: rgba(74, 222, 128, 0.12); color: #6fe39a; }
.p-icon.portfolio { background: rgba(251, 191, 36, 0.12); color: #f4c553; }
.p-text { flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 2px; }
.p-text strong { font-size: 13px; font-weight: 600; }
.p-text small { color: var(--sub); font-size: 11.5px; line-height: 1.45; }
.p-arrow { width: 14px; height: 14px; color: #4a5265; flex: none; transition: 0.16s; }
.preset:hover .p-arrow { color: var(--accent); }

.team { display: flex; align-items: center; justify-content: center; flex-wrap: wrap; gap: 14px; margin-top: 30px; font-size: 12px; color: var(--sub); }
.team-label { color: var(--dim); }
.member { display: inline-flex; align-items: center; gap: 6px; }
.member span { color: var(--dim); }
.av {
  width: 20px; height: 20px; border-radius: 50%; display: inline-grid; place-items: center;
  font-style: normal; font-size: 10px; font-weight: 700; color: #0b0c10;
}
.av.mike { background: linear-gradient(135deg, #c9bfff, #8b78ff); }
.av.alex { background: linear-gradient(135deg, #9ef0be, #3ecf84); }
.av.verifier { background: linear-gradient(135deg, #ffd98a, #f0a726); }

@media (max-width: 760px) {
  h1 { font-size: 30px; }
  .presets { grid-template-columns: 1fr; }
  .lead { font-size: 13.5px; }
}
</style>
