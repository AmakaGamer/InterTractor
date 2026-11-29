import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:rodi_vision/src/models/models.dart';
import 'package:rodi_vision/src/screens/diff_screen.dart';
import 'package:rodi_vision/src/screens/review_screen.dart';
import 'package:rodi_vision/src/theme/rodi_theme.dart';

import 'fakes/fake_rodi_api.dart';

DamageItem _d(String id, int n, String text) => DamageItem(
  damageId: id,
  number: n,
  descriptionEs: text,
  zone: const CarZone(part: 'door'),
  status: DamageStatus.confirmed,
  review: ReviewDecision.unreviewed,
  origin: Origin.auto,
  evidence: const [],
);

Inspection _insp(String id, List<DamageItem> damages) => Inspection(
  inspectionId: id,
  vehicle: const Vehicle(),
  tyres: const [],
  walkaround: WalkaroundResult(
    status: ResultStatus.ok,
    needsVerification: false,
    flags: const [],
    origin: Origin.auto,
    damages: damages,
    cleanZones: const [],
    unseenZones: const [],
  ),
);

Widget _wrap(Widget w) => MaterialApp(theme: rodiLightTheme, home: w);

void main() {
  test('WalkaroundDiff.fromJson reads ids and comparability', () {
    final d = WalkaroundDiff.fromJson({
      'matched': [
        {'check_in_id': 'a', 'check_out_id': 'b', 'confidence': 0.8},
      ],
      'new_damage_ids': ['c'],
      'not_seen_damage_ids': [],
      'meta': {
        'extra': {'comparable': false, 'reason': 'x'},
      },
    });
    expect(d.matchedCheckOutIds, ['b']);
    expect(d.newDamageIds, ['c']);
    expect(d.comparable, isFalse);
  });

  testWidgets('diff screen lists new damages first, then known and not seen', (t) async {
    final api = FakeRodiApi()
      ..otherInspections['in'] = _insp('in', [_d('i1', 1, 'Rayón aleta'), _d('i2', 2, 'Golpe paragolpes')])
      ..otherInspections['out'] = _insp('out', [_d('o1', 1, 'Rayón aleta'), _d('o2', 2, 'Abolladura puerta')])
      ..diff = const WalkaroundDiff(
        matchedCheckOutIds: ['o1'],
        newDamageIds: ['o2'],
        notSeenDamageIds: ['i2'],
        comparable: true,
      );
    await t.pumpWidget(_wrap(DiffScreen(api: api, checkOutId: 'out', checkInId: 'in')));
    await t.pumpAndSettle();
    expect(find.descendant(of: find.byKey(const Key('diff-new')), matching: find.text('Abolladura puerta')), findsOneWidget);
    expect(find.descendant(of: find.byKey(const Key('diff-matched')), matching: find.text('Rayón aleta')), findsOneWidget);
    expect(find.descendant(of: find.byKey(const Key('diff-not-seen')), matching: find.text('Golpe paragolpes')), findsOneWidget);
  });

  testWidgets('diff screen says honestly when it cannot compare', (t) async {
    final api = FakeRodiApi(); // diff null -> 409 no_walkaround
    await t.pumpWidget(_wrap(DiffScreen(api: api, checkOutId: 'out', checkInId: 'in')));
    await t.pumpAndSettle();
    expect(find.textContaining('No se puede comparar'), findsOneWidget);
  });

  testWidgets('review next step: failed > processing > verify > done', (t) async {
    Future<String> hint(int f, int p, int v) async {
      await t.pumpWidget(_wrap(Scaffold(body: ReviewNextStep(failed: f, inFlight: p, toVerify: v))));
      await t.pumpAndSettle();
      return t.widget<Text>(find.descendant(of: find.byKey(const Key('review-hint')), matching: find.byType(Text))).data!;
    }

    expect(await hint(1, 1, 1), contains('fallidos'));
    expect(await hint(0, 2, 1), startsWith('Procesando'));
    expect(await hint(0, 0, 3), contains('3 puntos'));
    expect(await hint(0, 0, 0), startsWith('Todo revisado'));
  });
}
