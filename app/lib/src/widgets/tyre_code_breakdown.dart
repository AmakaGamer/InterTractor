import 'package:flutter/material.dart';

import '../l10n/strings.dart';
import '../models/models.dart';
import '../theme/rodi_theme.dart';

/// Below this per-field confidence a decoded value gets a "Comprobar" mark. Same bar as the server's L2 `ok`
/// rule (D-030: confidence >= 0.55), so the app never looks surer than the backend.
const double kFieldCheckBelow = 0.55;

/// One row of the breakdown: the printed token, what it means, and how sure we are.
@immutable
class CodeField {
  const CodeField({
    required this.id,
    required this.label,
    this.value,
    this.meaning,
    this.check = false,
    this.accent = false,
  });

  /// Stable id used in widget keys (`codeField-<id>`).
  final String id;
  final String label;

  /// The token as printed on the tyre (`205`, `R`, `91`); null = not read.
  final String? value;
  final String? meaning;

  /// Decoded, but with low confidence: the receptionist should look at the tyre.
  final bool check;

  /// Highlighted like the DOT box on RODI's slide.
  final bool accent;

  bool get read => value != null;
}

String _fmtRim(double r) =>
    r == r.roundToDouble() ? r.toInt().toString() : r.toString();

String? _constructionMeaning(String? c) => switch (c?.toUpperCase()) {
  'R' => Strings.constructionRadial,
  'D' => Strings.constructionDiagonal,
  'B' => Strings.constructionBelted,
  _ => null,
};

/// Lowest confidence among [keys] that the server reported; null when it reported none of them.
double? _conf(Map<String, double> fc, List<String> keys) {
  double? low;
  for (final k in keys) {
    final v = fc[k];
    if (v != null && (low == null || v < low)) low = v;
  }
  return low;
}

/// The slide's seven fields for [spec]. Values come only from the server: a field it did not decode is shown as
/// not read, never filled in by the app.
List<CodeField> describeTyreCode(
  TyreSpec spec, {
  Map<String, double> fieldConfidence = const {},
}) {
  bool low(List<String> keys) {
    final c = _conf(fieldConfidence, keys);
    return c != null && c < kFieldCheckBelow;
  }

  final dot = spec.dot;
  final dotRead = dot != null && dot.week != null && dot.year != null;
  final age = dot?.ageYears;
  final construction = spec.construction;
  return [
    CodeField(
      id: 'width',
      label: Strings.fieldWidth,
      value: spec.widthMm?.toString(),
      meaning: spec.widthMm == null
          ? null
          : Strings.widthMeaning(spec.widthMm!),
      check: spec.widthMm != null && low(['width_mm']),
    ),
    CodeField(
      id: 'profile',
      label: Strings.fieldProfile,
      value: spec.aspectRatio?.toString(),
      meaning: spec.aspectRatio == null
          ? null
          : Strings.profileMeaning(spec.aspectRatio!),
      check: spec.aspectRatio != null && low(['aspect_ratio']),
    ),
    CodeField(
      id: 'construction',
      label: Strings.fieldConstruction,
      value: construction == null || construction.isEmpty ? null : construction,
      meaning: _constructionMeaning(construction),
      check: construction != null && low(['construction']),
    ),
    CodeField(
      id: 'rim',
      label: Strings.fieldRim,
      value: spec.rimIn == null ? null : _fmtRim(spec.rimIn!),
      meaning: spec.rimIn == null
          ? null
          : Strings.rimMeaning(_fmtRim(spec.rimIn!)),
      check: spec.rimIn != null && low(['rim_in']),
    ),
    CodeField(
      id: 'load',
      label: Strings.fieldLoad,
      value: spec.loadIndex?.toString(),
      meaning: spec.loadKg == null ? null : Strings.loadMeaning(spec.loadKg!),
      check: spec.loadIndex != null && low(['load_index']),
    ),
    CodeField(
      id: 'speed',
      label: Strings.fieldSpeed,
      value: spec.speedSymbol,
      meaning: spec.speedKmh == null
          ? null
          : Strings.speedMeaning(spec.speedKmh!),
      check: spec.speedSymbol != null && low(['speed_symbol']),
    ),
    CodeField(
      id: 'dot',
      label: Strings.fieldDot,
      // Printed as WWYY, like the last block of the DOT code.
      value: dotRead
          ? '${dot.week.toString().padLeft(2, '0')}${(dot.year! % 100).toString().padLeft(2, '0')}'
          : null,
      meaning: dotRead
          ? [
              Strings.dotMeaning(dot.week!, dot.year!),
              if (age != null && age >= 0) Strings.ageYears(age.floor()),
            ].join(': ')
          : null,
      check: dotRead && low(['dot.week', 'dot.year']),
      accent: true,
    ),
  ];
}

/// True when the server decoded at least one field worth showing.
/// A server-normalised code counts even if it sent no per-field values.
bool hasDecodedField(TyreSpec? spec) =>
    spec != null &&
    ((spec.normalized?.isNotEmpty ?? false) ||
        describeTyreCode(spec).any((f) => f.read));

/// Slide-style list: dark box with the printed token, then label and plain meaning.
class TyreCodeBreakdown extends StatelessWidget {
  const TyreCodeBreakdown({
    super.key,
    required this.spec,
    this.fieldConfidence = const {},
  });

  final TyreSpec spec;
  final Map<String, double> fieldConfidence;

  @override
  Widget build(BuildContext context) {
    final fields = describeTyreCode(spec, fieldConfidence: fieldConfidence);
    return Column(
      key: const Key('tyreCodeBreakdown'),
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        for (final f in fields)
          Padding(
            padding: const EdgeInsets.only(bottom: RodiSpace.xs),
            child: _FieldRow(field: f),
          ),
      ],
    );
  }
}

class _FieldRow extends StatelessWidget {
  const _FieldRow({required this.field});

  final CodeField field;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context).textTheme;
    final f = field;
    final Color boxColor;
    final Color textColor;
    if (!f.read) {
      boxColor = RodiColors.mist;
      textColor = RodiColors.unknown;
    } else if (f.accent) {
      boxColor = RodiColors.yellow;
      textColor = RodiColors.ink;
    } else {
      boxColor = RodiColors.ink;
      textColor = RodiColors.white;
    }
    final meaning = f.read ? f.meaning : Strings.fieldNotRead;
    return Semantics(
      label: [
        f.label,
        f.value ?? Strings.fieldNotRead,
        if (f.read && f.meaning != null) f.meaning!,
        if (f.check) Strings.fieldCheck,
      ].join(', '),
      excludeSemantics: true,
      child: Row(
        key: Key('codeField-${f.id}'),
        children: [
          Container(
            width: 60,
            height: 30,
            alignment: Alignment.center,
            decoration: BoxDecoration(
              color: boxColor,
              borderRadius: BorderRadius.circular(RodiRadius.s / 2),
              border: f.read ? null : Border.all(color: RodiColors.line),
            ),
            child: Text(
              f.value ?? '—',
              style: theme.titleSmall?.copyWith(
                color: textColor,
                fontWeight: FontWeight.w800,
                fontFeatures: const [FontFeature.tabularFigures()],
              ),
            ),
          ),
          const SizedBox(width: RodiSpace.m),
          Expanded(
            child: Text.rich(
              TextSpan(
                children: [
                  TextSpan(
                    text: f.label,
                    style: theme.bodyMedium?.copyWith(
                      fontWeight: FontWeight.w700,
                    ),
                  ),
                  if (meaning != null)
                    TextSpan(
                      text: '  $meaning',
                      style: theme.bodySmall?.copyWith(
                        color: f.read ? null : RodiColors.unknown,
                        fontStyle: f.read ? null : FontStyle.italic,
                      ),
                    ),
                ],
              ),
            ),
          ),
          if (f.check)
            const Padding(
              padding: EdgeInsets.only(left: RodiSpace.s),
              child: Row(
                mainAxisSize: MainAxisSize.min,
                children: [
                  Icon(Icons.error_outline, size: 16, color: RodiColors.change),
                  SizedBox(width: RodiSpace.xs),
                  Text(Strings.fieldCheck),
                ],
              ),
            ),
        ],
      ),
    );
  }
}
