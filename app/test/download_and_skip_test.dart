import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:rodi_vision/src/api/api_client.dart';
import 'package:rodi_vision/src/l10n/strings.dart';
import 'package:rodi_vision/src/models/models.dart';
import 'package:rodi_vision/src/report/sharer.dart';
import 'package:rodi_vision/src/screens/capture_screen.dart';
import 'package:rodi_vision/src/screens/report_screen.dart';
import 'package:rodi_vision/src/state/inspection_controller.dart';
import 'package:rodi_vision/src/state/upload_queue.dart';

import 'fakes/capture_helpers.dart';
import 'fakes/fake_capture_service.dart';
import 'fakes/fake_queue_store.dart';
import 'fakes/fake_rodi_api.dart';
import 'fakes/report_fixtures.dart';

/// Records what would be saved; [cancel] simulates closing the "Guardar como" dialog.
class FakePdfSaver implements PdfSaver {
  FakePdfSaver({this.cancel = false});

  bool cancel;
  final List<ReportPdf> saved = [];

  @override
  Future<bool> savePdf(ReportPdf pdf) async {
    if (cancel) return false;
    saved.add(pdf);
    return true;
  }
}

class _NoShare implements Sharer {
  @override
  Future<void> sharePdf(String filePath, {String? subject}) async {}
}

void main() {
  group('Descargar PDF (customer report)', () {
    late FakeRodiApi fake;

    setUp(() {
      fake = FakeRodiApi()
        ..reports[ReportLang.es] = reportFixture(ReportLang.es);
    });

    Future<void> pump(WidgetTester t, PdfSaver saver) async {
      await t.pumpWidget(
        MaterialApp(
          home: ReportScreen(
            api: fake,
            inspectionId: 'insp-1',
            sharer: _NoShare(),
            saver: saver,
            stagePdf: (pdf) async => '/tmp/${pdf.filename}',
            onNewInspection: () {},
          ),
        ),
      );
      await t.pumpAndSettle();
    }

    testWidgets('saves the server PDF and confirms', (t) async {
      final saver = FakePdfSaver();
      await pump(t, saver);
      await t.ensureVisible(find.byKey(const Key('downloadPdf')));
      await t.tap(find.byKey(const Key('downloadPdf')));
      await t.pumpAndSettle();
      expect(fake.calls, contains('getReportPdf es'));
      expect(saver.saved, hasLength(1));
      expect(saver.saved.single.bytes, fake.pdf.bytes);
      expect(find.text(Strings.pdfSaved), findsOneWidget);
    });

    testWidgets('cancelling the dialog says nothing', (t) async {
      final saver = FakePdfSaver(cancel: true);
      await pump(t, saver);
      await t.ensureVisible(find.byKey(const Key('downloadPdf')));
      await t.tap(find.byKey(const Key('downloadPdf')));
      await t.pumpAndSettle();
      expect(find.text(Strings.pdfSaved), findsNothing);
      expect(find.text(Strings.pdfSaveFailed), findsNothing);
    });

    testWidgets('server error shows its message, button stays usable', (
      t,
    ) async {
      final saver = FakePdfSaver();
      await pump(t, saver);
      fake.failNext([
        const ApiException('El servidor ha fallado.', statusCode: 500),
      ]);
      await t.ensureVisible(find.byKey(const Key('downloadPdf')));
      await t.tap(find.byKey(const Key('downloadPdf')));
      await t.pumpAndSettle();
      expect(saver.saved, isEmpty);
      expect(find.text('El servidor ha fallado.'), findsOneWidget);
      expect(
        t
            .widget<OutlinedButton>(find.byKey(const Key('downloadPdf')))
            .onPressed,
        isNotNull,
      );
    });
  });

  group('Skip buttons in capture', () {
    Future<InspectionController> pump(
      WidgetTester t, {
      required VoidCallback onFinished,
    }) async {
      final api = FakeRodiApi();
      final c = InspectionController(
        api: api,
        queue: UploadQueue(
          api: api,
          store: FakeQueueStore(),
          backoff: const [Duration(milliseconds: 10)],
          pollInterval: const Duration(milliseconds: 10),
        ),
        capture: FakeCaptureService(),
        imageProcessor: FakeImageProcessor(),
      );
      await c.start();
      await t.pumpWidget(
        MaterialApp(
          home: CaptureScreen(controller: c, onFinished: onFinished),
        ),
      );
      await t.pump();
      return c;
    }

    Future<void> dispose(WidgetTester t, InspectionController c) async {
      await t.pumpWidget(const SizedBox());
      await t.pump(const Duration(seconds: 2));
      c.queue.dispose();
      c.dispose();
    }

    testWidgets(
      'one photo, skip to the video, skip the video: review with no video',
      (t) async {
        var finished = 0;
        final c = await pump(t, onFinished: () => finished++);
        await t.tap(find.byKey(const Key('shutter')));
        await t.pump();
        await t.pump(const Duration(milliseconds: 50));

        await t.tap(find.byKey(const Key('skip-photos')));
        await t.pump();
        await t.pump();
        expect(find.byKey(const Key('record-toggle')), findsOneWidget);

        await t.ensureVisible(find.byKey(const Key('skip-video')));
        await t.tap(find.byKey(const Key('skip-video')));
        await t.pump();
        expect(finished, 1);
        expect(c.videoQueued, isFalse);
        expect(c.photosComplete, isFalse);
        await dispose(t, c);
      },
    );

    testWidgets('skip is hidden once all photos are taken', (t) async {
      final c = await pump(t, onFinished: () {});
      expect(find.byKey(const Key('skip-photos')), findsOneWidget);
      for (var i = 0; i < 7; i++) {
        await shootAndNext(t);
      }
      // One photo left: still skippable.
      expect(find.byKey(const Key('skip-photos')), findsOneWidget);
      await tapShutter(t);
      expect(find.byKey(const Key('skip-photos')), findsNothing);
      await dispose(t, c);
    });
  });
}
