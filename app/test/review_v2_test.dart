import 'dart:async';
import 'dart:typed_data';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:rodi_vision/src/api/rodi_api.dart' show TyreShotKind;
import 'package:rodi_vision/src/l10n/strings.dart';
import 'package:rodi_vision/src/models/models.dart';
import 'package:rodi_vision/src/screens/review_screen.dart';
import 'package:rodi_vision/src/state/inspection_controller.dart';
import 'package:rodi_vision/src/state/queue_store.dart';
import 'package:rodi_vision/src/state/upload_queue.dart';
import 'package:rodi_vision/src/theme/rodi_theme.dart';
import 'package:rodi_vision/src/widgets/tyre_loader.dart';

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
  spec: TyreSpec(raw: '205/55 R16 91V', normalized: '205/55 R16 91V'),
);

TreadResult _tread({
  bool verify = false,
  List<Flag> flags = const [],
  TreadCategory category = TreadCategory.ok,
}) => TreadResult(
  status: ResultStatus.ok,
  needsVerification: verify,
  flags: flags,
  origin: Origin.auto,
  category: category,
  zones: [
    for (final (z, mm) in [
      (TreadZone.inner, 4.6),
      (TreadZone.centre, 5.2),
      (TreadZone.outer, 4.9),
    ])
      ZoneDepth(
        zone: z,
        status: ResultStatus.ok,
        depthMm: mm,
        category: category,
      ),
  ],
);

const _unmeasured = TreadResult(
  status: ResultStatus.unmeasurable,
  needsVerification: true,
  flags: [],
  origin: Origin.auto,
  zones: [],
  reason: 'No se ve la banda',
);

DamageItem _damage({List<Evidence> evidence = const []}) => DamageItem(
  damageId: 'd1',
  number: 1,
  descriptionEs: 'Arañazo en puerta',
  zone: const CarZone(part: 'door', detailEs: 'Puerta delantera izq.'),
  status: DamageStatus.pendingVerification,
  review: ReviewDecision.unreviewed,
  origin: Origin.auto,
  evidence: evidence,
);

Inspection _inspection({
  required Map<TyrePosition, TyreInspection> tyres,
  List<DamageItem> damages = const [],
}) => Inspection(
  inspectionId: 'insp-1',
  vehicle: const Vehicle(),
  tyres: [
    for (final p in [
      TyrePosition.fl,
      TyrePosition.fr,
      TyrePosition.rl,
      TyrePosition.rr,
    ])
      tyres[p] ??
          TyreInspection(position: p, sidewall: _code(), tread: _tread()),
  ],
  walkaround: WalkaroundResult(
    status: ResultStatus.ok,
    needsVerification: damages.isNotEmpty,
    flags: const [],
    origin: Origin.auto,
    damages: damages,
    cleanZones: const [],
    unseenZones: const [],
  ),
);

QueueItem _item(UploadState state, {double? progress, bool video = false}) =>
    QueueItem(
      id: 'q-${state.name}-${progress ?? 0}',
      inspectionId: 'insp-1',
      slotId: video ? 'walkaround' : 'fl-sidewall',
      isVideo: video,
      state: state,
    )..progress = progress;

void main() {
  late FakeRodiApi api;
  late InspectionController controller;

  setUp(() async {
    api = FakeRodiApi();
    controller = InspectionController(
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
  });

  tearDown(() => controller.dispose());

  Future<void> pumpReview(WidgetTester t) async {
    t.view.physicalSize = const Size(800, 4000);
    t.view.devicePixelRatio = 1;
    addTearDown(t.view.reset);
    await t.pumpWidget(
      MaterialApp(
        theme: rodiLightTheme,
        home: ReviewScreen(controller: controller, onFinalize: () {}),
      ),
    );
    await t.pump(const Duration(milliseconds: 400));
  }

  String hint(WidgetTester t) => t
      .widget<Text>(
        find.descendant(
          of: find.byKey(const Key('review-hint')),
          matching: find.byType(Text),
        ),
      )
      .data!;

  group('banner', () {
    testWidgets('counts every point to check: tyres and damages', (t) async {
      controller.onInspection(
        _inspection(
          tyres: {
            TyrePosition.fl: TyreInspection(
              position: TyrePosition.fl,
              sidewall: _code(),
              tread: _unmeasured,
            ),
            TyrePosition.fr: TyreInspection(
              position: TyrePosition.fr,
              sidewall: _code(),
              tread: _tread(
                verify: true,
                flags: const [Flag(code: 'glare')],
                category: TreadCategory.plan,
              ),
            ),
          },
          damages: [_damage()],
        ),
      );
      await pumpReview(t);
      expect(hint(t), Strings.nextVerify(3));
      expect(hint(t), contains('3 puntos'));
      // One banner only.
      expect(find.byKey(const Key('review-hint')), findsOneWidget);
    });

    testWidgets('says all is done when nothing is left to check', (t) async {
      controller.onInspection(_inspection(tyres: {}));
      await pumpReview(t);
      expect(hint(t), Strings.nextDone);
      expect(find.byKey(const Key('summaryDone')), findsOneWidget);
      expect(find.text(Strings.allSent), findsOneWidget);
    });
  });

  group('inline fix', () {
    testWidgets('unmeasured tread: reason and manual entry in the row', (
      t,
    ) async {
      controller.onInspection(
        _inspection(
          tyres: {
            TyrePosition.fl: TyreInspection(
              position: TyrePosition.fl,
              sidewall: _code(),
              tread: _unmeasured,
            ),
          },
        ),
      );
      await pumpReview(t);
      expect(find.text('No se ve la banda'), findsOneWidget);
      // The action is reachable without opening the row.
      await t.tap(find.byKey(const Key('enterDepths')));
      await t.pumpAndSettle();
      expect(find.byKey(const Key('depthsSave')), findsOneWidget);
    });

    testWidgets('a flagged reading offers Editar with the reason', (t) async {
      controller.onInspection(
        _inspection(
          tyres: {
            TyrePosition.fr: TyreInspection(
              position: TyrePosition.fr,
              sidewall: _code(),
              tread: _tread(
                verify: true,
                flags: const [Flag(code: 'glare')],
                category: TreadCategory.plan,
              ),
            ),
          },
        ),
      );
      await pumpReview(t);
      expect(find.text(Strings.flagGlare), findsOneWidget);
      // Colour is never alone: the badge says the word and has an icon.
      expect(find.text(Strings.treadPlan), findsOneWidget);
      expect(find.byIcon(Icons.schedule), findsOneWidget);
      await t.tap(find.byKey(const Key('editDepths')));
      await t.pumpAndSettle();
      expect(find.byKey(const Key('depthsSave')), findsOneWidget);
    });

    testWidgets('rows without a problem have no fix box', (t) async {
      controller.onInspection(_inspection(tyres: {}));
      await pumpReview(t);
      expect(find.byKey(const Key('enterDepths')), findsNothing);
      expect(find.byKey(const Key('editDepths')), findsNothing);
      expect(find.byKey(const Key('enterTyreCode')), findsNothing);
      // Worst zone first in the one-line summary: 4,6 · 5,2 · 4,9.
      expect(
        find.text('4,6 · 5,2 · 4,9 mm', findRichText: true),
        findsNWidgets(4),
      );
    });
  });

  group('processing', () {
    testWidgets('no results yet: the wheel loader with the real progress', (
      t,
    ) async {
      api.scriptJob('job-1', [
        Job(
          jobId: 'job-1',
          kind: JobKind.sidewall,
          state: JobState.running,
          progress: 0.5,
          inspectionId: 'insp-1',
        ),
      ]);
      unawaited(
        controller.queue.enqueuePhoto(
          slotId: 'fl-sidewall',
          position: TyrePosition.fl,
          kind: TyreShotKind.sidewall,
          jpegBytes: Uint8List.fromList([1, 2, 3]),
        ),
      );
      await pumpReview(t);
      await t.pump(const Duration(milliseconds: 200));
      expect(find.byKey(const Key('reviewLoading')), findsOneWidget);
      expect(find.byType(TyreLoadingView), findsOneWidget);
      expect(find.text(Strings.loadingTitle), findsOneWidget);
      for (final step in Strings.loadingSteps) {
        expect(find.text(step), findsOneWidget);
      }
      expect(find.byKey(const Key('tyre-FL')), findsNothing);
      expect(find.byKey(const Key('finalize')), findsNothing);
      expect(find.byKey(const Key('summaryPending')), findsOneWidget);
      // Real progress, not an endless loop: the loader reports a percentage.
      expect(find.textContaining('%'), findsOneWidget);
      // Results arrive: rows replace the loader.
      controller.onInspection(_inspection(tyres: {}));
      for (var i = 0; i < 10; i++) {
        await t.pump(const Duration(milliseconds: 100)); // cross-fade finishes
      }
      expect(find.byKey(const Key('tyre-FL')), findsOneWidget);
      expect(find.byKey(const Key('reviewLoading')), findsNothing);
      await t.pumpWidget(const SizedBox());
      await t.pump(const Duration(seconds: 1));
    });

    test('progress is the finished fraction of the queue', () {
      expect(reviewProgress(const []), isNull);
      expect(
        reviewProgress([_item(UploadState.done), _item(UploadState.waiting)]),
        0.5,
      );
      expect(
        reviewProgress([_item(UploadState.done), _item(UploadState.failed)]),
        1.0,
      );
      expect(
        reviewProgress([_item(UploadState.processing, progress: 0.5)]),
        0.75,
      );
      expect(reviewProgress([_item(UploadState.uploading)]), 0.25);
    });

    test('the loading step follows sending then the overall progress', () {
      final sending = [_item(UploadState.uploading)];
      expect(reviewLoadingStep(sending, reviewProgress(sending)), 0);
      final reading = [_item(UploadState.processing, progress: 0)];
      expect(reviewLoadingStep(reading, reviewProgress(reading)), 3);
      final almost = [_item(UploadState.done)];
      expect(
        reviewLoadingStep(almost, reviewProgress(almost)),
        Strings.loadingSteps.length - 1,
      );
      expect(reviewLoadingStep(const [], null), 0);
    });
  });

  group('bodywork', () {
    testWidgets(
      'a damage with evidence loads its photo and shows zone and time',
      (t) async {
        controller.onInspection(
          _inspection(
            tyres: {},
            damages: [
              _damage(
                evidence: const [
                  Evidence(timestampS: 34, frameRef: 'f.jpg', cropRef: 'c.jpg'),
                ],
              ),
            ],
          ),
        );
        await pumpReview(t);
        await t.pump(const Duration(milliseconds: 400));
        expect(api.calls, contains('getArtifact c.jpg'));
        expect(find.byKey(const Key('damagePhoto-d1')), findsOneWidget);
        expect(find.text('Puerta delantera izq. · vídeo 0:34'), findsOneWidget);
        expect(find.text(Strings.bodyworkSection), findsOneWidget);
      },
    );

    testWidgets('a damage without evidence shows a placeholder, no crash', (
      t,
    ) async {
      controller.onInspection(_inspection(tyres: {}, damages: [_damage()]));
      await pumpReview(t);
      expect(find.byKey(const Key('damagePhotoPlaceholder')), findsOneWidget);
      expect(api.calls.where((c) => c.startsWith('getArtifact')), isEmpty);
    });

    testWidgets(
      'compare link appears only with onCompare and a usable walk-around',
      (t) async {
        controller.onInspection(_inspection(tyres: {}));
        t.view.physicalSize = const Size(800, 4000);
        t.view.devicePixelRatio = 1;
        addTearDown(t.view.reset);
        var opened = 0;
        await t.pumpWidget(
          MaterialApp(
            theme: rodiLightTheme,
            home: ReviewScreen(
              controller: controller,
              onFinalize: () {},
              onCompare: () => opened++,
            ),
          ),
        );
        await t.pump(const Duration(milliseconds: 400));
        expect(find.text(Strings.diffLinkTitle), findsOneWidget);
        await t.tap(find.byKey(const Key('openDiff')));
        expect(opened, 1);
      },
    );
  });
}
