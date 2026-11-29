import 'dart:developer' as developer;

import 'package:flutter/foundation.dart';

import '../api/api_client.dart';
import '../api/rodi_api.dart';
import '../capture/capture_service.dart';
import '../capture/image_processor.dart';
import '../capture/media_picker.dart';
import '../capture/quality_gate.dart';
import '../capture/shot_plan.dart';
import '../models/models.dart';
import 'queue_store.dart';
import 'upload_queue.dart';

/// Result of [InspectionController.shoot].
class ShotOutcome {
  const ShotOutcome.queued(QueueItem this.item)
    : verdict = null,
      slot = null,
      heldJpeg = null;
  const ShotOutcome.retake(
    QualityVerdict this.verdict, {
    this.slot,
    this.heldJpeg,
  }) : item = null;

  /// The queued upload, or null when the quality gate asked for a retake.
  final QueueItem? item;
  final QualityVerdict? verdict;

  /// Retake only: the slot the photo was for and the downscaled photo, kept so the receptionist can
  /// choose "Usar igualmente" ([InspectionController.keepAnyway]) without shooting again.
  final ShotSlot? slot;
  final Uint8List? heldJpeg;

  bool get isQueued => item != null;
}

/// Raised by [InspectionController.startVideo]/[InspectionController.stopVideo] when the video could not
/// be started, stopped or queued (the UI shows a message and lets the receptionist record again).
class VideoException implements Exception {
  const VideoException(this.message, {this.cause});

  final String message;
  final Object? cause;

  @override
  String toString() => 'VideoException: $message';
}

/// Orchestrates one check-in: inspection id, shot plan progress, camera, queue. No UI.
class InspectionController extends ChangeNotifier {
  InspectionController({
    required this.api,
    required this.queue,
    required this.capture,
    required this.imageProcessor,
    this.qualityGate = const PassAllQualityGate(),
    this.picker,
    ShotPlan? plan,
  }) : plan = plan ?? ShotPlan.standard() {
    queue.addListener(notifyListeners);
    queue.onInspection = onInspection;
    queue.readStamp = beginRead;
    queue.onStampedInspection = _onStamped;
  }

  final RodiApi api;
  final UploadQueue queue;
  final CaptureService capture;
  final ImageProcessor imageProcessor;
  final QualityGate qualityGate;
  final ShotPlan plan;

  /// Gallery / file picker for existing photos and videos; null hides the "Galería" buttons.
  final MediaPicker? picker;

  Inspection? _inspection;
  Future<void>? _starting;
  bool _recording = false;
  bool _disposed = false;

  // Freshness: every GET takes a stamp when it starts; a state change (PUT response, reset) takes one when it
  // is applied. A response whose stamp is below the last applied one started before newer data: dropped.
  int _stampCounter = 0;
  int _appliedStamp = 0;

  Inspection? get inspection => _inspection;
  String? get inspectionId => queue.inspectionId;
  bool get hasInspection => queue.inspectionId != null;
  bool get isRecording => _recording;

  /// First slot still missing its minimum photos; null once every required photo is taken.
  ShotSlot? get currentSlot => plan.firstOpenSlot(queue.shotsBySlotId);

  /// Photos taken for [slot] (any upload state).
  int shotsFor(ShotSlot slot) => queue.shotsBySlotId[slot.id] ?? 0;

  bool canAddAnother(ShotSlot slot) =>
      shotsFor(slot) >= slot.minShots && shotsFor(slot) < slot.maxShots;

  /// Required photos taken so far (capped per slot at its minimum), for "3 / 9" style counters.
  int get requiredShotsTaken =>
      plan.slots.fold(0, (sum, s) => sum + shotsFor(s).clamp(0, s.minShots));

  bool get photosComplete => currentSlot == null;

  bool get videoQueued => queue.items.any((i) => i.isVideo);

  /// Restores a persisted check-in after an app restart and resumes uploads.
  Future<void> restore() async {
    await queue.restore();
    final id = queue.inspectionId;
    if (id == null) return;
    final stamp = beginRead();
    try {
      _apply(await api.getInspection(id), stamp);
    } on ApiException catch (e) {
      // Inspection gone (404) or server down: queue items will fail/resume on their own.
      developer.log(
        'restore: inspection fetch failed: ${e.code}',
        name: 'rodi.controller',
      );
    }
    _notify();
  }

  /// Adopts an inspection created elsewhere (the vehicle screen) and opens a clean queue.
  Future<void> begin(Inspection created) async {
    _startFresh();
    await queue.reset(created.inspectionId);
    _inspection = created;
    _notify();
  }

  /// Forgets the previous car: its in-flight reads must not show up in the new inspection.
  void _startFresh() {
    _inspection = null;
    _appliedStamp = ++_stampCounter;
  }

  /// Creates the inspection (201) and opens a clean queue. Double-tap safe: concurrent calls share one request.
  Future<void> start({Vehicle? vehicle}) {
    return _starting ??= _start(vehicle).whenComplete(() => _starting = null);
  }

  Future<void> _start(Vehicle? vehicle) async {
    final created = await api.createInspection(vehicle: vehicle);
    _startFresh();
    await queue.reset(created.inspectionId);
    _inspection = created;
    _notify();
  }

  /// Takes a photo for [slot] (default: [currentSlot]), downscales, runs the quality gate, queues it.
  /// Throws [StateError] when no inspection is open or the slot is full, [CaptureException] on camera errors.
  Future<ShotOutcome> shoot({ShotSlot? slot}) async {
    final target = _shotTarget(slot);
    return _processShot(await capture.takePhoto(), target);
  }

  /// Like [shoot] but with a photo chosen from the gallery / a file ([picker]); same downscale, quality
  /// check and queue as a camera shot. Returns null when the user cancelled the picker.
  /// Throws [StateError] when there is no [picker], no open inspection or the slot is full.
  Future<ShotOutcome?> shootFromGallery({ShotSlot? slot}) async {
    final pick = picker;
    if (pick == null) throw StateError('No media picker');
    final target = _shotTarget(slot);
    final raw = await pick.pickPhoto();
    if (raw == null || raw.isEmpty) return null;
    return _processShot(raw, target);
  }

  /// Picks an existing walk-around video and queues it, like [stopVideo]. Null when cancelled.
  Future<QueueItem?> pickVideo() async {
    final pick = picker;
    if (pick == null) throw StateError('No media picker');
    if (!hasInspection) throw StateError('No open inspection');
    final path = await pick.pickVideo();
    if (path == null || path.isEmpty) return null;
    try {
      return await queue.enqueueVideo(path);
    } on Object catch (e) {
      throw VideoException('could not queue the picked video', cause: e);
    }
  }

  ShotSlot _shotTarget(ShotSlot? slot) {
    final target = slot ?? currentSlot;
    if (!hasInspection) throw StateError('No open inspection');
    if (target == null) throw StateError('All required photos are taken');
    if (shotsFor(target) >= target.maxShots) {
      throw StateError('Slot ${target.id} is full');
    }
    return target;
  }

  Future<ShotOutcome> _processShot(Uint8List raw, ShotSlot target) async {
    final jpeg = await imageProcessor.downscale(raw);
    final verdict = await qualityGate.check(jpeg);
    if (!verdict.ok) {
      return ShotOutcome.retake(verdict, slot: target, heldJpeg: jpeg);
    }
    final item = await queue.enqueuePhoto(
      slotId: target.id,
      position: target.position,
      kind: target.kind,
      jpegBytes: jpeg,
    );
    return ShotOutcome.queued(item);
  }

  /// "Usar igualmente" after a quality warning: queues the held photo as it is (the server measures it again).
  /// Throws [StateError] when the outcome holds no photo or its slot is full by now.
  Future<QueueItem> keepAnyway(ShotOutcome outcome) async {
    final slot = outcome.slot;
    final jpeg = outcome.heldJpeg;
    if (slot == null || jpeg == null) throw StateError('Nothing to keep');
    if (!hasInspection) throw StateError('No open inspection');
    if (shotsFor(slot) >= slot.maxShots) {
      throw StateError('Slot ${slot.id} is full');
    }
    return queue.enqueuePhoto(
      slotId: slot.id,
      position: slot.position,
      kind: slot.kind,
      jpegBytes: jpeg,
    );
  }

  /// "Repetir": drops the newest photo (undo). Returns false when there is none. A photo that already
  /// reached the server is simply superseded by the next upload of that slot.
  Future<bool> redoLast() async {
    final slotId = queue.lastPhotoSlotId;
    if (slotId == null) return false;
    return queue.removeLastShot(slotId);
  }

  /// Starts recording. Throws [VideoException] (or [CaptureException] from the camera itself).
  Future<void> startVideo() async {
    if (!hasInspection) throw StateError('No open inspection');
    try {
      await capture.startVideo();
    } on CaptureException {
      rethrow;
    } on Object catch (e) {
      throw VideoException('could not start recording', cause: e);
    }
    _recording = true;
    _notify();
  }

  /// Stops recording and queues the video for upload. Recording state is always cleared; failures surface as
  /// [VideoException] (or [CaptureException] from the camera itself).
  Future<QueueItem> stopVideo() async {
    try {
      final path = await capture.stopVideo();
      _recording = false;
      return await queue.enqueueVideo(path);
    } on CaptureException {
      rethrow;
    } on Object catch (e) {
      throw VideoException('could not save the video', cause: e);
    } finally {
      _recording = false;
      _notify();
    }
  }

  /// Re-reads the inspection (e.g. after a manual edit). A response overtaken by newer data is ignored.
  Future<void> refresh() async {
    final id = queue.inspectionId;
    if (id == null) return;
    final stamp = beginRead();
    final fetched = await api.getInspection(id);
    if (_apply(fetched, stamp)) _notify();
  }

  /// Stamp for a read that is about to start; pass it to the matching apply call.
  int beginRead() => ++_stampCounter;

  /// Receives an up-to-date inspection (queue job finished, or a manual PUT response). Ignored when it
  /// belongs to another inspection than the current one.
  void onInspection(Inspection inspection) {
    if (_apply(inspection, ++_stampCounter)) _notify();
  }

  void _onStamped(Inspection inspection, int stamp) {
    if (_apply(inspection, stamp)) _notify();
  }

  bool _apply(Inspection inspection, int stamp) {
    if (inspection.inspectionId != queue.inspectionId) return false;
    if (stamp < _appliedStamp) return false;
    _appliedStamp = stamp;
    _inspection = inspection;
    return true;
  }

  void _notify() {
    if (!_disposed) notifyListeners();
  }

  @override
  void dispose() {
    _disposed = true;
    queue.removeListener(notifyListeners);
    super.dispose();
  }
}
