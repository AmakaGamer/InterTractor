import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:rodi_vision/src/capture/capture_service.dart';
import 'package:rodi_vision/src/l10n/strings.dart';
import 'package:rodi_vision/src/screens/capture_screen.dart';
import 'package:rodi_vision/src/state/inspection_controller.dart';
import 'package:rodi_vision/src/state/upload_queue.dart';

import 'fakes/fake_capture_service.dart';
import 'fakes/fake_queue_store.dart';
import 'fakes/fake_rodi_api.dart';

const _fast = Duration(milliseconds: 10);

/// Preview carries the open counter so a rebuild after a switch is observable.
class _CountingCapture extends FakeCaptureService {
  _CountingCapture({super.videoPath});

  @override
  Widget preview() => Text('preview#$opens-${openMode?.name}');
}

void main() {
  late FakeRodiApi api;
  late _CountingCapture capture;
  late InspectionController controller;

  setUp(() {
    api = FakeRodiApi();
    capture = _CountingCapture(videoPath: 'cam/walk.mp4');
  });

  Future<void> pumpScreen(WidgetTester tester) async {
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
    await tester.pumpWidget(
      MaterialApp(
        home: CaptureScreen(controller: controller, onFinished: () {}),
      ),
    );
    await tester.pump();
  }

  Future<void> finish(WidgetTester tester) async {
    await tester.pumpWidget(const SizedBox());
    await tester.pump(const Duration(seconds: 2));
    controller.queue.dispose();
    controller.dispose();
  }

  Future<void> toVideo(WidgetTester tester) async {
    for (var i = 0; i < 8; i++) {
      await tester.tap(find.byKey(const Key('shutter')));
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 50));
    }
    await tester.pump();
  }

  testWidgets('video stage prepares video once; back prepares photo; preview rebuilds', (
    tester,
  ) async {
    await pumpScreen(tester);
    expect(capture.prepared, [CaptureMode.photo]);
    expect(find.text('preview#1-photo'), findsOneWidget);

    await toVideo(tester);
    expect(
      capture.prepared.where((m) => m == CaptureMode.video).length,
      1,
    );
    expect(capture.openMode, CaptureMode.video);
    expect(find.text('preview#2-video'), findsOneWidget);

    await tester.tap(find.text(Strings.backToPhotos));
    await tester.pump();
    await tester.pump();
    expect(capture.prepared.last, CaptureMode.photo);
    expect(capture.openMode, CaptureMode.photo);
    expect(find.text('preview#3-photo'), findsOneWidget);
    await finish(tester);
  });

  testWidgets('a failed switch shows camera unavailable with Reintentar, then recovers', (
    tester,
  ) async {
    await pumpScreen(tester);
    capture.switchError = const CaptureException('no_camera');
    await toVideo(tester);
    expect(find.text(Strings.cameraUnavailable), findsOneWidget);
    expect(find.text(Strings.retry), findsOneWidget);

    await tester.tap(find.text(Strings.retry));
    await tester.pump();
    await tester.pump();
    expect(find.byKey(const Key('record-toggle')), findsOneWidget);
    expect(capture.openMode, CaptureMode.video);
    await finish(tester);
  });

  testWidgets('pause and resume in video mode reopens in video mode', (
    tester,
  ) async {
    await pumpScreen(tester);
    await toVideo(tester);
    tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.paused);
    await tester.pump();
    expect(capture.initialised, isFalse);
    tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
    await tester.pump();
    await tester.pump();
    expect(capture.initialised, isTrue);
    expect(capture.openMode, CaptureMode.video);
    expect(find.byKey(const Key('record-toggle')), findsOneWidget);
    await finish(tester);
  });
}
