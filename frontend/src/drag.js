/**
 * 列宽拖拽的通用启动函数（侧栏右缘 / 对话列右缘 / 右侧抽屉左缘共用）。
 *
 * 解决的问题：鼠标拖过预览 iframe 时，事件会被 iframe 吃掉，父页面收不到 pointerup，
 * 于是「松开鼠标后还在跟着动、光标/高亮也一直不消失」。
 * 这里用 pointer capture + 拖动期间全局屏蔽 iframe 指针事件 + 失焦兜底，保证松手 / 取消 / 失焦都会结束拖动。
 *
 * @param {PointerEvent} e pointerdown 事件
 * @param {(ev: PointerEvent) => void} onMove 拖动中回调
 * @param {() => void} [onEnd] 结束回调（无论正常松手还是被取消都会调用一次）
 */
export function startColumnDrag(e, onMove, onEnd) {
  if (e.button !== undefined && e.button !== 0) return
  e.preventDefault()
  const el = e.currentTarget
  const pid = e.pointerId
  let done = false
  let captured = false
  try {
    if (el && el.setPointerCapture && pid != null) {
      el.setPointerCapture(pid)
      captured = true
    }
  } catch {
    /* ignore */
  }
  document.body.classList.add('col-resizing')

  const onPointerMove = (ev) => {
    if (pid != null && ev.pointerId != null && ev.pointerId !== pid) return
    onMove(ev)
  }
  const finish = (ev) => {
    if (done) return
    if (ev && ev.type === 'pointerup' && pid != null && ev.pointerId !== pid) return
    done = true
    window.removeEventListener('pointermove', onPointerMove)
    window.removeEventListener('pointerup', finish)
    window.removeEventListener('pointercancel', finish)
    window.removeEventListener('blur', finish)
    if (captured) {
      try {
        el.releasePointerCapture(pid)
      } catch {
        /* ignore */
      }
    }
    window.removeEventListener('lostpointercapture', finish, true)
    document.body.classList.remove('col-resizing')
    if (onEnd) onEnd()
  }

  window.addEventListener('pointermove', onPointerMove)
  window.addEventListener('pointerup', finish)
  window.addEventListener('pointercancel', finish)
  window.addEventListener('blur', finish)
  window.addEventListener('lostpointercapture', finish, true)
}
