---
paths:
  - "rodi/**"
  - "eval/**"
---
# Robustness and uncertainty (photos are messy, results must be honest)

## Input gate (every image/video entry point)
1. Decode safely: EXIF transpose, HEIC via `pillow-heif`, reject corrupt bytes with `InputQualityError`.
2. Limits: max upload size, min resolution, max resolution (downscale, don't reject).
3. Quality report computed once and passed along: sharpness (Laplacian variance), exposure (histogram clipping),
   glare ratio, framing (expected object found?). Each failed check adds a `QualityFlag`, not an exception.

## Result shape (every measurement)
`value | None` · `confidence ∈ [0, 1]` · `status: ok | low_confidence | unmeasurable | error` · `flags: list[QualityFlag]`
· `method: str` · `needs_verification: bool`. The shared models live in `contracts.py`.
- **Never fabricate**: no default depth, no guessed DOT year. Unusable input → `value=None`, `status="unmeasurable"`,
  a human-readable reason → the UI offers manual entry (the spec allows it: that level scores 0, others still score).
- **Confidence is computed from evidence** (agreement between methods/frames/reads, fit residuals, quality flags) and
  calibrated on our labelled data. A hardcoded constant confidence is a bug.
- **Decision boundaries**: if the uncertainty interval crosses a traffic-light threshold (1.6 / 3 / 4 mm), keep the
  point-estimate colour but set `needs_verification=True`. For legality (< 1.6 mm) err on the safe side in the wording.
- **Never silently clamp or repair** a value; if you clamp (e.g. depth to 0–10 mm), add a flag.

## Failure isolation
- One bad photo/tyre/frame never fails the whole job: return partial results plus per-element error objects.
- External calls (LLM, video decode): timeout, retry only transient errors with backoff, then degrade to the
  non-LLM path or `unmeasurable`. Record which path produced the value in `method`.
- When two independent methods exist, combine them and use their disagreement as an uncertainty signal.

## Determinism and traceability
- Same inputs → identical JSON (seeded, sorted, cached LLM responses).
- Every result can be traced: `method`, model id, prompt version, input hash, timestamps in `meta`.
