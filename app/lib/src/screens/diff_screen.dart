import 'package:flutter/material.dart';

import '../api/api_client.dart';
import '../api/rodi_api.dart';
import '../l10n/strings.dart';
import '../models/models.dart';
import '../theme/rodi_theme.dart';

/// Check-in vs check-out (L5 extra): new damages first (what matters at hand-over), then the known ones.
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
  const _DiffData(this.diff, this.byId);
  final WalkaroundDiff diff;
  final Map<String, DamageItem> byId;
}

class _DiffScreenState extends State<DiffScreen> {
  late Future<_DiffData> _load = _fetch();

  Future<_DiffData> _fetch() async {
    final diff = await widget.api.getDiff(widget.checkOutId, widget.checkInId);
    final out = await widget.api.getInspection(widget.checkOutId);
    final before = await widget.api.getInspection(widget.checkInId);
    return _DiffData(diff, {
      for (final d in [...?before.walkaround?.damages, ...?out.walkaround?.damages])
        d.damageId: d,
    });
  }

  @override
  Widget build(BuildContext context) {
    final text = Theme.of(context).textTheme;
    return Scaffold(
      appBar: AppBar(title: const Text(Strings.diffTitle)),
      body: FutureBuilder<_DiffData>(
        future: _load,
        builder: (context, snap) {
          if (snap.connectionState != ConnectionState.done) {
            return const LinearProgressIndicator();
          }
          if (snap.hasError) {
            final e = snap.error;
            return _Message(
              icon: Icons.cloud_off_rounded,
              text: e is ApiException && e.code == 'no_walkaround'
                  ? Strings.diffNotComparable
                  : Strings.diffLoadFailed,
              onRetry: () => setState(() => _load = _fetch()),
            );
          }
          final data = snap.data!;
          final diff = data.diff;
          if (!diff.comparable) {
            return const _Message(
              icon: Icons.block_rounded,
              text: Strings.diffNotComparable,
            );
          }
          List<DamageItem> items(List<String> ids) =>
              [for (final id in ids) ?data.byId[id]];
          return ListView(
            padding: const EdgeInsets.all(RodiSpace.l),
            children: [
              Text(Strings.diffSubtitle, style: text.bodyMedium),
              const SizedBox(height: RodiSpace.l),
              _Section(
                key: const Key('diff-new'),
                title: Strings.diffNew,
                color: RodiColors.change,
                icon: Icons.new_releases_rounded,
                items: items(diff.newDamageIds),
                empty: Strings.diffNoneNew,
              ),
              if (diff.newDamageIds.isNotEmpty)
                Padding(
                  padding: const EdgeInsets.only(top: RodiSpace.s),
                  child: Row(
                    children: [
                      const Icon(Icons.lightbulb_outline_rounded, size: 18),
                      const SizedBox(width: RodiSpace.s),
                      Expanded(child: Text(Strings.diffHint, style: text.bodySmall)),
                    ],
                  ),
                ),
              const SizedBox(height: RodiSpace.l),
              _Section(
                key: const Key('diff-matched'),
                title: Strings.diffMatched,
                color: RodiColors.ok,
                icon: Icons.check_circle_rounded,
                items: items(diff.matchedCheckOutIds),
              ),
              const SizedBox(height: RodiSpace.l),
              _Section(
                key: const Key('diff-not-seen'),
                title: Strings.diffNotSeen,
                color: RodiColors.unknown,
                icon: Icons.visibility_off_rounded,
                items: items(diff.notSeenDamageIds),
              ),
            ],
          );
        },
      ),
    );
  }
}

class _Section extends StatelessWidget {
  const _Section({
    super.key,
    required this.title,
    required this.color,
    required this.icon,
    required this.items,
    this.empty,
  });

  final String title;
  final Color color;
  final IconData icon;
  final List<DamageItem> items;
  final String? empty;

  @override
  Widget build(BuildContext context) {
    final text = Theme.of(context).textTheme;
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(RodiSpace.l),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              children: [
                Icon(icon, color: color),
                const SizedBox(width: RodiSpace.s),
                Expanded(child: Text(title, style: text.titleMedium)),
                Text(
                  '${items.length}',
                  style: text.titleMedium?.copyWith(fontFeatures: tabularFigures),
                ),
              ],
            ),
            if (items.isEmpty && empty != null)
              Padding(
                padding: const EdgeInsets.only(top: RodiSpace.s),
                child: Text(empty!, style: text.bodyMedium),
              ),
            for (final d in items)
              Padding(
                padding: const EdgeInsets.only(top: RodiSpace.s),
                child: Row(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Container(
                      width: 26,
                      height: 26,
                      alignment: Alignment.center,
                      decoration: BoxDecoration(color: color, shape: BoxShape.circle),
                      child: Text(
                        '${d.number}',
                        style: text.labelMedium?.copyWith(color: RodiColors.white),
                      ),
                    ),
                    const SizedBox(width: RodiSpace.m),
                    Expanded(child: Text(d.descriptionEs, style: text.bodyMedium)),
                  ],
                ),
              ),
          ],
        ),
      ),
    );
  }
}

class _Message extends StatelessWidget {
  const _Message({required this.icon, required this.text, this.onRetry});

  final IconData icon;
  final String text;
  final VoidCallback? onRetry;

  @override
  Widget build(BuildContext context) {
    return Center(
      child: Padding(
        padding: const EdgeInsets.all(RodiSpace.xl),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            Icon(icon, size: 40, color: RodiColors.steel),
            const SizedBox(height: RodiSpace.m),
            Text(text, textAlign: TextAlign.center),
            if (onRetry != null) ...[
              const SizedBox(height: RodiSpace.l),
              OutlinedButton(onPressed: onRetry, child: const Text(Strings.retry)),
            ],
          ],
        ),
      ),
    );
  }
}
