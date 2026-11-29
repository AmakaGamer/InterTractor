import 'dart:typed_data';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:rodi_vision/src/api/api_client.dart';
import 'package:rodi_vision/src/models/models.dart';
import 'package:rodi_vision/src/report/sharer.dart';
import 'package:rodi_vision/src/screens/intake_screen.dart';
import 'package:rodi_vision/src/screens/report_screen.dart';

import 'fakes/fake_rodi_api.dart';
import 'fakes/intake_fixtures.dart';
import 'fakes/report_fixtures.dart';

class _FakeSharer implements Sharer {
  final List<String> shared = [];

  @override
  Future<void> sharePdf(String filePath, {String? subject}) async =>
      shared.add(filePath);
}

Future<String> _fakeStage(ReportPdf pdf) async => '/tmp/${pdf.filename}';

IntakeView _withState(String state) {
  final json = intakeJson();
  (json['conformity'] as Map<String, dynamic>)['state'] = state;
  return IntakeView.fromJson(json);
}

IntakeView _withJson(void Function(Map<String, dynamic>) edit) {
  final json = intakeJson();
  edit(json);
  return IntakeView.fromJson(json);
}

IntakeView _noPendingTick() {
  final json = intakeJson();
  (json['conformity'] as Map<String, dynamic>)['needs_pending_tick'] = false;
  return IntakeView.fromJson(json);
}

Future<void> _drawAndSign(WidgetTester t, FakeRodiApi fake) async {
  await t.tap(find.byKey(const Key('tickAccepted')));
  final pending = find.byKey(const Key('tickPending'));
  if (pending.evaluate().isNotEmpty) await t.tap(pending);
  await t.pump();
  await t.tap(find.byKey(const Key('signButton')));
  await t.pumpAndSettle();
  final g = await t.startGesture(
    t.getCenter(find.byKey(const Key('signaturePad'))),
  );
  for (var i = 0; i < 10; i++) {
    await g.moveBy(const Offset(12, 6));
  }
  await g.up();
  await t.pump();
  await t.runAsync(() async {
    await t.tap(find.byKey(const Key('signAccept')));
    await Future<void>.delayed(const Duration(milliseconds: 500));
  });
  await t.pumpAndSettle();
}

void main() {
  late FakeRodiApi fake;
  late _FakeSharer sharer;
  var backToReport = 0;
  String? remembered;

  setUp(() {
    fake = FakeRodiApi()..intake = intakeFixture();
    sharer = _FakeSharer();
    backToReport = 0;
    remembered = null;
  });

  Future<void> pump(WidgetTester t) async {
    t.view.physicalSize = const Size(800, 2400);
    t.view.devicePixelRatio = 1;
    addTearDown(t.view.reset);
    await t.pumpWidget(
      MaterialApp(
        home: IntakeScreen(
          api: fake,
          inspectionId: 'insp-1',
          sharer: sharer,
          stagePdf: _fakeStage,
          onBackToReport: () => backToReport++,
          onReceptionistChanged: (n) => remembered = n,
        ),
      ),
    );
    await t.pumpAndSettle();
  }

  bool signEnabled(WidgetTester t) =>
      t.widget<FilledButton>(find.byKey(const Key('signButton'))).onPressed !=
      null;

  testWidgets('renders counts, rows with pin, zone, badge word and icon', (
    t,
  ) async {
    fake.intake = _withJson((j) => j['discarded_count'] = 1);
    await pump(t);
    expect(
      find.text('2 desperfectos: 1 confirmado · 1 pendiente · 1 descartado'),
      findsOneWidget,
    );
    expect(find.byKey(const Key('pin-1')), findsOneWidget);
    expect(find.byKey(const Key('pin-3')), findsOneWidget);
    expect(find.text('Puerta trasera derecha'), findsOneWidget);
    expect(find.text('Paragolpes delantero'), findsOneWidget);
    expect(
      find.descendant(
        of: find.byKey(const Key('badge-1')),
        matching: find.text('Confirmado'),
      ),
      findsOneWidget,
    );
    expect(
      find.descendant(
        of: find.byKey(const Key('badge-3')),
        matching: find.text('Pendiente de verificar'),
      ),
      findsOneWidget,
    );
    expect(find.byIcon(Icons.check_circle), findsOneWidget);
    expect(find.byIcon(Icons.help_outline), findsOneWidget);
    expect(
      find.text('1 detección descartada por recepción (nº 2).'),
      findsOneWidget,
    );
    expect(find.text('Pendiente de firma'), findsOneWidget);
  });

  testWidgets('thumbnail requested through the artifact route; placeholders', (
    t,
  ) async {
    fake.artifact = Uint8List(0);
    await pump(t);
    expect(fake.calls, contains('getArtifact crops/c1.jpg'));
    // Row 3 has no image ref and row 1 got empty bytes: both show the honest placeholder.
    expect(find.byKey(const Key('thumbPlaceholder')), findsNWidgets(2));
    expect(find.text('Imagen no disponible'), findsNWidgets(2));
  });

  testWidgets('Firmar stays disabled until the required ticks are given', (
    t,
  ) async {
    await pump(t);
    expect(signEnabled(t), isFalse);
    expect(find.byKey(const Key('tickHint')), findsOneWidget);
    await t.tap(find.byKey(const Key('tickAccepted')));
    await t.pump();
    expect(signEnabled(t), isFalse, reason: 'pending tick is also required');
    await t.tap(find.byKey(const Key('tickPending')));
    await t.pump();
    expect(signEnabled(t), isTrue);
    expect(find.byKey(const Key('tickHint')), findsNothing);
  });

  testWidgets('pending tick only appears when the sheet needs it', (t) async {
    fake.intake = _noPendingTick();
    await pump(t);
    expect(find.byKey(const Key('tickPending')), findsNothing);
    await t.tap(find.byKey(const Key('tickAccepted')));
    await t.pump();
    expect(signEnabled(t), isTrue);
  });

  testWidgets('sign uploads the PNG with ticks and names, then shows signed', (
    t,
  ) async {
    await pump(t);
    await t.tap(find.byKey(const Key('tickAccepted')));
    await t.tap(find.byKey(const Key('tickPending')));
    await t.enterText(
      find.byKey(const Key('fieldCustomer')),
      ' Cliente Prueba ',
    );
    await t.enterText(find.byKey(const Key('fieldReceptionist')), 'Marta');
    await t.enterText(
      find.byKey(const Key('fieldObservations')),
      'Sin rayones',
    );
    await t.pump();
    await t.tap(find.byKey(const Key('signButton')));
    await t.pumpAndSettle();
    expect(remembered, 'Marta');

    // Accept is disabled until there is enough ink.
    expect(
      t.widget<FilledButton>(find.byKey(const Key('signAccept'))).onPressed,
      isNull,
    );
    final g = await t.startGesture(
      t.getCenter(find.byKey(const Key('signaturePad'))),
    );
    for (var i = 0; i < 10; i++) {
      await g.moveBy(const Offset(12, 6));
    }
    await g.up();
    await t.pump();
    expect(
      t.widget<FilledButton>(find.byKey(const Key('signAccept'))).onPressed,
      isNotNull,
    );

    fake.intake = intakeFixture(signed: true);
    await t.runAsync(() async {
      await t.tap(find.byKey(const Key('signAccept')));
      await Future<void>.delayed(const Duration(milliseconds: 500));
    });
    await t.pumpAndSettle();

    expect(fake.calls, contains('putConformity'));
    final png = fake.lastSignaturePng!;
    expect(png.sublist(0, 4), [0x89, 0x50, 0x4E, 0x47]);
    expect(fake.conformity.customerName, 'Cliente Prueba');
    expect(fake.conformity.receptionistName, 'Marta');
    expect(fake.conformity.observations, 'Sin rayones');
    expect(fake.conformity.acceptedPending, isTrue);
    // Back on the sheet, refreshed: signed state, share and back buttons, no sign button.
    expect(find.byKey(const Key('signButton')), findsNothing);
    expect(find.byKey(const Key('shareIntake')), findsOneWidget);
    expect(find.textContaining('Firmada el'), findsOneWidget);
  });

  testWidgets('422 signature_empty is shown in Spanish and the pad stays', (
    t,
  ) async {
    await pump(t);
    await t.tap(find.byKey(const Key('tickAccepted')));
    await t.tap(find.byKey(const Key('tickPending')));
    await t.pump();
    await t.tap(find.byKey(const Key('signButton')));
    await t.pumpAndSettle();
    final g = await t.startGesture(
      t.getCenter(find.byKey(const Key('signaturePad'))),
    );
    for (var i = 0; i < 10; i++) {
      await g.moveBy(const Offset(12, 6));
    }
    await g.up();
    await t.pump();
    fake.failNext([
      const ApiException('x', code: 'signature_empty', statusCode: 422),
    ]);
    await t.runAsync(() async {
      await t.tap(find.byKey(const Key('signAccept')));
      await Future<void>.delayed(const Duration(milliseconds: 500));
    });
    await t.pumpAndSettle();
    expect(find.byKey(const Key('signError')), findsOneWidget);
    expect(
      find.text('La firma está vacía. Firme con el dedo en el recuadro.'),
      findsOneWidget,
    );
    expect(find.byKey(const Key('signAccept')), findsOneWidget);
    expect(fake.lastSignaturePng, isNull);
  });

  testWidgets('stale signature asks to sign again and needs the ticks anew', (
    t,
  ) async {
    fake.intake = _withState('stale');
    await pump(t);
    expect(
      find.text('La lista cambió: hay que volver a firmar'),
      findsOneWidget,
    );
    expect(find.byKey(const Key('signButton')), findsOneWidget);
    expect(find.byKey(const Key('shareIntake')), findsNothing);
    expect(signEnabled(t), isFalse);
  });

  testWidgets('share downloads the PDF and hands a .pdf to the sharer', (
    t,
  ) async {
    fake.intake = intakeFixture(signed: true);
    await pump(t);
    await t.tap(find.byKey(const Key('shareIntake')));
    await t.pumpAndSettle();
    expect(fake.calls, contains('getIntakePdf'));
    expect(sharer.shared.single, endsWith('.pdf'));
    await t.tap(find.byKey(const Key('backToReport')));
    expect(backToReport, 1);
  });

  testWidgets('share failure shows a message and keeps the button usable', (
    t,
  ) async {
    fake.intake = intakeFixture(signed: true);
    await pump(t);
    fake.failNext([
      const ApiException('El servidor ha fallado.', statusCode: 500),
    ]);
    await t.tap(find.byKey(const Key('shareIntake')));
    await t.pumpAndSettle();
    expect(sharer.shared, isEmpty);
    expect(find.text('El servidor ha fallado.'), findsOneWidget);
    expect(
      t.widget<FilledButton>(find.byKey(const Key('shareIntake'))).onPressed,
      isNotNull,
    );
  });

  testWidgets('409 no_walkaround: clear message and Reintentar recovers', (
    t,
  ) async {
    fake.intake = null;
    await pump(t);
    expect(find.text('El vídeo aún se está procesando.'), findsOneWidget);
    expect(find.byKey(const Key('signButton')), findsNothing);
    fake.intake = intakeFixture();
    await t.tap(find.byKey(const Key('intakeRetry')));
    await t.pumpAndSettle();
    expect(find.byKey(const Key('intakeRow-1')), findsOneWidget);
  });

  testWidgets('409 walkaround_unusable explains the failed analysis', (
    t,
  ) async {
    fake.failNext([
      const ApiException('x', code: 'walkaround_unusable', statusCode: 409),
    ]);
    await pump(t);
    expect(find.textContaining('No se pudo analizar el vídeo'), findsOneWidget);
    expect(find.byKey(const Key('intakeRetry')), findsOneWidget);
  });

  testWidgets('ReportScreen shows the intake card only when wired; tap opens', (
    t,
  ) async {
    fake.reports[ReportLang.es] = reportFixture(ReportLang.es);
    var opened = 0;
    Future<void> pumpReport(VoidCallback? onOpen) async {
      t.view.physicalSize = const Size(800, 2400);
      t.view.devicePixelRatio = 1;
      addTearDown(t.view.reset);
      await t.pumpWidget(
        MaterialApp(
          home: ReportScreen(
            api: fake,
            inspectionId: 'insp-1',
            stagePdf: _fakeStage,
            sharer: sharer,
            onNewInspection: () {},
            onOpenIntake: onOpen,
          ),
        ),
      );
      await t.pumpAndSettle();
    }

    await pumpReport(null);
    expect(find.byKey(const Key('intakeCard')), findsNothing);
    await pumpReport(() => opened++);
    expect(find.text('Hoja de recepción y firma'), findsOneWidget);
    await t.ensureVisible(find.byKey(const Key('intakeCard')));
    await t.pump();
    await t.tap(find.byKey(const Key('intakeCard')));
    expect(opened, 1);
  });

  testWidgets('sign sends the fingerprint of the displayed sheet', (t) async {
    fake.intake = _withJson((j) => j['sheet_fingerprint'] = 'fp-shown');
    await pump(t);
    await _drawAndSign(t, fake);
    expect(fake.lastSheetFingerprint, 'fp-shown');
  });

  testWidgets('409 sheet_changed: message, reload, ticks reset, not signed', (
    t,
  ) async {
    fake.intake = _withJson((j) => j['sheet_fingerprint'] = 'old');
    fake.putConformityFailure = const ApiException(
      'x',
      code: 'sheet_changed',
      statusCode: 409,
    );
    await pump(t);
    final loadsBefore = fake.calls.where((c) => c == 'getIntake').length;
    fake.intake = _withJson((j) => j['sheet_fingerprint'] = 'new');
    await _drawAndSign(t, fake);

    expect(
      find.text(
        'La lista de desperfectos ha cambiado. Revísela con el cliente y vuelva a firmar.',
      ),
      findsOneWidget,
    );
    expect(fake.calls.where((c) => c == 'getIntake').length, loadsBefore + 1);
    expect(find.byKey(const Key('signaturePad')), findsNothing);
    expect(fake.conformity.signed, isFalse);
    expect(find.byKey(const Key('shareIntake')), findsNothing);
    expect(
      t.widget<CheckboxListTile>(find.byKey(const Key('tickAccepted'))).value,
      isFalse,
    );
    expect(signEnabled(t), isFalse);
    // Signing again sends the new fingerprint and succeeds (snackbar dismissed first).
    await t.pump(const Duration(seconds: 6));
    await t.pumpAndSettle();
    await _drawAndSign(t, fake);
    expect(fake.lastSheetFingerprint, 'new');
  });

  testWidgets('no "Sin desperfectos" when the summary is inconclusive', (
    t,
  ) async {
    fake.intake = _withJson((j) {
      j['rows'] = <dynamic>[];
      j['pins'] = <dynamic>[];
      j['unseen_line'] = 'No se vio: capó.';
    });
    await pump(t);
    expect(find.byKey(const Key('intakeNoDamages')), findsNothing);
    expect(find.text('Sin desperfectos registrados.'), findsNothing);
    expect(find.text('No se vio: capó.'), findsOneWidget);
  });
}
