---
paths:
  - "rodi/api.py"
  - "rodi/api/**"
  - "app/**"
  - "tests/api/**"
---
# API (FastAPI) and mobile app (Flutter) — stack per D-001, owner C

## Backend `rodi/api.py`
- Thin handlers: validate → call the domain function through `rodi/contracts.py` models → return a response model.
  No business logic in routes. Build on the mocks until the real module lands.
- Slow work (VLM, video) runs as a background job: `POST` returns a `job_id`; the app polls `GET /jobs/{id}`
  (or uses SSE). The receptionist never waits on a spinner to keep shooting photos.
- Every response carries per-element `status`, `confidence` and `needs_verification` straight from the domain result.
- Errors: typed JSON `{code, message, element_id}`; never stack traces; 413 for oversize, 415 for wrong type.
- Upload validation: size cap, MIME by magic bytes, server-generated filenames under `data/uploads/`.
- CORS/hosts limited to the demo network; settings from env; `/health` endpoint for the app.

## Flutter app `app/`
- Guided capture with an overlay per shot: FL/FR/RL/RR sidewall (size code, DOT) and tread (per
  `docs/capture-protocol.md`), then the 360° video. Progress bar and remaining shot count; target < 3 min total.
- On-device quality checks before upload (blur and brightness) → "retake" prompt; downscale on the device
  (long edge ≤ 2576 px) to keep uploads fast.
- Upload queue with retry, so a flaky connection never loses a photo; offline-tolerant state per vehicle.
- Plain HTTP to a laptop on the LAN is blocked by default on Android 9+ and iOS (ATS): use HTTPS, or add an explicit
  dev-only exception scoped to the demo host. No API keys in the app; it only talks to our backend.
- Every automatic value can be corrected by hand (manual-entry fallback is part of the spec). L5 items support
  one-tap confirm/reject before the PDF (D-006).
- Large touch targets, one primary action per screen, works one-handed; colour is never the only signal.
