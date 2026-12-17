window.createDemoStage = function (dialog) {
  const $ = id => document.getElementById(id);
  const board = window.createLiveDemoBoard($('demo-grid'));
  const dots = Array.from($('demo-dots').children);
  const green = new Set(), red = new Set(), lanes = new Set();
  let race, raf, failed, duplicates, cancelled, peak, clockStart = 0;
  const seconds = n => Number(n).toFixed(3) + ' s';
  function reset(mode) {
    board.reset();
    green.clear(); red.clear(); lanes.clear();
    failed = 0; duplicates = 0; cancelled = 0; race = null; peak = 0;
    delete $('demo-grid').dataset.beat;
    delete dialog.dataset.phase;
    $('demo-moment').hidden = $('demo-summary').hidden = true;
    $('demo-dots').hidden = mode !== 'stadium';
    $('demo-clock').hidden = mode !== 'stadium';
    dots.forEach(dot => delete dot.dataset.state);
    $('demo-dots').setAttribute('aria-label', 'Suite status');
    $('demo-status').textContent = 'Checking the fixture…';
    if (mode === 'stadium') {
      clockStart = performance.now();
      function tick() {
        $('demo-clock').textContent = seconds((performance.now() - clockStart) / 1000);
        raf = requestAnimationFrame(tick);
      }
      tick();
    }
  }
  function tally() {
    $('demo-status').textContent = green.size + '/' + dots.length + ' verified · ' + red.size + ' red';
    $('demo-dots').setAttribute('aria-label', $('demo-status').textContent);
  }
  async function render(event, run) {
    run.signal.throwIfAborted();
    if (run.mode === 'breakit') {
      if (event.type === 'sabotage') {
        board.render(event);
        $('demo-status').textContent = '';
        await run.wait(1150);
        $('demo-grid').dataset.beat = 'gun';
        await run.wait(750);
        if (!$('broadcast').hidden) $('broadcast-close').click();
        run.handoff = true;
        dialog.close();
        race = window.createBreakItRace();
        race.start(event, Boolean(run.recorded), run.date);
      } else if (event.type === 'demo_end' && !race) {
        $('demo-status').textContent = 'No curated mutation reproduced a failing test.';
      } else if (event.type !== 'demo_end' && race) race.accept(event);
      return;
    }
    board.render(event);
    if (event.type === 'sabotage') {
      dots[event.heat].dataset.state = 'red';
      red.add(event.heat); tally();
    } else if (event.type === 'result' && event.fixed) {
      dots[event.heat].dataset.state = 'green';
      red.delete(event.heat); green.add(event.heat); tally();
    } else if (event.type === 'lane') {
      const key = event.heat + '/' + event.index;
      if (event.status === 'running') {
        lanes.add(key);
        if (lanes.size > peak) peak = lanes.size;
      } else if (event.status === 'red' || event.status === 'green' || event.status === 'cancelled') {
        lanes.delete(key);
      }
      if (event.status === 'red' && event.diagnostic === 'Candidate duplicated an earlier patch') duplicates++;
      else if (event.status === 'red') failed++;
      else if (event.status === 'cancelled') cancelled++;
    } else if (event.type === 'demo_end') {
      cancelAnimationFrame(raf);
      const time = seconds(event.seconds);
      $('demo-clock').textContent = time;
      if (event.verified === event.count) {
        $('demo-title').textContent = 'Suite green';
        if (!window.matchMedia('(prefers-reduced-motion: reduce)').matches) {
          $('demo-moment-time').textContent = time;
          $('demo-moment').hidden = false;
          try { await run.wait(1800); } finally { $('demo-moment').hidden = true; }
        }
      }
      const stat = (value, label) => {
        const el = document.createElement('div');
        el.className = 'demo-stat';
        const strong = document.createElement('strong');
        strong.textContent = value;
        const span = document.createElement('span');
        span.textContent = label;
        el.append(strong, span);
        return el;
      };
      $('demo-summary-body').replaceChildren(
        stat(event.verified + '/' + event.count, 'Heats verified'),
        stat(event.seconds.toFixed(1) + ' s', 'Total time'),
        stat(String(peak), 'Lanes in parallel'),
        stat('$' + event.usd_total.toFixed(3), 'Modeled cost')
      );
      const detail = $('demo-summary-detail');
      if (detail) detail.textContent = time + ' · $' + event.usd_total.toFixed(6) + ' modeled · ' +
        failed + ' failed lanes · ' + (duplicates ? duplicates + ' same-fix lanes · ' : '') + cancelled + ' cancelled lanes';
      $('demo-summary').hidden = false;
      dialog.dataset.phase = 'summary';
    }
  }
  function end(run) {
    cancelAnimationFrame(raf);
    race?.end(run.signal.aborted);
  }
  // A replay can fast-forward idle setup time. Move the clock forward by the
  // skipped time so it still shows the recorded elapsed time.
  function skip(ms) {
    clockStart -= ms;
    $('demo-status').textContent = 'Setup · ' + (ms / 1000).toFixed(1) + ' s fast-forwarded';
  }
  return {reset, render, end, skip, error: () => race?.accept({type:'error',mode:'race',message:'Live run ended early'})};
};
