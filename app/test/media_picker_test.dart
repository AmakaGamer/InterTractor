import 'dart:typed_data';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:rodi_vision/src/capture/capture_service.dart';
import 'package:rodi_vision/src/capture/file_capture_service.dart';
import 'package:rodi_vision/src/screens/capture_screen.dart';
import 'package:rodi_vision/src/state/inspection_controller.dart';
import 'package:rodi_vision/src/state/upload_queue.dart';

import 'fakes/fake_capture_service.dart';
import 'fakes/fake_queue_store.dart';
import 'fakes/fake_rodi_api.dart';

const _fast = Duration(milliseconds: 10);
final _jpeg = Uint8List.fromList([0xFF, 0xD8, 0x42, 0xFF, 0xD9]);

InspectionController _controller({
  required FakeRodiApi api,
  required CaptureService capture,
  FakeMediaPicker? picker,
  FakeImageProcessor? processor,
}) => InspectionController(
  api: api,
  queue: UploadQueue(
    api: api,
    store: FakeQueueStore(),
    backoff: const [_fast],
    pollInterval: _fast,
  ),
  capture: capture,
  imageProcessor: processor ?? FakeImageProcessor(),
  picker: picker,
);

void main() {
  group('InspectionController gallery', () {
    late FakeRodiApi api;

    setUp(() => api = FakeRodiApi());

    test(
      'a picked photo goes through downscale and lands in the current slot',
      () async {
        final picker = FakeMediaPicker(photo: _jpeg);
        final processor = FakeImageProcessor();
        final c = _controller(
          api: api,
          capture: FakeCaptureService(),
          picker: picker,
          processor: processor,
        );
        await c.start();
        final first = c.currentSlot!;
        final outcome = await c.shootFromGallery();
        expect(outcome?.isQueued, isTrue);
        expect(processor.calls, 1);
        expect(c.shotsFor(first), 1);
        expect(c.currentSlot, isNot(first));
        c.queue.dispose();
        c.dispose();
      },
    );

    test('cancelling the picker queues nothing', () async {
      final c = _controller(
        api: api,
        capture: FakeCaptureService(),
        picker: FakeMediaPicker(),
      );
      await c.start();
      final first = c.currentSlot!;
      expect(await c.shootFromGallery(), isNull);
      expect(c.shotsFor(first), 0);
      expect(await c.pickVideo(), isNull);
      expect(c.videoQueued, isFalse);
      c.queue.dispose();
      c.dispose();
    });

    test('without a picker the gallery calls are refused', () async {
      final c = _controller(api: api, capture: FakeCaptureService());
      await c.start();
      expect(c.shootFromGallery, throwsStateError);
      expect(c.pickVideo, throwsStateError);
      c.queue.dispose();
      c.dispose();
    });
  });

  group('FileCaptureService (laptop build)', () {
    test('shutter returns the picked photo; cancel is a quiet error', () async {
      final picker = FakeMediaPicker(photo: _jpeg);
      final s = FileCaptureService(picker);
      expect(await s.takePhoto(), _jpeg);
      picker.photo = null;
      await expectLater(
        s.takePhoto(),
        throwsA(
          isA<CaptureException>().having((e) => e.isCancelled, 'cancel', true),
        ),
      );
    });

    test('stopping the "recording" returns the picked video', () async {
      final s = FileCaptureService(FakeMediaPicker(videoPath: 'walk.mp4'));
      await s.startVideo();
      expect(await s.stopVideo(), 'walk.mp4');
    });
  });

  group('CaptureScreen gallery buttons', () {
    Future<InspectionController> pump(
      WidgetTester t, {
      required CaptureService capture,
      FakeMediaPicker? picker,
      VoidCallback? onFinished,
    }) async {
      final c = _controller(
        api: FakeRodiApi(),
        capture: capture,
        picker: picker,
      );
      await c.start();
      await t.pumpWidget(
        MaterialApp(
          home: CaptureScreen(controller: c, onFinished: onFinished ?? () {}),
        ),
      );
      await t.pump();
      return c;
    }

    Future<void> dispose(WidgetTester t, InspectionController c) async {
      await t.pumpWidget(const SizedBox());
      await t.pump(const Duration(seconds: 2));
      c.queue.dispose();
      c.dispose();
    }

    testWidgets('phone: Galería queues a picked photo for the slot', (t) async {
      final picker = FakeMediaPicker(photo: _jpeg);
      final c = await pump(t, capture: FakeCaptureService(), picker: picker);
      expect(find.text('Quedan 8 fotos'), findsOneWidget);
      await t.tap(find.byKey(const Key('from-gallery')));
      await t.pump();
      await t.pump(const Duration(milliseconds: 50));
      expect(picker.photoPicks, 1);
      expect(find.text('Quedan 7 fotos'), findsOneWidget);
      await dispose(t, c);
    });

    testWidgets('no picker: no Galería button', (t) async {
      final c = await pump(t, capture: FakeCaptureService());
      expect(find.byKey(const Key('from-gallery')), findsNothing);
      await dispose(t, c);
    });

    testWidgets(
      'laptop: shutter opens the file picker, no extra Galería button',
      (t) async {
        final picker = FakeMediaPicker(photo: _jpeg);
        final c = await pump(
          t,
          capture: FileCaptureService(picker),
          picker: picker,
        );
        expect(find.byKey(const Key('no-camera-preview')), findsOneWidget);
        expect(find.byKey(const Key('from-gallery')), findsNothing);
        await t.tap(find.byKey(const Key('shutter')));
        await t.pump();
        await t.pump(const Duration(milliseconds: 50));
        expect(picker.photoPicks, 1);
        expect(find.text('Quedan 7 fotos'), findsOneWidget);
        await dispose(t, c);
      },
    );

    testWidgets('laptop: cancelling the file dialog shows no error', (t) async {
      final picker = FakeMediaPicker();
      final c = await pump(
        t,
        capture: FileCaptureService(picker),
        picker: picker,
      );
      await t.tap(find.byKey(const Key('shutter')));
      await t.pump();
      await t.pump(const Duration(milliseconds: 50));
      expect(find.byType(SnackBar), findsNothing);
      expect(find.text('Quedan 8 fotos'), findsOneWidget);
      await dispose(t, c);
    });

    testWidgets('video stage: Elegir vídeo queues the file and finishes', (
      t,
    ) async {
      var finished = 0;
      final picker = FakeMediaPicker(photo: _jpeg, videoPath: 'walk.mp4');
      final c = await pump(
        t,
        capture: FakeCaptureService(),
        picker: picker,
        onFinished: () => finished++,
      );
      for (var i = 0; i < 8; i++) {
        await t.tap(find.byKey(const Key('shutter')));
        await t.pump();
        await t.pump(const Duration(milliseconds: 50));
      }
      expect(find.byKey(const Key('record-toggle')), findsOneWidget);
      await t.ensureVisible(find.byKey(const Key('pick-video')));
      await t.tap(find.byKey(const Key('pick-video')));
      await t.pump();
      await t.pump();
      expect(picker.videoPicks, 1);
      expect(c.videoQueued, isTrue);
      expect(finished, 1);
      await dispose(t, c);
    });
  });
}
