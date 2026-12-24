<script setup>
import { computed } from 'vue'
import { confirmStack } from '../store'

const props = defineProps({
  card: { type: Object, required: true },
})

const brief = computed(() => {
  const t = (props.card.text || '').trim()
  return t ? `你的需求：${t.length > 60 ? t.slice(0, 60) + '…' : t}` : ''
})

function confirm() {
  confirmStack(props.card, 'confirm')
}
function cancel() {
  confirmStack(props.card, 'cancel')
}
</script>

<template>
  <div class="stack-row">
    <div class="stack-card" :class="card.status">
      <div class="stack-head">
        <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="M8 1.8 14.2 5 8 8.2 1.8 5 8 1.8z"/><path d="M1.8 8.2 8 11.4l6.2-3.2M1.8 11.2 8 14.4l6.2-3.2"/></svg>
        <span>技术栈确认</span>
      </div>

      <template v-if="card.status === 'pending'">
        <p class="stack-notice">{{ card.notice }}</p>
        <p v-if="brief" class="stack-brief">{{ brief }}</p>
        <div class="stack-actions">
          <button class="stack-btn primary" type="button" :disabled="card.busy" @click="confirm">
            {{ card.busy ? '处理中…' : '用 React + Vite 构建' }}
          </button>
          <button class="stack-btn ghost" type="button" :disabled="card.busy" @click="cancel">取消</button>
        </div>
        <p class="stack-hint">确认后会按原需求重新规划并生成，产物仍是 React 18 + Vite 5 多文件工程。</p>
        <p v-if="card.error" class="stack-err">{{ card.error }}</p>
      </template>

      <template v-else>
        <p class="stack-result" :class="{ muted: card.status !== 'accepted' }">
          {{ card.status === 'accepted'
            ? '已确认，正在用 React + Vite 重新规划并生成。'
            : card.status === 'expired'
              ? '确认已过期，如有需要请重新发送需求。'
              : '已取消，本次不会生成页面。' }}
        </p>
      </template>
    </div>
  </div>
</template>

<style scoped>
.stack-row { display: flex; justify-content: flex-start; animation: fadeUp 0.22s ease both; }
.stack-card {
  max-width: 94%; background: var(--panel); border: 1px solid var(--line-2); border-radius: 12px 12px 12px 4px;
  padding: 10px 12px 11px; font-size: 13px; line-height: 1.6; color: #dfe3ee;
}
.stack-card.accepted { border-color: rgba(74, 222, 128, 0.22); }
.stack-card.expired, .stack-card.declined { opacity: 0.82; }
.stack-head { display: flex; align-items: center; gap: 6px; font-size: 12px; font-weight: 600; color: #b3a7ff; margin-bottom: 5px; }
.stack-head svg { width: 13px; height: 13px; flex: none; }
.stack-notice { margin: 0 0 6px; color: #dfe3ee; word-break: break-word; }
.stack-brief { margin: 0 0 9px; font-size: 11.5px; color: var(--sub); word-break: break-word; }
.stack-actions { display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 7px; }
.stack-btn {
  height: 28px; padding: 0 11px; border-radius: 8px; border: 1px solid var(--line-2); background: var(--panel-2);
  color: var(--text); font-size: 12px; line-height: 1; white-space: nowrap; transition: 0.15s;
}
.stack-btn:hover:not(:disabled) { border-color: #3a3358; background: #171a25; }
.stack-btn:disabled { opacity: 0.45; cursor: not-allowed; }
.stack-btn.primary { background: linear-gradient(180deg, #a99bff, #8b78ff); border-color: transparent; color: #0b0c10; font-weight: 600; }
.stack-btn.primary:hover:not(:disabled) { filter: brightness(1.08); }
.stack-btn.ghost { background: transparent; color: var(--sub); border-color: transparent; }
.stack-btn.ghost:hover:not(:disabled) { color: var(--text); background: rgba(255, 255, 255, 0.04); border-color: var(--line); }
.stack-hint { margin: 0; font-size: 11px; line-height: 1.55; color: var(--dim); }
.stack-err { margin: 6px 0 0; font-size: 11.5px; color: #ffb4b4; }
.stack-result { margin: 0; word-break: break-word; }
.stack-result.muted { color: var(--sub); }
</style>
