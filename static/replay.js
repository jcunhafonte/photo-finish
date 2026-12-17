(() => {
  const $ = id => document.getElementById(id);
  const replay = $('replay-btn'), start = $('start-btn'), cancel = $('cancel-btn');
  const RECORDINGS = {
    judges: { path: '/static/demo-judges.json' },
    featured: { path: '/static/demo-featured.json' },
    boltons: { path: '/static/demo-boltons.json', label: 'BOLTONS' },
    streaming: { path: '/static/demo-streaming.json' },
  };
  const demo = new URLSearchParams(location.search).get('demo');
  const autoplay = demo === '' || demo === 'judges' || demo === 'featured' || demo === 'boltons' || demo === 'streaming';
  const selected = demo === 'featured' ? 'featured' : demo === 'boltons' ? 'boltons' : demo === 'streaming' ? 'streaming' : 'judges';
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
      const data = await response.json();
      signal.throwIfAborted();
      const { test, frames, label, recorded_on } = data;
      const raceReady = frames.find(([, event]) => event.type === 'stage' && event.mode === 'race' && event.stage === 'ready')?.[1];
      const excerpt = raceReady?.excerpt ?? data.excerpt;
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
