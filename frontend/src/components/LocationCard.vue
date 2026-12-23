<script setup>
import { computed } from 'vue'
import { confirmLocation, requestBrowserPosition } from '../store'

const props = defineProps({
  card: { type: Object, required: true },
})

const SRC_LABEL = { gps: '浏览器精确定位', ip: '基于 IP 估算', manual: '手动设置' }
function sourceLabel(s) {
  return SRC_LABEL[s] || ''
}

const heading = computed(() => (props.card.messageId ? '确认一下你的位置' : '设置当前位置'))
const brief = computed(() => {
  const t = (props.card.text || '').trim()
  if (!t) return '设置后，涉及「我这里」的天气、本地资讯等问题会直接按这个位置回答。'
  const short = t.length > 26 ? t.slice(0, 26) + '…' : t
  return `「${short}」和你的位置有关，需要用哪个位置来回答？`
})

function useIp() {
  confirmLocation(props.card, { action: 'ip' })
}
function useManual() {
  const label = (props.card.input || '').trim()
  if (!label) return
  confirmLocation(props.card, { action: 'manual', label })
}
function skip() {
  confirmLocation(props.card, { action: 'skip' })
}
async function useGps() {
  if (props.card.busy) return
  props.card.busy = true
  props.card.error = ''
  const pos = await requestBrowserPosition()
  if (!pos.ok) {
    props.card.busy = false
    props.card.error =
      pos.code === 1
        ? '浏览器定位未授权，可改用「使用当前城市」或直接输入城市'
        : '浏览器定位不可用，可改用「使用当前城市」或直接输入城市'
    return
  }
  props.card.busy = false
  confirmLocation(props.card, { action: 'gps', lat: pos.lat, lon: pos.lon })
}
</script>

<template>
  <div class="loc-row">
    <div class="loc-card" :class="card.status">
      <div class="loc-head">
        <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="M8 14s4.5-3.9 4.5-7.5a4.5 4.5 0 1 0-9 0C3.5 10.1 8 14 8 14z"/><circle cx="8" cy="6.5" r="1.6"/></svg>
        <span>{{ heading }}</span>
      </div>

      <template v-if="card.status === 'pending'">
        <p class="loc-brief">{{ brief }}</p>
        <div class="loc-actions">
          <button class="loc-btn primary" type="button" :disabled="card.busy" @click="useIp">使用当前城市</button>
          <button class="loc-btn" type="button" :disabled="card.busy" @click="useGps">浏览器精确定位</button>
          <button class="loc-btn ghost" type="button" :disabled="card.busy" @click="skip">不用了</button>
        </div>
        <div class="loc-manual">
          <input
            v-model="card.input"
            type="text"
            maxlength="30"
            placeholder="或直接输入城市，如：杭州"
            :disabled="card.busy"
            @keydown.enter.prevent="useManual"
          />
          <button class="loc-btn" type="button" :disabled="card.busy || !card.input.trim()" @click="useManual">确定</button>
        </div>
        <p class="loc-hint">「使用当前城市」按网络 IP 估算，仅到城市，不弹浏览器授权；「浏览器精确定位」会请求浏览器定位权限。</p>
        <p v-if="card.error" class="loc-err">{{ card.error }}</p>
      </template>

      <template v-else-if="card.status === 'resolved'">
        <p class="loc-result">
          已使用位置：<strong>{{ card.location?.label || card.location?.city }}</strong>
          <span v-if="card.location?.source" class="loc-src">{{ sourceLabel(card.location.source) }}</span>
        </p>
      </template>

      <template v-else>
        <p class="loc-result muted">
          {{ card.status === 'expired' ? '位置确认已过期，如有需要请重新发送或点击左下角设置位置。' : '已跳过位置确认，本次回答不会使用你的位置。' }}
        </p>
      </template>
    </div>
  </div>
</template>

<style scoped>
.loc-row { display: flex; justify-content: flex-start; animation: fadeUp 0.22s ease both; }
.loc-card {
  max-width: 94%; background: var(--panel); border: 1px solid var(--line-2); border-radius: 12px 12px 12px 4px;
  padding: 10px 12px 11px; font-size: 13px; line-height: 1.6; color: #dfe3ee;
}
.loc-card.resolved { border-color: rgba(74, 222, 128, 0.22); }
.loc-head { display: flex; align-items: center; gap: 6px; font-size: 12px; font-weight: 600; color: #b3a7ff; margin-bottom: 4px; }
.loc-head svg { width: 13px; height: 13px; flex: none; }
.loc-brief { margin: 0 0 9px; color: #dfe3ee; word-break: break-word; }
.loc-actions { display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 8px; }
.loc-btn {
  height: 28px; padding: 0 11px; border-radius: 8px; border: 1px solid var(--line-2); background: var(--panel-2);
  color: var(--text); font-size: 12px; line-height: 1; white-space: nowrap; transition: 0.15s;
}
.loc-btn:hover:not(:disabled) { border-color: #3a3358; background: #171a25; }
.loc-btn:disabled { opacity: 0.45; cursor: not-allowed; }
.loc-btn.primary { background: linear-gradient(180deg, #a99bff, #8b78ff); border-color: transparent; color: #0b0c10; font-weight: 600; }
.loc-btn.primary:hover:not(:disabled) { filter: brightness(1.08); background: linear-gradient(180deg, #a99bff, #8b78ff); }
.loc-btn.ghost { background: transparent; color: var(--sub); border-color: transparent; }
.loc-btn.ghost:hover:not(:disabled) { color: var(--text); background: rgba(255, 255, 255, 0.04); border-color: var(--line); }
.loc-manual { display: flex; gap: 6px; margin-bottom: 7px; }
.loc-manual input {
  flex: 1; min-width: 0; height: 28px; padding: 0 9px; border-radius: 8px; border: 1px solid var(--line-2);
  background: var(--bg-soft); color: var(--text); font-size: 12px; outline: none;
}
.loc-manual input:focus { border-color: rgba(157, 140, 255, 0.5); }
.loc-manual input::placeholder { color: #5b6376; }
.loc-hint { margin: 0; font-size: 11px; line-height: 1.55; color: var(--dim); }
.loc-err { margin: 6px 0 0; font-size: 11.5px; color: #ffb4b4; }
.loc-result { margin: 0; word-break: break-word; }
.loc-result.muted { color: var(--sub); }
.loc-result strong { color: #7ee7a8; font-weight: 600; }
.loc-src { margin-left: 6px; padding: 1px 6px; border-radius: 999px; font-size: 10.5px; color: var(--sub); border: 1px solid var(--line); }
</style>
