import 'dart:async';

import 'package:flutter/material.dart';

import '../capture/capture_service.dart';
import '../l10n/strings.dart';
import '../theme/rodi_theme.dart';

enum _CameraState { starting, ready, denied, unavailable }

/// Lets a screen run async work (e.g. stop and save a recording) before [CameraGuard] releases the camera.
/// [cutSeconds] / [cutItemId] carry the result across the rebuild that follows the release.
class CameraReleaseHook {
  /// Registered by the screen while it has something to save; null otherwise.
  Future<void> Function()? beforeRelease;

  /// Length of a recording that was cut by the app leaving the foreground, until consumed.
  int? cutSeconds;

  /// Queue id of the partial video, so "repetir" can drop it.
  String? cutItemId;

  /// Whether the guard must release the camera on `inactive` (and not only on `paused`).
  bool get hasPendingWork => beforeRelease != null;
}

/// Opens the camera, shows the Spanish permission-denied / unavailable state with "Reintentar", releases
/// the camera when the app is paused (reopened on resume) and when the widget goes away.
class CameraGuard extends StatefulWidget {
  const CameraGuard({
    super.key,
    required this.capture,
    required this.builder,
    this.releaseHook,
    this.mode = CaptureMode.photo,
  });

  final CaptureService capture;

  /// What the camera is used for; changing it reopens the camera (photo: full resolution, video: 1080p)
  /// and rebuilds [builder] with the new preview.
  final CaptureMode mode;

  /// Awaited before the camera is released while the app goes to the background.
  final CameraReleaseHook? releaseHook;

  /// Built once the camera is ready.
  final WidgetBuilder builder;

  @override
  State<CameraGuard> createState() => _CameraGuardState();
}

class _CameraGuardState extends State<CameraGuard> with WidgetsBindingObserver {
  _CameraState _state = _CameraState.starting;
  bool _released = false;
  bool _releasing = false;
  int _openSeq = 0;
  bool _switching = false;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    _open();
  }

  @override
  void didUpdateWidget(CameraGuard oldWidget) {
    super.didUpdateWidget(oldWidget);
    // While released (app paused) the resume reopens with the new mode anyway.
    if (oldWidget.mode != widget.mode && !_released && !_releasing) {
      _switching = true;
      unawaited(_open());
    }
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    widget.capture.dispose();
    super.dispose();
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState lifecycle) {
    final hook = widget.releaseHook;
    final leaving =
        lifecycle == AppLifecycleState.paused ||
        (lifecycle == AppLifecycleState.inactive &&
            (hook?.hasPendingWork ?? false));
    if (leaving && _state == _CameraState.ready) {
      _released = true;
      unawaited(_release(hook));
    } else if (lifecycle == AppLifecycleState.resumed && _released) {
      _released = false;
      if (!_releasing) _open(); // otherwise _release reopens when it is done
    }
  }

  Future<void> _release(CameraReleaseHook? hook) async {
    _releasing = true;
    try {
      await _releaseNow(hook);
    } finally {
      _releasing = false;
    }
    if (mounted && !_released) unawaited(_open());
  }

  Future<void> _releaseNow(CameraReleaseHook? hook) async {
    final before = hook?.beforeRelease;
    if (before != null) {
      try {
        await before();
      } on Exception {
        // the screen reports its own failure; the camera must be released regardless
      }
    }
    if (!mounted) return;
    setState(() => _state = _CameraState.starting);
    await widget.capture.dispose();
  }

  Future<void> _open() async {
    if (_state != _CameraState.starting) {
      setState(() => _state = _CameraState.starting);
    }
    final seq = ++_openSeq;
    try {
      await widget.capture.prepareFor(widget.mode);
      if (seq != _openSeq) return; // a newer open (mode change) owns the state
      if (mounted && !_released) {
        setState(() {
          _switching = false;
          _state = _CameraState.ready;
        });
      }
    } on CaptureException catch (e) {
      if (mounted && seq == _openSeq) {
        setState(
          () => _state = e.isPermissionDenied
              ? _CameraState.denied
              : _CameraState.unavailable,
        );
      }
    } on Exception {
      if (mounted && seq == _openSeq) {
        setState(() => _state = _CameraState.unavailable);
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    return switch (_state) {
      _CameraState.ready => widget.builder(context),
      _CameraState.starting => _Starting(switching: _switching),
      _CameraState.denied => _Problem(
        title: Strings.cameraDenied,
        body: Strings.cameraDeniedHelp,
        onRetry: _open,
      ),
      _CameraState.unavailable => _Problem(
        title: Strings.cameraUnavailable,
        body: null,
        onRetry: _open,
      ),
    };
  }
}

/// Camera opening: a graphite tile with a breathing camera icon (not a bare spinner) and one short line.
class _Starting extends StatefulWidget {
  const _Starting({required this.switching});

  final bool switching;

  @override
  State<_Starting> createState() => _StartingState();
}

class _StartingState extends State<_Starting>
    with SingleTickerProviderStateMixin {
  late final AnimationController _breath = AnimationController(
    vsync: this,
    duration: RodiMotion.pulse,
  );

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    if (MediaQuery.maybeDisableAnimationsOf(context) ?? false) {
      _breath.stop();
    } else if (!_breath.isAnimating) {
      _breath.repeat(reverse: true);
    }
  }

  @override
  void dispose() {
    _breath.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final text = Theme.of(context).textTheme;
    return ColoredBox(
      color: RodiColors.ink,
      child: Center(
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            FadeTransition(
              opacity: Tween(begin: 0.5, end: 1.0).animate(_breath),
              child: Container(
                width: 88,
                height: 88,
                decoration: BoxDecoration(
                  color: RodiColors.graphite,
                  borderRadius: BorderRadius.circular(RodiRadius.l),
                ),
                child: const Icon(
                  Icons.photo_camera_rounded,
                  size: 40,
                  color: RodiColors.yellow,
                ),
              ),
            ),
            const SizedBox(height: RodiSpace.l),
            Text(
              widget.switching
                  ? Strings.cameraSwitching
                  : Strings.cameraStarting,
              style: text.titleMedium?.copyWith(color: RodiColors.white),
            ),
          ],
        ),
      ),
    );
  }
}

class _Problem extends StatelessWidget {
  const _Problem({
    required this.title,
    required this.body,
    required this.onRetry,
  });

  final String title;
  final String? body;
  final VoidCallback onRetry;

  @override
  Widget build(BuildContext context) {
    final text = Theme.of(context).textTheme;
    return ColoredBox(
      color: RodiColors.ink,
      child: Center(
        child: Padding(
          padding: const EdgeInsets.all(RodiSpace.xl),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              Container(
                width: 88,
                height: 88,
                decoration: BoxDecoration(
                  color: RodiColors.graphite,
                  borderRadius: BorderRadius.circular(RodiRadius.l),
                ),
                child: const Icon(
                  Icons.no_photography_rounded,
                  size: 40,
                  color: RodiColors.danger,
                ),
              ),
              const SizedBox(height: RodiSpace.l),
              Text(
                title,
                style: text.headlineSmall?.copyWith(color: RodiColors.white),
                textAlign: TextAlign.center,
              ),
              if (body != null) ...[
                const SizedBox(height: RodiSpace.s),
                Text(
                  body!,
                  style: text.bodyMedium?.copyWith(color: RodiColors.white),
                  textAlign: TextAlign.center,
                ),
              ],
              const SizedBox(height: RodiSpace.xl),
              FilledButton(
                onPressed: onRetry,
                style: FilledButton.styleFrom(minimumSize: const Size(200, 56)),
                child: const Text(Strings.retry),
              ),
            ],
          ),
        ),
      ),
    );
  }
}
