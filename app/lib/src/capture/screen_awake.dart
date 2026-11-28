import 'package:flutter/services.dart';

/// Keeps the Android screen on while the capture flow is shown (a sleeping phone ends the recording).
/// No-op where the native side is missing (tests, iOS).
class ScreenAwake {
  const ScreenAwake._();

  static const MethodChannel _channel = MethodChannel('rodi/screen');

  static Future<void> set({required bool on}) async {
    try {
      await _channel.invokeMethod<void>('keepOn', on);
    } on MissingPluginException {
      // no native handler: nothing to do
    } on PlatformException {
      // best effort
    }
  }
}
