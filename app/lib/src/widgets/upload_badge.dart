import 'package:flutter/material.dart';

import '../l10n/strings.dart';
import '../state/queue_store.dart';
import '../theme/rodi_theme.dart';

/// App-bar chip of the review screen: the state of ALL uploads in one word + icon + colour
/// (failed > in flight > all sent). Keys: `summaryFailed` / `summaryPending` / `summaryDone`.
class UploadSummaryChip extends StatelessWidget {
  const UploadSummaryChip({
    super.key,
    required this.failed,
    required this.inFlight,
  });

  final int failed;
  final int inFlight;

  @override
  Widget build(BuildContext context) {
    final (
      Key key,
      IconData icon,
      String word,
      String detail,
      Color bg,
      Color fg,
    ) = failed > 0
        ? (
            const Key('summaryFailed'),
            Icons.error_rounded,
            Strings.uploadFailed,
            Strings.uploadsFailed(failed),
            RodiColors.illegalSoft,
            RodiColors.illegal,
          )
        : inFlight > 0
        ? (
            const Key('summaryPending'),
            Icons.cloud_upload_rounded,
            Strings.uploadUploading,
            Strings.uploadsInFlight(inFlight),
            RodiColors.changeSoft,
            RodiColors.changeInk,
          )
        : (
            const Key('summaryDone'),
            Icons.check_circle_rounded,
            Strings.allSent,
            Strings.allSent,
            RodiColors.okSoft,
            RodiColors.ok,
          );
    final duration = RodiMotion.of(context, RodiMotion.base);
    return AnimatedContainer(
      duration: duration,
      curve: RodiMotion.curve,
      padding: const EdgeInsets.fromLTRB(
        RodiSpace.s,
        RodiSpace.xs,
        RodiSpace.m,
        RodiSpace.xs,
      ),
      decoration: BoxDecoration(
        color: bg,
        borderRadius: BorderRadius.circular(RodiRadius.m),
      ),
      child: AnimatedSwitcher(
        duration: duration,
        switchInCurve: RodiMotion.curve,
        child: Semantics(
          key: key,
          label: detail,
          excludeSemantics: true,
          child: Row(
            mainAxisSize: MainAxisSize.min,
            children: [
              Icon(icon, size: 16, color: fg),
              const SizedBox(width: RodiSpace.xs + 1),
              Text(
                word,
                maxLines: 1,
                style: Theme.of(context).textTheme.labelMedium?.copyWith(
                  color: fg,
                  fontWeight: FontWeight.w800,
                  letterSpacing: 0,
                  fontSize: 13,
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }
}

/// Upload status of one slot as colour + icon + word (never colour alone). Failed shows "Reintentar".
class UploadBadge extends StatelessWidget {
  const UploadBadge({
    super.key,
    required this.label,
    this.item,
    this.shots = 0,
    this.onRetry,
  });

  /// Short slot name (e.g. "DI · Flanco").
  final String label;

  /// The queued upload of this slot, or null when nothing was shot yet.
  final QueueItem? item;
  final int shots;
  final VoidCallback? onRetry;

  @override
  Widget build(BuildContext context) {
    final (icon, text, color) = _look(item);
    final failed = item?.state == UploadState.failed;
    return Semantics(
      label: '$label: $text',
      child: ActionChip(
        avatar: Icon(icon, size: 18, color: color),
        label: Text(
          failed
              ? '$label · ${Strings.retry}'
              : '$label · $text${shots > 1 ? ' ($shots)' : ''}',
        ),
        side: BorderSide(color: color),
        backgroundColor: RodiColors.white,
        visualDensity: VisualDensity.compact,
        onPressed: failed ? onRetry : null,
      ),
    );
  }

  static (IconData, String, Color) _look(QueueItem? item) {
    if (item == null) {
      return (
        Icons.radio_button_unchecked,
        Strings.uploadWaiting,
        RodiColors.steel,
      );
    }
    return switch (item.state) {
      UploadState.waiting => (
        Icons.schedule,
        Strings.uploadWaiting,
        RodiColors.unknown,
      ),
      UploadState.uploading => (
        Icons.cloud_upload,
        Strings.chipUploading,
        RodiColors.graphite,
      ),
      UploadState.processing => (
        Icons.hourglass_top,
        Strings.uploadProcessing,
        RodiColors.change,
      ),
      UploadState.done => (Icons.check_circle, Strings.chipDone, RodiColors.ok),
      UploadState.failed => (
        Icons.error,
        Strings.uploadFailed,
        RodiColors.danger,
      ),
    };
  }
}
