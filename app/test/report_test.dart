import 'dart:convert';
import 'dart:io';
import 'dart:typed_data';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:rodi_vision/src/api/api_client.dart';
import 'package:rodi_vision/src/api/rodi_api.dart';
import 'package:rodi_vision/src/models/models.dart';
import 'package:rodi_vision/src/report/sharer.dart';
import 'package:rodi_vision/src/screens/report_screen.dart';

import 'fakes/fake_rodi_api.dart';
import 'fakes/report_fixtures.dart';

class FakeSharer implements Sharer {
  final List<String> shared = [];

  @override
  Future<void> sharePdf(String filePath, {String? subject}) async =>
      shared.add(filePath);
}

Future<String> _fakeStage(ReportPdf pdf) async => '/tmp/${pdf.filename}';

void main() {
  group('staged PDF folder', () {
    test(
      'staging twice leaves only the newest file; clear removes it',
      () async {
        final base = await Directory.systemTemp.createTemp('rodi_share_test');
        addTearDown(() => base.delete(recursive: true));
        final first = await stagePdfIn(
          base,
          const ReportPdf(filename: 'a.pdf', bytes: [1]),
        );
        final second = await stagePdfIn(
          base,
          const ReportPdf(filename: 'b.pdf', bytes: [2]),
        );
        expect(File(first).existsSync(), isFalse);
        expect(File(second).existsSync(), isTrue);
        final dir = Directory(
          '${base.path}${Platform.pathSeparator}$shareFolderName',
        );
        expect(dir.listSync(), hasLength(1));

        await clearStagedPdfsIn(base);
        expect(dir.existsSync(), isFalse);
        await clearStagedPdfsIn(base); // nothing to clear: no error
      },
    );
  });

  group('ReportView parsing', () {
    test('real backend JSON (es) maps every field', () {
      final r = reportFixture(ReportLang.es);
      expect(r.title, 'Informe de neumáticos');
      expect(r.isMock, isFalse);
      expect(r.mockBanner, isNull);
      expect(r.plate, '1234ABC');
      expect(r.axles, hasLength(2));
      final rear = r.axles.firstWhere((a) => a.axle == 'rear');
      expect(rear.state, ReportState.change);
      expect(rear.headline, 'Eje trasero: Cambiar');
      expect(rear.positions, [TyrePosition.rl, TyrePosition.rr]);
      expect(r.tyres, hasLength(4));
      expect(r.tyres.first.depthText, '4,8 mm');
      expect(r.tyreColumns, hasLength(6));
      expect(r.legend, isNotEmpty);
    });

    test('catalan fixture carries Catalan texts as-is', () {
      final r = reportFixture(ReportLang.ca);
      expect(r.lang, 'ca');
      expect(
        r.axles.map((a) => a.headline),
        contains('Eix posterior: Canviar'),
      );
    });

    test(
      'unknown state, wrong types, missing keys: no throw, no invention',
      () {
        final r = ReportView.fromJson({
          'axles': [
            {'axle': 'front', 'state': 'weird', 'sentences': 'nope'},
            'junk',
          ],
          'tyres': [
            {'position': 'FL', 'depth_text': 4.8, 'state': 7},
          ],
        });
        expect(r.axles, hasLength(1));
        expect(r.axles.single.state, ReportState.unknown);
        expect(r.axles.single.sentences, isEmpty);
        expect(r.tyres.single.depthText, isNull, reason: 'no number invented');
        expect(r.tyres.single.state, ReportState.unknown);
        expect(r.isMock, isTrue, reason: 'unknown realness is shown as mock');
      },
    );
  });

  group('HttpRodiApi report calls', () {
    HttpRodiApi api(MockClient m) =>
        HttpRodiApi('http://10.0.0.2:8000', httpClient: m);
    final pdfBytes = Uint8List.fromList(utf8.encode('%PDF-1.7 body'));

    test('getReport sends lang and parses', () async {
      late http.Request seen;
      final a = api(
        MockClient((r) async {
          seen = r;
          return http.Response(
            jsonEncode(reportJson(ReportLang.ca)),
            200,
            headers: {'content-type': 'application/json'},
          );
        }),
      );
      final r = await a.getReport('abc', ReportLang.ca);
      expect(seen.url.path, '/inspections/abc/report.json');
      expect(seen.url.queryParameters['lang'], 'ca');
      expect(r.lang, 'ca');
    });

    test('getReportPdf returns bytes and the server file name', () async {
      late http.Request seen;
      final a = api(
        MockClient((r) async {
          seen = r;
          return http.Response.bytes(
            pdfBytes,
            200,
            headers: {
              'content-disposition':
                  'attachment; filename="informe-abcd1234.pdf"',
            },
          );
        }),
      );
      final pdf = await a.getReportPdf('abcd1234-xyz', ReportLang.es);
      expect(seen.url.path, '/inspections/abcd1234-xyz/report.pdf');
      expect(seen.url.queryParameters['lang'], 'es');
      expect(pdf.filename, 'informe-abcd1234.pdf');
      expect(pdf.bytes, pdfBytes);
    });

    test('a non-PDF 200 answer is rejected', () async {
      final a = api(
        MockClient((r) async => http.Response('<html>proxy</html>', 200)),
      );
      expect(
        a.getReportPdf('abc', ReportLang.es),
        throwsA(
          isA<ApiException>().having((e) => e.code, 'code', 'bad_response'),
        ),
      );
    });

    test('404 becomes an ApiException with the status', () async {
      final a = api(MockClient((r) async => http.Response('{}', 404)));
      expect(
        a.getReport('nope', ReportLang.es),
        throwsA(isA<ApiException>().having((e) => e.statusCode, 's', 404)),
      );
    });

    test('hostile or missing Content-Disposition falls back to informe-id', () {
      expect(
        HttpRodiApi.safePdfFilename(
          'attachment; filename="../../etc/x"',
          'abcdef123456',
        ),
        'informe-abcdef12.pdf',
      );
      expect(HttpRodiApi.safePdfFilename(null, 'ab'), 'informe-ab.pdf');
    });
  });

  group('ReportScreen', () {
    late FakeRodiApi fake;
    late FakeSharer sharer;
    var newInspections = 0;

    setUp(() {
      fake = FakeRodiApi()
        ..reports[ReportLang.es] = reportFixture(ReportLang.es)
        ..reports[ReportLang.ca] = reportFixture(ReportLang.ca);
      sharer = FakeSharer();
      newInspections = 0;
    });

    Future<void> pump(WidgetTester t) async {
      await t.pumpWidget(
        MaterialApp(
          home: ReportScreen(
            api: fake,
            inspectionId: 'insp-1',
            sharer: sharer,
            stagePdf: _fakeStage,
            onNewInspection: () => newInspections++,
          ),
        ),
      );
      await t.pumpAndSettle();
    }

    testWidgets('shows axle texts, badges with word and tyre rows', (t) async {
      await pump(t);
      expect(find.text('Eje trasero: Cambiar'), findsOneWidget);
      expect(find.text('Eje delantero: Correcto'), findsOneWidget);
      expect(find.byKey(const Key('badge-change')), findsWidgets);
      expect(find.byIcon(Icons.warning_amber_rounded), findsWidgets);
      expect(find.byIcon(Icons.check_circle), findsWidgets);
      // The depth appears on the tyre map and in the tyre row.
      expect(find.text('4,8 mm', skipOffstage: false), findsNWidgets(2));
      expect(find.textContaining('Taller Demo'), findsOneWidget);
      expect(find.byKey(const Key('mockBanner')), findsNothing);
    });

    testWidgets('mock report shows the banner', (t) async {
      final json = reportJson(ReportLang.es)
        ..['is_mock'] = true
        ..['mock_banner'] = 'Datos de ejemplo';
      fake.reports[ReportLang.es] = ReportView.fromJson(json);
      await pump(t);
      expect(find.byKey(const Key('mockBanner')), findsOneWidget);
      expect(find.text('Datos de ejemplo'), findsOneWidget);
    });

    testWidgets('toggle to Català shows the server Catalan texts', (t) async {
      await pump(t);
      await t.tap(find.text('CA'));
      await t.pumpAndSettle();
      expect(fake.calls, contains('getReport ca'));
      expect(find.text('Eix posterior: Canviar'), findsOneWidget);
      expect(find.text('Eje trasero: Cambiar'), findsNothing);
    });

    testWidgets('Compartir PDF stages a .pdf file and calls the sharer', (
      t,
    ) async {
      await pump(t);
      await t.tap(find.byKey(const Key('sharePdf')));
      await t.pumpAndSettle();
      expect(fake.calls, contains('getReportPdf es'));
      expect(sharer.shared, hasLength(1));
      expect(sharer.shared.single, endsWith('.pdf'));
    });

    testWidgets('share failure shows a message and keeps the button usable', (
      t,
    ) async {
      await pump(t);
      fake.failNext([
        const ApiException('El servidor ha fallado.', statusCode: 500),
      ]);
      await t.tap(find.byKey(const Key('sharePdf')));
      await t.pumpAndSettle();
      expect(sharer.shared, isEmpty);
      expect(find.text('El servidor ha fallado.'), findsOneWidget);
      expect(
        t.widget<FilledButton>(find.byKey(const Key('sharePdf'))).onPressed,
        isNotNull,
      );
    });

    testWidgets('load error shows Reintentar and recovers', (t) async {
      fake.failNext([const ApiException('sin red', code: 'network')]);
      await pump(t);
      expect(find.byKey(const Key('reportError')), findsOneWidget);
      expect(find.text('Reintentar'), findsOneWidget);
      await t.tap(find.byKey(const Key('reportRetry')));
      await t.pumpAndSettle();
      expect(find.text('Eje trasero: Cambiar'), findsOneWidget);
    });

    testWidgets('404 shows the Spanish not-found text, not the server one', (
      t,
    ) async {
      fake.reports.clear();
      await pump(t);
      expect(
        find.textContaining('No se encontró la inspección'),
        findsOneWidget,
      );
    });

    testWidgets('Nueva inspección calls back', (t) async {
      await pump(t);
      // "Nueva inspección" sits at the end of the scroll.
      await t.ensureVisible(find.byKey(const Key('newInspection')));
      await t.pump();
      await t.tap(find.byKey(const Key('newInspection')));
      expect(newInspections, 1);
    });
  });
}
