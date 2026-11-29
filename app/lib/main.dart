import 'dart:async';
import 'dart:io' show Platform;

import 'package:flutter/foundation.dart' show kIsWeb;
import 'package:flutter/material.dart';

import 'src/api/rodi_api.dart';
import 'src/capture/camera_capture_service.dart';
import 'src/capture/file_capture_service.dart';
import 'src/capture/media_picker.dart';
import 'src/capture/image_processor.dart';
import 'src/capture/luma_quality.dart';
import 'src/report/sharer.dart';
import 'src/l10n/strings.dart';
import 'src/screens/capture_screen.dart';
import 'src/screens/connection_screen.dart';
import 'src/screens/diff_screen.dart';
import 'src/screens/intake_screen.dart';
import 'src/screens/report_screen.dart';
import 'src/screens/review_screen.dart';
import 'src/screens/vehicle_screen.dart';
import 'src/screens/video_screen.dart';
import 'src/state/inspection_controller.dart';
import 'src/state/queue_store.dart';
import 'src/state/upload_queue.dart';
import 'src/theme/rodi_theme.dart';

void main() => runApp(const RodiVisionApp());

/// Builds the API for the address typed on the connection screen (injectable for tests).
typedef RodiApiFactory = RodiApi Function(String baseUrl);

/// Builds the capture controller (camera, queue, disk) around an API (injectable for tests).
typedef ControllerFactory = Future<InspectionController> Function(RodiApi api);

RodiApi _httpApi(String baseUrl) => HttpRodiApi(baseUrl);

/// Desktop builds (Windows) have no camera plugin: photos and videos come from files instead.
bool get _isDesktop =>
    !kIsWeb && (Platform.isWindows || Platform.isLinux || Platform.isMacOS);

Future<InspectionController> _realController(RodiApi api) async {
  final store = await FileQueueStore.inAppDocuments();
  final picker = ImagePickerMediaPicker();
  return InspectionController(
    api: api,
    queue: UploadQueue(api: api, store: store),
    capture: _isDesktop ? FileCaptureService(picker) : CameraCaptureService(),
    imageProcessor: NativeImageProcessor(),
    qualityGate: const LumaQualityGate(),
    picker: picker,
  );
}

class RodiVisionApp extends StatefulWidget {
  const RodiVisionApp({
    super.key,
    this.apiFactory = _httpApi,
    this.controllerFactory = _realController,
    this.videoMaxDuration,
    this.sharer = const SharePlusSharer(),
    this.stagePdf = stagePdfInTemp,
    this.clearStaged = clearStagedPdfs,
  });

  final RodiApiFactory apiFactory;
  final ControllerFactory controllerFactory;

  /// Test hook; null keeps the 90 s production limit.
  final Duration? videoMaxDuration;

  /// Share sheet and temp-file writer for the report PDF (fakes in tests).
  final Sharer sharer;
  final PdfStager stagePdf;

  /// Deletes staged PDFs on "Nueva inspección".
  final PdfCleaner clearStaged;

  @override
  State<RodiVisionApp> createState() => _RodiVisionAppState();
}

class _RodiVisionAppState extends State<RodiVisionApp> {
  final _navigator = GlobalKey<NavigatorState>();
  InspectionController? _controller;
  bool _opening = false;

  /// Last finished inspection (session memory only): offered as the check-in to compare with.
  String? _previousInspectionId;

  /// "Atendido por" remembered for this session only (memory, never stored).
  String? _receptionistName;

  /// A check-in was begun and not yet finalized: "Empezar" must not silently wipe it.
  bool _inProgress = false;

  NavigatorState get _nav => _navigator.currentState!;

  @override
  void dispose() {
    _releaseController();
    super.dispose();
  }

  void _releaseController() {
    final old = _controller;
    _controller = null;
    _inProgress = false;
    if (old != null) {
      old.queue.dispose();
      old.dispose();
    }
  }

  /// "Continuar" on the connection screen: build services, restore a persisted check-in, offer to resume it.
  Future<void> _onConnected(String baseUrl) async {
    if (_opening) return;
    _opening = true;
    try {
      _releaseController();
      final controller = await widget.controllerFactory(
        widget.apiFactory(baseUrl),
      );
      _controller = controller;
      await controller.restore();
      if (!mounted) return;
      if (controller.hasInspection) {
        final resume = await _askResume();
        if (!mounted) return;
        if (resume == true) {
          _resume(controller);
          return;
        }
        if (resume == null) return;
      }
      _openVehicle(controller);
    } finally {
      _opening = false;
    }
  }

  Future<bool?> _askResume() {
    return showDialog<bool>(
      context: _nav.overlay!.context,
      barrierDismissible: false,
      builder: (context) => AlertDialog(
        title: const Text(Strings.resumeTitle),
        content: const Text(Strings.resumeBody),
        actions: [
          TextButton(
            onPressed: () => Navigator.of(context).pop(false),
            child: const Text(Strings.resumeNew),
          ),
          FilledButton(
            onPressed: () => Navigator.of(context).pop(true),
            child: const Text(Strings.resumeContinue),
          ),
        ],
      ),
    );
  }

  Future<bool?> _askInProgress() {
    return showDialog<bool>(
      context: _nav.overlay!.context,
      barrierDismissible: false,
      builder: (context) => AlertDialog(
        title: const Text(Strings.inProgressTitle),
        content: const Text(Strings.inProgressBody),
        actions: [
          TextButton(
            onPressed: () => Navigator.of(context).pop(false),
            child: const Text(Strings.inProgressNew),
          ),
          FilledButton(
            onPressed: () => Navigator.of(context).pop(true),
            child: const Text(Strings.resumeContinue),
          ),
        ],
      ),
    );
  }

  void _resume(InspectionController controller) {
    if (controller.videoQueued) {
      _openReview(controller, replace: false);
    } else {
      _openCapture(controller);
    }
  }

  void _openVehicle(InspectionController controller) {
    _nav.push(
      MaterialPageRoute<void>(
        builder: (_) => VehicleScreen(
          api: controller.api,
          onStarted: (inspection) async {
            if (_inProgress && controller.hasInspection) {
              final keepCurrent = await _askInProgress();
              if (!mounted) return;
              if (keepCurrent != false) {
                _resume(controller);
                return;
              }
            }
            await controller.begin(inspection);
            if (mounted) _openCapture(controller);
          },
        ),
      ),
    );
  }

  void _openCapture(InspectionController controller) {
    _inProgress = true;
    _nav.push(
      MaterialPageRoute<void>(
        builder: (_) => CaptureScreen(
          controller: controller,
          videoMaxDuration: widget.videoMaxDuration ?? defaultVideoMaxDuration,
          onFinished: () => _openReview(controller, replace: true),
        ),
      ),
    );
  }

  void _openReview(InspectionController controller, {required bool replace}) {
    _inProgress = true;
    final route = MaterialPageRoute<void>(
      builder: (_) => ReviewScreen(
        controller: controller,
        onFinalize: () => _finalize(controller),
        onOpenIntake: () => _openIntake(controller),
        onCompare: _compareCallback(controller),
      ),
    );
    if (replace) {
      _nav.pushReplacement(route);
    } else {
      _nav.push(route);
    }
  }

  VoidCallback? _compareCallback(InspectionController controller) {
    final previous = _previousInspectionId;
    if (previous == null || previous == controller.inspectionId) return null;
    return () {
      final current = controller.inspectionId;
      if (current == null) return;
      _nav.push(
        MaterialPageRoute<void>(
          builder: (_) => DiffScreen(
            api: controller.api,
            checkOutId: current,
            checkInId: previous,
          ),
        ),
      );
    };
  }

  /// "Finalizar": show the customer report first; "Nueva inspección" then returns to a fresh vehicle screen.
  void _finalize(InspectionController controller) {
    final id = controller.inspectionId;
    if (id == null) {
      _startNext(controller);
      return;
    }
    // _inProgress stays true: back to review and a new car must still prompt. Only _startNext clears it.
    _nav.push(
      MaterialPageRoute<void>(
        builder: (_) => ReportScreen(
          api: controller.api,
          inspectionId: id,
          sharer: widget.sharer,
          stagePdf: widget.stagePdf,
          onNewInspection: () => _startNext(controller),
          onOpenIntake: () => _openIntake(controller),
        ),
      ),
    );
  }

  /// Intake sheet + signature; "Volver al informe" pops back to whatever screen opened it.
  void _openIntake(InspectionController controller) {
    final id = controller.inspectionId;
    if (id == null) return;
    _nav.push(
      MaterialPageRoute<void>(
        builder: (_) => IntakeScreen(
          api: controller.api,
          inspectionId: id,
          sharer: widget.sharer,
          stagePdf: widget.stagePdf,
          initialReceptionist: _receptionistName,
          onReceptionistChanged: (name) => _receptionistName = name,
          onBackToReport: () => _nav.pop(),
        ),
      ),
    );
  }

  /// Back to the start of the stack and ready for the next check-in.
  void _startNext(InspectionController controller) {
    _previousInspectionId = controller.inspectionId ?? _previousInspectionId;
    _inProgress = false;
    unawaited(widget.clearStaged().catchError((Object _) {}));
    _nav.popUntil((route) => route.isFirst);
    _openVehicle(controller);
  }

  @override
  Widget build(BuildContext context) {
    return MaterialApp(
      navigatorKey: _navigator,
      title: Strings.appName,
      theme: rodiLightTheme,
      debugShowCheckedModeBanner: false,
      home: ConnectionScreen(onContinue: _onConnected),
    );
  }
}
