---
paths:
  - "**/*.py"
---
# Python standards

- **Python ≥ 3.11**, full type hints, `mypy --strict` clean on `rodi/`. `from __future__ import annotations` in every module.
- **Boundaries use Pydantic v2 models from `rodi/contracts.py`**; internal values may be frozen `dataclass`es.
  Never pass raw dicts across module boundaries.
- **Units in names**: `depth_mm`, `width_px`, `rim_in`, `elapsed_s`, `mm_per_px`. Round only when serialising
  (mm → 1 decimal). Never mix px and mm in one variable.
- **Errors**: domain hierarchy in `rodi.errors` (`RodiError` → `InputQualityError`, `ExternalServiceError`,
  `ContractError`). No bare `except`; `except Exception` only at process boundaries (API handler, per-element loop in
  `rodi/cli.py`) and always with `logger.exception(...)`.
- **Logging**, not `print` (CLI entry points may print their final output). `logger = logging.getLogger(__name__)`.
  Never log secrets, base64 images, full LLM prompts with images, or licence plates.
- **Config** from `rodi.config.Settings` (pydantic-settings, env vars). No hardcoded paths, model ids or thresholds;
  thresholds live in named constants with a comment saying where the value comes from (spec, calibration, guess).
- **Determinism**: seed every RNG; stable ordering in outputs (sort by position/zone/time); same input → same JSON.
- **Performance**: NumPy/OpenCV vectorised ops, no per-pixel Python loops; stream video frames, never load a whole
  video; downscale before heavy processing; cache expensive pure results keyed by content hash.
- **Small pure functions** (≲ 40 lines), I/O at the edges. Public functions get a 1–3 line docstring stating units
  and failure behaviour. No commented-out code, no dead code.
- **Dependencies**: prefer stdlib, numpy, opencv-python-headless, pillow, pydantic. A new dependency must be added to
  `pyproject.toml` (owner A) and justified in the plan.
