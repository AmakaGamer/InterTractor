import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:rodi_vision/src/l10n/strings.dart';
import 'package:rodi_vision/src/models/models.dart';
import 'package:rodi_vision/src/screens/diff_screen.dart';
import 'package:rodi_vision/src/screens/report_screen.dart';
import 'package:rodi_vision/src/screens/signature_screen.dart';
import 'package:rodi_vision/src/theme/rodi_theme.dart';
import 'package:rodi_vision/src/widgets/damage_plan.dart';
import 'package:rodi_vision/src/widgets/report_status.dart';
import 'package:rodi_vision/src/widgets/report_tyre_map.dart';
import 'package:rodi_vision/src/widgets/report_tyre_tile.dart';
import 'package:rodi_vision/src/widgets/tread_profile.dart';

import 'fakes/fake_rodi_api.dart';
import 'fakes/intake_fixtures.dart';
import 'fakes/report_fixtures.dart';

Widget _phone(Widget child, {double width = 360, bool reduceMotion = false}) =>
    MaterialApp(
      theme: rodiLightTheme,
      home: MediaQuery(
        data: MediaQueryData(
          size: Size(width, 800),
          disableAnimations: reduceMotion,
        ),
        child: Scaffold(body: SingleChildScrollView(child: child)),
      ),
    );

Future<void> _phoneSurface(WidgetTester t, {double width = 360}) async {
  t.view.physicalSize = Size(width, 1600);
  t.view.devicePixelRatio = 1;
  addTearDown(t.view.reset);
}

ReportTyreRow _row(
  TyrePosition p, {
  String? depth,
  ReportState state = ReportState.ok,
  String age = 'Edad no disponible',
}) => ReportTyreRow(
  position: p,
  positionLabel: switch (p) {
    TyrePosition.fl => 'Delantera izquierda',
    TyrePosition.fr => 'Delantera derecha',
    TyrePosition.rl => 'Trasera izquierda',
    _ => 'Trasera derecha',
  },
  depthText: depth,
  state: state,
  stateLabel: switch (state) {
    ReportState.ok => 'Correcto',
    ReportState.plan => 'Planificar',
    ReportState.change => 'Cambiar',
    ReportState.illegal => 'Ilegal',
    _ => 'Sin medir',
  },
  reliabilityLabel: depth == null ? null : 'Medido',
  needsVerification: false,
  sizeText: '205/55 R16 91V · carga máx. 615 kg · hasta 240 km/h',
  ageText: age,
  unmeasuredText: depth == null ? 'No se pudo medir' : null,
);

List<ReportTyreRow> get _fourTyres => [
  _row(TyrePosition.fl, depth: '4,8 mm'),
  _row(TyrePosition.fr, depth: '4,5 mm'),
  _row(TyrePosition.rl, depth: '2,7 mm', state: ReportState.change),
  _row(TyrePosition.rr, depth: '2,9 mm', state: ReportState.change),
];

Inspection _inspectionWith({
  List<double> rlZones = const [2.5, 2.8, 2.8],
  int? dotYear = 2019,
  double? ageYears = 7.3,
}) => Inspection.fromJson({
  'inspection_id': 'insp-1',
  'vehicle': {'plate': '1234ABC', 'make_model': 'Seat León'},
  'tyres': [
    {
      'position': 'RL',
      'tread': {
        'status': 'ok',
        'zones': [
          for (final (i, z) in ['inner', 'centre', 'outer'].indexed)
            {'zone': z, 'status': 'ok', 'depth_mm': rlZones[i]},
        ],
      },
      'sidewall': {
        'status': 'ok',
        'spec': {
          'raw': '205/55R16 91V',
          'normalized': '205/55 R16 91V',
          'width_mm': 205,
          'aspect_ratio': 55,
          'rim_in': 16,
          'construction': 'R',
          'load_index': 91,
          'load_kg': 615,
          'speed_symbol': 'V',
          'speed_kmh': 240,
          if (dotYear != null)
            'dot': {
              'raw': '1219',
              'year': dotYear,
              'week': 12,
              'age_years': ageYears,
            },
        },
      },
    },
  ],
});

void main() {
  group('ReportTyreMap', () {
    test('fill fraction is depth / 8 mm; unmeasured has none', () {
      expect(tyreFillFraction(_row(TyrePosition.fl, depth: '4,8 mm')), 0.6);
      expect(tyreFillFraction(_row(TyrePosition.fl, depth: '8,0 mm')), 1);
      expect(
        tyreFillFraction(_row(TyrePosition.fl, depth: '11 mm')),
        1,
        reason: 'clamped at a new tyre',
      );
      expect(tyreFillFraction(_row(TyrePosition.fl)), isNull);
      expect(tyreFillFraction(null), isNull);
    });

    testWidgets('four depths: a label per tyre with depth, word, position', (
      t,
    ) async {
      await _phoneSurface(t);
      await t.pumpWidget(_phone(ReportTyreMap(tyres: _fourTyres)));
      await t.pumpAndSettle();
      for (final (pos, depth, word) in [
        ('FL', '4,8 mm', 'Correcto'),
        ('FR', '4,5 mm', 'Correcto'),
        ('RL', '2,7 mm', 'Cambiar'),
        ('RR', '2,9 mm', 'Cambiar'),
      ]) {
        final label = find.byKey(Key('mapLabel-$pos'));
        expect(label, findsOneWidget);
        expect(
          find.descendant(of: label, matching: find.text(depth)),
          findsOneWidget,
        );
        expect(
          find.descendant(of: label, matching: find.text(word)),
          findsOneWidget,
        );
      }
      // Left tyres are labelled on the left of the car, right ones on its right.
      expect(
        t.getTopLeft(find.byKey(const Key('mapLabel-FL'))).dx,
        lessThan(t.getTopLeft(find.byKey(const Key('mapLabel-FR'))).dx),
      );
      expect(
        t.getTopLeft(find.byKey(const Key('mapLabel-FL'))).dy,
        lessThan(t.getTopLeft(find.byKey(const Key('mapLabel-RL'))).dy),
      );
      expect(find.byKey(const Key('tyreMapPaint')), findsOneWidget);
      expect(t.takeException(), isNull, reason: 'no overflow at 360 dp');
    });

    testWidgets('an unmeasured tyre shows a dash and its reason, no number', (
      t,
    ) async {
      await _phoneSurface(t);
      final tyres = [
        _row(TyrePosition.fl, depth: '4,8 mm'),
        _row(TyrePosition.fr, state: ReportState.unmeasured),
        _row(TyrePosition.rl, depth: '2,7 mm', state: ReportState.change),
        // RR missing from the report altogether
      ];
      await _phoneSurface(t);
      await t.pumpWidget(_phone(ReportTyreMap(tyres: tyres)));
      await t.pumpAndSettle();
      final fr = find.byKey(const Key('mapLabel-FR'));
      expect(find.descendant(of: fr, matching: find.text('—')), findsOneWidget);
      expect(
        find.descendant(of: fr, matching: find.text('No se pudo medir')),
        findsOneWidget,
      );
      expect(
        find.descendant(
          of: find.byKey(const Key('mapLabel-RR')),
          matching: find.text('—'),
        ),
        findsOneWidget,
      );
    });

    testWidgets('reduced motion paints the final state at once', (t) async {
      await _phoneSurface(t);
      await t.pumpWidget(
        _phone(ReportTyreMap(tyres: _fourTyres), reduceMotion: true),
      );
      await t.pump();
      expect(find.byKey(const Key('tyreMapPaint')), findsOneWidget);
    });
  });

  group('DepthGauge', () {
    final axles = reportFixture(ReportLang.es).axles;

    test('brackets span each axle min..max; axle without data has none', () {
      final b = gaugeBrackets(_fourTyres, axles);
      expect(b.map((e) => e.axle), ['front', 'rear']);
      expect(b[0].lowMm, 4.5);
      expect(b[0].highMm, 4.8);
      expect(b[1].lowMm, 2.7);
      expect(b[1].highMm, 2.9);
      expect(b[1].title, 'Eje trasero', reason: 'the server title wins');
      final onlyFront = gaugeBrackets([
        _row(TyrePosition.fl, depth: '4,8 mm'),
        _row(TyrePosition.rl),
      ], const []);
      expect(onlyFront.map((e) => e.axle), ['front']);
      expect(onlyFront.single.title, 'Delanteras', reason: 'fallback word');
    });

    test('legend uses the four server lines in bar order, with fallback', () {
      final legend = gaugeLegend(reportFixture(ReportLang.es).legend);
      expect(legend.map((e) => e.state), [
        ReportState.illegal,
        ReportState.change,
        ReportState.plan,
        ReportState.ok,
      ]);
      expect(legend.first.word, 'Ilegal');
      expect(legend.last.range, '4,0 mm o más');
      final fallback = gaugeLegend(const ['Solo una: línea']);
      expect(fallback.map((e) => e.word), [
        'Ilegal',
        'Cambiar',
        'Planificar',
        'Correcto',
      ]);
    });

    testWidgets('bar, both axle brackets and the 4-item legend render', (
      t,
    ) async {
      await _phoneSurface(t);
      final legend = gaugeLegend(reportFixture(ReportLang.es).legend);
      await t.pumpWidget(
        _phone(
          DepthGauge(
            brackets: gaugeBrackets(_fourTyres, axles),
            legend: legend,
            extraLines: const ['Medido: lectura clara.'],
          ),
        ),
      );
      await t.pumpAndSettle();
      expect(find.byKey(const Key('gaugeBar')), findsOneWidget);
      final front = find.byKey(const Key('gaugeBracket-front'));
      final rear = find.byKey(const Key('gaugeBracket-rear'));
      expect(front, findsOneWidget);
      expect(rear, findsOneWidget);
      // Deeper tyres sit further right on the 0-8 mm bar.
      expect(t.getTopLeft(front).dx, greaterThan(t.getTopLeft(rear).dx));
      expect(find.text('Eje delantero'), findsOneWidget);
      expect(find.text('Eje trasero'), findsOneWidget);
      for (final w in ['Ilegal', 'Cambiar', 'Planificar', 'Correcto']) {
        expect(find.text(w), findsOneWidget);
      }
      expect(find.text('Medido: lectura clara.'), findsOneWidget);
      expect(t.takeException(), isNull);
    });

    testWidgets('close brackets go on two rows instead of colliding', (
      t,
    ) async {
      await _phoneSurface(t);
      final close = [
        _row(TyrePosition.fl, depth: '3,0 mm'),
        _row(TyrePosition.fr, depth: '3,1 mm'),
        _row(TyrePosition.rl, depth: '3,0 mm'),
        _row(TyrePosition.rr, depth: '3,2 mm'),
      ];
      await t.pumpWidget(
        _phone(
          DepthGauge(
            brackets: gaugeBrackets(close, axles),
            legend: gaugeLegend(const []),
          ),
        ),
      );
      await t.pumpAndSettle();
      final front = t.getTopLeft(find.byKey(const Key('gaugeBracket-front')));
      final rear = t.getTopLeft(find.byKey(const Key('gaugeBracket-rear')));
      expect(front.dy, isNot(rear.dy));
    });
  });

  group('TreadProfile', () {
    testWidgets('three zones: labelled values in the semantics', (t) async {
      final handle = t.ensureSemantics();
      await _phoneSurface(t);
      await t.pumpWidget(
        _phone(
          TreadProfile(
            depths: const [2.5, 2.8, 2.9],
            zoneLabels: TreadProfile.threeZones,
          ),
        ),
      );
      await t.pumpAndSettle();
      expect(find.byKey(const Key('treadProfilePaint')), findsOneWidget);
      expect(
        find.bySemanticsLabel(
          'Corte del dibujo del neumático: '
          'Interior 2,5 mm, Centro 2,8 mm, Exterior 2,9 mm',
        ),
        findsOneWidget,
      );
      handle.dispose();
    });

    testWidgets('without zones: one overall value, still drawn', (t) async {
      final handle = t.ensureSemantics();
      await _phoneSurface(t);
      await t.pumpWidget(
        _phone(TreadProfile(depths: const [2.7], zoneLabels: const ['Mínimo'])),
      );
      await t.pumpAndSettle();
      expect(
        find.bySemanticsLabel('Corte del dibujo del neumático: Mínimo 2,7 mm'),
        findsOneWidget,
      );
      expect(t.takeException(), isNull);
      handle.dispose();
    });

    test('formatMm uses the comma of the report', () {
      expect(formatMm(4.8), '4,8');
      expect(formatMm(1.6), '1,6');
    });
  });

  group('DamagePlan', () {
    test('server coordinates: front is the right edge, left side the top', () {
      final front = planOffsetFor(0.5, 0);
      final rear = planOffsetFor(0.5, 1);
      final left = planOffsetFor(0, 0.5);
      final right = planOffsetFor(1, 0.5);
      expect(front.dx, greaterThan(rear.dx));
      expect(left.dy, lessThan(right.dy));
      expect(planOffsetFor(-3, 7), planOffsetFor(0, 1), reason: 'clamped');
    });

    testWidgets('numbered pins at their zones, shape differs by status', (
      t,
    ) async {
      await _phoneSurface(t);
      await t.pumpWidget(
        _phone(
          const DamagePlan(
            pins: [
              DamagePlanPin(number: 1, x: 0.9, y: 0.9),
              DamagePlanPin(
                number: 3,
                x: 0.5,
                y: 0.03,
                style: PlanPinStyle.pending,
              ),
            ],
          ),
        ),
      );
      await t.pumpAndSettle();
      final rear = t.getCenter(find.byKey(const Key('planPin-1')));
      final front = t.getCenter(find.byKey(const Key('planPin-3')));
      expect(front.dx, greaterThan(rear.dx), reason: 'front on the right');
      expect(find.text('1'), findsOneWidget);
      expect(find.text('3'), findsOneWidget);
      BoxDecoration deco(int n) =>
          t
                  .widget<Container>(
                    find.descendant(
                      of: find.byKey(Key('planPin-$n')),
                      matching: find.byType(Container),
                    ),
                  )
                  .decoration!
              as BoxDecoration;
      expect(deco(1).color, RodiColors.ink);
      expect(deco(3).color, RodiColors.white, reason: 'pending is outlined');
      expect(find.text('DELANTE →'), findsNothing, reason: 'painted, not text');
    });

    testWidgets('no pins: still a plan with an honest label', (t) async {
      final handle = t.ensureSemantics();
      await _phoneSurface(t);
      await t.pumpWidget(_phone(const DamagePlan(pins: [])));
      expect(
        find.bySemanticsLabel('Plano del coche sin desperfectos marcados'),
        findsOneWidget,
      );
      handle.dispose();
    });
  });

  group('ReportTyreTile', () {
    Future<void> pumpTile(
      WidgetTester t, {
      List<double>? zones,
      Inspection? inspection,
      ReportTyreRow? row,
      bool open = true,
    }) async {
      await _phoneSurface(t);
      final r =
          row ??
          _row(
            TyrePosition.rl,
            depth: '2,7 mm',
            state: ReportState.change,
            age: '7 años',
          );
      final tyre = inspection?.tyre(TyrePosition.rl);
      await t.pumpWidget(
        _phone(
          ReportTyreTile(
            row: r,
            zones: zones,
            spec: tyre?.sidewall?.spec,
            initiallyExpanded: open,
          ),
        ),
      );
      await t.pumpAndSettle();
    }

    testWidgets('collapsed: depth, name, size · age and a state badge', (
      t,
    ) async {
      await pumpTile(t, open: false);
      expect(find.text('2,7 mm'), findsOneWidget);
      expect(find.text('Trasera izquierda'), findsOneWidget);
      expect(find.text('205/55 R16 91V · 7 años'), findsOneWidget);
      expect(find.byKey(const Key('badge-change')), findsOneWidget);
      expect(find.byIcon(Icons.warning_amber_rounded), findsOneWidget);
      expect(find.byKey(const Key('tyreDetails-RL')), findsNothing);
    });

    testWidgets('tap expands and collapses with the detail blocks', (t) async {
      await pumpTile(
        t,
        open: false,
        inspection: _inspectionWith(),
        zones: const [2.5, 2.8, 2.8],
      );
      await t.tap(find.byKey(const Key('tyreToggle-RL')));
      await t.pumpAndSettle();
      expect(find.byKey(const Key('tyreDetails-RL')), findsOneWidget);
      expect(find.byKey(const Key('treadProfile')), findsOneWidget);
      expect(find.byKey(const Key('tyreCode')), findsOneWidget);
      expect(find.byKey(const Key('tyreAge')), findsOneWidget);
      expect(find.byKey(const Key('tyreTrust')), findsOneWidget);
      await t.tap(find.byKey(const Key('tyreToggle-RL')));
      await t.pumpAndSettle();
      expect(find.byKey(const Key('tyreDetails-RL')), findsNothing);
    });

    testWidgets('sidewall code: big tokens with their meaning under them', (
      t,
    ) async {
      await pumpTile(t, inspection: _inspectionWith());
      for (final (id, token) in [
        ('width', '205'),
        ('profile', '/55'),
        ('construction', 'R'),
        ('rim', '16'),
        ('load', '91'),
        ('speed', 'V'),
      ]) {
        expect(find.byKey(Key('codeToken-$id')), findsOneWidget);
        expect(t.widget<Text>(find.byKey(Key('codeToken-$id'))).data, token);
      }
      expect(find.text('mm de ancho'), findsOneWidget);
      expect(find.text('615 kg'), findsOneWidget);
      expect(find.text('240 km/h'), findsOneWidget);
      expect(find.text('radial'), findsOneWidget);
    });

    testWidgets('older than 6 years: years big, made-in line and advice', (
      t,
    ) async {
      await pumpTile(t, inspection: _inspectionWith());
      final box = find.byKey(const Key('tyreAge'));
      expect(
        find.descendant(of: box, matching: find.textContaining('7')),
        findsWidgets,
      );
      expect(
        find.descendant(
          of: box,
          matching: find.textContaining('semana 12 de 2019 (DOT 1219)'),
        ),
        findsOneWidget,
      );
      expect(
        find.descendant(
          of: box,
          matching: find.textContaining('Más de 6 años'),
        ),
        findsOneWidget,
      );
    });

    testWidgets('young tyre: no advice', (t) async {
      await pumpTile(
        t,
        inspection: _inspectionWith(dotYear: 2024, ageYears: 2.4),
      );
      final box = find.byKey(const Key('tyreAge'));
      expect(box, findsOneWidget);
      expect(
        find.descendant(of: box, matching: find.textContaining('Más de 6')),
        findsNothing,
      );
    });

    testWidgets('no inspection: profile falls back to one value, no code', (
      t,
    ) async {
      await pumpTile(t);
      expect(find.byKey(const Key('treadProfile')), findsOneWidget);
      expect(find.byKey(const Key('tyreCode')), findsNothing);
      // Age still comes from the report text ("7 años") with the advice.
      expect(find.byKey(const Key('tyreAge')), findsOneWidget);
    });

    testWidgets('unmeasured tyre: a dash, the reason, nothing invented', (
      t,
    ) async {
      await pumpTile(
        t,
        row: _row(TyrePosition.rl, state: ReportState.unmeasured),
        open: false,
      );
      expect(find.text('—'), findsOneWidget);
      expect(find.text('No se pudo medir'), findsOneWidget);
      expect(find.byKey(const Key('badge-unmeasured')), findsOneWidget);
    });
  });

  group('state helpers', () {
    test('depth parsing and severity order', () {
      expect(parseDepthMm('4,8 mm'), 4.8);
      expect(parseDepthMm('2.7mm'), 2.7);
      expect(parseDepthMm('No medible'), isNull);
      expect(parseDepthMm(null), isNull);
      expect(
        reportStateSeverity(ReportState.unmeasured),
        greaterThan(reportStateSeverity(ReportState.ok)),
        reason: 'unmeasured never looks correct',
      );
      expect(
        reportStateSeverity(ReportState.illegal),
        greaterThan(reportStateSeverity(ReportState.change)),
      );
    });

    test('age from report text', () {
      expect(ageYearsFromText('7 años'), 7);
      expect(ageYearsFromText('Edad no disponible'), isNull);
    });
  });

  group('ReportScreen v2', () {
    late FakeRodiApi fake;

    setUp(() {
      fake = FakeRodiApi()
        ..reports[ReportLang.es] = reportFixture(ReportLang.es)
        ..reports[ReportLang.ca] = reportFixture(ReportLang.ca);
    });

    Future<void> pump(WidgetTester t, {VoidCallback? onOpenIntake}) async {
      t.view.physicalSize = const Size(390, 6000);
      t.view.devicePixelRatio = 1;
      addTearDown(t.view.reset);
      await t.pumpWidget(
        MaterialApp(
          theme: rodiLightTheme,
          home: ReportScreen(
            api: fake,
            inspectionId: 'insp-1',
            onNewInspection: () {},
            onOpenIntake: onOpenIntake,
          ),
        ),
      );
      await t.pumpAndSettle();
    }

    testWidgets('yellow verdict leads with the worst axle', (t) async {
      await pump(t);
      final band = find.byKey(const Key('reportVerdict'));
      expect(band, findsOneWidget);
      expect(
        t.widget<Container>(band).color,
        RodiColors.yellow,
        reason: 'full-width yellow band',
      );
      final rear = t.getTopLeft(find.text('Eje trasero: Cambiar'));
      final front = t.getTopLeft(find.text('Eje delantero: Correcto'));
      expect(rear.dy, lessThan(front.dy), reason: 'worst axle first');
      expect(
        find.descendant(
          of: find.byKey(const Key('reportVerdictFine')),
          matching: find.byIcon(Icons.warning_amber_rounded),
        ),
        findsOneWidget,
      );
      expect(find.byKey(const Key('tyreMapPaint')), findsOneWidget);
      expect(find.byKey(const Key('gaugeBar')), findsOneWidget);
      expect(find.byKey(const Key('gaugeBracket-front')), findsOneWidget);
      expect(find.byKey(const Key('gaugeBracket-rear')), findsOneWidget);
    });

    testWidgets('worst tyre starts open, the others closed', (t) async {
      await pump(t);
      expect(find.byKey(const Key('tyreDetails-RL')), findsOneWidget);
      expect(find.byKey(const Key('tyreDetails-FL')), findsNothing);
    });

    testWidgets('inspection zones and sidewall code reach the open tyre', (
      t,
    ) async {
      fake.inspection = _inspectionWith();
      await pump(t);
      expect(find.byKey(const Key('treadProfile')), findsOneWidget);
      expect(find.byKey(const Key('tyreCode')), findsOneWidget);
      expect(find.textContaining('Seat León'), findsOneWidget);
    });

    testWidgets(
      'no inspection data: the screen still renders, nothing made up',
      (t) async {
        await pump(t);
        expect(find.byKey(const Key('tyreCode')), findsNothing);
        expect(find.byKey(const Key('reportBodywork')), findsNothing);
        expect(find.byKey(const Key('reportError')), findsNothing);
      },
    );

    testWidgets('bodywork: plan, one line per mark, pending marked', (t) async {
      fake.intake = intakeFixture();
      await pump(t);
      expect(find.byKey(const Key('reportBodywork')), findsOneWidget);
      expect(find.text('Carrocería: 2 marcas al recibirlo'), findsOneWidget);
      expect(find.byKey(const Key('planPin-1')), findsOneWidget);
      expect(find.byKey(const Key('planPin-3')), findsOneWidget);
      expect(find.byKey(const Key('reportDamage-1')), findsOneWidget);
      expect(
        find.descendant(
          of: find.byKey(const Key('reportDamage-3')),
          matching: find.textContaining('Pendiente de verificar'),
        ),
        findsOneWidget,
      );
    });

    testWidgets('link card reflects the signature state', (t) async {
      fake.intake = intakeFixture(signed: true);
      await pump(t, onOpenIntake: () {});
      expect(find.text('Fotos de cada marca · firmada'), findsOneWidget);
    });

    testWidgets('loading shows the tyre loader, not a bare spinner', (t) async {
      fake.latency = const Duration(milliseconds: 300);
      t.view.physicalSize = const Size(390, 900);
      t.view.devicePixelRatio = 1;
      addTearDown(t.view.reset);
      await t.pumpWidget(
        MaterialApp(
          theme: rodiLightTheme,
          home: ReportScreen(
            api: fake,
            inspectionId: 'insp-1',
            onNewInspection: () {},
          ),
        ),
      );
      await t.pump(const Duration(milliseconds: 50));
      expect(find.byKey(const Key('reportLoading')), findsOneWidget);
      expect(find.text('Preparando el informe'), findsOneWidget);
      expect(find.byKey(const Key('sharePdf')), findsNothing);
      await t.pump(const Duration(seconds: 2));
      await t.pumpAndSettle();
      expect(find.byKey(const Key('sharePdf')), findsOneWidget);
    });

    testWidgets('sticky bar: share + square download button', (t) async {
      await pump(t);
      expect(find.byKey(const Key('sharePdf')), findsOneWidget);
      final size = t.getSize(find.byKey(const Key('downloadPdf')));
      expect(size.width, greaterThanOrEqualTo(48));
      expect(size.height, greaterThanOrEqualTo(48));
    });
  });

  group('SignatureScreen v2', () {
    // Covered by intake_screen_test.dart (flow); here only the new visuals.
    testWidgets('signature screen shows the summary line', (t) async {
      await t.pumpWidget(
        MaterialApp(
          theme: rodiLightTheme,
          home: SignatureScreen(
            onAccept: (_) async => null,
            summary: Strings.signSummary('Marta Puig', '4821 KLM', 3),
          ),
        ),
      );
      expect(
        find.text('Marta Puig · 4821 KLM · 3 desperfectos anotados'),
        findsOneWidget,
      );
      expect(find.byKey(const Key('signHeadline')), findsOneWidget);
      expect(find.byKey(const Key('signaturePad')), findsOneWidget);
      expect(find.text('Firme aquí'), findsOneWidget);
      expect(
        t.widget<FilledButton>(find.byKey(const Key('signAccept'))).onPressed,
        isNull,
        reason: 'no ink yet',
      );
    });

    testWidgets('signature screen without summary hides the line', (t) async {
      await t.pumpWidget(
        MaterialApp(
          theme: rodiLightTheme,
          home: SignatureScreen(onAccept: (_) async => null),
        ),
      );
      expect(find.byKey(const Key('signSummary')), findsNothing);
    });
  });

  group('DiffScreen v2', () {
    DamageItem d(String id, int n, String text) => DamageItem(
      damageId: id,
      number: n,
      descriptionEs: text,
      zone: const CarZone(part: 'door', detailEs: 'Puerta delantera derecha'),
      status: DamageStatus.confirmed,
      review: ReviewDecision.unreviewed,
      origin: Origin.auto,
      evidence: const [],
    );
    Inspection insp(String id, List<DamageItem> ds) => Inspection(
      inspectionId: id,
      vehicle: const Vehicle(),
      tyres: const [],
      walkaround: WalkaroundResult(
        status: ResultStatus.ok,
        needsVerification: false,
        flags: const [],
        origin: Origin.auto,
        damages: ds,
        cleanZones: const [],
        unseenZones: const [],
      ),
    );

    Future<FakeRodiApi> pump(
      WidgetTester t, {
      required List<String> newIds,
      IntakeView? sheet,
    }) async {
      t.view.physicalSize = const Size(390, 2400);
      t.view.devicePixelRatio = 1;
      addTearDown(t.view.reset);
      final api = FakeRodiApi()
        ..otherInspections['in'] = insp('in', [d('i1', 1, 'Rayón aleta')])
        ..otherInspections['out'] = insp('out', [
          d('o1', 1, 'Rayón aleta'),
          d('d01', 2, 'Abolladura puerta'),
          d('o3', 3, 'Golpe'),
        ])
        ..intake = sheet
        ..diff = WalkaroundDiff(
          matchedCheckOutIds: const ['o1'],
          newDamageIds: newIds,
          notSeenDamageIds: const [],
          comparable: true,
        );
      await t.pumpWidget(
        MaterialApp(
          theme: rodiLightTheme,
          home: DiffScreen(
            key: UniqueKey(),
            api: api,
            checkOutId: 'out',
            checkInId: 'in',
          ),
        ),
      );
      await t.pumpAndSettle();
      return api;
    }

    testWidgets('headline is the result: one new damage', (t) async {
      await pump(t, newIds: const ['d01']);
      expect(find.text('1 daño nuevo desde la entrada'), findsOneWidget);
      expect(find.textContaining('Revisa cada daño nuevo'), findsOneWidget);
      expect(find.text('Nuevo'), findsOneWidget);
      expect(find.text('Igual'), findsOneWidget);
      expect(find.text('Ninguno.'), findsOneWidget, reason: 'not seen: none');
    });

    testWidgets('headline: two new, and none', (t) async {
      await pump(t, newIds: const ['d01', 'o3']);
      expect(find.text('2 daños nuevos desde la entrada'), findsOneWidget);
      await pump(t, newIds: const []);
      expect(find.text('Ningún daño nuevo detectado'), findsOneWidget);
      expect(find.textContaining('Revisa cada daño nuevo'), findsNothing);
      expect(find.text('Ninguno.'), findsWidgets);
    });

    testWidgets('plan: new pins red, matched ones grey, from the sheet', (
      t,
    ) async {
      // Intake fixture: damage d01 has a pin on the sheet; it is the "new" one here.
      final sheet = intakeFixture();
      await pump(t, newIds: const ['d01'], sheet: sheet);
      expect(find.byKey(const Key('diffPlan')), findsOneWidget);
      // Damage d01 is numbered 2 on the check-out inspection; its pin comes from sheet row "d01".
      final pin = find.byKey(const Key('planPin-2'));
      expect(pin, findsOneWidget);
      final deco =
          t
                  .widget<Container>(
                    find.descendant(of: pin, matching: find.byType(Container)),
                  )
                  .decoration!
              as BoxDecoration;
      expect(deco.color, RodiColors.illegal, reason: 'new = red');
    });

    testWidgets('no sheet: no plan, the lists are still there', (t) async {
      await pump(t, newIds: const ['d01']);
      expect(find.byKey(const Key('diffPlan')), findsNothing);
      expect(
        find.descendant(
          of: find.byKey(const Key('diff-new')),
          matching: find.text('Abolladura puerta'),
        ),
        findsOneWidget,
      );
    });

    test('pinsByDamage maps sheet rows to their pins', () {
      final pins = pinsByDamage(intakeFixture());
      expect(pins.keys, containsAll(['d01', 'd03']));
      expect(pins['d01']!.number, 1);
    });
  });
}
