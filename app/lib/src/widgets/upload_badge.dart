import 'package:flutter/material.dart';

import '../l10n/strings.dart';
import '../state/queue_store.dart';
import '../theme/rodi_theme.dart';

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
