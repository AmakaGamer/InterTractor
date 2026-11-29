import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

/// "Siguiente" in the photo tray: `next-step`, or `continue-video` when it leads to the video.
final Finder nextButton = find.byWidgetPredicate(
  (w) =>
      w.key == const Key('next-step') || w.key == const Key('continue-video'),
);

Future<void> tapShutter(WidgetTester t) async {
  await t.tap(find.byKey(const Key('shutter')));
  await t.pump();
  await t.pump(const Duration(milliseconds: 50));
}

/// One photo for the current step, then "Siguiente".
Future<void> shootAndNext(WidgetTester t) async {
  await tapShutter(t);
  await t.tap(nextButton);
  await t.pump();
  await t.pump(const Duration(milliseconds: 50));
}

/// The 8 required photos (one per step) and the jump to the video.
Future<void> takeAllPhotos(WidgetTester t) async {
  for (var i = 0; i < 8; i++) {
    await shootAndNext(t);
  }
  await t.pump();
}
