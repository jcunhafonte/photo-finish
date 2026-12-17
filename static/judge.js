(() => {
  const RANK = { reproduce: 0, generating: 1, target: 2, suite: 3, winner: 4 };
  const CAPTION = {
    reproduce: 'Reproducing the failing test.',
    generating: 'Eight candidates are written in parallel.',
    target: 'Each candidate runs the failing test in an isolated sandbox.',
    suite: 'Candidates that pass the target test run the full suite.',
    winner: 'The first full-suite pass wins; the remaining lanes stop.'
  };
  const DEBOUNCE_MS = 400;

  const refs = {};
  const $ = (id) => {
    if (!(id in refs)) refs[id] = document.getElementById(id);
    return refs[id];
  };
  const isRace = (d) => String(d.mode).toLowerCase() === 'race';

  let rank = -1;
  let laneBuffer = [];
  let laneTimer = null;

  const setCaption = (text) => {
    const el = $('judge-caption');
    if (el) el.textContent = text;
  };

  const advance = (stage) => {
    if (RANK[stage] === undefined || RANK[stage] <= rank) return;
    rank = RANK[stage];
    setCaption(CAPTION[stage]);
  };

  const reset = () => {
    rank = -1;
    setCaption('');
    const lane = $('lane-announcement');
    if (lane) lane.textContent = '';
    const winner = $('winner-announcement');
    if (winner) winner.textContent = '';
    laneBuffer = [];
    if (laneTimer !== null) {
      clearTimeout(laneTimer);
      laneTimer = null;
    }
  };

  const flushLanes = () => {
    laneTimer = null;
    if (!laneBuffer.length) return;
    const el = $('lane-announcement');
    const text = laneBuffer.join(' ');
    laneBuffer = [];
    if (el) el.textContent = text;
  };

  const queueLane = (text) => {
    laneBuffer.push(text);
    if (laneTimer === null) laneTimer = setTimeout(flushLanes, DEBOUNCE_MS);
  };

  const announceWinner = (index, seconds) => {
    const el = $('winner-announcement');
    if (!el) return;
    const lane = Number.isFinite(index) ? `lane ${index + 1}` : 'lane';
    const time = Number.isFinite(seconds) ? ` in ${seconds.toFixed(3)}s` : '';
    el.textContent = `Winner ${lane}${time}.`;
  };

  const announceNoWinner = () => {
    const el = $('winner-announcement');
    if (el) el.textContent = 'No candidate passed the full suite.';
  };

  const handleStart = () => {
    reset();
  };

  const handleEvent = (d) => {
    if (!isRace(d)) return;

    if (d.type === 'stage') {
      if (d.stage === 'reproduce') advance('reproduce');
      else if (d.stage === 'ready') advance('generating');
      return;
    }

    if (d.type === 'lane') {
      if (d.status === 'target') advance('target');
      else if (d.status === 'suite') advance('suite');
      else if (d.status === 'red') queueLane(`Lane ${d.index + 1} did not verify.`);
      else if (d.status === 'cancelled') queueLane(`Lane ${d.index + 1} cancelled.`);
      return;
    }

    if (d.type === 'result') {
      advance('winner');
      if (d.fixed) announceWinner(d.winner, d.seconds);
      else announceNoWinner();
    }
  };

  const syncToggle = () => {
    const toggle = $('judge-toggle');
    const caption = $('judge-caption');
    if (!toggle || !caption) return;
    const on = toggle.getAttribute('aria-pressed') === 'true';
    caption.hidden = !on;
  };

  const initToggle = () => {
    const toggle = $('judge-toggle');
    if (!toggle) return;
    toggle.setAttribute('aria-pressed', 'false');
    toggle.addEventListener('click', () => {
      const on = toggle.getAttribute('aria-pressed') === 'true';
      toggle.setAttribute('aria-pressed', on ? 'false' : 'true');
      syncToggle();
    });
    syncToggle();
  };

  document.addEventListener('photo-finish:start', () => handleStart());
  document.addEventListener('photo-finish:event', (e) => handleEvent(e.detail || {}));

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', initToggle);
  } else {
    initToggle();
  }
})();
