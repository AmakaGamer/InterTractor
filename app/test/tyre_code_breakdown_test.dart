import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:rodi_vision/src/l10n/strings.dart';
import 'package:rodi_vision/src/models/models.dart';
import 'package:rodi_vision/src/widgets/tyre_card.dart';
import 'package:rodi_vision/src/widgets/tyre_code_breakdown.dart';

/// The example from RODI's slide: 205/55 R16 91V, DOT week 34 of 2023.
Map<String, dynamic> _slideJson({Map<String, Object?> fc = const {}}) => {
  'status': 'ok',
  'needs_verification': false,
  'confidence': 0.9,
  'flags': <Object>[],
  'origin': 'auto',
  'field_confidence': fc,
  'spec': {
    'raw': '205/55R16 91V | DOT 4B2X 3423',
    'normalized': '205/55 R16 91V',
    'width_mm': 205,
    'aspect_ratio': 55,
    'construction': 'R',
    'rim_in': 16.0,
    'load_index': 91,
    'load_kg': 615,
    'speed_symbol': 'V',
    'speed_kmh': 240,
    'dot': {
      'raw': 'DOT 4B2X 3423',
      'week': 34,
      'year': 2023,
      'age_years': 3.27,
    },
  },
};

/// A spare whose size text was read but not decoded; only the DOT came through (seen on a real photo).
Map<String, dynamic> _dotOnlyJson() => {
  'status': 'low_confidence',
  'needs_verification': true,
  'confidence': 0.18,
  'flags': <Object>[],
  'origin': 'auto',
  'spec': {
    'raw': 'T125/70D17 98M | DOT 17TX8 KA1P2822 | TUBELESS',
    'dot': {
      'raw': 'DOT 17TX8 KA1P2822',
      'week': 28,
      'year': 2022,
      'age_years': 4.4,
    },
  },
};

Widget _wrap(Widget w) => MaterialApp(
  home: Scaffold(body: SingleChildScrollView(child: w)),
);

TyreInspection _tyre(Map<String, dynamic> sidewall) => TyreInspection(
  position: TyrePosition.fl,
  sidewall: TyreCodeResult.fromJson(sidewall),
);

CodeField _field(List<CodeField> fs, String id) =>
    fs.firstWhere((f) => f.id == id);

void main() {
  group('TyreSpec / TyreCodeResult JSON', () {
    test('parses the breakdown fields and field confidence', () {
      final r = TyreCodeResult.fromJson(
        _slideJson(fc: {'load_index': 0.4, 'bogus': 'x'}),
      );
      final s = r.spec!;
      expect(s.construction, 'R');
      expect(s.rimIn, 16.0);
      expect(s.loadKg, 615);
      expect(s.speedKmh, 240);
      expect(r.fieldConfidence, {'load_index': 0.4});
    });

    test('keeps a half-inch rim instead of dropping it', () {
      final s = TyreSpec.fromJson({'raw': '', 'rim_in': 16.5});
      expect(s.rimIn, 16.5);
    });
  });

  group('describeTyreCode', () {
    test('slide example gives the seven fields with plain meanings', () {
      final fs = describeTyreCode(TyreCodeResult.fromJson(_slideJson()).spec!);
      expect(fs.map((f) => f.value), [
        '205',
        '55',
        'R',
        '16',
        '91',
        'V',
        '3423',
      ]);
      expect(_field(fs, 'profile').meaning, Strings.profileMeaning(55));
      expect(_field(fs, 'construction').meaning, Strings.constructionRadial);
      expect(_field(fs, 'load').meaning, '615 kg por neumático');
      expect(_field(fs, 'speed').meaning, '240 km/h');
      expect(_field(fs, 'dot').meaning, 'semana 34 de 2023: 3 años');
      expect(fs.any((f) => f.check), isFalse);
    });

    test('a field the server did not decode stays unread (never invented)', () {
      final fs = describeTyreCode(
        const TyreSpec(raw: '205/55R16', widthMm: 205, aspectRatio: 55),
      );
      expect(_field(fs, 'load').read, isFalse);
      expect(_field(fs, 'load').meaning, isNull);
      expect(_field(fs, 'dot').read, isFalse);
    });

    test('low field confidence marks only that field', () {
      final r = TyreCodeResult.fromJson(
        _slideJson(fc: {'load_index': 0.4, 'width_mm': 0.9, 'dot.week': 0.5}),
      );
      final fs = describeTyreCode(r.spec!, fieldConfidence: r.fieldConfidence);
      expect(_field(fs, 'load').check, isTrue);
      expect(_field(fs, 'dot').check, isTrue);
      expect(_field(fs, 'width').check, isFalse);
    });

    test('a 16.5 inch rim keeps its decimal', () {
      final fs = describeTyreCode(const TyreSpec(raw: '', rimIn: 16.5));
      expect(_field(fs, 'rim').value, '16.5');
    });
  });

  group('TyreCard sidewall', () {
    testWidgets('full read shows the code, the breakdown and Editar', (
      t,
    ) async {
      var taps = 0;
      await t.pumpWidget(
        _wrap(
          TyreCard(
            tyre: _tyre(_slideJson()),
            initiallyExpanded: true,
            onEnterTyreCode: () => taps++,
          ),
        ),
      );
      expect(find.byKey(const Key('tyreCodeText')), findsOneWidget);
      expect(find.byKey(const Key('tyreCodeBreakdown')), findsOneWidget);
      expect(find.byKey(const Key('rawSidewallText')), findsNothing);
      expect(find.text('3423'), findsOneWidget);
      expect(find.text(Strings.fieldCheck), findsNothing);
      await t.tap(find.byKey(const Key('editTyreCode')));
      expect(taps, 1);
    });

    testWidgets('DOT only: size not read, DOT kept, raw hint, manual entry', (
      t,
    ) async {
      var taps = 0;
      await t.pumpWidget(
        _wrap(
          TyreCard(
            tyre: _tyre(_dotOnlyJson()),
            initiallyExpanded: true,
            onEnterTyreCode: () => taps++,
          ),
        ),
      );
      expect(find.byKey(const Key('tyreCodeText')), findsNothing);
      expect(find.byKey(const Key('sizeNotRead')), findsOneWidget);
      expect(find.text('2822'), findsOneWidget);
      expect(find.byKey(const Key('rawSidewallText')), findsOneWidget);
      expect(
        find.textContaining(Strings.fieldNotRead, findRichText: true),
        findsNWidgets(6),
      );
      await t.tap(find.byKey(const Key('enterTyreCode')));
      expect(taps, 1);
    });

    testWidgets('low-confidence field shows Comprobar', (t) async {
      await t.pumpWidget(
        _wrap(
          TyreCard(
            tyre: _tyre(_slideJson(fc: {'load_index': 0.3})),
            initiallyExpanded: true,
          ),
        ),
      );
      expect(find.text(Strings.fieldCheck), findsOneWidget);
    });

    testWidgets('fits a phone width without overflow', (t) async {
      t.view.physicalSize = const Size(360 * 3, 800 * 3);
      t.view.devicePixelRatio = 3;
      addTearDown(t.view.reset);
      await t.pumpWidget(
        _wrap(
          TyreCard(
            tyre: _tyre(_slideJson(fc: {'load_index': 0.3})),
            initiallyExpanded: true,
          ),
        ),
      );
      expect(t.takeException(), isNull);
    });
  });
}
