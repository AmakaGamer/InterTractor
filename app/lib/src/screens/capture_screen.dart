import 'package:flutter/material.dart';

import '../capture/capture_service.dart';
import '../capture/screen_awake.dart';
import '../capture/shot_plan.dart';
import '../l10n/strings.dart';
import '../state/inspection_controller.dart';
import '../models/models.dart';
import '../state/queue_store.dart';
import '../widgets/camera_guard.dart';
import '../widgets/shot_header.dart';
import '../widgets/upload_badge.dart';
import 'video_screen.dart';

/// Capture flow host: owns the camera for both stages (8 tyre photos at full resolution, then the walk-around video at
/// 1080p); the camera is reopened when the stage changes. Calls [onFinished] when the video has been queued.
class CaptureScreen extends StatefulWidget {
  const CaptureScreen({
    super.key,
    required this.controller,
    required this.onFinished,
    this.videoMaxDuration = defaultVideoMaxDuration,
  });

  final InspectionController controller;
  final VoidCallback onFinished;
  final Duration videoMaxDuration;

  @override
  State<CaptureScreen> createState() => _CaptureScreenState();
}

class _CaptureScreenState extends State<CaptureScreen> {
  late bool _videoStage = widget.controller.photosComplete;
  bool _returnedToPhotos = false;
  final _releaseHook = CameraReleaseHook();

  @override
  void initState() {
    super.initState();
    ScreenAwake.set(on: true);
  }

  @override
  void dispose() {
    ScreenAwake.set(on: false);
    super.dispose();
  }

  /// Android back / swipe: never leave silently. Uploaded photos stay in the queue (nothing is reset here);
  /// the check-in is resumed from "Continuar inspección".
  Future<void> _onPop(bool didPop, Object? result) async {
    if (didPop) return;
    if (widget.controller.isRecording) {
      ScaffoldMessenger.of(context)
        ..hideCurrentSnackBar()
        ..showSnackBar(
          const SnackBar(content: Text(Strings.stopRecordingFirst)),
        );
      return;
    }
    final leave = await showDialog<bool>(
      context: context,
      builder: (context) => AlertDialog(
        title: const Text(Strings.leaveTitle),
        content: const Text(Strings.leaveBody),
        actions: [
          TextButton(
            key: const Key('leave-stay'),
            onPressed: () => Navigator.of(context).pop(false),
            child: const Text(Strings.leaveStay),
          ),
          FilledButton(
            key: const Key('leave-exit'),
            onPressed: () => Navigator.of(context).pop(true),
            child: const Text(Strings.leaveExit),
          ),
        ],
      ),
    );
    if (leave == true && mounted) Navigator.of(context).pop();
  }

  @override
  Widget build(BuildContext context) {
    return PopScope<Object?>(
      canPop: false,
      onPopInvokedWithResult: _onPop,
      child: _scaffold(),
    );
  }

  Widget _scaffold() {
    return Scaffold(
      backgroundColor: Colors.black,
      body: CameraGuard(
        capture: widget.controller.capture,
        releaseHook: _releaseHook,
        mode: _videoStage ? CaptureMode.video : CaptureMode.photo,
        builder: (_) => _videoStage
            ? VideoScreen(
                controller: widget.controller,
                onFinished: widget.onFinished,
                maxDuration: widget.videoMaxDuration,
                releaseHook: _releaseHook,
                onBack: () => setState(() {
                  _videoStage = false;
                  _returnedToPhotos = true;
                }),
              )
            : PhotoStage(
                controller: widget.controller,
                autoAdvance: !_returnedToPhotos,
                onPhotosDone: () => setState(() => _videoStage = true),
              ),
      ),
    );
  }
}

/// Live preview, shutter, current slot, progress, "Añadir otra", "Repetir" and per-slot upload chips.
class PhotoStage extends StatefulWidget {
  const PhotoStage({
    super.key,
    required this.controller,
    required this.onPhotosDone,
    this.autoAdvance = true,
  });

  final InspectionController controller;
  final VoidCallback onPhotosDone;

  /// Jump to the video as soon as the last required photo is taken.
  final bool autoAdvance;

  @override
  State<PhotoStage> createState() => _PhotoStageState();
}

class _PhotoStageState extends State<PhotoStage> {
  bool _busy = false;

  InspectionController get _c => widget.controller;

  Future<void> _shoot({ShotSlot? slot}) async {
    if (_busy) return;
    setState(() => _busy = true);
    try {
      final outcome = await _c.shoot(slot: slot);
      if (!mounted) return;
      if (!outcome.isQueued) {
        _toast(Strings.retakeMessage);
      } else if (widget.autoAdvance && _c.photosComplete) {
        widget.onPhotosDone();
      }
    } on CaptureException {
      _toast(Strings.captureFailed);
    } on StateError {
      // slot full or no inspection: the buttons are disabled in those cases, nothing to do
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _redo() async {
    if (_busy) return;
    setState(() => _busy = true);
    try {
      await _c.redoLast();
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  void _toast(String message) {
    ScaffoldMessenger.of(context)
      ..hideCurrentSnackBar()
      ..showSnackBar(SnackBar(content: Text(message)));
  }

  @override
  Widget build(BuildContext context) {
    return ListenableBuilder(
      listenable: _c,
      builder: (context, _) {
        final current = _c.currentSlot;
        final lastSlotId = _c.queue.lastPhotoSlotId;
        final lastSlot = lastSlotId == null
            ? null
            : _c.plan.slotById(lastSlotId);
        final headerSlot = current ?? _c.plan.slots.last;
        return Stack(
          children: [
            Positioned.fill(child: _c.capture.preview()),
            SafeArea(
              child: Column(
                children: [
                  ShotHeader(
                    slot: headerSlot,
                    taken: _c.requiredShotsTaken,
                    total: _c.plan.requiredPhotoCount,
                  ),
                  const Spacer(),
                  _Chips(controller: _c),
                  const SizedBox(height: 8),
                  _Controls(
                    busy: _busy,
                    onShutter: current == null ? null : () => _shoot(),
                    onContinue: current == null ? widget.onPhotosDone : null,
                    onAddAnother: lastSlot != null && _c.canAddAnother(lastSlot)
                        ? () => _shoot(slot: lastSlot)
                        : null,
                    addAnotherCount: lastSlot == null
                        ? 0
                        : _c.shotsFor(lastSlot),
                    addAnotherMax: lastSlot?.maxShots ?? 0,
                    onRedo: lastSlot == null ? null : _redo,
                  ),
                ],
              ),
            ),
          ],
        );
      },
    );
  }
}

class _Controls extends StatelessWidget {
  const _Controls({
    required this.busy,
    required this.onShutter,
    required this.onContinue,
    required this.onAddAnother,
    required this.addAnotherCount,
    required this.addAnotherMax,
    required this.onRedo,
  });

  final bool busy;
  final VoidCallback? onShutter;
  final VoidCallback? onContinue;
  final VoidCallback? onAddAnother;
  final int addAnotherCount;
  final int addAnotherMax;
  final VoidCallback? onRedo;

  @override
  Widget build(BuildContext context) {
    return Material(
      color: Colors.black54,
      child: Padding(
        padding: const EdgeInsets.fromLTRB(12, 12, 12, 20),
        child: Row(
          mainAxisAlignment: MainAxisAlignment.spaceBetween,
          children: [
            Expanded(
              child: TextButton.icon(
                key: const Key('redo'),
                onPressed: busy ? null : onRedo,
                icon: const Icon(Icons.undo),
                label: const Text(Strings.redo),
              ),
            ),
            if (onContinue != null)
              FilledButton(
                key: const Key('continue-video'),
                onPressed: onContinue,
                style: FilledButton.styleFrom(minimumSize: const Size(160, 72)),
                child: const Text(Strings.continueToVideo),
              )
            else
              SizedBox.square(
                dimension: 88,
                child: Tooltip(
                  message: Strings.shutter,
                  child: FilledButton(
                    key: const Key('shutter'),
                    onPressed: busy ? null : onShutter,
                    style: FilledButton.styleFrom(
                      shape: const CircleBorder(),
                      padding: EdgeInsets.zero,
                    ),
                    child: busy
                        ? const SizedBox.square(
                            dimension: 28,
                            child: CircularProgressIndicator(strokeWidth: 3),
                          )
                        : const Icon(Icons.camera_alt, size: 44),
                  ),
                ),
              ),
            Expanded(
              child: TextButton.icon(
                key: const Key('add-another'),
                onPressed: busy ? null : onAddAnother,
                icon: const Icon(Icons.add_a_photo),
                label: Text(
                  addAnotherMax == 0
                      ? Strings.addAnother
                      : '${Strings.addAnother} ($addAnotherCount/$addAnotherMax)',
                  textAlign: TextAlign.center,
                ),
              ),
            ),
          ],
        ),
      ),
    );
  }
}

String _shortPosition(TyrePosition position) => switch (position) {
  TyrePosition.fl => Strings.posFlShort,
  TyrePosition.fr => Strings.posFrShort,
  TyrePosition.rl => Strings.posRlShort,
  TyrePosition.rr => Strings.posRrShort,
  _ => positionName(position),
};

/// One chip per slot that already has a photo, in plan order, with its upload status.
class _Chips extends StatelessWidget {
  const _Chips({required this.controller});

  final InspectionController controller;

  @override
  Widget build(BuildContext context) {
    final queue = controller.queue;
    final chips = <Widget>[];
    for (final slot in controller.plan.slots) {
      final QueueItem? item = queue.items
          .where((i) => !i.isVideo && i.slotId == slot.id)
          .firstOrNull;
      if (item == null) continue;
      chips.add(
        Padding(
          padding: const EdgeInsets.only(right: 8),
          child: UploadBadge(
            label: '${_shortPosition(slot.position)} · ${kindName(slot.kind)}',
            item: item,
            shots: item.shotCount,
            onRetry: () => queue.retry(item.id),
          ),
        ),
      );
    }
    if (chips.isEmpty) return const SizedBox.shrink();
    return SizedBox(
      height: 48,
      child: ListView(
        scrollDirection: Axis.horizontal,
        padding: const EdgeInsets.symmetric(horizontal: 12),
        children: chips,
      ),
    );
  }
}
