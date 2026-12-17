# Photo Finish — Design Spec

An original motorsport timekeeper for test repair. OKLCH Yellow is the default palette: neutral with bright yellow fills and ochre for light-theme text and lines. Alternate palettes are `?palette=yellow`, `?palette=darkroom`, `?palette=mono` (neutral and blue-violet), and `?palette=track` (navy and orange); light mode uses paper on those alternates. Labels and marker shapes act as non-color lane cues, and contextual diff changes appear as tinted rows with stronger inline markers. Geist and Geist Mono are self-hosted from geist 1.10.0 (OFL-1.1), with system fallbacks. 8px rhythm. 64px header, then run board, Polaroid-like verified proof, bottom film strip.

## Composition
- 64px header: wordmark, mode toggle, replay label.
- Run board: stage-based track positions. Times are shown as recorded, never inferred.
- Verified proof: Polaroid-like card, single exposure, frozen at verification.
- Bottom contact sheet: tab-scoped live/replay runs.

## Track & Timing
- Stage-based positions along the track; each stage carries its own recorded time.
- Starting gun = red test identifier plus a safe excerpt (public fixture only). Never send raw traceback.
- On verification, freeze the clock. Leave the Auto ghost following its own evidence.

## Interaction
- Small single-exposure shutter; opt-in synthesized click.
- Respect reduced motion.
- Visible focus rings; AA contrast in both themes.

## Layout
- 1024px: board and proof side by side, contact sheet full width.
- Below 850px: single column, board above proof.

## Replay
- Labelled deterministic replay sourced from real captured SSE.
- Replay preserves recorded wall-clock offsets; no editorial speed changes.
- The clock starts at red and freezes to the runner's measured end-to-end time-to-green, including reproduction. This is distinct from the per-stage recorded times.

## Implementation
- The proof renders an event-time slit scan, deliberately cropped from 0 to ceil(win + max(2, win * 0.35)) seconds with an Auto continuation indicator, and a measured winner cut.
- Existing reduced motion is respected.
- The headline intro and wrapped unified diff are retained; no split view, due to proof panel width.

## Constraints
- No gradients as decorative filler.
- No external assets or dependencies.

## Dark win critique
Priority/design hypotheses from the current dark-mode screenshot, not implemented changes.

1. **Proof card is a generic right card with no real photo.** The Polaroid metaphor is asserted, not shown. Fix: render an actual single-exposure proof surface (framed capture, caption strip, timestamp) so the card reads as a photograph, not a panel.
2. **Tracks are static and fail to express motion.** Stage dots sit inert, so the race metaphor is decorative. Fix: add directional motion cues (trail, leading edge, progress fill) that animate on replay and respect reduced motion.
3. **Six repeated "cancelled" labels.** Repetition reads as noise, not signal. Fix: collapse to one lane-level status with a count, or vary labels by stage so each carries distinct meaning.
4. **Tiny redundant stage legend disconnected from the track.** The legend duplicates on-track information and floats away from it. Fix: remove the legend and label stages in place, or bind the legend visually to the track it describes.
5. **Generic system clock/headline.** The header reads like a default OS widget. Fix: give the clock a motorsport timekeeper identity (mono, split-time styling) and a headline tied to the run, not a generic title.
6. **Starting gun says "configured test failed" instead of the real exception.** This hides the actual failure and breaks the "recorded, never inferred" promise. Fix: surface the real exception type/message with a safe public-fixture excerpt, never raw traceback.
7. **Long diff lines are cut off.** Truncation hides the change that matters. Fix: wrap or horizontally scroll diff lines with a clear affordance, keeping inline markers visible.
8. **Repeated `boltons/setutils.py` title between same-file hunks.** Redundant headers fragment one file into many. Fix: group same-file hunks under a single file header with hunk separators.
9. **Dense proof details compete with the hero.** Similar-sized type flattens hierarchy so nothing leads. Fix: establish a clear type scale — one dominant hero metric, supporting details stepped down.
10. **First-run board is visually empty with no demo pitch.** A blank track gives newcomers nothing to act on. Fix: add a lightweight demo/empty-state pitch (sample run or one-line invitation) that fills the board without faking data.
