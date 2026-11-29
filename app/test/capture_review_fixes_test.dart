import 'package:rodi_vision/src/l10n/strings.dart';
import 'package:rodi_vision/src/capture/capture_service.dart';
import 'dart:async';
import 'dart:io';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:rodi_vision/main.dart';
import 'package:rodi_vision/src/api/api_client.dart';
import 'package:rodi_vision/src/screens/capture_screen.dart';
import 'package:rodi_vision/src/state/inspection_controller.dart';
import 'package:rodi_vision/src/state/upload_queue.dart';

import 'fakes/capture_helpers.dart';
import 'fakes/fake_capture_service.dart';
import 'fakes/fake_queue_store.dart';
import 'fakes/fake_rodi_api.dart';

const _fast = Duration(milliseconds: 10);

class _FailingCopyStore extends FakeQueueStore {
  @override
  Future<String> copyFileIn(String name, String sourcePath) =>
      throw const FileSystemException('disk full');
}

class _MicDeniedCapture extends FakeCaptureService {
  _MicDeniedCapture({super.videoPath});

  @override
  Future<void> startVideo() async => throw const CaptureException('mic_denied');
}

class _SlowDisposeCapture extends FakeCaptureService {
  _SlowDisposeCapture({super.videoPath});

  int initCalls = 0;
  Completer<void>? gate;

  @override
  Future<void> init() async {
    initCalls++;
    await super.init();
  }

  @override
  Future<void> dispose() async {
    final g = gate;
    if (g != null) await g.future;
    await super.dispose();
  }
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

  Future<void> pumpScreen(WidgetTester tester) async {
    controller = InspectionController(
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
    await controller.start();
    await tester.pumpWidget(
      MaterialApp(
        home: Builder(
          builder: (context) => Scaffold(
            body: TextButton(
              onPressed: () => Navigator.of(context).push(
                MaterialPageRoute<void>(
                  builder: (_) => CaptureScreen(
                    controller: controller,
                    onFinished: () => finished++,
                  ),
                ),
              ),
              child: const Text('open'),
            ),
          ),
        ),
      ),
    );
    await tester.tap(find.text('open'));
    await tester.pumpAndSettle();
  }

  Future<void> settleQueue(WidgetTester tester) async {
    await tester.pumpWidget(const SizedBox());
    await tester.pump(const Duration(seconds: 2));
    controller.queue.dispose();
    controller.dispose();
  }

  Future<void> shootAll(WidgetTester tester) => takeAllPhotos(tester);

  Future<void> background(WidgetTester tester) async {
    final b = tester.binding;
    b.handleAppLifecycleStateChanged(AppLifecycleState.inactive);
    await tester.pump();
    b.handleAppLifecycleStateChanged(AppLifecycleState.hidden);
    b.handleAppLifecycleStateChanged(AppLifecycleState.paused);
    await tester.pump();
  }

  Future<void> foreground(WidgetTester tester) async {
    final b = tester.binding;
    b.handleAppLifecycleStateChanged(AppLifecycleState.hidden);
    b.handleAppLifecycleStateChanged(AppLifecycleState.inactive);
    b.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
    await tester.pump();
    await tester.pump();
    await tester.pump();
  }

  testWidgets('back asks for confirmation and never wipes the queue', (
    tester,
  ) async {
    await pumpScreen(tester);
    await tester.tap(find.byKey(const Key('shutter')));
    await tester.pump(const Duration(milliseconds: 50));
    expect(controller.queue.items, hasLength(1));

    await tester.binding.handlePopRoute();
    await tester.pumpAndSettle();
    expect(find.text('¿Salir de la inspección?'), findsOneWidget);
    await tester.tap(find.byKey(const Key('leave-stay')));
    await tester.pumpAndSettle();
    expect(find.byKey(const Key('shutter')), findsOneWidget);

    await tester.binding.handlePopRoute();
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const Key('leave-exit')));
    await tester.pumpAndSettle();
    expect(find.byKey(const Key('shutter')), findsNothing);
    expect(find.text('open'), findsOneWidget);
    expect(controller.queue.items, hasLength(1), reason: 'shots survive');
    expect(controller.hasInspection, isTrue);
    await settleQueue(tester);
  });

  testWidgets('back while recording does not leave and asks to stop first', (
    tester,
  ) async {
    await pumpScreen(tester);
    await shootAll(tester);
    await tester.tap(find.byKey(const Key('record-toggle')));
    await tester.pump();
    await tester.binding.handlePopRoute();
    await tester.pump();
    expect(find.text('Para la grabación antes de salir.'), findsOneWidget);
    expect(find.text('¿Salir de la inspección?'), findsNothing);
    expect(capture.recording, isTrue);
    await tester.tap(find.byKey(const Key('record-toggle')));
    await tester.pump();
    await tester.pump();
    await settleQueue(tester);
  });

  testWidgets(
    'pausing mid-recording queues the partial take, then offers repeat or keep',
    (tester) async {
      await pumpScreen(tester);
      await shootAll(tester);
      await tester.tap(find.byKey(const Key('record-toggle')));
      await tester.pump();
      await tester.pump(const Duration(seconds: 3));

      await background(tester);
      expect(capture.recording, isFalse);
      expect(controller.videoQueued, isTrue);
      expect(capture.initialised, isFalse);

      await foreground(tester);
      expect(capture.initialised, isTrue);
      expect(find.text('Vídeo cortado'), findsOneWidget);
      expect(find.textContaining('3 s'), findsOneWidget);

      await tester.tap(find.byKey(const Key('video-cut-keep')));
      await tester.pumpAndSettle();
      expect(finished, 1);
      await settleQueue(tester);
    },
  );

  testWidgets('cut take: "Repetir" stays on the recording screen', (
    tester,
  ) async {
    await pumpScreen(tester);
    await shootAll(tester);
    await tester.tap(find.byKey(const Key('record-toggle')));
    await tester.pump();
    await tester.pump(const Duration(seconds: 2));
    await background(tester);
    await foreground(tester);
    await tester.tap(find.byKey(const Key('video-cut-repeat')));
    await tester.pumpAndSettle();
    expect(finished, 0);
    expect(find.byTooltip('Empezar a grabar'), findsOneWidget);
    await settleQueue(tester);
  });

  testWidgets('microphone permission denied explains why it is needed', (
    tester,
  ) async {
    capture = _MicDeniedCapture(videoPath: 'cam/walk.mp4');
    await pumpScreen(tester);
    await shootAll(tester);
    await tester.tap(find.byKey(const Key('record-toggle')));
    await tester.pump();
    await tester.pump();
    expect(find.text(Strings.micDeniedForVideo), findsOneWidget);
    expect(find.byTooltip('Empezar a grabar'), findsOneWidget);
    expect(finished, 0);
    expect(tester.takeException(), isNull);
    await settleQueue(tester);
  });

  testWidgets('enqueue failure (disk full) shows a message and resets the UI', (
    tester,
  ) async {
    store = _FailingCopyStore();
    await pumpScreen(tester);
    await shootAll(tester);
    await tester.tap(find.byKey(const Key('record-toggle')));
    await tester.pump();
    await tester.tap(find.byKey(const Key('record-toggle')));
    await tester.pump();
    await tester.pump();
    expect(
      find.text('No se ha podido grabar el vídeo. Inténtalo de nuevo.'),
      findsOneWidget,
    );
    expect(find.byTooltip('Empezar a grabar'), findsOneWidget);
    expect(finished, 0);
    expect(tester.takeException(), isNull);
    await settleQueue(tester);
  });

  testWidgets(
    'foreground while the camera is still being released opens it once more',
    (tester) async {
      final slow = _SlowDisposeCapture(videoPath: 'x.mp4');
      capture = slow;
      await pumpScreen(tester);
      expect(slow.initCalls, 1);
      slow.gate = Completer<void>();

      await background(tester);
      await foreground(tester);
      expect(slow.initCalls, 1, reason: 'must wait for the release to finish');

      slow.gate!.complete();
      slow.gate = null;
      await tester.pump();
      await tester.pump();
      await tester.pump();
      expect(slow.initCalls, 2);
      expect(slow.initialised, isTrue);
      await settleQueue(tester);
    },
  );

  testWidgets(
    'a failed upload chip uses short Spanish labels, not wire codes',
    (tester) async {
      await pumpScreen(tester);
      api.failNext([
        const ApiException(
          '415',
          code: 'unsupported_media_type',
          statusCode: 415,
        ),
      ]);
      await tester.tap(find.byKey(const Key('shutter')));
      await tester.pump(const Duration(milliseconds: 100));
      expect(find.textContaining('DI · Flanco'), findsOneWidget);
      expect(find.textContaining('FL'), findsNothing);
      await settleQueue(tester);
    },
  );

  testWidgets(
    '"Empezar" with an inspection in progress asks before wiping it',
    (tester) async {
      controller = InspectionController(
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
      await tester.pumpWidget(
        RodiVisionApp(
          apiFactory: (_) => api,
          controllerFactory: (_) async => controller,
        ),
      );
      await tester.tap(find.text('Continuar'));
      await tester.pumpAndSettle();
      await tester.tap(find.byType(FilledButton));
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(const Key('shutter')));
      await tester.pump(const Duration(milliseconds: 50));

      await tester.binding.handlePopRoute();
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(const Key('leave-exit')));
      await tester.pumpAndSettle();
      expect(controller.queue.items, hasLength(1));

      await tester.tap(find.byType(FilledButton));
      await tester.pumpAndSettle();
      expect(find.text('Ya hay una inspección en curso'), findsOneWidget);
      expect(controller.queue.items, hasLength(1), reason: 'not wiped yet');

      await tester.tap(find.text('Continuar inspección'));
      await tester.pumpAndSettle();
      expect(find.byKey(const Key('shutter')), findsOneWidget);
      expect(controller.queue.items, hasLength(1));
      await tester.pumpWidget(const SizedBox());
      await tester.pump(const Duration(seconds: 2));
    },
  );
}
