(() => {
  const timingApp = document.querySelector('.timing-app');

  document.addEventListener('photo-finish:start', (event) => {
    if (!event.detail || event.detail.breakit !== true) {
      if (timingApp) timingApp.dataset.breakit = 'false';
    }
  });

  window.createBreakItRace = () => {
    let sabotage = null;
    let assertion = '';
    let test = '';
    let recorded = false;
    let recordedOn = null;
    let started = false;
    let firstTimeline = null;
    let stageAttached = false;
    let errored = false;

    const start = (sab, rec, recOn) => {
      sabotage = sab || null;
      recorded = !!rec;
      recordedOn = recOn || null;
      assertion = (sabotage && (sabotage.assertion || sabotage.excerpt || sabotage.message)) || '';
      test = (sabotage && (sabotage.test || sabotage.name || sabotage.id)) || '';

      started = true;
      firstTimeline = null;
      stageAttached = false;
      errored = false;

      resetUI();
      setRunning(true);

      if (timingApp) timingApp.dataset.breakit = 'true';

      if (patchStateEl) patchStateEl.textContent = 'Loading…';
      if (patchEl) {
        patchEl.textContent = '';
        const waiting = document.createElement('div');
        waiting.className = 'patch-empty';
        waiting.textContent = 'Waiting for a patch…';
        patchEl.appendChild(waiting);
      }

      dispatchPhotoFinish('photo-finish:start', {
        breakit: true,
        test,
        excerpt: assertion,
        replay: recorded,
        recordedOn,
        recordingLabel: 'Break it · recorded replay',
        hasLaneCode: true
      });
    };

    const accept = (event) => {
      if (!started || !event) return;
      if (event.type === 'error' || event.errored) errored = true;

      if (!stageAttached && event.type === 'stage' && event.stage === 'ready') {
        stageAttached = true;
        if (assertion && event.excerpt == null) event.excerpt = assertion;
      }

      const ms = event.timeline_ms;
      if (firstTimeline === null && ms != null) firstTimeline = ms;
      const timeline_seconds = (ms != null && firstTimeline != null) ? (ms - firstTimeline) / 1000 : null;

      handleEvent(event);
      dispatchPhotoFinish('photo-finish:event', { ...event, timeline_seconds });
    };

    const end = (aborted) => {
      if (!started) return;
      started = false;

      setRunning(false);
      if (aborted) markActiveLanesCancelled();
      finalizePatchState(!!aborted, errored);
      dispatchPhotoFinish('photo-finish:end', { status: stageBadge.textContent });
    };

    return { start, accept, end };
  };
})();
