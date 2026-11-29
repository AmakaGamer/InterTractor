import 'package:flutter/material.dart';

import '../l10n/strings.dart';
import '../models/models.dart';
import '../theme/rodi_theme.dart';
import 'traffic_light.dart';
import 'tyre_code_breakdown.dart';

String positionLabel(TyrePosition p) => switch (p) {
  TyrePosition.fl => Strings.tyreDi,
  TyrePosition.fr => Strings.tyreDd,
  TyrePosition.rr => Strings.tyreTd,
  TyrePosition.rl => Strings.tyreTi,
  _ => p.wire.isEmpty ? '?' : p.wire,
};

/// Two-letter code of a wheel (DI / DD / TI / TD), the big label of a review row.
String positionShort(TyrePosition p) => switch (p) {
  TyrePosition.fl => Strings.posFlShort,
  TyrePosition.fr => Strings.posFrShort,
  TyrePosition.rr => Strings.posRrShort,
  TyrePosition.rl => Strings.posRlShort,
  _ => p.wire.isEmpty ? '?' : p.wire,
};

/// Spanish text for a known flag code; unknown codes fall back to a generic notice (raw codes are jargon).
String flagLabel(Flag f) => switch (f.code) {
  'glare' => Strings.flagGlare,
  'near_threshold' => Strings.flagNearThreshold,
  'mock_data' => Strings.flagMockData,
  _ => Strings.flagOther,
};

/// Subtle origin tag; auto results show nothing.
String? originLabel(Origin o) => switch (o) {
  Origin.manual => Strings.originManual,
  Origin.mock => Strings.originMock,
  _ => null,
};

/// Why a result slot is still empty.
enum SlotProgress { empty, processing, failed }

/// State of a slot without a result yet, from the upload queue. Null (not given) behaves like processing.
class PendingSlot {
  const PendingSlot(this.progress, {this.onRetry});

  final SlotProgress progress;

  /// "Reintentar" for a failed upload.
  final VoidCallback? onRetry;
}

/// Small primary action (yellow) of a review row or damage card. 40 dp tall, but the touch target stays 48 dp.
ButtonStyle smallPrimaryStyle(BuildContext context) => FilledButton.styleFrom(
  minimumSize: const Size(48, 40),
  padding: const EdgeInsets.symmetric(horizontal: RodiSpace.m),
  shape: RoundedRectangleBorder(
    borderRadius: BorderRadius.circular(RodiRadius.s),
  ),
  tapTargetSize: MaterialTapTargetSize.padded,
  textStyle: Theme.of(
    context,
  ).textTheme.labelLarge?.copyWith(fontSize: 14, fontWeight: FontWeight.w800),
);

/// Small secondary action: soft fill, no outline.
ButtonStyle smallSecondaryStyle(
  BuildContext context, {
  Color background = RodiColors.mist,
}) => OutlinedButton.styleFrom(
  backgroundColor: background,
  foregroundColor: RodiColors.ink,
  minimumSize: const Size(48, 40),
  padding: const EdgeInsets.symmetric(horizontal: RodiSpace.m),
  shape: RoundedRectangleBorder(
    borderRadius: BorderRadius.circular(RodiRadius.s),
  ),
  side: BorderSide.none,
  tapTargetSize: MaterialTapTargetSize.padded,
  textStyle: Theme.of(
    context,
  ).textTheme.labelLarge?.copyWith(fontSize: 14, fontWeight: FontWeight.w800),
);

class _PlaceholderBar extends StatelessWidget {
  const _PlaceholderBar({required this.widthFactor});

  final double widthFactor;

  @override
  Widget build(BuildContext context) => FractionallySizedBox(
    alignment: Alignment.centerLeft,
    widthFactor: widthFactor,
    child: Container(
      height: 10,
      decoration: BoxDecoration(
        color: RodiColors.mist,
        borderRadius: BorderRadius.circular(RodiRadius.s / 2),
      ),
    ),
  );
}

/// What is wrong with one half of a tyre and what the receptionist can do about it.
class _Fix {
  const _Fix({
    required this.reason,
    required this.reasonKey,
    required this.actions,
    this.extra,
    this.extraKey,
  });

  final String reason;
  final Key? reasonKey;
  final List<Widget> actions;

  /// Second, quieter line (what the model read, when it could not decode it).
  final String? extra;
  final Key? extraKey;
}

/// One tyre as a compact review row (UI v2): wheel code + average depth, size line, the three zone depths with
/// the worst in bold and a status badge. Rows that need action show an inline fix box with the reason and the
/// actions; tapping the row opens the full breakdown. Data + callbacks only (no API calls).
class TyreCard extends StatefulWidget {
  const TyreCard({
    super.key,
    required this.tyre,
    this.onEnterTyreCode,
    this.onEnterDepths,
    this.sidewallPending,
    this.treadPending,
    this.initiallyExpanded = false,
  });

  final TyreInspection tyre;

  /// Queue state of a slot that has no result yet (keys `sidewall-*` / `tread-*`).
  final PendingSlot? sidewallPending;
  final PendingSlot? treadPending;
  final VoidCallback? onEnterTyreCode;
  final VoidCallback? onEnterDepths;

  /// Starts with the full breakdown open (the row key is `tyreToggle-<FL|FR|RL|RR>`).
  final bool initiallyExpanded;

  @override
  State<TyreCard> createState() => _TyreCardState();
}

class _TyreCardState extends State<TyreCard> {
  late bool _open = widget.initiallyExpanded;

  TyreInspection get _t => widget.tyre;

  // ---- what needs fixing ---------------------------------------------------------------------------------

  _Fix? _pendingFix(
    String prefix,
    PendingSlot? pending,
    VoidCallback? onEnter,
  ) {
    if (pending == null || pending.progress == SlotProgress.processing) {
      return null;
    }
    final failed = pending.progress == SlotProgress.failed;
    final canRetry = failed && pending.onRetry != null;
    return _Fix(
      reason: failed ? Strings.uploadFailed : Strings.noPhoto,
      reasonKey: Key('$prefix-pending-text'),
      actions: [
        if (canRetry)
          _FixButton(
            key: Key('$prefix-retry'),
            icon: Icons.refresh_rounded,
            label: Strings.retry,
            primary: true,
            onPressed: pending.onRetry,
          ),
        if (onEnter != null)
          _FixButton(
            key: Key('$prefix-manual'),
            icon: Icons.edit_rounded,
            label: Strings.enterManuallyBtn,
            primary: !canRetry,
            onPressed: onEnter,
          ),
      ],
    );
  }

  /// Flag texts that are a reason to double-check (the "simulated data" notice is not one).
  String _flagReasons(List<Flag> flags, String fallback) {
    final labels = <String>{
      for (final f in flags)
        if (f.code != 'mock_data') flagLabel(f),
    };
    return labels.isEmpty ? fallback : labels.join(' · ');
  }

  _Fix? _sidewallFix() {
    final r = _t.sidewall;
    if (r == null) {
      return _pendingFix(
        'sidewall',
        widget.sidewallPending,
        widget.onEnterTyreCode,
      );
    }
    final spec = r.spec;
    final decoded = spec != null && hasDecodedField(spec);
    final code = spec?.normalized;
    final sizeRead = decoded && code != null && code.isNotEmpty;
    if (!decoded || !sizeRead || r.status.needsManualEntry) {
      final raw = spec?.raw.trim() ?? '';
      final reason = (r.reason ?? '').isNotEmpty
          ? r.reason!
          : Strings.enterManually;
      return _Fix(
        reason: reason,
        reasonKey: null,
        extra: !sizeRead && raw.isNotEmpty
            ? '${Strings.rawTextLabel}: $raw'
            : null,
        extraKey: const Key('rawSidewallText'),
        actions: [
          if (widget.onEnterTyreCode != null)
            _FixButton(
              key: const Key('enterTyreCode'),
              icon: Icons.edit_rounded,
              label: Strings.enterManuallyBtn,
              primary: true,
              onPressed: widget.onEnterTyreCode,
            ),
        ],
      );
    }
    if (r.needsVerification) {
      return _Fix(
        reason: _flagReasons(r.flags, Strings.checkReading),
        reasonKey: null,
        actions: [
          if (widget.onEnterTyreCode != null)
            _FixButton(
              key: const Key('editTyreCode'),
              icon: Icons.edit_rounded,
              label: Strings.edit,
              primary: true,
              onPressed: widget.onEnterTyreCode,
            ),
        ],
      );
    }
    return null;
  }

  _Fix? _treadFix() {
    final r = _t.tread;
    if (r == null) {
      return _pendingFix('tread', widget.treadPending, widget.onEnterDepths);
    }
    if (r.status.needsManualEntry) {
      return _Fix(
        reason: (r.reason ?? '').isNotEmpty ? r.reason! : Strings.notMeasured,
        reasonKey: null,
        actions: [
          if (widget.onEnterDepths != null)
            _FixButton(
              key: const Key('enterDepths'),
              icon: Icons.edit_rounded,
              label: Strings.enterManuallyBtn,
              primary: true,
              onPressed: widget.onEnterDepths,
            ),
        ],
      );
    }
    if (r.needsVerification) {
      return _Fix(
        reason: _flagReasons(r.flags, Strings.checkDepth),
        reasonKey: null,
        actions: [
          if (widget.onEnterDepths != null)
            _FixButton(
              key: const Key('editDepths'),
              icon: Icons.edit_rounded,
              label: Strings.edit,
              primary: true,
              onPressed: widget.onEnterDepths,
            ),
        ],
      );
    }
    return null;
  }

  // ---- row pieces ----------------------------------------------------------------------------------------

  static bool _depthUsable(ZoneDepth? z) =>
      z != null && !z.status.needsManualEntry && z.depthMm != null;

  double? _average(TreadResult r) {
    final mean = r.meanMm;
    if (mean != null) return mean;
    final values = [
      for (final z in r.zones)
        if (_depthUsable(z)) z.depthMm!,
    ];
    if (values.isEmpty) return null;
    return values.reduce((a, b) => a + b) / values.length;
  }

  StatusBadge _badge() {
    final r = _t.tread;
    if (r == null) {
      return switch (widget.treadPending?.progress) {
        SlotProgress.failed => const StatusBadge(
          label: Strings.uploadFailed,
          icon: Icons.error_rounded,
          color: RodiColors.illegal,
          onColor: RodiColors.white,
        ),
        SlotProgress.empty => const StatusBadge(
          label: Strings.noPhoto,
          icon: Icons.no_photography_rounded,
          color: RodiColors.unknown,
          onColor: RodiColors.white,
        ),
        _ => const StatusBadge(
          label: Strings.uploadProcessing,
          icon: Icons.hourglass_top_rounded,
          color: RodiColors.unknown,
          onColor: RodiColors.white,
        ),
      };
    }
    return StatusBadge.category(r.status.needsManualEntry ? null : r.category);
  }

  Widget _sizeLine(BuildContext context) {
    final text = Theme.of(context).textTheme;
    final r = _t.sidewall;
    if (r == null) {
      final p = widget.sidewallPending?.progress;
      if (p == null || p == SlotProgress.processing) {
        return Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(Strings.noResultYet, style: text.bodySmall),
            const SizedBox(height: RodiSpace.xs + 2),
            const _PlaceholderBar(widthFactor: 0.6),
          ],
        );
      }
      return _unread(text);
    }
    final code = r.spec?.normalized;
    if (r.spec != null &&
        hasDecodedField(r.spec) &&
        code != null &&
        code.isNotEmpty) {
      return Text(
        code,
        key: const Key('tyreCodeText'),
        style: text.titleMedium,
      );
    }
    return _unread(text);
  }

  Widget _unread(TextTheme text) => Text(
    Strings.sizeUnread,
    key: const Key('sizeNotRead'),
    style: text.titleMedium?.copyWith(color: RodiColors.changeInk),
  );

  Widget _zonesLine(BuildContext context) {
    final text = Theme.of(context).textTheme;
    final r = _t.tread;
    final muted = text.bodySmall!.copyWith(fontFeatures: tabularFigures);
    if (r == null) {
      final p = widget.treadPending?.progress;
      if (p == null || p == SlotProgress.processing) {
        return const Padding(
          padding: EdgeInsets.only(top: RodiSpace.xs + 2),
          child: _PlaceholderBar(widthFactor: 0.45),
        );
      }
      return Text(Strings.notMeasured, style: muted);
    }
    if (r.status.needsManualEntry) {
      return Text(Strings.notMeasured, style: muted);
    }
    final depths = [
      for (final zone in [TreadZone.inner, TreadZone.centre, TreadZone.outer])
        () {
          final z = r.zoneOf(zone);
          return _depthUsable(z) ? z!.depthMm : null;
        }(),
    ];
    final measured = depths.whereType<double>();
    final worst = measured.isEmpty ? null : measured.reduce(_min);
    final age = _t.sidewall?.spec?.dot?.ageYears;
    final bold = muted.copyWith(
      color: RodiColors.ink,
      fontWeight: FontWeight.w800,
    );
    return Text.rich(
      TextSpan(
        style: muted,
        children: [
          for (var i = 0; i < depths.length; i++) ...[
            if (i > 0) const TextSpan(text: ' · '),
            TextSpan(
              text: depths[i] == null ? '–' : formatMmNum(depths[i]!),
              style: depths[i] != null && depths[i] == worst ? bold : null,
            ),
          ],
          const TextSpan(text: ' mm'),
          if (age != null && age >= 0)
            TextSpan(text: ' · ${Strings.ageYears(age.floor())}'),
        ],
      ),
    );
  }

  static double _min(double a, double b) => a < b ? a : b;

  // ---- detail (open row) ---------------------------------------------------------------------------------

  bool get _sidewallDetail {
    final r = _t.sidewall;
    return r != null && r.spec != null && hasDecodedField(r.spec);
  }

  bool get _treadDetail {
    final r = _t.tread;
    return r != null && !r.status.needsManualEntry;
  }

  Widget _detail(BuildContext context, _Fix? swFix, _Fix? trFix) {
    final text = Theme.of(context).textTheme;
    final sw = _t.sidewall;
    final tr = _t.tread;
    return Padding(
      padding: const EdgeInsets.fromLTRB(
        RodiSpace.l,
        0,
        RodiSpace.l,
        RodiSpace.l,
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          const Divider(height: RodiSpace.l),
          if (_sidewallDetail) ...[
            TyreCodeBreakdown(
              spec: sw!.spec!,
              fieldConfidence: sw.fieldConfidence,
            ),
            const SizedBox(height: RodiSpace.xs),
            _Badges(
              needsVerification: sw.needsVerification,
              origin: sw.origin,
              flags: sw.flags,
            ),
            if (swFix == null && widget.onEnterTyreCode != null)
              TextButton.icon(
                key: const Key('editTyreCode'),
                onPressed: widget.onEnterTyreCode,
                icon: const Icon(Icons.edit, size: 16),
                label: const Text(Strings.edit),
              ),
          ],
          if (_sidewallDetail && _treadDetail)
            const Divider(height: RodiSpace.xl),
          if (_treadDetail) ...[
            Text(Strings.treadSection, style: text.titleSmall),
            const SizedBox(height: RodiSpace.s),
            for (final (zone, label) in _zones)
              _ZoneRow(label: label, zone: tr!.zoneOf(zone)),
            const SizedBox(height: RodiSpace.xs),
            _Badges(
              needsVerification: tr!.needsVerification,
              origin: tr.origin,
              flags: tr.flags,
            ),
            if (trFix == null && widget.onEnterDepths != null)
              TextButton.icon(
                key: const Key('editDepths'),
                onPressed: widget.onEnterDepths,
                icon: const Icon(Icons.edit, size: 16),
                label: const Text(Strings.edit),
              ),
          ],
        ],
      ),
    );
  }

  static const _zones = [
    (TreadZone.inner, Strings.depthInner),
    (TreadZone.centre, Strings.depthCentre),
    (TreadZone.outer, Strings.depthOuter),
  ];

  // ---- build ---------------------------------------------------------------------------------------------

  @override
  Widget build(BuildContext context) {
    final text = Theme.of(context).textTheme;
    final swFix = _sidewallFix();
    final trFix = _treadFix();
    final hasDetail = _sidewallDetail || _treadDetail;
    final tr = _t.tread;
    final avg = tr == null || tr.status.needsManualEntry ? null : _average(tr);
    final badge = _badge();
    final fixes = [?swFix, ?trFix];
    final label = [
      positionLabel(_t.position),
      if (avg != null) formatMm(avg),
      badge.label,
    ].join(', ');

    final header = Padding(
      padding: const EdgeInsets.fromLTRB(
        RodiSpace.l,
        RodiSpace.m,
        RodiSpace.m,
        RodiSpace.m,
      ),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          SizedBox(
            width: 52,
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(positionShort(_t.position), style: text.headlineSmall),
                const SizedBox(height: RodiSpace.xs),
                Text(
                  avg == null ? '–' : formatMm(avg),
                  style: text.bodySmall?.copyWith(fontFeatures: tabularFigures),
                ),
              ],
            ),
          ),
          const SizedBox(width: RodiSpace.m),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [_sizeLine(context), _zonesLine(context)],
            ),
          ),
          const SizedBox(width: RodiSpace.s),
          Row(
            mainAxisSize: MainAxisSize.min,
            children: [
              badge,
              if (hasDetail)
                AnimatedRotation(
                  turns: _open ? 0.5 : 0,
                  duration: RodiMotion.of(context, RodiMotion.base),
                  curve: RodiMotion.curve,
                  child: const Icon(
                    Icons.expand_more_rounded,
                    color: RodiColors.steel,
                  ),
                ),
            ],
          ),
        ],
      ),
    );

    return Card(
      clipBehavior: Clip.antiAlias,
      child: AnimatedSize(
        duration: RodiMotion.of(context, RodiMotion.base),
        curve: RodiMotion.curve,
        alignment: Alignment.topCenter,
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Semantics(
              button: hasDetail,
              label: label,
              hint: hasDetail
                  ? (_open ? Strings.hideDetails : Strings.showDetails)
                  : null,
              excludeSemantics: true,
              onTap: hasDetail ? () => setState(() => _open = !_open) : null,
              child: InkWell(
                key: Key('tyreToggle-${_t.position.wire}'),
                onTap: hasDetail ? () => setState(() => _open = !_open) : null,
                child: header,
              ),
            ),
            for (final f in fixes)
              Padding(
                padding: const EdgeInsets.fromLTRB(
                  RodiSpace.l + 52 + RodiSpace.m,
                  0,
                  RodiSpace.l,
                  RodiSpace.m,
                ),
                child: _FixBox(fix: f),
              ),
            if (_open && hasDetail) _detail(context, swFix, trFix),
          ],
        ),
      ),
    );
  }
}

/// Inline "what to do" box of a review row: orange-tinted, the reason and its actions.
class _FixBox extends StatelessWidget {
  const _FixBox({required this.fix});

  final _Fix fix;

  @override
  Widget build(BuildContext context) {
    final text = Theme.of(context).textTheme;
    final reasonStyle = text.bodyMedium?.copyWith(
      color: RodiColors.changeInk,
      fontWeight: FontWeight.w500,
      height: 1.3,
    );
    return Container(
      padding: const EdgeInsets.all(RodiSpace.s + 2),
      decoration: BoxDecoration(
        color: RodiColors.changeSoft,
        border: Border.all(color: RodiColors.changeLine, width: 1.5),
        borderRadius: BorderRadius.circular(RodiRadius.s),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              const Padding(
                padding: EdgeInsets.only(top: 1),
                child: Icon(
                  Icons.warning_amber_rounded,
                  size: 18,
                  color: RodiColors.changeInk,
                ),
              ),
              const SizedBox(width: RodiSpace.s),
              Expanded(
                child: Text(fix.reason, key: fix.reasonKey, style: reasonStyle),
              ),
            ],
          ),
          if (fix.extra != null)
            Padding(
              padding: const EdgeInsets.only(
                top: RodiSpace.xs,
                left: 18 + RodiSpace.s,
              ),
              child: Text(
                fix.extra!,
                key: fix.extraKey,
                maxLines: 2,
                overflow: TextOverflow.ellipsis,
                style: text.bodySmall?.copyWith(color: RodiColors.changeInk),
              ),
            ),
          if (fix.actions.isNotEmpty) ...[
            const SizedBox(height: RodiSpace.s),
            Wrap(
              spacing: RodiSpace.s,
              runSpacing: RodiSpace.xs,
              children: fix.actions,
            ),
          ],
        ],
      ),
    );
  }
}

/// Small action button inside a fix box; the first one is the yellow primary.
class _FixButton extends StatelessWidget {
  const _FixButton({
    super.key,
    required this.icon,
    required this.label,
    required this.primary,
    required this.onPressed,
  });

  final IconData icon;
  final String label;
  final bool primary;
  final VoidCallback? onPressed;

  @override
  Widget build(BuildContext context) => primary
      ? FilledButton.icon(
          onPressed: onPressed,
          icon: Icon(icon, size: 18),
          label: Text(label),
          style: smallPrimaryStyle(context),
        )
      : OutlinedButton.icon(
          onPressed: onPressed,
          icon: Icon(icon, size: 18),
          label: Text(label),
          style: smallSecondaryStyle(context, background: RodiColors.white),
        );
}

class _Badges extends StatelessWidget {
  const _Badges({
    required this.needsVerification,
    required this.origin,
    required this.flags,
  });

  final bool needsVerification;
  final Origin origin;
  final List<Flag> flags;

  @override
  Widget build(BuildContext context) {
    final originText = originLabel(origin);
    final labels = <String>{for (final f in flags) flagLabel(f)};
    return Wrap(
      spacing: RodiSpace.s,
      runSpacing: RodiSpace.xs,
      children: [
        if (needsVerification)
          const Chip(
            key: Key('verifyBadge'),
            avatar: Icon(
              Icons.error_outline,
              size: 16,
              color: RodiColors.changeInk,
            ),
            label: Text(Strings.needsVerification),
            side: BorderSide(color: RodiColors.changeLine),
            backgroundColor: RodiColors.changeSoft,
            visualDensity: VisualDensity.compact,
          ),
        if (originText != null)
          Chip(
            key: const Key('originBadge'),
            label: Text(originText),
            visualDensity: VisualDensity.compact,
          ),
        for (final l in labels)
          Chip(label: Text(l), visualDensity: VisualDensity.compact),
      ],
    );
  }
}

class _ZoneRow extends StatelessWidget {
  const _ZoneRow({required this.label, required this.zone});

  final String label;
  final ZoneDepth? zone;

  @override
  Widget build(BuildContext context) {
    final z = zone;
    final mm = (z == null || z.status.needsManualEntry) ? null : z.depthMm;
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: RodiSpace.xs),
      child: Row(
        children: [
          Expanded(child: Text(label)),
          Text(
            mm == null ? Strings.notMeasured : formatMm(mm),
            style: Theme.of(
              context,
            ).textTheme.titleSmall?.copyWith(fontFeatures: tabularFigures),
          ),
          const SizedBox(width: RodiSpace.s),
          if (mm != null)
            Icon(
              categoryIcon(z!.category),
              size: 16,
              color: categoryInk(z.category),
            ),
        ],
      ),
    );
  }
}
