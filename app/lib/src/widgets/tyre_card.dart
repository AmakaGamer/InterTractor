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

class _Pending extends StatelessWidget {
  const _Pending({
    required this.pending,
    required this.onEnter,
    required this.prefix,
  });

  final PendingSlot? pending;
  final VoidCallback? onEnter;
  final String prefix;

  @override
  Widget build(BuildContext context) {
    final p = pending;
    if (p == null || p.progress == SlotProgress.processing) {
      // Calm placeholder instead of a spinner: the row keeps its height, so the card does not jump when the
      // result arrives.
      return Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              const Icon(
                Icons.hourglass_top,
                size: 16,
                color: RodiColors.steel,
              ),
              const SizedBox(width: RodiSpace.s),
              Text(
                Strings.noResultYet,
                style: Theme.of(context).textTheme.bodySmall,
              ),
            ],
          ),
          const SizedBox(height: RodiSpace.s),
          const _PlaceholderBar(widthFactor: 0.6),
          const SizedBox(height: RodiSpace.xs + 2),
          const _PlaceholderBar(widthFactor: 0.4),
        ],
      );
    }
    final failed = p.progress == SlotProgress.failed;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Row(
          children: [
            Icon(
              failed ? Icons.error : Icons.no_photography,
              size: 18,
              color: failed ? RodiColors.danger : RodiColors.steel,
            ),
            const SizedBox(width: RodiSpace.s),
            Text(
              failed ? Strings.uploadFailed : Strings.noPhoto,
              key: Key('$prefix-pending-text'),
              style: Theme.of(context).textTheme.titleSmall,
            ),
          ],
        ),
        Wrap(
          spacing: 8,
          children: [
            if (failed && p.onRetry != null)
              FilledButton.icon(
                key: Key('$prefix-retry'),
                onPressed: p.onRetry,
                icon: const Icon(Icons.refresh),
                label: const Text(Strings.retry),
                style: FilledButton.styleFrom(minimumSize: const Size(48, 48)),
              ),
            if (onEnter != null)
              TextButton.icon(
                key: Key('$prefix-manual'),
                onPressed: onEnter,
                icon: const Icon(Icons.edit),
                label: const Text(Strings.enterManuallyBtn),
                style: TextButton.styleFrom(minimumSize: const Size(48, 48)),
              ),
          ],
        ),
      ],
    );
  }
}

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

/// One tyre: size/DOT and three zone depths with traffic light. Data + callbacks only (no API calls).
class TyreCard extends StatelessWidget {
  const TyreCard({
    super.key,
    required this.tyre,
    this.onEnterTyreCode,
    this.onEnterDepths,
    this.sidewallPending,
    this.treadPending,
  });

  final TyreInspection tyre;

  /// Queue state of a slot that has no result yet (keys `sidewall-*` / `tread-*`).
  final PendingSlot? sidewallPending;
  final PendingSlot? treadPending;
  final VoidCallback? onEnterTyreCode;
  final VoidCallback? onEnterDepths;

  @override
  Widget build(BuildContext context) => Card(
    child: Padding(
      padding: const EdgeInsets.all(RodiSpace.l),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(
            positionLabel(tyre.position),
            style: Theme.of(context).textTheme.titleMedium,
          ),
          const SizedBox(height: RodiSpace.m),
          _SidewallSection(
            result: tyre.sidewall,
            onEnter: onEnterTyreCode,
            pending: sidewallPending,
          ),
          const Divider(height: RodiSpace.xl),
          _TreadSection(
            result: tyre.tread,
            onEnter: onEnterDepths,
            pending: treadPending,
          ),
        ],
      ),
    ),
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
              color: RodiColors.change,
            ),
            label: Text(Strings.needsVerification),
            side: BorderSide(color: RodiColors.change),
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

class _Unmeasured extends StatelessWidget {
  const _Unmeasured({
    required this.reason,
    required this.onEnter,
    required this.buttonKey,
  });

  final String? reason;
  final VoidCallback? onEnter;
  final Key buttonKey;

  @override
  Widget build(BuildContext context) => Column(
    crossAxisAlignment: CrossAxisAlignment.start,
    children: [
      Row(
        children: [
          const Icon(Icons.help_outline, size: 18, color: RodiColors.unknown),
          const SizedBox(width: RodiSpace.s),
          Text(
            Strings.notMeasured,
            style: Theme.of(context).textTheme.titleSmall,
          ),
        ],
      ),
      if (reason != null && reason!.isNotEmpty)
        Text(reason!, style: Theme.of(context).textTheme.bodySmall),
      if (onEnter != null)
        TextButton.icon(
          key: buttonKey,
          onPressed: onEnter,
          icon: const Icon(Icons.edit),
          label: const Text(Strings.enterManuallyBtn),
        ),
    ],
  );
}

class _SidewallSection extends StatelessWidget {
  const _SidewallSection({
    required this.result,
    required this.onEnter,
    required this.pending,
  });

  final TyreCodeResult? result;
  final VoidCallback? onEnter;
  final PendingSlot? pending;

  @override
  Widget build(BuildContext context) {
    final r = result;
    if (r == null) {
      return _Pending(pending: pending, onEnter: onEnter, prefix: 'sidewall');
    }
    final spec = r.spec;
    // Nothing decoded (or an error/unmeasurable result): manual entry, as before.
    if (spec == null || !hasDecodedField(spec)) {
      return _Unmeasured(
        reason: r.reason,
        onEnter: onEnter,
        buttonKey: const Key('enterTyreCode'),
      );
    }
    final theme = Theme.of(context).textTheme;
    final code = spec.normalized;
    final sizeRead = code != null && code.isNotEmpty;
    final raw = spec.raw.trim();
    // A partial read (e.g. DOT only) still offers the manual-entry button with its usual key.
    final partial = r.status.needsManualEntry || !sizeRead;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        if (sizeRead)
          Text(code, key: const Key('tyreCodeText'), style: theme.titleLarge)
        else
          Text(
            Strings.sizeNotRead,
            key: const Key('sizeNotRead'),
            style: theme.titleMedium?.copyWith(color: RodiColors.unknown),
          ),
        const SizedBox(height: RodiSpace.s),
        TyreCodeBreakdown(spec: spec, fieldConfidence: r.fieldConfidence),
        // What the model saw, only when it could not be decoded: helps the receptionist type it in.
        if (!sizeRead && raw.isNotEmpty)
          Padding(
            padding: const EdgeInsets.only(top: RodiSpace.xs),
            child: Text(
              '${Strings.rawTextLabel}: $raw',
              key: const Key('rawSidewallText'),
              maxLines: 2,
              overflow: TextOverflow.ellipsis,
              style: theme.bodySmall?.copyWith(color: RodiColors.unknown),
            ),
          ),
        const SizedBox(height: RodiSpace.xs),
        _Badges(
          needsVerification: r.needsVerification,
          origin: r.origin,
          flags: r.flags,
        ),
        if (onEnter != null)
          TextButton.icon(
            key: Key(partial ? 'enterTyreCode' : 'editTyreCode'),
            onPressed: onEnter,
            icon: const Icon(Icons.edit, size: 16),
            label: Text(partial ? Strings.enterManuallyBtn : Strings.edit),
          ),
      ],
    );
  }
}

class _TreadSection extends StatelessWidget {
  const _TreadSection({
    required this.result,
    required this.onEnter,
    required this.pending,
  });

  final TreadResult? result;
  final VoidCallback? onEnter;
  final PendingSlot? pending;

  static const _zones = [
    (TreadZone.inner, Strings.depthInner),
    (TreadZone.centre, Strings.depthCentre),
    (TreadZone.outer, Strings.depthOuter),
  ];

  @override
  Widget build(BuildContext context) {
    final r = result;
    if (r == null) {
      return _Pending(pending: pending, onEnter: onEnter, prefix: 'tread');
    }
    if (r.status.needsManualEntry) {
      return _Unmeasured(
        reason: r.reason,
        onEnter: onEnter,
        buttonKey: const Key('enterDepths'),
      );
    }
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Row(
          children: [
            Expanded(
              child: Text(
                Strings.treadSection,
                style: Theme.of(context).textTheme.titleSmall,
              ),
            ),
            TrafficLight(category: r.category),
          ],
        ),
        const SizedBox(height: RodiSpace.s),
        for (final (zone, label) in _zones)
          _ZoneRow(label: label, zone: r.zoneOf(zone)),
        const SizedBox(height: RodiSpace.xs),
        _Badges(
          needsVerification: r.needsVerification,
          origin: r.origin,
          flags: r.flags,
        ),
        if (onEnter != null)
          TextButton.icon(
            key: const Key('editDepths'),
            onPressed: onEnter,
            icon: const Icon(Icons.edit, size: 16),
            label: const Text(Strings.edit),
          ),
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
              color: categoryColor(z.category),
            ),
        ],
      ),
    );
  }
}
