(() => {
  const figure = document.getElementById('slit-scan');
  const svg = document.getElementById('scan-image');
  const caption = document.getElementById('scan-caption');
  const ns = 'http://www.w3.org/2000/svg';
  const left = 40, right = 376, autoRow = 8;
  const phases = ['running', 'target', 'suite'];
  let rows, win, auto, elapsed, anchor, timer, finished;
  function drawPhotoFinishScan(svg, { rows, win, horizon, current, autoActive, continuation }) {
    const ns = 'http://www.w3.org/2000/svg';
    const left = 40, right = 376;
    const hasAuto = rows.length > 8;
    const autoRow = hasAuto ? 8 : -1;
    const bottom = hasAuto ? 120 : 106;
    const axisY = hasAuto ? 140 : 128;
    const x = t => left + (right - left) * Math.min(t, horizon) / horizon;
    const y = r => 16 + r * 12;
    const out = document.createDocumentFragment();
    function ink(tag, attrs, value) {
      const node = document.createElementNS(ns, tag);
      for (const [key, val] of Object.entries(attrs)) node.setAttribute(key, val);
      if (value !== undefined) node.textContent = value;
      out.append(node);
    }
    function line(cls, x1, y1, x2, y2) { ink('line', { class: cls, x1, y1, x2, y2 }); }
    for (const t of [0, horizon / 3, horizon * 2 / 3, horizon]) {
      line('scan-grid', x(t), 8, x(t), bottom);
      ink('text', { x: x(t), y: axisY, class: 'scan-time-svg', 'text-anchor': 'middle' }, Number(t.toFixed(1)) + 's');
    }
    rows.forEach((points, row) => {
      const cy = y(row);
      const winner = row === win.winner;
      line('scan-baseline', left, cy, right, cy);
      ink('text', { x: 2, y: cy + 4, class: 'scan-label-svg' }, row === autoRow ? 'Auto' : 'L' + (row + 1));
      points.forEach(({ t, status }, i) => {
        if (t > horizon) return;
        if (phases.includes(status)) {
          const next = points[i + 1];
          const end = winner && next?.status === 'green' ? win.seconds : next?.t ?? (row === autoRow && autoActive ? current : t);
          if (end > t) line('scan-streak scan-' + status + (winner ? ' scan-winner' : row === autoRow ? ' scan-auto' : ''), x(t), cy, x(end), cy);
        } else if (status === 'red') {
          line('scan-red', x(t), cy - 2, x(t), cy + 2);
        } else if (status === 'cancelled') {
          line('scan-cancelled', x(t) - 2, cy, x(t) + 2, cy);
        } else if (row === autoRow) {
          ink('circle', { cx: x(t), cy, r: 2, class: 'scan-auto-green' });
        }
      });
    });
    line('scan-cut', x(win.seconds), 6, x(win.seconds), bottom);
    ink('circle', { cx: x(win.seconds), cy: y(win.winner), r: 3, class: 'scan-winner' });
    if (continuation) ink('text', { x: right + 4, y: y(autoRow) + 4, class: 'scan-time-svg' }, '→');
    svg.dataset.winSeconds = win.seconds;
    svg.replaceChildren(out);
  }
  window.drawPhotoFinishScan = drawPhotoFinishScan;
  function reset() {
    clearTimeout(timer);
    rows = Array.from({ length: 9 }, () => []);
    win = auto = undefined;
    elapsed = 0;
    anchor = performance.now();
    finished = false;
    figure.hidden = true;
    svg.replaceChildren();
    delete svg.dataset.winSeconds;
  }
  function ingest(event) {
    const t = event.timeline_seconds;
    if (!Number.isFinite(t) || t < 0) return;
    if (t >= elapsed) { elapsed = t; anchor = performance.now(); }
    if (event.type === 'result') {
      if (event.mode === 'race' && event.fixed && event.seconds > 0 && Number.isFinite(event.seconds)) win = event;
      if (event.mode === 'auto') auto = event;
    }
    if (event.type !== 'lane') return;
    const row = event.mode === 'auto' ? autoRow : event.mode === 'race' ? event.index : -1;
    if (!Number.isInteger(row) || row < 0 || row > autoRow || event.mode === 'race' && row === autoRow) return;
    if (phases.includes(event.status) || ['red', 'green', 'cancelled'].includes(event.status)) {
      rows[row].push({ t, status: event.status });
    }
  }
  function render() {
    clearTimeout(timer);
    if (!win) return;
    const horizon = Math.ceil(win.seconds + Math.max(2, win.seconds * .35));
    const current = finished ? elapsed : elapsed + (performance.now() - anchor) / 1000;
    const lastAuto = rows[autoRow].at(-1);
    const autoActive = !auto && !finished;
    const continuation = (lastAuto?.t ?? 0) > horizon || autoActive && current > horizon;
    const timing = auto?.fixed ? 'Auto ' + auto.seconds.toFixed(3) + ' s' : auto ? 'Auto did not verify' : autoActive ? 'Auto running' : 'Auto incomplete';
    caption.textContent = '0–' + horizon + ' s  /  ' + timing + (continuation ? ' →' : '');
    svg.setAttribute('aria-label', 'Time streaks for lanes L1 through L8 and Auto. Race verified at ' + win.seconds.toFixed(3) + ' seconds. ' + caption.textContent);
    window.drawPhotoFinishScan(svg, { rows, win, horizon, current, autoActive, continuation });
    figure.hidden = false;
    if (autoActive && current <= horizon && !matchMedia('(prefers-reduced-motion: reduce)').matches) timer = setTimeout(render, 100);
  }
  document.addEventListener('photo-finish:start', reset);
  document.addEventListener('photo-finish:event', ({ detail }) => { ingest(detail); if (win) render(); });
  document.addEventListener('photo-finish:end', () => { finished = true; if (win) render(); });
  document.addEventListener('photo-finish:restore', ({ detail }) => {
    reset();
    detail.events.forEach(ingest);
    finished = true;
    if (win) render();
  });
  reset();
})();
