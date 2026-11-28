"""L5: 360-degree walk-around -> damage intake sheet (engine, slot A).

Modules (kept import-light: nothing heavy is imported here):
- ``zones``: Spanish zone/damage vocabulary, parsing of RODI zone text, neighbours, diagram pins.
- ``frames``: video gate + streamed frame selection (sharpness, dedupe).
- ``vlm_schema`` + ``prompts/``: survey / detect / verify model schemas and prompts.
- ``orientation``: car left/right from image geometry.
- ``aggregate``: candidates -> clusters -> scored ``DamageItem``s, clean/unseen zones.
- ``evidence``: crops and artefact files under ``Settings.output_dir``.
- ``walkaround``: the orchestrator (``analyse_walkaround``, served by ``rodi.services``).
- ``diff``: check-in vs check-out comparison (``compare_walkarounds``, L5 extra).
"""

from __future__ import annotations

from rodi.damage.diff import compare_walkarounds
from rodi.damage.walkaround import analyse_walkaround

__all__ = ["analyse_walkaround", "compare_walkarounds"]
