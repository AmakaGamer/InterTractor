import 'dart:convert';
import 'dart:developer' as developer;
import 'dart:io';
import 'dart:typed_data';

import 'package:path_provider/path_provider.dart';

import '../api/rodi_api.dart';
import '../models/models.dart';

enum UploadState {
  waiting,
  uploading,
  processing,
  done,
  failed;

  static UploadState parse(Object? raw) => UploadState.values.firstWhere(
    (s) => s.name == raw,
    orElse: () => UploadState.failed,
  );
}

/// One queued upload: the bundle of all current photos of one slot (1-3 files) or the walk-around video.
class QueueItem {
  QueueItem({
    required this.id,
    required this.inspectionId,
    required this.slotId,
    required this.isVideo,
    this.position,
    this.kind,
    this.path,
    List<String>? paths,
    this.state = UploadState.waiting,
    this.attempts = 0,
    this.jobId,
    this.errorCode,
    this.errorMessage,
  }) : paths = paths ?? <String>[];

  final String id;
  final String inspectionId;

  /// `ShotSlot.id` for photos, `walkaround` for the video.
  final String slotId;
  final bool isVideo;
  final TyrePosition? position;
  final TyreShotKind? kind;

  /// Video file inside the queue directory; null once the video is done. Photos use [paths].
  String? path;

  /// Photo files of the slot (kept after upload so a later "add another" can resend the whole slot;
  /// wiped when the next inspection starts). Empty for videos.
  final List<String> paths;

  /// Photos in this bundle (at least 1 for a photo item, even if a legacy manifest lost its files).
  int get shotCount => isVideo ? 0 : (paths.isEmpty ? 1 : paths.length);
  UploadState state;
  int attempts;
  String? jobId;
  String? errorCode;
  String? errorMessage;

  /// Last job progress (0..1); memory only.
  double? progress;

  bool get isActive =>
      state == UploadState.waiting ||
      state == UploadState.uploading ||
      state == UploadState.processing;

  Map<String, dynamic> toJson() => {
    'id': id,
    'inspection_id': inspectionId,
    'slot_id': slotId,
    'is_video': isVideo,
    'position': position?.wire,
    'kind': kind?.pathSegment,
    'path': path,
    'paths': paths,
    'state': state.name,
    'attempts': attempts,
    'job_id': jobId,
    'error_code': errorCode,
    'error_message': errorMessage,
  };

  /// Throws [FormatException] on a malformed entry.
  factory QueueItem.fromJson(Map<String, dynamic> json) {
    final id = json['id'];
    final inspectionId = json['inspection_id'];
    final slotId = json['slot_id'];
    if (id is! String || inspectionId is! String || slotId is! String) {
      throw const FormatException(
        'queue item missing id/inspection_id/slot_id',
      );
    }
    final kindRaw = json['kind'];
    final isVideo = json['is_video'] == true;
    return QueueItem(
      id: id,
      inspectionId: inspectionId,
      slotId: slotId,
      isVideo: isVideo,
      position: json['position'] == null
          ? null
          : TyrePosition.parse(json['position']),
      kind: TyreShotKind.values
          .where((k) => k.pathSegment == kindRaw)
          .firstOrNull,
      path: isVideo ? json['path'] as String? : null,
      paths: [
        for (final p in (json['paths'] as List<dynamic>? ?? const <dynamic>[]))
          p as String,
        // Manifest written before bundling: one file in `path`.
        if (!isVideo && json['paths'] == null && json['path'] is String)
          json['path'] as String,
      ],
      state: UploadState.parse(json['state']),
      attempts: (json['attempts'] as num?)?.toInt() ?? 0,
      jobId: json['job_id'] as String?,
      errorCode: json['error_code'] as String?,
      errorMessage: json['error_message'] as String?,
    );
  }
}

/// Everything persisted: the open inspection and its items (slot state is derived from items).
class QueueSnapshot {
  const QueueSnapshot({required this.inspectionId, required this.items});

  static const int version = 1;

  final String? inspectionId;
  final List<QueueItem> items;

  Map<String, dynamic> toJson() => {
    'version': version,
    'inspection_id': inspectionId,
    'items': [for (final item in items) item.toJson()],
  };

  /// Throws [FormatException] (or a cast error) on malformed input; callers treat both as corrupt.
  factory QueueSnapshot.fromJson(Map<String, dynamic> json) {
    final rawItems = json['items'];
    if (rawItems is! List) {
      throw const FormatException('queue manifest without items');
    }
    return QueueSnapshot(
      inspectionId: json['inspection_id'] as String?,
      items: [
        for (final raw in rawItems)
          QueueItem.fromJson(raw as Map<String, dynamic>),
      ],
    );
  }
}

/// Disk boundary of the upload queue (swapped for a temp dir in tests).
abstract interface class QueueStore {
  /// The saved snapshot, or null when none exists or it is unreadable (never throws).
  Future<QueueSnapshot?> load();

  Future<void> save(QueueSnapshot snapshot);

  /// Stores photo bytes in the queue directory and returns the file path.
  Future<String> saveFile(String name, Uint8List bytes);

  /// Copies a file (the camera's video) into the queue directory and returns the new path.
  Future<String> copyFileIn(String name, String sourcePath);

  Future<Uint8List> readFile(String path);

  Future<void> deleteFile(String path);

  /// Removes manifest and every stored file (new inspection).
  Future<void> clear();
}

/// [QueueStore] on a directory. The manifest is written atomically (temp file + rename).
class FileQueueStore implements QueueStore {
  FileQueueStore(this.root);

  /// `<app documents>/queue` through path_provider.
  static Future<FileQueueStore> inAppDocuments() async {
    final docs = await getApplicationDocumentsDirectory();
    return FileQueueStore(
      Directory('${docs.path}${Platform.pathSeparator}queue'),
    );
  }

  final Directory root;

  File get _manifest =>
      File('${root.path}${Platform.pathSeparator}manifest.json');

  String _pathFor(String name) {
    // Server-independent but still guard: a name is a bare file name, never a path.
    final safe = name.replaceAll(RegExp(r'[\\/:]'), '_');
    return '${root.path}${Platform.pathSeparator}$safe';
  }

  @override
  Future<QueueSnapshot?> load() async {
    try {
      if (!await _manifest.exists()) return null;
      final decoded = jsonDecode(await _manifest.readAsString());
      if (decoded is! Map<String, dynamic>) {
        throw const FormatException('manifest is not an object');
      }
      return QueueSnapshot.fromJson(decoded);
    } on Object catch (e) {
      // Corrupt or unreadable: start clean, keep the files on disk for manual recovery.
      developer.log(
        'ignoring unreadable queue manifest: $e',
        name: 'rodi.queue',
      );
      return null;
    }
  }

  @override
  Future<void> save(QueueSnapshot snapshot) async {
    await root.create(recursive: true);
    final tmp = File('${_manifest.path}.tmp');
    await tmp.writeAsString(jsonEncode(snapshot.toJson()), flush: true);
    await tmp.rename(_manifest.path);
  }

  @override
  Future<String> saveFile(String name, Uint8List bytes) async {
    await root.create(recursive: true);
    final target = _pathFor(name);
    final tmp = File('$target.tmp');
    await tmp.writeAsBytes(bytes, flush: true);
    await tmp.rename(target);
    return target;
  }

  @override
  Future<String> copyFileIn(String name, String sourcePath) async {
    await root.create(recursive: true);
    final target = _pathFor(name);
    await File(sourcePath).copy(target);
    return target;
  }

  @override
  Future<Uint8List> readFile(String path) => File(path).readAsBytes();

  @override
  Future<void> deleteFile(String path) async {
    // Only ever delete inside the queue directory.
    if (!File(path).absolute.path.startsWith(root.absolute.path)) return;
    try {
      await File(path).delete();
    } on FileSystemException {
      // already gone
    }
  }

  @override
  Future<void> clear() async {
    await root.create(recursive: true);
    // Empty the directory instead of deleting it (Windows refuses while a handle is open).
    await for (final entity in root.list()) {
      try {
        await entity.delete(recursive: true);
      } on FileSystemException catch (e) {
        developer.log(
          'could not delete ${entity.path}: $e',
          name: 'rodi.queue',
        );
      }
    }
  }
}
