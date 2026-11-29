---
paths:
  - "app/**"
---
# Rodi Vision UI design system (owner C, D-034)

The UI is the product the jury touches. Every screen follows this file; tokens live in `app/lib/src/theme/`.
Never hard-code a colour, radius, duration or text style in a screen: use `RodiColors`, `RodiSpace`, `RodiRadius`,
`RodiMotion` and `Theme.of(context).textTheme`.

## Brand palette (taken from RODI's challenge slides)
| Token | Hex | Use |
|---|---|---|
| `RodiColors.yellow` | `#F6D000` | the ONE accent: primary buttons, current step, shutter ring, progress. Text on it is always `ink`. |
| `RodiColors.ink` | `#1F1F22` | text on light, dark surfaces (camera chrome, app bars on dark), primary-button label |
| `RodiColors.graphite` | `#36373A` | raised surfaces on dark (panels over the camera) |
| `RodiColors.steel` | `#8E8E93` | secondary text on dark, disabled, "pending" outlines |
| `RodiColors.mist` | `#F3F3F4` | light page background |
| `RodiColors.white` | `#FFFFFF` | cards on light |
| status `ok / plan / change / illegal / unknown` | `#2E7D32 / #F9BE14 / #E66E00 / #B71C1C / #757575` | same as the PDF (`rodi/report/layout.py` `STATE_RGB`): app and report must match |
| `RodiColors.danger` / `success` | `#E03C31` / `#3BAA5C` | errors, failed uploads / done states (from the slides) |

Rules: yellow is never used for text on white (contrast 1.4:1) and never as a status colour; status always pairs
colour + icon/shape + word (colour-blind safe). Light theme for data screens (mist page, white cards, ink text);
dark theme (ink/graphite) for every camera screen.

## Type
Archivo (OFL, bundled in `app/assets/fonts/`, no network): display/headline w800 with tight tracking (-0.5),
titles w700, body w400/w500, labels w600 uppercase with +0.8 tracking for eyebrows ("PASO 3 DE 8"), like the slides.
Numbers that matter (depths, counters) use `fontFeatures: [FontFeature.tabularFigures()]`.

## Shape and space
4-pt grid (`RodiSpace.xs 4, s 8, m 12, l 16, xl 24, xxl 32`). Radius `RodiRadius.s 10` (chips), `m 16` (cards,
buttons), `l 24` (sheets, panels). Touch targets ≥ 48 dp, primary actions ≥ 56 dp tall, shutter 84 dp. One primary
(yellow) action per screen. Cards: white, radius 16, no heavy shadow (elevation 0 + 1 px `#E4E4E7` border).

## Motion (reactive, never decorative)
`RodiMotion.fast 150 ms` (press, chips), `base 250 ms` (state change, AnimatedSwitcher), `slow 450 ms` (panel/map
transitions), curve `Curves.easeOutCubic`; the current step pulses (1.4 s loop). Every capture gives feedback within
100 ms: shutter flash + `HapticFeedback.mediumImpact`, then the tyre on the car map fills. Respect
`MediaQuery.disableAnimations` (no pulse, instant transitions).

## Capture UX contract
- The car map (`CarTyreMap`) is the navigation: tap a wheel to shoot it; the next open wheel is chosen
  automatically; each wheel shows two marks (flanco, banda) and its upload state.
- A framing guide is drawn over the preview per shot kind (sidewall arc / tread frame with 3 zones) with one short
  instruction line. Never more than one sentence of text over the camera.
- Quality check (`LumaQualityGate`) warns, it does not block: "Repetir" is primary, "Usar igualmente" secondary
  (thresholds are guesses until measured on our photos).
- Spanish UI text only in `app/lib/src/l10n/strings.dart`. Keep existing widget `Key`s: tests depend on them.

## Done means
`flutter analyze` clean, `flutter test` green, a widget test per new widget state, and a screenshot on the phone
(or a golden) before claiming a visual change works.
