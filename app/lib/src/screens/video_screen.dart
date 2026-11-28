import 'dart:async';

import 'package:flutter/material.dart';

import '../capture/capture_service.dart';
import '../l10n/strings.dart';
import '../state/inspection_controller.dart';
import '../widgets/camera_guard.dart';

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
    _elapsed += _tick;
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
      _logVideoError(e);
      if (mounted) {
        setState(() {
          _recording = false;
          _error = Strings.videoFailed;
        });
      }
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  String get _clock {
    final m = _elapsed.inMinutes.toString().padLeft(2, '0');
    final s = (_elapsed.inSeconds % 60).toString().padLeft(2, '0');
    return '$m:$s';
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Stack(
      children: [
        Positioned.fill(child: widget.controller.capture.preview()),
        SafeArea(
          child: Column(
            children: [
              Material(
                color: Colors.black54,
                child: Padding(
                  padding: const EdgeInsets.all(16),
                  child: Row(
                    children: [
                      Expanded(
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            Text(
                              Strings.walkaroundTitle,
                              style: theme.textTheme.titleLarge?.copyWith(
                                color: Colors.white,
                              ),
                            ),
                            const Text(
                              Strings.walkaroundHint,
                              style: TextStyle(color: Colors.white70),
                            ),
                          ],
                        ),
                      ),
                      Text(
                        _clock,
                        key: const Key('video-timer'),
                        style: theme.textTheme.headlineMedium?.copyWith(
                          color: _recording ? Colors.redAccent : Colors.white,
                          fontFeatures: const [FontFeature.tabularFigures()],
                        ),
                      ),
                    ],
                  ),
                ),
              ),
              const Spacer(),
              if (_error != null)
                Container(
                  color: Colors.black54,
                  padding: const EdgeInsets.all(8),
                  child: Row(
                    mainAxisSize: MainAxisSize.min,
                    children: [
                      Icon(Icons.error, color: Colors.red.shade300),
                      const SizedBox(width: 8),
                      Flexible(
                        child: Text(
                          _error!,
                          style: const TextStyle(color: Colors.white),
                        ),
                      ),
                    ],
                  ),
                ),
              Padding(
                padding: const EdgeInsets.all(24),
                child: Column(
                  children: [
                    SizedBox(
                      width: double.infinity,
                      height: 72,
                      child: FilledButton.icon(
                        key: const Key('record-toggle'),
                        onPressed: _busy ? null : (_recording ? _stop : _start),
                        style: FilledButton.styleFrom(
                          backgroundColor: _recording
                              ? Colors.grey.shade800
                              : Colors.red.shade700,
                          foregroundColor: Colors.white,
                        ),
                        icon: Icon(
                          _recording ? Icons.stop : Icons.fiber_manual_record,
                        ),
                        label: Text(
                          _recording ? Strings.recordStop : Strings.recordStart,
                        ),
                      ),
                    ),
                    if (!_recording && widget.onBack != null)
                      TextButton(
                        onPressed: _busy ? null : widget.onBack,
                        child: const Text(
                          Strings.backToPhotos,
                          style: TextStyle(color: Colors.white),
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

/// Logs the real cause of a video failure (camera error code/description only; no personal data) so it can be
/// read with `flutter logs` / `adb logcat -s flutter`.
void _logVideoError(Exception e) {
  final cause = e is VideoException ? ' cause=${e.cause}' : '';
  debugPrint('rodi.video error: $e$cause');
}
