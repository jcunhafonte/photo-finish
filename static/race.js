const lanesContainer = document.getElementById('lanes');
const startBtn = document.getElementById('start-btn');
const cancelBtn = document.getElementById('cancel-btn');
const replayBtn = document.getElementById('replay-btn');
const stageBadge = document.getElementById('stage-badge');
const autoRound = document.getElementById('auto-round');
const autoTime = document.getElementById('auto-time');
const autoSpend = document.getElementById('auto-spend');
const autoStatus = document.getElementById('auto-status');
const note = document.getElementById('note');
const winner = document.getElementById('winner');
const speedupEl = document.getElementById('speedup');
const raceTimeEl = document.getElementById('race-time');
const autoBarTimeEl = document.getElementById('auto-bar-time');
const patchEl = document.getElementById('patch');
const patchStateEl = document.getElementById('patch-state');
const raceBar = document.getElementById('race-bar');
const autoBar = document.getElementById('auto-bar');

const LANE_COUNT = 8;
const STATUS_WIDTH = {
    queued: 0,
    running: 25,
    target: 47,
    suite: 75,
    green: 100,
};
const STATUS_LABEL = {
    queued: 'Queued',
    running: 'Generating',
    target: 'Target test',
    suite: 'Full suite',
    green: 'Verified',
    red: 'Failed',
    cancelled: 'Cancelled',
};
const LANE_REASON_LABELS = {
    'Candidate blocked by the edit guard': 'Guard blocked edit',
    'Target test still failed': 'Wrong fix: target failed',
    'Full suite did not pass': 'Wrong fix: full suite failed',
    'Patch did not apply': 'Patch didn’t apply',
    'Candidate duplicated an earlier patch': 'Duplicate candidate',
};
const LANE_FAILURE_LABELS = {
    timeout: 'Timed out',
    infra: 'Runner unavailable',
    wrong_fix: 'Wrong fix: tests failed',
    bad_edit: 'Invalid candidate edit',
    exhausted: 'No valid candidate',
};

function laneReason(data) {
    if (data.failure_class === 'timeout' || data.failure_class === 'infra') {
        return LANE_FAILURE_LABELS[data.failure_class];
    }
    if (Object.hasOwn(LANE_REASON_LABELS, data.diagnostic)) return LANE_REASON_LABELS[data.diagnostic];
    return Object.hasOwn(LANE_FAILURE_LABELS, data.failure_class)
        ? LANE_FAILURE_LABELS[data.failure_class]
        : 'No verified candidate';
}

function formatStatus(status) {
    if (!status) return 'Idle';
    return STATUS_LABEL[status] || status;
}
const lanes = [];
const autoSpendByIndex = new Map();
let abortController = null;
let raceResult = null;
let autoResult = null;

const prefersReducedMotion = !!(window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches);

function applyMotion(el) {
    if (!el) return;
    el.style.transition = prefersReducedMotion ? 'none' : '';
}

function dispatchPhotoFinish(name, detail) {
    try {
        document.dispatchEvent(new CustomEvent(name, { detail: detail }));
    } catch (e) {
        // ignore dispatch errors
    }
}

function createDetail(labelText, valueClass) {
    const detail = document.createElement('div');
    detail.className = 'lane-detail';
    const label = document.createElement('span');
    label.textContent = labelText;
    const value = document.createElement('span');
    value.className = valueClass;
    value.textContent = '-';
    detail.appendChild(label);
    detail.appendChild(value);
    return { detail, value };
}

function createLanes() {
    for (let i = 0; i < LANE_COUNT; i++) {
        const lane = document.createElement('div');
        lane.className = 'lane';
        lane.dataset.index = i;
        lane.style.setProperty('--lane-delay', (i * 22) + 'ms');

        const header = document.createElement('div');
        header.className = 'lane-header';

        const number = document.createElement('span');
        number.className = 'lane-number';
        number.textContent = 'L' + (i + 1);

        const status = document.createElement('span');
        status.className = 'lane-status';
        status.textContent = 'Idle';

        header.appendChild(number);
        header.appendChild(status);

        const details = document.createElement('div');
        details.className = 'lane-details';

        const roundDetail = createDetail('Round: ', 'lane-round');
        const timeDetail = createDetail('Time: ', 'lane-time');
        const costDetail = createDetail('Cost: ', 'lane-cost');

        details.appendChild(roundDetail.detail);
        details.appendChild(timeDetail.detail);
        details.appendChild(costDetail.detail);

        const track = document.createElement('div');
        track.className = 'lane-track';
        const fill = document.createElement('div');
        fill.className = 'lane-fill';
        track.appendChild(fill);

        const overlay = document.createElement('div');
        overlay.className = 'lane-overlay';
        overlay.textContent = '';

        const reason = document.createElement('div');
        reason.className = 'lane-reason';
        reason.textContent = '';

        lane.appendChild(header);
        lane.appendChild(details);
        lane.appendChild(track);
        lane.appendChild(overlay);
        lane.appendChild(reason);

        lanesContainer.appendChild(lane);
        lanes.push({
            element: lane,
            status: status,
            round: roundDetail.value,
            time: timeDetail.value,
            cost: costDetail.value,
            reason: reason,
            track: track,
            fill: fill,
            overlay: overlay,
        });
    }
}

function updateLane(index, data) {
    if (index < 0 || index >= LANE_COUNT) return;
    const lane = lanes[index];
    if (!lane) return;
    if (data.status) {
        lane.element.className = `lane status-${data.status}`;
        // A duplicate isn't a wrong fix: the lane agreed with an earlier candidate.
        if (data.status === 'red' && data.diagnostic !== undefined) {
            lane.duplicate = data.diagnostic === 'Candidate duplicated an earlier patch';
        } else if (data.status !== 'red') {
            lane.duplicate = false;
        }
        lane.element.classList.toggle('duplicate', Boolean(lane.duplicate));
        lane.status.textContent = formatStatus(data.status);
        if (data.status === 'cancelled') {
            lane.status.title = 'Cancelled';
        } else {
            lane.status.removeAttribute('title');
        }
    }
    if (data.round !== undefined) {
        lane.round.textContent = data.round;
    }
    if (data.seconds !== undefined && data.seconds !== null && Number.isFinite(Number(data.seconds))) {
        lane.time.textContent = Number(data.seconds).toFixed(2) + 's';
    }
    if (data.usd !== undefined && data.usd !== null && Number.isFinite(Number(data.usd))) {
        lane.cost.textContent = '$' + Number(data.usd).toFixed(4);
    }
    if (data.target !== undefined || data.suite !== undefined) {
        const parts = [];
        if (data.target !== undefined) parts.push(String(data.target));
        if (data.suite !== undefined) parts.push(String(data.suite));
        lane.reason.textContent = parts.join(' · ');
    }
    const reason = data.status === 'red' ? laneReason(data) : '';
    if (reason) {
        lane.reason.textContent = reason;
    } else if (data.reason !== undefined) {
        lane.reason.textContent = data.reason;
    }
    if (data.status === 'red') {
        lane.reason.title = lane.reason.textContent;
    } else {
        lane.reason.title = '';
    }

    const status = data.status;
    if (lane.track && status && STATUS_WIDTH[status] !== undefined) {
        lane.track.style.setProperty('--position', STATUS_WIDTH[status] + '%');
    }

    const terminal = data.cancelled === true || status === 'green' || status === 'red' || status === 'cancelled';
    if (terminal) {
        lane.element.classList.add('terminal');
        if (data.cancelled === true || status === 'cancelled') {
            lane.element.classList.add('cancelled');
        }
    }

    if (lane.overlay) {
        const label = status ? formatStatus(status) : '';
        let value = '';
        if (data.value !== undefined && data.value !== null) {
            value = String(data.value);
        } else if (status && STATUS_WIDTH[status] !== undefined) {
            value = STATUS_WIDTH[status] + '%';
        }
        lane.overlay.textContent = value ? `${label} ${value}` : label;
    }
}

function updateAuto(data) {
    if (data.index !== undefined) {
        autoRound.textContent = data.index + 1;
    }
    if (data.index !== undefined && Number.isFinite(Number(data.usd))) {
        autoSpendByIndex.set(data.index, Number(data.usd));
        let total = 0;
        autoSpendByIndex.forEach((value) => {
            total += value;
        });
        autoSpend.textContent = '$' + total.toFixed(4);
    }
    if (data.status) {
        autoStatus.textContent = formatStatus(data.status);
    }
}

function resetUI() {
    lanes.forEach((lane) => {
        lane.element.className = 'lane';
        lane.duplicate = false;
        lane.status.textContent = 'Idle';
        lane.status.removeAttribute('title');
        lane.round.textContent = '-';
        lane.time.textContent = '-';
        lane.cost.textContent = '-';
        lane.reason.textContent = '';
        lane.reason.title = '';
        if (lane.track) {
            lane.track.style.setProperty('--position', '0%');
        }
        if (lane.overlay) {
            lane.overlay.textContent = '';
        }
    });
    autoRound.textContent = '-';
    autoTime.textContent = '-';
    autoSpend.textContent = '$0.0000';
    autoStatus.textContent = 'Idle';
    autoSpendByIndex.clear();
    stageBadge.textContent = 'Idle';
    stageBadge.classList.remove('active');
    winner.textContent = '';
    winner.className = 'winner';
    note.textContent = 'Sandboxed';
    if (speedupEl) speedupEl.textContent = '-';
    if (raceTimeEl) raceTimeEl.textContent = '-';
    if (autoBarTimeEl) autoBarTimeEl.textContent = '-';
    if (raceBar) raceBar.style.width = '0%';
    if (autoBar) autoBar.style.width = '0%';
    if (patchEl) patchEl.textContent = 'Start a race to see the verified patch here.';
    if (patchStateEl) patchStateEl.textContent = 'No patch';
    raceResult = null;
    autoResult = null;
}

function setRunning(running) {
    startBtn.disabled = running;
    cancelBtn.disabled = !running;
    replayBtn.disabled = running;
}

function formatSeconds(value) {
    const n = Number(value);
    return Number.isFinite(n) ? n.toFixed(2) + 's' : '-';
}

function formatUsd(value) {
    const n = Number(value);
    return Number.isFinite(n) ? '$' + n.toFixed(4) : '-';
}


function createSyntaxSpans(text) {
    const nodes = [];
    const tokenRegex = /(#[^\n]*)|('(?:\\.|[^'\\])*'|"(?:\\.|[^"\\])*")|\b(def|class|return|if|else|elif|for|while|in|not|and|or|import|from|as|with|try|except|finally|raise|pass|break|continue|lambda|yield|global|nonlocal|assert|del|is|None|True|False)\b|\b(\d+(?:\.\d+)?)\b/g;
    let lastIndex = 0;
    let match;
    while ((match = tokenRegex.exec(text)) !== null) {
        if (match.index > lastIndex) {
            nodes.push(document.createTextNode(text.slice(lastIndex, match.index)));
        }
        const token = match[0];
        let className = '';
        if (match[1]) className = 'syntax-comment';
        else if (match[2]) className = 'syntax-string';
        else if (match[3]) className = 'syntax-keyword';
        else if (match[4]) className = 'syntax-number';
        if (className) {
            const span = document.createElement('span');
            span.className = className;
            span.textContent = token;
            nodes.push(span);
        } else {
            nodes.push(document.createTextNode(token));
        }
        lastIndex = tokenRegex.lastIndex;
    }
    if (lastIndex < text.length) {
        nodes.push(document.createTextNode(text.slice(lastIndex)));
    }
    return nodes;
}

function appendChangedSpans(container, text, ranges) {
    const codepoints = [...text];
    const length = codepoints.length;
    const valid = [];
    for (const range of ranges) {
        if (!Array.isArray(range) || range.length !== 2) continue;
        const start = range[0];
        const end = range[1];
        if (!Number.isInteger(start) || !Number.isInteger(end)) continue;
        if (start < 0 || end < start || end > length) continue;
        valid.push([start, end]);
    }
    valid.sort((a, b) => a[0] - b[0]);
    let cursor = 0;
    for (const [start, end] of valid) {
        if (start < cursor) continue;
        if (start > cursor) {
            const unchanged = codepoints.slice(cursor, start).join('');
            createSyntaxSpans(unchanged).forEach((node) => container.appendChild(node));
        }
        const changedText = codepoints.slice(start, end).join('');
        if (changedText) {
            const span = document.createElement('span');
            span.className = 'patch-token-change';
            span.textContent = changedText;
            container.appendChild(span);
        }
        cursor = end;
    }
    if (cursor < length) {
        const unchanged = codepoints.slice(cursor).join('');
        createSyntaxSpans(unchanged).forEach((node) => container.appendChild(node));
    }
}

function renderPatch(event) {
    if (!patchEl) return;
    patchEl.textContent = '';
    if (patchStateEl && (event.state || event.status)) {
        patchStateEl.textContent = event.state || event.status;
    }
    let lines = [];
    if (Array.isArray(event.lines)) {
        lines = event.lines;
    } else if (typeof event.patch === 'string') {
        patchEl.dataset.raw = event.patch;
    }
    if (lines.length === 0) {
        const empty = document.createElement('div');
        empty.className = 'patch-empty';
        empty.textContent = 'No patch available';
        patchEl.appendChild(empty);
        return;
    }
    const classMap = {
        remove: 'patch-remove',
        add: 'patch-add',
        meta: 'patch-meta',
        context: 'patch-context',
        file: 'patch-file',
    };
    const markerRegex = /^(?:<{7}|={7}|>{7})/;
    const groups = [];
    const groupByFile = new Map();
    let current = null;
    lines.forEach((line) => {
        const type = line && line.type ? line.type : 'context';
        if (type === 'file') {
            const fileKey = line.text !== undefined ? String(line.text) : '';
            let group = groupByFile.get(fileKey);
            if (!group) {
                group = { file: line, rows: [] };
                groupByFile.set(fileKey, group);
                groups.push(group);
            }
            current = group;
            return;
        }
        if (type === 'meta') {
            const metaText = line.text !== undefined ? String(line.text) : '';
            if (markerRegex.test(metaText)) return;
        }
        if (!current) {
            current = { file: null, rows: [] };
            groups.push(current);
        }
        current.rows.push(line);
    });
    groups.forEach((group) => {
        if (group.file) {
            const divider = document.createElement('div');
            divider.className = 'patch-line patch-meta patch-file';
            divider.textContent = group.file.text !== undefined ? String(group.file.text) : '';
            if (group.file.raw) divider.dataset.raw = group.file.raw;
            patchEl.appendChild(divider);
        }
        group.rows.forEach((line) => {
            const type = line && line.type ? line.type : 'context';
            const row = document.createElement('div');
            row.className = 'patch-line ' + (classMap[type] || 'patch-context');
            if (line.raw) row.dataset.raw = line.raw;

            const oldNum = document.createElement('span');
            oldNum.className = 'patch-number patch-number-old';
            oldNum.setAttribute('aria-hidden', 'true');
            oldNum.textContent = line.oldNumber !== undefined ? String(line.oldNumber) : '';

            const newNum = document.createElement('span');
            newNum.className = 'patch-number patch-number-new';
            newNum.setAttribute('aria-hidden', 'true');
            newNum.textContent = line.newNumber !== undefined ? String(line.newNumber) : '';

            const code = document.createElement('span');
            code.className = 'patch-code';
            if (type === 'meta') {
                code.textContent = line.text !== undefined ? String(line.text) : '';
            } else {
                const text = line.text !== undefined ? String(line.text) : '';
                const changed = Array.isArray(line.changed) ? line.changed : null;
                if (changed && changed.length) {
                    appendChangedSpans(code, text, changed);
                } else {
                    createSyntaxSpans(text).forEach((node) => code.appendChild(node));
                }
            }

            row.appendChild(oldNum);
            row.appendChild(newNum);
            if (type !== 'meta') {
                const sign = document.createElement('span');
                sign.className = 'patch-sign';
                sign.setAttribute('aria-hidden', 'true');
                sign.textContent = type === 'add' ? '+' : type === 'remove' ? '-' : ' ';
                row.appendChild(sign);
            }
            row.appendChild(code);
            patchEl.appendChild(row);
        });
    });
}

function determineWinner() {
    if (!raceResult || !autoResult) return;
    const raceFixed = raceResult.fixed;
    const autoFixed = autoResult.fixed;
    let outcome;
    let className;
    if (raceFixed && !autoFixed) {
        outcome = 'Race wins';
        className = 'winner race-win';
    } else if (!raceFixed && autoFixed) {
        outcome = 'Auto wins';
        className = 'winner auto-win';
    } else if (raceFixed && autoFixed) {
        const raceSeconds = raceResult.seconds || Infinity;
        const autoSeconds = autoResult.seconds || Infinity;
        if (raceSeconds < autoSeconds) {
            outcome = 'Race wins (faster)';
            className = 'winner race-win';
        } else if (autoSeconds < raceSeconds) {
            outcome = 'Auto wins (faster)';
            className = 'winner auto-win';
        } else {
            outcome = 'Tie';
            className = 'winner tie';
        }
    } else {
        outcome = 'Both failed';
        className = 'winner cancelled';
    }
    const raceSpend = raceResult.usd_total !== undefined ? raceResult.usd_total : raceResult.usd;
    const autoSpendValue = autoResult.usd_total !== undefined ? autoResult.usd_total : autoResult.usd;
    const details = `Race ${formatSeconds(raceResult.seconds)} / ${formatUsd(raceSpend)} • Auto ${formatSeconds(autoResult.seconds)} / ${formatUsd(autoSpendValue)}`;
    winner.textContent = `${outcome} — ${details}`;
    winner.className = className;

    const raceSeconds = Number(raceResult.seconds);
    const autoSeconds = Number(autoResult.seconds);
    const raceValid = raceFixed && Number.isFinite(raceSeconds) && raceSeconds > 0;
    const autoValid = autoFixed && Number.isFinite(autoSeconds) && autoSeconds > 0;

    if (raceTimeEl) {
        raceTimeEl.textContent = raceValid ? raceSeconds.toFixed(2) + 's' : '-';
    }
    if (autoBarTimeEl) {
        autoBarTimeEl.textContent = autoValid ? autoSeconds.toFixed(2) + 's' : '-';
    }

    if (raceValid && autoValid) {
        const max = Math.max(raceSeconds, autoSeconds);
        if (raceBar) raceBar.style.width = (raceSeconds / max) * 100 + '%';
        if (autoBar) autoBar.style.width = (autoSeconds / max) * 100 + '%';
    } else {
        if (raceBar) raceBar.style.width = raceValid ? '100%' : '0%';
        if (autoBar) autoBar.style.width = autoValid ? '100%' : '0%';
    }

    if (speedupEl) {
        const bothFixed = raceResult.fixed && autoResult.fixed;
        if (bothFixed && raceValid && autoValid && raceSeconds !== autoSeconds) {
            const faster = Math.min(raceSeconds, autoSeconds);
            const slower = Math.max(raceSeconds, autoSeconds);
            const ratio = (slower / faster).toFixed(2);
            const label = raceSeconds < autoSeconds ? 'Race' : 'Auto';
            speedupEl.textContent = `${label} ${ratio}× faster`;
        } else {
            speedupEl.textContent = '-';
        }
    }

    note.textContent = 'Finished';
    stageBadge.textContent = raceFixed ? 'Verified' : 'No verified fix';
}

function handleEvent(event) {
    if (event.type === 'stage') {
        if (event.mode === 'auto') return;
        let stageLabel = '';
        if (event.stage === 'reproduce') {
            stageBadge.textContent = 'Reproducing';
            note.textContent = 'Reproducing…';
            stageLabel = 'Reproducing';
        } else if (event.stage === 'ready') {
            stageBadge.textContent = 'Ready';
            note.textContent = 'Reproduced';
            stageLabel = 'Ready';
        } else if (event.stage === 'failed') {
            stageBadge.textContent = 'Failed';
            note.textContent = 'Reproduction failed';
            stageLabel = 'Failed';
        }
        lanes.forEach((lane) => {
            if (lane.overlay) lane.overlay.textContent = stageLabel;
        });
    } else if (event.type === 'lane') {
        if (event.mode === 'race') {
            updateLane(event.index, event);
        } else if (event.mode === 'auto') {
            updateAuto(event);
        }
    } else if (event.type === 'result') {
        if (event.mode === 'race') {
            if (event.lanes) {
                event.lanes.forEach((laneData) => {
                    updateLane(laneData.index, laneData);
                });
            }
            raceResult = event;
            if (event.fixed) {
                if (patchStateEl) {
                    patchStateEl.textContent = 'Verified';
                }
                if (patchEl && patchEl.querySelector('.patch-empty')) {
                    patchEl.textContent = '';
                }
            }
        } else if (event.mode === 'auto') {
            if (Number.isFinite(Number(event.usd_total))) {
                autoSpend.textContent = '$' + Number(event.usd_total).toFixed(4);
            }
            if (event.fixed && Number.isFinite(Number(event.seconds))) {
                autoTime.textContent = Number(event.seconds).toFixed(2) + 's';
            }
            if (event.fixed !== undefined) {
                autoStatus.textContent = event.fixed ? 'Fixed' : 'Failed';
            }
            autoResult = event;
        }
        determineWinner();
    } else if (event.type === 'patch') {
        if (event.mode === 'race') {
            renderPatch(event);
        }
    } else if (event.type === 'cancelled') {
        note.textContent = 'Cancelled';
        stageBadge.textContent = 'Cancelled';
        winner.textContent = 'Cancelled';
        winner.className = 'winner cancelled';
        lanes.forEach((lane) => {
            lane.element.classList.add('terminal', 'cancelled');
        });
        if (patchStateEl) patchStateEl.textContent = 'Cancelled';
    } else if (event.type === 'error') {
        note.textContent = 'Error';
        stageBadge.textContent = 'Error';
        winner.textContent = 'Error';
        winner.className = 'winner cancelled';
        if (patchStateEl) patchStateEl.textContent = 'Error';
    }
}

function markActiveLanesCancelled() {
    lanes.forEach((lane, index) => {
        if (lane.element.classList.contains('terminal')) return;
        if (lane.status.textContent === 'Idle') return;
        updateLane(index, { status: 'cancelled', reason: 'cancelled' });
    });
}

function finalizePatchState(aborted, errored) {
    if (!patchStateEl) return;
    if (patchStateEl.textContent !== 'Loading…') return;
    if (patchEl && patchEl.querySelector('.patch-line')) return;
    let message;
    if (aborted) {
        message = 'Cancelled — no verified patch (retry to run again)';
    } else if (errored) {
        message = 'Error — no verified patch (retry to run again)';
    } else {
        message = 'No verified patch (retry to run again)';
    }
    patchStateEl.textContent = 'No patch';
    if (patchEl) {
        patchEl.textContent = '';
        const empty = document.createElement('div');
        empty.className = 'patch-empty';
        empty.textContent = message;
        patchEl.appendChild(empty);
    }
}

async function startRun(settings, callbacks = {}) {
    if (startBtn.disabled || abortController) {
        if (typeof callbacks.onRejected === 'function') {
            callbacks.onRejected('A race or replay is already running.');
        }
        return;
    }
    const configured = settings !== undefined && settings !== null;
    resetUI();
    setRunning(true);
    if (!configured) dispatchPhotoFinish('photo-finish:start', {});
    stageBadge.textContent = 'Starting';
    stageBadge.classList.add('active');
    if (patchStateEl) patchStateEl.textContent = 'Loading…';
    if (patchEl) {
        patchEl.textContent = '';
        const loading = document.createElement('div');
        loading.className = 'patch-empty';
        loading.textContent = 'Waiting for a patch…';
        patchEl.appendChild(loading);
    }
    abortController = new AbortController();
    let aborted = false;
    let errored = false;
    let accepted = false;
    let rejected = false;
    let rejection = '';
    const reject = (message) => {
        if (rejected) return;
        rejected = true;
        rejection = message;
        if (typeof callbacks.onRejected === 'function') {
            callbacks.onRejected(message);
        }
    };
    let origin = performance.now();

    try {
        const fetchOptions = {
            method: 'POST',
            headers: {
                'X-Race-Request': '1',
            },
            signal: abortController.signal,
        };
        if (settings !== undefined && settings !== null) {
            fetchOptions.headers['Content-Type'] = 'application/json';
            fetchOptions.body = JSON.stringify(settings);
        }
        const response = await fetch('/run', fetchOptions);

        if (!response.ok) {
            let detail = '';
            try {
                const payload = await response.json();
                if (payload && typeof payload.detail === 'string') {
                    detail = payload.detail;
                }
            } catch (e) {
                // ignore parse errors
            }
            reject(detail || `Request rejected (HTTP ${response.status})`);
            throw new Error(`HTTP ${response.status}`);
        }

        accepted = true;
        if (configured) {
            origin = performance.now();
            dispatchPhotoFinish('photo-finish:start', { test: response.headers.get('X-Photo-Finish-Test') });
        }
        if (typeof callbacks.onAccepted === 'function') {
            callbacks.onAccepted();
        }
        if (configured) cancelBtn.focus();

        const reader = response.body.getReader();
        const decoder = new TextDecoder();
        let buffer = '';

        while (true) {
            const { done, value } = await reader.read();
            if (done) break;
            buffer += decoder.decode(value, { stream: true });
            const parts = buffer.split('\n\n');
            buffer = parts.pop();
            for (const part of parts) {
                if (part.startsWith('data: ')) {
                    const jsonStr = part.slice(6);
                    let event;
                    try {
                        event = JSON.parse(jsonStr);
                    } catch (e) {
                        continue;
                    }
                    handleEvent(event);
                    dispatchPhotoFinish('photo-finish:event', { ...event, timeline_seconds: (performance.now() - origin) / 1000 });
                }
            }
        }
        if (!raceResult && !autoResult) {
            throw new Error('Race stream ended early');
        }
    } catch (err) {
        if (err.name === 'AbortError') {
            aborted = true;
            note.textContent = 'Cancelled';
            stageBadge.textContent = 'Cancelled';
            winner.textContent = 'Cancelled';
            winner.className = 'winner cancelled';
            markActiveLanesCancelled();
        } else {
            errored = true;
            if (!accepted) {
                reject('Could not reach the server. Try again.');
            }
            // Show the server's reason (missing key, Docker down) when there is one.
            note.textContent = rejection || 'Race stopped. Check the server and try again.';
            stageBadge.textContent = 'Error';
            winner.textContent = rejection ? 'Race stopped · ' + rejection : 'Race stopped';
            const excerpt = document.getElementById('trace-excerpt');
            if (rejection && excerpt) excerpt.textContent = rejection;
            winner.className = 'winner cancelled';
        }
    } finally {
        setRunning(false);
        finalizePatchState(aborted, errored);
        if (!configured || accepted) {
            dispatchPhotoFinish('photo-finish:end', { status: stageBadge.textContent });
        }
        abortController = null;
    }
}

startBtn.addEventListener('click', () => startRun());
cancelBtn.addEventListener('click', () => {
    if (abortController) {
        abortController.abort();
    }
});

createLanes();
resetUI();
setRunning(false);

window.laneReason = laneReason;
