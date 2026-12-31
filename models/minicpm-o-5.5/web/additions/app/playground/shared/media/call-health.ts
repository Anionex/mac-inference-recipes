// Keep only technical state for this tab. No media, prompts or session identifiers.
const key = 'omni.call.health.v1';
const history: string[] = (() => {
  try {
    return JSON.parse(sessionStorage.getItem(key) || '[]').slice(-12);
  } catch {
    return [];
  }
})();
export function noteCall(event: string) {
  history.push(new Date().toTimeString().slice(0, 8) + ' ' + event);
  if (history.length > 12) history.shift();
  try {
    sessionStorage.setItem(key, JSON.stringify(history));
  } catch {
    /* private browsing */
  }
}
export function recentCallEvents() {
  return history.slice(-6);
}
if ((document as Document & { wasDiscarded?: boolean }).wasDiscarded)
  noteCall('Chrome 已回收并重载此页面');

export function observeCall(signal: AbortSignal) {
  document.addEventListener(
    'visibilitychange',
    () => noteCall(document.hidden ? '切到后台' : '返回前台'),
    { signal },
  );
  document.addEventListener('freeze', () => noteCall('页面被冻结'), { signal });
  document.addEventListener('resume', () => noteCall('页面恢复运行'), { signal });
  window.addEventListener('pagehide', () => noteCall('离开对话页'), { signal, capture: true });
}

export function recoverAudio(ctx: AudioContext, label: string, signal: AbortSignal) {
  let waiting = false;
  const recover = () => {
    if (signal.aborted || ctx.state === 'closed' || ctx.state === 'running' || waiting) return;
    waiting = true;
    void ctx
      .resume()
      .then(() => {
        if (!signal.aborted && ctx.state === 'running') noteCall(label + '已恢复');
      })
      .catch(() => {})
      .finally(() => {
        waiting = false;
      });
  };
  ctx.addEventListener(
    'statechange',
    () => {
      if (ctx.state === 'running' || ctx.state === 'closed') return;
      noteCall(label + '暂停');
      recover();
    },
    { signal },
  );
  document.addEventListener('visibilitychange', recover, { signal });
  document.addEventListener('resume', recover, { signal });
  window.addEventListener('focus', recover, { signal });
  document.addEventListener('pointerdown', recover, { signal, capture: true });
  recover();
}
