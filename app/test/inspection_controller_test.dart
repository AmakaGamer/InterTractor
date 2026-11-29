import 'dart:async';
import 'dart:io';

import 'package:flutter_test/flutter_test.dart';
import 'package:rodi_vision/src/models/models.dart';
import 'package:rodi_vision/src/state/inspection_controller.dart';
import 'package:rodi_vision/src/state/queue_store.dart';
import 'package:rodi_vision/src/state/upload_queue.dart';

import 'fakes/fake_capture_service.dart';
import 'fakes/fake_rodi_api.dart';

void main() {
  late Directory dir;
  late FakeRodiApi api;
  late FakeCaptureService capture;
  late FakeImageProcessor processor;
  late FileQueueStore store;
  late List<InspectionController> controllers;

  InspectionController make({FakeQualityGate? gate, FakeRodiApi? withApi}) {
    final a = withApi ?? api;
    final queue = UploadQueue(
      api: a,
      store: store,
      backoff: const [Duration(milliseconds: 1)],
      pollInterval: const Duration(milliseconds: 1),
    );
    final c = InspectionController(
      api: a,
      queue: queue,
      capture: capture,
      imageProcessor: processor,
      qualityGate: gate ?? FakeQualityGate(),
    );
    controllers.add(c);
    return c;
  }

  setUp(() {
    dir = Directory.systemTemp.createTempSync('rodi_ctrl_test');
    store = FileQueueStore(Directory('${dir.path}/queue'));
    api = FakeRodiApi();
    capture = FakeCaptureService(videoPath: '${dir.path}/walk.mp4');
    File(capture.videoPath).writeAsBytesSync([1, 2, 3]);
    processor = FakeImageProcessor();
    controllers = [];
  });

  tearDown(() {
    for (final c in controllers) {
      c.queue.dispose();
      c.dispose();
    }
    dir.deleteSync(recursive: true);
  });

  test('start is double-tap safe: one createInspection call', () async {
    final c = make();
    await Future.wait([c.start(), c.start()]);
    expect(api.calls.where((x) => x == 'createInspection'), hasLength(1));
    expect(c.inspectionId, 'insp-1');
    expect(c.hasInspection, isTrue);
  });

  test('8 required shots walk the plan, then the video is queued', () async {
    final c = make();
    await c.start();
    expect(c.currentSlot?.id, 'FL_sidewall');
    expect(c.requiredShotsTaken, 0);

    for (var i = 0; i < 8; i++) {
      expect(c.photosComplete, isFalse);
      final outcome = await c.shoot();
      expect(outcome.isQueued, isTrue);
    }
    expect(c.photosComplete, isTrue);
    expect(c.currentSlot, isNull);
    expect(c.requiredShotsTaken, 8);
    expect(processor.calls, 8);
    expect(() => c.shoot(), throwsStateError);

    await c.startVideo();
    expect(c.isRecording, isTrue);
    final video = await c.stopVideo();
    expect(video.isVideo, isTrue);
    expect(c.isRecording, isFalse);
    await c.queue.idle();

    expect(api.uploads, hasLength(9));
    expect(api.uploads.first.position, TyrePosition.fl);
    expect(c.inspection, isNotNull);
  });

  test('"add another" is allowed up to 3 shots per slot', () async {
    final c = make();
    await c.start();
    final slot = c.currentSlot!;
    await c.shoot();
    expect(c.canAddAnother(slot), isTrue);
    await c.shoot(slot: slot);
    await c.shoot(slot: slot);
    expect(c.shotsFor(slot), 3);
    expect(c.canAddAnother(slot), isFalse);
    expect(() => c.shoot(slot: slot), throwsStateError);
    expect(c.currentSlot?.id, 'FL_tread');
  });

  test('quality gate retake queues nothing', () async {
    final c = make(gate: FakeQualityGate(rejectFirst: 1));
    await c.start();
    final first = await c.shoot();
    expect(first.isQueued, isFalse);
    expect(first.verdict?.reason, 'blurry');
    expect(c.queue.items, isEmpty);
    expect((await c.shoot()).isQueued, isTrue);
  });

  test('keepAnyway queues the held photo of a retake for its slot', () async {
    final c = make(gate: FakeQualityGate(rejectFirst: 1));
    await c.start();
    final retake = await c.shoot();
    expect(retake.slot?.id, 'FL_sidewall');
    expect(retake.heldJpeg, isNotNull);
    final item = await c.keepAnyway(retake);
    expect(item.slotId, 'FL_sidewall');
    expect(c.queue.items, hasLength(1));
    expect(c.currentSlot?.id, 'FL_tread');
  });

  test('keepAnyway refuses an outcome without a held photo', () async {
    final c = make();
    await c.start();
    final queued = await c.shoot();
    expect(() => c.keepAnyway(queued), throwsStateError);
  });

  test('add another: the slot upload carries every shot (2 files)', () async {
    final c = make();
    await c.start();
    final slot = c.currentSlot!;
    await c.shoot();
    await c.queue.idle();
    await c.shoot(slot: slot);
    await c.queue.idle();
    expect(api.uploads.map((u) => u.imageCount), [1, 2]);
    expect(c.shotsFor(slot), 2);
  });

  test(
    'redoLast replaces the file: remaining shots are re-sent, an empty slot reopens',
    () async {
      final c = make();
      await c.start();
      final slot = c.currentSlot!;
      await c.shoot();
      await c.shoot(slot: slot);
      await c.queue.idle();
      expect(await c.redoLast(), isTrue);
      await c.queue.idle();
      expect(api.uploads.last.imageCount, 1);
      expect(api.uploads.where((u) => u.imageCount == 2), hasLength(1));
      expect(await c.redoLast(), isTrue);
      expect(c.currentSlot, slot);
      expect(c.requiredShotsTaken, 0);
      expect(await c.redoLast(), isFalse);
    },
  );

  test('begin adopts an inspection created by the vehicle screen', () async {
    final c = make();
    final created = await api.createInspection();
    await c.begin(created);
    expect(c.inspectionId, created.inspectionId);
    expect(c.inspection, isNotNull);
  });

  test('shoot before start throws; camera errors propagate', () async {
    final c = make();
    expect(() => c.shoot(), throwsStateError);
    expect(() => c.startVideo(), throwsStateError);
  });

  test(
    'restore after restart brings back inspection id, slot state and resumes',
    () async {
      api.latency = const Duration(milliseconds: 150);
      final c1 = make();
      await c1.start();
      await c1.shoot();
      await c1.shoot();
      await c1.shoot();
      await Future<void>.delayed(const Duration(milliseconds: 80));
      c1.queue.dispose();

      final api2 = FakeRodiApi();
      final c2 = make(withApi: api2);
      await c2.restore();
      expect(c2.inspectionId, 'insp-1');
      expect(c2.requiredShotsTaken, 3);
      expect(c2.currentSlot?.id, 'FR_tread');
      expect(c2.inspection, isNotNull);
      await c2.queue.idle();
      expect(api2.uploads, hasLength(3));
    },
  );

  test('restore with nothing persisted leaves a clean controller', () async {
    final c = make();
    await c.restore();
    expect(c.hasInspection, isFalse);
    expect(c.inspection, isNull);
  });

  group('fresh data only', () {
    Inspection insp(String id, int tyres) => Inspection(
      inspectionId: id,
      vehicle: const Vehicle(),
      tyres: [
        for (final p in TyrePosition.values.take(tyres))
          TyreInspection(position: p),
      ],
    );

    test('an update for another inspection id is ignored', () async {
      final c = make();
      await c.start();
      c.onInspection(insp('other-car', 2));
      expect(c.inspection?.inspectionId, 'insp-1');
      expect(c.inspection?.tyres, hasLength(4));
    });

    test('a GET that started before a PUT response does not overwrite it', () async {
      final gated = _GatedApi();
      final c = make(withApi: gated);
      await c.start();
      final gate = Completer<Inspection>();
      gated.gate = gate;
      final refresh = c.refresh(); // GET starts here...
      c.onInspection(insp('insp-1', 3)); // ...then a manual PUT response lands
      gate.complete(insp('insp-1', 1)); // the older GET returns last
      await refresh;
      expect(c.inspection?.tyres, hasLength(3));
    });

    test('a later GET is applied normally', () async {
      final c = make();
      await c.start();
      c.onInspection(insp('insp-1', 3));
      api.inspection = insp('insp-1', 2);
      await c.refresh();
      expect(c.inspection?.tyres, hasLength(2));
    });

    test('after a new inspection an old refresh shows no old car data', () async {
      final gated = _GatedApi();
      final c = make(withApi: gated);
      await c.start();
      final gate = Completer<Inspection>();
      gated.gate = gate;
      final refresh = c.refresh();
      await c.begin(insp('insp-2', 4));
      gate.complete(insp('insp-1', 1));
      await refresh;
      expect(c.inspection?.inspectionId, 'insp-2');
      expect(c.inspection?.tyres, hasLength(4));
    });

    test('queue refresh from before reset is dropped by id and stamp', () async {
      final c = make();
      await c.start();
      final stamp = c.beginRead();
      await c.begin(insp('insp-1', 4)); // same id, but a fresh inspection
      c.queue.onStampedInspection!(insp('insp-1', 1), stamp);
      expect(c.inspection?.tyres, hasLength(4));
    });
  });

  group('video errors', () {
    test('stopVideo failing to queue resets recording and throws VideoException', () async {
      final c = make();
      await c.start();
      capture.videoPath = '${dir.path}/missing.mp4';
      await c.startVideo();
      expect(c.isRecording, isTrue);
      await expectLater(c.stopVideo(), throwsA(isA<VideoException>()));
      expect(c.isRecording, isFalse);
      expect(c.videoQueued, isFalse);
    });
  });
}

/// Fake API whose [getInspection] can be held back to reproduce out-of-order responses.
class _GatedApi extends FakeRodiApi {
  Completer<Inspection>? gate;

  @override
  Future<Inspection> getInspection(String inspectionId) {
    final g = gate;
    if (g == null) return super.getInspection(inspectionId);
    gate = null;
    return g.future;
  }
}
