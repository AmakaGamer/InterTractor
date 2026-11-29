import 'dart:typed_data';

import 'package:image_picker/image_picker.dart';

/// Picks an existing photo or video instead of shooting one: the phone gallery on Android, a file dialog on
/// Windows. Used to test the readers with photos taken earlier, and as the "camera" of the desktop build.
abstract interface class MediaPicker {
  /// The picked image's bytes, or null when the user cancelled.
  Future<Uint8List?> pickPhoto();

  /// Local path of the picked video, or null when the user cancelled.
  Future<String?> pickVideo();
}

/// [MediaPicker] over the `image_picker` plugin.
class ImagePickerMediaPicker implements MediaPicker {
  ImagePickerMediaPicker({ImagePicker? picker})
    : _picker = picker ?? ImagePicker();

  final ImagePicker _picker;

  @override
  Future<Uint8List?> pickPhoto() async {
    // Full resolution: the app's own downscale (same as for camera shots) runs afterwards.
    final file = await _picker.pickImage(source: ImageSource.gallery);
    return file == null ? null : await file.readAsBytes();
  }

  @override
  Future<String?> pickVideo() async {
    final file = await _picker.pickVideo(source: ImageSource.gallery);
    return file?.path;
  }
}
