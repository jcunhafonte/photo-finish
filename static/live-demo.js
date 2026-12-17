(() => {
  const $ = (id) => document.getElementById(id);
  const root = $('live-demo');
  if (!root) return;
  const clock = $('demo-clock'), kicker = $('demo-kicker'), title = $('demo-title');
  const status = $('demo-status'), grid = $('demo-grid');
  const closeBtn = $('demo-close'), replayBtn = $('demo-replay');
  const board = window.createLiveDemoBoard(grid);
  const meter = $('demo-meter'), meterText = $('demo-meter-text'), meterBar = $('demo-meter-bar');
  let ctrl = null, raf = 0, clockRaf = 0;
  const green = new Set(), red = new Set();
  let totalCount = 0, startTime = 0, runId = 0, frozen = false;

  const setStatus = (t) => { status.textContent = t; };
  const isBroadcast = () => new URLSearchParams(location.search).get('broadcast') === '1' || !$('broadcast').hidden;
  const stop = () => {
    if (ctrl) ctrl.abort();
    ctrl = null;
    if (raf) cancelAnimationFrame(raf);
    raf = 0;
    if (clockRaf) cancelAnimationFrame(clockRaf);
    clockRaf = 0;
  };

  const progressStatus = () => `${red.size} red · ${green.size} green`;

  const updateMeter = () => {
    const total = totalCount || 0;
    const done = green.size;
    const pct = total ? Math.round((done / total) * 100) : 0;
    if (meterText) meterText.textContent = `${done}/${total}`;
    if (meterBar) meterBar.style.width = pct + '%';
    if (meter) {
      meter.dataset.green = total > 0 && done >= total && red.size === 0 ? 'true' : 'false';
      const now = String(pct);
      if (meter.getAttribute('aria-valuenow') !== now) meter.setAttribute('aria-valuenow', now);
    }
  };

  const tickClock = () => {
    if (frozen) return;
    if (clock) clock.textContent = ((performance.now() - startTime) / 1000).toFixed(2) + 's';
    clockRaf = requestAnimationFrame(tickClock);
  };
  const startClock = () => {
    frozen = false;
    startTime = performance.now();
    if (clockRaf) cancelAnimationFrame(clockRaf);
    clockRaf = requestAnimationFrame(tickClock);
  };
  const freezeClock = (seconds) => {
    frozen = true;
    if (clockRaf) cancelAnimationFrame(clockRaf);
    clockRaf = 0;
    if (clock && seconds != null) clock.textContent = Number(seconds).toFixed(3) + 's';
  };

  const finish = (ev) => {
    const total = ev.count != null ? ev.count : totalCount;
    const done = ev.verified != null ? ev.verified : green.size;
    const secs = ev.seconds != null ? Number(ev.seconds).toFixed(3) + 's' : '';
    const usd = ev.usd_total != null ? `modeled cost $${Number(ev.usd_total).toFixed(3)}` : '';
    const laneFailed = ev.lane_failed != null ? ev.lane_failed
      : (ev.failed_lanes != null ? ev.failed_lanes : ev.lanes_failed);
    const failed = laneFailed != null
      ? `${laneFailed} lane${Number(laneFailed) === 1 ? '' : 's'} failed` : '';
    const prepared = ev.prepared != null ? `prepared ${ev.prepared}` : '';
    const complete = total > 0 && done >= total && red.size === 0;
    const mode = root.dataset.mode;
    if (complete && mode === 'stadium') {
      root.dataset.green = 'true';
      if (title) title.textContent = 'SUITE GREEN';
    } else if (complete && mode === 'breakit') {
      if (title) title.textContent = 'FIX VERIFIED';
    }
    const parts = [`${complete ? 'Verified' : 'Incomplete'} ${done}/${total}`];
    if (secs) parts.push(secs);
    if (usd) parts.push(usd);
    if (failed) parts.push(failed);
    if (prepared) parts.push(prepared);
    setStatus(parts.join(' · '));
  };

  const trackResult = (ev) => {
    if (ev.heat == null) return;
    if (ev.fixed) { red.delete(ev.heat); green.add(ev.heat); }
    else if (ev.sabotage || ev.red || ev.fixed === false) red.add(ev.heat);
  };

  const handle = (ev, myRun) => {
    if (myRun !== runId) return;
    if (!ev || !ev.type) return;
    if (ev.type === 'demo_start') {
      totalCount = ev.count || 0;
      green.clear();
      red.clear();
      updateMeter();
      setStatus(progressStatus());
    } else if (ev.type === 'result') {
      trackResult(ev);
      updateMeter();
      setStatus(progressStatus());
    } else if (ev.type === 'sabotage') {
      if (ev.heat != null) red.add(ev.heat);
      else red.add('r' + red.size);
      updateMeter();
      setStatus(progressStatus());
    } else if (ev.type === 'demo_end') {
      if (ev.count != null) totalCount = ev.count;
      updateMeter();
      freezeClock(ev.seconds);
      finish(ev);
    }
    if (board && board.render) board.render(ev);
  };

  const parseSSE = (chunk, onEvent) => {
    for (const line of chunk.split('\n')) {
      const s = line.trim();
      if (!s.startsWith('data:')) continue;
      const data = s.slice(5).trim();
      if (!data || data === '[DONE]') continue;
      try { onEvent(JSON.parse(data)); } catch (_) {}
    }
  };

  const playLive = async (mode, myRun) => {
    ctrl = new AbortController();
    const res = await fetch(`/live-demo?mode=${encodeURIComponent(mode)}`, {
      method: 'POST',
      headers: { 'X-Race-Request': '1' },
      signal: ctrl.signal
    });
    if (!res.ok || !res.body) throw new Error('live failed');
    const reader = res.body.getReader();
    const dec = new TextDecoder();
    let buf = '';
    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buf += dec.decode(value, { stream: true });
      const parts = buf.split('\n\n');
      buf = parts.pop();
      parts.forEach((p) => parseSSE(p, (ev) => handle(ev, myRun)));
    }
  };

  const playReplay = async (mode, myRun) => {
    ctrl = new AbortController();
    const res = await fetch(`/static/demo-${mode}.json`, { signal: ctrl.signal });
    if (!res.ok) throw new Error('replay failed');
    const data = await res.json();
    const recordedOn = data && (data.recorded_on || data.recorded_date);
    if (recordedOn && kicker && !kicker.textContent.includes(recordedOn)) {
      kicker.textContent = `${kicker.textContent} · ${recordedOn}`;
    }
    const frames = Array.isArray(data) ? data : (data && data.frames) || [];
    const start = performance.now();
    await new Promise((resolve) => {
      let i = 0;
      const tick = () => {
        if (myRun !== runId) return resolve();
        const now = performance.now() - start;
        while (i < frames.length && frames[i][0] <= now) handle(frames[i++][1], myRun);
        if (i >= frames.length) return resolve();
        raf = requestAnimationFrame(tick);
      };
      tick();
    });
  };

  const play = async (mode, recorded) => {
    stop();
    const myRun = ++runId;
    green.clear();
    red.clear();
    totalCount = 0;
    root.dataset.green = 'false';
    if (meter) meter.dataset.green = 'false';
    if (title) title.textContent = mode === 'stadium' ? 'Stadium' : 'Break it';
    updateMeter();
    setStatus(recorded ? 'Running…' : 'Checking the fixture…');
    if (board && board.reset) board.reset();
    startClock();
    try {
      if (recorded) await playReplay(mode, myRun);
      else await playLive(mode, myRun);
    } catch (e) {
      if (myRun !== runId) return;
      if (e.name !== 'AbortError') {
        freezeClock();
        setStatus('Error: ' + e.message);
      }
    }
  };

  const open = (mode, recorded) => {
    root.dataset.mode = mode;
    root.dataset.present = isBroadcast() ? 'true' : 'false';
    root.dataset.green = 'false';
    if (title) title.textContent = mode === 'stadium' ? 'Stadium' : 'Break it';
    if (kicker) kicker.textContent = recorded ? 'Recorded replay' : 'LIVE';
    if (replayBtn) replayBtn.hidden = !recorded;
    if (typeof root.showModal === 'function') {
      if (!root.open) root.showModal();
    } else {
      root.hidden = false;
    }
    play(mode, recorded);
  };

  closeBtn && closeBtn.addEventListener('click', () => {
    runId++;
    if (typeof root.close === 'function') root.close();
    else { stop(); root.hidden = true; }
  });
  root.addEventListener('close', () => { runId++; stop(); });
  replayBtn && replayBtn.addEventListener('click', () => play(root.dataset.mode || 'default', true));

  const buttons = {
    breakit: [$('breakit-live'), $('broadcast-breakit')],
    stadium: [$('stadium-live'), $('broadcast-stadium')]
  };

  const q = new URLSearchParams(location.search).get('demo');
  if (q === 'breakit' || q === 'stadium') open(q, true);

  fetch('/race-info').then((r) => r.json()).then((info) => {
    const enabled = !!info.live_demos_enabled;
    Object.entries(buttons).forEach(([mode, list]) => {
      list.forEach((btn) => {
        if (!btn) return;
        btn.hidden = !enabled;
        btn.addEventListener('click', () => open(mode, false));
      });
    });
  }).catch(() => {});
})();
