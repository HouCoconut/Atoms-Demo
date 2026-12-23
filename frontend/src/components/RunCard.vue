<script setup>
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { state, busy, approveRun, declineRun, setActiveVersion, retryRun, runPromptText } from '../store'

const props = defineProps({ run: { type: Object, required: true } })
const run = props.run

const AGENTS = {
  mike: { name: 'Mike', role: 'Team Leader', letter: 'M' },
  alex: { name: 'Alex', role: 'Engineer', letter: 'A' },
  verifier: { name: 'Verifier', role: 'Check & Repair', letter: 'V' },
}

const PHASES = {
  planning: { text: 'Mike 规划中', cls: 'accent' },
  waiting: { text: '等待批准', cls: 'amber' },
  running: { text: 'Alex 生成中', cls: 'accent' },
  verifying: { text: '校验中', cls: 'amber' },
  fixing: { text: '自动修复中', cls: 'amber' },
  done: { text: '已完成', cls: 'green' },
  cancelled: { text: '已停止', cls: '' },
  declined: { text: '已取消', cls: '' },
  failed: { text: '失败', cls: 'red' },
}
const phase = computed(() => PHASES[run.phase] || { text: run.phase, cls: '' })

const nowTick = ref(Date.now())
let timer = null
onMounted(() => {
  timer = setInterval(() => (nowTick.value = Date.now()), 500)
})
onBeforeUnmount(() => clearInterval(timer))

const elapsed = computed(() => {
  const end = run.endedAt || nowTick.value
  const s = Math.max(0, Math.round((end - run.startedAt) / 1000))
  return s
})

const version = computed(() => (run.versionId ? state.versions.find((v) => v.id === run.versionId) : null))
const retryText = computed(() => (run.phase === 'failed' ? runPromptText(run) : ''))
const fmtTokens = (n) => (n >= 1000 ? (n / 1000).toFixed(1) + 'k' : String(n))
const msText = (ms) => (ms >= 1000 ? (ms / 1000).toFixed(1) + 's' : Math.round(ms) + 'ms')
// 明细行按行首符号判定：✓ 通过用绿色、✕ 失败用红色，其余保持默认灰
const detailClass = (d) => {
  const t = String(d ?? '').trimStart()
  if (t.startsWith('✓')) return 'ok'
  if (t.startsWith('✕') || t.startsWith('×')) return 'bad'
  return ''
}

function toggle(step) {
  if (step.detail?.length) step.open = !step.open
}
</script>

<template>
  <article class="run">
    <!-- Working Process -->
    <div class="wp">
      <div class="wp-head">
        <span class="wp-title">Working Process</span>
        <span class="pill" :class="phase.cls"><span class="dot"></span>{{ phase.text }}</span>
        <span class="spacer"></span>
        <span v-if="run.phase === 'waiting'" class="wp-meta">等待你的确认</span>
        <span v-else-if="run.tokens" class="wp-meta mono">{{ fmtTokens(run.tokens) }} tokens · {{ elapsed }}s</span>
        <span v-else class="wp-meta mono">{{ elapsed }}s</span>
      </div>

      <div class="steps">
        <div v-for="s in run.steps" :key="s.id" class="step" :class="s.state">
          <button class="step-row" :class="{ expandable: s.detail?.length }" @click="toggle(s)">
            <span class="av" :class="s.agent">{{ AGENTS[s.agent]?.letter }}</span>
            <span class="step-body">
              <span class="step-title">{{ s.title }}</span>
              <span class="step-agent">{{ AGENTS[s.agent]?.name }} · {{ AGENTS[s.agent]?.role }}</span>
            </span>
            <span class="step-right">
              <span v-if="s.state === 'run'" class="spinner"></span>
              <svg v-else-if="s.state === 'done'" class="st-ic ok" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M3.5 8.5l3 3 6-6.5"/></svg>
              <svg v-else class="st-ic fail" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"><path d="M4.5 4.5l7 7m0-7l-7 7"/></svg>
              <span v-if="s.ms" class="ms mono">{{ msText(s.ms) }}</span>
              <svg v-if="s.detail?.length" class="chev" :class="{ open: s.open }" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><path d="M4.5 6.5L8 10l3.5-3.5"/></svg>
            </span>
          </button>
          <transition name="fold">
            <div v-if="s.open && s.detail?.length" class="step-detail mono">
              <div v-for="(d, i) in s.detail" :key="i" class="detail-line" :class="detailClass(d)">{{ d }}</div>
            </div>
          </transition>
        </div>
      </div>

      <div v-if="run.errorLog.length && ['fixing', 'failed'].includes(run.phase)" class="err-box">
        <div class="err-head">
          <span class="err-dot"></span>{{ run.phase === 'failed' ? '执行失败' : 'Verifier 捕获到错误，Alex 正在修复' }}
        </div>
        <pre class="mono">{{ run.errorLog.join('\n') }}</pre>
      </div>

      <!-- 失败重试：用同一句指令重新走一遍流程 -->
      <div v-if="run.phase === 'failed'" class="retry-row">
        <button
          class="btn sm retry-btn"
          type="button"
          :disabled="busy"
          :title="busy ? '当前正在处理其他任务，完成后再重试' : retryText ? `重新发送：${retryText}` : '重新发送原始指令'"
          @click="retryRun(run.id)"
        >
          <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="M13 8a5 5 0 1 1-1.5-3.55"/><path d="M13 2.8v2.7h-2.7"/></svg>
          重试
        </button>
        <span class="retry-hint">{{ busy ? '当前任务处理中，完成后再重试' : '用同一句指令重新执行' }}</span>
      </div>
    </div>

    <!-- Plan + Spec 卡片 -->
    <section v-if="run.plan" class="card plan-card">
      <header class="card-h">
        <span class="card-ic plan">
          <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="M3 4.5h10M3 8h7M3 11.5h5"/></svg>
        </span>
        <span class="card-ht">
          <span class="card-t">{{ run.intent === 'create' ? '执行计划' : '修改计划' }}<em>{{ run.plan.title }}</em></span>
          <span class="card-s">Mike · Team Leader</span>
        </span>
        <span v-if="run.phase === 'waiting'" class="pill amber"><span class="dot"></span>待批准</span>
        <span v-else-if="['running', 'verifying', 'fixing', 'done'].includes(run.phase)" class="pill green"><span class="dot"></span>已批准</span>
        <span v-else-if="run.phase === 'failed'" class="pill red"><span class="dot"></span>未完成</span>
        <span v-else class="pill"><span class="dot"></span>{{ run.phase === 'declined' ? '已放弃' : '未执行' }}</span>
      </header>

      <ol class="plan-steps">
        <li v-for="(p, i) in run.plan.steps" :key="i">
          <span class="num mono">{{ i + 1 }}</span>
          <span class="ps-body"><b>{{ p.title }}</b><small>{{ p.detail }} · <em class="owner">{{ p.owner }}</em></small></span>
        </li>
      </ol>

      <div class="spec">
        <div class="spec-row">
          <span class="k">Spec</span>
          <p class="v">{{ run.plan.spec.summary }}</p>
        </div>
        <div class="spec-chips">
          <span v-for="sec in run.plan.spec.sections" :key="sec.name" class="chip" :title="sec.goal">{{ sec.name }}</span>
        </div>
        <div class="spec-grid">
          <div>
            <span class="k">交互功能</span>
            <ul class="dots">
              <li v-for="f in run.plan.spec.features" :key="f">{{ f }}</li>
            </ul>
          </div>
          <div>
            <span class="k">视觉风格</span>
            <p class="style">{{ run.plan.spec.style.vibe }} · {{ run.plan.spec.style.palette }}<br />{{ run.plan.spec.style.font }}</p>
            <span class="k k2">验收标准</span>
            <ul class="dots">
              <li v-for="a in run.plan.spec.acceptance" :key="a">{{ a }}</li>
            </ul>
          </div>
        </div>
      </div>

      <footer v-if="run.phase === 'waiting'" class="plan-actions">
        <button class="btn primary" :disabled="run.approving" @click="approveRun(run.id)">
          <svg class="icon-svg" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M3 8.5l3 3 7-7.5"/></svg>
          {{ run.intent === 'create' ? 'Approve 批准生成' : 'Approve 批准修改' }}
        </button>
        <button class="btn" :disabled="run.approving" @click="declineRun(run.id)">Decline</button>
        <span class="action-hint">批准后 Alex 开始{{ run.intent === 'create' ? '编写代码' : '应用修改' }}</span>
      </footer>
      <footer v-else-if="run.phase === 'declined'" class="plan-actions declined">
        <span>已 Decline：调整描述后重新发送即可</span>
      </footer>
      <footer v-else-if="run.phase === 'cancelled'" class="plan-actions declined">
        <span>已停止本次生成，不会产生新版本</span>
      </footer>
    </section>

    <!-- 版本卡片 -->
    <section v-if="version" class="card version-card">
      <span class="card-ic ver">
        <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="M3 5.5l5-2.5 5 2.5-5 2.5-5-2.5z"/><path d="M3 8l5 2.5L13 8M3 10.5L8 13l5-2.5"/></svg>
      </span>
      <span class="card-ht">
        <span class="card-t">已生成 {{ version.label }}<em>{{ version.summary }}</em></span>
        <span class="card-s">Alex · {{ new Date(version.createdAt).toLocaleTimeString('zh-CN', { hour12: false }) }}</span>
      </span>
      <span v-if="state.activeVersionId === version.id" class="pill green"><span class="dot"></span>当前预览</span>
      <button v-else class="btn sm" @click="setActiveVersion(version.id)">查看</button>
    </section>

    <!-- 停止 / 取消提示（无 Plan 卡片的早期取消） -->
    <div v-if="run.phase === 'cancelled' && !run.plan" class="notice">已停止本次生成，不会产生新版本。</div>
  </article>
</template>

<style scoped>
.run { display: flex; flex-direction: column; gap: 8px; animation: fadeUp 0.25s ease both; }

.wp { background: var(--panel); border: 1px solid var(--line); border-radius: var(--r-md); padding: 10px 12px 6px; }
.wp-head { display: flex; align-items: center; gap: 8px; padding: 2px 2px 8px; }
.wp-title { font-size: 12px; font-weight: 600; color: var(--sub); letter-spacing: 0.02em; }
.spacer { flex: 1; }
.wp-meta { font-size: 11px; color: var(--dim); }

.steps { display: flex; flex-direction: column; }
.step { border-top: 1px solid rgba(255, 255, 255, 0.035); }
.step-row {
  width: 100%; display: flex; align-items: center; gap: 9px; padding: 8px 2px;
  background: transparent; border: none; color: inherit; text-align: left;
}
.step-row.expandable { cursor: pointer; }
.step-body { display: flex; flex-direction: column; min-width: 0; flex: 1; gap: 1px; }
.step-title { font-size: 12.5px; line-height: 1.4; color: var(--text); }
.step.fail .step-title { color: #ffb4b4; }
.step-agent { font-size: 10.5px; color: var(--dim); }
.step-right { display: inline-flex; align-items: center; gap: 6px; color: var(--dim); }
.ms { font-size: 10.5px; }
.chev { width: 12px; height: 12px; transition: 0.15s; }
.chev.open { transform: rotate(180deg); }
.st-ic { width: 13px; height: 13px; }
.st-ic.ok { color: var(--green); }
.st-ic.fail { color: var(--red); }
.spinner { width: 12px; height: 12px; border-radius: 50%; border: 1.5px solid rgba(157, 140, 255, 0.25); border-top-color: var(--accent); animation: spin 0.7s linear infinite; display: inline-block; }

.av {
  width: 24px; height: 24px; border-radius: 50%; flex: none; display: inline-grid; place-items: center;
  font-size: 10.5px; font-weight: 700; color: #0b0c10;
}
.av.mike { background: linear-gradient(135deg, #c9bfff, #8b78ff); }
.av.alex { background: linear-gradient(135deg, #9ef0be, #3ecf84); }
.av.verifier { background: linear-gradient(135deg, #ffd98a, #f0a726); }

.step-detail {
  margin: 0 0 8px 33px; padding: 8px 10px; border-radius: 8px; background: #0d0f15;
  border: 1px solid var(--line); font-size: 11px; line-height: 1.65; color: #9aa6bd; overflow-x: auto;
}
.detail-line.ok { color: var(--green); }
.detail-line.bad { color: #ff9d9d; }
.fold-enter-active, .fold-leave-active { transition: 0.15s; }
.fold-enter-from, .fold-leave-to { opacity: 0; }

.err-box { margin: 2px 0 8px; border: 1px solid rgba(248, 113, 113, 0.28); background: var(--red-soft); border-radius: 8px; padding: 8px 10px; }
.err-head { display: flex; align-items: center; gap: 6px; font-size: 11.5px; color: #ffb4b4; margin-bottom: 4px; }
.err-dot { width: 6px; height: 6px; border-radius: 50%; background: var(--red); }
.err-box pre { margin: 0; font-size: 10.5px; line-height: 1.6; color: #ffc9c9; white-space: pre-wrap; word-break: break-word; }

.retry-row { display: flex; align-items: center; gap: 9px; padding: 2px 2px 8px; flex-wrap: wrap; }
.retry-btn { gap: 5px; }
.retry-btn svg { width: 12px; height: 12px; flex: none; }
.retry-hint { font-size: 11px; color: var(--dim); min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }

/* 卡片 */
.card { background: var(--panel); border: 1px solid var(--line-2); border-radius: var(--r-md); padding: 12px 13px; }
.card-h { display: flex; align-items: center; gap: 9px; }
.card-ic { width: 28px; height: 28px; border-radius: 8px; display: grid; place-items: center; flex: none; }
.card-ic svg { width: 15px; height: 15px; }
.card-ic.plan { background: rgba(157, 140, 255, 0.14); color: #b3a7ff; }
.card-ic.ver { background: rgba(74, 222, 128, 0.12); color: #6fe39a; }
.card-ht { flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 1px; }
.card-t { font-size: 13px; font-weight: 600; display: flex; align-items: baseline; gap: 7px; flex-wrap: wrap; }
.card-t em { font-style: normal; font-weight: 400; font-size: 11.5px; color: var(--sub); overflow: hidden; text-overflow: ellipsis; }
.card-s { font-size: 11px; color: var(--dim); }

.plan-steps { list-style: none; margin: 12px 0 0; padding: 0; display: flex; flex-direction: column; gap: 8px; }
.plan-steps li { display: flex; gap: 9px; align-items: flex-start; }
.num { width: 18px; height: 18px; flex: none; border-radius: 6px; background: var(--panel-3); border: 1px solid var(--line-2); font-size: 10.5px; display: grid; place-items: center; color: var(--sub); margin-top: 1px; }
.ps-body { display: flex; flex-direction: column; gap: 1px; min-width: 0; }
.ps-body b { font-weight: 500; font-size: 12.5px; color: var(--text); }
.ps-body small { font-size: 11px; color: var(--dim); line-height: 1.5; }
.owner { font-style: normal; color: #7f8aa3; text-transform: capitalize; }

.spec { margin-top: 12px; padding-top: 10px; border-top: 1px dashed var(--line-2); display: flex; flex-direction: column; gap: 8px; }
.spec-row { display: flex; gap: 8px; align-items: baseline; }
.k { font-size: 10px; letter-spacing: 0.08em; text-transform: uppercase; color: var(--dim); flex: none; width: 58px; }
.k2 { display: block; width: auto; margin-top: 8px; }
.v { margin: 0; font-size: 12px; color: var(--text); line-height: 1.5; }
.spec-chips { display: flex; flex-wrap: wrap; gap: 5px; padding-left: 66px; }
.chip { font-size: 10.5px; padding: 3px 8px; border-radius: 6px; background: var(--panel-3); border: 1px solid var(--line); color: #b3bccf; }
.spec-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; }
.dots { list-style: none; margin: 4px 0 0; padding: 0; font-size: 11.5px; color: var(--sub); line-height: 1.7; }
.dots li::before { content: '·'; margin-right: 6px; color: var(--accent); }
.style { margin: 4px 0 0; font-size: 11.5px; color: var(--sub); line-height: 1.6; }

.plan-actions { display: flex; align-items: center; flex-wrap: wrap; gap: 8px; margin-top: 13px; padding-top: 11px; border-top: 1px solid var(--line); }
.plan-actions .btn { white-space: nowrap; flex: none; }
.action-hint { flex-basis: 100%; order: 9; font-size: 11px; color: var(--dim); margin: 0; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.plan-actions.declined { color: var(--sub); font-size: 12px; }

.version-card { display: flex; align-items: center; gap: 9px; }
.version-card .card-ht { min-width: 0; }
.version-card .card-t em { max-width: 190px; white-space: nowrap; }

.notice { font-size: 11.5px; color: var(--dim); padding: 2px 4px; }
</style>
