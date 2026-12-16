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

const LANE_COUNT = 8;
const lanes = [];
const autoSpendByIndex = new Map();
let abortController = null;
let raceResult = null;
let autoResult = null;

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

        const reason = document.createElement('div');
        reason.className = 'lane-reason';
        reason.textContent = '';

        lane.appendChild(header);
        lane.appendChild(details);
        lane.appendChild(reason);

        lanesContainer.appendChild(lane);
        lanes.push({
            element: lane,
            status: status,
            round: roundDetail.value,
            time: timeDetail.value,
            cost: costDetail.value,
            reason: reason,
        });
    }
}

function updateLane(index, data) {
    if (index < 0 || index >= LANE_COUNT) return;
    const lane = lanes[index];
    if (data.status) {
        lane.element.className = `lane status-${data.status}`;
        lane.status.textContent = data.status;
    }
    if (data.round !== undefined) {
        lane.round.textContent = data.round;
    }
    if (data.seconds !== undefined) {
        lane.time.textContent = data.seconds.toFixed(2) + 's';
    }
    if (data.usd !== undefined) {
        lane.cost.textContent = '$' + data.usd.toFixed(4);
    }
    if (data.reason !== undefined) {
        lane.reason.textContent = data.reason;
    }
}

function updateAuto(data) {
    if (data.index !== undefined) {
        autoRound.textContent = data.index + 1;
    }
    if (data.index !== undefined && data.usd !== undefined) {
        autoSpendByIndex.set(data.index, data.usd);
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
    raceResult = null;
    autoResult = null;
}

function setRunning(running) {
    startBtn.disabled = running;
    cancelBtn.disabled = !running;
}

function formatSeconds(value) {
    return value === undefined || value === null ? '-' : value.toFixed(2) + 's';
}

function formatUsd(value) {
    return value === undefined || value === null ? '-' : '$' + value.toFixed(4);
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
    note.textContent = 'Finished';
}

function handleEvent(event) {
    if (event.type === 'stage') {
        if (event.stage === 'reproduce') {
            stageBadge.textContent = 'Reproducing';
            note.textContent = 'Reproducing…';
        } else if (event.stage === 'ready') {
            stageBadge.textContent = 'Ready';
            note.textContent = 'Reproduced';
        } else if (event.stage === 'failed') {
            stageBadge.textContent = 'Failed';
            note.textContent = 'Reproduction failed';
        }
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
        } else if (event.mode === 'auto') {
            if (event.usd_total !== undefined) {
                autoSpend.textContent = '$' + event.usd_total.toFixed(4);
            }
            if (event.fixed && event.seconds !== undefined) {
                autoTime.textContent = event.seconds.toFixed(2) + 's';
            }
            if (event.fixed !== undefined) {
                autoStatus.textContent = event.fixed ? 'Fixed' : 'Failed';
            }
            autoResult = event;
        }
        determineWinner();
    } else if (event.type === 'cancelled') {
        note.textContent = 'Cancelled';
        stageBadge.textContent = 'Cancelled';
        winner.textContent = 'Cancelled';
        winner.className = 'winner cancelled';
    } else if (event.type === 'error') {
        note.textContent = 'Error';
        stageBadge.textContent = 'Error';
        winner.textContent = 'Error';
        winner.className = 'winner cancelled';
    }
}

async function startRun() {
    resetUI();
    setRunning(true);
    stageBadge.textContent = 'Starting';
    stageBadge.classList.add('active');
    abortController = new AbortController();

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
                    try {
                        const event = JSON.parse(jsonStr);
                        handleEvent(event);
                    } catch (e) {
                        // ignore parse errors
                    }
                }
            }
        }
    } catch (err) {
        if (err.name === 'AbortError') {
            note.textContent = 'Cancelled';
            stageBadge.textContent = 'Cancelled';
            winner.textContent = 'Cancelled';
            winner.className = 'winner cancelled';
        } else {
            note.textContent = 'Error';
            stageBadge.textContent = 'Error';
            winner.textContent = 'Error';
            winner.className = 'winner cancelled';
        }
    } finally {
        setRunning(false);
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
