import 'dart:convert';
import 'dart:io';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:rodi_vision/src/l10n/strings.dart';
import 'package:rodi_vision/src/models/models.dart';
import 'package:rodi_vision/src/widgets/damage_tile.dart';
import 'package:rodi_vision/src/widgets/manual_entry_sheets.dart';
import 'package:rodi_vision/src/widgets/traffic_light.dart';
import 'package:rodi_vision/src/widgets/tyre_card.dart';

Inspection _fixture() => Inspection.fromJson(
  jsonDecode(File('test/fixtures/inspection_mock.json').readAsStringSync())
      as Map<String, dynamic>,
);

TyreInspection _tyre(String pos) =>
    _fixture().tyres.firstWhere((t) => t.position.wire == pos);

Widget _wrap(Widget w) => MaterialApp(
  home: Scaffold(body: SingleChildScrollView(child: w)),
);

DamageItem _damage({ReviewDecision review = ReviewDecision.unreviewed}) =>
    DamageItem(
      damageId: 'd1',
      number: 1,
      descriptionEs: 'Arañazo en puerta',
      zone: const CarZone(part: 'door'),
      status: DamageStatus.pendingVerification,
      review: review,
      origin: Origin.mock,
      evidence: const [],
    );

void main() {
  testWidgets('ok tread shows three depths, light icon and word', (t) async {
    await t.pumpWidget(_wrap(TyreCard(tyre: _tyre('FL'))));
    expect(find.text('4,6 mm'), findsOneWidget);
    expect(find.text('4,9 mm'), findsOneWidget);
    expect(find.text('4,8 mm'), findsOneWidget);
    expect(find.text(Strings.treadOk), findsOneWidget);
    expect(find.byIcon(Icons.check_circle), findsWidgets);
    expect(find.text(Strings.flagMockData), findsWidgets);
    expect(find.byKey(const Key('originBadge')), findsWidgets);
  });

  testWidgets('unmeasurable sidewall shows reason + manual button, no code', (
    t,
  ) async {
    var taps = 0;
    await t.pumpWidget(
      _wrap(TyreCard(tyre: _tyre('FL'), onEnterTyreCode: () => taps++)),
    );
    expect(find.text('Mock: sidewall text not readable'), findsOneWidget);
    expect(find.byKey(const Key('tyreCodeText')), findsNothing);
    await t.tap(find.byKey(const Key('enterTyreCode')));
    expect(taps, 1);
    expect(find.text(Strings.enterManuallyBtn), findsOneWidget);
  });

  testWidgets('manual tread shows verify badge and manual origin', (t) async {
    await t.pumpWidget(_wrap(TyreCard(tyre: _tyre('FR'))));
    expect(find.byKey(const Key('verifyBadge')), findsOneWidget);
    expect(find.text(Strings.originManual), findsOneWidget);
    expect(find.text(Strings.flagNearThreshold), findsOneWidget);
  });

  testWidgets('readable sidewall and manual tread can still be edited', (
    t,
  ) async {
    final base = _tyre('FR');
    final tyre = TyreInspection(
      position: TyrePosition.fr,
      sidewall: TyreCodeResult(
        status: ResultStatus.ok,
        needsVerification: false,
        flags: const [],
        origin: Origin.auto,
        confidence: 0.9,
        spec: TyreSpec(raw: '205/55R16', normalized: '205/55 R16'),
      ),
      tread: base.tread,
    );
    expect(tyre.tread?.origin, Origin.manual);
    var code = 0;
    var depths = 0;
    await t.pumpWidget(
      _wrap(
        TyreCard(
          tyre: tyre,
          onEnterTyreCode: () => code++,
          onEnterDepths: () => depths++,
        ),
      ),
    );
    await t.tap(find.byKey(const Key('editTyreCode')));
    // The sidewall breakdown makes the card taller than the test screen.
    await t.ensureVisible(find.byKey(const Key('editDepths')));
    await t.tap(find.byKey(const Key('editDepths')));
    expect([code, depths], [1, 1]);
  });

  testWidgets('unmeasurable tread: no numbers, manual button fires', (t) async {
    const tyre = TyreInspection(
      position: TyrePosition.rl,
      tread: TreadResult(
        status: ResultStatus.unmeasurable,
        needsVerification: true,
        flags: [],
        origin: Origin.auto,
        zones: [
          ZoneDepth(
            zone: TreadZone.inner,
            status: ResultStatus.ok,
            depthMm: 3.3,
          ),
        ],
        reason: 'Foto borrosa',
      ),
    );
    var taps = 0;
    await t.pumpWidget(
      _wrap(TyreCard(tyre: tyre, onEnterDepths: () => taps++)),
    );
    expect(find.text('Foto borrosa'), findsOneWidget);
    expect(find.textContaining(' mm'), findsNothing);
    await t.tap(find.byKey(const Key('enterDepths')));
    expect(taps, 1);
  });

  test('every category has distinct icon and label', () {
    final cats = [
      TreadCategory.ok,
      TreadCategory.plan,
      TreadCategory.change,
      TreadCategory.illegal,
      null,
    ];
    expect(cats.map(categoryIcon).toSet().length, cats.length);
    expect(cats.map(categoryLabel).toSet().length, cats.length);
  });

  test('depth parsing', () {
    expect(parseDepthMm('3,5'), 3.5);
    expect(parseDepthMm(' 3.5 '), 3.5);
    expect(parseDepthMm('0'), 0);
    expect(parseDepthMm('20'), 20);
    expect(parseDepthMm(''), isNull);
    expect(parseDepthMm('-1'), isNull);
    expect(parseDepthMm('20,1'), isNull);
    expect(parseDepthMm('abc'), isNull);
    expect(parseDepthMm('NaN'), isNull);
    expect(parseDepthMm('Infinity'), isNull);
  });

  testWidgets('depths form validates then submits with comma decimal', (
    t,
  ) async {
    final got = <double>[];
    await t.pumpWidget(
      _wrap(
        DepthsForm(
          onSubmit: ({required innerMm, required centreMm, required outerMm}) =>
              got.addAll([innerMm, centreMm, outerMm]),
        ),
      ),
    );
    await t.tap(find.byKey(const Key('depthsSave')));
    await t.pump();
    expect(got, isEmpty);
    expect(find.text(Strings.depthRequired), findsNWidgets(3));

    await t.enterText(find.byKey(const Key('depthInner')), '-2');
    await t.enterText(find.byKey(const Key('depthCentre')), '25');
    await t.enterText(find.byKey(const Key('depthOuter')), '3,5');
    await t.tap(find.byKey(const Key('depthsSave')));
    await t.pump();
    expect(got, isEmpty);
    expect(find.text(Strings.depthInvalid20), findsNWidgets(2));

    await t.enterText(find.byKey(const Key('depthInner')), '4,2');
    await t.enterText(find.byKey(const Key('depthCentre')), '4');
    await t.tap(find.byKey(const Key('depthsSave')));
    await t.pump();
    expect(got, [4.2, 4.0, 3.5]);
  });

  testWidgets('tyre code form requires text', (t) async {
    String? code;
    await t.pumpWidget(_wrap(TyreCodeForm(onSubmit: (c) => code = c)));
    await t.tap(find.byKey(const Key('tyreCodeSave')));
    await t.pump();
    expect(code, isNull);
    expect(find.text(Strings.tyreCodeRequired), findsOneWidget);
    await t.enterText(
      find.byKey(const Key('tyreCodeField')),
      ' 205/55 R16 91V ',
    );
    await t.tap(find.byKey(const Key('tyreCodeSave')));
    await t.pump();
    expect(code, '205/55 R16 91V');
  });

  testWidgets('damage tile confirm and reject callbacks fire', (t) async {
    var c = 0, r = 0;
    await t.pumpWidget(
      _wrap(
        DamageTile(
          damage: _damage(),
          onConfirm: () => c++,
          onReject: () => r++,
        ),
      ),
    );
    expect(find.text('1. Arañazo en puerta'), findsOneWidget);
    expect(find.text(Strings.damagePending), findsOneWidget);
    await t.tap(find.byKey(const Key('confirmDamage')));
    await t.tap(find.byKey(const Key('rejectDamage')));
    expect([c, r], [1, 1]);
  });

  testWidgets('accepted damage shows state text and disables confirm', (
    t,
  ) async {
    await t.pumpWidget(
      _wrap(
        DamageTile(
          damage: _damage(review: ReviewDecision.accepted),
          onConfirm: () {},
          onReject: () {},
        ),
      ),
    );
    expect(find.text(Strings.damageConfirmed), findsOneWidget);
    expect(
      t
          .widget<ButtonStyleButton>(find.byKey(const Key('confirmDamage')))
          .onPressed,
      isNull,
    );
  });
}
