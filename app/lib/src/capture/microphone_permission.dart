import 'package:flutter/services.dart';

/// Asks Android for the microphone permission. Needed only because the camera plugin (camera_android_camerax
/// 0.6.19) always attaches a muted audio track to videos; the track stays muted, so no sound is recorded.
abstract class MicrophonePermission {
  /// True when granted (or not needed on this platform).
  Future<bool> request();
}

class AndroidMicrophonePermission implements MicrophonePermission {
  const AndroidMicrophonePermission();

  static const MethodChannel _channel = MethodChannel('rodi/permissions');

  @override
  Future<bool> request() async {
    try {
      return await _channel.invokeMethod<bool>('requestMicrophone') ?? false;
    } on MissingPluginException {
      return true; // no native handler (tests, other platforms): nothing to ask
    } on PlatformException {
      return false;
    }
  }
}
