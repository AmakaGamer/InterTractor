import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import '../api/rodi_api.dart';
import '../capture/capture_service.dart';
import '../capture/file_capture_service.dart';
import '../capture/screen_awake.dart';
import '../capture/shot_plan.dart';
import '../l10n/strings.dart';
import '../state/inspection_controller.dart';
import '../models/models.dart';
import '../state/queue_store.dart';
import '../theme/rodi_theme.dart';
import '../widgets/camera_guard.dart';
import '../widgets/car_tyre_map.dart';
import '../widgets/framing_guide.dart';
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
    return Theme(data: rodiDarkTheme, child: _scaffoldBody());
  }

  Widget _scaffoldBody() {
    return Scaffold(
      backgroundColor: RodiColors.ink,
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

/// Tyre photos: live preview with a framing guide, the car map (tap a wheel to shoot it), shutter with flash and
/// haptics, "Añadir otra", "Repetir", per-slot upload chips and the advisory quality check.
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

class _PhotoStageState extends State<PhotoStage>
    with TickerProviderStateMixin {
  bool _busy = false;

  /// Slot picked by the receptionist (wheel or kind tap); null = follow the plan order.
  ShotSlot? _chosen;

  late final AnimationController _flash = AnimationController(
    vsync: this,
    duration: const Duration(milliseconds: 260),
  );

  /// Post-shot confirmation pill ("Flanco guardado · Ahora: Banda"): fades in, stays, fades out (finite).
  late final AnimationController _feedback = AnimationController(
    vsync: this,
    duration: const Duration(milliseconds: 2200),
  );
  String? _feedbackText;

  InspectionController get _c => widget.controller;

  @override
  void dispose() {
    _flash.dispose();
    _feedback.dispose();
    super.dispose();
  }

  ShotSlot? get _active => _chosen ?? _c.currentSlot;

  ShotSlot? _slotOf(TyrePosition position, TyreShotKind kind) {
    for (final s in _c.plan.slots) {
      if (s.position == position && s.kind == kind) return s;
    }
    return null;
  }

  Iterable<ShotSlot> _slotsOf(TyrePosition position) =>
      _c.plan.slots.where((s) => s.position == position);

  bool _tyreComplete(TyrePosition position) =>
      _slotsOf(position).every((s) => _c.shotsFor(s) >= s.minShots);

  ShotMark _mark(ShotSlot? slot) {
    if (slot == null || _c.shotsFor(slot) == 0) return ShotMark.empty;
    final item = _c.queue.items
        .where((i) => !i.isVideo && i.slotId == slot.id)
        .firstOrNull;
    return switch (item?.state) {
      UploadState.done => ShotMark.done,
      UploadState.failed => ShotMark.failed,
      _ => ShotMark.uploading,
    };
  }

  Map<TyrePosition, WheelStatus> get _wheels => {
    for (final p in carWheels)
      p: WheelStatus(
        sidewall: _mark(_slotOf(p, TyreShotKind.sidewall)),
        tread: _mark(_slotOf(p, TyreShotKind.tread)),
      ),
  };

  void _select(ShotSlot? slot) {
    if (slot == null || _busy) return;
    HapticFeedback.selectionClick();
    setState(() => _chosen = slot == _c.currentSlot ? null : slot);
  }

  void _onWheelTap(TyrePosition position) {
    final slots = _slotsOf(position).toList();
    if (slots.isEmpty) return;
    final open = slots.where((s) => _c.shotsFor(s) < s.minShots).firstOrNull;
    final roomy = slots.where((s) => _c.shotsFor(s) < s.maxShots).firstOrNull;
    _select(open ?? roomy ?? slots.first);
  }

  void _onKindTap(TyreShotKind kind) {
    final active = _active ?? _c.plan.slots.last;
    _select(_slotOf(active.position, kind));
  }

  /// After a photo of [slot] is queued: stay on the tyre until both photos exist, then follow the plan.
  void _advanceAfter(ShotSlot slot) {
    final wasComplete = _tyreComplete(slot.position);
    if (_chosen != null && _c.shotsFor(_chosen!) >= _chosen!.minShots) {
      final nextInTyre = _slotsOf(
        slot.position,
      ).where((s) => _c.shotsFor(s) < s.minShots).firstOrNull;
      _chosen = nextInTyre;
    }
    if (wasComplete) HapticFeedback.heavyImpact();
    final next = _active;
    _feedbackText = wasComplete
        ? (next == null
              ? Strings.tyreDone(positionName(slot.position))
              : Strings.tyreDoneNext(
                  positionName(slot.position),
                  positionName(next.position),
                ))
        : Strings.savedNext(
            kindName(slot.kind),
            next == null ? null : kindName(next.kind),
            feminine: slot.kind == TyreShotKind.tread,
          );
    _feedback.forward(from: 0);
  }

  /// Camera shot, or with [gallery] a photo chosen from the gallery / a file (same checks and queue).
  Future<void> _shoot({ShotSlot? slot, bool gallery = false}) async {
    if (_busy) return;
    final target = slot ?? _active;
    if (target == null) return;
    setState(() => _busy = true);
    if (!gallery) HapticFeedback.mediumImpact();
    try {
      final outcome = gallery
          ? await _c.shootFromGallery(slot: target)
          : await _c.shoot(slot: target);
      if (!mounted || outcome == null) return; // picker cancelled
      if (outcome.isQueued) {
        _flash.forward(from: 0);
        setState(() => _advanceAfter(target));
      } else {
        setState(() => _busy = false);
        final keep = await _askQuality(outcome);
        if (!mounted) return;
        if (keep == true) {
          setState(() => _busy = true);
          await _c.keepAnyway(outcome);
          if (!mounted) return;
          setState(() => _advanceAfter(target));
        } else {
          return;
        }
      }
      if (widget.autoAdvance && _c.photosComplete && _chosen == null) {
        widget.onPhotosDone();
      }
    } on CaptureException catch (e) {
      if (!e.isCancelled) _toast(Strings.captureFailed);
    } on StateError {
      // slot full or no inspection: the buttons are disabled in those cases, nothing to do
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<bool?> _askQuality(ShotOutcome outcome) {
    return showModalBottomSheet<bool>(
      context: context,
      isScrollControlled: true,
      builder: (context) => _QualitySheet(outcome: outcome),
    );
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
        final chosen = _chosen;
        if (chosen != null && _c.plan.slotById(chosen.id) == null) {
          _chosen = null;
        }
        final active = _active;
        final lastSlotId = _c.queue.lastPhotoSlotId;
        final lastSlot = lastSlotId == null
            ? null
            : _c.plan.slotById(lastSlotId);
        final headerSlot = active ?? _c.plan.slots.last;
        final complete = _c.photosComplete;
        final full = active != null && _c.shotsFor(active) >= active.maxShots;
        final capture = _c.capture;
        return Stack(
          children: [
            Positioned.fill(child: capture.preview()),
            if (active != null && !full)
              Positioned.fill(child: FramingGuide(kind: active.kind)),
            Positioned.fill(
              child: IgnorePointer(
                child: AnimatedBuilder(
                  animation: _flash,
                  builder: (context, _) => ColoredBox(
                    color: Colors.white.withValues(
                      alpha: _flash.isAnimating ? 0.55 * (1 - _flash.value) : 0,
                    ),
                  ),
                ),
              ),
            ),
            SafeArea(
              child: Column(
                children: [
                  ShotHeader(
                    slot: headerSlot,
                    taken: _c.requiredShotsTaken,
                    total: _c.plan.requiredPhotoCount,
                    wheels: _wheels,
                    activePosition: active?.position,
                    activeKind: active?.kind,
                    onWheelTap: _busy ? null : _onWheelTap,
                    onKindTap: _busy || active == null ? null : _onKindTap,
                    shotsOfKind: (kind) {
                      final s = _slotOf(headerSlot.position, kind);
                      return s == null ? 0 : _c.shotsFor(s);
                    },
                    allDone: complete && chosen == null,
                    torch: capture is TorchCapable
                        ? capture as TorchCapable
                        : null,
                  ),
                  if (_c.requiredShotsTaken == 0 && chosen == null)
                    const Padding(
                      padding: EdgeInsets.only(top: RodiSpace.s),
                      child: _Pill(
                        icon: Icons.touch_app_rounded,
                        text: Strings.tapWheelHint,
                      ),
                    ),
                  const Spacer(),
                  AnimatedBuilder(
                    animation: _feedback,
                    builder: (context, _) {
                      final v = _feedback.value;
                      if (!_feedback.isAnimating || _feedbackText == null) {
                        return const SizedBox.shrink();
                      }
                      final opacity = v < 0.1
                          ? v * 10
                          : (v > 0.8 ? (1 - v) * 5 : 1.0);
                      return Opacity(
                        opacity: opacity.clamp(0.0, 1.0),
                        child: Transform.translate(
                          offset: Offset(0, 8 * (1 - opacity)),
                          child: Padding(
                            padding: const EdgeInsets.only(
                              bottom: RodiSpace.s,
                            ),
                            child: _Pill(
                              key: const Key('shot-feedback'),
                              icon: Icons.check_circle_rounded,
                              iconColor: RodiColors.success,
                              text: _feedbackText!,
                              strong: true,
                            ),
                          ),
                        ),
                      );
                    },
                  ),
                  if (complete && chosen != null)
                    Padding(
                      padding: const EdgeInsets.only(bottom: RodiSpace.s),
                      child: FilledButton.icon(
                        key: const Key('continue-video'),
                        onPressed: _busy ? null : widget.onPhotosDone,
                        icon: const Icon(Icons.videocam_rounded),
                        label: const Text(Strings.continueToVideo),
                      ),
                    ),
                  _Chips(controller: _c),
                  Padding(
                    padding: const EdgeInsets.only(top: RodiSpace.s),
                    child: Wrap(
                      alignment: WrapAlignment.center,
                      spacing: RodiSpace.s,
                      children: [
                        // On the laptop build the shutter already opens a file, so this one is phone-only.
                        if (_c.picker != null &&
                            capture is! FileCaptureService &&
                            active != null &&
                            !full)
                          OutlinedButton.icon(
                            key: const Key('from-gallery'),
                            onPressed: _busy
                                ? null
                                : () => _shoot(gallery: true),
                            icon: const Icon(Icons.photo_library_rounded),
                            label: const Text(Strings.fromGallery),
                            style: OutlinedButton.styleFrom(
                              minimumSize: const Size(48, 48),
                            ),
                          ),
                        // Testing one tyre (or a tyre is not accessible): go on without the other photos.
                        if (!complete)
                          TextButton.icon(
                            key: const Key('skip-photos'),
                            onPressed: _busy ? null : widget.onPhotosDone,
                            icon: const Icon(Icons.skip_next_rounded),
                            label: const Text(Strings.skipPhotos),
                            style: TextButton.styleFrom(
                              foregroundColor: RodiColors.white,
                              minimumSize: const Size(48, 48),
                            ),
                          ),
                      ],
                    ),
                  ),
                  const SizedBox(height: RodiSpace.s),
                  _Controls(
                    busy: _busy,
                    onShutter: active == null || full ? null : () => _shoot(),
                    shutterHint: full ? Strings.slotFull : null,
                    onContinue: complete && chosen == null
                        ? widget.onPhotosDone
                        : null,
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

/// Advisory quality warning: the photo, what is wrong in one line, how to fix it, and the choice.
class _QualitySheet extends StatelessWidget {
  const _QualitySheet({required this.outcome});

  final ShotOutcome outcome;

  @override
  Widget build(BuildContext context) {
    final text = Theme.of(context).textTheme;
    final reason = outcome.verdict?.reason;
    final jpeg = outcome.heldJpeg;
    final icon = switch (reason) {
      'dark' => Icons.flashlight_on_rounded,
      'glare' => Icons.wb_sunny_rounded,
      _ => Icons.blur_on_rounded,
    };
    return SafeArea(
      child: Padding(
        padding: const EdgeInsets.fromLTRB(
          RodiSpace.xl,
          0,
          RodiSpace.xl,
          RodiSpace.xl,
        ),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Row(
              children: [
                ClipRRect(
                  borderRadius: BorderRadius.circular(RodiRadius.m),
                  child: SizedBox.square(
                    dimension: 88,
                    child: jpeg == null
                        ? _thumbFallback(icon)
                        : Image.memory(
                            jpeg,
                            fit: BoxFit.cover,
                            gaplessPlayback: true,
                            errorBuilder: (_, _, _) => _thumbFallback(icon),
                          ),
                  ),
                ),
                const SizedBox(width: RodiSpace.l),
                Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Row(
                        children: [
                          Icon(icon, color: RodiColors.yellow, size: 22),
                          const SizedBox(width: RodiSpace.s),
                          Flexible(
                            child: Text(
                              Strings.qualityTitle(reason),
                              style: text.titleLarge,
                            ),
                          ),
                        ],
                      ),
                      const SizedBox(height: RodiSpace.xs),
                      Text(Strings.qualityHint(reason), style: text.bodyMedium),
                    ],
                  ),
                ),
              ],
            ),
            const SizedBox(height: RodiSpace.xl),
            FilledButton.icon(
              key: const Key('quality-retake'),
              onPressed: () => Navigator.of(context).pop(false),
              icon: const Icon(Icons.camera_alt_rounded),
              label: const Text(Strings.qualityRetake),
            ),
            const SizedBox(height: RodiSpace.s),
            OutlinedButton(
              key: const Key('quality-keep'),
              onPressed: () => Navigator.of(context).pop(true),
              child: const Text(Strings.qualityKeep),
            ),
          ],
        ),
      ),
    );
  }

  Widget _thumbFallback(IconData icon) => ColoredBox(
    color: RodiColors.graphite,
    child: Icon(icon, color: RodiColors.steel, size: 36),
  );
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
    this.shutterHint,
  });

  final bool busy;
  final VoidCallback? onShutter;
  final VoidCallback? onContinue;
  final VoidCallback? onAddAnother;
  final int addAnotherCount;
  final int addAnotherMax;
  final VoidCallback? onRedo;
  final String? shutterHint;

  @override
  Widget build(BuildContext context) {
    final text = Theme.of(context).textTheme;
    return Container(
      padding: const EdgeInsets.fromLTRB(
        RodiSpace.m,
        RodiSpace.l,
        RodiSpace.m,
        RodiSpace.xl,
      ),
      decoration: BoxDecoration(
        gradient: LinearGradient(
          begin: Alignment.topCenter,
          end: Alignment.bottomCenter,
          colors: [
            RodiColors.ink.withValues(alpha: 0),
            RodiColors.ink.withValues(alpha: 0.85),
          ],
        ),
      ),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.center,
        children: [
          Expanded(
            child: _SideAction(
              buttonKey: const Key('redo'),
              icon: Icons.undo_rounded,
              label: Strings.redo,
              onPressed: busy ? null : onRedo,
            ),
          ),
          AnimatedSwitcher(
            duration: RodiMotion.of(context, RodiMotion.base),
            transitionBuilder: (child, a) =>
                ScaleTransition(scale: a, child: child),
            child: onContinue != null
                ? FilledButton.icon(
                    key: const Key('continue-video'),
                    onPressed: onContinue,
                    style: FilledButton.styleFrom(
                      minimumSize: const Size(168, 72),
                      shape: RoundedRectangleBorder(
                        borderRadius: BorderRadius.circular(RodiRadius.l),
                      ),
                    ),
                    icon: const Icon(Icons.videocam_rounded),
                    label: Text(
                      Strings.continueToVideo,
                      style: text.labelLarge?.copyWith(color: RodiColors.ink),
                    ),
                  )
                : _Shutter(busy: busy, onPressed: onShutter, hint: shutterHint),
          ),
          Expanded(
            child: _SideAction(
              buttonKey: const Key('add-another'),
              icon: Icons.add_a_photo_rounded,
              label: addAnotherMax == 0
                  ? Strings.addAnother
                  : '${Strings.addAnother} ($addAnotherCount/$addAnotherMax)',
              onPressed: busy ? null : onAddAnother,
            ),
          ),
        ],
      ),
    );
  }
}

/// Icon over a short label; a TextButton so tests and accessibility see one button.
class _SideAction extends StatelessWidget {
  const _SideAction({
    required this.buttonKey,
    required this.icon,
    required this.label,
    required this.onPressed,
  });

  final Key buttonKey;
  final IconData icon;
  final String label;
  final VoidCallback? onPressed;

  @override
  Widget build(BuildContext context) {
    final enabled = onPressed != null;
    final color = enabled
        ? RodiColors.white
        : RodiColors.steel.withValues(alpha: 0.6);
    return TextButton(
      key: buttonKey,
      onPressed: onPressed,
      style: TextButton.styleFrom(
        foregroundColor: RodiColors.white,
        padding: const EdgeInsets.symmetric(vertical: RodiSpace.s),
      ),
      child: Column(
        mainAxisSize: MainAxisSize.min,
        children: [
          AnimatedContainer(
            duration: RodiMotion.of(context, RodiMotion.fast),
            width: 44,
            height: 44,
            decoration: BoxDecoration(
              shape: BoxShape.circle,
              color: RodiColors.graphite.withValues(alpha: enabled ? 0.9 : 0.5),
            ),
            child: Icon(icon, size: 22, color: color),
          ),
          const SizedBox(height: RodiSpace.xs),
          Text(
            label,
            textAlign: TextAlign.center,
            maxLines: 2,
            style: Theme.of(
              context,
            ).textTheme.labelMedium?.copyWith(color: color, letterSpacing: 0.2),
          ),
        ],
      ),
    );
  }
}

/// Round shutter: white disc in a yellow ring; shrinks while pressed, spinner while busy.
class _Shutter extends StatefulWidget {
  const _Shutter({required this.busy, required this.onPressed, this.hint});

  final bool busy;
  final VoidCallback? onPressed;
  final String? hint;

  @override
  State<_Shutter> createState() => _ShutterState();
}

class _ShutterState extends State<_Shutter> {
  bool _down = false;

  @override
  Widget build(BuildContext context) {
    final enabled = widget.onPressed != null && !widget.busy;
    final button = SizedBox.square(
      dimension: 84,
      child: Tooltip(
        message: widget.hint ?? Strings.shutter,
        child: FilledButton(
          key: const Key('shutter'),
          onPressed: widget.busy ? null : widget.onPressed,
          onHover: null,
          style: FilledButton.styleFrom(
            shape: const CircleBorder(
              side: BorderSide(color: RodiColors.yellow, width: 5),
            ),
            padding: EdgeInsets.zero,
            minimumSize: const Size.square(84),
            backgroundColor: RodiColors.yellow.withValues(alpha: 0.15),
            disabledBackgroundColor: RodiColors.graphite.withValues(alpha: 0.6),
          ),
          child: AnimatedScale(
            scale: _down ? 0.82 : 1,
            duration: RodiMotion.of(context, RodiMotion.fast),
            curve: RodiMotion.curve,
            child: Container(
              width: 62,
              height: 62,
              decoration: BoxDecoration(
                shape: BoxShape.circle,
                color: enabled ? RodiColors.white : RodiColors.steel,
              ),
              child: widget.busy
                  ? const Padding(
                      padding: EdgeInsets.all(18),
                      child: CircularProgressIndicator(
                        strokeWidth: 3,
                        color: RodiColors.ink,
                      ),
                    )
                  : const Icon(
                      Icons.camera_alt_rounded,
                      size: 28,
                      color: RodiColors.ink,
                    ),
            ),
          ),
        ),
      ),
    );
    return Listener(
      onPointerDown: enabled ? (_) => setState(() => _down = true) : null,
      onPointerUp: (_) => setState(() => _down = false),
      onPointerCancel: (_) => setState(() => _down = false),
      child: button,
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
          padding: const EdgeInsets.only(right: RodiSpace.s),
          child: UploadBadge(
            label: '${_shortPosition(slot.position)} · ${kindName(slot.kind)}',
            item: item,
            shots: item.shotCount,
            onRetry: () => queue.retry(item.id),
          ),
        ),
      );
    }
    return AnimatedSize(
      duration: RodiMotion.of(context, RodiMotion.base),
      curve: RodiMotion.curve,
      child: chips.isEmpty
          ? const SizedBox(width: double.infinity)
          : SizedBox(
              height: 44,
              child: ListView(
                scrollDirection: Axis.horizontal,
                padding: const EdgeInsets.symmetric(horizontal: RodiSpace.m),
                children: chips,
              ),
            ),
    );
  }
}

/// Rounded hint/confirmation pill over the camera.
class _Pill extends StatelessWidget {
  const _Pill({
    super.key,
    required this.icon,
    required this.text,
    this.iconColor = RodiColors.yellow,
    this.strong = false,
  });

  final IconData icon;
  final String text;
  final Color iconColor;
  final bool strong;

  @override
  Widget build(BuildContext context) {
    return Container(
      margin: const EdgeInsets.symmetric(horizontal: RodiSpace.xl),
      padding: const EdgeInsets.symmetric(
        horizontal: RodiSpace.l,
        vertical: RodiSpace.s + 2,
      ),
      decoration: BoxDecoration(
        color: (strong ? RodiColors.white : RodiColors.ink).withValues(
          alpha: strong ? 0.96 : 0.75,
        ),
        borderRadius: BorderRadius.circular(999),
      ),
      child: Row(
        mainAxisSize: MainAxisSize.min,
        children: [
          Icon(icon, size: 20, color: iconColor),
          const SizedBox(width: RodiSpace.s),
          Flexible(
            child: Text(
              text,
              style: Theme.of(context).textTheme.titleSmall?.copyWith(
                color: strong ? RodiColors.ink : RodiColors.white,
              ),
            ),
          ),
        ],
      ),
    );
  }
}
