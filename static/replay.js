(() => {
  const $ = id => document.getElementById(id);
  const replay = $('replay-btn'), start = $('start-btn'), cancel = $('cancel-btn');
  let controller;
  function wait(ms, signal) {
    return new Promise((resolve, reject) => {
      if (signal.aborted) { reject(signal.reason); return; }
      function abort() { clearTimeout(timer); reject(signal.reason); }
      const timer = setTimeout(() => {
        signal.removeEventListener('abort', abort);
        resolve();
      }, ms);
      signal.addEventListener('abort', abort, { once: true });
    });
  }
  async function play() {
    if (controller || start.disabled) return;
    controller = new AbortController();
    const { signal } = controller;
    resetUI();
    setRunning(true);
    replay.disabled = true;
    $('stage-badge').textContent = 'Loading replay';
    let started = false;
    try {
      const response = await fetch('/static/demo-boltons.json', { signal });
      if (!response.ok) throw new Error('Replay unavailable');
      const { test, excerpt, frames } = await response.json();
      signal.throwIfAborted();
      dispatchPhotoFinish('photo-finish:start', { replay: true, test, excerpt });
      $('patch-state').textContent = 'Loading…';
      $('patch').textContent = 'Waiting for the verified patch…';
      started = true;
      const origin = performance.now();
      for (const [ms, event] of frames) {
        await wait(Math.max(0, ms - (performance.now() - origin)), signal);
        handleEvent(event);
        dispatchPhotoFinish('photo-finish:event', event);
      }
    } catch {
      $('stage-badge').textContent = signal.aborted ? 'Cancelled' : 'Replay unavailable';
      if (signal.aborted) markActiveLanesCancelled();
    } finally {
      if (started) finalizePatchState(signal.aborted, $('stage-badge').textContent === 'Replay unavailable');
      if (started) dispatchPhotoFinish('photo-finish:end', { status: $('stage-badge').textContent });
      controller = null;
      setRunning(false);
      replay.disabled = false;
    }
  }
  replay.addEventListener('click', play);
  cancel.addEventListener('click', () => controller?.abort());
  document.addEventListener('photo-finish:start', () => { replay.disabled = true; });
  document.addEventListener('photo-finish:end', () => { replay.disabled = false; });
  if (new URLSearchParams(location.search).get('demo') === 'boltons') play();
})();
