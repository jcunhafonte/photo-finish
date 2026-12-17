(() => {
  const $ = id => document.getElementById(id);
  const clock = $('race-clock-digits').firstChild, autoClock = $('auto-clock-digits').firstChild, board = document.querySelector('.race-board');
  const card = $('proof-card'), speed = $('speedup'), ghost = $('ghost-runner').parentElement;
  const ghostTime = document.querySelector('.ghost-time'), sound = $('sound-btn');
  const summary = $('proof-summary');
  const reduced = matchMedia('(prefers-reduced-motion: reduce)');
  const position = { queued: 0, running: 25, target: 47, suite: 75, green: 100 };
  let test = 'Configured pytest test', raf, begun, autoBegun, result, autoResult, count, audio, replay, patchSeen = false, finished = false;
  const attempts = new Map();
  const time = s => s.toFixed(3).padStart(6, '0');
  const text = (id, value) => { $(id).textContent = value; };
  function tick(now) {
    if (begun !== undefined) clock.nodeValue = time((now - begun) / 1000);
    if (autoBegun !== undefined) {
      const elapsed = time((now - autoBegun) / 1000);
      ghostTime.textContent = elapsed + ' s';
      autoClock.nodeValue = elapsed;
    }
    raf = begun !== undefined || autoBegun !== undefined ? requestAnimationFrame(tick) : undefined;
  }
  function startTicker() {
    if (raf === undefined && !reduced.matches) raf = requestAnimationFrame(tick);
  }
  function chirp() {
    if (audio?.state !== 'running' || sound.getAttribute('aria-pressed') !== 'true') return;
    const tone = audio.createOscillator(), gain = audio.createGain(), now = audio.currentTime;
    tone.type = 'triangle'; tone.frequency.setValueAtTime(780, now);
    tone.frequency.exponentialRampToValueAtTime(160, now + .07);
    gain.gain.setValueAtTime(.07, now); gain.gain.exponentialRampToValueAtTime(.0001, now + .08);
    tone.connect(gain).connect(audio.destination);
    tone.start(now); tone.stop(now + .08);
  }
  sound.addEventListener('click', async () => {
    const on = sound.getAttribute('aria-pressed') === 'false';
    if (on) {
      try { audio ??= new AudioContext(); await audio.resume(); }
      catch { sound.title = 'Sound unavailable'; sound.setAttribute('aria-label', 'Sound unavailable'); sound.disabled = true; return; }
    }
    sound.setAttribute('aria-pressed', String(on));
    sound.title = on ? 'Sound on' : 'Sound off';
  });
  const forward = (intro, target) => intro?.addEventListener('click', () => {
    if (intro.disabled || target.disabled) return;
    target.click();
  });
  forward($('intro-replay'), $('replay-btn'));
  forward($('intro-start'), $('start-btn'));
  fetch('/race-info').then(r => r.ok ? r.json() : null).then(info => {
    if (info?.test) test = info.test;
  }).catch(() => {});
  function syncAutoRow() {
    if (result?.fixed && !autoResult && !finished) {
      text('auto-status', 'Auto still running');
      ghostTime.hidden = true;
      return;
    }
    ghostTime.hidden = false;
    if (finished && !autoResult) text('auto-status', 'Auto comparison unavailable');
  }
  function reset(detail, restore = false) {
    if (!restore) {
      const active = document.activeElement;
      if (active?.id === 'intro-replay' || active?.id === 'intro-start') {
        const cancel = $('cancel-btn');
        if (cancel && !cancel.disabled) cancel.focus();
      }
    }
    cancelAnimationFrame(raf);
    raf = begun = autoBegun = result = autoResult = count = undefined;
    replay = detail.replay === true;
    clock.nodeValue = '00.000';
    autoClock.nodeValue = '00.000';
    ghostTime.textContent = '00.000 s';
    document.querySelectorAll('.lane[data-focus], .lane[data-winner]').forEach(lane => { delete lane.dataset.focus; delete lane.dataset.winner; });
    text('test-name', String(detail.test || test).replace(/(::|\/)/g, '$1\u200b'));
    text('trace-excerpt', 'Waiting for reproduction');
    text('proof-eyebrow', replay ? 'RECORDED REPLAY / ' + (detail.recordingLabel || 'BOLTONS') + (detail.recordedOn ? ' / ' + detail.recordedOn : '') : 'LIVE / FINISH CAMERA');
    text('proof-title', 'Live activity');
    attempts.clear();
    patchSeen = false;
    finished = false;
    summary.hidden = true;
    delete board.dataset.verified;
    delete card.dataset.verified;
    delete card.dataset.exposure;
    card.dataset.mode = 'live';
    delete ghost.dataset.status;
    delete board.dataset.red;
    ghost.style.setProperty('--position', '0%');
    speed.hidden = true;
    syncAutoRow();
  }
  function comparisonText() {
    const a = typeof result?.seconds === 'number' ? time(result.seconds) + ' s' : '—';
    if (!autoResult) return a + ' race / ' + (finished ? 'Auto comparison unavailable' : 'Auto running');
    if (!autoResult.fixed) return a + ' race / Auto did not verify';
    const b = typeof autoResult.seconds === 'number' ? time(autoResult.seconds) + ' s' : '—';
    return a + ' race / ' + b + ' Auto';
  }
  function photo() {
    if (!result?.fixed) return;
    text('proof-title', Number.isInteger(result.winner) ? 'L' + (result.winner + 1) + ' takes the frame' : 'Verified fix');
    summary.hidden = !patchSeen;
    if (!patchSeen) return;
    text('proof-tests', Number.isInteger(count) ? String(count) : 'Not recorded');
    text('proof-guard', 'Passed · no test edits · applies cleanly');
    const red = [...attempts.values()].filter(s => s === 'red').length;
    const same = [...attempts.values()].filter(s => s === 'duplicate').length;
    text('proof-attempts', attempts.size ? 'Round ' + (Number.isInteger(result.winning_round) ? result.winning_round : '—') + ' · ' + attempts.size + ' tried · ' + red + ' failed' + (same ? ' · ' + same + ' same fix' : '') : 'Not recorded');
    text('proof-cost', typeof result.usd_total === 'number' ? '$' + result.usd_total.toFixed(4) : 'Not recorded');
    text('proof-model', result.model_sent || 'Not recorded');
    text('proof-comparison', comparisonText());
  }
  function frame(event, detail, restore = false) {
    if (event.mode === 'race' && event.type === 'stage' && event.stage === 'ready') {
      board.dataset.red = 'true';
      card.dataset.mode = 'live';
      text('proof-title', 'Live activity');
      text('trace-excerpt', event.excerpt || detail.excerpt || (replay ? 'Exception not recorded.' : 'The configured pytest test failed during reproduction.'));
      if (!restore && begun === undefined) {
        begun = performance.now();
        startTicker();
      }
    }
    if (event.mode === 'race' && event.type === 'lane') {
      // A duplicate agreed with an earlier lane; count it apart from real failures.
      const status = event.status === 'red' && event.diagnostic === 'Candidate duplicated an earlier patch' ? 'duplicate' : event.status;
      if (event.status !== 'queued' && event.round !== undefined && event.index !== undefined) attempts.set(event.round + ':' + event.index, status);
      if (result) photo();
    }
    if (event.mode === 'race' && event.type === 'patch') { count ??= event.passed_tests; patchSeen = true; photo(); }
    if (event.mode === 'race' && event.type === 'result') {
      result = event; count ??= event.passed_tests;
      if (typeof event.seconds === 'number') clock.nodeValue = time(event.seconds);
      begun = undefined;
      if (event.fixed) {
        card.dataset.mode = 'photo';
        board.dataset.verified = card.dataset.verified = 'true';
        if (Number.isInteger(event.winner)) {
          const lane = document.querySelector('.lane[data-index="' + event.winner + '"]');
          if (lane) {
            lane.dataset.winner = 'true';
            if (!restore) lane.dataset.focus = 'true';
          }
        }
        if (!restore) {
          if (!reduced.matches) card.dataset.exposure = 'true';
          chirp();
          if (!autoResult) text('stage-badge', 'Verified');
        }
        photo();
      }
    }
    if (event.mode === 'auto' && event.type === 'lane') {
      ghost.dataset.status = event.status;
      if (Object.hasOwn(position, event.status)) ghost.style.setProperty('--position', position[event.status] + '%');
      if (!restore && autoBegun === undefined && !autoResult) {
        autoBegun = performance.now();
        startTicker();
      }
    }
    if (event.mode === 'auto' && event.type === 'result') {
      autoResult = event;
      ghost.dataset.status = event.fixed ? 'green' : 'red';
      if (event.fixed) ghost.style.setProperty('--position', '100%');
      if (typeof event.seconds === 'number') {
        ghostTime.textContent = time(event.seconds) + ' s';
        autoClock.nodeValue = time(event.seconds);
      }
      autoBegun = undefined;
      if (result?.fixed) photo();
    }
    if (result && autoResult) {
      speed.hidden = false;
      const a = result.seconds, b = autoResult.seconds;
      speed.textContent = result.fixed && autoResult.fixed && a > 0 && b > 0
        ? (a === b ? 'Tied with Auto alone' : a < b ? (b / a).toFixed(2) + '× faster than Auto alone' : 'Auto alone was ' + (a / b).toFixed(2) + '× faster')
        : result.fixed ? 'Auto alone did not verify' : autoResult.fixed ? 'Only Auto alone verified' : 'Neither run verified';
    }
    syncAutoRow();
  }
  let detail = {};
  document.addEventListener('photo-finish:start', e => { detail = e.detail; reset(detail); });
  document.addEventListener('photo-finish:event', e => frame(e.detail, detail));
  document.addEventListener('photo-finish:end', e => {
    cancelAnimationFrame(raf);
    raf = begun = autoBegun = undefined;
    finished = true;
    if (!result?.fixed) {
      card.dataset.mode = 'result';
      text('proof-title', String(e.detail?.status).toLowerCase() === 'cancelled' ? 'Run cancelled' : 'No verified fix');
    }
    photo();
    syncAutoRow();
  });
  document.addEventListener('photo-finish:restore', e => {
    detail = e.detail;
    reset(detail, true);
    detail.events.forEach(event => frame(event, detail, true));
    finished = true;
    if (!result?.fixed) {
      card.dataset.mode = 'result';
      text('proof-title', String(detail.status ?? result?.status).toLowerCase() === 'cancelled' ? 'Run cancelled' : 'No verified fix');
    }
    photo();
    syncAutoRow();
  });
})();
