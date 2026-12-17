(function () {
    'use strict';

    const LANE_COUNT = 8;
    const lanesContainer = document.getElementById('lanes');
    if (!lanesContainer) return;

    const state = new Map(); // index -> { round, text, hypothesis, lane }
    let peekEl = null;
    let peekHead = null;
    let peekText = null;
    let peekHyp = null;
    let peekExplain = null;
    let activeIndex = null;
    let hoverIndex = null;
    let focusIndex = null;
    let hideTimer = null;

    function laneEls() {
        return Array.prototype.filter.call(
            lanesContainer.children,
            (el) => el && el.classList && el.classList.contains('lane')
        );
    }

    function getLaneEl(index) {
        const els = laneEls();
        for (let i = 0; i < els.length; i++) {
            if (Number(els[i].dataset.index) === index) return els[i];
        }
        return els[index] || null;
    }

    function tickerLine(text) {
        if (text === undefined || text === null) return '';
        const lines = String(text).split(/\r?\n/);
        for (let i = lines.length - 1; i >= 0; i--) {
            const line = lines[i].trim();
            if (!line) continue;
            if (/^(?:FILE|PATH|DIFF|INDEX|@@)\b/i.test(line)) continue;
            if (/^(?:---|\+\+\+|===)/.test(line)) continue;
            if (/^(?:<<<<<<<|=======|>>>>>>>)/.test(line)) continue;
            if (/^[-=*_]{3,}$/.test(line)) continue;
            const flat = line.replace(/\s+/g, ' ').trim();
            if (!flat) continue;
            return flat.length > 50 ? '…' + flat.slice(-50) : flat;
        }
        return '';
    }

    function setTickerText(index, line) {
        const laneEl = getLaneEl(index);
        if (!laneEl) return;
        const code = laneEl.querySelector('.lane-code');
        if (!code) return;
        const ticker = code.querySelector('.lane-code-ticker');
        if (!ticker) return;
        ticker.textContent = line;
        if (line) code.classList.add('has-code');
        else code.classList.remove('has-code');
    }

    function setTicker(index, text) {
        setTickerText(index, tickerLine(text));
    }

    function explainLane(lane) {
        if (!lane) return 'Awaiting lane result.';
        const status = lane.status;
        if (lane.cancelled === true || status === 'cancelled') {
            return 'Cancelled before verification.';
        }
        if (status === 'green') {
            return 'Verified: target test and full suite passed.';
        }
        if (status === 'red') {
            if (typeof window.laneReason === 'function') {
                try {
                    const reason = window.laneReason(lane);
                    if (reason) return reason;
                } catch (e) { /* ignore */ }
            }
            return 'No verified candidate.';
        }
        if (status === 'queued') return 'Queued.';
        if (status === 'running') return 'Generating candidate.';
        if (status === 'target') return 'Running target test.';
        if (status === 'suite') return 'Running full suite.';
        return 'No patch yet.';
    }

    function ensurePeek() {
        if (peekEl) return;
        peekEl = document.createElement('div');
        peekEl.className = 'lane-code-peek';
        peekEl.id = 'lane-code-peek';
        peekEl.setAttribute('role', 'tooltip');
        peekEl.hidden = true;

        peekHead = document.createElement('div');
        peekHead.className = 'lane-code-peek-head';

        peekText = document.createElement('pre');
        peekText.className = 'lane-code-peek-text';

        peekHyp = document.createElement('div');
        peekHyp.className = 'lane-code-peek-hypothesis';

        peekExplain = document.createElement('div');
        peekExplain.className = 'lane-code-peek-explain';

        peekEl.appendChild(peekHead);
        peekEl.appendChild(peekText);
        peekEl.appendChild(peekHyp);
        peekEl.appendChild(peekExplain);

        peekEl.addEventListener('mouseenter', () => {
            if (hideTimer) { clearTimeout(hideTimer); hideTimer = null; }
        });
        peekEl.addEventListener('mouseleave', () => scheduleHide());

        document.body.appendChild(peekEl);
    }

    function positionPeek(laneEl) {
        if (!peekEl || peekEl.hidden) return;
        const margin = 8;
        const vw = window.innerWidth || document.documentElement.clientWidth;
        const vh = window.innerHeight || document.documentElement.clientHeight;
        const rect = laneEl.getBoundingClientRect();
        peekEl.style.left = '0px';
        peekEl.style.top = '0px';
        const pr = peekEl.getBoundingClientRect();
        let left = rect.left;
        let top = rect.bottom + margin;
        if (left + pr.width > vw - margin) left = vw - margin - pr.width;
        if (left < margin) left = margin;
        if (top + pr.height > vh - margin) {
            top = rect.top - margin - pr.height;
            if (top < margin) top = margin;
        }
        peekEl.style.left = Math.round(left) + 'px';
        peekEl.style.top = Math.round(top) + 'px';
    }

    function showPeek(index) {
        if (hideTimer) { clearTimeout(hideTimer); hideTimer = null; }
        const laneEl = getLaneEl(index);
        if (!laneEl) return;
        ensurePeek();
        activeIndex = index;
        const s = state.get(index) || {};
        peekHead.textContent = 'L' + (index + 1) +
            (s.round !== undefined && s.round !== null ? ' · Round ' + s.round : '');
        peekText.textContent = s.text ? s.text : 'No code snapshot yet.';
        if (s.hypothesis) {
            peekHyp.textContent = 'Hypothesis: ' + s.hypothesis;
            peekHyp.hidden = false;
        } else {
            peekHyp.textContent = '';
            peekHyp.hidden = true;
        }
        peekExplain.textContent = explainLane(s.lane);
        peekEl.hidden = false;
        positionPeek(laneEl);
    }

    function hidePeek() {
        activeIndex = null;
        if (peekEl) peekEl.hidden = true;
    }

    function scheduleHide() {
        if (hideTimer) clearTimeout(hideTimer);
        hideTimer = setTimeout(() => {
            hideTimer = null;
            if (focusIndex !== null) { showPeek(focusIndex); return; }
            if (hoverIndex !== null) { showPeek(hoverIndex); return; }
            hidePeek();
        }, 120);
    }

    function onLaneEnter(i) {
        hoverIndex = i;
        if (hideTimer) { clearTimeout(hideTimer); hideTimer = null; }
        showPeek(i);
    }

    function onLaneLeave(i) {
        if (hoverIndex === i) hoverIndex = null;
        scheduleHide();
    }

    function onLaneFocus(i) {
        focusIndex = i;
        if (hideTimer) { clearTimeout(hideTimer); hideTimer = null; }
        showPeek(i);
    }

    function onLaneBlur(i) {
        if (focusIndex === i) focusIndex = null;
        scheduleHide();
    }

    function setupLanes() {
        const els = laneEls();
        if (els.length === 0) return false;
        els.forEach((laneEl, i) => {
            if (laneEl.querySelector('.lane-code')) return;
            const code = document.createElement('div');
            code.className = 'lane-code';
            const ticker = document.createElement('span');
            ticker.className = 'lane-code-ticker';
            code.appendChild(ticker);
            const details = laneEl.querySelector('.lane-details');
            if (details && details.parentNode === laneEl) {
                laneEl.insertBefore(code, details.nextSibling);
            } else {
                laneEl.appendChild(code);
            }
            if (!laneEl.hasAttribute('tabindex')) laneEl.setAttribute('tabindex', '0');
            laneEl.setAttribute('aria-describedby', 'lane-code-peek');
            laneEl.addEventListener('mouseenter', () => onLaneEnter(i));
            laneEl.addEventListener('mouseleave', () => onLaneLeave(i));
            laneEl.addEventListener('focus', () => onLaneFocus(i));
            laneEl.addEventListener('blur', () => onLaneBlur(i));
            laneEl.addEventListener('keydown', (e) => {
                if (e.key === 'Escape' || e.key === 'Esc') {
                    hidePeek();
                    if (document.activeElement === laneEl) laneEl.blur();
                }
            });
        });
        return true;
    }

    function handleLaneCode(event) {
        const index = Number(event.index);
        if (!Number.isInteger(index) || index < 0 || index >= LANE_COUNT) return;
        const s = state.get(index) || {};
        const round = event.round;
        if (round !== undefined && s.round !== undefined && round !== s.round) {
            setTicker(index, '');
        }
        s.round = round;
        s.text = event.text === undefined || event.text === null ? '' : String(event.text);
        s.hypothesis = typeof event.hypothesis === 'string' ? event.hypothesis : '';
        state.set(index, s);
        setTicker(index, s.text);
        if (activeIndex === index) showPeek(index);
    }

    function handleLane(event) {
        const index = Number(event.index);
        if (!Number.isInteger(index) || index < 0 || index >= LANE_COUNT) return;
        const s = state.get(index) || {};
        if (event.round !== undefined && s.round !== undefined && event.round !== s.round) {
            s.text = '';
            s.hypothesis = '';
            s.round = event.round;
            setTicker(index, '');
        }
        if (event.round !== undefined && s.round === undefined) s.round = event.round;
        s.lane = event;
        state.set(index, s);
        if (event.status === 'green' || event.status === 'red' ||
            event.status === 'cancelled' || event.cancelled === true) {
            if (s.hypothesis) setTickerText(index, s.hypothesis);
        }
        if (activeIndex === index) showPeek(index);
    }

    function resetAll() {
        state.clear();
        for (let i = 0; i < LANE_COUNT; i++) setTicker(i, '');
        hidePeek();
    }

    function handleEvent(event) {
        if (!event || typeof event !== 'object') return;
        // Only race lanes drive the peek; Auto-alone events must not overwrite it.
        if (event.mode !== undefined && event.mode !== 'race') return;
        if (event.type === 'lane_code') {
            handleLaneCode(event);
        } else if (event.type === 'lane') {
            handleLane(event);
        } else if (event.type === 'stage' && event.stage === 'reproduce') {
            resetAll();
        }
    }

    function handleRestore(detail) {
        resetAll();
        if (!detail) return;
        let events = null;
        if (Array.isArray(detail)) events = detail;
        else if (Array.isArray(detail.events)) events = detail.events;
        else if (Array.isArray(detail.data)) events = detail.data;
        if (events) {
            events.forEach(handleEvent);
            return;
        }
        if (detail.type) handleEvent(detail);
    }

    document.addEventListener('photo-finish:start', () => resetAll());
    document.addEventListener('photo-finish:event', (e) => handleEvent(e.detail));
    document.addEventListener('photo-finish:restore', (e) => handleRestore(e.detail));

    window.addEventListener('scroll', () => {
        if (activeIndex !== null) {
            const laneEl = getLaneEl(activeIndex);
            if (laneEl) positionPeek(laneEl);
        }
    }, true);

    window.addEventListener('resize', () => {
        if (activeIndex !== null) {
            const laneEl = getLaneEl(activeIndex);
            if (laneEl) positionPeek(laneEl);
        }
    });

    function init() {
        ensurePeek();
        if (setupLanes()) return;
        let tries = 0;
        const tick = () => {
            if (setupLanes()) return;
            if (++tries < 120) requestAnimationFrame(tick);
        };
        requestAnimationFrame(tick);
    }

    init();
})();
