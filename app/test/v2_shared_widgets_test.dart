import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:rodi_vision/src/widgets/eu_plate.dart';
import 'package:rodi_vision/src/widgets/tyre_loader.dart';

Widget _wrap(Widget child, {bool reduceMotion = false}) => MaterialApp(
  home: MediaQuery(
    data: MediaQueryData(disableAnimations: reduceMotion),
    child: Scaffold(body: Center(child: child)),
  ),
);

void main() {
  test('BottomFillClipper keeps the bottom fraction and clamps', () {
    const size = Size(100, 200);
    expect(
      const BottomFillClipper(0.25).getClip(size),
      const Rect.fromLTWH(0, 150, 100, 50),
    );
    expect(const BottomFillClipper(0).getClip(size).height, 0);
    expect(
      const BottomFillClipper(1.7).getClip(size),
      const Rect.fromLTWH(0, 0, 100, 200),
    );
    expect(const BottomFillClipper(-1).getClip(size).height, 0);
  });

  testWidgets('TyreLoader with progress reports the percentage', (
    tester,
  ) async {
    await tester.pumpWidget(_wrap(const TyreLoader(progress: 0.42)));
    await tester.pump(const Duration(milliseconds: 300));
    expect(find.bySemanticsLabel('Cargando'), findsOneWidget);
    final sem = tester.getSemantics(find.byType(TyreLoader));
    expect(sem.value, '42 %');
  });

  testWidgets(
    'indeterminate TyreLoader animates without throwing and disposes',
    (tester) async {
      await tester.pumpWidget(_wrap(const TyreLoader()));
      await tester.pump(const Duration(seconds: 1));
      await tester.pumpWidget(const SizedBox());
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets('TyreLoader with reduced motion settles (no spin)', (
    tester,
  ) async {
    await tester.pumpWidget(
      _wrap(const TyreLoader(progress: 1), reduceMotion: true),
    );
    await tester.pumpAndSettle();
    expect(find.byType(TyreLoader), findsOneWidget);
  });

  testWidgets('TyreLoadingView shows title, steps and percent', (tester) async {
    await tester.pumpWidget(
      _wrap(
        const TyreLoadingView(
          title: 'Leyendo los neumáticos',
          progress: 0.5,
          steps: ['Uno', 'Dos', 'Tres'],
          currentStep: 1,
        ),
      ),
    );
    await tester.pump(const Duration(milliseconds: 300));
    expect(find.text('Leyendo los neumáticos'), findsOneWidget);
    expect(find.text('Dos'), findsOneWidget);
    expect(find.text('50 %'), findsOneWidget);
    expect(find.byIcon(Icons.check_circle_rounded), findsOneWidget);
  });

  testWidgets('EuPlate upper-cases the plate in both sizes', (tester) async {
    await tester.pumpWidget(
      _wrap(
        const Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            EuPlate(text: '4821 klm'),
            SizedBox(width: 300, child: EuPlate(text: '4821 klm', large: true)),
          ],
        ),
      ),
    );
    expect(find.text('4821 KLM'), findsNWidgets(2));
    expect(find.text('E'), findsNWidgets(2));
  });

  testWidgets('RodiLogo renders the bundled asset', (tester) async {
    await tester.pumpWidget(_wrap(const RodiLogo()));
    expect(find.bySemanticsLabel('RODI Motor Services'), findsOneWidget);
  });
}
