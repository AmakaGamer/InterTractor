import 'dart:convert';
import 'dart:typed_data';
import 'dart:ui' as ui;

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:rodi_vision/src/api/api_client.dart';
import 'package:rodi_vision/src/api/rodi_api.dart';
import 'package:rodi_vision/src/models/models.dart';
import 'package:rodi_vision/src/widgets/signature_pad.dart';

import 'fakes/intake_fixtures.dart';

final _pngMagic = [0x89, 0x50, 0x4E, 0x47, 0x0D, 0x0A, 0x1A, 0x0A];

void main() {
  group('IntakeView parsing (real backend JSON)', () {
    test('rows exclude the rejected damage and keep stable numbers', () {
      final v = intakeFixture();
      expect(v.title, 'Hoja de recepción del vehículo');
      expect(v.plate, '1234ABC');
      expect(v.isMock, isFalse);
      expect(v.rows.map((r) => r.number), [1, 3]);
      expect(v.rows[0].status, IntakeRowStatus.confirmed);
      expect(v.rows[1].status, IntakeRowStatus.pending);
      expect(v.pendingCount, 1);
      expect(v.rows[1].pendingExplain, isNotNull);
      expect(v.discardedLine, isNotNull);
      expect(v.summary, contains('2 desperfectos'));
    });

    test('discarded_count is parsed tolerantly; missing or bad means 0', () {
      final j = intakeJson();
      j['discarded_count'] = 3;
      expect(IntakeView.fromJson(j).discardedCount, 3);
      j['discarded_count'] = '2';
      expect(IntakeView.fromJson(j).discardedCount, 2);
      j['discarded_count'] = 'x';
      expect(IntakeView.fromJson(j).discardedCount, 0);
      j.remove('discarded_count');
      expect(IntakeView.fromJson(j).discardedCount, 0);
    });

    test('evidence refs, bbox, pins and blank header fields', () {
      final v = intakeFixture();
      expect(v.rows[0].overviewRef, 'frames/f1.jpg');
      expect(v.rows[0].cropRef, 'crops/c1.jpg');
      expect(v.rows[0].bbox?.w, 0.3);
      expect(v.rows[1].bbox, isNull, reason: 'no bbox is not invented');
      expect(v.pins.map((p) => p.number), [1, 3]);
      expect(v.fields.where((f) => f.value == null), isNotEmpty);
      expect(v.fields.first.label, 'Matrícula');
    });

    test('unsigned and signed conformity blocks', () {
      final unsigned = intakeFixture().conformity;
      expect(unsigned.state, SignatureState.unsigned);
      expect(unsigned.needsPendingTick, isTrue);
      expect(unsigned.stateText, isNotNull);
      final signed = intakeFixture(signed: true).conformity;
      expect(signed.state, SignatureState.signed);
      expect(signed.customerName, 'Cliente Prueba');
      expect(signed.acceptedPending, isTrue);
      expect(signed.signedAtText, isNotNull);
    });

    test('garbage input: no throw, honest defaults, no invented values', () {
      final v = IntakeView.fromJson({
        'rows': [
          {
            'number': 'x',
            'status': 'weird',
            'bbox': {'x': 1},
          },
          7,
        ],
        'pins': 'nope',
        'conformity': 5,
      });
      expect(v.rows, hasLength(1));
      expect(v.rows.single.status, IntakeRowStatus.unknown);
      expect(v.rows.single.bbox, isNull);
      expect(v.pins, isEmpty);
      expect(v.isMock, isTrue);
      expect(v.conformity.state, SignatureState.unknown);
    });

    test('ConformityState parses and flags a stale signature as invalid', () {
      final c = ConformityState.fromJson({
        'signed': true,
        'valid': false,
        'needs_pending_tick': true,
        'accepted_pending': true,
      });
      expect(c.signed, isTrue);
      expect(c.isValidSignature, isFalse);
      expect(c.signedAtText, isNull);
      expect(c.acceptedPending, isTrue);
      expect(ConformityState.fromJson(const {}).signed, isFalse);
    });
  });

  group('HttpRodiApi intake calls', () {
    HttpRodiApi api(MockClient m) =>
        HttpRodiApi('http://10.0.0.2:8000', httpClient: m);
    final pdfBytes = Uint8List.fromList(utf8.encode('%PDF-1.7 body'));

    test('getIntake hits intake.json and parses', () async {
      late http.Request seen;
      final a = api(
        MockClient((r) async {
          seen = r;
          return http.Response.bytes(
            utf8.encode(jsonEncode(intakeJson())),
            200,
          );
        }),
      );
      final v = await a.getIntake('abc');
      expect(seen.url.path, '/inspections/abc/intake.json');
      expect(v.rows, hasLength(2));
    });

    test('getIntake 409 keeps the server code', () async {
      final a = api(
        MockClient(
          (r) async => http.Response(
            jsonEncode({'code': 'no_walkaround', 'message': 'x'}),
            409,
          ),
        ),
      );
      expect(
        a.getIntake('abc'),
        throwsA(
          isA<ApiException>()
              .having((e) => e.code, 'code', 'no_walkaround')
              .having((e) => e.retryable, 'retryable', isFalse),
        ),
      );
    });

    test('getIntakePdf returns bytes and a safe hoja file name', () async {
      final a = api(
        MockClient(
          (r) async => http.Response.bytes(
            pdfBytes,
            200,
            headers: {
              'content-disposition':
                  'attachment; filename="hoja-recepcion-abcd1234.pdf"',
            },
          ),
        ),
      );
      final pdf = await a.getIntakePdf('abcd1234-xyz');
      expect(pdf.filename, 'hoja-recepcion-abcd1234.pdf');
      expect(pdf.bytes, pdfBytes);
    });

    test(
      'getIntakePdf: hostile name falls back; non-PDF is rejected',
      () async {
        final hostile = api(
          MockClient(
            (r) async => http.Response.bytes(
              pdfBytes,
              200,
              headers: {'content-disposition': 'attachment; filename="../x"'},
            ),
          ),
        );
        expect(
          (await hostile.getIntakePdf('abcdef123456')).filename,
          'hoja-recepcion-abcdef12.pdf',
        );
        final html = api(MockClient((r) async => http.Response('<html>', 200)));
        expect(
          html.getIntakePdf('abc'),
          throwsA(
            isA<ApiException>().having((e) => e.code, 'code', 'bad_response'),
          ),
        );
      },
    );

    test('getConformity parses the state', () async {
      late http.Request seen;
      final a = api(
        MockClient((r) async {
          seen = r;
          return http.Response(
            jsonEncode({'signed': true, 'valid': true, 'customer_name': 'A'}),
            200,
          );
        }),
      );
      final c = await a.getConformity('abc');
      expect(seen.method, 'GET');
      expect(seen.url.path, '/inspections/abc/conformity');
      expect(c.isValidSignature, isTrue);
    });

    test('putConformity sends a multipart PUT with PNG and fields', () async {
      late http.BaseRequest seen;
      late String body;
      final a = api(
        MockClient((r) async {
          seen = r;
          body = latin1.decode(r.bodyBytes);
          return http.Response(
            jsonEncode({'signed': true, 'valid': true}),
            200,
          );
        }),
      );
      final png = Uint8List.fromList([..._pngMagic, 1, 2, 3]);
      final c = await a.putConformity(
        'abc',
        signaturePng: png,
        accepted: true,
        sheetFingerprint: 'fp-1',
        acceptedPending: false,
        customerName: ' Ana ',
        observations: '   ',
      );
      expect(seen.method, 'PUT');
      expect(seen.url.path, '/inspections/abc/conformity');
      expect(seen.headers['content-type'], startsWith('multipart/form-data'));
      expect(body, contains('name="signature"'));
      expect(body, contains('filename="signature.png"'));
      expect(body, contains('name="accepted"\r\n\r\ntrue'));
      expect(body, contains('name="accepted_pending"\r\n\r\nfalse'));
      expect(body, contains('name="customer_name"\r\n\r\nAna'));
      expect(body, isNot(contains('observations')), reason: 'blank dropped');
      expect(body, isNot(contains('receptionist_name')));
      expect(c.signed, isTrue);
    });

    test('putConformity omits accepted_pending when not applicable', () async {
      late String body;
      final a = api(
        MockClient((r) async {
          body = latin1.decode(r.bodyBytes);
          return http.Response('{}', 200);
        }),
      );
      await a.putConformity(
        'abc',
        signaturePng: Uint8List.fromList(_pngMagic),
        accepted: true,
        sheetFingerprint: 'fp',
      );
      expect(body, isNot(contains('accepted_pending')));
    });

    test(
      'putConformity 422 and 413 are not retryable and keep the code',
      () async {
        for (final (status, code) in [
          (422, 'signature_empty'),
          (413, 'too_large'),
        ]) {
          final a = api(
            MockClient(
              (r) async => http.Response(
                jsonEncode({'code': code, 'message': 'm'}),
                status,
              ),
            ),
          );
          await expectLater(
            a.putConformity(
              'abc',
              signaturePng: Uint8List.fromList(_pngMagic),
              accepted: true,
              sheetFingerprint: 'fp',
            ),
            throwsA(
              isA<ApiException>()
                  .having((e) => e.code, 'code', code)
                  .having((e) => e.retryable, 'retryable', isFalse),
            ),
          );
        }
      },
    );

    test('putConformity network failure is retryable', () async {
      final a = api(MockClient((r) async => throw http.ClientException('x')));
      expect(
        a.putConformity(
          'abc',
          signaturePng: Uint8List.fromList(_pngMagic),
          accepted: true,
          sheetFingerprint: 'fp',
        ),
        throwsA(isA<ApiException>().having((e) => e.retryable, 'r', isTrue)),
      );
    });

    test('deleteConformity sends DELETE and returns the cleared state', () async {
      late http.Request seen;
      final a = api(
        MockClient((r) async {
          seen = r;
          return http.Response(jsonEncode({'signed': false, 'valid': false}), 200);
        }),
      );
      final cleared = await a.deleteConformity('abc');
      expect(cleared.signed, isFalse);
      expect(seen.method, 'DELETE');
      expect(seen.url.path, '/inspections/abc/conformity');
    });

    test('getArtifact encodes segments and returns JPEG bytes', () async {
      late http.Request seen;
      final jpeg = Uint8List.fromList([0xFF, 0xD8, 0xFF, 0xE0, 0, 1]);
      final a = api(
        MockClient((r) async {
          seen = r;
          return http.Response.bytes(jpeg, 200);
        }),
      );
      final bytes = await a.getArtifact('abc', 'l5/frames/a b.jpg');
      expect(seen.url.path, '/inspections/abc/artifacts/l5/frames/a%20b.jpg');
      expect(bytes, jpeg);
    });

    test('getArtifact rejects a non-JPEG 200 answer and a 404', () async {
      final html = api(MockClient((r) async => http.Response('<html>', 200)));
      expect(
        html.getArtifact('abc', 'l5/x.jpg'),
        throwsA(
          isA<ApiException>().having((e) => e.code, 'code', 'bad_response'),
        ),
      );
      final missing = api(MockClient((r) async => http.Response('{}', 404)));
      expect(
        missing.getArtifact('abc', 'l5/x.jpg'),
        throwsA(isA<ApiException>().having((e) => e.statusCode, 's', 404)),
      );
    });
  });

  group('SignaturePad', () {
    Future<SignatureController> pumpPad(WidgetTester tester) async {
      final controller = SignatureController();
      addTearDown(controller.dispose);
      await tester.pumpWidget(
        MaterialApp(
          home: Scaffold(
            body: Center(
              child: SizedBox(
                width: 400,
                child: SignaturePad(controller: controller, height: 200),
              ),
            ),
          ),
        ),
      );
      return controller;
    }

    Future<void> scribble(WidgetTester tester) async {
      final g = await tester.startGesture(
        tester.getTopLeft(find.byType(SignaturePad)) + const Offset(30, 100),
      );
      for (var i = 1; i <= 8; i++) {
        await g.moveBy(Offset(20, i.isEven ? 12 : -12));
      }
      await g.up();
      await tester.pump();
    }

    testWidgets('a fresh pad is empty and exports nothing', (tester) async {
      final c = await pumpPad(tester);
      expect(c.isEmpty, isTrue);
      expect(c.hasEnoughInk, isFalse);
      expect(await tester.runAsync(c.toPng), isNull);
    });

    testWidgets('drawing records strokes; export is a non-empty PNG', (
      tester,
    ) async {
      final c = await pumpPad(tester);
      await scribble(tester);
      expect(c.isEmpty, isFalse);
      expect(c.hasEnoughInk, isTrue);
      expect(c.strokes, hasLength(1));
      final png = await tester.runAsync(c.toPng);
      expect(png, isNotNull);
      expect(png!.sublist(0, 8), _pngMagic);
      expect(png.length, greaterThan(100));
      final codec = await tester.runAsync(() => ui.instantiateImageCodec(png));
      final frame = await tester.runAsync(() => codec!.getNextFrame());
      // 2x of the drawing area (400 px minus the 1.5 px borders), under the 1200 cap
      expect(frame!.image.width, 794);
      expect(frame.image.height, 394);
      frame.image.dispose();
    });

    testWidgets('clear empties the pad again', (tester) async {
      final c = await pumpPad(tester);
      await scribble(tester);
      c.clear();
      await tester.pump();
      expect(c.isEmpty, isTrue);
      expect(await tester.runAsync(c.toPng), isNull);
    });

    testWidgets('a single tap is not enough ink to accept', (tester) async {
      final c = await pumpPad(tester);
      await tester.tapAt(
        tester.getTopLeft(find.byType(SignaturePad)) + const Offset(50, 50),
      );
      await tester.pump();
      expect(c.isEmpty, isFalse);
      expect(c.hasEnoughInk, isFalse);
    });

    testWidgets('export is capped to 1200x600 on a huge pad', (tester) async {
      final c = SignatureController()
        ..attachSize(const Size(1000, 800))
        ..startStroke(const Offset(10, 10))
        ..extendStroke(const Offset(900, 700));
      addTearDown(c.dispose);
      final png = await tester.runAsync(c.toPng);
      final codec = await tester.runAsync(() => ui.instantiateImageCodec(png!));
      final frame = await tester.runAsync(() => codec!.getNextFrame());
      expect(frame!.image.width, lessThanOrEqualTo(1200));
      expect(frame.image.height, lessThanOrEqualTo(600));
      frame.image.dispose();
    });
  });
}
