(() => {
  const $ = id => document.getElementById('broadcast-' + id);
  const panel = document.getElementById('broadcast');
  const stages = ['grid', 'race', 'slow', 'photo', 'proof'];
  const motion = matchMedia('(prefers-reduced-motion: reduce)');
  const params = new URLSearchParams(location.search);
  const positions = { queued: 0, running: 25, target: 47, suite: 75, green: 100 };
  let recording, frames, winner, auto, patch, cut, stage = 0, generation = 0, request, focus, loading;
  const add = (parent, tag, value, cls) => {
    const node = document.createElement(tag);
    node.textContent = value;
    if (cls) node.className = cls;
    parent.append(node);
    return node;
  };
  const RUN_LABEL = 'This run vs Auto alone';
  const markers = /^(FILE:|<<<<<<< SEARCH|=======|>>>>>>> REPLACE)/;
  function snippet(code) {
    return code.split('\n')
      .filter(line => line.trim() && !markers.test(line.trim()))
      .slice(-2)
      .join('\n');
  }
  let noteBase = '';
  function setText(node, text) {
    if (node.textContent !== text) node.textContent = text;
  }
  function setNote(text) {
    setText($('note'), text);
  }
  function board(t, instant = false) {
    const lanes = Array.from({ length: 9 }, () => ({ status: 'queued', progress: 0 }));
    const codes = Array(8).fill(null);
    let round = 0;
    for (const [ms, event] of frames) {
      if (ms > t) break;
      if (event.mode === 'race' && (event.type === 'lane' || event.type === 'lane_code') && typeof event.round === 'number' && event.round !== round) {
        round = event.round;
        codes.fill(null);
      }
      if (event.type === 'lane_code') {
        if (event.mode === 'race' && event.index < 8 && (event.round === undefined || event.round === round)) codes[event.index] = event.text;
        continue;
      }
      if (event.type !== 'lane') continue;
      const index = event.mode === 'auto' ? 8 : event.index;
      if (!lanes[index]) continue;
      lanes[index].status = event.status;
      lanes[index].progress = positions[event.status] ?? lanes[index].progress;
    }
    for (let i = 0; i < lanes.length; i++) {
      const row = $('tracks').children[i];
      const { status, progress } = lanes[i];
      row.dataset.status = status;
      row.style.setProperty('--progress', progress + '%');
      setText(row.querySelector('.broadcast-state'), ({
        queued: 'On grid', running: 'Generating', target: 'Target test',
        suite: 'Full suite', green: 'Verified', red: 'Failed', cancelled: 'Cancelled',
      })[status] || '');
    }
    const hasSnapshots = frames.some(([, e]) => e.type === 'lane_code' && e.mode === 'race');
    for (let i = 0; i < 8; i++) {
      const pre = $('tracks').children[i].querySelector('.broadcast-code');
      if (!pre) continue;
      const text = codes[i] ? snippet(codes[i]) : '';
      setText(pre, text || (hasSnapshots ? 'waiting for first token' : 'Code not recorded'));
    }
    const ready = frames.find(([ms, e]) => ms <= t && e.type === 'stage' && e.mode === 'race' && e.stage === 'ready');
    const seconds = instant || t >= cut ? winner.seconds : ready ? Math.min(winner.seconds, (t - ready[0]) / 1000) : 0;
    if (stage === 1) {
      const phase = lanes.slice(0, 8).some(l => l.status === 'suite') ? 'Candidates that pass the failing test run the full suite.'
        : lanes.slice(0, 8).some(l => l.status === 'target') ? 'Each candidate runs the failing test in a sealed sandbox.'
        : 'Eight candidates are written in parallel.';
      setNote(phase);
    }
    setText($('clock'), seconds.toFixed(3).padStart(6, '0'));
    setText(autoValue, autoSeconds(t, instant).toFixed(3).padStart(6, '0'));
  }
  function autoSeconds(t, instant) {
    const limit = typeof auto?.seconds === 'number' ? auto.seconds : (frames.filter(([, e]) => e.mode === 'auto').at(-1)?.[0] ?? 0) / 1000;
    if (instant) return limit;
    const ready = frames.find(([ms, e]) => ms <= t && e.type === 'stage' && e.mode === 'auto' && e.stage === 'ready');
    return ready ? Math.min(limit, (t - ready[0]) / 1000) : 0;
  }
  function camera() {
    const svg = $('scan');
    svg.replaceChildren();
    const horizon = Math.ceil(winner.seconds + Math.max(2, winner.seconds * .35));
    const x = t => 52 + Math.min(t, horizon) / horizon * 910;
    const y = row => 18 + 27 * row;
    const ink = (tag, attrs, value) => {
      const node = document.createElementNS('http://www.w3.org/2000/svg', tag);
      for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, v);
      if (value !== undefined) node.textContent = value;
      svg.append(node);
    };
    const line = (cls, x1, y1, x2, y2) => ink('line', { class: cls, x1, y1, x2, y2 });
    const lanes = Array.from({ length: 9 }, () => []);
    for (const [ms, e] of frames) {
      const row = e.mode === 'auto' ? 8 : e.index;
      if (e.type === 'lane' && lanes[row]) lanes[row].push([ms / 1000, e.status]);
    }
    for (let i = 0; i <= 3; i++) {
      const t = i * horizon / 3;
      line('broadcast-scan-base', x(t), 6, x(t), 244);
      ink('text', { x: x(t), y: 273, class: 'broadcast-axis', 'text-anchor': 'middle' }, Number(t.toFixed(1)) + 's');
    }
    lanes.forEach((points, row) => {
      const cy = y(row);
      line('broadcast-scan-base', x(0), cy, x(horizon), cy);
      ink('text', { x: 4, y: cy + 5, class: 'broadcast-axis' }, row === 8 ? 'Auto' : 'L' + (row + 1));
      points.forEach(([t, status], i) => {
        if (t > horizon) return;
        const next = points[i + 1];
        if (next && ['running', 'target', 'suite'].includes(status)) {
          const end = row === winner.winner && next[1] === 'green' ? winner.seconds : next[0];
          if (end > t) line('broadcast-scan-phase ' + (row === winner.winner ? 'broadcast-scan-winner' : row === 8 ? 'broadcast-scan-auto' : ''), x(t), cy, x(end), cy);
        }
        if (status === 'red' || status === 'cancelled') line('broadcast-scan-' + status, x(t), cy - 3, x(t), cy + 3);
      });
    });
    line('broadcast-cut', x(winner.seconds), 6, x(winner.seconds), 244);
    ink('circle', { cx: x(winner.seconds), cy: y(winner.winner), r: 6, class: 'broadcast-mark' });
    if (lanes[8].at(-1)?.[0] > horizon) ink('text', { x: 973, y: y(8) + 5, class: 'broadcast-axis' }, '→');
  }
  function proof() {
    const diff = $('diff'), stats = $('stats');
    diff.replaceChildren();
    stats.replaceChildren();
    let file;
    for (const row of patch.lines) {
      if (row.type === 'file' && row.text === file) continue;
      if (row.type === 'file') file = row.text;
      const sign = row.type === 'add' ? '+ ' : row.type === 'remove' ? '− ' : '';
      add(diff, 'div', sign + row.text, 'broadcast-diff-row').dataset.kind = row.type;
    }
    const speed = auto?.fixed && auto.seconds > winner.seconds ? (auto.seconds / winner.seconds).toFixed(2) + '× faster than Auto alone'
      : auto?.fixed && auto.seconds < winner.seconds ? 'Auto alone was ' + (winner.seconds / auto.seconds).toFixed(2) + '× faster'
      : auto?.fixed ? 'Tied with Auto alone'
      : typeof auto?.seconds === 'number' ? 'Auto · not verified · ' + auto.seconds.toFixed(3) + ' s'
      : 'Auto · not verified';
    for (const [label, value] of [
      [RUN_LABEL, speed], ['Tests passed', winner.passed_tests ?? patch.passed_tests ?? 'Not recorded'],
      ['Race cost · modeled', typeof winner.usd_total === 'number' ? '$' + winner.usd_total.toFixed(4) : 'Not recorded'],
      ['Model sent', winner.model_sent || 'Not recorded'],
    ]) {
      const tile = add(stats, 'div', '');
      add(tile, 'dt', label);
      add(tile, 'dd', value);
      if (label === RUN_LABEL) add(tile, 'p', 'Median across ten live races: 1.82×', 'broadcast-stat-context');
    }
  }
  function show(index) {
    stage = index;
    panel.dataset.stage = stages[index];
    $('tracks').hidden = index >= 3;
    $('scan').toggleAttribute('hidden', index !== 3);
    $('proof').hidden = index !== 4;
    $('prev').disabled = index === 0;
    $('next').disabled = index === 4;
    $('phase').textContent = ['On the grid', 'Race in progress', 'Instant replay · ¼ speed', 'Verified finish', 'Final results'][index];
    $('overline').textContent = ['Recorded race', 'Eight candidate fixes', 'Instant replay / 0.25×', 'Finish camera / elapsed time', 'Verification record'][index];
    $('title').textContent = ['pytest failed · ' + recording.test.split('::').at(-1), 'Race to green', 'PHOTO FINISH', 'L' + (winner.winner + 1) + ' wins in ' + winner.seconds.toFixed(3) + ' s', 'The winning fix'][index];
    const ready = frames.find(([, e]) => e.type === 'stage' && e.stage === 'ready' && e.mode === 'race')?.[1];
    const excerpt = recording.excerpt || ready?.excerpt;
    noteBase = [
      excerpt || 'No recorded exception.',
      '',
      'The first full-suite pass wins.',
      'The yellow line marks the winning time.',
      auto?.fixed ? 'Auto finished in ' + auto.seconds.toFixed(3) + ' s.' : 'Auto not verified.',
    ][index];
    setNote(noteBase);
    board(index === 0 ? 0 : index === 2 ? Math.max(0, cut - 800) : index >= 3 ? cut : 0, index >= 3);
    autoLabel.textContent = index === 3 ? 'Auto · compressed replay'
      : index === 4 && !auto?.fixed ? 'Auto · not verified' : 'Auto';
    if (index === 3) animateAutoClock(generation);
  }
  function animateAutoClock(token) {
    const from = autoSeconds(cut, false);
    const to = typeof auto?.seconds === 'number' ? auto.seconds : from;
    autoValue.textContent = from.toFixed(3).padStart(6, '0');
    if (motion.matches || from === to) {
      autoValue.textContent = to.toFixed(3).padStart(6, '0');
      return;
    }
    const origin = performance.now();
    function tick(now) {
      if (token !== generation) return;
      const p = Math.min(1, (now - origin) / 1300);
      autoValue.textContent = (from + (to - from) * p).toFixed(3).padStart(6, '0');
      if (p < 1) requestAnimationFrame(tick);
    }
    requestAnimationFrame(tick);
  }
  function animate(index, token) {
    show(index);
    if (index !== 1 && index !== 2) {
      if (index === 3) setTimeout(() => { if (token === generation) show(4); }, 4600);
      return;
    }
    const start = index === 2 ? Math.max(0, cut - 800) : 0;
    const speed = index === 2 ? .25 : 1;
    const origin = performance.now();
    function tick(now) {
      if (token !== generation) return;
      const t = Math.min(cut, start + (now - origin) * speed);
      board(t);
      if (t >= cut) animate(index === 1 && !motion.matches ? 2 : 3, token);
      else requestAnimationFrame(tick);
    }
    requestAnimationFrame(tick);
  }
  function step(delta) {
    if (!recording) return;
    generation++;
    const index = Math.max(0, Math.min(4, stage + delta));
    if (index === 1 || index === 2) {
      show(index);
      if (index === 1) board(Math.max(0, cut - 800));
    } else show(index);
  }
  async function enter() {
    if (!panel.hidden) return;
    focus = document.activeElement;
    panel.hidden = false;
    const app = document.querySelector('.timing-app');
    if (!app.contains(panel)) app.inert = true;
    $('title').textContent = 'Loading recorded race';
    panel.tabIndex = -1;
    panel.focus();
    const controller = request = new AbortController();
    try {
      const demo = params.get('demo');
      const name = demo === 'boltons' ? 'boltons' : demo === 'featured' ? 'featured' : demo === 'streaming' ? 'streaming' : 'judges';
      loading = true;
      const response = await fetch('/static/demo-' + name + '.json', { signal: controller.signal });
      if (!response.ok) throw new Error('Replay unavailable');
      const data = await response.json();
      const result = data.frames.find(([, e]) => e.type === 'result' && e.mode === 'race' && e.fixed);
      const diff = data.frames.find(([, e]) => e.type === 'patch' && e.mode === 'race');
      if (!result || !diff) throw new Error('Replay has no verified fix');
      if (request !== controller) return;
      recording = data; frames = data.frames; [cut, winner] = result; patch = diff[1];
      auto = frames.find(([, e]) => e.type === 'result' && e.mode === 'auto')?.[1];
      $('record').textContent = [data.label || name, data.recorded_on].filter(Boolean).join(' / ');
      $('test').textContent = data.test;
      camera();
      proof();
      show(0);
    } catch (error) {
      if (request === controller) $('title').textContent = 'Recorded race unavailable';
    } finally {
      if (request === controller) loading = false;
    }
  }
  function exit() {
    generation++;
    request?.abort();
    request = recording = null;
    panel.hidden = true;
    document.querySelector('.timing-app').inert = false;
    focus?.focus();
  }
  for (let i = 0; i < 9; i++) {
    const row = add($('tracks'), 'div', '', 'broadcast-lane');
    add(row, 'span', i === 8 ? 'Auto' : 'L' + (i + 1));
    const rail = add(row, 'div', '', 'broadcast-rail');
    add(rail, 'span', '', 'broadcast-streak');
    add(row, 'span', '', 'broadcast-state');
    if (i < 8) add(row, 'pre', '', 'broadcast-code');
  }
  const autoWrap = document.createElement('span');
  autoWrap.id = 'broadcast-auto-clock';
  const autoLabel = document.createElement('span');
  autoLabel.className = 'broadcast-clock-label';
  autoLabel.textContent = 'Auto';
  const autoValue = document.createElement('span');
  autoValue.className = 'broadcast-clock';
  autoValue.textContent = '00.000';
  autoWrap.append(autoLabel, autoValue);
  $('clock').after(autoWrap);
  const replay = () => {
    if (!recording || loading) return;
    const token = ++generation;
    show(0);
    setTimeout(() => { if (token === generation) animate(1, token); }, 1100);
  };
  $('toggle').onclick = enter;
  $('play').onclick = replay;
  $('prev').onclick = () => step(-1);
  $('next').onclick = () => step(1);
  $('close').onclick = exit;
  document.addEventListener('keydown', event => {
    if (event.altKey || event.ctrlKey || event.metaKey || event.shiftKey || event.repeat ||
        event.target.closest?.('input, textarea, select, [contenteditable], dialog')) return;
    if (event.key.toLowerCase() === 'b') { event.preventDefault(); panel.hidden ? enter() : exit(); }
    else if (panel.hidden) return;
    else if (event.key === 'Escape') exit();
    else if (event.code === 'Space') { event.preventDefault(); replay(); }
    else if (event.key === 'ArrowLeft' || event.key === 'ArrowRight') {
      event.preventDefault();
      step(event.key === 'ArrowLeft' ? -1 : 1);
    }
  });
  if (params.get('broadcast') === '1') enter();
})();
