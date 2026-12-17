(() => {
  const $ = id => document.getElementById(id);
  const replay = $('replay-btn'), start = $('start-btn'), cancel = $('cancel-btn');
  const RECORDINGS = {
    featured: { path: '/static/demo-featured.json' },
    boltons: { path: '/static/demo-boltons.json', label: 'BOLTONS' },
    streaming: { path: '/static/demo-streaming.json' },
  };
  const demo = new URLSearchParams(location.search).get('demo');
  const autoplay = demo === '' || demo === 'featured' || demo === 'boltons' || demo === 'streaming';
  const selected = demo === 'boltons' ? 'boltons' : demo === 'streaming' ? 'streaming' : 'featured';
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
    const recording = RECORDINGS[selected];
    resetUI();
    setRunning(true);
    $('stage-badge').textContent = 'Loading replay';
    let started = false;
    try {
      const response = await fetch(recording.path, { signal });
      if (!response.ok) throw new Error('Replay unavailable');
      const { test, excerpt, frames, label, recorded_on } = await response.json();
      signal.throwIfAborted();
      dispatchPhotoFinish('photo-finish:start', {
        replay: true, test, excerpt,
        recordingLabel: label ?? recording.label,
        recordedOn: recorded_on,
        hasLaneCode: frames.some(([, event]) => event.type === 'lane_code'),
      });
      $('patch-state').textContent = 'Loading…';
      $('patch').textContent = 'Waiting for the verified patch…';
      started = true;
      const origin = performance.now();
      for (const [ms, event] of frames) {
        await wait(Math.max(0, ms - (performance.now() - origin)), signal);
        handleEvent(event);
        dispatchPhotoFinish('photo-finish:event', { ...event, timeline_seconds: ms / 1000 });
      }
    } catch {
      $('stage-badge').textContent = signal.aborted ? 'Cancelled' : 'Replay unavailable';
      if (signal.aborted) markActiveLanesCancelled();
    } finally {
      if (started) finalizePatchState(signal.aborted, $('stage-badge').textContent === 'Replay unavailable');
      controller = null;
      setRunning(false);
      if (started) dispatchPhotoFinish('photo-finish:end', { status: $('stage-badge').textContent });
    }
  }
  replay.addEventListener('click', play);
  cancel.addEventListener('click', () => controller?.abort());
  if (autoplay) play();
})();
