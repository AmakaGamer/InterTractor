import 'dart:typed_data';

import 'package:rodi_vision/src/state/queue_store.dart';

/// In-memory [QueueStore]: no real IO, so it works inside `testWidgets` (fake async clock).
/// Share one instance between two controllers to simulate an app restart.
class FakeQueueStore implements QueueStore {
  QueueSnapshot? snapshot;
  final Map<String, Uint8List> files = {};

  @override
  Future<QueueSnapshot?> load() async => snapshot;

  @override
  Future<void> save(QueueSnapshot value) async {
    // Round-trip through JSON like the disk store does, so later mutations do not leak in.
    snapshot = QueueSnapshot.fromJson(value.toJson());
  }

  @override
  Future<String> saveFile(String name, Uint8List bytes) async {
    files['mem/$name'] = bytes;
    return 'mem/$name';
  }

  @override
  Future<String> copyFileIn(String name, String sourcePath) async {
    files['mem/$name'] = Uint8List.fromList([0, 0, 0, 24]);
    return 'mem/$name';
  }

  @override
  Future<Uint8List> readFile(String path) async {
    final bytes = files[path];
    if (bytes == null) throw StateError('missing $path');
    return bytes;
  }

  @override
  Future<void> deleteFile(String path) async => files.remove(path);

  @override
  Future<void> clear() async {
    snapshot = null;
    files.clear();
  }
}
