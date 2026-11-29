import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import '../api/api_client.dart';
import '../api/rodi_api.dart' show RodiApi, TyreShotKind;
import '../l10n/strings.dart';
import '../models/models.dart';
import '../state/inspection_controller.dart';
import '../state/queue_store.dart';
import '../theme/rodi_theme.dart';
import '../widgets/car_tyre_map.dart';
import '../widgets/damage_tile.dart';
import '../widgets/fade_swap.dart';
import '../widgets/manual_entry_sheets.dart';
import '../widgets/tyre_card.dart';
import '../widgets/tyre_loader.dart';
import '../widgets/upload_badge.dart';

/// Tyre order on screen (the backend already sorts, but the app does not rely on it).
const List<TyrePosition> reviewTyreOrder = [
  TyrePosition.fl,
  TyrePosition.fr,
  TyrePosition.rl,
  TyrePosition.rr,
];

/// Mark of one photo slot on the review car map: a usable result is done, an in-flight upload is uploading,
/// a failed upload is failed, anything else (no photo, or a result that needs manual entry) is empty.
@visibleForTesting
ShotMark reviewShotMark({
  required bool usableResult,
  required PendingSlot pending,
}) {
  if (usableResult) return ShotMark.done;
  return switch (pending.progress) {
    SlotProgress.failed => ShotMark.failed,
    SlotProgress.processing => ShotMark.uploading,
    SlotProgress.empty => ShotMark.empty,
  };
}

/// Real fraction (0..1) of the work the queue has finished, for the loading view; null with nothing queued.
/// Waiting counts 0, uploading a quarter, processing half plus the job's own progress, done/failed all of it.
@visibleForTesting
double? reviewProgress(Iterable<QueueItem> items) {
  final list = items.toList();
  if (list.isEmpty) return null;
  var sum = 0.0;
  for (final i in list) {
    sum += switch (i.state) {
      UploadState.waiting => 0,
      UploadState.uploading => 0.25,
      UploadState.processing => 0.5 + 0.5 * (i.progress ?? 0).clamp(0.0, 1.0),
      UploadState.done || UploadState.failed => 1,
    };
  }
  return (sum / list.length).clamp(0.0, 1.0);
}

/// Step of [Strings.loadingSteps] in progress: the first while anything is still being sent, then one per
/// quarter of the overall progress.
@visibleForTesting
int reviewLoadingStep(Iterable<QueueItem> items, double? progress) {
  final sending = items.any(
    (i) => i.state == UploadState.waiting || i.state == UploadState.uploading,
  );
  if (sending || progress == null) return 0;
  return (1 + (progress * 4).floor()).clamp(1, Strings.loadingSteps.length - 1);
}

/// Step 4 of the flow: results per tyre, damage list, manual fixes, and "Finalizar".
/// Listens to the controller, so results appear as the queue finishes jobs.
class ReviewScreen extends StatefulWidget {
  const ReviewScreen({
    super.key,
    required this.controller,
    required this.onFinalize,
    this.onOpenIntake,
    this.onCompare,
  });

  final InspectionController controller;

  /// Called when the receptionist taps "Finalizar" (only possible with no upload in flight).
  final VoidCallback onFinalize;

  /// Shortcut to the intake sheet; shown once a usable walk-around result exists.
  final VoidCallback? onOpenIntake;

  /// Opens the check-in vs check-out comparison; null hides the link.
  final VoidCallback? onCompare;

  @override
  State<ReviewScreen> createState() => _ReviewScreenState();
}

class _ReviewScreenState extends State<ReviewScreen> {
  /// Decisions the receptionist made (optimistic; removed again if the PATCH fails).
  final Map<String, ReviewDecision> _decisions = {};

  InspectionController get _c => widget.controller;

  void _snack(String text) {
    if (!mounted) return;
    ScaffoldMessenger.of(context)
      ..hideCurrentSnackBar()
      ..showSnackBar(SnackBar(content: Text(text)));
  }

  QueueItem? _tyreItem(TyrePosition position, TyreShotKind kind) => _c
      .queue
      .items
      .where((i) => !i.isVideo && i.position == position && i.kind == kind)
      .lastOrNull;

  PendingSlot _pending(TyrePosition position, TyreShotKind kind) {
    final item = _tyreItem(position, kind);
    if (item == null) return const PendingSlot(SlotProgress.empty);
    if (item.state == UploadState.failed) {
      return PendingSlot(
        SlotProgress.failed,
        onRetry: () => _c.queue.retry(item.id),
      );
    }
    return const PendingSlot(SlotProgress.processing);
  }

  Map<TyrePosition, WheelStatus> _wheelMarks(List<TyreInspection> tyres) => {
    for (final t in tyres)
      t.position: WheelStatus(
        sidewall: reviewShotMark(
          usableResult:
              t.sidewall != null && !t.sidewall!.status.needsManualEntry,
          pending: _pending(t.position, TyreShotKind.sidewall),
        ),
        tread: reviewShotMark(
          usableResult: t.tread != null && !t.tread!.status.needsManualEntry,
          pending: _pending(t.position, TyreShotKind.tread),
        ),
      ),
  };

  /// A tyre is complete when both results are usable (no manual entry needed).
  static bool _tyreComplete(TyreInspection t) =>
      t.sidewall != null &&
      !t.sidewall!.status.needsManualEntry &&
      t.tread != null &&
      !t.tread!.status.needsManualEntry;

  static int _tyresToVerify(Iterable<TyreInspection> tyres) => tyres.fold(
    0,
    (n, t) =>
        n +
        ((t.sidewall?.needsVerification ?? false) ? 1 : 0) +
        ((t.tread?.needsVerification ?? false) ? 1 : 0),
  );

  List<DamageItem> _damages(WalkaroundResult w) => [
    for (final d in w.damages)
      _decisions.containsKey(d.damageId)
          ? d.copyWith(review: _decisions[d.damageId])
          : d,
  ];

  // ---- manual entry -------------------------------------------------------------------------------------

  /// Runs a PUT; adopts the returned inspection. Returns the error text to show in the sheet, or null.
  Future<String?> _save(Future<Inspection> Function() call) async {
    try {
      _c.onInspection(await call());
      return null;
    } on ApiException catch (e) {
      // 422 = the server explains what is wrong with the input; other failures also get a snackbar.
      if (e.statusCode != 422) _snack(e.message);
      return e.message;
    } on Exception {
      _snack(Strings.manualSaveFailed);
      return Strings.manualSaveFailed;
    }
  }

  Future<void> _enterTyreCode(TyrePosition position) {
    final id = _c.inspectionId;
    if (id == null) return Future<void>.value();
    return showTyreCodeSheet(
      context,
      onSubmit: (code) =>
          _save(() => _c.api.putSidewallText(id, position, code)),
    );
  }

  Future<void> _enterDepths(TyrePosition position) {
    final id = _c.inspectionId;
    if (id == null) return Future<void>.value();
    return showDepthsSheet(
      context,
      onSubmit: ({required innerMm, required centreMm, required outerMm}) =>
          _save(
            () => _c.api.putTread(
              id,
              position,
              innerMm: innerMm,
              centreMm: centreMm,
              outerMm: outerMm,
            ),
          ),
    );
  }

  // ---- damages ------------------------------------------------------------------------------------------

  Future<void> _decide(DamageItem damage, ReviewDecision decision) async {
    final id = _c.inspectionId;
    if (id == null) return;
    HapticFeedback.selectionClick();
    final previous = _decisions[damage.damageId];
    setState(() => _decisions[damage.damageId] = decision);
    try {
      await _c.api.patchDamage(id, damage.damageId, decision);
    } on Exception {
      if (!mounted) return;
      setState(() {
        if (previous == null) {
          _decisions.remove(damage.damageId);
        } else {
          _decisions[damage.damageId] = previous;
        }
      });
      _snack(Strings.damageUpdateFailed);
    }
  }

  Widget _photoFor(DamageItem d) {
    final id = _c.inspectionId;
    final ev = d.evidence.firstOrNull;
    final ref = ev == null
        ? null
        : (ev.cropRef?.isNotEmpty ?? false)
        ? ev.cropRef
        : (ev.frameRef.isEmpty ? null : ev.frameRef);
    return _DamagePhoto(
      key: Key('damagePhoto-${d.damageId}'),
      api: id == null ? null : _c.api,
      inspectionId: id,
      ref: ref,
    );
  }

  // ---- build --------------------------------------------------------------------------------------------

  @override
  Widget build(BuildContext context) {
    return ListenableBuilder(
      listenable: _c,
      builder: (context, _) {
        final inspection = _c.inspection;
        final items = _c.queue.items;
        final inFlight = items.where((i) => i.isActive).length;
        // Finalizar waits for every photo result (the report needs them) and for the video to be ON the server:
        // starting the next car resets the local queue, so a video still waiting/uploading would be lost. Only the
        // server-side video analysis may continue after Finalizar.
        final photosInFlight = items
            .where((i) => i.isActive && !i.isVideo)
            .length;
        final videoNotSent = items.any(
          (i) =>
              i.isVideo &&
              (i.state == UploadState.waiting ||
                  i.state == UploadState.uploading),
        );
        final blocked = photosInFlight > 0 || videoNotSent;
        final videoInFlight = items.any((i) => i.isActive && i.isVideo);
        final failed = items.where((i) => i.state == UploadState.failed).length;
        final tyres = [
          for (final p in reviewTyreOrder)
            inspection?.tyre(p) ?? TyreInspection(position: p),
        ];
        final damages = [
          if (inspection?.walkaround case final w?) ..._damages(w),
        ];
        final toVerify =
            _tyresToVerify(tyres) +
            damages
                .where(
                  (d) =>
                      d.review == ReviewDecision.unreviewed &&
                      d.status == DamageStatus.pendingVerification,
                )
                .length;
        // Nothing to show yet and nothing broken: the wheel loader instead of rows of placeholders.
        final nothingYet =
            tyres.every((t) => t.sidewall == null && t.tread == null) &&
            inspection?.walkaround == null;
        final loading = nothingYet && failed == 0 && inFlight > 0;
        final walkaroundUsable =
            inspection?.walkaround != null &&
            !inspection!.walkaround!.status.needsManualEntry;
        final progress = reviewProgress(items);

        final Widget body = loading
            ? TyreLoadingView(
                key: const Key('reviewLoading'),
                title: Strings.loadingTitle,
                steps: Strings.loadingSteps,
                currentStep: reviewLoadingStep(items, progress),
                progress: progress,
              )
            : _content(
                context,
                inspection: inspection,
                tyres: tyres,
                damages: damages,
                items: items,
                inFlight: inFlight,
                failed: failed,
                toVerify: toVerify,
                walkaroundUsable: walkaroundUsable,
              );

        return Scaffold(
          appBar: AppBar(
            title: const Text(Strings.reviewTitle),
            actions: [
              Padding(
                padding: const EdgeInsets.only(right: RodiSpace.l),
                child: Center(
                  child: UploadSummaryChip(failed: failed, inFlight: inFlight),
                ),
              ),
            ],
          ),
          body: AnimatedSwitcher(
            duration: RodiMotion.of(context, RodiMotion.base),
            switchInCurve: RodiMotion.curve,
            child: KeyedSubtree(key: ValueKey(loading), child: body),
          ),
          bottomNavigationBar: loading
              ? null
              : _ActionBar(
                  blocked: blocked,
                  videoInFlight: videoInFlight,
                  onFinalize: () {
                    HapticFeedback.mediumImpact();
                    widget.onFinalize();
                  },
                  onOpenIntake: walkaroundUsable ? widget.onOpenIntake : null,
                ),
        );
      },
    );
  }

  Widget _content(
    BuildContext context, {
    required Inspection? inspection,
    required List<TyreInspection> tyres,
    required List<DamageItem> damages,
    required List<QueueItem> items,
    required int inFlight,
    required int failed,
    required int toVerify,
    required bool walkaroundUsable,
  }) {
    return ListView(
      padding: const EdgeInsets.fromLTRB(
        RodiSpace.l,
        RodiSpace.s,
        RodiSpace.l,
        RodiSpace.xl,
      ),
      children: [
        ReviewNextStep(failed: failed, inFlight: inFlight, toVerify: toVerify),
        const SizedBox(height: RodiSpace.l),
        _SectionHeader(
          title: Strings.reportSectionTyres,
          trailing: Semantics(
            label: Strings.reviewCarMapLabel,
            child: CarTyreMap(
              key: const Key('reviewCarMap'),
              dark: false,
              wheels: _wheelMarks(tyres),
              height: 72,
            ),
          ),
          sub: FadeSwap(
            value: tyres.where(_tyreComplete).length,
            slide: const Offset(0, 0.2),
            child: Text(
              Strings.tyresComplete(tyres.where(_tyreComplete).length),
              key: const Key('summaryTyres'),
              style: Theme.of(
                context,
              ).textTheme.bodyMedium?.copyWith(fontFeatures: tabularFigures),
            ),
          ),
        ),
        for (final t in tyres) ...[
          TyreCard(
            key: Key('tyre-${t.position.wire}'),
            tyre: t,
            sidewallPending: _pending(t.position, TyreShotKind.sidewall),
            treadPending: _pending(t.position, TyreShotKind.tread),
            onEnterTyreCode: () => _enterTyreCode(t.position),
            onEnterDepths: () => _enterDepths(t.position),
          ),
          const SizedBox(height: RodiSpace.s),
        ],
        const SizedBox(height: RodiSpace.m),
        _walkaroundSection(context, inspection?.walkaround, damages, items),
        if (widget.onCompare != null && walkaroundUsable)
          Padding(
            padding: const EdgeInsets.only(top: RodiSpace.l),
            child: _LinkCard(
              key: const Key('openDiff'),
              icon: Icons.compare_arrows_rounded,
              title: Strings.diffLinkTitle,
              subtitle: Strings.diffLinkSub,
              onTap: widget.onCompare!,
            ),
          ),
      ],
    );
  }

  Widget _walkaroundSection(
    BuildContext context,
    WalkaroundResult? walkaround,
    List<DamageItem> damages,
    List<QueueItem> items,
  ) {
    final video = items.where((i) => i.isVideo).lastOrNull;
    final text = Theme.of(context).textTheme;
    final header = _SectionHeader(
      title: Strings.bodyworkSection,
      sub: Text(Strings.bodyworkSub, style: text.bodyMedium),
    );
    if (walkaround != null && !walkaround.status.needsManualEntry) {
      return Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          header,
          if (damages.isEmpty)
            Container(
              padding: const EdgeInsets.all(RodiSpace.l),
              decoration: BoxDecoration(
                color: RodiColors.okSoft,
                borderRadius: BorderRadius.circular(RodiRadius.m),
              ),
              child: Row(
                children: [
                  const Icon(Icons.check_circle_rounded, color: RodiColors.ok),
                  const SizedBox(width: RodiSpace.m),
                  Expanded(
                    child: Text(
                      Strings.noDamagesFound,
                      key: const Key('noDamages'),
                      style: text.titleSmall,
                    ),
                  ),
                ],
              ),
            )
          else
            for (final d in damages) ...[
              DamageTile(
                key: Key('damage-${d.damageId}'),
                damage: d,
                photo: _photoFor(d),
                onConfirm: () => _decide(d, ReviewDecision.accepted),
                onReject: () => _decide(d, ReviewDecision.rejected),
              ),
              const SizedBox(height: RodiSpace.s),
            ],
        ],
      );
    }
    final (IconData icon, String message, bool manual) = switch (video?.state) {
      _ when walkaround != null => (
        Icons.error_rounded,
        walkaround.reason ?? Strings.videoFailedUpload,
        true,
      ),
      null => (Icons.videocam_off_rounded, Strings.videoNotRecorded, true),
      UploadState.failed => (
        Icons.error_rounded,
        Strings.videoFailedUpload,
        true,
      ),
      _ => (Icons.hourglass_top_rounded, Strings.videoProcessing, false),
    };
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        header,
        Card(
          child: Padding(
            padding: const EdgeInsets.all(RodiSpace.l),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Row(
                  children: [
                    Icon(icon, size: 22, color: RodiColors.graphite),
                    const SizedBox(width: RodiSpace.m),
                    Expanded(
                      child: Text(
                        message,
                        key: const Key('walkaroundStatus'),
                        style: text.titleSmall,
                      ),
                    ),
                  ],
                ),
                if (video?.state == UploadState.failed)
                  Padding(
                    padding: const EdgeInsets.only(top: RodiSpace.m),
                    child: FilledButton.icon(
                      key: const Key('video-retry'),
                      onPressed: () => _c.queue.retry(video!.id),
                      icon: const Icon(Icons.refresh_rounded, size: 18),
                      label: const Text(Strings.retry),
                      style: smallPrimaryStyle(context),
                    ),
                  ),
                if (manual)
                  Padding(
                    padding: const EdgeInsets.only(top: RodiSpace.s),
                    child: Text(
                      Strings.walkaroundManualNote,
                      style: text.bodySmall,
                    ),
                  ),
              ],
            ),
          ),
        ),
      ],
    );
  }
}

/// Section heading (w800) with a quieter line under it.
class _SectionHeader extends StatelessWidget {
  const _SectionHeader({required this.title, required this.sub, this.trailing});

  final String title;
  final Widget sub;
  final Widget? trailing;

  @override
  Widget build(BuildContext context) => Padding(
    padding: const EdgeInsets.only(bottom: RodiSpace.m),
    child: Row(
      crossAxisAlignment: CrossAxisAlignment.center,
      children: [
        Expanded(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(title, style: Theme.of(context).textTheme.headlineSmall),
              const SizedBox(height: RodiSpace.xs),
              sub,
            ],
          ),
        ),
        if (trailing != null) ...[
          const SizedBox(width: RodiSpace.m),
          trailing!,
        ],
      ],
    ),
  );
}

/// Evidence photo of a damage, loaded once through the scoped artifacts route. Any failure (or no evidence)
/// shows a calm placeholder, never an error.
class _DamagePhoto extends StatefulWidget {
  const _DamagePhoto({
    super.key,
    required this.api,
    required this.inspectionId,
    required this.ref,
  });

  final RodiApi? api;
  final String? inspectionId;
  final String? ref;

  @override
  State<_DamagePhoto> createState() => _DamagePhotoState();
}

class _DamagePhotoState extends State<_DamagePhoto> {
  Future<Uint8List?>? _future;

  @override
  void initState() {
    super.initState();
    final ref = widget.ref;
    final id = widget.inspectionId;
    if (ref != null && id != null && widget.api != null) {
      _future = _fetch(id, ref);
    }
  }

  Future<Uint8List?> _fetch(String id, String ref) async {
    try {
      return await widget.api!.getArtifact(id, ref);
    } on Object {
      return null;
    }
  }

  Widget _placeholder() => Semantics(
    label: Strings.photoMissing,
    child: Container(
      key: const Key('damagePhotoPlaceholder'),
      width: damagePhotoSize,
      height: damagePhotoSize,
      decoration: BoxDecoration(
        color: RodiColors.mist,
        borderRadius: BorderRadius.circular(RodiRadius.s),
      ),
      alignment: Alignment.center,
      child: const Icon(
        Icons.image_not_supported_outlined,
        color: RodiColors.steel,
      ),
    ),
  );

  @override
  Widget build(BuildContext context) {
    final future = _future;
    if (future == null) return _placeholder();
    return FutureBuilder<Uint8List?>(
      future: future,
      builder: (context, snap) {
        final bytes = snap.data;
        final done = snap.connectionState == ConnectionState.done;
        final Widget child = !done
            ? Container(
                key: const Key('damagePhotoLoading'),
                width: damagePhotoSize,
                height: damagePhotoSize,
                decoration: BoxDecoration(
                  color: RodiColors.mist,
                  borderRadius: BorderRadius.circular(RodiRadius.s),
                ),
              )
            : (bytes == null || bytes.isEmpty)
            ? _placeholder()
            : ClipRRect(
                borderRadius: BorderRadius.circular(RodiRadius.s),
                child: Image.memory(
                  bytes,
                  key: const Key('damagePhotoImage'),
                  width: damagePhotoSize,
                  height: damagePhotoSize,
                  fit: BoxFit.cover,
                  errorBuilder: (_, _, _) => _placeholder(),
                ),
              );
        return AnimatedSwitcher(
          duration: RodiMotion.of(context, RodiMotion.base),
          child: child,
        );
      },
    );
  }
}

/// Card-shaped link with a dark square icon (yellow glyph), a title, a line of context and a chevron.
class _LinkCard extends StatelessWidget {
  const _LinkCard({
    super.key,
    required this.icon,
    required this.title,
    required this.subtitle,
    required this.onTap,
  });

  final IconData icon;
  final String title;
  final String subtitle;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    final text = Theme.of(context).textTheme;
    return Card(
      clipBehavior: Clip.antiAlias,
      child: InkWell(
        onTap: onTap,
        child: ConstrainedBox(
          constraints: const BoxConstraints(minHeight: 64),
          child: Padding(
            padding: const EdgeInsets.all(RodiSpace.m + 2),
            child: Row(
              children: [
                Container(
                  width: 40,
                  height: 40,
                  decoration: BoxDecoration(
                    color: RodiColors.ink,
                    borderRadius: BorderRadius.circular(RodiRadius.s),
                  ),
                  child: Icon(icon, color: RodiColors.yellow, size: 22),
                ),
                const SizedBox(width: RodiSpace.m),
                Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Text(title, style: text.titleMedium),
                      Text(subtitle, style: text.bodySmall),
                    ],
                  ),
                ),
                const Icon(
                  Icons.chevron_right_rounded,
                  color: RodiColors.steel,
                ),
              ],
            ),
          ),
        ),
      ),
    );
  }
}

/// Bottom bar: the sheet shortcut (secondary) and "Finalizar y ver informe" (primary), with the reason when
/// finalising has to wait.
class _ActionBar extends StatelessWidget {
  const _ActionBar({
    required this.blocked,
    required this.videoInFlight,
    required this.onFinalize,
    required this.onOpenIntake,
  });

  final bool blocked;
  final bool videoInFlight;
  final VoidCallback onFinalize;
  final VoidCallback? onOpenIntake;

  @override
  Widget build(BuildContext context) {
    final text = Theme.of(context).textTheme;
    final warning = blocked
        ? const (Key('pendingWarning'), Strings.uploadsPending)
        : videoInFlight
        ? const (Key('videoPendingWarning'), Strings.videoStillProcessing)
        : null;
    return Material(
      color: RodiColors.white,
      child: DecoratedBox(
        decoration: const BoxDecoration(
          border: Border(top: BorderSide(color: RodiColors.line)),
        ),
        child: SafeArea(
          top: false,
          child: Padding(
            padding: const EdgeInsets.fromLTRB(
              RodiSpace.l,
              RodiSpace.m,
              RodiSpace.l,
              RodiSpace.m,
            ),
            child: Column(
              mainAxisSize: MainAxisSize.min,
              children: [
                if (warning != null)
                  Padding(
                    padding: const EdgeInsets.only(bottom: RodiSpace.s),
                    child: Text(
                      warning.$2,
                      key: warning.$1,
                      style: text.bodySmall,
                    ),
                  ),
                Row(
                  children: [
                    if (onOpenIntake != null) ...[
                      OutlinedButton.icon(
                        key: const Key('openIntake'),
                        onPressed: onOpenIntake,
                        icon: const Icon(Icons.assignment_outlined, size: 20),
                        label: const Text(Strings.reviewSheetShort),
                        style: OutlinedButton.styleFrom(
                          backgroundColor: RodiColors.mist,
                          side: BorderSide.none,
                          padding: const EdgeInsets.symmetric(
                            horizontal: RodiSpace.l,
                          ),
                        ),
                      ),
                      const SizedBox(width: RodiSpace.s),
                    ],
                    Expanded(
                      child: FilledButton(
                        key: const Key('finalize'),
                        onPressed: blocked ? null : onFinalize,
                        style: FilledButton.styleFrom(
                          padding: const EdgeInsets.symmetric(
                            horizontal: RodiSpace.m,
                          ),
                        ),
                        child: const FittedBox(
                          fit: BoxFit.scaleDown,
                          child: Text(Strings.finalizeAndReport, maxLines: 1),
                        ),
                      ),
                    ),
                  ],
                ),
              ],
            ),
          ),
        ),
      ),
    );
  }
}

/// One banner that always says what to do next on the review screen (failed > processing > to check > done).
/// It holds exactly one `Text` (the instruction); the icon and the tint carry the state.
class ReviewNextStep extends StatelessWidget {
  const ReviewNextStep({
    super.key,
    required this.failed,
    required this.inFlight,
    required this.toVerify,
  });

  final int failed;
  final int inFlight;
  final int toVerify;

  @override
  Widget build(BuildContext context) {
    final (icon, bg, fg, iconColor, message) = failed > 0
        ? (
            Icons.error_rounded,
            RodiColors.illegalSoft,
            RodiColors.ink,
            RodiColors.illegal,
            Strings.nextFailed,
          )
        : inFlight > 0
        ? (
            Icons.hourglass_top_rounded,
            RodiColors.mist,
            RodiColors.ink,
            RodiColors.graphite,
            Strings.nextProcessing,
          )
        : toVerify > 0
        ? (
            Icons.warning_amber_rounded,
            RodiColors.changeSoft,
            RodiColors.changeInk,
            RodiColors.changeInk,
            Strings.nextVerify(toVerify),
          )
        : (
            Icons.check_circle_rounded,
            RodiColors.okSoft,
            RodiColors.ink,
            RodiColors.ok,
            Strings.nextDone,
          );
    return FadeSwap(
      value: message,
      slide: const Offset(0, 0.2),
      child: Container(
        key: const Key('review-hint'),
        padding: const EdgeInsets.all(RodiSpace.m),
        decoration: BoxDecoration(
          color: bg,
          borderRadius: BorderRadius.circular(RodiRadius.s + 2),
        ),
        child: Row(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Icon(icon, color: iconColor, size: 22),
            const SizedBox(width: RodiSpace.m),
            Expanded(
              child: Text(
                message,
                style: Theme.of(context).textTheme.bodyMedium?.copyWith(
                  color: fg,
                  fontWeight: FontWeight.w600,
                  height: 1.35,
                ),
              ),
            ),
          ],
        ),
      ),
    );
  }
}
