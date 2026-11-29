import 'package:flutter/material.dart';

import '../api/api_client.dart';
import '../api/rodi_api.dart';
import '../l10n/strings.dart';
import '../models/models.dart';
import '../theme/rodi_theme.dart';
import '../widgets/damage_plan.dart';
import '../widgets/report_status.dart';
import '../widgets/sheet_action_bar.dart';
import '../widgets/tyre_loader.dart';

/// Check-in vs check-out (L5 extra): new damages first (what matters at hand-over), then the known ones.
/// The headline is the result; new damages are red on the same plan as the sheet, known ones grey.
class DiffScreen extends StatefulWidget {
  const DiffScreen({
    super.key,
    required this.api,
    required this.checkOutId,
    required this.checkInId,
  });

  final RodiApi api;
  final String checkOutId;
  final String checkInId;

  @override
  State<DiffScreen> createState() => _DiffScreenState();
}

class _DiffData {
  const _DiffData(this.diff, this.byId, this.outPins, this.inPins);
  final WalkaroundDiff diff;
  final Map<String, DamageItem> byId;

  /// Pins per damage id from each walk-around's intake sheet (empty when that sheet is not available).
  final Map<String, IntakePin> outPins;
  final Map<String, IntakePin> inPins;
}

/// Pin of every damage that has one on [sheet], by damage id.
Map<String, IntakePin> pinsByDamage(IntakeView sheet) {
  final out = <String, IntakePin>{};
  for (final row in sheet.rows) {
    if (!row.hasPin) continue;
    for (final pin in sheet.pins) {
      if (pin.number == row.number) {
        out[row.damageId] = pin;
        break;
      }
    }
  }
  return out;
}

class _DiffScreenState extends State<DiffScreen> {
  late Future<_DiffData> _load = _fetch();

  Future<Map<String, IntakePin>> _pins(String inspectionId) async {
    try {
      return pinsByDamage(await widget.api.getIntake(inspectionId));
    } on Exception {
      return const {};
    }
  }

  Future<_DiffData> _fetch() async {
    final diff = await widget.api.getDiff(widget.checkOutId, widget.checkInId);
    final out = await widget.api.getInspection(widget.checkOutId);
    final before = await widget.api.getInspection(widget.checkInId);
    final outPins = diff.comparable
        ? await _pins(widget.checkOutId)
        : const <String, IntakePin>{};
    final inPins = diff.comparable && diff.notSeenDamageIds.isNotEmpty
        ? await _pins(widget.checkInId)
        : const <String, IntakePin>{};
    return _DiffData(
      diff,
      {
        for (final d in [
          ...?before.walkaround?.damages,
          ...?out.walkaround?.damages,
        ])
          d.damageId: d,
      },
      outPins,
      inPins,
    );
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      backgroundColor: RodiColors.white,
      appBar: AppBar(
        backgroundColor: RodiColors.white,
        title: const Text(Strings.diffTitle),
      ),
      body: FutureBuilder<_DiffData>(
        future: _load,
        builder: (context, snap) {
          if (snap.connectionState != ConnectionState.done) {
            return const TyreLoadingView(
              key: Key('diffLoading'),
              title: Strings.diffLoading,
            );
          }
          if (snap.hasError) {
            final e = snap.error;
            return _Message(
              icon: Icons.cloud_off_rounded,
              title: Strings.diffErrorTitle,
              text: e is ApiException && e.code == 'no_walkaround'
                  ? Strings.diffNotComparable
                  : Strings.diffLoadFailed,
              onRetry: () => setState(() => _load = _fetch()),
            );
          }
          final data = snap.data!;
          if (!data.diff.comparable) {
            return const _Message(
              icon: Icons.block_rounded,
              title: Strings.diffErrorTitle,
              text: Strings.diffNotComparable,
            );
          }
          return _Result(data: data);
        },
      ),
    );
  }
}

class _Result extends StatelessWidget {
  const _Result({required this.data});

  final _DiffData data;

  @override
  Widget build(BuildContext context) {
    final t = Theme.of(context).textTheme;
    final diff = data.diff;
    List<DamageItem> items(List<String> ids) => [
      for (final id in ids) ?data.byId[id],
    ];
    final fresh = items(diff.newDamageIds);
    final matched = items(diff.matchedCheckOutIds);
    final notSeen = items(diff.notSeenDamageIds);

    DamagePlanPin? pin(
      DamageItem d,
      PlanPinStyle style,
      Map<String, IntakePin> from,
    ) {
      final p = from[d.damageId];
      return p == null
          ? null
          : DamagePlanPin(number: d.number, x: p.x, y: p.y, style: style);
    }

    final pins = [
      for (final d in matched) ?pin(d, PlanPinStyle.matched, data.outPins),
      for (final d in notSeen) ?pin(d, PlanPinStyle.unseen, data.inPins),
      for (final d in fresh) ?pin(d, PlanPinStyle.fresh, data.outPins),
    ];
    final newCount = diff.newDamageIds.length;
    return SingleChildScrollView(
      key: const Key('diffResult'),
      padding: const EdgeInsets.fromLTRB(
        RodiSpace.l + 2,
        RodiSpace.s,
        RodiSpace.l + 2,
        RodiSpace.xl,
      ),
      child: CenteredContent(
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            AnimatedSwitcher(
              duration: RodiMotion.of(context, RodiMotion.base),
              child: Text(
                Strings.diffHeadline(newCount),
                key: Key('diffHeadline-$newCount'),
                style: t.displaySmall,
              ),
            ),
            const SizedBox(height: RodiSpace.s),
            Text(
              newCount > 0
                  ? '${Strings.diffSubtitle} ${Strings.diffHint}'
                  : Strings.diffSubtitle,
              key: const Key('diffSubtitle'),
              style: t.bodyMedium?.copyWith(color: t.bodySmall?.color),
            ),
            if (pins.isNotEmpty) ...[
              const SizedBox(height: RodiSpace.m),
              DamagePlan(key: const Key('diffPlan'), pins: pins),
            ],
            const SizedBox(height: RodiSpace.l),
            _Section(
              key: const Key('diff-new'),
              title: Strings.diffNew,
              items: fresh,
              style: PlanPinStyle.fresh,
              chip: const StatusChip(
                label: Strings.diffChipNew,
                icon: Icons.new_releases_rounded,
                background: RodiColors.illegalSoft,
                foreground: RodiColors.illegal,
              ),
            ),
            const SizedBox(height: RodiSpace.l),
            _Section(
              key: const Key('diff-matched'),
              title: Strings.diffMatched,
              items: matched,
              style: PlanPinStyle.matched,
              chip: const StatusChip(
                label: Strings.diffChipSame,
                icon: Icons.check_rounded,
                background: RodiColors.mist,
                foreground: Color(0xFF5C5C63),
              ),
            ),
            const SizedBox(height: RodiSpace.l),
            _Section(
              key: const Key('diff-not-seen'),
              title: Strings.diffNotSeen,
              items: notSeen,
              style: PlanPinStyle.unseen,
              chip: const StatusChip(
                label: Strings.diffChipNotSeen,
                icon: Icons.visibility_off_rounded,
                background: RodiColors.mist,
                foreground: Color(0xFF5C5C63),
              ),
            ),
          ],
        ),
      ),
    );
  }
}

/// A titled list: one line per damage (pin, description, zone) with a status chip.
class _Section extends StatelessWidget {
  const _Section({
    super.key,
    required this.title,
    required this.items,
    required this.style,
    required this.chip,
  });

  final String title;
  final List<DamageItem> items;
  final PlanPinStyle style;
  final Widget chip;

  @override
  Widget build(BuildContext context) {
    final t = Theme.of(context).textTheme;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Row(
          children: [
            Expanded(
              child: Text(title, style: t.titleLarge?.copyWith(fontSize: 18)),
            ),
            Text(
              '${items.length}',
              style: t.titleLarge?.copyWith(
                fontSize: 18,
                fontFeatures: tabularFigures,
              ),
            ),
          ],
        ),
        const SizedBox(height: RodiSpace.xs),
        if (items.isEmpty)
          Text(
            Strings.diffNone,
            style: t.bodyMedium?.copyWith(color: t.bodySmall?.color),
          ),
        for (var i = 0; i < items.length; i++)
          DamageLine(
            number: items[i].number,
            style: style,
            title: items[i].descriptionEs,
            subtitle: items[i].zone.detailEs,
            first: i == 0,
            trailing: chip,
          ),
      ],
    );
  }
}

class _Message extends StatelessWidget {
  const _Message({
    required this.icon,
    required this.title,
    required this.text,
    this.onRetry,
  });

  final IconData icon;
  final String title;
  final String text;
  final VoidCallback? onRetry;

  @override
  Widget build(BuildContext context) {
    final t = Theme.of(context).textTheme;
    return Center(
      child: SingleChildScrollView(
        padding: const EdgeInsets.all(RodiSpace.xl),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            Container(
              width: 72,
              height: 72,
              decoration: const BoxDecoration(
                color: RodiColors.mist,
                shape: BoxShape.circle,
              ),
              child: Icon(icon, size: 36, color: RodiColors.graphite),
            ),
            const SizedBox(height: RodiSpace.l),
            Text(title, style: t.headlineSmall, textAlign: TextAlign.center),
            const SizedBox(height: RodiSpace.s),
            Text(text, style: t.bodyLarge, textAlign: TextAlign.center),
            if (onRetry != null) ...[
              const SizedBox(height: RodiSpace.xl),
              FilledButton(
                key: const Key('diffRetry'),
                onPressed: onRetry,
                style: FilledButton.styleFrom(minimumSize: const Size(160, 56)),
                child: const Text(Strings.retry),
              ),
            ],
          ],
        ),
      ),
    );
  }
}
