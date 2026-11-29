# Rodi Vision: receptionist app (Flutter, Android)

The phone is the camera and the screen; every computation runs on the backend (`rodi/api/`, see the root
`README.md`, section "Backend API and mobile app"). The app holds no API key and calls no AI service.

```bash
flutter pub get
flutter test                                                       # fake API, no phone needed
flutter run --dart-define=RODI_API_BASE=http://<laptop-ip>:8000    # phone in USB debugging mode
flutter build apk --debug --dart-define=RODI_API_BASE=http://<laptop-ip>:8000
```
Flutter ≥ 3.32 (Dart ≥ 3.8). The backend address can also be changed on the first screen. Plain HTTP works only in
debug builds (`android/app/src/debug/AndroidManifest.xml`, D-008).

## Code map
| Path | What |
|---|---|
| `lib/main.dart` | navigation, resume of an unfinished check-in |
| `lib/src/screens/` | connection → vehicle → capture (4 tyres) → video → review → report (L4) → intake sheet + signature (L5) |
| `lib/src/capture/` | in-app camera, shot plan (which photos per tyre), on-phone downscale, quality gate |
| `lib/src/state/` | `InspectionController` (ChangeNotifier) and the persisted upload queue (survives an app kill) |
| `lib/src/api/` | HTTP client for the API in `docs/CONTRACT.md` §5 |
| `lib/src/models/` | Dart mirrors of the `rodi/contracts.py` JSON |
| `lib/src/l10n/strings.dart` | every UI text (Spanish) |
| `test/` | widget and unit tests against `test/fakes/fake_rodi_api.dart` |

Decisions: D-008 (network), D-019 (capture flow), D-023 (L4 report), D-027 (L5 sheet and signature).
