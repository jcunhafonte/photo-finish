const lanesContainer = document.getElementById('lanes');
const startBtn = document.getElementById('start-btn');
const cancelBtn = document.getElementById('cancel-btn');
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
    running: 24,
    target: 52,
    suite: 77,
    green: 100,
};
const lanes = [];
const autoSpendByIndex = new Map();
let abortController = null;
let raceResult = null;
let autoResult = null;

const prefersReducedMotion = !!(window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches);

if (patchEl) {
    patchEl.style.whiteSpace = 'pre';
}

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

        const header = document.createElement('div');
        header.className = 'lane-header';

        const number = document.createElement('span');
        number.className = 'lane-number';
        number.textContent = i + 1;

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
        fill.style.width = '0%';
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
        applyMotion(fill);
    }
}

function updateLane(index, data) {
    if (index < 0 || index >= LANE_COUNT) return;
    const lane = lanes[index];
    if (!lane) return;
    if (data.status) {
        lane.element.className = `lane status-${data.status}`;
        lane.status.textContent = data.status;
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
    if (data.reason !== undefined) {
        lane.reason.textContent = data.reason;
    }

    const status = data.status;
    if (lane.fill) {
        if (status === 'red' || status === 'cancelled' || data.cancelled === true) {
            lane.fill.style.transition = 'none';
        } else if (status && STATUS_WIDTH[status] !== undefined) {
            lane.fill.style.width = STATUS_WIDTH[status] + '%';
        }
    }

    const terminal = data.cancelled === true || status === 'green' || status === 'red' || status === 'cancelled';
    if (terminal) {
        lane.element.classList.add('terminal');
        if (data.cancelled === true || status === 'cancelled') {
            lane.element.classList.add('cancelled');
        }
        if (lane.fill) {
            lane.fill.style.transition = 'none';
        }
    }

    if (lane.overlay) {
        const label = status ? status : '';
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
        autoStatus.textContent = data.status;
    }
}

function resetUI() {
    lanes.forEach((lane) => {
        lane.element.className = 'lane';
        lane.status.textContent = 'Idle';
        lane.round.textContent = '-';
        lane.time.textContent = '-';
        lane.cost.textContent = '-';
        lane.reason.textContent = '';
        if (lane.fill) {
            lane.fill.style.width = '0%';
            applyMotion(lane.fill);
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
}

function formatSeconds(value) {
    const n = Number(value);
    return Number.isFinite(n) ? n.toFixed(2) + 's' : '-';
}

function formatUsd(value) {
    const n = Number(value);
    return Number.isFinite(n) ? '$' + n.toFixed(4) : '-';
}

function parsePatchLines(patchText) {
    const lines = [];
    let mode = 'context';
    patchText.split('\n').forEach((text) => {
        if (text.startsWith('<<<<<<< SEARCH')) {
            lines.push({ type: 'meta', text: text });
            mode = 'remove';
        } else if (text.startsWith('=======')) {
            lines.push({ type: 'meta', text: text });
            mode = 'add';
        } else if (text.startsWith('>>>>>>> REPLACE')) {
            lines.push({ type: 'meta', text: text });
            mode = 'context';
        } else if (text.startsWith('FILE:') || text.startsWith('---') || text.startsWith('+++') || text.startsWith('@@')) {
            lines.push({ type: 'meta', text: text });
        } else if (mode === 'remove') {
            lines.push({ type: 'remove', text: '-' + text });
        } else if (mode === 'add') {
            lines.push({ type: 'add', text: '+' + text });
        } else {
            lines.push({ type: 'context', text: text });
        }
    });
    return lines;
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
        lines = parsePatchLines(event.patch);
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
    };
    lines.forEach((line) => {
        const row = document.createElement('div');
        const type = line && line.type ? line.type : 'context';
        row.className = 'patch-line ' + (classMap[type] || 'patch-context');
        row.textContent = line && line.text !== undefined ? String(line.text) : '';
        patchEl.appendChild(row);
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
    stageBadge.textContent = (raceFixed || autoFixed) ? 'Verified' : 'No verified fix';
}

function handleEvent(event) {
    if (event.type === 'stage') {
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
            if (patchStateEl) {
                patchStateEl.textContent = 'Verified';
            }
            if (patchEl && patchEl.querySelector('.patch-empty')) {
                patchEl.textContent = '';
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
            if (lane.fill) lane.fill.style.transition = 'none';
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

async function startRun() {
    if (abortController) return;
    resetUI();
    setRunning(true);
    dispatchPhotoFinish('photo-finish:start', {});
    stageBadge.textContent = 'Starting';
    stageBadge.classList.add('active');
    if (patchStateEl) patchStateEl.textContent = 'Loading…';
    if (patchEl) {
        patchEl.textContent = '';
        const loading = document.createElement('div');
        loading.className = 'patch-empty';
        loading.textContent = 'Waiting for patch…';
        patchEl.appendChild(loading);
    }
    abortController = new AbortController();
    let aborted = false;
    let errored = false;

    try {
        const response = await fetch('/run', {
            method: 'POST',
            headers: {
                'X-Race-Request': '1',
            },
            signal: abortController.signal,
        });

        if (!response.ok) {
            throw new Error(`HTTP ${response.status}`);
        }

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
                    dispatchPhotoFinish('photo-finish:event', event);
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
            note.textContent = 'Error — check the server and retry';
            stageBadge.textContent = 'Error';
            winner.textContent = 'Error — retry';
            winner.className = 'winner cancelled';
        }
    } finally {
        setRunning(false);
        finalizePatchState(aborted, errored);
        dispatchPhotoFinish('photo-finish:end', { status: stageBadge.textContent });
        abortController = null;
    }
}

startBtn.addEventListener('click', startRun);
cancelBtn.addEventListener('click', () => {
    if (abortController) {
        abortController.abort();
    }
});

createLanes();
resetUI();
