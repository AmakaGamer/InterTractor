import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import '../api/api_client.dart';
import '../api/rodi_api.dart';
import '../l10n/strings.dart';
import '../models/models.dart';
import '../report/sharer.dart';
import '../theme/rodi_theme.dart';
import '../widgets/damage_plan.dart';
import '../widgets/eu_plate.dart';
import '../widgets/report_status.dart';
import '../widgets/sheet_action_bar.dart';
import '../widgets/tyre_loader.dart';
import 'signature_screen.dart';

/// Foreground per row status (never the only signal: icon and word always accompany it).
Color intakeStatusColor(IntakeRowStatus s) => switch (s) {
  IntakeRowStatus.confirmed => RodiColors.ok,
  _ => RodiColors.changeInk,
};

/// Tinted background paired with [intakeStatusColor].
Color intakeStatusSoft(IntakeRowStatus s) => switch (s) {
  IntakeRowStatus.confirmed => RodiColors.okSoft,
  _ => RodiColors.changeSoft,
};

IconData intakeStatusIcon(IntakeRowStatus s) => switch (s) {
  IntakeRowStatus.confirmed => Icons.check_circle,
  _ => Icons.help_outline,
};

/// Maps an intake/conformity API failure to Spanish text for the receptionist.
String intakeErrorText(ApiException e) {
  switch (e.code) {
    case 'no_walkaround':
      return Strings.intakeProcessing;
    case 'walkaround_unusable':
      return Strings.intakeUnusable;
    case 'signature_empty':
      return Strings.signEmpty;
    case 'signature_invalid':
      return Strings.signInvalid;
    case 'not_accepted':
      return Strings.intakeTickRequired;
    case 'pending_not_accepted':
      return Strings.signPendingNotAccepted;
    case 'field_too_long':
      return Strings.signTooLong;
    case 'sheet_changed':
      return Strings.sheetChanged;
    case 'too_large':
      return Strings.signTooBig;
  }
  if (e.statusCode == 413) return Strings.signTooBig;
  if (e.statusCode == 404) return Strings.intakeNotFound;
  return e.message;
}

/// "Hoja de recepción": damage list from the server, tick boxes, names, signature and PDF sharing.
class IntakeScreen extends StatefulWidget {
  const IntakeScreen({
    super.key,
    required this.api,
    required this.inspectionId,
    required this.onBackToReport,
    this.sharer = const SharePlusSharer(),
    this.saver = const FileSaverPdfSaver(),
    this.stagePdf = stagePdfInTemp,
    this.initialReceptionist,
    this.onReceptionistChanged,
  });

  final RodiApi api;
  final String inspectionId;
  final VoidCallback onBackToReport;
  final Sharer sharer;
  final PdfSaver saver;
  final PdfStager stagePdf;

  /// Remembered for the session by the caller (memory only).
  final String? initialReceptionist;
  final ValueChanged<String>? onReceptionistChanged;

  @override
  State<IntakeScreen> createState() => _IntakeScreenState();
}

class _IntakeScreenState extends State<IntakeScreen> {
  IntakeView? _view;
  String? _error;
  bool _loading = true;
  bool _sharing = false;
  bool _accepted = false;
  bool _acceptedPending = false;
  int _request = 0;
  final TextEditingController _customer = TextEditingController();
  late final TextEditingController _receptionist = TextEditingController(
    text: widget.initialReceptionist,
  );
  final TextEditingController _observations = TextEditingController();

  @override
  void initState() {
    super.initState();
    _load();
  }

  @override
  void dispose() {
    _customer.dispose();
    _receptionist.dispose();
    _observations.dispose();
    super.dispose();
  }

  Future<void> _load() async {
    final ticket = ++_request;
    setState(() {
      _loading = true;
      _error = null;
    });
    try {
      final view = await widget.api.getIntake(widget.inspectionId);
      if (!mounted || ticket != _request) return;
      setState(() {
        _view = view;
        _loading = false;
        if (view.conformity.state != SignatureState.signed) {
          // Ticks given for an older list do not count: they must be given again.
          _accepted = false;
          _acceptedPending = false;
        }
        _fillNames(view.conformity);
      });
    } on ApiException catch (e) {
      if (!mounted || ticket != _request) return;
      setState(() {
        _error = intakeErrorText(e);
        _loading = false;
      });
    }
  }

  void _fillNames(IntakeConformity c) {
    if (_customer.text.isEmpty && c.customerName != null) {
      _customer.text = c.customerName!;
    }
    if (_receptionist.text.isEmpty && c.receptionistName != null) {
      _receptionist.text = c.receptionistName!;
    }
    if (_observations.text.isEmpty && c.observations != null) {
      _observations.text = c.observations!;
    }
  }

  void _snack(String text) {
    if (!mounted) return;
    ScaffoldMessenger.of(context)
      ..hideCurrentSnackBar()
      ..showSnackBar(SnackBar(content: Text(text)));
  }

  bool get _needsPending => _view?.conformity.needsPendingTick ?? false;

  bool get _canSign => _accepted && (!_needsPending || _acceptedPending);

  String? _trimmed(TextEditingController c) {
    final t = c.text.trim();
    return t.isEmpty ? null : t;
  }

  bool _sheetChanged = false;

  Future<String?> _upload(Uint8List png, String fingerprint) async {
    try {
      await widget.api.putConformity(
        widget.inspectionId,
        signaturePng: png,
        accepted: _accepted,
        sheetFingerprint: fingerprint,
        acceptedPending: _needsPending ? _acceptedPending : null,
        customerName: _trimmed(_customer),
        receptionistName: _trimmed(_receptionist),
        observations: _trimmed(_observations),
      );
      return null;
    } on ApiException catch (e) {
      if (e.code == 'sheet_changed') _sheetChanged = true;
      return intakeErrorText(e);
    } on Exception {
      return Strings.signFailed;
    }
  }

  Future<void> _sign() async {
    final name = _trimmed(_receptionist);
    if (name != null) widget.onReceptionistChanged?.call(name);
    // The customer signs what is displayed now: that sheet's fingerprint travels with the PNG.
    final fingerprint = _view?.sheetFingerprint ?? '';
    _sheetChanged = false;
    final saved = await Navigator.of(context).push<bool>(
      MaterialPageRoute<bool>(
        builder: (_) => SignatureScreen(
          summary: Strings.signSummary(
            _trimmed(_customer),
            _view?.plate,
            _view?.rows.length ?? 0,
          ),
          onAccept: (png) => _upload(png, fingerprint),
          closeOnError: () => _sheetChanged,
        ),
      ),
    );
    if (_sheetChanged && mounted) {
      _sheetChanged = false;
      // Ticks given for the old list do not count; the signature is already gone.
      setState(() {
        _accepted = false;
        _acceptedPending = false;
      });
      _snack(Strings.sheetChanged);
      await _load();
      return;
    }
    if (saved == true && mounted) {
      HapticFeedback.mediumImpact();
      _snack(Strings.signSaved);
      await _load();
    }
  }

  Future<void> _share() async {
    if (_sharing) return;
    setState(() => _sharing = true);
    try {
      final pdf = await widget.api.getIntakePdf(widget.inspectionId);
      final path = await widget.stagePdf(
        ReportPdf(filename: pdf.filename, bytes: pdf.bytes),
      );
      await widget.sharer.sharePdf(path, subject: _view?.title);
    } on ApiException catch (e) {
      _snack(intakeErrorText(e));
    } on Exception {
      _snack(Strings.intakeShareFailed);
    } finally {
      if (mounted) setState(() => _sharing = false);
    }
  }

  /// "Descargar PDF": same PDF as the share, saved where the user chooses.
  Future<void> _download() async {
    if (_sharing) return;
    setState(() => _sharing = true);
    try {
      final pdf = await widget.api.getIntakePdf(widget.inspectionId);
      final saved = await widget.saver.savePdf(
        ReportPdf(filename: pdf.filename, bytes: pdf.bytes),
      );
      if (saved) _snack(Strings.pdfSaved);
    } on ApiException catch (e) {
      _snack(intakeErrorText(e));
    } on Exception {
      _snack(Strings.pdfSaveFailed);
    } finally {
      if (mounted) setState(() => _sharing = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final view = _view;
    final ready = view != null && _error == null;
    return Scaffold(
      backgroundColor: RodiColors.white,
      appBar: AppBar(
        backgroundColor: RodiColors.white,
        title: const Text(Strings.intakeTitle),
      ),
      body: SafeArea(
        bottom: false,
        child: Column(
          children: [
            Expanded(child: _body()),
            if (ready && !_loading) _actions(view),
          ],
        ),
      ),
    );
  }

  Widget _body() {
    if (_loading) {
      return const TyreLoadingView(
        key: Key('intakeLoading'),
        title: Strings.intakeLoadingTitle,
      );
    }
    final view = _view;
    if (_error != null || view == null) {
      final t = Theme.of(context).textTheme;
      return Center(
        key: const Key('intakeError'),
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
                child: const Icon(
                  Icons.info_outline,
                  size: 36,
                  color: RodiColors.graphite,
                ),
              ),
              const SizedBox(height: RodiSpace.l),
              Text(
                Strings.intakeErrorTitle,
                style: t.headlineSmall,
                textAlign: TextAlign.center,
              ),
              const SizedBox(height: RodiSpace.s),
              Text(
                _error ?? Strings.errBadResponse,
                style: t.bodyLarge,
                textAlign: TextAlign.center,
              ),
              const SizedBox(height: RodiSpace.xl),
              FilledButton(
                key: const Key('intakeRetry'),
                onPressed: _load,
                style: FilledButton.styleFrom(minimumSize: const Size(160, 56)),
                child: const Text(Strings.retry),
              ),
            ],
          ),
        ),
      );
    }
    return _content(view);
  }

  Widget _content(IntakeView view) {
    final t = Theme.of(context).textTheme;
    final confirmed = view.rows
        .where((r) => r.status == IntakeRowStatus.confirmed)
        .length;
    final pending = view.rows.length - confirmed;
    final signed = view.conformity.state == SignatureState.signed;
    final plate = view.plate;
    final pins = [
      for (final p in view.pins)
        DamagePlanPin(
          number: p.number,
          x: p.x,
          y: p.y,
          style: planPinStyleFor(p.status),
        ),
    ];
    return SingleChildScrollView(
      key: const Key('intakePreview'),
      padding: const EdgeInsets.fromLTRB(
        RodiSpace.l,
        RodiSpace.s,
        RodiSpace.l,
        RodiSpace.l,
      ),
      child: CenteredContent(
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            if (view.isMock && view.mockBanner != null)
              Container(
                key: const Key('intakeMockBanner'),
                margin: const EdgeInsets.only(bottom: RodiSpace.m),
                padding: const EdgeInsets.all(RodiSpace.m),
                decoration: BoxDecoration(
                  color: RodiColors.yellowSoft,
                  border: Border.all(color: RodiColors.ink, width: 1.5),
                  borderRadius: BorderRadius.circular(RodiRadius.m),
                ),
                child: Text(view.mockBanner!, style: t.titleSmall),
              ),
            Row(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      if (view.workshopName.isNotEmpty)
                        Text(
                          view.workshopName.toUpperCase(),
                          style: t.labelSmall,
                        ),
                      Text(
                        Strings.intakeHeadline,
                        key: const Key('intakeHeadline'),
                        style: t.displaySmall,
                      ),
                    ],
                  ),
                ),
                if (plate != null && plate.isNotEmpty) ...[
                  const SizedBox(width: RodiSpace.m),
                  Padding(
                    padding: const EdgeInsets.only(top: RodiSpace.xs),
                    child: Semantics(
                      label: plate,
                      child: ExcludeSemantics(child: EuPlate(text: plate)),
                    ),
                  ),
                ],
              ],
            ),
            const SizedBox(height: RodiSpace.s),
            Text(
              Strings.intakeCounts(
                view.rows.length,
                confirmed,
                pending,
                view.discardedCount,
              ),
              key: const Key('intakeCounts'),
              style: t.bodyMedium?.copyWith(color: t.bodySmall?.color),
            ),
            if (view.summary.isNotEmpty) ...[
              const SizedBox(height: RodiSpace.xs),
              Text(view.summary, style: t.bodyMedium),
            ],
            if (view.inconclusiveNote != null) ...[
              const SizedBox(height: RodiSpace.xs),
              Text(view.inconclusiveNote!, style: t.bodyMedium),
            ],
            const SizedBox(height: RodiSpace.m),
            _conformityStatus(view),
            if (pins.isNotEmpty) ...[
              const SizedBox(height: RodiSpace.m),
              DamagePlan(key: const Key('intakePlan'), pins: pins),
            ],
            if (view.rows.isEmpty &&
                view.inconclusiveNote == null &&
                view.unseenLine == null)
              Container(
                key: const Key('intakeNoDamages'),
                margin: const EdgeInsets.symmetric(vertical: RodiSpace.m),
                padding: const EdgeInsets.all(RodiSpace.l),
                decoration: BoxDecoration(
                  color: RodiColors.mist,
                  borderRadius: BorderRadius.circular(RodiRadius.m),
                ),
                child: Row(
                  children: [
                    const Icon(
                      Icons.task_alt_rounded,
                      color: RodiColors.graphite,
                    ),
                    const SizedBox(width: RodiSpace.m),
                    Expanded(
                      child: Text(Strings.intakeNoDamages, style: t.bodyLarge),
                    ),
                  ],
                ),
              ),
            const SizedBox(height: RodiSpace.xs),
            for (var i = 0; i < view.rows.length; i++)
              _RowCard(
                key: Key('intakeRow-${view.rows[i].number}'),
                row: view.rows[i],
                first: i == 0,
                api: widget.api,
                inspectionId: widget.inspectionId,
              ),
            for (final line in [
              view.cleanLine,
              view.unseenLine,
              view.discardedLine,
              view.noPinNote,
            ])
              if (line != null)
                Padding(
                  padding: const EdgeInsets.only(top: RodiSpace.s),
                  child: Text(line, style: t.bodyMedium),
                ),
            if (!signed) ...[
              const SizedBox(height: RodiSpace.xl),
              Text(Strings.intakeDataTitle, style: t.headlineSmall),
              const SizedBox(height: RodiSpace.m),
              _field(
                const Key('fieldCustomer'),
                _customer,
                Strings.intakeCustomerName,
                Strings.intakeNameMaxChars,
              ),
              _field(
                const Key('fieldReceptionist'),
                _receptionist,
                Strings.intakeReceptionist,
                Strings.intakeNameMaxChars,
              ),
              _field(
                const Key('fieldObservations'),
                _observations,
                Strings.intakeObservations,
                Strings.intakeObservationsMaxChars,
                lines: 3,
                hint: Strings.intakeObservationsHint,
              ),
              _tick(
                const Key('tickAccepted'),
                _accepted,
                Strings.intakeTick1,
                (v) => setState(() => _accepted = v),
              ),
              if (_needsPending)
                _tick(
                  const Key('tickPending'),
                  _acceptedPending,
                  Strings.intakeTick2,
                  (v) => setState(() => _acceptedPending = v),
                ),
            ],
            const SizedBox(height: RodiSpace.l),
            Text(view.footer, style: t.bodySmall),
            if (signed) ...[
              const SizedBox(height: RodiSpace.l),
              OutlinedButton(
                key: const Key('backToReport'),
                onPressed: widget.onBackToReport,
                child: const Text(Strings.intakeBackToReport),
              ),
            ],
            const SizedBox(height: RodiSpace.m),
          ],
        ),
      ),
    );
  }

  Widget _field(
    Key key,
    TextEditingController controller,
    String label,
    int maxChars, {
    int lines = 1,
    String? hint,
  }) => Padding(
    padding: const EdgeInsets.only(bottom: RodiSpace.m),
    child: TextField(
      key: key,
      controller: controller,
      maxLength: maxChars,
      maxLines: lines,
      textCapitalization: TextCapitalization.sentences,
      decoration: InputDecoration(
        labelText: label,
        hintText: hint,
        counterText: '',
        alignLabelWithHint: lines > 1,
      ),
    ),
  );

  /// Ink square with a yellow check, big enough to hit with a thumb (the whole row is the target).
  Widget _tick(Key key, bool value, String text, ValueChanged<bool> onChanged) {
    return CheckboxListTile(
      key: key,
      contentPadding: EdgeInsets.zero,
      controlAffinity: ListTileControlAffinity.leading,
      value: value,
      onChanged: (v) {
        HapticFeedback.selectionClick();
        onChanged(v ?? false);
      },
      checkColor: RodiColors.yellow,
      activeColor: RodiColors.ink,
      checkboxScaleFactor: 1.3,
      side: const BorderSide(color: RodiColors.ink, width: 2),
      checkboxShape: RoundedRectangleBorder(
        borderRadius: BorderRadius.circular(5),
      ),
      title: Text(text, style: Theme.of(context).textTheme.bodyMedium),
    );
  }

  Widget _conformityStatus(IntakeView view) {
    final c = view.conformity;
    final t = Theme.of(context).textTheme;
    final (Widget icon, String text, bool showDate) = switch (c.state) {
      SignatureState.signed => (
        const Icon(Icons.verified, color: RodiColors.ok, size: 22),
        Strings.intakeSigned(c.signedAtText),
        false,
      ),
      SignatureState.stale => (
        const Icon(
          Icons.warning_amber_rounded,
          color: RodiColors.changeInk,
          size: 22,
        ),
        Strings.intakeStale,
        false,
      ),
      _ => (const _DashedRing(), Strings.intakeUnsigned, true),
    };
    return AnimatedContainer(
      key: const Key('conformityStatus'),
      duration: RodiMotion.of(context, RodiMotion.base),
      padding: const EdgeInsets.symmetric(
        horizontal: RodiSpace.m,
        vertical: RodiSpace.m,
      ),
      decoration: BoxDecoration(
        color: switch (c.state) {
          SignatureState.signed => RodiColors.okSoft,
          SignatureState.stale => RodiColors.changeSoft,
          _ => RodiColors.mist,
        },
        borderRadius: BorderRadius.circular(RodiRadius.s + 2),
      ),
      child: Row(
        children: [
          icon,
          const SizedBox(width: RodiSpace.m),
          Expanded(
            child: Text(
              text,
              style: t.titleSmall?.copyWith(fontWeight: FontWeight.w800),
            ),
          ),
          if (showDate && view.dateText.isNotEmpty)
            Text(
              view.dateText,
              style: t.titleSmall?.copyWith(fontFeatures: tabularFigures),
            ),
        ],
      ),
    );
  }

  Widget _actions(IntakeView view) {
    final signed = view.conformity.state == SignatureState.signed;
    const spinner = SizedBox(
      width: 20,
      height: 20,
      child: CircularProgressIndicator(strokeWidth: 2),
    );
    if (signed) {
      return SheetActionBar(
        primary: FilledButton.icon(
          key: const Key('shareIntake'),
          onPressed: _sharing ? null : _share,
          icon: _sharing ? spinner : const Icon(Icons.ios_share),
          label: Text(
            _sharing ? Strings.intakePreparingPdf : Strings.intakeSharePdf,
          ),
        ),
        secondary: SquareIconButton(
          buttonKey: const Key('downloadIntake'),
          icon: Icons.download_rounded,
          tooltip: Strings.downloadPdf,
          onPressed: _sharing ? null : _download,
        ),
      );
    }
    return SheetActionBar(
      hint: _canSign
          ? null
          : Text(
              Strings.intakeTickRequired,
              key: const Key('tickHint'),
              style: Theme.of(context).textTheme.bodySmall,
            ),
      primary: FilledButton.icon(
        key: const Key('signButton'),
        onPressed: _canSign ? _sign : null,
        icon: const Icon(Icons.draw),
        label: const Text(Strings.intakeSign),
      ),
      secondary: SquareIconButton(
        buttonKey: const Key('shareIntakeIcon'),
        icon: _sharing ? Icons.hourglass_top_rounded : Icons.ios_share,
        tooltip: Strings.intakeSharePdfShort,
        onPressed: _sharing ? null : _share,
      ),
    );
  }
}

/// Dashed ring: "pending" without relying on colour.
class _DashedRing extends StatelessWidget {
  const _DashedRing();

  @override
  Widget build(BuildContext context) => const SizedBox.square(
    dimension: 22,
    child: CustomPaint(painter: _RingPainter()),
  );
}

class _RingPainter extends CustomPainter {
  const _RingPainter();

  @override
  void paint(Canvas canvas, Size size) {
    final paint = Paint()
      ..style = PaintingStyle.stroke
      ..strokeWidth = 2.2
      ..strokeCap = StrokeCap.round
      ..color = RodiColors.changeInk;
    final rect = Rect.fromLTWH(2, 2, size.width - 4, size.height - 4);
    const dashes = 8;
    const turn = 2 * 3.141592653589793;
    for (var i = 0; i < dashes; i++) {
      canvas.drawArc(rect, i * turn / dashes, turn / dashes / 2, false, paint);
    }
  }

  @override
  bool shouldRepaint(_RingPainter old) => false;
}

/// One damage: photo crop, "N. title", zone and video time, status chip.
class _RowCard extends StatelessWidget {
  const _RowCard({
    super.key,
    required this.row,
    required this.first,
    required this.api,
    required this.inspectionId,
  });

  final IntakeRow row;
  final bool first;
  final RodiApi api;
  final String inspectionId;

  @override
  Widget build(BuildContext context) {
    final t = Theme.of(context).textTheme;
    final ref = row.cropRef ?? row.overviewRef;
    final statusText = row.statusLabel.isNotEmpty
        ? row.statusLabel
        : (row.status == IntakeRowStatus.confirmed
              ? Strings.intakeConfirmed
              : Strings.intakePending);
    final seen = row.seenText;
    return Container(
      padding: const EdgeInsets.symmetric(vertical: RodiSpace.m),
      decoration: BoxDecoration(
        border: first
            ? null
            : const Border(top: BorderSide(color: RodiColors.line)),
      ),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          _Thumb(api: api, inspectionId: inspectionId, ref: ref),
          const SizedBox(width: RodiSpace.m),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  '${row.number}. ${row.damageText}',
                  key: Key('pin-${row.number}'),
                  style: t.titleMedium?.copyWith(fontSize: 15, height: 1.25),
                ),
                Wrap(
                  spacing: RodiSpace.xs + 2,
                  children: [
                    Text(row.zoneText, style: t.bodySmall),
                    if (seen != null && seen.isNotEmpty)
                      Text('· $seen', style: t.bodySmall),
                  ],
                ),
                const SizedBox(height: RodiSpace.s),
                StatusChip(
                  key: Key('badge-${row.number}'),
                  label: statusText,
                  icon: intakeStatusIcon(row.status),
                  background: intakeStatusSoft(row.status),
                  foreground: intakeStatusColor(row.status),
                ),
                if (row.pendingExplain != null)
                  Padding(
                    padding: const EdgeInsets.only(top: RodiSpace.xs),
                    child: Text(row.pendingExplain!, style: t.bodySmall),
                  ),
              ],
            ),
          ),
        ],
      ),
    );
  }
}

/// Thumbnail loaded once through the scoped artifacts route; any failure shows the placeholder.
class _Thumb extends StatefulWidget {
  const _Thumb({
    required this.api,
    required this.inspectionId,
    required this.ref,
  });

  final RodiApi api;
  final String inspectionId;
  final String? ref;

  @override
  State<_Thumb> createState() => _ThumbState();
}

class _ThumbState extends State<_Thumb> {
  static const double _size = 76;
  Future<Uint8List?>? _future;

  @override
  void initState() {
    super.initState();
    final ref = widget.ref;
    if (ref != null) _future = _fetch(ref);
  }

  Future<Uint8List?> _fetch(String ref) async {
    try {
      return await widget.api.getArtifact(widget.inspectionId, ref);
    } on Exception {
      return null;
    }
  }

  Widget _placeholder() => Container(
    key: const Key('thumbPlaceholder'),
    width: _size,
    height: _size,
    decoration: BoxDecoration(
      color: RodiColors.mist,
      borderRadius: BorderRadius.circular(RodiRadius.s),
    ),
    padding: const EdgeInsets.all(RodiSpace.xs),
    alignment: Alignment.center,
    child: Column(
      mainAxisSize: MainAxisSize.min,
      children: [
        const Icon(
          Icons.image_not_supported_outlined,
          size: 18,
          color: RodiColors.steel,
        ),
        Text(
          Strings.intakeImageMissing,
          textAlign: TextAlign.center,
          style: Theme.of(
            context,
          ).textTheme.labelSmall?.copyWith(fontSize: 9, letterSpacing: 0),
        ),
      ],
    ),
  );

  @override
  Widget build(BuildContext context) {
    final future = _future;
    if (future == null) return _placeholder();
    return FutureBuilder<Uint8List?>(
      future: future,
      builder: (context, snap) {
        if (snap.connectionState != ConnectionState.done) {
          // Skeleton while the crop loads: same box, so nothing jumps when the photo arrives.
          return Container(
            key: const Key('thumbLoading'),
            width: _size,
            height: _size,
            decoration: BoxDecoration(
              color: RodiColors.mist,
              borderRadius: BorderRadius.circular(RodiRadius.s),
            ),
          );
        }
        final bytes = snap.data;
        if (bytes == null || bytes.isEmpty) return _placeholder();
        return ClipRRect(
          borderRadius: BorderRadius.circular(RodiRadius.s),
          child: Image.memory(
            bytes,
            key: const Key('thumbImage'),
            width: _size,
            height: _size,
            fit: BoxFit.cover,
            frameBuilder: (context, child, frame, sync) => AnimatedOpacity(
              opacity: frame == null && !sync ? 0 : 1,
              duration: RodiMotion.of(context, RodiMotion.base),
              child: child,
            ),
            errorBuilder: (_, _, _) => _placeholder(),
          ),
        );
      },
    );
  }
}
