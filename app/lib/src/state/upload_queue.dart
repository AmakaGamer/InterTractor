import 'dart:async';
import 'dart:developer' as developer;

import 'package:flutter/foundation.dart';

import '../api/api_client.dart';
import '../api/rodi_api.dart';
import '../l10n/strings.dart';
import '../models/models.dart';
import 'queue_store.dart';

/// Retry delays between upload attempts: 1 s, 2 s, 4 s (plan M1-2); attempts = delays + 1 = 4.
const List<Duration> defaultUploadBackoff = [
  Duration(seconds: 1),
  Duration(seconds: 2),
  Duration(seconds: 4),
];

/// Job polling period (plan M1-2).
const Duration defaultPollInterval = Duration(milliseconds: 1500);

/// Photos uploaded in parallel; the video always goes alone.
const int defaultMaxPhotoUploads = 2;

/// Consecutive retryable poll errors tolerated before the item is marked failed.
const int defaultMaxPollErrors = 5;

/// Max time a photo job may stay queued/running before the item fails with code `timeout`.
const Duration defaultPhotoPollTimeout = Duration(minutes: 3);

/// Same for the walk-around video (server-side frame analysis is slower).
const Duration defaultVideoPollTimeout = Duration(minutes: 10);

/// Consecutive `unknown` job states tolerated (a state this app does not understand) before failing.
const int defaultMaxUnknownPolls = 5;

const String walkaroundSlotId = 'walkaround';

/// Persistent FIFO upload queue: retry with backoff, bounded concurrency, job polling.
///
/// Every state change is written to [store], so a killed app resumes with [restore].
class UploadQueue extends ChangeNotifier {
  UploadQueue({
    required this.api,
    required this.store,
    this.backoff = defaultUploadBackoff,
    this.pollInterval = defaultPollInterval,
    this.maxPhotoUploads = defaultMaxPhotoUploads,
    this.maxPollErrors = defaultMaxPollErrors,
    this.photoPollTimeout = defaultPhotoPollTimeout,
    this.videoPollTimeout = defaultVideoPollTimeout,
    this.maxUnknownPolls = defaultMaxUnknownPolls,
  });

  final RodiApi api;
  final QueueStore store;

  /// Called with the fresh inspection after a job finished (or was superseded).
  void Function(Inspection inspection)? onInspection;

  /// Preferred over [onInspection] when set: also gets the stamp taken by [readStamp] before the GET started,
  /// so the receiver can discard a response that is older than state it already applied.
  void Function(Inspection inspection, int stamp)? onStampedInspection;

  /// Called right before each inspection GET; returns the stamp passed back to [onStampedInspection].
  int Function()? readStamp;
  final List<Duration> backoff;
  final Duration pollInterval;
  final int maxPhotoUploads;
  final int maxPollErrors;
  final Duration photoPollTimeout;
  final Duration videoPollTimeout;
  final int maxUnknownPolls;

  final List<QueueItem> _items = [];
  final List<Completer<void>> _idleWaiters = [];

  /// Slot id -> the photo request currently on the wire. A newer bundle of the same slot waits for it, so
  /// the server handles requests in order and the newest bundle is the one that sticks.
  final Map<String, Future<void>> _slotSending = {};
  String? _inspectionId;
  int _running = 0;
  int _seq = 0;
  bool _disposed = false;
  Future<void> _saveChain = Future<void>.value();

  List<QueueItem> get items => List.unmodifiable(_items);
  String? get inspectionId => _inspectionId;

  /// Items whose upload or processing failed (for the "Reintentar" banner).
  List<QueueItem> get failedItems =>
      _items.where((i) => i.state == UploadState.failed).toList();

  bool get hasActiveWork => _items.any((i) => i.isActive);

  /// Shots taken per slot id (any state), the persisted "slot state".
  Map<String, int> get shotsBySlotId {
    final counts = <String, int>{};
    for (final item in _items.where((i) => !i.isVideo)) {
      counts[item.slotId] = item.shotCount; // one bundle per slot
    }
    return counts;
  }

  /// Loads the persisted queue and resumes it. A missing or corrupt manifest means a clean start.
  Future<void> restore() async {
    final snapshot = await store.load();
    if (snapshot == null) return;
    _inspectionId = snapshot.inspectionId;
    _items.clear();
    for (final item in snapshot.items) {
      if (item.state == UploadState.done) {
        final path = item.path;
        if (path != null) await store.deleteFile(path);
        item.path = null;
      } else if (item.state == UploadState.uploading) {
        item.state = UploadState.waiting;
      } else if (item.state == UploadState.processing && item.jobId == null) {
        item.state = UploadState.waiting;
      }
      _items.add(item);
    }
    await _persist();
    _changed();
    for (final item in _items.where((i) => i.state == UploadState.processing)) {
      _run(item, () => _poll(item));
    }
    _pump();
  }

  /// Starts a new inspection: drops the previous queue and its files.
  Future<void> reset(String inspectionId) async {
    _items.clear();
    _inspectionId = inspectionId;
    await _saveChain; // no manifest write may race the wipe
    await store.clear();
    await _persist();
    _changed();
  }

  /// Adds a photo to its slot. The slot's upload always carries ALL its current photos (1-3 files), so the
  /// new bundle replaces any earlier item of the slot: a queued one is cancelled, a sent one is superseded
  /// server-side by the newer upload.
  Future<QueueItem> enqueuePhoto({
    required String slotId,
    required TyrePosition position,
    required TyreShotKind kind,
    required Uint8List jpegBytes,
  }) async {
    final inspectionId = _requireInspection();
    final id = _newId();
    final path = await store.saveFile('$id.jpg', jpegBytes);
    final previous = _slotItem(slotId);
    _items.remove(previous);
    return _add(
      QueueItem(
        id: id,
        inspectionId: inspectionId,
        slotId: slotId,
        isVideo: false,
        position: position,
        kind: kind,
        paths: [...?previous?.paths, path],
      ),
    );
  }

  /// "Repetir": drops the newest photo of [slotId]; the remaining photos (if any) are re-uploaded as a new
  /// bundle that supersedes what the server has. Returns false when the slot has no photo.
  Future<bool> removeLastShot(String slotId) async {
    final previous = _slotItem(slotId);
    if (previous == null) return false;
    _items.remove(previous);
    final paths = previous.paths;
    if (paths.isNotEmpty) await store.deleteFile(paths.last);
    final remaining = paths.isEmpty
        ? <String>[]
        : paths.sublist(0, paths.length - 1);
    if (remaining.isEmpty) {
      await _persist();
      _changed();
      _checkIdle();
      return true;
    }
    await _add(
      QueueItem(
        id: _newId(),
        inspectionId: previous.inspectionId,
        slotId: slotId,
        isVideo: false,
        position: previous.position,
        kind: previous.kind,
        paths: remaining,
      ),
    );
    return true;
  }

  /// Slot of the most recently touched photo, or null.
  String? get lastPhotoSlotId =>
      _items.where((i) => !i.isVideo).lastOrNull?.slotId;

  /// Copies the camera's video into the queue directory (the camera cache may be cleared) and queues it.
  Future<QueueItem> enqueueVideo(String sourcePath) async {
    final inspectionId = _requireInspection();
    final id = _newId();
    final extension = sourcePath.toLowerCase().endsWith('.mov') ? 'mov' : 'mp4';
    final path = await store.copyFileIn('$id.$extension', sourcePath);
    return _add(
      QueueItem(
        id: id,
        inspectionId: inspectionId,
        slotId: walkaroundSlotId,
        isVideo: true,
        path: path,
      ),
    );
  }

  /// Manual "Reintentar" for a failed item.
  void retry(String itemId) {
    final item = _find(itemId);
    if (item == null || item.state != UploadState.failed) return;
    item.state = UploadState.waiting;
    item.attempts = 0;
    item.jobId = null;
    item.errorCode = null;
    item.errorMessage = null;
    _persist();
    _changed();
    _pump();
  }

  /// Drops a waiting or failed item (redo last shot). Returns false for items already in flight or done.
  Future<bool> remove(String itemId) async {
    final item = _find(itemId);
    if (item == null ||
        (item.state != UploadState.waiting &&
            item.state != UploadState.failed)) {
      return false;
    }
    _items.remove(item);
    for (final path in [...item.paths, if (item.path != null) item.path!]) {
      await store.deleteFile(path);
    }
    await _persist();
    _changed();
    _checkIdle();
    return true;
  }

  /// Completes when nothing is waiting, uploading or polling (used by tests and "Terminar").
  Future<void> idle() {
    if (_isIdle) return Future<void>.value();
    final completer = Completer<void>();
    _idleWaiters.add(completer);
    return completer.future;
  }

  /// Completes once every manifest write requested so far is on disk (or has failed and been logged).
  /// After [dispose] no new write is requested, so `dispose(); await flush();` leaves the disk settled.
  Future<void> flush() => _saveChain;

  @override
  void dispose() {
    if (_disposed) return;
    _disposed = true;
    for (final waiter in _idleWaiters) {
      if (!waiter.isCompleted) waiter.complete();
    }
    _idleWaiters.clear();
    super.dispose();
  }

  // ---- internals ----

  bool get _isIdle =>
      _running == 0 && !_items.any((i) => i.state == UploadState.waiting);

  String _requireInspection() {
    final id = _inspectionId;
    if (id == null) {
      throw StateError('No open inspection: call reset(inspectionId) first');
    }
    return id;
  }

  String _newId() => '${DateTime.now().microsecondsSinceEpoch}-${_seq++}';

  QueueItem? _slotItem(String slotId) =>
      _items.where((i) => !i.isVideo && i.slotId == slotId).firstOrNull;

  QueueItem? _find(String id) => _items.where((i) => i.id == id).firstOrNull;

  Future<QueueItem> _add(QueueItem item) async {
    _items.add(item);
    await _persist();
    _changed();
    _pump();
    return item;
  }

  void _changed() {
    if (!_disposed) notifyListeners();
  }

  void _checkIdle() {
    if (!_isIdle) return;
    for (final waiter in _idleWaiters) {
      if (!waiter.isCompleted) waiter.complete();
    }
    _idleWaiters.clear();
  }

  /// Serialises manifest writes; the snapshot is taken now, written in order.
  Future<void> _persist() {
    // A disposed queue stands for a killed app: it must not touch the disk any more.
    if (_disposed) return _saveChain;
    final snapshot = QueueSnapshot(
      inspectionId: _inspectionId,
      items: [for (final i in _items) _copy(i)],
    );
    _saveChain = _saveChain.then((_) => store.save(snapshot)).catchError((
      Object e,
    ) {
      developer.log('queue manifest write failed: $e', name: 'rodi.queue');
    });
    return _saveChain;
  }

  QueueItem _copy(QueueItem i) => QueueItem(
    id: i.id,
    inspectionId: i.inspectionId,
    slotId: i.slotId,
    isVideo: i.isVideo,
    position: i.position,
    kind: i.kind,
    path: i.path,
    paths: List<String>.of(i.paths),
    state: i.state,
    attempts: i.attempts,
    jobId: i.jobId,
    errorCode: i.errorCode,
    errorMessage: i.errorMessage,
  );

  /// Starts waiting items in FIFO order within the concurrency rules; stops at the first blocked one.
  void _pump() {
    if (_disposed) return;
    while (true) {
      final next = _items
          .where((i) => i.state == UploadState.waiting)
          .firstOrNull;
      if (next == null) break;
      final uploading = _items
          .where((i) => i.state == UploadState.uploading)
          .toList();
      if (uploading.any((i) => i.isVideo)) break;
      if (next.isVideo
          ? uploading.isNotEmpty
          : uploading.length >= maxPhotoUploads) {
        break;
      }
      next.state = UploadState.uploading;
      _run(next, () => _upload(next));
    }
  }

  void _run(QueueItem item, Future<void> Function() task) {
    _running++;
    unawaited(() async {
      try {
        await task();
      } on Object catch (e, st) {
        developer.log(
          'queue task crashed: $e',
          name: 'rodi.queue',
          stackTrace: st,
        );
        await _fail(item, 'internal', e.toString());
      } finally {
        _running--;
        _pump();
        _checkIdle();
      }
    }());
  }

  Future<void> _upload(QueueItem item) async {
    final maxAttempts = backoff.length + 1;
    while (!_disposed && _items.contains(item)) {
      item.attempts++;
      item.state = UploadState.uploading;
      await _persist();
      _changed();
      try {
        final job = await _sendInOrder(item);
        if (job == null || !_items.contains(item)) return;
        item.jobId = job.jobId;
        item.state = UploadState.processing;
        await _persist();
        _changed();
        _pump();
        await _poll(item);
        return;
      } on ApiException catch (e) {
        if (e.retryable && item.attempts < maxAttempts) {
          await Future<void>.delayed(backoff[item.attempts - 1]);
          continue;
        }
        await _fail(item, e.code ?? 'error', e.message);
        return;
      }
    }
  }

  /// Sends [item]; a photo bundle first waits for any older request of its slot. Null = superseded meanwhile.
  Future<Job?> _sendInOrder(QueueItem item) async {
    if (item.isVideo) return _send(item);
    Future<void>? prior;
    while ((prior = _slotSending[item.slotId]) != null) {
      await prior;
    }
    if (_disposed || !_items.contains(item)) return null;
    final request = _send(item);
    final marker = request.then<void>((_) {}, onError: (Object _) {});
    _slotSending[item.slotId] = marker;
    try {
      return await request;
    } finally {
      if (identical(_slotSending[item.slotId], marker)) {
        _slotSending.remove(item.slotId);
      }
    }
  }

  Future<Job> _send(QueueItem item) async {
    const missing = ApiException(
      'local file missing',
      code: 'local_file_missing',
    );
    if (item.isVideo) {
      final path = item.path;
      if (path == null) throw missing;
      return api.uploadWalkaround(item.inspectionId, path);
    }
    if (item.paths.isEmpty) throw missing;
    final images = <UploadImage>[];
    try {
      for (final (index, path) in item.paths.indexed) {
        images.add(
          UploadImage(
            filename:
                '${item.position!.wire}_${item.kind!.pathSegment}_${index + 1}.jpg',
            bytes: await store.readFile(path),
          ),
        );
      }
    } on Exception {
      throw missing;
    }
    return api.uploadTyre(
      item.inspectionId,
      item.position!,
      item.kind!,
      images,
    );
  }

  Future<void> _poll(QueueItem item) async {
    var errors = 0;
    var unknownPolls = 0;
    final timeout = item.isVideo ? videoPollTimeout : photoPollTimeout;
    final clock = Stopwatch()..start();
    while (!_disposed && _items.contains(item)) {
      if (clock.elapsed >= timeout) {
        await _fail(item, 'timeout', Strings.jobTimeout);
        return;
      }
      await Future<void>.delayed(pollInterval);
      if (_disposed || !_items.contains(item)) return;
      final Job job;
      try {
        job = await api.getJob(item.jobId!);
        errors = 0;
      } on ApiException catch (e) {
        if (e.retryable && ++errors < maxPollErrors) continue;
        await _fail(item, e.code ?? 'error', e.message);
        return;
      }
      if (job.isSuperseded) {
        // A newer upload replaced this result: only the inspection needs re-reading.
        await _refreshInspection(item.inspectionId);
        await _complete(item);
        return;
      }
      switch (job.state) {
        case JobState.done:
          await _refreshInspection(item.inspectionId);
          await _complete(item);
          return;
        case JobState.failed:
          await _fail(
            item,
            job.error?.code ?? 'job_failed',
            job.error?.message ?? 'processing failed',
          );
          return;
        case JobState.unknown:
          if (++unknownPolls >= maxUnknownPolls) {
            await _fail(item, 'job_unknown', Strings.jobUnknown);
            return;
          }
          item.progress = job.progress;
          _changed();
        case JobState.queued || JobState.running:
          unknownPolls = 0;
          item.progress = job.progress;
          _changed();
      }
    }
  }

  Future<void> _refreshInspection(String inspectionId) async {
    final stamp = readStamp?.call();
    try {
      final inspection = await api.getInspection(inspectionId);
      if (_disposed) return;
      final stamped = onStampedInspection;
      if (stamped != null && stamp != null) {
        stamped(inspection, stamp);
      } else {
        onInspection?.call(inspection);
      }
    } on ApiException catch (e) {
      developer.log('inspection refresh failed: ${e.code}', name: 'rodi.queue');
    }
  }

  Future<void> _complete(QueueItem item) async {
    item.state = UploadState.done;
    item.errorCode = null;
    item.errorMessage = null;
    // Photos stay on disk: a later "add another" resends the whole slot. Only the video is released.
    final path = item.path;
    item.path = null;
    if (path != null) await store.deleteFile(path);
    await _persist();
    _changed();
  }

  /// Marks [item] failed; the returned future completes once that state is on disk. Callers inside a
  /// queue task await it, so the task (and therefore [idle]) never ends with a manifest write still pending.
  Future<void> _fail(QueueItem item, String code, String message) {
    item.state = UploadState.failed;
    item.errorCode = code;
    item.errorMessage = message;
    // Snapshot taken now, before listeners can mutate anything.
    final saved = _persist();
    _changed();
    return saved;
  }
}
