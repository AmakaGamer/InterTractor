import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:rodi_vision/src/models/models.dart';
import 'package:rodi_vision/src/screens/review_screen.dart';
import 'package:rodi_vision/src/state/inspection_controller.dart';
import 'package:rodi_vision/src/state/upload_queue.dart';
import 'package:rodi_vision/src/theme/rodi_theme.dart';
import 'package:rodi_vision/src/widgets/car_tyre_map.dart';
import 'package:rodi_vision/src/widgets/tyre_card.dart';
import 'package:rodi_vision/src/widgets/traffic_light.dart';

import 'fakes/fake_capture_service.dart';
import 'fakes/fake_queue_store.dart';
import 'fakes/fake_rodi_api.dart';

const _fast = Duration(milliseconds: 10);

TyreCodeResult _code() => const TyreCodeResult(
  status: ResultStatus.ok,
  needsVerification: false,
  flags: [],
  origin: Origin.auto,
  confidence: 0.9,
  spec: TyreSpec(raw: '205/55 R16', normalized: '205/55 R16'),
);

TreadResult _tread() => const TreadResult(
  status: ResultStatus.ok,
  needsVerification: false,
  flags: [],
  origin: Origin.auto,
  category: TreadCategory.ok,
  zones: [],
);

void main() {
  group('reviewShotMark', () {
    test('a usable result is done whatever the queue says', () {
      expect(
        reviewShotMark(
          usableResult: true,
          pending: const PendingSlot(SlotProgress.failed),
        ),
        ShotMark.done,
      );
    });

    test('maps queue progress when there is no result', () {
      ShotMark mark(SlotProgress p) =>
          reviewShotMark(usableResult: false, pending: PendingSlot(p));
      expect(mark(SlotProgress.empty), ShotMark.empty);
      expect(mark(SlotProgress.processing), ShotMark.uploading);
      expect(mark(SlotProgress.failed), ShotMark.failed);
    });
  });

  test('traffic-light colours are the shared RODI status colours', () {
    expect(categoryColor(TreadCategory.ok), RodiColors.ok);
    expect(categoryColor(TreadCategory.plan), RodiColors.plan);
    expect(categoryColor(TreadCategory.change), RodiColors.change);
    expect(categoryColor(TreadCategory.illegal), RodiColors.illegal);
    expect(categoryColor(null), RodiColors.unknown);
  });

  testWidgets('review shows the car overview and the tyre cards', (t) async {
    final api = FakeRodiApi();
    final controller = InspectionController(
      api: api,
      queue: UploadQueue(
        api: api,
        store: FakeQueueStore(),
        backoff: const [_fast],
        pollInterval: _fast,
      ),
      capture: FakeCaptureService(videoPath: 'cam/walk.mp4'),
      imageProcessor: FakeImageProcessor(),
    );
    await controller.queue.reset('insp-1');
    controller.onInspection(
      Inspection(
        inspectionId: 'insp-1',
        vehicle: const Vehicle(),
        tyres: [
          TyreInspection(
            position: TyrePosition.fl,
            sidewall: _code(),
            tread: _tread(),
          ),
          const TyreInspection(position: TyrePosition.fr),
          const TyreInspection(position: TyrePosition.rl),
          const TyreInspection(position: TyrePosition.rr),
        ],
      ),
    );
    await t.pumpWidget(
      MaterialApp(
        theme: rodiLightTheme,
        home: ReviewScreen(controller: controller, onFinalize: () {}),
      ),
    );
    await t.pumpAndSettle();

    final map = t.widget<CarTyreMap>(find.byKey(const Key('reviewCarMap')));
    expect(map.dark, isFalse);
    expect(map.wheels[TyrePosition.fl]?.sidewall, ShotMark.done);
    expect(map.wheels[TyrePosition.fl]?.tread, ShotMark.done);
    expect(map.wheels[TyrePosition.fr]?.sidewall, ShotMark.empty);
    expect(find.text('1 de 4 neumáticos completos'), findsOneWidget);
    expect(find.byKey(const Key('tyre-FL')), findsOneWidget);
    // Degraded input: tyres without results and without a photo say so and offer manual entry, no crash.
    expect(find.byKey(const Key('sidewall-pending-text')), findsWidgets);
    expect(find.byKey(const Key('sidewall-manual')), findsWidgets);
    expect(find.byKey(const Key('tyreToggle-FL')), findsOneWidget);
    controller.dispose();
  });
}
