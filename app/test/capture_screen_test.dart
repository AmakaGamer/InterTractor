import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:rodi_vision/main.dart';
import 'package:rodi_vision/src/api/api_client.dart';
import 'package:rodi_vision/src/capture/capture_service.dart';
import 'package:rodi_vision/src/screens/capture_screen.dart';
import 'package:rodi_vision/src/state/inspection_controller.dart';
import 'package:rodi_vision/src/state/upload_queue.dart';

import 'fakes/fake_capture_service.dart';
import 'fakes/fake_queue_store.dart';
import 'fakes/fake_rodi_api.dart';

const _fast = Duration(milliseconds: 10);

InspectionController _controller(
  FakeRodiApi api,
  FakeCaptureService capture,
  FakeQueueStore store,
) {
  return InspectionController(
    api: api,
    queue: UploadQueue(
      api: api,
      store: store,
      backoff: const [_fast],
      pollInterval: _fast,
    ),
    capture: capture,
    imageProcessor: FakeImageProcessor(),
  );
}

void main() {
  late FakeRodiApi api;
  late FakeCaptureService capture;
  late FakeQueueStore store;
  late InspectionController controller;
  var finished = 0;

  setUp(() {
    api = FakeRodiApi();
    capture = FakeCaptureService(videoPath: 'cam/walk.mp4');
    store = FakeQueueStore();
    finished = 0;
  });

  Future<void> pumpScreen(WidgetTester tester, {Duration? videoMax}) async {
    // Built inside the test body: queue futures must live in the fake-async zone.
    controller = _controller(api, capture, store);
    await controller.start();
    await tester.pumpWidget(
      MaterialApp(
        home: CaptureScreen(
          controller: controller,
          onFinished: () => finished++,
          videoMaxDuration: videoMax ?? const Duration(seconds: 90),
        ),
      ),
    );
    await tester.pump();
  }

  Future<void> settleQueue(WidgetTester tester) async {
    await tester.pumpWidget(const SizedBox());
    await tester.pump(const Duration(seconds: 2));
    controller.queue.dispose();
    controller.dispose();
  }

  Future<void> tapShutter(WidgetTester tester) async {
    await tester.tap(find.byKey(const Key('shutter')));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 50));
  }

  VoidCallback? onPressed(WidgetTester tester, String key) =>
      tester.widget<ButtonStyleButton>(find.byKey(Key(key))).onPressed;

  testWidgets(
    'shows slot label, counter and progress; each shot auto-advances',
    (tester) async {
      await pumpScreen(tester);
      expect(find.text('Delantera izquierda · Flanco'), findsOneWidget);
      expect(find.text('Quedan 8 fotos'), findsOneWidget);

      await tapShutter(tester);
      expect(
        find.text('Delantera izquierda · Banda de rodadura'),
        findsOneWidget,
      );
      expect(find.text('Quedan 7 fotos'), findsOneWidget);
      expect(find.byType(LinearProgressIndicator), findsOneWidget);
      expect(capture.photosTaken, 1);
      await settleQueue(tester);
    },
  );

  testWidgets(
    '8 shots reach the video screen automatically; recording queues the walk-around',
    (tester) async {
      await pumpScreen(tester);
      for (var i = 0; i < 8; i++) {
        await tapShutter(tester);
      }
      expect(find.byKey(const Key('record-toggle')), findsOneWidget);
      expect(find.byKey(const Key('shutter')), findsNothing);
      expect(find.text('Empezar a grabar'), findsOneWidget);

      await tester.tap(find.byKey(const Key('record-toggle')));
      await tester.pump();
      expect(capture.recording, isTrue);
      expect(find.text('Parar'), findsOneWidget);
      await tester.pump(const Duration(seconds: 3));
      expect(find.text('00:03'), findsOneWidget);

      await tester.tap(find.byKey(const Key('record-toggle')));
      await tester.pump();
      await tester.pump();
      expect(capture.recording, isFalse);
      expect(finished, 1);
      expect(controller.videoQueued, isTrue);
      await settleQueue(tester);
    },
  );

  testWidgets('video auto-stops at 90 s and tells the user', (tester) async {
    await pumpScreen(tester);
    for (var i = 0; i < 8; i++) {
      await tapShutter(tester);
    }
    await tester.tap(find.byKey(const Key('record-toggle')));
    await tester.pump();
    await tester.pump(const Duration(seconds: 89));
    expect(capture.recording, isTrue);
    expect(finished, 0);

    await tester.pump(const Duration(seconds: 2));
    await tester.pump();
    expect(capture.recording, isFalse);
    expect(finished, 1);
    expect(controller.videoQueued, isTrue);
    expect(find.text('Grabación detenida a los 90 segundos.'), findsOneWidget);
    await settleQueue(tester);
  });

  testWidgets(
    '"Añadir otra" works up to 3 photos of the slot, then is disabled; all are sent in one request',
    (tester) async {
      await pumpScreen(tester);
      expect(
        onPressed(tester, 'add-another'),
        isNull,
        reason: 'nothing shot yet',
      );
      await tapShutter(tester);
      expect(onPressed(tester, 'add-another'), isNotNull);
      expect(find.textContaining('(1/3)'), findsOneWidget);

      await tester.tap(find.byKey(const Key('add-another')));
      await tester.pump(const Duration(milliseconds: 50));
      await tester.tap(find.byKey(const Key('add-another')));
      await tester.pump(const Duration(milliseconds: 50));
      expect(find.textContaining('(3/3)'), findsOneWidget);
      expect(onPressed(tester, 'add-another'), isNull);
      expect(controller.shotsFor(controller.plan.slots.first), 3);

      await tester.pump(const Duration(seconds: 1));
      expect(api.uploads.last.imageCount, 3);
      await settleQueue(tester);
    },
  );

  testWidgets('"Repetir" undoes the last photo and reopens the slot', (
    tester,
  ) async {
    await pumpScreen(tester);
    await tapShutter(tester);
    expect(find.text('Quedan 7 fotos'), findsOneWidget);
    await tester.tap(find.byKey(const Key('redo')));
    await tester.pump(const Duration(milliseconds: 50));
    expect(find.text('Quedan 8 fotos'), findsOneWidget);
    expect(find.text('Delantera izquierda · Flanco'), findsOneWidget);
    expect(onPressed(tester, 'redo'), isNull);
    await settleQueue(tester);
  });

  testWidgets('a failed upload shows a chip with Reintentar that retries it', (
    tester,
  ) async {
    await pumpScreen(tester);
    api.failNext([
      const ApiException(
        '415',
        code: 'unsupported_media_type',
        statusCode: 415,
      ),
    ]);
    await tapShutter(tester);
    await tester.pump(const Duration(milliseconds: 100));
    expect(find.textContaining('Reintentar'), findsOneWidget);

    await tester.tap(find.textContaining('Reintentar'));
    await tester.pump(const Duration(seconds: 1));
    expect(find.textContaining('Reintentar'), findsNothing);
    expect(find.textContaining('Listo'), findsOneWidget);
    await settleQueue(tester);
  });

  testWidgets(
    'camera permission denied shows a Spanish message with retry and no crash',
    (tester) async {
      capture.initError = const CaptureException('permission_denied');
      await pumpScreen(tester);
      expect(find.text('Sin permiso de cámara'), findsOneWidget);
      expect(find.byKey(const Key('shutter')), findsNothing);

      capture.initError = null;
      await tester.tap(find.text('Reintentar'));
      await tester.pump();
      await tester.pump();
      expect(find.byKey(const Key('shutter')), findsOneWidget);
      await settleQueue(tester);
    },
  );

  testWidgets('camera released when the screen goes away and on app pause', (
    tester,
  ) async {
    await pumpScreen(tester);
    expect(capture.initialised, isTrue);
    tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.paused);
    await tester.pump();
    expect(capture.initialised, isFalse);
    tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
    await tester.pump();
    await tester.pump();
    expect(capture.initialised, isTrue);
    await settleQueue(tester);
    expect(capture.initialised, isFalse);
  });

  testWidgets(
    'app restart: "Continuar inspección" resumes at the next missing photo',
    (tester) async {
      // First "session": 3 photos taken, then the app is killed (store survives).
      final first = _controller(api, capture, store);
      await first.start();
      for (var i = 0; i < 3; i++) {
        await first.shoot();
      }
      first.queue.dispose();
      first.dispose();

      final second = _controller(FakeRodiApi(), capture, store);
      await tester.pumpWidget(
        RodiVisionApp(
          apiFactory: (_) => api,
          controllerFactory: (_) async => second,
        ),
      );
      await tester.tap(find.text('Continuar'));
      await tester.pumpAndSettle();
      expect(find.text('Inspección en curso'), findsOneWidget);

      await tester.tap(find.text('Continuar inspección'));
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 100));
      expect(find.text('Quedan 5 fotos'), findsOneWidget);
      expect(
        find.text('Delantera derecha · Banda de rodadura'),
        findsOneWidget,
      );
      await tester.pumpWidget(const SizedBox());
      await tester.pump(const Duration(seconds: 2));
    },
  );

  testWidgets(
    'app restart: "Nueva" goes to the vehicle screen; with no saved state there is no dialog',
    (tester) async {
      final first = _controller(api, capture, store);
      await first.start();
      await first.shoot();
      first.queue.dispose();
      first.dispose();

      final second = _controller(api, capture, store);
      await tester.pumpWidget(
        RodiVisionApp(
          apiFactory: (_) => api,
          controllerFactory: (_) async => second,
        ),
      );
      await tester.tap(find.text('Continuar'));
      await tester.pumpAndSettle();
      await tester.tap(find.text('Nueva'));
      await tester.pumpAndSettle();
      expect(find.text('Vehículo'), findsOneWidget);
      await tester.pumpWidget(const SizedBox());
      await tester.pump(const Duration(seconds: 2));
    },
  );
}
