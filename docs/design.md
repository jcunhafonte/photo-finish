# Photo Finish — Design Spec

An original motorsport timekeeper for test repair. OKLCH Yellow is the default palette: neutral with bright yellow fills and ochre for light-theme text and lines. Alternate palettes are `?palette=yellow`, `?palette=darkroom`, `?palette=mono` (neutral and blue-violet), and `?palette=track` (navy and orange); light mode uses paper on those alternates. Labels and marker shapes act as non-color lane cues, and contextual diff changes appear as tinted rows with stronger inline markers. System sans/mono only. 8px rhythm. 64px header, then run board, Polaroid-like verified proof, bottom film strip.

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

## Constraints
- No gradients as decorative filler.
- No external assets or dependencies.
