(() => {
  'use strict';
  const $ = id => document.getElementById(id);
  const runs = [];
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
  const phaseLabel = event => {
    const d = data(event);
    return d.status === 'red' ? laneReason(d) : formatStatus(d.status);
  };
  function history() {
    const root = $('run-history'); if (!root) return;
    const area = root.closest('.filmstrip-area'); if (area) area.hidden = runs.length < 2;
    const focused = document.activeElement, hadFocus = !!focused && root.contains(focused);
    root.textContent = '';
    const empty = $('history-empty'); if (empty) empty.hidden = runs.length > 0;
    runs.forEach(run => {
      const item = make('li', '', 'history-item');
      const button = make('button', '', 'history-row');
      button.type = 'button'; button.disabled = live && run !== runs[0]; button.setAttribute('aria-current', String(run === selected));
      const result = run.result || {};
      const verified = result.fixed === true || result.verified === true;
      const lane = result.winning_lane ?? result.lane ?? (Number.isInteger(result.winner) ? result.winner + 1 : result.winner);
      const winner = verified && lane != null ? `L${lane}` : scalar(run.status);
      const seconds = result.seconds != null ? `${Number(result.seconds).toFixed(2)}s` : '';
      const top = make('span', '', 'frame-top');
      top.append(make('span', `FRAME ${String(run.number).padStart(2, '0')}`, 'frame-label'));
      if (run.replay) top.append(make('span', 'REPLAY', 'frame-replay'));
      const bottom = make('span', '', 'frame-bottom');
      bottom.append(make('span', winner, 'frame-winner'));
      if (seconds) bottom.append(make('span', seconds, 'frame-seconds'));
      if (run.stats) bottom.append(make('span', `+${run.stats.added} / −${run.stats.removed}`, 'frame-stat'));
      button.append(top, bottom);
      button.addEventListener('click', () => openRun(run)); item.append(button); root.append(item);
    });
    if (hadFocus) {
      const active = root.querySelectorAll('.history-row')[runs.indexOf(selected)];
      if (active) active.focus({ preventScroll: true });
    }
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
      const reason = d.status === 'red' ? laneReason(d) : '';
      if (reason && reason !== scalar(d.status)) parts.push(reason);
      const text = parts.join(' · ');
      if (lane && text) rows.push({ lane, text, final: kind.includes('result') });
      else if (!lane && kind.includes('result') && text) rows.push({ lane: 'Race', text, final: false });
    });
    return rows;
  }
  function activity(run) {
    if (live && run === runs[0]) { renderLive(run); return; }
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
  function renderLive(run) {
    const root = $('lane-activity'); if (!root) return; root.textContent = '';
    const map = new Map();
    (run ? run.events : []).forEach(event => {
      const d = data(event);
      if (type(event) !== 'lane') return;
      if (d.mode !== 'race') return;
      const lane = d.index != null ? d.index + 1 : (d.lane ?? d.laneId ?? (d.race && d.race.lane));
      if (lane == null) return;
      map.set(String(lane), event);
    });
    const lanes = [...map.keys()].sort((a, b) => Number(a) - Number(b));
    const select = $('lane-filter');
    if (select && select.tagName === 'SELECT') {
      select.textContent = '';
      ['all', ...lanes.map(l => `Lane ${l}`)].forEach(lane => { const o = make('option', lane === 'all' ? 'All lanes' : lane); o.value = lane; select.append(o); });
      if (filterLane !== 'all' && !lanes.map(l => `Lane ${l}`).includes(filterLane)) filterLane = 'all';
      select.value = filterLane;
    }
    if (!lanes.length) { root.textContent = 'Waiting for lanes to start.'; return; }
    lanes.filter(l => filterLane === 'all' || filterLane === `Lane ${l}`).forEach(lane => {
      const event = map.get(lane), d = data(event), status = scalar(d.status ?? d.phase ?? '');
      const row = make('div', '', 'activity-row'); row.dataset.lane = lane; row.dataset.status = status;
      row.append(make('span', `L${lane}`, 'activity-lane'), make('span', phaseLabel(event), 'activity-phase'));
      root.append(row);
    });
  }
  function render() {
    const run = selected; history(); activity(run);
    ['copy-patch', 'apply-patch', 'apply-copy'].forEach(id => { const b = $(id); if (b) b.disabled = !run || run.patch == null; });
  }
  function startRun(detail) {
    if (live && runs[0]) runs[0].status = 'interrupted'; const run = { number: number++, started: Date.now(), events: [], patch: null, result: null, status: 'running', cost: null, replay: false, stats: null, autoSwitched: false };
    if (detail && detail.replay) { run.replay = true; run.excerpt = detail.excerpt; }
    if (detail && detail.test !== undefined) run.test = detail.test;
    if (detail && detail.recordingLabel != null) run.recordingLabel = detail.recordingLabel;
    if (detail && detail.recordedOn != null) run.recordedOn = detail.recordedOn;
    runs.unshift(run); if (runs.length > 12) runs.length = 12;
    selected = run; live = true; filterLane = 'all'; tabs(false); render();
  }
  function openRun(run) {
    if (run === selected || live) return;
    selected = run;
    filterLane = 'all';
    resetUI();
    run.events.forEach(handleEvent);
    const badge = $('stage-badge'); if (badge) badge.textContent = scalar(run.status);
    if (scalar(run.status).toLowerCase() === 'cancelled' && typeof markActiveLanesCancelled === 'function') markActiveLanesCancelled();
    if (!run.patch) toast('No patch available');
    tabs(!!run.patch);
    render();
    const frame = $('run-history')?.querySelectorAll('.history-row')[runs.indexOf(run)];
    if (frame) frame.focus({ preventScroll: true });
    document.dispatchEvent(new CustomEvent('photo-finish:restore', { detail: { events: run.events, status: run.status, replay: !!run.replay, test: run.test, excerpt: run.excerpt, recordingLabel: run.recordingLabel, recordedOn: run.recordedOn } }));
  }
  document.addEventListener('photo-finish:start', event => { startRun(event.detail); });
  document.addEventListener('photo-finish:event', event => {
    if (!live || !runs[0]) return;
    const run = runs[0], detail = event.detail ?? {}, d = data(detail), kind = type(detail);
    run.events.push(detail); if (run.events.length > 250) run.events.shift();
    if (kind === 'patch') {
      run.patch = typeof d.patch === 'string' ? d.patch : typeof detail.patch === 'string' ? detail.patch : '';
      const lines = Array.isArray(d.lines) ? d.lines : Array.isArray(detail.lines) ? detail.lines : [];
      let added = 0, removed = 0;
      lines.forEach(line => { const t = scalar(line && line.type).toLowerCase(); if (t === 'add') added++; else if (t === 'remove') removed++; });
      run.stats = { added, removed };
    }
    if (kind === 'result' && d.mode === 'race') run.result = detail;
    run.cost = d.cost ?? (run.result && run.result.usd_total) ?? run.cost;
    const fixed = run.result && (run.result.fixed === true || run.result.verified === true);
    if (fixed && run.patch != null && !run.autoSwitched) { run.autoSwitched = true; tabs(true); }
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
