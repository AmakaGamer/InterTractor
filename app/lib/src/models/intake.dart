import 'json_helpers.dart';

/// Row/pin status as decided by the server (`RowStatus`). Unknown never looks confirmed.
enum IntakeRowStatus implements WireEnum {
  confirmed('confirmed'),
  pending('pending'),
  unknown('');

  const IntakeRowStatus(this.wire);
  @override
  final String wire;
  static IntakeRowStatus parse(Object? raw) =>
      enumFromWire(values, raw, unknown);
}

/// Conformity state of the sheet (`SigState`). Unknown is treated as unsigned by the UI.
enum SignatureState implements WireEnum {
  unsigned('unsigned'),
  signed('signed'),
  stale('stale'),
  unknown('');

  const SignatureState(this.wire);
  @override
  final String wire;
  static SignatureState parse(Object? raw) =>
      enumFromWire(values, raw, unknown);
}

/// Mirror of `InfoField`; a null [value] is a blank line to fill by hand.
class IntakeInfoField {
  const IntakeInfoField({required this.label, required this.value});

  final String label;
  final String? value;

  factory IntakeInfoField.fromJson(Map<String, dynamic> json) =>
      IntakeInfoField(
        label: asString(json['label']) ?? '',
        value: asString(json['value']),
      );
}

/// Normalised frame box (0..1); mirror of `BBox`.
class IntakeBox {
  const IntakeBox({
    required this.x,
    required this.y,
    required this.w,
    required this.h,
  });

  final double x;
  final double y;
  final double w;
  final double h;

  /// Null unless all four numbers are present (never a made-up box).
  static IntakeBox? tryParse(Object? raw) {
    final m = asMap(raw);
    if (m == null) return null;
    final x = asDouble(m['x']);
    final y = asDouble(m['y']);
    final w = asDouble(m['w']);
    final h = asDouble(m['h']);
    if (x == null || y == null || w == null || h == null) return null;
    return IntakeBox(x: x, y: y, w: w, h: h);
  }
}

/// Mirror of `Pin`: x 0 = left of the car .. 1 = right, y 0 = front .. 1 = rear.
class IntakePin {
  const IntakePin({
    required this.number,
    required this.x,
    required this.y,
    required this.status,
  });

  final int number;
  final double x;
  final double y;
  final IntakeRowStatus status;

  factory IntakePin.fromJson(Map<String, dynamic> json) => IntakePin(
    number: asInt(json['number']) ?? 0,
    x: asDouble(json['x']) ?? 0,
    y: asDouble(json['y']) ?? 0,
    status: IntakeRowStatus.parse(json['status']),
  );
}

/// Mirror of `IntakeRow`. Every text is already Spanish from the server.
class IntakeRow {
  const IntakeRow({
    required this.number,
    required this.damageId,
    required this.zoneText,
    required this.damageText,
    required this.status,
    required this.statusLabel,
    required this.description,
    required this.severityText,
    required this.reliabilityText,
    required this.seenText,
    required this.pendingExplain,
    required this.reviewNote,
    required this.overviewRef,
    required this.cropRef,
    required this.bbox,
    required this.hasPin,
  });

  final int number;
  final String damageId;
  final String zoneText;
  final String damageText;
  final IntakeRowStatus status;
  final String statusLabel;
  final String description;
  final String? severityText;
  final String reliabilityText;
  final String? seenText;
  final String? pendingExplain;
  final String? reviewNote;
  final String? overviewRef;
  final String? cropRef;
  final IntakeBox? bbox;
  final bool hasPin;

  factory IntakeRow.fromJson(Map<String, dynamic> json) => IntakeRow(
    number: asInt(json['number']) ?? 0,
    damageId: asString(json['damage_id']) ?? '',
    zoneText: asString(json['zone_text']) ?? '',
    damageText: asString(json['damage_text']) ?? '',
    status: IntakeRowStatus.parse(json['status']),
    statusLabel: asString(json['status_label']) ?? '',
    description: asString(json['description']) ?? '',
    severityText: asString(json['severity_text']),
    reliabilityText: asString(json['reliability_text']) ?? '',
    seenText: asString(json['seen_text']),
    pendingExplain: asString(json['pending_explain']),
    reviewNote: asString(json['review_note']),
    overviewRef: asString(json['overview_ref']),
    cropRef: asString(json['crop_ref']),
    bbox: IntakeBox.tryParse(json['bbox']),
    hasPin: asBool(json['has_pin']),
  );
}

/// Mirror of `ConformityBlock` (never carries signature bytes).
class IntakeConformity {
  const IntakeConformity({
    required this.state,
    required this.stateText,
    required this.needsPendingTick,
    required this.acceptedPending,
    required this.customerName,
    required this.receptionistName,
    required this.observations,
    required this.signedAtText,
  });

  final SignatureState state;
  final String? stateText;
  final bool needsPendingTick;
  final bool acceptedPending;
  final String? customerName;
  final String? receptionistName;
  final String? observations;
  final String? signedAtText;

  factory IntakeConformity.fromJson(Map<String, dynamic> json) =>
      IntakeConformity(
        state: SignatureState.parse(json['state']),
        stateText: asString(json['state_text']),
        needsPendingTick: asBool(json['needs_pending_tick']),
        acceptedPending: asBool(json['accepted_pending']),
        customerName: asString(json['customer_name']),
        receptionistName: asString(json['receptionist_name']),
        observations: asString(json['observations']),
        signedAtText: asString(json['signed_at_text']),
      );
}

/// Mirror of `IntakeView` (GET /inspections/{id}/intake.json).
class IntakeView {
  const IntakeView({
    required this.title,
    required this.workshopName,
    required this.dateText,
    required this.plate,
    required this.fields,
    required this.isMock,
    required this.mockBanner,
    required this.summary,
    required this.inconclusiveNote,
    required this.rows,
    required this.pins,
    required this.heroRef,
    required this.cleanLine,
    required this.unseenLine,
    required this.discardedLine,
    this.discardedCount = 0,
    required this.noPinNote,
    required this.conformity,
    required this.sheetFingerprint,
    required this.footer,
  });

  final String title;
  final String workshopName;
  final String dateText;
  final String? plate;
  final List<IntakeInfoField> fields;
  final bool isMock;
  final String? mockBanner;
  final String summary;
  final String? inconclusiveNote;
  final List<IntakeRow> rows;
  final List<IntakePin> pins;
  final String? heroRef;
  final String? cleanLine;
  final String? unseenLine;
  final String? discardedLine;
  final int discardedCount;
  final String? noPinNote;
  final IntakeConformity conformity;
  final String sheetFingerprint;
  final String footer;

  /// Rows still waiting for verification.
  int get pendingCount =>
      rows.where((r) => r.status != IntakeRowStatus.confirmed).length;

  factory IntakeView.fromJson(Map<String, dynamic> json) => IntakeView(
    title: asString(json['title']) ?? '',
    workshopName: asString(json['workshop_name']) ?? '',
    dateText: asString(json['date_text']) ?? '',
    plate: asString(json['plate']),
    fields: parseList(json['fields'], IntakeInfoField.fromJson),
    // A sheet that does not say it is real is treated as mock (honest default).
    isMock: asBool(json['is_mock'], fallback: true),
    mockBanner: asString(json['mock_banner']),
    summary: asString(json['summary']) ?? '',
    inconclusiveNote: asString(json['inconclusive_note']),
    rows: parseList(json['rows'], IntakeRow.fromJson),
    pins: parseList(json['pins'], IntakePin.fromJson),
    heroRef: asString(json['hero_ref']),
    cleanLine: asString(json['clean_line']),
    unseenLine: asString(json['unseen_line']),
    discardedLine: asString(json['discarded_line']),
    discardedCount: _count(json['discarded_count']),
    noPinNote: asString(json['no_pin_note']),
    conformity: IntakeConformity.fromJson(
      asMap(json['conformity']) ?? const {},
    ),
    sheetFingerprint: asString(json['sheet_fingerprint']) ?? '',
    footer: asString(json['footer']) ?? '',
  );
}

int _count(Object? v) {
  final n = v is num ? v.toInt() : (v is String ? int.tryParse(v.trim()) : null);
  return n == null || n < 0 ? 0 : n;
}

/// GET/PUT /inspections/{id}/conformity. [valid] false means the sheet changed after signing.
class ConformityState {
  const ConformityState({
    required this.signed,
    required this.valid,
    required this.signedAtText,
    required this.customerName,
    required this.receptionistName,
    required this.observations,
    required this.needsPendingTick,
    this.acceptedPending = false,
  });

  final bool signed;
  final bool valid;
  final String? signedAtText;
  final String? customerName;
  final String? receptionistName;
  final String? observations;
  final bool needsPendingTick;
  final bool acceptedPending;

  /// Signed and still matching the current sheet.
  bool get isValidSignature => signed && valid;

  factory ConformityState.fromJson(Map<String, dynamic> json) =>
      ConformityState(
        signed: asBool(json['signed']),
        valid: asBool(json['valid']),
        signedAtText: asString(json['signed_at_text']),
        customerName: asString(json['customer_name']),
        receptionistName: asString(json['receptionist_name']),
        observations: asString(json['observations']),
        needsPendingTick: asBool(json['needs_pending_tick']),
        acceptedPending: asBool(json['accepted_pending']),
      );
}

/// Intake sheet PDF bytes with a safe file name.
class IntakePdf {
  const IntakePdf({required this.filename, required this.bytes});

  final String filename;
  final List<int> bytes;
}
