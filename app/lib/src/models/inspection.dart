import 'enums.dart';
import 'json_helpers.dart';
import 'tread.dart';
import 'tyre_code.dart';
import 'walkaround.dart';

/// Vehicle data typed by the receptionist (all optional).
class Vehicle {
  const Vehicle({this.plate, this.makeModel});

  final String? plate;
  final String? makeModel;

  bool get isEmpty => (plate ?? '').isEmpty && (makeModel ?? '').isEmpty;

  factory Vehicle.fromJson(Map<String, dynamic> json) => Vehicle(
    plate: asString(json['plate']),
    makeModel: asString(json['make_model']),
  );

  Map<String, dynamic> toJson() => {
    if (plate != null && plate!.isNotEmpty) 'plate': plate,
    if (makeModel != null && makeModel!.isNotEmpty) 'make_model': makeModel,
  };
}

/// Sidewall + tread result slots of one tyre; a null slot means "not processed yet".
class TyreInspection {
  const TyreInspection({required this.position, this.sidewall, this.tread});

  final TyrePosition position;
  final TyreCodeResult? sidewall;
  final TreadResult? tread;

  factory TyreInspection.fromJson(Map<String, dynamic> json) {
    final sidewall = asMap(json['sidewall']);
    final tread = asMap(json['tread']);
    return TyreInspection(
      position: TyrePosition.parse(json['position']),
      sidewall: sidewall == null ? null : TyreCodeResult.fromJson(sidewall),
      tread: tread == null ? null : TreadResult.fromJson(tread),
    );
  }
}

/// The whole check-in record (`Inspection`). Recommendations are ignored in M1 (L4).
class Inspection {
  const Inspection({
    required this.inspectionId,
    required this.vehicle,
    required this.tyres,
    this.kind,
    this.walkaround,
  });

  final String inspectionId;
  final Vehicle vehicle;
  final List<TyreInspection> tyres;
  final String? kind;
  final WalkaroundResult? walkaround;

  TyreInspection? tyre(TyrePosition position) {
    for (final t in tyres) {
      if (t.position == position) return t;
    }
    return null;
  }

  factory Inspection.fromJson(Map<String, dynamic> json) {
    final walkaround = asMap(json['walkaround']);
    return Inspection(
      inspectionId: asString(json['inspection_id']) ?? '',
      vehicle: Vehicle.fromJson(asMap(json['vehicle']) ?? const {}),
      tyres: parseList(json['tyres'], TyreInspection.fromJson),
      kind: asString(json['kind']),
      walkaround: walkaround == null
          ? null
          : WalkaroundResult.fromJson(walkaround),
    );
  }
}
