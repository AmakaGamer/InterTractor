import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:rodi_vision/src/api/rodi_api.dart';
import 'package:rodi_vision/src/capture/capture_service.dart';
import 'package:rodi_vision/src/models/models.dart';
import 'package:rodi_vision/src/screens/capture_screen.dart';
import 'package:rodi_vision/src/state/inspection_controller.dart';
import 'package:rodi_vision/src/state/upload_queue.dart';
import 'package:rodi_vision/src/widgets/car_tyre_map.dart';

import 'fakes/capture_helpers.dart';
import 'fakes/fake_capture_service.dart';
import 'fakes/fake_queue_store.dart';
import 'fakes/fake_rodi_api.dart';

const _fast = Duration(milliseconds: 10);

class _TorchCapture extends FakeCaptureService implements TorchCapable {
  _TorchCapture() : super(videoPath: 'cam/walk.mp4');

  @override
  bool torchOn = false;

  @override
  Future<bool> setTorch(bool on) async => torchOn = on;
}

void main() {
  late FakeRodiApi api;
  late FakeCaptureService capture;
  late InspectionController controller;

  setUp(() {
    api = FakeRodiApi();
    capture = FakeCaptureService(videoPath: 'cam/walk.mp4');
  });

  Future<void> pumpScreen(WidgetTester tester, {FakeQualityGate? gate}) async {
    controller = InspectionController(
      api: api,
      queue: UploadQueue(
        api: api,
        store: FakeQueueStore(),
        backoff: const [_fast],
        pollInterval: _fast,
      ),
      capture: capture,
      imageProcessor: FakeImageProcessor(),
      qualityGate: gate ?? FakeQualityGate(),
    );
    await controller.start();
    await tester.pumpWidget(
      MaterialApp(
        home: CaptureScreen(controller: controller, onFinished: () {}),
      ),
    );
    await tester.pump();
  }

  Future<void> settle(WidgetTester tester) async {
    await tester.pumpWidget(const SizedBox());
    await tester.pump(const Duration(seconds: 2));
    controller.queue.dispose();
    controller.dispose();
  }

  int shots(TyrePosition p, TyreShotKind k) => controller.shotsFor(
    controller.plan.slots.firstWhere((s) => s.position == p && s.kind == k),
  );

  testWidgets('the car map shows four wheels and the sidewall guide first', (
    tester,
  ) async {
    await pumpScreen(tester);
    for (final w in ['FL', 'FR', 'RL', 'RR']) {
      expect(find.byKey(Key('wheel-$w')), findsOneWidget);
    }
    expect(find.byKey(const Key('guide-sidewall')), findsOneWidget);
    expect(find.text('Encuadra la medida y el DOT del flanco'), findsOneWidget);
    expect(find.textContaining('Quedan 8 fotos'), findsOneWidget);
    await settle(tester);
  });

  testWidgets(
    'tapping a wheel jumps to it; Siguiente then goes to its tread, then back to the plan',
    (tester) async {
      await pumpScreen(tester);
      await tester.tap(find.byKey(const Key('wheel-RR')));
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 300));
      expect(find.text('Trasera derecha'), findsOneWidget);
      expect(find.text('Flanco'), findsOneWidget);

      await tapShutter(tester);
      expect(shots(TyrePosition.rr, TyreShotKind.sidewall), 1);
      expect(shots(TyrePosition.fl, TyreShotKind.sidewall), 0);
      // The shutter stays on the step; only Siguiente moves.
      expect(find.text('Flanco'), findsOneWidget);
      await tester.tap(nextButton);
      await tester.pump(const Duration(milliseconds: 300));
      expect(find.text('Banda de rodadura'), findsOneWidget);
      expect(find.byKey(const Key('guide-tread')), findsOneWidget);

      await tapShutter(tester);
      expect(shots(TyrePosition.rr, TyreShotKind.tread), 1);
      await tester.tap(nextButton);
      await tester.pump(const Duration(milliseconds: 300));
      // Tyre done: the next open step of the plan after this one (RR is followed by RL).
      expect(find.text('Trasera izquierda'), findsOneWidget);
      expect(find.text('Flanco'), findsOneWidget);
      await settle(tester);
    },
  );

  testWidgets(
    'tapping the active wheel switches between its flanco and banda',
    (tester) async {
      await pumpScreen(tester);
      await tester.tap(find.byKey(const Key('wheel-FL')));
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 300));
      expect(find.text('Banda de rodadura'), findsOneWidget);
      await tapShutter(tester);
      expect(shots(TyrePosition.fl, TyreShotKind.tread), 1);
      expect(shots(TyrePosition.fl, TyreShotKind.sidewall), 0);
      await tester.tap(find.byKey(const Key('wheel-FL')));
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 300));
      expect(find.text('Flanco'), findsOneWidget);
      await settle(tester);
    },
  );

  testWidgets(
    'a quality warning offers "Usar igualmente", which queues the same photo',
    (tester) async {
      await pumpScreen(tester, gate: FakeQualityGate(rejectFirst: 1));
      await tapShutter(tester);
      await tester.pumpAndSettle();
      expect(find.text('La foto parece movida'), findsOneWidget);
      expect(controller.queue.items, isEmpty);

      await tester.tap(find.byKey(const Key('quality-keep')));
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 300));
      expect(controller.queue.items, hasLength(1));
      expect(capture.photosTaken, 1, reason: 'no second shot needed');
      expect(find.text('Flanco'), findsOneWidget, reason: 'stays on the step');
      expect(find.text('1 foto. Otra con el disparador'), findsOneWidget);
      await settle(tester);
    },
  );

  testWidgets(
    '"Repetir foto" on the warning queues nothing and keeps the slot',
    (tester) async {
      await pumpScreen(tester, gate: FakeQualityGate(rejectFirst: 1));
      await tapShutter(tester);
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(const Key('quality-retake')));
      await tester.pumpAndSettle();
      expect(controller.queue.items, isEmpty);
      expect(find.text('Flanco'), findsOneWidget);
      await tapShutter(tester);
      expect(controller.queue.items, hasLength(1));
      await settle(tester);
    },
  );

  testWidgets(
    'torch button appears only for a torch-capable camera and toggles it',
    (tester) async {
      await pumpScreen(tester);
      expect(find.byKey(const Key('torch')), findsNothing);
      await settle(tester);

      final torch = _TorchCapture();
      capture = torch;
      await pumpScreen(tester);
      await tester.tap(find.byKey(const Key('torch')));
      await tester.pump();
      expect(torch.torchOn, isTrue);
      await tester.tap(find.byKey(const Key('torch')));
      await tester.pump();
      expect(torch.torchOn, isFalse);
      await settle(tester);
    },
  );

  testWidgets(
    'video: tips stay with the current one highlighted; lap-done hint at 60 s',
    (tester) async {
      await pumpScreen(tester);
      await takeAllPhotos(tester);
      await tester.pump(const Duration(seconds: 1));
      expect(find.byKey(const Key('walk-tips')), findsOneWidget);
      expect(find.text('Empieza por el frontal'), findsOneWidget);
      await tester.tap(find.byKey(const Key('record-toggle')));
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 400));
      expect(find.byKey(const Key('walk-tips')), findsOneWidget);
      for (var i = 0; i < 61; i++) {
        await tester.pump(const Duration(seconds: 1));
      }
      expect(find.text('Vuelta completa: ya puedes parar'), findsOneWidget);
      await tester.tap(find.byKey(const Key('record-toggle')));
      await tester.pump(const Duration(seconds: 1));
      await settle(tester);
    },
  );

  group('CarTyreMap', () {
    Future<void> pumpMap(WidgetTester tester, Widget map) => tester.pumpWidget(
      MaterialApp(
        home: Scaffold(body: Center(child: map)),
      ),
    );

    testWidgets('wheel semantics say what is done, pending and failed', (
      tester,
    ) async {
      final handle = tester.ensureSemantics();
      await pumpMap(
        tester,
        const CarTyreMap(
          wheels: {
            TyrePosition.fl: WheelStatus(
              sidewall: ShotMark.done,
              tread: ShotMark.done,
            ),
            TyrePosition.fr: WheelStatus(sidewall: ShotMark.failed),
          },
        ),
      );
      expect(
        find.bySemanticsLabel(
          'Delantera izquierda: Flanco Listo, Banda de rodadura Listo',
        ),
        findsOneWidget,
      );
      expect(
        find.bySemanticsLabel(
          'Delantera derecha: Flanco Error al enviar, Banda de rodadura pendiente',
        ),
        findsOneWidget,
      );
      handle.dispose();
    });

    testWidgets(
      'taps report the wheel; the active wheel pulses a finite number of times',
      (tester) async {
        TyrePosition? tapped;
        await pumpMap(
          tester,
          CarTyreMap(active: TyrePosition.fl, onWheelTap: (p) => tapped = p),
        );
        await tester.tap(find.byKey(const Key('wheel-RL')));
        expect(tapped, TyrePosition.rl);
        await tester.pumpAndSettle(); // would time out with an endless pulse
      },
    );

    testWidgets('walk-around mode draws no wheels', (tester) async {
      await pumpMap(tester, const CarTyreMap(walkProgress: 0.5));
      expect(find.byKey(const Key('wheel-FL')), findsNothing);
    });

    test('WheelStatus.complete needs both photos', () {
      expect(const WheelStatus(sidewall: ShotMark.done).complete, isFalse);
      expect(
        const WheelStatus(
          sidewall: ShotMark.uploading,
          tread: ShotMark.failed,
        ).complete,
        isTrue,
      );
    });
  });
}
