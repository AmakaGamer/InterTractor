import 'package:flutter_test/flutter_test.dart';
import 'package:rodi_vision/src/api/rodi_api.dart';
import 'package:rodi_vision/src/capture/shot_plan.dart';
import 'package:rodi_vision/src/models/models.dart';

void main() {
  test('standard plan: FL, FR, RR, RL x sidewall then tread', () {
    final plan = ShotPlan.standard();
    expect(plan.slots.map((s) => s.id), [
      'FL_sidewall',
      'FL_tread',
      'FR_sidewall',
      'FR_tread',
      'RR_sidewall',
      'RR_tread',
      'RL_sidewall',
      'RL_tread',
    ]);
    expect(plan.requiredPhotoCount, 8);
    expect(plan.slots.first.position, TyrePosition.fl);
    expect(plan.slots.first.kind, TyreShotKind.sidewall);
    expect(plan.slots.every((s) => s.maxShots == 3), isTrue);
  });

  test('firstOpenSlot follows the shots taken and ends with null', () {
    final plan = ShotPlan.standard();
    expect(plan.firstOpenSlot({})?.id, 'FL_sidewall');
    expect(plan.firstOpenSlot({'FL_sidewall': 1})?.id, 'FL_tread');
    expect(
      plan.firstOpenSlot({'FL_sidewall': 0, 'FL_tread': 2})?.id,
      'FL_sidewall',
    );
    expect(plan.firstOpenSlot({for (final s in plan.slots) s.id: 1}), isNull);
  });

  test('slotById returns null for unknown or garbage ids', () {
    final plan = ShotPlan.standard();
    expect(plan.slotById('RR_tread')?.position, TyrePosition.rr);
    expect(plan.slotById('nope'), isNull);
    expect(plan.slotById(''), isNull);
  });

  test('a custom plan is data-driven', () {
    const plan = ShotPlan([
      ShotSlot(
        position: TyrePosition.spare,
        kind: TyreShotKind.tread,
        minShots: 2,
      ),
    ]);
    expect(plan.requiredPhotoCount, 2);
    expect(plan.firstOpenSlot({'SPARE_tread': 1})?.id, 'SPARE_tread');
    expect(plan.firstOpenSlot({'SPARE_tread': 2}), isNull);
  });
}
