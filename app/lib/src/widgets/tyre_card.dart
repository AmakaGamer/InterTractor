import 'package:flutter/material.dart';

import '../l10n/strings.dart';
import '../models/models.dart';
import 'traffic_light.dart';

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
      return const Row(
        children: [
          Icon(Icons.hourglass_top, size: 16),
          SizedBox(width: 8),
          Text(Strings.noResultYet),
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
              color: failed ? Colors.red.shade700 : null,
            ),
            const SizedBox(width: 8),
            Text(
              failed ? Strings.uploadFailed : Strings.noPhoto,
              key: Key('$prefix-pending-text'),
              style: const TextStyle(fontWeight: FontWeight.w600),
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
      padding: const EdgeInsets.all(12),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(
            positionLabel(tyre.position),
            style: Theme.of(context).textTheme.titleMedium,
          ),
          const SizedBox(height: 8),
          _SidewallSection(
            result: tyre.sidewall,
            onEnter: onEnterTyreCode,
            pending: sidewallPending,
          ),
          const Divider(height: 20),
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
      spacing: 6,
      runSpacing: 4,
      children: [
        if (needsVerification)
          const Chip(
            key: Key('verifyBadge'),
            avatar: Icon(Icons.error_outline, size: 16),
            label: Text(Strings.needsVerification),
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
      const Text(
        Strings.notMeasured,
        style: TextStyle(fontWeight: FontWeight.w600),
      ),
      if (reason != null && reason!.isNotEmpty) Text(reason!),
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
    final code = spec?.normalized ?? spec?.raw;
    if (r.status.needsManualEntry || code == null || code.isEmpty) {
      return _Unmeasured(
        reason: r.reason,
        onEnter: onEnter,
        buttonKey: const Key('enterTyreCode'),
      );
    }
    final dot = spec?.dot;
    final dotText = dot == null
        ? null
        : (dot.year != null && dot.week != null
              ? '${Strings.dotLabel}: ${dot.week.toString().padLeft(2, '0')}/${dot.year}'
              : Strings.dotUnknown);
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text(
          code,
          key: const Key('tyreCodeText'),
          style: Theme.of(context).textTheme.titleLarge,
        ),
        if (dotText != null) Text(dotText),
        const SizedBox(height: 4),
        _Badges(
          needsVerification: r.needsVerification,
          origin: r.origin,
          flags: r.flags,
        ),
        if (onEnter != null)
          TextButton.icon(
            key: const Key('editTyreCode'),
            onPressed: onEnter,
            icon: const Icon(Icons.edit, size: 16),
            label: const Text(Strings.edit),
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
        const SizedBox(height: 6),
        for (final (zone, label) in _zones)
          _ZoneRow(label: label, zone: r.zoneOf(zone)),
        const SizedBox(height: 4),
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
      padding: const EdgeInsets.symmetric(vertical: 2),
      child: Row(
        children: [
          Expanded(child: Text(label)),
          Text(
            mm == null ? Strings.notMeasured : formatMm(mm),
            style: const TextStyle(fontWeight: FontWeight.w600),
          ),
          const SizedBox(width: 8),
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
