import 'dart:typed_data';

import 'package:flutter/material.dart';

import '../api/api_client.dart';
import '../api/rodi_api.dart';
import '../l10n/strings.dart';
import '../models/models.dart';
import '../report/sharer.dart';
import 'signature_screen.dart';

/// Colour per row status (never the only signal: icon and word always accompany it).
Color intakeStatusColor(IntakeRowStatus s) => switch (s) {
  IntakeRowStatus.confirmed => const Color(0xFFB71C1C),
  _ => const Color(0xFF8D6E00),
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
    this.stagePdf = stagePdfInTemp,
    this.initialReceptionist,
    this.onReceptionistChanged,
  });

  final RodiApi api;
  final String inspectionId;
  final VoidCallback onBackToReport;
  final Sharer sharer;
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

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(title: const Text(Strings.intakeTitle)),
      body: SafeArea(child: _body()),
    );
  }

  Widget _body() {
    if (_loading) {
      return const Center(
        key: Key('intakeLoading'),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            CircularProgressIndicator(),
            SizedBox(height: 12),
            Text(Strings.intakeLoading),
          ],
        ),
      );
    }
    final view = _view;
    if (_error != null || view == null) {
      return Center(
        key: const Key('intakeError'),
        child: Padding(
          padding: const EdgeInsets.all(24),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              const Icon(Icons.info_outline, size: 40),
              const SizedBox(height: 12),
              Text(
                _error ?? Strings.errBadResponse,
                textAlign: TextAlign.center,
              ),
              const SizedBox(height: 16),
              FilledButton(
                key: const Key('intakeRetry'),
                onPressed: _load,
                style: FilledButton.styleFrom(minimumSize: const Size(160, 52)),
                child: const Text(Strings.retry),
              ),
            ],
          ),
        ),
      );
    }
    return Column(
      children: [
        Expanded(child: _content(view)),
        _actions(view),
      ],
    );
  }

  Widget _content(IntakeView view) {
    final theme = Theme.of(context);
    final confirmed = view.rows
        .where((r) => r.status == IntakeRowStatus.confirmed)
        .length;
    final pending = view.rows.length - confirmed;
    final signed = view.conformity.state == SignatureState.signed;
    return ListView(
      key: const Key('intakePreview'),
      padding: const EdgeInsets.fromLTRB(16, 8, 16, 8),
      children: [
        Text(view.workshopName, style: theme.textTheme.titleMedium),
        Text(view.title, style: theme.textTheme.headlineSmall),
        const SizedBox(height: 4),
        Text(
          [
            if (view.plate != null && view.plate!.isNotEmpty) view.plate!,
            view.dateText,
          ].join('  ·  '),
        ),
        const SizedBox(height: 12),
        if (view.isMock && view.mockBanner != null)
          Container(
            key: const Key('intakeMockBanner'),
            margin: const EdgeInsets.only(bottom: 12),
            padding: const EdgeInsets.all(10),
            color: theme.colorScheme.errorContainer,
            child: Text(view.mockBanner!),
          ),
        Card(
          child: Padding(
            padding: const EdgeInsets.all(12),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  Strings.intakeCounts(
                    view.rows.length,
                    confirmed,
                    pending,
                    view.discardedCount,
                  ),
                  key: const Key('intakeCounts'),
                  style: theme.textTheme.titleMedium,
                ),
                const SizedBox(height: 4),
                Text(view.summary),
                if (view.inconclusiveNote != null) ...[
                  const SizedBox(height: 4),
                  Text(view.inconclusiveNote!),
                ],
              ],
            ),
          ),
        ),
        if (view.rows.isEmpty &&
            view.inconclusiveNote == null &&
            view.unseenLine == null)
          const Padding(
            padding: EdgeInsets.symmetric(vertical: 8),
            child: Text(Strings.intakeNoDamages, key: Key('intakeNoDamages')),
          ),
        for (final row in view.rows)
          _RowCard(
            key: Key('intakeRow-${row.number}'),
            row: row,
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
              padding: const EdgeInsets.only(top: 6),
              child: Text(line, style: theme.textTheme.bodyMedium),
            ),
        const SizedBox(height: 16),
        _conformityStatus(view.conformity),
        if (!signed) ...[
          const SizedBox(height: 8),
          CheckboxListTile(
            key: const Key('tickAccepted'),
            contentPadding: EdgeInsets.zero,
            controlAffinity: ListTileControlAffinity.leading,
            value: _accepted,
            onChanged: (v) => setState(() => _accepted = v ?? false),
            title: const Text(Strings.intakeTick1),
          ),
          if (_needsPending)
            CheckboxListTile(
              key: const Key('tickPending'),
              contentPadding: EdgeInsets.zero,
              controlAffinity: ListTileControlAffinity.leading,
              value: _acceptedPending,
              onChanged: (v) => setState(() => _acceptedPending = v ?? false),
              title: const Text(Strings.intakeTick2),
            ),
          const SizedBox(height: 8),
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
          ),
        ],
        const SizedBox(height: 8),
        Text(view.footer, style: theme.textTheme.bodySmall),
      ],
    );
  }

  Widget _field(
    Key key,
    TextEditingController controller,
    String label,
    int maxChars, {
    int lines = 1,
  }) => Padding(
    padding: const EdgeInsets.only(bottom: 8),
    child: TextField(
      key: key,
      controller: controller,
      maxLength: maxChars,
      maxLines: lines,
      decoration: InputDecoration(
        labelText: label,
        border: const OutlineInputBorder(),
      ),
    ),
  );

  Widget _conformityStatus(IntakeConformity c) {
    final (IconData icon, String text, Color color) = switch (c.state) {
      SignatureState.signed => (
        Icons.verified,
        Strings.intakeSigned(c.signedAtText),
        const Color(0xFF2E7D32),
      ),
      SignatureState.stale => (
        Icons.warning_amber_rounded,
        Strings.intakeStale,
        const Color(0xFFC25400),
      ),
      _ => (Icons.edit_note, Strings.intakeUnsigned, const Color(0xFF616161)),
    };
    return Row(
      key: const Key('conformityStatus'),
      children: [
        Icon(icon, color: color),
        const SizedBox(width: 8),
        Expanded(
          child: Text(
            text,
            style: TextStyle(color: color, fontWeight: FontWeight.w600),
          ),
        ),
      ],
    );
  }

  Widget _actions(IntakeView view) {
    final signed = view.conformity.state == SignatureState.signed;
    return Padding(
      padding: const EdgeInsets.fromLTRB(16, 8, 16, 12),
      child: Column(
        mainAxisSize: MainAxisSize.min,
        children: [
          if (signed) ...[
            FilledButton.icon(
              key: const Key('shareIntake'),
              onPressed: _sharing ? null : _share,
              icon: _sharing
                  ? const SizedBox(
                      width: 20,
                      height: 20,
                      child: CircularProgressIndicator(strokeWidth: 2),
                    )
                  : const Icon(Icons.ios_share),
              label: Text(
                _sharing ? Strings.intakePreparingPdf : Strings.intakeSharePdf,
              ),
              style: FilledButton.styleFrom(
                minimumSize: const Size.fromHeight(56),
              ),
            ),
            const SizedBox(height: 8),
            OutlinedButton(
              key: const Key('backToReport'),
              onPressed: widget.onBackToReport,
              style: OutlinedButton.styleFrom(
                minimumSize: const Size.fromHeight(52),
              ),
              child: const Text(Strings.intakeBackToReport),
            ),
          ] else ...[
            if (!_canSign)
              const Padding(
                padding: EdgeInsets.only(bottom: 6),
                child: Text(Strings.intakeTickRequired, key: Key('tickHint')),
              ),
            FilledButton.icon(
              key: const Key('signButton'),
              onPressed: _canSign ? _sign : null,
              icon: const Icon(Icons.draw),
              label: const Text(Strings.intakeSign),
              style: FilledButton.styleFrom(
                minimumSize: const Size.fromHeight(56),
              ),
            ),
          ],
        ],
      ),
    );
  }
}

class _RowCard extends StatelessWidget {
  const _RowCard({
    super.key,
    required this.row,
    required this.api,
    required this.inspectionId,
  });

  final IntakeRow row;
  final RodiApi api;
  final String inspectionId;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final color = intakeStatusColor(row.status);
    final ref = row.cropRef ?? row.overviewRef;
    final statusText = row.statusLabel.isNotEmpty
        ? row.statusLabel
        : (row.status == IntakeRowStatus.confirmed
              ? Strings.intakeConfirmed
              : Strings.intakePending);
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(12),
        child: Row(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Stack(
              children: [
                _Thumb(api: api, inspectionId: inspectionId, ref: ref),
                Positioned(
                  left: 0,
                  top: 0,
                  child: CircleAvatar(
                    radius: 12,
                    backgroundColor: color,
                    child: Text(
                      '${row.number}',
                      key: Key('pin-${row.number}'),
                      style: const TextStyle(
                        color: Colors.white,
                        fontSize: 12,
                        fontWeight: FontWeight.bold,
                      ),
                    ),
                  ),
                ),
              ],
            ),
            const SizedBox(width: 12),
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(row.zoneText, style: theme.textTheme.titleSmall),
                  Text(row.damageText),
                  const SizedBox(height: 6),
                  Container(
                    key: Key('badge-${row.number}'),
                    padding: const EdgeInsets.symmetric(
                      horizontal: 8,
                      vertical: 4,
                    ),
                    decoration: BoxDecoration(
                      border: Border.all(color: color, width: 1.5),
                      borderRadius: BorderRadius.circular(16),
                    ),
                    child: Row(
                      mainAxisSize: MainAxisSize.min,
                      children: [
                        Icon(
                          intakeStatusIcon(row.status),
                          size: 16,
                          color: color,
                        ),
                        const SizedBox(width: 4),
                        Flexible(
                          child: Text(
                            statusText,
                            style: TextStyle(
                              color: color,
                              fontWeight: FontWeight.w600,
                            ),
                          ),
                        ),
                      ],
                    ),
                  ),
                  if (row.pendingExplain != null)
                    Padding(
                      padding: const EdgeInsets.only(top: 4),
                      child: Text(
                        row.pendingExplain!,
                        style: theme.textTheme.bodySmall,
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
    width: 84,
    height: 84,
    color: Colors.grey.shade300,
    padding: const EdgeInsets.all(4),
    alignment: Alignment.center,
    child: const Text(
      Strings.intakeImageMissing,
      textAlign: TextAlign.center,
      style: TextStyle(fontSize: 11),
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
          return const SizedBox(width: 84, height: 84);
        }
        final bytes = snap.data;
        if (bytes == null || bytes.isEmpty) return _placeholder();
        return ClipRRect(
          borderRadius: BorderRadius.circular(6),
          child: Image.memory(
            bytes,
            key: const Key('thumbImage'),
            width: 84,
            height: 84,
            fit: BoxFit.cover,
            errorBuilder: (_, _, _) => _placeholder(),
          ),
        );
      },
    );
  }
}
