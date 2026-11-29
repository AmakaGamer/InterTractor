import 'dart:convert';
import 'dart:io';

import 'package:rodi_vision/src/models/models.dart';

/// Intake JSON produced by the real backend (`build_intake_view` on a synthetic walk-around with 3
/// damages: one confirmed, one rejected (excluded, counted) and one pending).
Map<String, dynamic> intakeJson({bool signed = false}) =>
    jsonDecode(
          File(
            'test/fixtures/${signed ? 'intake_signed' : 'intake'}.json',
          ).readAsStringSync(),
        )
        as Map<String, dynamic>;

IntakeView intakeFixture({bool signed = false}) =>
    IntakeView.fromJson(intakeJson(signed: signed));
