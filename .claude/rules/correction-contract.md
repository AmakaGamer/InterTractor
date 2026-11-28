---
paths:
  - "rodi/cli.py"
  - "rodi/contracts.py"
  - "tests/**/test_contract*.py"
  - "tests/**/test_cli*.py"
---
# Correction script contract (levels 1–3 are auto-graded by it) — D-004

- Entry point: **`python -m rodi.cli <level> <images...>`** → one JSON per element (exact flags as implemented
  in `rodi/cli.py`; keep `--help` accurate).
- `rodi/contracts.py` (Pydantic) is the single interface. The CLI serialises from these models. If RODI's required
  JSON differs, write an **adapter in `rodi/cli.py`**; don't reshape the models (D-004). Any contract change needs
  a new `D-NNN` in `docs/DECISIONS.md` plus a heads-up to the team.
- RODI gave us full freedom on formats: the I/O we chose is **D-018** (canonical `testset/` layout, `all` run,
  `results.csv`, built-in scoring). D-010 input rules stay valid as a superset.

## Behaviour
- One output JSON per element (L1: one per input string; L2: one per image; L3: one per tyre, with the grouping
  rule from `docs/capture-protocol.md`) plus a summary.
- **Never crash on one bad element**: that element gets `status: "error"` and a message; exit code 0. Non-zero only
  for an invalid invocation.
- Deterministic: sorted keys, fixed rounding (mm → 1 decimal), timestamps only in `meta`.

## Element shape (simplified view; the real JSON is the contract model, D-009/D-018)
```json
{
  "schema_version": "1.0", "level": 3, "element_id": "tyre_FL",
  "status": "ok | low_confidence | unmeasurable | error",
  "result": { "inner_mm": 4.8, "centre_mm": 5.0, "outer_mm": 4.6, "min_mm": 4.6, "category": "ok" },
  "confidence": 0.82, "needs_verification": false, "flags": ["glare"], "error": null,
  "meta": { "method": "coin_reference", "model": null, "prompt_version": null, "elapsed_s": 3.1 }
}
```
- L1/L2 `result`: `raw`, `width_mm`, `aspect_ratio`, `construction`, `rim_in`, `load_index`, `load_kg`,
  `speed_symbol`, `speed_kmh`, `dot_week`, `dot_year`, `age_years`, `extras` (e.g. `["XL", "M+S"]`); unknown → `null`.
- L3 `category` ∈ `illegal | change | plan | ok` (< 1.6 · 1.6–3 · 3–4 · ≥ 4 mm).
- Keys never change meaning; additions are optional fields; a breaking change bumps `schema_version`.
