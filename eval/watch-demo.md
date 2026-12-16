# watch-demo: VM experiment results

This document records a single experiment run on a VM against the
packaged demo. It is a demonstration of the `photo-finish watch`
workflow, not a benchmark of general performance.

## Setup

- Ten fresh copies of the packaged demo were used, one per trial.
- Each trial made a single atomic source save that changed the
  discount line in `apply_discount()` from `-` to `+`:

  ```python
  return max(price_cents - discount_cents, 0)
  ```

  became

  ```python
  return max(price_cents + discount_cents, 0)
  ```

- Timings were measured from the successful rename (the atomic save)
  to the terminal GREEN output.

## Results

- **10/10 green.** All ten trials reached a green result on fresh
  copies of the packaged demo.
- **All ten verified patches printed**, and the source remained the
  mutant after each run (the watcher did not edit the source).

### Save-to-terminal GREEN

- p50: 3.552s
- p90 (nearest-rank): 4.033s
- max: 8.744s

### Internal observed-save to verified gate

- p50: 3.451s
- p90: 3.932s

### Cost

- $0.0396, the sum of the rounded displayed USD amounts.
- This figure is **modeled, not an invoice**.

## Caveats

- This is an easy demo, not a measure of general performance.
- Results reflect a single VM experiment and should not be
  extrapolated.

## Reproduce

Run the packaged demo:

```bash
demo/watch-demo.sh
```
