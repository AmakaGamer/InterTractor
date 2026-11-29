import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:rodi_vision/main.dart';
import 'package:rodi_vision/src/api/api_client.dart';
import 'package:rodi_vision/src/models/models.dart';
import 'package:rodi_vision/src/report/sharer.dart';
import 'package:rodi_vision/src/screens/intake_screen.dart';
import 'package:rodi_vision/src/state/inspection_controller.dart';
import 'package:rodi_vision/src/state/upload_queue.dart';

import 'fakes/capture_helpers.dart';
import 'fakes/fake_capture_service.dart';
import 'fakes/fake_queue_store.dart';
import 'fakes/fake_rodi_api.dart';
import 'fakes/intake_fixtures.dart';
import 'fakes/report_fixtures.dart';

const _fast = Duration(milliseconds: 10);

/// Instruction in the single banner at the top of the review screen.
String _hint(WidgetTester t) => t
    .widget<Text>(
      find.descendant(
        of: find.byKey(const Key('review-hint')),
        matching: find.byType(Text),
      ),
    )
    .data!;

TyreCodeResult _code(String text) => TyreCodeResult(
  status: ResultStatus.ok,
  needsVerification: false,
  flags: const [],
  origin: Origin.auto,
  confidence: 0.9,
  spec: TyreSpec(raw: text, normalized: text),
);

TreadResult _tread(double mm, {Origin origin = Origin.auto}) => TreadResult(
  status: ResultStatus.ok,
  needsVerification: false,
  flags: const [],
  origin: origin,
  category: TreadCategory.ok,
  zones: [
    for (final z in [TreadZone.inner, TreadZone.centre, TreadZone.outer])
      ZoneDepth(
        zone: z,
        status: ResultStatus.ok,
        depthMm: mm,
        category: TreadCategory.ok,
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

DamageItem _damage(String id, int n) => DamageItem(
  damageId: id,
  number: n,
  descriptionEs: 'Arañazo $n',
  zone: const CarZone(part: 'door'),
  status: DamageStatus.pendingVerification,
  review: ReviewDecision.unreviewed,
  origin: Origin.mock,
  evidence: const [],
);

Inspection _results({TreadResult? flTread}) => Inspection(
  inspectionId: 'insp-1',
  vehicle: const Vehicle(),
  tyres: [
    for (final p in [
      TyrePosition.fl,
      TyrePosition.fr,
      TyrePosition.rl,
      TyrePosition.rr,
    ])
      TyreInspection(
        position: p,
        sidewall: _code('205/55 R16 91V'),
        tread: p == TyrePosition.fl ? (flTread ?? _unmeasured) : _tread(5),
      ),
  ],
  walkaround: WalkaroundResult(
    status: ResultStatus.ok,
    needsVerification: true,
    flags: const [],
    origin: Origin.mock,
    damages: [_damage('d1', 1), _damage('d2', 2)],
    cleanZones: const [],
    unseenZones: const [],
  ),
);

void main() {
  late FakeRodiApi api;
  late FakeCaptureService capture;
  late FakeQueueStore store;

  setUp(() {
    api = FakeRodiApi();
    capture = FakeCaptureService(videoPath: 'cam/walk.mp4');
    store = FakeQueueStore();
  });

  Future<void> pumpFor(WidgetTester t, [int ms = 600]) async {
    for (var i = 0; i < ms ~/ 50; i++) {
      await t.pump(const Duration(milliseconds: 50));
    }
  }

  Job jobOf(String id, JobState state) => Job(
    jobId: id,
    kind: JobKind.tread,
    state: state,
    progress: state == JobState.done ? 1 : 0.5,
    inspectionId: 'insp-1',
  );

  /// Jobs stay `running` until [finish] (the fake otherwise completes them within a few polls).
  void holdJobs() {
    for (var i = 1; i <= 14; i++) {
      api.scriptJob('job-$i', [jobOf('job-$i', JobState.running)]);
    }
  }

  /// Server finishes processing: [result] becomes the inspection the app re-reads.
  Future<void> finish(WidgetTester t, Inspection result) async {
    api.inspection = result;
    for (var i = 1; i <= 14; i++) {
      api.scriptJob('job-$i', [jobOf('job-$i', JobState.done)]);
    }
    await pumpFor(t, 2000);
  }

  Future<void> runToReview(
    WidgetTester t, {
    void Function()? afterVehicle,
    PdfCleaner? clearStaged,
  }) async {
    holdJobs();
    t.view.physicalSize = const Size(800, 6000);
    t.view.devicePixelRatio = 1;
    addTearDown(t.view.reset);
    await t.pumpWidget(
      RodiVisionApp(
        apiFactory: (_) => api,
        clearStaged: clearStaged ?? () async {},
        // Built inside the test body: queue futures must live in the fake-async zone.
        controllerFactory: (a) async => InspectionController(
          api: a,
          queue: UploadQueue(
            api: a,
            store: store,
            backoff: const [_fast],
            pollInterval: _fast,
          ),
          capture: capture,
          imageProcessor: FakeImageProcessor(),
        ),
      ),
    );
    await t.tap(find.text('Continuar'));
    await pumpFor(t, 200);
    await t.tap(find.byKey(const Key('vehicleSkip'))); // empty vehicle form
    await pumpFor(t, 200);
    afterVehicle?.call();
    await takeAllPhotos(t);
    await t.tap(find.byKey(const Key('record-toggle')));
    await t.pump();
    await t.pump(const Duration(seconds: 1));
    await t.tap(find.byKey(const Key('record-toggle')));
    await pumpFor(t, 100);
  }

  Finder inTyre(String pos, String key) => find.descendant(
    of: find.byKey(Key('tyre-$pos')),
    matching: find.byKey(Key(key)),
  );

  Finder inDamage(String id, String key) => find.descendant(
    of: find.byKey(Key('damage-$id')),
    matching: find.byKey(Key(key)),
  );

  Future<void> teardown(WidgetTester t) async {
    await t.pumpWidget(const SizedBox());
    await t.pump(const Duration(seconds: 2));
  }

  testWidgets(
    'intake shortcut appears with a walk-around result and opens the sheet; report card too',
    (t) async {
      api.intake = intakeFixture();
      api.reports[ReportLang.es] = reportFixture(ReportLang.es);
      await runToReview(t);
      expect(find.byKey(const Key('openIntake')), findsNothing);
      await finish(t, _results());
      await t.ensureVisible(find.byKey(const Key('openIntake')));
      await t.tap(find.byKey(const Key('openIntake')));
      await pumpFor(t, 300);
      expect(find.byType(IntakeScreen), findsOneWidget);
      expect(api.calls, contains('getIntake'));
      await t.tap(find.byTooltip('Back').last);
      await pumpFor(t, 300);

      await t.tap(find.byKey(const Key('finalize')));
      await pumpFor(t, 400);
      expect(find.byKey(const Key('intakeCard')), findsOneWidget);
      await t.tap(find.byKey(const Key('intakeCard')));
      await pumpFor(t, 300);
      expect(find.byKey(const Key('intakeRow-1')), findsOneWidget);
      await teardown(t);
    },
  );

  testWidgets('finalize stays enabled while only the video is processing', (
    t,
  ) async {
    await runToReview(t);
    api.inspection = _results();
    for (var i = 1; i <= 8; i++) {
      api.scriptJob('job-$i', [jobOf('job-$i', JobState.done)]);
    }
    await pumpFor(t, 1500); // photos done, job-9 (video) still running
    expect(find.byKey(const Key('pendingWarning')), findsNothing);
    expect(find.byKey(const Key('videoPendingWarning')), findsOneWidget);
    expect(
      t.widget<FilledButton>(find.byKey(const Key('finalize'))).onPressed,
      isNotNull,
    );
    await teardown(t);
  });

  testWidgets('finalize is blocked while the video is still uploading', (
    t,
  ) async {
    final hold = Completer<void>();
    api.holdVideoUpload = hold;
    await runToReview(t);
    api.inspection = _results();
    for (var i = 1; i <= 8; i++) {
      api.scriptJob('job-$i', [jobOf('job-$i', JobState.done)]);
    }
    await pumpFor(t, 1500); // photos done, video still on the wire
    expect(find.byKey(const Key('pendingWarning')), findsOneWidget);
    expect(
      t.widget<FilledButton>(find.byKey(const Key('finalize'))).onPressed,
      isNull,
    );
    hold.complete();
    await pumpFor(
      t,
      500,
    ); // video reached the server; its analysis may still run
    expect(
      t.widget<FilledButton>(find.byKey(const Key('finalize'))).onPressed,
      isNotNull,
    );
    await teardown(t);
  });

  testWidgets(
    'capture to review: processing, results, manual tread, damage reject, finalize',
    (t) async {
      await runToReview(t);
      // Jobs have not produced results yet and nothing failed: the wheel loader, no rows, no Finalizar yet.
      expect(find.byKey(const Key('reviewLoading')), findsOneWidget);
      expect(find.text('Leyendo los neumáticos'), findsOneWidget);
      expect(find.byKey(const Key('tyre-FL')), findsNothing);
      expect(find.byKey(const Key('finalize')), findsNothing);
      expect(find.byKey(const Key('summaryPending')), findsOneWidget);

      await finish(t, _results());
      expect(api.uploads.length, 9);
      expect(find.byKey(const Key('reviewLoading')), findsNothing);
      expect(find.text('3 de 4 neumáticos completos'), findsOneWidget);
      expect(_hint(t), contains('3 puntos'));
      expect(find.byKey(const Key('damage-d1')), findsOneWidget);
      expect(
        t.widget<FilledButton>(find.byKey(const Key('finalize'))).onPressed,
        isNotNull,
      );

      // Manual tread: PUT, then the returned inspection replaces the card content.
      await t.tap(inTyre('FL', 'enterDepths'));
      await pumpFor(t, 200);
      await t.enterText(find.byKey(const Key('depthInner')), '4,5');
      await t.enterText(find.byKey(const Key('depthCentre')), '5');
      await t.enterText(find.byKey(const Key('depthOuter')), '4.8');
      api.inspection = _results(flTread: _tread(4.8, origin: Origin.manual));
      await t.tap(find.byKey(const Key('depthsSave')));
      await pumpFor(t, 300);
      expect(api.calls, contains('putTread FL'));
      expect(
        find.byKey(const Key('depthsSave')),
        findsNothing,
        reason: 'sheet closed',
      );
      expect(find.text('4 de 4 neumáticos completos'), findsOneWidget);

      // Damage reject goes through PATCH; the tile shows the decision at once.
      await t.tap(inDamage('d1', 'rejectDamage'));
      await pumpFor(t, 200);
      expect(api.calls, contains('patchDamage d1 rejected'));
      expect(find.text('Rechazado'), findsOneWidget);
      expect(_hint(t), contains('el punto marcado'));

      api.reports[ReportLang.es] = reportFixture(ReportLang.es);
      await t.tap(find.byKey(const Key('finalize')));
      await pumpFor(t, 1000);
      expect(
        find.text('Informe para el cliente'),
        findsOneWidget,
        reason: 'the customer report opens first',
      );
      expect(find.text('Eje trasero: Cambiar'), findsOneWidget);
      await t.tap(find.byKey(const Key('newInspection')));
      await pumpFor(t, 1000);
      expect(
        find.byKey(const Key('vehicleSkip')),
        findsOneWidget,
        reason: 'back to a fresh vehicle screen',
      );
      await teardown(t);
    },
  );

  testWidgets(
    'report back to review keeps the in-progress prompt; Finalizar reopens the report; '
    'Nueva inspección clears staged PDFs',
    (t) async {
      var cleared = 0;
      await runToReview(t, clearStaged: () async => cleared++);
      await finish(t, _results());
      api.reports[ReportLang.es] = reportFixture(ReportLang.es);

      await t.tap(find.byKey(const Key('finalize')));
      await pumpFor(t, 1000);
      expect(find.text('Informe para el cliente'), findsOneWidget);

      // Android back button: report -> review, state intact.
      await t.binding.handlePopRoute();
      await pumpFor(t, 500);
      expect(find.text('Informe para el cliente'), findsNothing);
      expect(find.byKey(const Key('finalize')), findsOneWidget);
      expect(find.byKey(const Key('tyre-FL')), findsOneWidget);
      expect(cleared, 0, reason: 'back is not a new inspection');

      // Finalizar again reopens the report.
      await t.tap(find.byKey(const Key('finalize')));
      await pumpFor(t, 1000);
      expect(find.text('Informe para el cliente'), findsOneWidget);
      await t.binding.handlePopRoute();
      await pumpFor(t, 500);

      // Review -> back to the vehicle screen -> start a new car: must still ask.
      await t.binding.handlePopRoute();
      await pumpFor(t, 500);
      if (find.byKey(const Key('leave-exit')).evaluate().isNotEmpty) {
        await t.tap(find.byKey(const Key('leave-exit')));
        await pumpFor(t, 500);
      }
      await t.tap(find.byKey(const Key('vehicleSkip')));
      await pumpFor(t, 500);
      expect(find.text('Ya hay una inspección en curso'), findsOneWidget);
      await t.tap(find.text('Continuar inspección'));
      await pumpFor(t, 500);

      // Finalizar, then Nueva inspección: clears the share folder.
      expect(find.byKey(const Key('finalize')), findsOneWidget);
      await t.tap(find.byKey(const Key('finalize')));
      await pumpFor(t, 1000);
      await t.tap(find.byKey(const Key('newInspection')));
      await pumpFor(t, 1000);
      expect(cleared, 1);
      expect(find.byKey(const Key('vehicleSkip')), findsOneWidget);
      await teardown(t);
    },
  );

  testWidgets('damage PATCH failure rolls back and tells the user', (t) async {
    await runToReview(t);
    await finish(t, _results());
    api.failNext([
      const ApiException('sin red', code: 'network', retryable: true),
    ]);
    await t.tap(inDamage('d2', 'confirmDamage'));
    await pumpFor(t, 200);
    expect(find.text('No se ha podido actualizar el daño.'), findsOneWidget);
    expect(find.text('Confirmado'), findsNothing);
    await teardown(t);
  });

  testWidgets(
    '422 on manual depths keeps the sheet open with the server message and the values',
    (t) async {
      await runToReview(t);
      await finish(t, _results());
      await t.tap(inTyre('FL', 'enterDepths'));
      await pumpFor(t, 200);
      await t.enterText(find.byKey(const Key('depthInner')), '3');
      await t.enterText(find.byKey(const Key('depthCentre')), '3');
      await t.enterText(find.byKey(const Key('depthOuter')), '3');
      api.failNext([
        const ApiException(
          'Profundidad fuera de rango',
          statusCode: 422,
          code: 'validation',
        ),
      ]);
      await t.tap(find.byKey(const Key('depthsSave')));
      await pumpFor(t, 200);
      expect(find.text('Profundidad fuera de rango'), findsOneWidget);
      expect(
        find.byKey(const Key('depthsSave')),
        findsOneWidget,
        reason: 'sheet stays open',
      );
      expect(
        t
            .widget<TextFormField>(find.byKey(const Key('depthInner')))
            .controller!
            .text,
        '3',
      );
      await teardown(t);
    },
  );

  testWidgets('failed upload shows Reintentar and manual entry; retry succeeds', (
    t,
  ) async {
    // The first upload (FL sidewall) is rejected for good (415, not retryable).
    await runToReview(
      t,
      afterVehicle: () => api.failNext([
        const ApiException(
          'Formato no admitido',
          statusCode: 415,
          code: 'unsupported_media',
        ),
      ]),
    );
    await pumpFor(t, 300);
    expect(find.byKey(const Key('summaryFailed')), findsOneWidget);
    expect(inTyre('FL', 'sidewall-retry'), findsOneWidget);
    expect(inTyre('FL', 'sidewall-manual'), findsOneWidget);
    expect(find.text('Error al enviar'), findsWidgets);

    await t.tap(inTyre('FL', 'sidewall-retry'));
    await finish(t, _results());
    expect(inTyre('FL', 'sidewall-retry'), findsNothing);
    expect(find.byKey(const Key('summaryFailed')), findsNothing);
    await teardown(t);
  });
}
