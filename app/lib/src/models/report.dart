import 'enums.dart';
import 'json_helpers.dart';

/// Customer-report language (the server localises every text; the app never translates).
enum ReportLang implements WireEnum {
  es('es'),
  ca('ca');

  const ReportLang(this.wire);
  @override
  final String wire;
}

/// Traffic-light state of an axle or tyre as decided by the server. Unknown values never look "correct".
enum ReportState implements WireEnum {
  ok('ok'),
  plan('plan'),
  change('change'),
  illegal('illegal'),
  unmeasured('unmeasured'),
  unknown('');

  const ReportState(this.wire);
  @override
  final String wire;
  static ReportState parse(Object? raw) => enumFromWire(values, raw, unknown);
}

List<String> _strings(Object? v) => [
  if (v is List)
    for (final s in v)
      if (s is String) s,
];

/// Mirror of `rodi/report/viewmodel.py::TyreRow`.
class ReportTyreRow {
  const ReportTyreRow({
    required this.position,
    required this.positionLabel,
    required this.depthText,
    required this.state,
    required this.stateLabel,
    required this.reliabilityLabel,
    required this.needsVerification,
    required this.sizeText,
    required this.ageText,
    required this.unmeasuredText,
  });

  final TyrePosition position;
  final String positionLabel;

  /// "4,8 mm"; null when not measured (never invented).
  final String? depthText;
  final ReportState state;
  final String stateLabel;
  final String? reliabilityLabel;
  final bool needsVerification;
  final String sizeText;
  final String ageText;
  final String? unmeasuredText;

  factory ReportTyreRow.fromJson(Map<String, dynamic> json) => ReportTyreRow(
    position: TyrePosition.parse(json['position']),
    positionLabel: asString(json['position_label']) ?? '',
    depthText: asString(json['depth_text']),
    state: ReportState.parse(json['state']),
    stateLabel: asString(json['state_label']) ?? '',
    reliabilityLabel: asString(json['reliability_label']),
    needsVerification: asBool(json['needs_verification'], fallback: true),
    sizeText: asString(json['size_text']) ?? '',
    ageText: asString(json['age_text']) ?? '',
    unmeasuredText: asString(json['unmeasured_text']),
  );
}

/// Mirror of `AxleBlock`.
class ReportAxleBlock {
  const ReportAxleBlock({
    required this.axle,
    required this.title,
    required this.state,
    required this.stateLabel,
    required this.headline,
    required this.sentences,
    required this.positions,
    required this.needsVerification,
  });

  final String axle;
  final String title;
  final ReportState state;
  final String stateLabel;
  final String headline;
  final List<String> sentences;
  final List<TyrePosition> positions;
  final bool needsVerification;

  factory ReportAxleBlock.fromJson(Map<String, dynamic> json) =>
      ReportAxleBlock(
        axle: asString(json['axle']) ?? '',
        title: asString(json['title']) ?? '',
        state: ReportState.parse(json['state']),
        stateLabel: asString(json['state_label']) ?? '',
        headline: asString(json['headline']) ?? '',
        sentences: _strings(json['sentences']),
        positions: [
          for (final p in _strings(json['positions'])) TyrePosition.parse(p),
        ],
        needsVerification: asBool(json['needs_verification'], fallback: true),
      );
}

/// Mirror of `ReportView` (GET /inspections/{id}/report.json).
class ReportView {
  const ReportView({
    required this.lang,
    required this.title,
    required this.workshopName,
    required this.dateLabel,
    required this.dateText,
    required this.plateLabel,
    required this.plate,
    required this.isMock,
    required this.mockBanner,
    required this.recommendationTitle,
    required this.axles,
    required this.tyresTitle,
    required this.tyreColumns,
    required this.tyres,
    required this.notes,
    required this.legendTitle,
    required this.legend,
    required this.footer,
  });

  final String lang;
  final String title;
  final String workshopName;
  final String dateLabel;
  final String dateText;
  final String plateLabel;
  final String? plate;
  final bool isMock;
  final String? mockBanner;
  final String recommendationTitle;
  final List<ReportAxleBlock> axles;
  final String tyresTitle;
  final List<String> tyreColumns;
  final List<ReportTyreRow> tyres;
  final List<String> notes;
  final String legendTitle;
  final List<String> legend;
  final String footer;

  factory ReportView.fromJson(Map<String, dynamic> json) => ReportView(
    lang: asString(json['lang']) ?? '',
    title: asString(json['title']) ?? '',
    workshopName: asString(json['workshop_name']) ?? '',
    dateLabel: asString(json['date_label']) ?? '',
    dateText: asString(json['date_text']) ?? '',
    plateLabel: asString(json['plate_label']) ?? '',
    plate: asString(json['plate']),
    // A report that does not say it is real is treated as mock (honest default).
    isMock: asBool(json['is_mock'], fallback: true),
    mockBanner: asString(json['mock_banner']),
    recommendationTitle: asString(json['recommendation_title']) ?? '',
    axles: parseList(json['axles'], ReportAxleBlock.fromJson),
    tyresTitle: asString(json['tyres_title']) ?? '',
    tyreColumns: _strings(json['tyre_columns']),
    tyres: parseList(json['tyres'], ReportTyreRow.fromJson),
    notes: _strings(json['notes']),
    legendTitle: asString(json['legend_title']) ?? '',
    legend: _strings(json['legend']),
    footer: asString(json['footer']) ?? '',
  );
}

/// PDF bytes as downloaded plus a safe file name.
class ReportPdf {
  const ReportPdf({required this.filename, required this.bytes});

  final String filename;
  final List<int> bytes;
}
