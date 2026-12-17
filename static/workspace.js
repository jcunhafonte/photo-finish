(() => {
  'use strict';
  const $ = id => document.getElementById(id);
  const stages = ['Reproduce', 'Generate', 'Verify', 'Finish'], runs = [];
  let number = 1, selected = null, live = false, filterLane = 'all', toastTimer;
  const scalar = v => (typeof v === 'string' || typeof v === 'number' || typeof v === 'boolean') ? String(v) : '';
  const named = v => v && typeof v === 'object' ? scalar(v.lane ?? v.name ?? v.id) : scalar(v);
  const summary = v => scalar(v) || (v && typeof v === 'object' ? scalar(v.summary ?? v.status ?? v.message) : '');
  const make = (tag, value, className) => { const n = document.createElement(tag); n.textContent = value; if (className) n.className = className; return n; };
  const data = event => {
    let v = event && event.data !== undefined ? event.data : event;
    if (typeof v === 'string') { try { v = JSON.parse(v); } catch { return { value: v }; } }
    return v && typeof v === 'object' ? v : { value: v };
  };
  const type = event => { const d = data(event), e = event || {}; return scalar(d.type || d.event || e.event || (e.type !== 'message' && e.type) || e.name).toLowerCase(); };
  const costOf = run => run.cost ?? (run.result && (run.result.cost ?? run.result.total_cost));
  function history() {
    const root = $('run-history'); if (!root) return; root.textContent = '';
    const empty = $('history-empty'); if (empty) empty.hidden = runs.length > 0;
    runs.forEach(run => {
      const item = make('li', '', 'history-item');
      const button = make('button', '', 'history-row'), dot = make('span', '●', 'status-dot');
      const result = run.result || {}, cost = result.usd_total ?? costOf(run);
      const price = cost == null ? '' : ` · ${typeof cost === 'number' ? `$${cost.toFixed(4)}` : scalar(cost)}`;
      const seconds = result.seconds == null ? '' : ` · ${Number(result.seconds).toFixed(2)}s`;
      button.type = 'button'; button.disabled = live && run !== runs[0]; button.setAttribute('aria-current', String(run === selected));
      dot.setAttribute('aria-hidden', 'true'); dot.dataset.state = scalar(run.status).toLowerCase();
      button.append(dot, make('span', `Run ${run.number} · ${run.status}${seconds}${price}`));
      button.addEventListener('click', () => openRun(run)); item.append(button); root.append(item);
    });
  }
  function timeline(run) {
    const root = $('run-timeline'); if (!root) return; root.textContent = '';
    let stage = run ? 0 : -1, round = '', winner = '', fixed = false;
    (run ? run.events : []).forEach(event => {
      const d = data(event), race = d.race || {}, kind = type(event);
      if (d.mode !== 'race') return;
      const value = scalar(d.stage ?? race.stage ?? d.status ?? kind).toLowerCase();
      let index = -1;
      if (value.includes('reproduce')) index = 0;
      else if (value.includes('ready') || value.includes('running')) index = 1;
      else if (value.includes('target') || value.includes('suite')) index = 2;
      else if (value.includes('result') && (d.fixed === true || race.fixed === true)) index = 3;
      if (index > stage) stage = index;
      if (d.round != null) round = scalar(d.round);
      if (d.winner != null) winner = scalar(d.winner + 1);
    });
    const result = run && run.result, status = run ? run.status.toLowerCase() : '';
    if (result && result.winning_round != null) round = scalar(result.winning_round);
    if (result && result.fixed === true) { fixed = true; stage = 3; }
    const failed = /error|fail/.test(status), cancelled = /cancel/.test(status);
    const complete = !!run && !cancelled && (run.result != null || (status && status !== 'running'));
    stages.forEach((name, index) => {
      let state;
      if (failed) state = index < stage ? 'done' : index === Math.max(0, stage) ? 'error' : 'pending';
      else if (cancelled) state = index < stage ? 'done' : 'pending';
      else state = complete || index < stage ? 'done' : index === stage ? 'active' : 'pending';
      const item = make('li', `${index + 1}. ${name}`, 'timeline-row'); item.dataset.state = run ? state : 'pending';
      if (index === 3 && round) item.textContent += ` · Round ${round}`; if (index === 3 && winner) item.textContent += ` · Winner ${winner}`;
      root.append(item);
    });
    root.dataset.round = round; root.dataset.winner = winner;
    const hero = $('hero') || document.querySelector('.hero');
    if (hero) { if (fixed) hero.dataset.win = 'true'; else hero.removeAttribute('data-win'); }
  }
  function activityRows(run) {
    const rows = [];
    (run ? run.events : []).forEach(event => {
      const d = data(event), kind = scalar(d.kind ?? type(event)).toLowerCase();
      if (d.mode !== 'race') return;
      const lane = d.index != null ? `Lane ${scalar(d.index + 1)}` : named(d.lane ?? d.laneId ?? (d.race && d.race.lane));
      const parts = [];
      if (d.round != null) parts.push(`Round ${d.round}`);
      if (d.status != null) parts.push(scalar(d.status));
      if (d.seconds != null) parts.push(`${Number(d.seconds).toFixed(2)}s`);
      if (d.diagnostic != null) parts.push(scalar(d.diagnostic));
      const text = parts.join(' · ');
      if (lane && text) rows.push({ lane, text, final: kind.includes('result') });
      else if (!lane && kind.includes('result') && text) rows.push({ lane: 'Race', text, final: false });
    });
    return rows;
  }
  function activity(run) {
    const rows = activityRows(run), lanes = [...new Set(rows.map(row => row.lane))], select = $('lane-filter');
    if (select && select.tagName === 'SELECT') {
      select.textContent = '';
      ['all', ...lanes].forEach(lane => { const o = make('option', lane === 'all' ? 'All lanes' : lane); o.value = lane; select.append(o); });
      if (filterLane !== 'all' && !lanes.includes(filterLane)) filterLane = 'all';
      select.value = filterLane;
    }
    const root = $('lane-activity'); if (!root) return; root.textContent = '';
    const visible = rows.filter(row => filterLane === 'all' || row.lane === filterLane);
    visible.forEach(row => {
      const item = make('div', `${row.lane} · ${row.final ? 'Final result: ' : ''}${row.text}`);
      item.dataset.lane = row.lane; item.dataset.kind = row.final ? 'result' : 'diagnostic'; root.append(item);
    });
    if (!visible.length) root.textContent = 'No lane activity.';
  }
  function render() {
    const run = selected; history(); timeline(run); activity(run);
    const status = $('run-status'), result = $('run-result');
    if (status) status.textContent = run ? run.status : 'idle';
    if (result) result.textContent = run && run.result != null ? summary(run.result) || JSON.stringify(run.result) : '';
    document.querySelectorAll('#patch-output, #patch-content, #patch-diff, #apply-patch-content').forEach(node => { node.textContent = run && run.patch != null ? run.patch : ''; });
    ['copy-patch', 'apply-patch', 'apply-copy'].forEach(id => { const b = $(id); if (b) b.disabled = !run || run.patch == null; });
  }
  function startRun() {
    if (live && runs[0]) runs[0].status = 'interrupted'; const run = { number: number++, started: Date.now(), events: [], patch: null, result: null, status: 'running', cost: null };
    runs.unshift(run); if (runs.length > 12) runs.length = 12;
    selected = run; live = true; filterLane = 'all'; render();
  }
  function openRun(run) {
    if (run === selected || live) return;
    selected = run;
    filterLane = 'all';
    resetUI();
    run.events.forEach(handleEvent);
    const status = run.status.toLowerCase();
    $('stage-badge').textContent = run.status;
    if (status === 'cancelled') markActiveLanesCancelled();
    if (!run.patch) {
      $('patch-state').textContent = 'No patch';
      $('patch').textContent = 'This run has no verified patch.';
    }
    render();
    $('run-history').querySelector('[aria-current="true"]')?.focus();
  }
  document.addEventListener('photo-finish:start', () => { startRun(); });
  document.addEventListener('photo-finish:event', event => {
    if (!live || !runs[0]) return;
    const run = runs[0], detail = event.detail ?? {}, d = data(detail), kind = type(detail);
    run.events.push(detail); if (run.events.length > 250) run.events.shift();
    if (kind === 'patch') {
      run.patch = typeof d.patch === 'string' ? d.patch : typeof detail.patch === 'string' ? detail.patch : '';
    }
    if (kind === 'result' && d.mode === 'race') run.result = detail;
    run.cost = d.cost ?? (run.result && run.result.usd_total) ?? run.cost;
    selected = run; render();
  });
  document.addEventListener('photo-finish:end', event => {
    if (!runs[0]) return;
    runs[0].status = scalar(event.detail && event.detail.status) || 'finished'; live = false; selected = runs[0]; render();
  });
  function toast(message) {
    const node = $('toast'); if (!node) return; node.textContent = message; node.hidden = false; clearTimeout(toastTimer); toastTimer = setTimeout(() => { node.hidden = true; }, 2200);
  }
  async function copyPatch() {
    if (!selected || selected.patch == null) return toast('No patch available');
    try { await navigator.clipboard.writeText(selected.patch); toast('Patch copied'); }
    catch { toast('Unable to copy patch'); }
  }
  function tabs(changes) {
    [['changes', changes], ['activity', !changes]].forEach(([name, on]) => {
      const tab = $(`${name}-tab`), view = $(`${name}-view`);
      if (tab) { tab.setAttribute('aria-pressed', String(on)); tab.tabIndex = 0; }
      if (view) view.hidden = !on;
    });
  }
  function init() {
    $('changes-tab')?.addEventListener('click', () => tabs(true)); $('activity-tab')?.addEventListener('click', () => tabs(false));
    $('lane-filter')?.addEventListener('change', event => { filterLane = event.target.value; activity(selected); });
    $('copy-patch')?.addEventListener('click', copyPatch); $('apply-copy')?.addEventListener('click', copyPatch);
    const dialog = $('apply-dialog');
    $('apply-patch')?.addEventListener('click', () => {
      if (!dialog || dialog.open) return;
      const output = dialog.querySelector('#apply-patch-content, pre'); if (output) output.textContent = selected && selected.patch != null ? selected.patch : '';
      if (dialog.showModal) dialog.showModal(); else dialog.setAttribute('open', '');
    });
    $('apply-close')?.addEventListener('click', () => { if (dialog?.close) dialog.close(); else dialog?.removeAttribute('open'); });
    tabs(true); render();
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init, { once: true }); else init();
})();
