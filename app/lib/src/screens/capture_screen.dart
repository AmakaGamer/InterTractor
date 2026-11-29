import 'dart:io';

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
import '../widgets/fade_swap.dart';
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
                onBack: () => setState(() => _videoStage = false),
              )
            : PhotoStage(
                controller: widget.controller,
                onPhotosDone: () => setState(() => _videoStage = true),
              ),
      ),
    );
  }
}

/// Tyre photos: live preview with a framing guide, the top overlay with the car map (tap a wheel to jump to it),
/// and a tray with the thumbnails of the current step, the shutter and "Siguiente". The shutter ALWAYS adds a photo
/// to the current step and stays on it; only "Siguiente", a wheel tap or "Saltar al vídeo" change the step.
class PhotoStage extends StatefulWidget {
  const PhotoStage({
    super.key,
    required this.controller,
    required this.onPhotosDone,
  });

  final InspectionController controller;

  /// Go to the video (every required photo is taken, or the receptionist skips the rest).
  final VoidCallback onPhotosDone;

  @override
  State<PhotoStage> createState() => _PhotoStageState();
}

class _PhotoStageState extends State<PhotoStage>
    with SingleTickerProviderStateMixin {
  bool _busy = false;

  /// The step being shot. Never changes by itself after a photo.
  late ShotSlot _cur;

  late final AnimationController _flash = AnimationController(
    vsync: this,
    duration: const Duration(milliseconds: 260),
  );

  InspectionController get _c => widget.controller;

  @override
  void initState() {
    super.initState();
    _cur = _c.currentSlot ?? _c.plan.slots.last;
  }

  @override
  void dispose() {
    _flash.dispose();
    super.dispose();
  }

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

  void _select(ShotSlot slot) {
    if (_busy) return;
    HapticFeedback.selectionClick();
    setState(() => _cur = slot);
  }

  /// Tap a wheel: its first step that still needs a photo, else one with room. Tapping the wheel being shot
  /// switches to its other half (flanco <-> banda).
  void _onWheelTap(TyrePosition position) {
    final slots = _slotsOf(position).toList();
    if (slots.isEmpty) return;
    if (position == _cur.position) {
      final other = slots.where((s) => s.id != _cur.id).firstOrNull;
      if (other != null) _select(other);
      return;
    }
    final open = slots.where((s) => _c.shotsFor(s) < s.minShots).firstOrNull;
    final roomy = slots.where((s) => _c.shotsFor(s) < s.maxShots).firstOrNull;
    _select(open ?? roomy ?? slots.first);
  }

  /// First step after the current one (plan order, wrapping) that still needs photos; null when none does.
  ShotSlot? _nextOpen() {
    final slots = _c.plan.slots;
    final i = slots.indexWhere((s) => s.id == _cur.id);
    for (var k = 1; k < slots.length; k++) {
      final s = slots[(i + k) % slots.length];
      if (_c.shotsFor(s) < s.minShots) return s;
    }
    return null;
  }

  /// Where "Siguiente" goes, in two words: the other half of this tyre, the next tyre or the video.
  String _nextCaption(ShotSlot? next) {
    if (next == null) return Strings.camNextVideo;
    if (next.position == _cur.position) {
      return next.kind == TyreShotKind.sidewall
          ? Strings.kindSidewall
          : Strings.kindTreadShort;
    }
    return switch (next.position) {
      TyrePosition.fl => Strings.camPosFlNext,
      TyrePosition.fr => Strings.camPosFrNext,
      TyrePosition.rl => Strings.camPosRlNext,
      TyrePosition.rr => Strings.camPosRrNext,
      _ => positionName(next.position),
    };
  }

  void _onNext(ShotSlot? next) {
    if (_busy) return;
    HapticFeedback.selectionClick();
    if (next == null) {
      widget.onPhotosDone();
    } else {
      setState(() => _cur = next);
    }
  }

  /// Camera shot, or with [gallery] a photo chosen from the gallery / a file (same checks and queue). Always for
  /// the current step; the step does not change afterwards.
  Future<void> _shoot({bool gallery = false}) async {
    if (_busy) return;
    final target = _cur;
    final wasComplete = _tyreComplete(target.position);
    setState(() => _busy = true);
    if (!gallery) HapticFeedback.mediumImpact();
    try {
      final outcome = gallery
          ? await _c.shootFromGallery(slot: target)
          : await _c.shoot(slot: target);
      if (!mounted || outcome == null) return; // picker cancelled
      if (outcome.isQueued) {
        _afterQueued(target, wasComplete: wasComplete);
      } else {
        setState(() => _busy = false);
        final keep = await _askQuality(outcome);
        if (!mounted || keep != true) return;
        setState(() => _busy = true);
        await _c.keepAnyway(outcome);
        if (!mounted) return;
        _afterQueued(target, wasComplete: wasComplete);
      }
    } on CaptureException catch (e) {
      if (!e.isCancelled) _toast(Strings.captureFailed);
    } on StateError {
      // slot full or no inspection: the shutter is disabled in those cases, nothing to do
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  void _afterQueued(ShotSlot slot, {required bool wasComplete}) {
    _flash.forward(from: 0);
    // The second half of a tyre was just completed: a stronger tap than the usual shutter one.
    if (!wasComplete && _tyreComplete(slot.position)) {
      HapticFeedback.heavyImpact();
    }
    setState(() {});
  }

  Future<bool?> _askQuality(ShotOutcome outcome) {
    return showModalBottomSheet<bool>(
      context: context,
      isScrollControlled: true,
      builder: (context) => _QualitySheet(outcome: outcome),
    );
  }

  /// "Repetir": drops the newest photo and goes back to its step.
  Future<void> _redo() async {
    if (_busy) return;
    final slotId = _c.queue.lastPhotoSlotId;
    final slot = slotId == null ? null : _c.plan.slotById(slotId);
    setState(() => _busy = true);
    try {
      final removed = await _c.redoLast();
      if (removed && slot != null && mounted) _cur = slot;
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
        if (_c.plan.slotById(_cur.id) == null) _cur = _c.plan.slots.first;
        final cur = _cur;
        final shots = _c.shotsFor(cur);
        final full = shots >= cur.maxShots;
        final enough = shots >= cur.minShots;
        final complete = _c.photosComplete;
        final next = _nextOpen();
        final capture = _c.capture;
        final lastSlotId = _c.queue.lastPhotoSlotId;
        final left = (_c.plan.requiredPhotoCount - _c.requiredShotsTaken).clamp(
          0,
          _c.plan.requiredPhotoCount,
        );
        final item = _c.queue.items
            .where((i) => !i.isVideo && i.slotId == cur.id)
            .firstOrNull;
        return Stack(
          children: [
            Positioned.fill(child: capture.preview()),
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
            Column(
              children: [
                ShotHeader(
                  slot: cur,
                  photosLeft: left,
                  wheels: _wheels,
                  activePosition: cur.position,
                  activeKind: cur.kind,
                  onWheelTap: _busy ? null : _onWheelTap,
                  onClose: () => Navigator.of(context).maybePop(),
                  onSkip: complete || _busy ? null : widget.onPhotosDone,
                  torch: capture is TorchCapable
                      ? capture as TorchCapable
                      : null,
                ),
                Expanded(
                  child: Stack(
                    children: [
                      if (!full)
                        Positioned.fill(child: FramingGuide(kind: cur.kind)),
                    ],
                  ),
                ),
                _Tray(
                  slot: cur,
                  shots: shots,
                  paths: item?.paths ?? const [],
                  failed: [
                    for (final slot in _c.plan.slots)
                      for (final i in _c.queue.items)
                        if (!i.isVideo &&
                            i.slotId == slot.id &&
                            i.state == UploadState.failed)
                          (slot, i),
                  ],
                  onRetry: (i) => _c.queue.retry(i.id),
                  busy: _busy,
                  canShoot: !full,
                  onShutter: () => _shoot(),
                  onGallery:
                      _c.picker != null &&
                          capture is! FileCaptureService &&
                          !full
                      ? () => _shoot(gallery: true)
                      : null,
                  showGallery:
                      _c.picker != null && capture is! FileCaptureService,
                  onRedo: lastSlotId == null ? null : _redo,
                  nextEnabled: enough,
                  nextGoesToVideo: next == null,
                  nextCaption: enough
                      ? _nextCaption(next)
                      : Strings.camNextNeedPhoto,
                  onNext: () => _onNext(next),
                ),
              ],
            ),
          ],
        );
      },
    );
  }
}

/// Bottom tray: failed uploads (with retry), thumbnails of the current step, then gallery · shutter · Siguiente.
class _Tray extends StatelessWidget {
  const _Tray({
    required this.slot,
    required this.shots,
    required this.paths,
    required this.failed,
    required this.onRetry,
    required this.busy,
    required this.canShoot,
    required this.onShutter,
    required this.onGallery,
    required this.showGallery,
    required this.onRedo,
    required this.nextEnabled,
    required this.nextGoesToVideo,
    required this.nextCaption,
    required this.onNext,
  });

  final ShotSlot slot;
  final int shots;
  final List<String> paths;
  final List<(ShotSlot, QueueItem)> failed;
  final void Function(QueueItem item) onRetry;
  final bool busy;
  final bool canShoot;
  final VoidCallback onShutter;
  final VoidCallback? onGallery;
  final bool showGallery;
  final VoidCallback? onRedo;
  final bool nextEnabled;
  final bool nextGoesToVideo;
  final String nextCaption;
  final VoidCallback onNext;

  @override
  Widget build(BuildContext context) {
    final text = Theme.of(context).textTheme;
    final hint = shots == 0
        ? Strings.camTrayEmpty
        : (shots >= slot.maxShots
              ? Strings.slotFull
              : Strings.camTrayMore(shots));
    return ColoredBox(
      color: RodiColors.ink,
      child: SafeArea(
        top: false,
        child: Padding(
          padding: const EdgeInsets.fromLTRB(
            RodiSpace.l,
            RodiSpace.m,
            RodiSpace.l,
            RodiSpace.xl,
          ),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              AnimatedSize(
                duration: RodiMotion.of(context, RodiMotion.base),
                curve: RodiMotion.curve,
                alignment: Alignment.topCenter,
                child: failed.isEmpty
                    ? const SizedBox(width: double.infinity)
                    : Padding(
                        padding: const EdgeInsets.only(bottom: RodiSpace.m),
                        child: SizedBox(
                          height: 44,
                          width: double.infinity,
                          child: ListView(
                            scrollDirection: Axis.horizontal,
                            children: [
                              for (final (s, i) in failed)
                                Padding(
                                  padding: const EdgeInsets.only(
                                    right: RodiSpace.s,
                                  ),
                                  child: UploadBadge(
                                    label:
                                        '${_shortPosition(s.position)} · ${kindName(s.kind)}',
                                    item: i,
                                    shots: i.shotCount,
                                    onRetry: () => onRetry(i),
                                  ),
                                ),
                            ],
                          ),
                        ),
                      ),
              ),
              SizedBox(
                height: 52,
                child: Row(
                  children: [
                    for (var i = 0; i < shots; i++) ...[
                      _Thumb(
                        key: ValueKey('${slot.id}-$i'),
                        path: i < paths.length ? paths[i] : null,
                      ),
                      const SizedBox(width: RodiSpace.s),
                    ],
                    if (shots < slot.maxShots) ...[
                      const _EmptyThumb(),
                      const SizedBox(width: RodiSpace.s),
                    ],
                    Expanded(
                      child: FadeSwap(
                        value: hint,
                        slide: const Offset(0, 0.2),
                        child: Text(
                          hint,
                          maxLines: 3,
                          overflow: TextOverflow.ellipsis,
                          style: text.bodySmall?.copyWith(
                            color: RodiColors.steel,
                          ),
                        ),
                      ),
                    ),
                    Tooltip(
                      message: Strings.redoLast,
                      child: TextButton(
                        key: const Key('redo'),
                        onPressed: busy ? null : onRedo,
                        style: TextButton.styleFrom(
                          foregroundColor: RodiColors.white,
                          disabledForegroundColor: RodiColors.steel.withValues(
                            alpha: 0.5,
                          ),
                          minimumSize: const Size.square(48),
                          padding: EdgeInsets.zero,
                          shape: const CircleBorder(),
                        ),
                        child: const Icon(Icons.undo_rounded, size: 22),
                      ),
                    ),
                  ],
                ),
              ),
              const SizedBox(height: RodiSpace.m),
              Row(
                children: [
                  Expanded(
                    child: Align(
                      alignment: Alignment.centerLeft,
                      child: showGallery
                          ? CameraSquareButton(
                              key: const Key('from-gallery'),
                              icon: Icons.photo_library_rounded,
                              tooltip: Strings.fromGallery,
                              onPressed: busy ? null : onGallery,
                            )
                          : const SizedBox(width: 48, height: 48),
                    ),
                  ),
                  CameraShutter(
                    key: const Key('shutter'),
                    busy: busy,
                    tooltip: canShoot ? Strings.shutter : Strings.slotFull,
                    onPressed: canShoot ? onShutter : null,
                  ),
                  Expanded(
                    child: Align(
                      alignment: Alignment.centerRight,
                      child: CameraNextButton(
                        key: Key(
                          nextGoesToVideo ? 'continue-video' : 'next-step',
                        ),
                        enabled: nextEnabled && !busy,
                        caption: nextCaption,
                        label: Strings.camNext,
                        onPressed: onNext,
                      ),
                    ),
                  ),
                ],
              ),
            ],
          ),
        ),
      ),
    );
  }
}

const double _thumbSize = 52;

/// A taken photo of the step: the real thumbnail when the file is there, a dark tile otherwise. Pops in.
class _Thumb extends StatelessWidget {
  const _Thumb({super.key, required this.path});

  final String? path;

  @override
  Widget build(BuildContext context) {
    final placeholder = DecoratedBox(
      decoration: const BoxDecoration(
        gradient: RadialGradient(
          center: Alignment(0.4, 0.4),
          colors: [RodiColors.steel, RodiColors.ink],
        ),
      ),
      child: const Icon(Icons.check_rounded, size: 22, color: RodiColors.white),
    );
    final path = this.path;
    return TweenAnimationBuilder<double>(
      tween: Tween(begin: 0.6, end: 1),
      duration: RodiMotion.of(context, RodiMotion.base),
      curve: Curves.easeOutBack,
      builder: (context, v, child) => Transform.scale(scale: v, child: child),
      child: Semantics(
        image: true,
        label: Strings.shotsOfSlot(1),
        child: Container(
          width: _thumbSize,
          height: _thumbSize,
          decoration: BoxDecoration(
            borderRadius: BorderRadius.circular(RodiRadius.s),
            border: Border.all(color: RodiColors.white, width: 2),
          ),
          clipBehavior: Clip.antiAlias,
          child: path == null
              ? placeholder
              : Image.file(
                  File(path),
                  fit: BoxFit.cover,
                  cacheWidth: 156,
                  gaplessPlayback: true,
                  excludeFromSemantics: true,
                  errorBuilder: (_, _, _) => placeholder,
                ),
        ),
      ),
    );
  }
}

/// Dashed empty box: room for one more photo of the step.
class _EmptyThumb extends StatelessWidget {
  const _EmptyThumb();

  @override
  Widget build(BuildContext context) {
    return ExcludeSemantics(
      child: CustomPaint(
        size: const Size.square(_thumbSize),
        painter: _DashedBoxPainter(
          color: RodiColors.steel.withValues(alpha: 0.7),
          radius: RodiRadius.s,
        ),
      ),
    );
  }
}

class _DashedBoxPainter extends CustomPainter {
  _DashedBoxPainter({required this.color, required this.radius});

  final Color color;
  final double radius;

  @override
  void paint(Canvas canvas, Size size) {
    final path = Path()
      ..addRRect(
        RRect.fromRectAndRadius(
          (Offset.zero & size).deflate(1),
          Radius.circular(radius),
        ),
      );
    final paint = Paint()
      ..style = PaintingStyle.stroke
      ..strokeWidth = 2
      ..color = color;
    for (final metric in path.computeMetrics()) {
      for (var d = 0.0; d < metric.length; d += 10) {
        canvas.drawPath(metric.extractPath(d, d + 5), paint);
      }
    }
  }

  @override
  bool shouldRepaint(_DashedBoxPainter old) =>
      old.color != color || old.radius != radius;
}

String _shortPosition(TyrePosition position) => switch (position) {
  TyrePosition.fl => Strings.posFlShort,
  TyrePosition.fr => Strings.posFrShort,
  TyrePosition.rl => Strings.posRlShort,
  TyrePosition.rr => Strings.posRrShort,
  _ => positionName(position),
};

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
