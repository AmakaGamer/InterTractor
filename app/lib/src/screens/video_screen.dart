import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import '../capture/capture_service.dart';
import '../l10n/strings.dart';
import '../state/inspection_controller.dart';
import '../theme/rodi_theme.dart';
import '../widgets/camera_guard.dart';
import '../widgets/car_tyre_map.dart';
import '../widgets/fade_swap.dart';
import '../widgets/shot_header.dart';

/// Hard limit of one walk-around take (human decision, plan M1-4): the recording stops by itself.
const Duration defaultVideoMaxDuration = Duration(seconds: 90);

/// Walk-around recording: record / stop, timer, silent, auto-stop at [maxDuration].
/// Expects the camera to be ready (hosted inside a `CameraGuard`). On stop the video is queued
/// and [onFinished] is called.
class VideoScreen extends StatefulWidget {
  const VideoScreen({
    super.key,
    required this.controller,
    required this.onFinished,
    this.onBack,
    this.releaseHook,
    this.maxDuration = defaultVideoMaxDuration,
  });

  final InspectionController controller;
  final VoidCallback onFinished;

  /// "Volver a las fotos" (hidden while recording or when null).
  final VoidCallback? onBack;
  final Duration maxDuration;

  /// Lets the camera guard save a partial take when the app goes to the background mid-recording.
  final CameraReleaseHook? releaseHook;

  @override
  State<VideoScreen> createState() => _VideoScreenState();
}

class _VideoScreenState extends State<VideoScreen> {
  static const Duration _tick = Duration(seconds: 1);

  Timer? _timer;
  Duration _elapsed = Duration.zero;
  bool _recording = false;
  bool _busy = false;
  String? _error;

  @override
  void initState() {
    super.initState();
    if (widget.releaseHook?.cutSeconds != null) {
      WidgetsBinding.instance.addPostFrameCallback((_) => _askAboutCut());
    }
  }

  @override
  void dispose() {
    _timer?.cancel();
    widget.releaseHook?.beforeRelease = null;
    super.dispose();
  }

  /// The app left the foreground while recording: the partial take was queued; offer to repeat it.
  Future<void> _askAboutCut() async {
    final hook = widget.releaseHook;
    final seconds = hook?.cutSeconds;
    if (hook == null || seconds == null || !mounted) return;
    final itemId = hook.cutItemId;
    hook.cutSeconds = null;
    hook.cutItemId = null;
    final repeat = await showDialog<bool>(
      context: context,
      barrierDismissible: false,
      builder: (context) => AlertDialog(
        title: const Text(Strings.videoCutTitle),
        content: Text(Strings.videoCutBody(seconds)),
        actions: [
          TextButton(
            key: const Key('video-cut-keep'),
            onPressed: () => Navigator.of(context).pop(false),
            child: const Text(Strings.videoCutKeep),
          ),
          FilledButton(
            key: const Key('video-cut-repeat'),
            onPressed: () => Navigator.of(context).pop(true),
            child: const Text(Strings.videoCutRepeat),
          ),
        ],
      ),
    );
    if (!mounted) return;
    if (repeat == true) {
      if (itemId != null) {
        try {
          await widget.controller.queue.remove(itemId);
        } on Exception catch (e) {
          _logVideoError(e);
          // already uploading: the new take supersedes it on the server
        }
      }
    } else {
      widget.onFinished();
    }
  }

  /// Camera is about to be released while recording: stop and queue what we have.
  Future<void> _saveBeforeRelease() async {
    final hook = widget.releaseHook;
    if (hook == null || !_recording || _busy) return;
    final seconds = _elapsed.inSeconds;
    _timer?.cancel();
    _busy = true;
    try {
      final item = await widget.controller.stopVideo();
      hook.cutSeconds = seconds;
      hook.cutItemId = item.id;
      if (mounted) setState(() => _recording = false);
    } on Exception catch (e) {
      _logVideoError(e);
      if (mounted) {
        setState(() {
          _recording = false;
          _error = Strings.videoFailed;
        });
      }
    } finally {
      hook.beforeRelease = null;
      _busy = false;
    }
  }

  Future<void> _start() async {
    if (_busy || _recording) return;
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      await widget.controller.startVideo();
      if (!mounted) return;
      _elapsed = Duration.zero;
      _timer = Timer.periodic(_tick, _onTick);
      widget.releaseHook?.beforeRelease = _saveBeforeRelease;
      setState(() => _recording = true);
    } on Exception catch (e) {
      _logVideoError(e);
      final micDenied = e is CaptureException && e.code == 'mic_denied';
      if (mounted) {
        setState(
          () => _error = micDenied
              ? Strings.micDeniedForVideo
              : Strings.videoFailed,
        );
      }
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  void _onTick(Timer timer) {
    final wasFull = _walkProgress >= 1;
    _elapsed += _tick;
    if (!wasFull && _walkProgress >= 1) HapticFeedback.heavyImpact();
    if (_elapsed >= widget.maxDuration) {
      _stop(auto: true);
    } else {
      setState(() {});
    }
  }

  Future<void> _stop({bool auto = false}) async {
    if (_busy || !_recording) return;
    _timer?.cancel();
    widget.releaseHook?.beforeRelease = null;
    setState(() => _busy = true);
    try {
      await widget.controller.stopVideo();
      if (!mounted) return;
      setState(() => _recording = false);
      if (auto) {
        ScaffoldMessenger.of(
          context,
        ).showSnackBar(const SnackBar(content: Text(Strings.videoAutoStopped)));
      }
      widget.onFinished();
    } on Exception catch (e) {
      // Laptop build: "stop" opens a file dialog; closing it is not an error.
      final cancelled = e is CaptureException && e.isCancelled;
      if (!cancelled) _logVideoError(e);
      if (mounted) {
        setState(() {
          _recording = false;
          _error = cancelled ? null : Strings.videoFailed;
        });
      }
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  /// A saved walk-around video instead of recording one; queued exactly like a recording.
  Future<void> _pickVideo() async {
    if (_busy || _recording) return;
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      final item = await widget.controller.pickVideo();
      if (!mounted || item == null) return; // cancelled
      widget.onFinished();
    } on Exception catch (e) {
      _logVideoError(e);
      if (mounted) setState(() => _error = Strings.videoFailed);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  String get _clock {
    final m = _elapsed.inMinutes.toString().padLeft(2, '0');
    final s = (_elapsed.inSeconds % 60).toString().padLeft(2, '0');
    return '$m:$s';
  }

  /// The ring is full at the suggested length (60 s, or the limit if shorter); it is a pace guide, not a rule.
  double get _walkProgress {
    final target = widget.maxDuration < const Duration(seconds: 60)
        ? widget.maxDuration
        : const Duration(seconds: 60);
    if (target.inMilliseconds == 0) return 0;
    return (_elapsed.inMilliseconds / target.inMilliseconds).clamp(0.0, 1.0);
  }

  /// Tip highlighted now: the first one before recording, then they take turns every few seconds as a reminder.
  int get _tipIndex => _recording
      ? (_elapsed.inSeconds ~/ 6) % Strings.walkaroundTips.length
      : 0;

  @override
  Widget build(BuildContext context) {
    final text = Theme.of(context).textTheme;
    final capture = widget.controller.capture;
    return ListenableBuilder(
      listenable: widget.controller,
      builder: (context, _) {
        final queued = widget.controller.videoQueued;
        return Stack(
          children: [
            Positioned.fill(child: capture.preview()),
            Column(
              children: [
                CameraTopOverlay(
                  leading: _recording || widget.onBack == null
                      ? const SizedBox(width: 48, height: 48)
                      : CameraRoundButton(
                          key: const Key('back-to-photos'),
                          icon: Icons.arrow_back_rounded,
                          tooltip: Strings.backToPhotos,
                          onPressed: _busy ? null : widget.onBack,
                        ),
                  center: FadeSwap(
                    value: _recording,
                    slide: Offset.zero,
                    child: _recording
                        ? _Timer(clock: _clock)
                        : TextButton.icon(
                            key: const Key('skip-video'),
                            onPressed: _busy ? null : widget.onFinished,
                            icon: const Icon(Icons.skip_next_rounded, size: 20),
                            label: const Text(Strings.skipVideo),
                            style: TextButton.styleFrom(
                              foregroundColor: RodiColors.white,
                              minimumSize: const Size(48, 48),
                              padding: const EdgeInsets.symmetric(
                                horizontal: RodiSpace.s,
                              ),
                            ),
                          ),
                  ),
                  trailing: capture is TorchCapable
                      ? CameraTorchButton(torch: capture as TorchCapable)
                      : const SizedBox(width: 48, height: 48),
                  title: Text(
                    Strings.walkaroundTitle,
                    maxLines: 2,
                    style: text.headlineSmall?.copyWith(
                      color: RodiColors.white,
                    ),
                  ),
                  chip: const CameraChip(text: Strings.camVideoChip),
                  line: FadeSwap(
                    value: (_recording, _walkProgress >= 1),
                    slide: const Offset(0, 0.2),
                    child: Text(
                      !_recording
                          ? Strings.walkaroundHint
                          : (_walkProgress >= 1
                                ? Strings.walkaroundLapDone
                                : Strings.walkaroundRecordingHint),
                      style: text.bodySmall,
                    ),
                  ),
                  map: Semantics(
                    container: true,
                    label: Strings.camWalkRingLabel,
                    child: TweenAnimationBuilder<double>(
                      tween: Tween(end: _walkProgress),
                      duration: RodiMotion.of(context, _tick),
                      builder: (context, v, _) => CarTyreMap(
                        key: const Key('walk-ring'),
                        height: 148,
                        walkProgress: v,
                      ),
                    ),
                  ),
                ),
                Expanded(
                  child: Align(
                    alignment: Alignment.bottomCenter,
                    child: AnimatedSize(
                      duration: RodiMotion.of(context, RodiMotion.base),
                      curve: RodiMotion.curve,
                      child: _error == null
                          ? const SizedBox(width: double.infinity)
                          : _ErrorBanner(message: _error!),
                    ),
                  ),
                ),
                _tray(context, queued: queued),
              ],
            ),
          ],
        );
      },
    );
  }

  Widget _tray(BuildContext context, {required bool queued}) {
    final canPick = !_recording && widget.controller.picker != null;
    final ready = queued && !_recording && !_busy;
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
              _WalkTips(current: _tipIndex),
              const SizedBox(height: RodiSpace.m),
              Row(
                children: [
                  Expanded(
                    child: Align(
                      alignment: Alignment.centerLeft,
                      child: canPick
                          ? CameraSquareButton(
                              key: const Key('pick-video'),
                              icon: Icons.video_library_rounded,
                              tooltip: Strings.pickVideo,
                              onPressed: _busy ? null : _pickVideo,
                            )
                          : const SizedBox(width: 48, height: 48),
                    ),
                  ),
                  CameraShutter(
                    key: const Key('record-toggle'),
                    style: _recording
                        ? ShutterStyle.recording
                        : ShutterStyle.record,
                    tooltip: _recording
                        ? Strings.recordStop
                        : Strings.recordStart,
                    onPressed: _busy ? null : (_recording ? _stop : _start),
                  ),
                  Expanded(
                    child: Align(
                      alignment: Alignment.centerRight,
                      child: CameraNextButton(
                        key: const Key('review-video'),
                        enabled: ready,
                        caption: queued
                            ? Strings.camReviewReady
                            : Strings.camReviewAfterLap,
                        label: Strings.camReview,
                        onPressed: widget.onFinished,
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

class _ErrorBanner extends StatelessWidget {
  const _ErrorBanner({required this.message});

  final String message;

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.all(RodiSpace.l),
      child: Container(
        padding: const EdgeInsets.all(RodiSpace.m),
        decoration: BoxDecoration(
          color: RodiColors.danger.withValues(alpha: 0.92),
          borderRadius: BorderRadius.circular(RodiRadius.m),
        ),
        child: Row(
          children: [
            const Icon(Icons.error_rounded, color: RodiColors.white),
            const SizedBox(width: RodiSpace.s),
            Expanded(
              child: Text(
                message,
                style: Theme.of(
                  context,
                ).textTheme.bodyMedium?.copyWith(color: RodiColors.white),
              ),
            ),
          ],
        ),
      ),
    );
  }
}

/// Red dot + mm:ss while recording (tabular digits: the clock does not jitter).
class _Timer extends StatelessWidget {
  const _Timer({required this.clock});

  final String clock;

  @override
  Widget build(BuildContext context) {
    return Row(
      mainAxisSize: MainAxisSize.min,
      children: [
        const _RecDot(),
        const SizedBox(width: RodiSpace.s),
        Text(
          clock,
          key: const Key('video-timer'),
          style: Theme.of(context).textTheme.titleLarge?.copyWith(
            color: RodiColors.white,
            fontWeight: FontWeight.w800,
            fontFeatures: tabularFigures,
          ),
        ),
      ],
    );
  }
}

/// The three tips as chips, the current one highlighted (words, not sentences: one sentence max over the camera).
class _WalkTips extends StatelessWidget {
  const _WalkTips({required this.current});

  final int current;

  @override
  Widget build(BuildContext context) {
    final style = Theme.of(
      context,
    ).textTheme.labelMedium?.copyWith(letterSpacing: 0.2);
    return Wrap(
      key: const Key('walk-tips'),
      spacing: RodiSpace.s - 2,
      runSpacing: RodiSpace.s - 2,
      alignment: WrapAlignment.center,
      children: [
        for (final (i, tip) in Strings.walkaroundTips.indexed)
          AnimatedContainer(
            duration: RodiMotion.of(context, RodiMotion.base),
            curve: RodiMotion.curve,
            padding: const EdgeInsets.symmetric(
              horizontal: RodiSpace.m - 2,
              vertical: RodiSpace.xs + 1,
            ),
            decoration: BoxDecoration(
              color: i == current ? RodiColors.white : RodiColors.graphite,
              borderRadius: BorderRadius.circular(RodiRadius.m),
            ),
            child: Text(
              tip,
              style: style?.copyWith(
                color: i == current
                    ? RodiColors.ink
                    : RodiColors.white.withValues(alpha: 0.85),
                fontWeight: i == current ? FontWeight.w800 : FontWeight.w600,
              ),
            ),
          ),
      ],
    );
  }
}

/// Red recording dot, softly breathing while it is on screen (the timer only exists while recording).
class _RecDot extends StatefulWidget {
  const _RecDot();

  @override
  State<_RecDot> createState() => _RecDotState();
}

class _RecDotState extends State<_RecDot> with SingleTickerProviderStateMixin {
  late final AnimationController _c = AnimationController(
    vsync: this,
    duration: RodiMotion.pulse,
  );

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    if (MediaQuery.maybeDisableAnimationsOf(context) ?? false) {
      _c.stop();
    } else if (!_c.isAnimating) {
      _c.repeat(reverse: true);
    }
  }

  @override
  void dispose() {
    _c.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    return FadeTransition(
      opacity: Tween(begin: 0.35, end: 1.0).animate(_c),
      child: Container(
        width: 12,
        height: 12,
        decoration: const BoxDecoration(
          shape: BoxShape.circle,
          color: RodiColors.danger,
        ),
      ),
    );
  }
}

/// Logs the real cause of a video failure (camera error code/description only; no personal data) so it can be
/// read with `flutter logs` / `adb logcat -s flutter`.
void _logVideoError(Exception e) {
  final cause = e is VideoException ? ' cause=${e.cause}' : '';
  debugPrint('rodi.video error: $e$cause');
}
