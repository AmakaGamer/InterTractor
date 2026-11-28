---
paths:
  - "tests/**"
  - "rodi/**"
  - "eval/**"
---
# Testing

- **pytest**, layout `tests/<module>/test_*.py`, shared fixtures in `tests/conftest.py`, data in `tests/fixtures/`
  (synthetic or our own photos only; never RODI data).
- **Default suite is fast (< 30 s) and offline.** Markers (declared in `pyproject.toml`):
  - `slow`: > 2 s; excluded by default.
  - `llm`: calls the real API, costs money; excluded by default, run explicitly with `-m llm`.
  - `data`: needs `data/dataset/`; must `pytest.skip` when the folder is missing.
- **LLM in tests**: inject a `FakeLLMClient` returning recorded, schema-valid responses (`tests/fixtures/llm/*.json`).
  Test the failure paths too: timeout, rate limit, refusal, invalid JSON, schema mismatch.
- **Degraded-image factory** (`tests/fixtures/degrade.py`): blur, noise, dark, overexposed, glare spot, rotated,
  cropped, tiny, huge, corrupted bytes, wrong format, EXIF-rotated. Every image entry point gets at least
  blurred + corrupted + tiny cases asserting a flagged/unmeasurable result, not a crash.
- **Property-based tests** (`hypothesis`) for parsers and lookups (L1): round-trip, no crash on arbitrary strings.
- **Contract tests**: each level's output validates against `contracts.py`; golden JSON snapshots for
  `rodi/cli.py` on fixture inputs (update goldens deliberately, never blindly).
- **Evals are not unit tests**: `eval/l3_eval.py` and `eval/l5_eval.py` measure accuracy on labelled data and
  log results in `docs/experiments/`. Unit tests may assert an eval runs, not its score.
- **Never weaken an assertion to make a test pass.** A test exposing a real bug stays as
  `pytest.mark.xfail(strict=True, reason="<bug>")` and is reported.
- Assert behaviour, not implementation details; one concept per test; descriptive names
  (`test_dot_code_with_three_digit_week_is_rejected`).
- Coverage goal: ≥ 85% for `tyre/` and `contracts.py`; all public paths of `tread/` and `damage/`.
