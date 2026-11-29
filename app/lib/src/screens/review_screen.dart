import 'package:flutter/material.dart';

import '../api/api_client.dart';
import '../api/rodi_api.dart' show TyreShotKind;
import '../l10n/strings.dart';
import '../models/models.dart';
import '../state/inspection_controller.dart';
import '../state/queue_store.dart';
import '../theme/rodi_theme.dart';
import '../widgets/fade_swap.dart';
import '../widgets/car_tyre_map.dart';
import '../widgets/damage_tile.dart';
import '../widgets/manual_entry_sheets.dart';
import '../widgets/tyre_card.dart';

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

  /// Opens the check-in vs check-out comparison; null hides the button.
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
        return Scaffold(
          appBar: AppBar(title: const Text(Strings.reviewTitle)),
          body: ListView(
            padding: const EdgeInsets.all(RodiSpace.l),
            children: [
              _SummaryCard(
                wheels: _wheelMarks(tyres),
                complete: tyres.where(_tyreComplete).length,
                toVerify: toVerify,
                inFlight: inFlight,
                failed: failed,
              ),
              const SizedBox(height: RodiSpace.m),
              ReviewNextStep(failed: failed, inFlight: inFlight, toVerify: toVerify),
              const SizedBox(height: RodiSpace.m),
              for (final t in tyres) ...[
                TyreCard(
                  key: Key('tyre-${t.position.wire}'),
                  tyre: t,
                  sidewallPending: _pending(t.position, TyreShotKind.sidewall),
                  treadPending: _pending(t.position, TyreShotKind.tread),
                  onEnterTyreCode: () => _enterTyreCode(t.position),
                  onEnterDepths: () => _enterDepths(t.position),
                ),
                const SizedBox(height: RodiSpace.m),
              ],
              const SizedBox(height: RodiSpace.s),
              _walkaroundSection(
                context,
                inspection?.walkaround,
                damages,
                items,
              ),
              if (widget.onOpenIntake != null &&
                  inspection?.walkaround != null &&
                  !inspection!.walkaround!.status.needsManualEntry)
                Padding(
                  padding: const EdgeInsets.only(top: RodiSpace.m),
                  child: OutlinedButton.icon(
                    key: const Key('openIntake'),
                    onPressed: widget.onOpenIntake,
                    icon: const Icon(Icons.assignment_outlined),
                    label: const Text(Strings.reviewOpenIntake),
                  ),
                ),
              if (widget.onCompare != null &&
                  inspection?.walkaround != null &&
                  !inspection!.walkaround!.status.needsManualEntry)
                Padding(
                  padding: const EdgeInsets.only(top: RodiSpace.s),
                  child: OutlinedButton.icon(
                    key: const Key('openDiff'),
                    onPressed: widget.onCompare,
                    icon: const Icon(Icons.compare_arrows_rounded),
                    label: const Text(Strings.diffOpen),
                  ),
                ),
              const SizedBox(height: 80),
            ],
          ),
          bottomNavigationBar: SafeArea(
            child: Padding(
              padding: const EdgeInsets.all(RodiSpace.l),
              child: Column(
                mainAxisSize: MainAxisSize.min,
                children: [
                  if (blocked)
                    Padding(
                      padding: const EdgeInsets.only(bottom: RodiSpace.s),
                      child: Text(
                        Strings.uploadsPending,
                        key: const Key('pendingWarning'),
                        style: Theme.of(context).textTheme.bodySmall,
                      ),
                    )
                  else if (videoInFlight)
                    Padding(
                      padding: const EdgeInsets.only(bottom: RodiSpace.s),
                      child: Text(
                        Strings.videoStillProcessing,
                        key: const Key('videoPendingWarning'),
                        style: Theme.of(context).textTheme.bodySmall,
                      ),
                    ),
                  SizedBox(
                    width: double.infinity,
                    child: FilledButton(
                      key: const Key('finalize'),
                      onPressed: blocked ? null : widget.onFinalize,
                      child: const Text(Strings.finalize),
                    ),
                  ),
                ],
              ),
            ),
          ),
        );
      },
    );
  }

  Widget _walkaroundSection(
    BuildContext context,
    WalkaroundResult? walkaround,
    List<DamageItem> damages,
    List<QueueItem> items,
  ) {
    final video = items.where((i) => i.isVideo).lastOrNull;
    final title = Padding(
      padding: const EdgeInsets.symmetric(vertical: RodiSpace.s),
      child: Text(
        Strings.walkaroundSection,
        style: Theme.of(context).textTheme.titleLarge,
      ),
    );
    if (walkaround != null && !walkaround.status.needsManualEntry) {
      return Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          title,
          if (damages.isEmpty)
            Row(
              children: [
                const Icon(Icons.check_circle, size: 20, color: RodiColors.ok),
                const SizedBox(width: RodiSpace.s),
                Text(
                  Strings.noDamagesFound,
                  key: const Key('noDamages'),
                  style: Theme.of(context).textTheme.bodyLarge,
                ),
              ],
            )
          else
            for (final d in damages) ...[
              DamageTile(
                key: Key('damage-${d.damageId}'),
                damage: d,
                onConfirm: () => _decide(d, ReviewDecision.accepted),
                onReject: () => _decide(d, ReviewDecision.rejected),
              ),
              const SizedBox(height: RodiSpace.m),
            ],
        ],
      );
    }
    final (IconData icon, String text, bool manual) = switch (video?.state) {
      _ when walkaround != null => (
        Icons.error,
        walkaround.reason ?? Strings.videoFailedUpload,
        true,
      ),
      null => (Icons.videocam_off, Strings.videoNotRecorded, true),
      UploadState.failed => (Icons.error, Strings.videoFailedUpload, true),
      _ => (Icons.hourglass_top, Strings.videoProcessing, false),
    };
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        title,
        Row(
          children: [
            Icon(icon, size: 20, color: RodiColors.steel),
            const SizedBox(width: RodiSpace.s),
            Expanded(child: Text(text, key: const Key('walkaroundStatus'))),
          ],
        ),
        if (video?.state == UploadState.failed)
          Padding(
            padding: const EdgeInsets.only(top: RodiSpace.s),
            child: OutlinedButton.icon(
              key: const Key('video-retry'),
              onPressed: () => _c.queue.retry(video!.id),
              icon: const Icon(Icons.refresh),
              label: const Text(Strings.retry),
              style: OutlinedButton.styleFrom(minimumSize: const Size(48, 48)),
            ),
          ),
        if (manual)
          Padding(
            padding: const EdgeInsets.only(top: RodiSpace.s),
            child: Text(
              Strings.walkaroundManualNote,
              style: Theme.of(context).textTheme.bodySmall,
            ),
          ),
      ],
    );
  }
}

class _SummaryCard extends StatelessWidget {
  const _SummaryCard({
    required this.wheels,
    required this.complete,
    required this.toVerify,
    required this.inFlight,
    required this.failed,
  });

  final Map<TyrePosition, WheelStatus> wheels;
  final int complete;
  final int toVerify;
  final int inFlight;
  final int failed;

  @override
  Widget build(BuildContext context) {
    final text = Theme.of(context).textTheme;
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(RodiSpace.l),
        child: Row(
          crossAxisAlignment: CrossAxisAlignment.center,
          children: [
            Semantics(
              label: Strings.reviewCarMapLabel,
              child: CarTyreMap(
                key: const Key('reviewCarMap'),
                dark: false,
                wheels: wheels,
                height: 128,
              ),
            ),
            const SizedBox(width: RodiSpace.l),
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  AnimatedDefaultTextStyle(
                    duration: RodiMotion.of(context, RodiMotion.base),
                    style: text.titleMedium!.copyWith(
                      fontFeatures: tabularFigures,
                    ),
                    child: Text(
                      Strings.tyresComplete(complete),
                      key: const Key('summaryTyres'),
                    ),
                  ),
                  const SizedBox(height: RodiSpace.xs),
                  Text(
                    Strings.toVerify(toVerify),
                    key: const Key('summaryVerify'),
                    style: text.bodyMedium,
                  ),
                  if (inFlight > 0)
                    Text(
                      Strings.uploadsInFlight(inFlight),
                      key: const Key('summaryPending'),
                      style: text.bodySmall,
                    ),
                  if (failed > 0)
                    Text(
                      Strings.uploadsFailed(failed),
                      key: const Key('summaryFailed'),
                      style: text.bodyMedium?.copyWith(
                        color: RodiColors.danger,
                        fontWeight: FontWeight.w600,
                      ),
                    ),
                ],
              ),
            ),
          ],
        ),
      ),
    );
  }
}

/// One line that always says what to do next on the review screen (failed > processing > to check > done).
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
    final (icon, color, message) = failed > 0
        ? (Icons.error_rounded, RodiColors.danger, Strings.nextFailed)
        : inFlight > 0
        ? (Icons.hourglass_top_rounded, RodiColors.unknown, Strings.nextProcessing)
        : toVerify > 0
        ? (Icons.touch_app_rounded, RodiColors.change, Strings.nextVerify(toVerify))
        : (Icons.check_circle_rounded, RodiColors.ok, Strings.nextDone);
    return FadeSwap(
      value: message,
      slide: const Offset(0, 0.2),
      child: Container(
        key: const Key('review-hint'),
        padding: const EdgeInsets.all(RodiSpace.m),
        decoration: BoxDecoration(
          color: color.withValues(alpha: 0.1),
          borderRadius: BorderRadius.circular(RodiRadius.m),
          border: Border.all(color: color.withValues(alpha: 0.5)),
        ),
        child: Row(
          children: [
            Icon(icon, color: color),
            const SizedBox(width: RodiSpace.m),
            Expanded(
              child: Text(message, style: Theme.of(context).textTheme.titleSmall),
            ),
          ],
        ),
      ),
    );
  }
}
