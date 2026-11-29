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

  @override
  Widget build(BuildContext context) {
    final text = Theme.of(context).textTheme;
    return Stack(
      children: [
        Positioned.fill(child: widget.controller.capture.preview()),
        SafeArea(
          child: Column(
            children: [
              Padding(
                padding: const EdgeInsets.fromLTRB(
                  RodiSpace.m,
                  RodiSpace.s,
                  RodiSpace.m,
                  0,
                ),
                child: DecoratedBox(
                  decoration: BoxDecoration(
                    color: RodiColors.ink.withValues(alpha: 0.82),
                    borderRadius: BorderRadius.circular(RodiRadius.l),
                    border: Border.all(
                      color: Colors.white.withValues(alpha: 0.08),
                    ),
                  ),
                  child: Padding(
                    padding: const EdgeInsets.all(RodiSpace.m),
                    child: Row(
                      children: [
                        TweenAnimationBuilder<double>(
                          tween: Tween(end: _walkProgress),
                          duration: RodiMotion.of(context, _tick),
                          builder: (context, v, _) => CarTyreMap(
                            key: const Key('walk-ring'),
                            height: 112,
                            walkProgress: v,
                          ),
                        ),
                        const SizedBox(width: RodiSpace.m),
                        Expanded(
                          child: Column(
                            crossAxisAlignment: CrossAxisAlignment.start,
                            children: [
                              Text(
                                Strings.eyebrowWalkaround,
                                style: text.labelSmall?.copyWith(
                                  color: RodiColors.yellow,
                                ),
                              ),
                              const SizedBox(height: RodiSpace.xs),
                              Text(
                                Strings.walkaroundTitle,
                                style: text.titleLarge?.copyWith(
                                  color: RodiColors.white,
                                ),
                              ),
                              const SizedBox(height: RodiSpace.xs),
                              FadeSwap(
                                value: (_recording, _walkProgress >= 1),
                                child: Text(
                                  !_recording
                                      ? Strings.walkaroundHint
                                      : (_walkProgress >= 1
                                            ? Strings.walkaroundLapDone
                                            : Strings.walkaroundRecordingHint),
                                  style: text.bodySmall,
                                ),
                              ),
                              const SizedBox(height: RodiSpace.s),
                              Row(
                                children: [
                                  _RecDot(on: _recording),
                                  const SizedBox(width: RodiSpace.s),
                                  Text(
                                    _clock,
                                    key: const Key('video-timer'),
                                    style: text.headlineMedium?.copyWith(
                                      color: _recording
                                          ? RodiColors.white
                                          : RodiColors.steel,
                                      fontFeatures: tabularFigures,
                                    ),
                                  ),
                                ],
                              ),
                            ],
                          ),
                        ),
                      ],
                    ),
                  ),
                ),
              ),
              const Spacer(),
              AnimatedSize(
                duration: RodiMotion.of(context, RodiMotion.base),
                child: _error == null
                    ? const SizedBox(width: double.infinity)
                    : Padding(
                        padding: const EdgeInsets.symmetric(
                          horizontal: RodiSpace.l,
                        ),
                        child: Container(
                          padding: const EdgeInsets.all(RodiSpace.m),
                          decoration: BoxDecoration(
                            color: RodiColors.danger.withValues(alpha: 0.92),
                            borderRadius: BorderRadius.circular(RodiRadius.m),
                          ),
                          child: Row(
                            children: [
                              const Icon(
                                Icons.error_rounded,
                                color: RodiColors.white,
                              ),
                              const SizedBox(width: RodiSpace.s),
                              Expanded(
                                child: Text(
                                  _error!,
                                  style: text.bodyMedium?.copyWith(
                                    color: RodiColors.white,
                                  ),
                                ),
                              ),
                            ],
                          ),
                        ),
                      ),
              ),
              Container(
                padding: const EdgeInsets.fromLTRB(
                  RodiSpace.xl,
                  RodiSpace.xl,
                  RodiSpace.xl,
                  RodiSpace.l,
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
                child: Column(
                  children: [
                    AnimatedSize(
                      duration: RodiMotion.of(context, RodiMotion.base),
                      curve: RodiMotion.curve,
                      child: _recording
                          ? const SizedBox(width: double.infinity)
                          : const Padding(
                              padding: EdgeInsets.only(bottom: RodiSpace.l),
                              child: _WalkTips(),
                            ),
                    ),
                    SizedBox(
                      width: double.infinity,
                      height: 72,
                      child: FilledButton.icon(
                        key: const Key('record-toggle'),
                        onPressed: _busy ? null : (_recording ? _stop : _start),
                        style: FilledButton.styleFrom(
                          backgroundColor: _recording
                              ? RodiColors.white
                              : RodiColors.danger,
                          foregroundColor: _recording
                              ? RodiColors.ink
                              : RodiColors.white,
                          shape: RoundedRectangleBorder(
                            borderRadius: BorderRadius.circular(RodiRadius.l),
                          ),
                        ),
                        icon: Icon(
                          _recording
                              ? Icons.stop_rounded
                              : Icons.fiber_manual_record_rounded,
                          color: _recording
                              ? RodiColors.danger
                              : RodiColors.white,
                          size: 28,
                        ),
                        label: Text(
                          _recording ? Strings.recordStop : Strings.recordStart,
                        ),
                      ),
                    ),
                    if (!_recording && widget.controller.picker != null)
                      Padding(
                        padding: const EdgeInsets.only(top: RodiSpace.s),
                        child: OutlinedButton.icon(
                          key: const Key('pick-video'),
                          onPressed: _busy ? null : _pickVideo,
                          icon: const Icon(Icons.video_library_rounded),
                          label: const Text(Strings.pickVideo),
                          style: OutlinedButton.styleFrom(
                            minimumSize: const Size(48, 48),
                          ),
                        ),
                      ),
                    if (!_recording)
                      Padding(
                        padding: const EdgeInsets.only(top: RodiSpace.s),
                        child: TextButton.icon(
                          key: const Key('skip-video'),
                          onPressed: _busy ? null : widget.onFinished,
                          icon: const Icon(Icons.skip_next_rounded),
                          label: const Text(Strings.skipVideo),
                          style: TextButton.styleFrom(
                            foregroundColor: RodiColors.white,
                            minimumSize: const Size(48, 48),
                          ),
                        ),
                      ),
                    if (!_recording && widget.onBack != null)
                      Padding(
                        padding: const EdgeInsets.only(top: RodiSpace.s),
                        child: TextButton.icon(
                          onPressed: _busy ? null : widget.onBack,
                          icon: const Icon(Icons.arrow_back_rounded),
                          label: const Text(Strings.backToPhotos),
                          style: TextButton.styleFrom(
                            foregroundColor: RodiColors.white,
                          ),
                        ),
                      ),
                  ],
                ),
              ),
            ],
          ),
        ),
      ],
    );
  }
}

/// Three numbered steps shown before recording (words, not sentences: one sentence max over the camera).
class _WalkTips extends StatelessWidget {
  const _WalkTips();

  @override
  Widget build(BuildContext context) {
    final style = Theme.of(context).textTheme.labelMedium?.copyWith(
      color: RodiColors.white,
      letterSpacing: 0.2,
    );
    return Row(
      key: const Key('walk-tips'),
      children: [
        for (final (i, tip) in Strings.walkaroundTips.indexed)
          Expanded(
            child: Column(
              children: [
                Container(
                  width: 28,
                  height: 28,
                  alignment: Alignment.center,
                  decoration: const BoxDecoration(
                    shape: BoxShape.circle,
                    color: RodiColors.yellow,
                  ),
                  child: Text(
                    '${i + 1}',
                    style: style?.copyWith(color: RodiColors.ink),
                  ),
                ),
                const SizedBox(height: RodiSpace.xs),
                Text(tip, textAlign: TextAlign.center, style: style),
              ],
            ),
          ),
      ],
    );
  }
}

/// Red recording dot: solid and softly breathing while recording, a grey ring otherwise.
class _RecDot extends StatelessWidget {
  const _RecDot({required this.on});

  final bool on;

  @override
  Widget build(BuildContext context) {
    return AnimatedContainer(
      duration: RodiMotion.of(context, RodiMotion.base),
      width: 14,
      height: 14,
      decoration: BoxDecoration(
        shape: BoxShape.circle,
        color: on ? RodiColors.danger : Colors.transparent,
        border: Border.all(
          color: on ? RodiColors.danger : RodiColors.steel,
          width: 2,
        ),
        boxShadow: on
            ? [
                BoxShadow(
                  color: RodiColors.danger.withValues(alpha: 0.6),
                  blurRadius: 10,
                ),
              ]
            : const [],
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
