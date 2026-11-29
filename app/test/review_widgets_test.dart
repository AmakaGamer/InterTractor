import 'dart:convert';
import 'dart:io';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:rodi_vision/src/l10n/strings.dart';
import 'package:rodi_vision/src/models/models.dart';
import 'package:rodi_vision/src/widgets/damage_tile.dart';
import 'package:rodi_vision/src/widgets/manual_entry_sheets.dart';
import 'package:rodi_vision/src/theme/rodi_theme.dart';
import 'package:rodi_vision/src/widgets/traffic_light.dart';
import 'package:rodi_vision/src/widgets/upload_badge.dart';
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
    await t.pumpWidget(
      _wrap(TyreCard(tyre: _tyre('FL'), initiallyExpanded: true)),
    );
    // Open row: the full zone list; the compact line above it shows the same depths in one line.
    expect(find.text('4,6 mm'), findsOneWidget);
    expect(find.text('4,9 mm'), findsOneWidget);
    expect(find.text('4,8 mm'), findsWidgets);
    expect(find.text('4,6 · 4,9 · 4,8 mm', findRichText: true), findsOneWidget);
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
    await t.pumpWidget(
      _wrap(TyreCard(tyre: _tyre('FR'), initiallyExpanded: true)),
    );
    expect(find.byKey(const Key('verifyBadge')), findsOneWidget);
    expect(find.text(Strings.originManual), findsOneWidget);
    // The reason also sits in the inline fix box of the row.
    expect(find.text(Strings.flagNearThreshold), findsWidgets);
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
          initiallyExpanded: true,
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

  testWidgets(
    'decided damage shows a status chip and only the opposite action',
    (t) async {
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
      expect(find.byIcon(Icons.check_circle_rounded), findsOneWidget);
      expect(find.byKey(const Key('confirmDamage')), findsNothing);
      expect(find.byKey(const Key('rejectDamage')), findsOneWidget);
    },
  );

  testWidgets('rejected damage can be confirmed again with one tap', (t) async {
    var c = 0;
    await t.pumpWidget(
      _wrap(
        DamageTile(
          damage: _damage(review: ReviewDecision.rejected),
          onConfirm: () => c++,
          onReject: () {},
        ),
      ),
    );
    expect(find.text(Strings.damageRejected), findsOneWidget);
    expect(find.byKey(const Key('rejectDamage')), findsNothing);
    await t.tap(find.byKey(const Key('confirmDamage')));
    expect(c, 1);
  });

  testWidgets('damage card shows zone, video time and the given photo', (
    t,
  ) async {
    final d = DamageItem(
      damageId: 'd1',
      number: 2,
      descriptionEs: 'Abolladura',
      zone: const CarZone(part: 'door', detailEs: 'Puerta trasera izq.'),
      status: DamageStatus.pendingVerification,
      review: ReviewDecision.unreviewed,
      origin: Origin.auto,
      evidence: const [Evidence(timestampS: 74.6, frameRef: 'f.jpg')],
    );
    await t.pumpWidget(
      _wrap(
        DamageTile(
          damage: d,
          onConfirm: () {},
          onReject: () {},
          photo: const SizedBox(key: Key('photo'), width: 76, height: 76),
        ),
      ),
    );
    expect(find.text('Puerta trasera izq. · vídeo 1:14'), findsOneWidget);
    expect(t.getSize(find.byKey(const Key('photo'))), const Size(76, 76));
  });

  test('videoTime formats m:ss and clamps bad input', () {
    expect(videoTime(0), '0:00');
    expect(videoTime(59.9), '0:59');
    expect(videoTime(125), '2:05');
    expect(videoTime(-3), '0:00');
    expect(videoTime(double.nan), '0:00');
  });

  testWidgets('status badge carries icon and word for every category', (
    t,
  ) async {
    for (final c in TreadCategory.values) {
      await t.pumpWidget(_wrap(StatusBadge.category(c)));
      expect(find.text(categoryLabel(c)), findsOneWidget);
      expect(find.byIcon(categoryIcon(c)), findsOneWidget);
    }
    // Text on the solid colour is readable: ink on amber/orange, white on the rest.
    expect(categoryOnColor(TreadCategory.plan), RodiColors.ink);
    expect(categoryOnColor(TreadCategory.change), RodiColors.ink);
    expect(categoryOnColor(TreadCategory.ok), RodiColors.white);
    expect(categoryInk(TreadCategory.plan), RodiColors.planText);
  });

  testWidgets('upload summary chip: failed > in flight > all sent', (t) async {
    Future<void> pump(int failed, int inFlight) => t.pumpWidget(
      _wrap(UploadSummaryChip(failed: failed, inFlight: inFlight)),
    );
    await pump(0, 0);
    expect(find.text(Strings.allSent), findsOneWidget);
    expect(find.byKey(const Key('summaryDone')), findsOneWidget);
    await pump(0, 2);
    await t.pumpAndSettle();
    expect(find.text(Strings.uploadUploading), findsOneWidget);
    expect(find.byKey(const Key('summaryPending')), findsOneWidget);
    await pump(1, 2);
    await t.pumpAndSettle();
    expect(find.text(Strings.uploadFailed), findsOneWidget);
    expect(find.byKey(const Key('summaryFailed')), findsOneWidget);
  });

  testWidgets(
    'compact tyre row: wheel code, size, fix box; tap opens the breakdown',
    (t) async {
      final base = _tyre('FL');
      final tyre = TyreInspection(
        position: TyrePosition.fl,
        sidewall: TyreCodeResult(
          status: ResultStatus.ok,
          needsVerification: false,
          flags: const [],
          origin: Origin.auto,
          confidence: 0.9,
          spec: TyreSpec(
            raw: '205/55R16',
            normalized: '205/55 R16',
            widthMm: 205,
            aspectRatio: 55,
            rimIn: 16,
          ),
        ),
        tread: base.tread,
      );
      await t.pumpWidget(_wrap(TyreCard(tyre: tyre)));
      expect(find.text(Strings.posFlShort), findsOneWidget);
      expect(find.text('205/55 R16'), findsOneWidget);
      expect(find.byKey(const Key('tyreCodeBreakdown')), findsNothing);
      await t.tap(find.byKey(const Key('tyreToggle-FL')));
      await t.pumpAndSettle();
      expect(find.byKey(const Key('tyreCodeBreakdown')), findsOneWidget);
      await t.tap(find.byKey(const Key('tyreToggle-FL')));
      await t.pumpAndSettle();
      expect(find.byKey(const Key('tyreCodeBreakdown')), findsNothing);
    },
  );

  testWidgets(
    'a row that needs action shows "Medida sin leer" and an inline fix',
    (t) async {
      var taps = 0;
      await t.pumpWidget(
        _wrap(TyreCard(tyre: _tyre('FL'), onEnterTyreCode: () => taps++)),
      );
      final size = t.widget<Text>(find.byKey(const Key('sizeNotRead')));
      expect(size.data, Strings.sizeUnread);
      expect(size.style?.color, RodiColors.changeInk);
      // The fix box holds the reason and the action; no need to open the row.
      await t.tap(find.byKey(const Key('enterTyreCode')));
      expect(taps, 1);
    },
  );
}
