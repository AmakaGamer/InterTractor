import 'dart:async';
import 'dart:io';
import 'dart:typed_data';

import 'package:flutter_test/flutter_test.dart';
import 'package:rodi_vision/src/api/api_client.dart';
import 'package:rodi_vision/src/api/rodi_api.dart';
import 'package:rodi_vision/src/models/models.dart';
import 'package:rodi_vision/src/state/queue_store.dart';
import 'package:rodi_vision/src/state/upload_queue.dart';

import 'fakes/fake_rodi_api.dart';

const _fast = Duration(milliseconds: 1);
const _network = ApiException('net', code: 'network', retryable: true);
const _server = ApiException(
  'boom',
  code: 'http_503',
  statusCode: 503,
  retryable: true,
);
const _unsupported = ApiException(
  '415',
  code: 'unsupported_media_type',
  statusCode: 415,
);

Uint8List _jpeg([int n = 1]) => Uint8List.fromList([0xFF, 0xD8, n, 0xFF, 0xD9]);

/// Polls [condition] until true (state-driven wait instead of a fixed sleep); fails after [timeout].
Future<void> waitFor(
  bool Function() condition, {
  Duration timeout = const Duration(seconds: 10),
}) async {
  final deadline = DateTime.now().add(timeout);
  while (!condition()) {
    if (DateTime.now().isAfter(deadline)) fail('waitFor timed out');
    await Future<void>.delayed(const Duration(milliseconds: 5));
  }
}

void main() {
  late Directory dir;
  late FileQueueStore store;
  late FakeRodiApi api;
  late List<Inspection> refreshed;
  late List<UploadQueue> queues;

  UploadQueue makeQueue({
    FakeRodiApi? withApi,
    Duration poll = _fast,
    Duration photoTimeout = const Duration(minutes: 3),
    int maxUnknownPolls = 5,
  }) {
    final q = UploadQueue(
      api: withApi ?? api,
      store: store,
      backoff: const [_fast, _fast, _fast],
      pollInterval: poll,
      photoPollTimeout: photoTimeout,
      maxUnknownPolls: maxUnknownPolls,
    )..onInspection = refreshed.add;
    queues.add(q);
    return q;
  }

  Future<QueueItem> shoot(
    UploadQueue q, {
    TyrePosition p = TyrePosition.fl,
    TyreShotKind k = TyreShotKind.sidewall,
  }) => q.enqueuePhoto(
    slotId: '${p.wire}_${k.pathSegment}',
    position: p,
    kind: k,
    jpegBytes: _jpeg(),
  );

  setUp(() {
    dir = Directory.systemTemp.createTempSync('rodi_queue_test');
    store = FileQueueStore(Directory('${dir.path}/queue'));
    api = FakeRodiApi();
    refreshed = [];
    queues = [];
  });

  tearDown(() {
    for (final q in queues) {
      q.dispose();
    }
    dir.deleteSync(recursive: true);
  });

  group('retry and failure', () {
    test(
      'retries a network error and a 5xx, then succeeds and polls to done',
      () async {
        final q = makeQueue();
        await q.reset('insp-1');
        api.failNext([_network, _server]);
        final item = await shoot(q);
        await q.idle();

        expect(item.state, UploadState.done);
        expect(item.attempts, 3);
        expect(api.uploads, hasLength(1));
        expect(
          item.paths,
          hasLength(1),
          reason: 'photo kept so a later extra shot resends the whole slot',
        );
      },
    );

    test(
      '4xx fails at once without retry; manual retry then succeeds',
      () async {
        final q = makeQueue();
        await q.reset('insp-1');
        api.failNext([_unsupported]);
        final item = await shoot(q);
        await q.idle();

        expect(item.state, UploadState.failed);
        expect(item.errorCode, 'unsupported_media_type');
        expect(item.attempts, 1);
        expect(
          api.calls.where((c) => c.startsWith('uploadTyre')),
          hasLength(1),
        );
        expect(q.failedItems, [item]);

        q.retry(item.id);
        await q.idle();
        expect(item.state, UploadState.done);
        expect(item.attempts, 1);
      },
    );

    test('gives up after the last backoff attempt (4 attempts)', () async {
      final q = makeQueue();
      await q.reset('insp-1');
      api.failNext([_server, _server, _server, _server, _server]);
      final item = await shoot(q);
      await q.idle();

      expect(item.state, UploadState.failed);
      expect(item.attempts, 4);
      expect(item.paths, isNotEmpty, reason: 'file kept so the user can retry');
    });
  });

  group('ordering and concurrency', () {
    test(
      'at most 2 photos in flight; video goes alone and keeps FIFO order',
      () async {
        api.latency = const Duration(milliseconds: 150);
        final q = makeQueue();
        await q.reset('insp-1');
        final video = File('${dir.path}/walk.mp4')..writeAsBytesSync([1, 2, 3]);

        await shoot(q, p: TyrePosition.fl);
        await shoot(q, p: TyrePosition.fr);
        await shoot(q, p: TyrePosition.rr);
        await q.enqueueVideo(video.path);
        await shoot(q, p: TyrePosition.rl);
        await q.idle();

        expect(api.maxInFlightUploads, 2);
        expect(api.videoOverlapped, isFalse);
        final order = api.uploads
            .map((u) => u.position?.wire ?? 'VIDEO')
            .toList();
        expect(order.indexOf('RR'), lessThan(order.indexOf('VIDEO')));
        expect(order.indexOf('VIDEO'), lessThan(order.indexOf('RL')));
        expect(q.items.every((i) => i.state == UploadState.done), isTrue);
      },
    );

    test('video is copied into the queue dir and removed when done', () async {
      final q = makeQueue();
      await q.reset('insp-1');
      final video = File('${dir.path}/walk.mp4')..writeAsBytesSync([1, 2, 3]);
      final item = await q.enqueueVideo(video.path);
      expect(item.path, startsWith(store.root.path));
      expect(File(item.path!).existsSync(), isTrue);
      await q.idle();
      expect(item.state, UploadState.done);
      expect(File('${store.root.path}/${item.id}.mp4').existsSync(), isFalse);
      expect(
        video.existsSync(),
        isTrue,
        reason: 'the camera file is not ours to delete',
      );
    });
  });

  group('job polling', () {
    test(
      'polls queued -> running -> done, then re-fetches the inspection',
      () async {
        final q = makeQueue();
        await q.reset('insp-1');
        final item = await shoot(q);
        api.scriptJob('job-1', const [
          Job(
            jobId: 'job-1',
            kind: JobKind.sidewall,
            state: JobState.queued,
            progress: 0,
          ),
          Job(
            jobId: 'job-1',
            kind: JobKind.sidewall,
            state: JobState.running,
            progress: 0.5,
          ),
          Job(
            jobId: 'job-1',
            kind: JobKind.sidewall,
            state: JobState.done,
            progress: 1,
          ),
        ]);
        await q.idle();

        expect(item.state, UploadState.done);
        expect(api.calls.where((c) => c == 'getJob job-1'), hasLength(3));
        expect(api.calls.where((c) => c == 'getInspection'), hasLength(1));
        expect(refreshed, hasLength(1));
      },
    );

    test('superseded job: item done, inspection re-fetched', () async {
      final q = makeQueue();
      await q.reset('insp-1');
      final item = await shoot(q);
      api.scriptJob('job-1', const [
        Job(
          jobId: 'job-1',
          kind: JobKind.sidewall,
          state: JobState.failed,
          error: ApiError(code: 'superseded', message: 'newer upload'),
        ),
      ]);
      await q.idle();

      expect(item.state, UploadState.done);
      expect(api.calls.where((c) => c == 'getInspection'), hasLength(1));
      expect(refreshed, hasLength(1));
    });

    test(
      'job that failed for real marks the item failed with the server code',
      () async {
        final q = makeQueue();
        await q.reset('insp-1');
        final item = await shoot(q);
        api.scriptJob('job-1', const [
          Job(
            jobId: 'job-1',
            kind: JobKind.sidewall,
            state: JobState.failed,
            error: ApiError(code: 'vlm_unavailable', message: 'x'),
          ),
        ]);
        await q.idle();

        expect(item.state, UploadState.failed);
        expect(item.errorCode, 'vlm_unavailable');
        expect(refreshed, isEmpty);
      },
    );

    test('a 404 while polling (inspection gone) fails the item', () async {
      final q = makeQueue(poll: const Duration(milliseconds: 400));
      await q.reset('insp-1');
      final item = await shoot(q);
      await waitFor(() => item.state == UploadState.processing);
      api.failNext([
        const ApiException('gone', code: 'job_not_found', statusCode: 404),
      ]);
      await q.idle();
      expect(item.state, UploadState.failed);
      expect(item.errorCode, 'job_not_found');
    });
  });

  group('supersede and timeouts', () {
    test(
      'a new bundle for a slot waits for the in-flight upload; the new job wins',
      () async {
        final gate = api.holdPhotoUploads = Completer<void>();
        addTearDown(() {
          if (!gate.isCompleted) gate.complete();
        });
        final q = makeQueue();
        await q.reset('insp-1');
        final first = await shoot(q);
        await waitFor(() => api.inFlightUploads == 1);
        // "Add another" while the first bundle is on the wire.
        final second = await shoot(q);
        if (!gate.isCompleted) gate.complete();
        await q.idle();

        expect(api.uploads.map((u) => u.imageCount), [1, 2]); // old, then new
        expect(api.maxInFlightUploads, 1); // never overlapping
        expect(q.items, [second]);
        expect(second.state, UploadState.done);
        expect(second.jobId, 'job-2');
        expect(first.state, isNot(UploadState.done)); // dropped, never polled
        expect(api.calls.where((c) => c == 'getJob job-1'), isEmpty);
        expect(refreshed, hasLength(1));
      },
    );

    test('a photo job stuck in running fails with code timeout', () async {
      final q = makeQueue(photoTimeout: const Duration(milliseconds: 60));
      await q.reset('insp-1');
      api.scriptJob('job-1', const [
        Job(jobId: 'job-1', kind: JobKind.sidewall, state: JobState.running),
      ]);
      final item = await shoot(q);
      await q.idle();
      expect(item.state, UploadState.failed);
      expect(item.errorCode, 'timeout');
      expect(q.failedItems, [item]);
      expect(item.errorMessage, isNotEmpty);
    });

    test('repeated unknown job state fails instead of hanging', () async {
      final q = makeQueue(maxUnknownPolls: 3);
      await q.reset('insp-1');
      api.scriptJob('job-1', const [
        Job(jobId: 'job-1', kind: JobKind.sidewall, state: JobState.unknown),
      ]);
      final item = await shoot(q);
      await q.idle();
      expect(item.state, UploadState.failed);
      expect(item.errorCode, 'job_unknown');
    });
  });

  group('persistence', () {
    test(
      'restart restores pending shots, inspection id and slot state, then resumes uploading',
      () async {
        final gate = api.holdPhotoUploads = Completer<void>();
        addTearDown(() {
          if (!gate.isCompleted) gate.complete();
        });
        final q1 = makeQueue();
        await q1.reset('insp-7');
        await shoot(q1, p: TyrePosition.fl);
        await shoot(q1, p: TyrePosition.fr);
        await shoot(
          q1,
          p: TyrePosition.rr,
        ); // third stays waiting (max 2 in flight)
        await waitFor(() => api.inFlightUploads == 2);
        // Simulated kill: q1 requests no more writes; flush lets the ones already requested land.
        // Never read the manifest while q1 may still write it: on Windows the rename onto an open
        // file fails and that snapshot is lost (this was the source of the flake).
        q1.dispose();
        await q1.flush();

        final persisted = await FileQueueStore(store.root).load();
        expect(persisted!.inspectionId, 'insp-7');
        expect(persisted.items.map((i) => i.state), [
          UploadState.uploading,
          UploadState.uploading,
          UploadState.waiting,
        ]);
        expect(
          persisted.items.every(
            (i) => i.paths.every((p) => File(p).existsSync()),
          ),
          isTrue,
        );

        final api2 = FakeRodiApi();
        final q2 = makeQueue(withApi: api2);
        await q2.restore();
        expect(q2.inspectionId, 'insp-7');
        expect(q2.shotsBySlotId, {
          'FL_sidewall': 1,
          'FR_sidewall': 1,
          'RR_sidewall': 1,
        });
        await q2.idle();

        expect(api2.uploads.map((u) => u.position), [
          TyrePosition.fl,
          TyrePosition.fr,
          TyrePosition.rr,
        ]);
        expect(api2.uploads.every((u) => u.inspectionId == 'insp-7'), isTrue);
        expect(q2.items.every((i) => i.state == UploadState.done), isTrue);
        expect(
          store.root.listSync().whereType<File>().where(
            (f) => f.path.endsWith('.jpg'),
          ),
          hasLength(3),
        );
      },
    );

    test(
      'restart resumes polling a processing job without re-uploading',
      () async {
        final q1 = makeQueue(poll: const Duration(seconds: 2));
        await q1.reset('insp-1');
        await shoot(q1);
        await waitFor(() => q1.items.single.state == UploadState.processing);
        // Simulated kill, then let the already-requested writes land (no concurrent manifest reads).
        q1.dispose();
        await q1.flush();
        final saved = await FileQueueStore(store.root).load();
        expect(saved!.items.single.state, UploadState.processing);

        final api2 = FakeRodiApi();
        api2.scriptJob('job-1', const [
          Job(jobId: 'job-1', kind: JobKind.sidewall, state: JobState.done),
        ]);
        final q2 = makeQueue(withApi: api2);
        await q2.restore();
        await q2.idle();

        expect(api2.uploads, isEmpty);
        expect(q2.items.single.state, UploadState.done);
        expect(api2.calls, contains('getJob job-1'));
        expect(refreshed, hasLength(1));
      },
    );

    test(
      'restored item whose file vanished fails with local_file_missing',
      () async {
        final q1 = makeQueue();
        await q1.reset('insp-1');
        api.failNext([_unsupported]);
        final item = await shoot(q1);
        await q1.idle();
        expect(item.state, UploadState.failed);
        File(item.paths.first).deleteSync();
        q1.dispose();

        final q2 = makeQueue();
        await q2.restore();
        q2.retry(q2.items.single.id);
        await q2.idle();
        expect(q2.items.single.state, UploadState.failed);
        expect(q2.items.single.errorCode, 'local_file_missing');
      },
    );

    for (final garbage in [
      '{not json',
      '[]',
      '{"items": "x"}',
      '{"items": [{"id": 3}]}',
      '',
    ]) {
      test(
        'corrupt manifest ${garbage.isEmpty ? '(empty)' : garbage} starts clean without crashing',
        () async {
          store.root.createSync(recursive: true);
          File('${store.root.path}/manifest.json').writeAsStringSync(garbage);
          File('${store.root.path}/orphan.jpg').writeAsBytesSync([1]);

          final q = makeQueue();
          await q.restore();

          expect(q.items, isEmpty);
          expect(q.inspectionId, isNull);
          expect(
            File('${store.root.path}/orphan.jpg').existsSync(),
            isTrue,
            reason: 'files are kept',
          );
          await q.reset('insp-2');
          await shoot(q);
          await q.idle();
          expect(q.items.single.state, UploadState.done);
        },
      );
    }

    test(
      'idle() resolves only after a failure is on disk (no write trails it)',
      () async {
        final q = makeQueue();
        await q.reset('insp-1');
        api.failNext([_unsupported]);
        final item = await shoot(q);
        await q.idle();
        expect(item.state, UploadState.failed);
        // Read straight away: a write still in flight would show the stale `uploading` snapshot.
        final saved = await FileQueueStore(store.root).load();
        expect(saved!.items.single.state, UploadState.failed);
        expect(saved.items.single.errorCode, 'unsupported_media_type');
      },
    );

    test(
      'flush() after dispose leaves the manifest at the last requested state',
      () async {
        final q = makeQueue(poll: const Duration(minutes: 1));
        await q.reset('insp-1');
        await shoot(q);
        await waitFor(() => q.items.single.state == UploadState.processing);
        q.dispose();
        await q.flush();
        final saved = await FileQueueStore(store.root).load();
        expect(saved!.items.single.state, UploadState.processing);
        expect(saved.items.single.jobId, 'job-1');
      },
    );

    test('no manifest at all is a clean start', () async {
      final q = makeQueue();
      await q.restore();
      expect(q.items, isEmpty);
    });
  });

  group('slot bundles', () {
    test(
      '2 shots in one slot: the last request carries 2 files, one slot entry',
      () async {
        final q = makeQueue();
        await q.reset('insp-1');
        await shoot(q);
        await q.idle();
        final second = await shoot(q);
        await q.idle();

        expect(api.uploads.map((u) => u.imageCount), [1, 2]);
        expect(q.items, [second]);
        expect(q.shotsBySlotId, {'FL_sidewall': 2});
      },
    );

    test(
      'a queued upload of the slot is cancelled by the next shot (never sent)',
      () async {
        final gate = api.holdPhotoUploads = Completer<void>();
        addTearDown(() {
          if (!gate.isCompleted) gate.complete();
        });
        final q = makeQueue();
        await q.reset('insp-1');
        await shoot(q, p: TyrePosition.fl);
        await shoot(q, p: TyrePosition.fr);
        await waitFor(() => api.inFlightUploads == 2);
        final waiting = await shoot(
          q,
          p: TyrePosition.rr,
        ); // third waits behind 2 in flight
        expect(waiting.state, UploadState.waiting);
        final bundled = await shoot(q, p: TyrePosition.rr);
        if (!gate.isCompleted) gate.complete();
        await q.idle();

        expect(bundled.paths, hasLength(2));
        final rr = api.uploads.where((u) => u.position == TyrePosition.rr);
        expect(rr.map((u) => u.imageCount), [2]);
        expect(
          File(waiting.paths.first).existsSync(),
          isTrue,
          reason: 'its file lives on in the bundle',
        );
      },
    );

    test(
      'removeLastShot re-uploads the remaining photo; the last one empties the slot',
      () async {
        final q = makeQueue();
        await q.reset('insp-1');
        await shoot(q);
        final second = await shoot(q);
        await q.idle();
        final droppedPath = second.paths.last;

        expect(await q.removeLastShot('FL_sidewall'), isTrue);
        await q.idle();
        // The first shot was superseded before it reached the wire, so it is never sent.
        expect(api.uploads.map((u) => u.imageCount), [2, 1]);
        expect(File(droppedPath).existsSync(), isFalse);
        expect(q.shotsBySlotId, {'FL_sidewall': 1});

        expect(await q.removeLastShot('FL_sidewall'), isTrue);
        expect(q.shotsBySlotId, isEmpty);
        expect(await q.removeLastShot('FL_sidewall'), isFalse);
      },
    );

    test(
      'a manifest written before bundling (single path) is still readable',
      () {
        final item = QueueItem.fromJson({
          'id': 'a',
          'inspection_id': 'i',
          'slot_id': 'FL_sidewall',
          'is_video': false,
          'position': 'FL',
          'kind': 'sidewall',
          'path': '/x/a.jpg',
          'state': 'waiting',
        });
        expect(item.paths, ['/x/a.jpg']);
      },
    );
  });

  group('misc', () {
    test('enqueue before an inspection exists throws StateError', () async {
      final q = makeQueue();
      expect(() => shoot(q), throwsStateError);
    });

    test(
      'remove drops a waiting item and its file but not one in flight',
      () async {
        final gate = api.holdPhotoUploads = Completer<void>();
        addTearDown(() {
          if (!gate.isCompleted) gate.complete();
        });
        final q = makeQueue();
        await q.reset('insp-1');
        final a = await shoot(q, p: TyrePosition.fl);
        await shoot(q, p: TyrePosition.fr);
        await waitFor(() => api.inFlightUploads == 2);
        final c = await shoot(q, p: TyrePosition.rr);
        final cPath = c.paths.first;

        expect(await q.remove(a.id), isFalse);
        expect(await q.remove(c.id), isTrue);
        expect(File(cPath).existsSync(), isFalse);
        if (!gate.isCompleted) gate.complete();
        await q.idle();
        expect(api.uploads, hasLength(2));
      },
    );

    test('reset for a new inspection deletes stale files', () async {
      final q = makeQueue();
      await q.reset('insp-1');
      api.failNext([_unsupported]);
      final stale = await shoot(q);
      await q.idle();
      final stalePath = stale.paths.first;
      await q.reset('insp-2');
      expect(File(stalePath).existsSync(), isFalse);
      expect(q.items, isEmpty);
      expect(q.inspectionId, 'insp-2');
    });
  });
}
