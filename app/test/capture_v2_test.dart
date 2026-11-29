import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:rodi_vision/src/api/rodi_api.dart';
import 'package:rodi_vision/src/capture/capture_service.dart';
import 'package:rodi_vision/src/models/models.dart';
import 'package:rodi_vision/src/screens/capture_screen.dart';
import 'package:rodi_vision/src/state/inspection_controller.dart';
import 'package:rodi_vision/src/state/upload_queue.dart';
import 'package:rodi_vision/src/widgets/car_tyre_map.dart';
import 'package:rodi_vision/src/widgets/shot_header.dart';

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
  late FakeCaptureService capture;
  late InspectionController controller;
  var photosDone = 0;
  var finished = 0;

  setUp(() {
    capture = FakeCaptureService(videoPath: 'cam/walk.mp4');
    photosDone = 0;
    finished = 0;
  });

  Future<void> start(WidgetTester tester, Widget Function() home) async {
    final api = FakeRodiApi();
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
    );
    await controller.start();
    await tester.pumpWidget(MaterialApp(home: home()));
    await tester.pump();
  }

  Future<void> pumpStage(WidgetTester tester) => start(
    tester,
    () => Scaffold(
      body: PhotoStage(
        controller: controller,
        onPhotosDone: () => photosDone++,
      ),
    ),
  );

  Future<void> pumpScreen(WidgetTester tester) => start(
    tester,
    () => CaptureScreen(controller: controller, onFinished: () => finished++),
  );

  Future<void> settle(WidgetTester tester) async {
    await tester.pumpWidget(const SizedBox());
    await tester.pump(const Duration(seconds: 2));
    controller.queue.dispose();
    controller.dispose();
  }

  VoidCallback? nextOnPressed(WidgetTester tester) => tester
      .widget<FilledButton>(
        find.descendant(of: nextButton, matching: find.byType(FilledButton)),
      )
      .onPressed;

  Finder caption(String text) =>
      find.descendant(of: nextButton, matching: find.text(text));

  testWidgets(
    'the shutter keeps the same step after a shot and fills the tray',
    (tester) async {
      await pumpStage(tester);
      expect(find.text('Pulsa el disparador'), findsOneWidget);
      await tapShutter(tester);
      await tester.pump(const Duration(milliseconds: 300));
      expect(find.text('Delantera izquierda'), findsOneWidget);
      expect(find.text('Flanco'), findsOneWidget);
      expect(find.text('1 foto. Otra con el disparador'), findsOneWidget);
      expect(photosDone, 0, reason: 'no automatic jump');
      await settle(tester);
    },
  );

  testWidgets(
    'Siguiente is disabled until the step has a photo, then advances in plan order',
    (tester) async {
      await pumpStage(tester);
      expect(nextOnPressed(tester), isNull);
      expect(caption('Haz 1 foto'), findsOneWidget);
      expect(find.byKey(const Key('next-step')), findsOneWidget);

      await tapShutter(tester);
      expect(nextOnPressed(tester), isNotNull);
      expect(caption('Banda'), findsOneWidget, reason: 'same tyre, other half');
      await tester.tap(nextButton);
      await tester.pump(const Duration(milliseconds: 300));
      expect(find.text('Banda de rodadura'), findsOneWidget);
      expect(nextOnPressed(tester), isNull, reason: 'new step, no photo yet');

      await tapShutter(tester);
      expect(caption('Del. der.'), findsOneWidget, reason: 'next tyre');
      await tester.tap(nextButton);
      await tester.pump(const Duration(milliseconds: 300));
      expect(find.text('Delantera derecha'), findsOneWidget);
      expect(find.text('Flanco'), findsOneWidget);
      await settle(tester);
    },
  );

  testWidgets('Siguiente skips steps that already have photos', (tester) async {
    await pumpStage(tester);
    // FR sidewall first (wheel tap), then back to FL.
    await tester.tap(find.byKey(const Key('wheel-FR')));
    await tester.pump();
    await tapShutter(tester);
    await tester.tap(find.byKey(const Key('wheel-FL')));
    await tester.pump();
    await tapShutter(tester);
    // Plan order: FL sidewall -> FL tread (open) comes first.
    expect(caption('Banda'), findsOneWidget);
    await tester.tap(nextButton);
    await tester.pump();
    await tapShutter(tester);
    // FR sidewall is done, so the next open step is FR tread.
    expect(caption('Del. der.'), findsOneWidget);
    await tester.tap(nextButton);
    await tester.pump(const Duration(milliseconds: 300));
    expect(find.text('Delantera derecha'), findsOneWidget);
    expect(find.text('Banda de rodadura'), findsOneWidget);
    await settle(tester);
  });

  testWidgets('Siguiente goes to the video when every photo is done', (
    tester,
  ) async {
    await pumpStage(tester);
    for (var i = 0; i < 7; i++) {
      await shootAndNext(tester);
    }
    // Last open step: Siguiente already leads to the video, but waits for the photo.
    expect(find.byKey(const Key('continue-video')), findsOneWidget);
    expect(nextOnPressed(tester), isNull);
    await tapShutter(tester);
    expect(nextOnPressed(tester), isNotNull);
    expect(caption('Vídeo 360°'), findsOneWidget);
    expect(photosDone, 0);
    await tester.tap(find.byKey(const Key('continue-video')));
    await tester.pump();
    expect(photosDone, 1);
    expect(controller.photosComplete, isTrue);
    await settle(tester);
  });

  testWidgets(
    'torch toggle fills yellow and flips the torch; hidden without torch',
    (tester) async {
      await pumpStage(tester);
      expect(find.byKey(const Key('torch')), findsNothing);
      await settle(tester);

      final torch = _TorchCapture();
      capture = torch;
      await pumpStage(tester);
      expect(find.byTooltip('Encender linterna'), findsOneWidget);
      await tester.tap(find.byKey(const Key('torch')));
      await tester.pump();
      expect(torch.torchOn, isTrue);
      expect(find.byTooltip('Apagar linterna'), findsOneWidget);
      await tester.tap(find.byKey(const Key('torch')));
      await tester.pump();
      expect(torch.torchOn, isFalse);
      await settle(tester);
    },
  );

  testWidgets(
    'wheel tap jumps to that tyre and the map marks the active half',
    (tester) async {
      await pumpStage(tester);
      await tester.tap(find.byKey(const Key('wheel-RL')));
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 300));
      expect(find.text('Trasera izquierda'), findsOneWidget);
      final map = tester.widget<CarTyreMap>(find.byType(CarTyreMap));
      expect(map.active, TyrePosition.rl);
      expect(map.activeKind, TyreShotKind.sidewall);
      await settle(tester);
    },
  );

  testWidgets('close and "Saltar al vídeo" live in the top bar', (
    tester,
  ) async {
    await pumpStage(tester);
    expect(find.byKey(const Key('capture-close')), findsOneWidget);
    await tester.tap(find.byKey(const Key('skip-photos')));
    await tester.pump();
    expect(photosDone, 1);
    await settle(tester);
  });

  testWidgets('"Repetir" goes back to the step of the removed photo', (
    tester,
  ) async {
    await pumpStage(tester);
    await shootAndNext(tester); // FL sidewall, now on FL tread
    expect(find.text('Banda de rodadura'), findsOneWidget);
    await tester.tap(find.byKey(const Key('redo')));
    await tester.pump(const Duration(milliseconds: 300));
    expect(find.text('Flanco'), findsOneWidget);
    expect(find.text('Pulsa el disparador'), findsOneWidget);
    await settle(tester);
  });

  testWidgets(
    'video: Revisar is disabled until a video is queued, then enabled',
    (tester) async {
      await pumpScreen(tester);
      await takeAllPhotos(tester);
      FilledButton review() => tester.widget<FilledButton>(
        find.descendant(
          of: find.byKey(const Key('review-video')),
          matching: find.byType(FilledButton),
        ),
      );
      expect(review().onPressed, isNull);
      expect(find.text('Vídeo 360°'), findsOneWidget);
      expect(find.byKey(const Key('walk-ring')), findsOneWidget);
      expect(find.byKey(const Key('video-timer')), findsNothing);
      expect(find.byKey(const Key('back-to-photos')), findsOneWidget);

      await tester.tap(find.byKey(const Key('record-toggle')));
      await tester.pump();
      await tester.pump(const Duration(seconds: 2));
      expect(find.byKey(const Key('video-timer')), findsOneWidget);
      expect(find.byKey(const Key('back-to-photos')), findsNothing);
      expect(find.byKey(const Key('skip-video')), findsNothing);

      await tester.tap(find.byKey(const Key('record-toggle')));
      await tester.pump();
      await tester.pump();
      expect(finished, 1);
      expect(review().onPressed, isNotNull);
      await tester.tap(find.byKey(const Key('review-video')));
      await tester.pump();
      expect(finished, 2);
      await settle(tester);
    },
  );

  group('CarTyreMap v2', () {
    Future<void> pumpMap(
      WidgetTester tester,
      Widget map, {
      bool reduce = false,
    }) => tester.pumpWidget(
      MediaQuery(
        data: MediaQueryData(disableAnimations: reduce),
        child: MaterialApp(
          home: Scaffold(body: Center(child: map)),
        ),
      ),
    );

    testWidgets('size follows the 104:128 drawing', (tester) async {
      await pumpMap(tester, const CarTyreMap(height: 148));
      final size = tester.getSize(find.byType(CarTyreMap));
      expect(size.height, 148);
      expect(size.width, closeTo(120.25, 0.1));
    });

    testWidgets('pending, current, done and failed halves are all announced', (
      tester,
    ) async {
      final handle = tester.ensureSemantics();
      await pumpMap(
        tester,
        const CarTyreMap(
          active: TyrePosition.fl,
          activeKind: TyreShotKind.tread,
          wheels: {
            TyrePosition.fl: WheelStatus(sidewall: ShotMark.done),
            TyrePosition.fr: WheelStatus(
              sidewall: ShotMark.uploading,
              tread: ShotMark.failed,
            ),
          },
        ),
      );
      expect(
        find.bySemanticsLabel(
          'Delantera izquierda: Flanco Listo, Banda de rodadura pendiente',
        ),
        findsOneWidget,
      );
      expect(
        find.bySemanticsLabel(
          'Delantera derecha: Flanco Subiendo, Banda de rodadura Error al enviar',
        ),
        findsOneWidget,
      );
      expect(
        find.bySemanticsLabel(
          'Trasera derecha: Flanco pendiente, Banda de rodadura pendiente',
        ),
        findsOneWidget,
      );
      await tester.pumpAndSettle(); // the blink is finite
      handle.dispose();
    });

    testWidgets('with reduced motion the active half does not blink', (
      tester,
    ) async {
      await pumpMap(
        tester,
        const CarTyreMap(
          active: TyrePosition.fl,
          activeKind: TyreShotKind.sidewall,
        ),
        reduce: true,
      );
      expect(tester.hasRunningAnimations, isFalse);
    });

    testWidgets('the ring mode draws no tappable wheels', (tester) async {
      await pumpMap(tester, const CarTyreMap(walkProgress: 0.4));
      expect(find.byKey(const Key('wheel-FL')), findsNothing);
    });
  });

  group('camera chrome pieces', () {
    testWidgets('round button reports taps and is a 48 dp target', (
      tester,
    ) async {
      var taps = 0;
      await tester.pumpWidget(
        MaterialApp(
          home: Scaffold(
            body: Center(
              child: CameraRoundButton(
                key: const Key('rb'),
                icon: Icons.close_rounded,
                tooltip: 'Salir',
                onPressed: () => taps++,
              ),
            ),
          ),
        ),
      );
      expect(
        tester.getSize(find.byKey(const Key('rb'))).width,
        greaterThanOrEqualTo(48),
      );
      await tester.tap(find.byKey(const Key('rb')));
      expect(taps, 1);
    });

    testWidgets('shutter is inert when disabled', (tester) async {
      var taps = 0;
      Widget app(VoidCallback? cb) => MaterialApp(
        home: Scaffold(
          body: Center(
            child: CameraShutter(
              key: const Key('s'),
              tooltip: 'x',
              onPressed: cb,
            ),
          ),
        ),
      );
      await tester.pumpWidget(app(null));
      await tester.tap(find.byKey(const Key('s')));
      expect(taps, 0);
      await tester.pumpWidget(app(() => taps++));
      await tester.tap(find.byKey(const Key('s')));
      expect(taps, 1);
    });
  });
}
