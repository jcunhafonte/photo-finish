window.createDemoStage = function (dialog) {
  const $ = id => document.getElementById(id);
  const board = window.createLiveDemoBoard($('demo-grid'));
  const dots = Array.from($('demo-dots').children);
  const green = new Set(), red = new Set();
  let race, raf, failed, cancelled;
  const seconds = n => Number(n).toFixed(3) + ' s';
  function reset(mode) {
    board.reset();
    green.clear(); red.clear();
    failed = 0; cancelled = 0; race = null;
    $('demo-moment').hidden = $('demo-summary').hidden = true;
    $('demo-dots').hidden = mode !== 'stadium';
    $('demo-clock').hidden = mode !== 'stadium';
    dots.forEach(dot => delete dot.dataset.state);
    $('demo-dots').setAttribute('aria-label', 'Suite status');
    $('demo-status').textContent = 'Checking the fixture…';
    if (mode === 'stadium') {
      const start = performance.now();
      function tick() {
        $('demo-clock').textContent = seconds((performance.now() - start) / 1000);
        raf = requestAnimationFrame(tick);
      }
      tick();
    }
  }
  function tally() {
    $('demo-status').textContent = red.size + ' red · ' + green.size + ' green';
    $('demo-dots').setAttribute('aria-label', $('demo-status').textContent);
  }
  async function render(event, run) {
    run.signal.throwIfAborted();
    if (run.mode === 'breakit') {
      if (event.type === 'sabotage') {
        board.render(event);
        $('demo-status').textContent = '';
        await run.wait(1700);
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
    } else if (event.type === 'lane' && event.status === 'red') {
      failed++;
    } else if (event.type === 'lane' && event.status === 'cancelled') {
      cancelled++;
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
      $('demo-summary-body').textContent = event.verified + '/' + event.count + ' heats verified · ' + time +
        ' · $' + event.usd_total.toFixed(6) + ' modeled · ' + failed + ' failed lanes · ' + cancelled + ' cancelled lanes';
      $('demo-summary').hidden = false;
    }
  }
  function end(run) {
    cancelAnimationFrame(raf);
    race?.end(run.signal.aborted);
  }
  return {reset, render, end, error: () => race?.accept({type:'error',mode:'race',message:'Live run ended early'})};
};
