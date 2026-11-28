import 'dart:typed_data';

/// Result of an on-device check before a photo is queued.
class QualityVerdict {
  const QualityVerdict.pass() : ok = true, reason = null;

  /// [reason] is a stable code (e.g. `blurry`, `dark`) the UI maps to a Spanish "retake" prompt.
  const QualityVerdict.retake(String this.reason) : ok = false;

  final bool ok;
  final String? reason;
}

/// Hook for the blur/brightness check (M3). Called on the downscaled JPEG before enqueue.
abstract interface class QualityGate {
  Future<QualityVerdict> check(Uint8List jpegBytes);
}

/// Default until M3: accepts everything.
class PassAllQualityGate implements QualityGate {
  const PassAllQualityGate();

  @override
  Future<QualityVerdict> check(Uint8List jpegBytes) async =>
      const QualityVerdict.pass();
}
