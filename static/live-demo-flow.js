(() => {
  const $ = id => document.getElementById(id);
  const dialog = $('live-demo');
  const stage = window.createDemoStage(dialog);
  const aliases = new Set(['breakit', 'breakit-toy', 'stadium']);
  const SETUP_GAP_MS = 1200;
  let active, last;
  function wait(ms, signal) {
    return new Promise((resolve, reject) => {
      signal.throwIfAborted();
      function abort() { clearTimeout(timer); reject(signal.reason); }
      const timer = setTimeout(() => { signal.removeEventListener('abort', abort); resolve(); }, ms);
      signal.addEventListener('abort', abort, { once: true });
    });
  }
  async function playback(run) {
    const response = await fetch('/static/demo-' + run.recorded + '.json', {signal: run.signal});
    if (!response.ok) throw new Error('Replay unavailable');
    const data = await response.json();
    run.date = data.recorded_date;
    $('demo-kicker').textContent = ['Recorded replay', run.date].filter(Boolean).join(' · ');
    // Schedule against a fixed origin so render time doesn't add up as drift.
    const origin = performance.now();
    let previous = 0, skipped = 0, racing = false;
    for (const [ms, frame] of data.frames) {
      const gap = ms - previous;
      // Fast-forward long setup pauses before the race starts; the clock keeps recorded time.
      if (!racing && gap > SETUP_GAP_MS) {
        skipped += gap - SETUP_GAP_MS;
        stage.skip(gap - SETUP_GAP_MS);
      }
      if (frame.type === 'sabotage') racing = true;
      await wait(Math.max(0, ms - skipped - (performance.now() - origin)), run.signal);
      previous = ms;
      const before = performance.now();
      await stage.render({...frame, timeline_ms: frame.timeline_ms ?? ms}, run);
      // A deliberate on-screen pause shifts the rest of the timeline instead of causing a burst.
      const paused = performance.now() - before;
      if (paused > 100) skipped -= paused;
    }
  }
  async function live(run) {
    const response = await fetch('/live-demo?mode=' + run.mode + '&fixture=' + run.fixture, {
      method: 'POST', headers: {'X-Race-Request': '1'}, signal: run.signal,
    });
    if (!response.ok) throw new Error((await response.json()).detail || 'Live run unavailable');
    const reader = response.body.getReader(), decoder = new TextDecoder();
    let buffer = '', ended = false;
    while (true) {
      const {done, value} = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, {stream: true});
      const frames = buffer.split('\n\n');
      buffer = frames.pop();
      for (const frame of frames) {
        if (!frame.startsWith('data: ')) continue;
        const event = JSON.parse(frame.slice(6));
        await stage.render(event, run);
        if (event.type === 'demo_end') ended = true;
      }
    }
    if (!ended) throw new Error('Live run ended early');
  }
  async function open(mode, fixture, recorded) {
    if (active || $('start-btn').disabled) return;
    const controller = new AbortController();
    const run = {mode, fixture, recorded, signal: controller.signal, wait: ms => wait(ms, controller.signal)};
    last = run;
    active = controller;
    dialog.dataset.mode = mode;
    dialog.dataset.present = String(!$('broadcast').hidden || new URLSearchParams(location.search).get('broadcast') === '1');
    $('demo-title').textContent = mode === 'stadium' ? 'Stadium' : 'Break it';
    $('demo-kicker').textContent = recorded ? 'Recorded replay' : 'Live · ' + (fixture === 'boltons' ? 'Boltons' : 'Race-scoring fixture');
    $('demo-replay').hidden = !recorded;
    stage.reset(mode);
    if (!dialog.open) dialog.showModal();
    try {
      if (recorded) await playback(run);
      else await live(run);
    } catch (err) {
      if (!run.signal.aborted) {
        if (run.handoff) stage.error();
        else $('demo-status').textContent = err.message;
      }
    } finally {
      stage.end(run);
      active = null;
    }
  }
  $('demo-close').addEventListener('click', () => dialog.close());
  dialog.addEventListener('close', () => { if (!last?.handoff) active?.abort(); });
  $('cancel-btn').addEventListener('click', () => { if (last?.handoff) active?.abort(); });
  $('demo-replay').addEventListener('click', () => {
    if (last?.recorded) open(last.mode, last.fixture, last.recorded);
  });
  const selected = new URLSearchParams(location.search).get('demo');
  if (aliases.has(selected)) open(selected === 'stadium' ? selected : 'breakit', selected === 'breakit' ? 'boltons' : 'toy', selected);
  fetch('/race-info').then(r => r.json()).then(flags => {
    for (const [ids, mode, fixture] of [
      [['breakit-live','broadcast-breakit'], 'breakit', 'toy'],
      [['boltons-breakit','broadcast-boltons-breakit'], 'breakit', 'boltons'],
      [['stadium-live','broadcast-stadium'], 'stadium', 'toy'],
    ]) {
      if (!flags.live_demos_enabled || (fixture === 'boltons' && !flags.boltons_breakit_enabled)) continue;
      ids.forEach(id => {
        $(id).hidden = false;
        $(id).addEventListener('click', () => open(mode, fixture));
      });
    }
  }).catch(() => {});
})();
