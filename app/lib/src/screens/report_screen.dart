import 'package:flutter/material.dart';

import '../api/api_client.dart';
import '../api/rodi_api.dart';
import '../l10n/strings.dart';
import '../models/models.dart';
import '../report/sharer.dart';
import '../theme/rodi_theme.dart';

/// Colour per state (never the only signal: icon and the server's word always accompany it).
Color reportStateColor(ReportState s) => switch (s) {
  ReportState.ok => RodiColors.ok,
  ReportState.plan => RodiColors.plan,
  ReportState.change => RodiColors.change,
  ReportState.illegal => RodiColors.illegal,
  _ => RodiColors.unknown,
};

/// Distinct icon per state.
IconData reportStateIcon(ReportState s) => switch (s) {
  ReportState.ok => Icons.check_circle,
  ReportState.plan => Icons.schedule,
  ReportState.change => Icons.warning_amber_rounded,
  ReportState.illegal => Icons.dangerous,
  _ => Icons.help_outline,
};

/// "Informe para el cliente": native preview of the server's localised report plus PDF sharing.
/// All report texts come from the server; this screen only lays them out.
class ReportScreen extends StatefulWidget {
  const ReportScreen({
    super.key,
    required this.api,
    required this.inspectionId,
    required this.onNewInspection,
    this.onOpenIntake,
    this.sharer = const SharePlusSharer(),
    this.saver = const FileSaverPdfSaver(),
    this.stagePdf = stagePdfInTemp,
  });

  final RodiApi api;
  final String inspectionId;

  /// "Nueva inspección": back to the vehicle screen.
  final VoidCallback onNewInspection;

  /// Opens the intake sheet and signature; null hides the card.
  final VoidCallback? onOpenIntake;
  final Sharer sharer;
  final PdfSaver saver;
  final PdfStager stagePdf;

  @override
  State<ReportScreen> createState() => _ReportScreenState();
}

class _ReportScreenState extends State<ReportScreen> {
  ReportLang _lang = ReportLang.es;
  ReportView? _report;
  String? _error;
  bool _loading = true;
  bool _sharing = false;
  int _request = 0;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    final ticket = ++_request;
    setState(() {
      _loading = true;
      _error = null;
    });
    try {
      final report = await widget.api.getReport(widget.inspectionId, _lang);
      if (!mounted || ticket != _request) return;
      setState(() {
        _report = report;
        _loading = false;
      });
    } on ApiException catch (e) {
      if (!mounted || ticket != _request) return;
      setState(() {
        _error = e.statusCode == 404 ? Strings.reportNotFound : e.message;
        _loading = false;
      });
    }
  }

  void _setLang(ReportLang lang) {
    if (lang == _lang) return;
    _lang = lang;
    _load();
  }

  void _snack(String text) {
    if (!mounted) return;
    ScaffoldMessenger.of(context)
      ..hideCurrentSnackBar()
      ..showSnackBar(SnackBar(content: Text(text)));
  }

  Future<void> _share() async {
    if (_sharing) return;
    setState(() => _sharing = true);
    try {
      final pdf = await widget.api.getReportPdf(widget.inspectionId, _lang);
      final path = await widget.stagePdf(pdf);
      await widget.sharer.sharePdf(path, subject: _report?.title);
    } on ApiException catch (e) {
      _snack(e.statusCode == 404 ? Strings.reportNotFound : e.message);
    } on Exception {
      _snack(Strings.reportShareFailed);
    } finally {
      if (mounted) setState(() => _sharing = false);
    }
  }

  /// "Descargar PDF": same PDF as the share, saved where the user chooses.
  Future<void> _download() async {
    if (_sharing) return;
    setState(() => _sharing = true);
    try {
      final pdf = await widget.api.getReportPdf(widget.inspectionId, _lang);
      if (await widget.saver.savePdf(pdf)) _snack(Strings.pdfSaved);
    } on ApiException catch (e) {
      _snack(e.statusCode == 404 ? Strings.reportNotFound : e.message);
    } on Exception {
      _snack(Strings.pdfSaveFailed);
    } finally {
      if (mounted) setState(() => _sharing = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(title: const Text(Strings.reportScreenTitle)),
      body: SafeArea(
        child: Column(
          children: [
            Padding(
              padding: const EdgeInsets.fromLTRB(
                RodiSpace.xl,
                RodiSpace.s,
                RodiSpace.xl,
                RodiSpace.m,
              ),
              child: SegmentedButton<ReportLang>(
                key: const Key('langToggle'),
                segments: const [
                  ButtonSegment(
                    value: ReportLang.es,
                    label: Text(Strings.reportLangEs),
                  ),
                  ButtonSegment(
                    value: ReportLang.ca,
                    label: Text(Strings.reportLangCa),
                  ),
                ],
                selected: {_lang},
                onSelectionChanged: (s) => _setLang(s.first),
              ),
            ),
            Expanded(child: _body()),
            _actions(),
          ],
        ),
      ),
    );
  }

  Widget _body() {
    if (_loading) {
      return ListView(
        key: const Key('reportLoading'),
        physics: const NeverScrollableScrollPhysics(),
        padding: const EdgeInsets.symmetric(horizontal: RodiSpace.xl),
        children: [
          const LinearProgressIndicator(),
          const SizedBox(height: RodiSpace.l),
          Text(
            Strings.reportLoading,
            style: Theme.of(context).textTheme.bodyMedium,
          ),
          const SizedBox(height: RodiSpace.l),
          for (var i = 0; i < 3; i++) const _PlaceholderCard(),
        ],
      );
    }
    final report = _report;
    if (_error != null || report == null) {
      return Center(
        key: const Key('reportError'),
        child: Padding(
          padding: const EdgeInsets.all(RodiSpace.xl),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              const Icon(Icons.cloud_off, size: 40, color: RodiColors.steel),
              const SizedBox(height: RodiSpace.m),
              Text(
                _error ?? Strings.errBadResponse,
                textAlign: TextAlign.center,
              ),
              const SizedBox(height: RodiSpace.l),
              FilledButton(
                key: const Key('reportRetry'),
                onPressed: _load,
                style: FilledButton.styleFrom(minimumSize: const Size(160, 56)),
                child: const Text(Strings.retry),
              ),
            ],
          ),
        ),
      );
    }
    return _ReportPreview(report: report);
  }

  Widget _actions() {
    return Padding(
      padding: const EdgeInsets.fromLTRB(
        RodiSpace.xl,
        RodiSpace.s,
        RodiSpace.xl,
        RodiSpace.l,
      ),
      child: Column(
        mainAxisSize: MainAxisSize.min,
        children: [
          if (widget.onOpenIntake != null) ...[
            Card(
              key: const Key('intakeCard'),
              margin: EdgeInsets.zero,
              child: ListTile(
                leading: const Icon(Icons.assignment_outlined),
                title: const Text(Strings.intakeEntryCard),
                subtitle: const Text(Strings.intakeEntryHint),
                trailing: const Icon(Icons.chevron_right),
                minVerticalPadding: RodiSpace.m,
                onTap: widget.onOpenIntake,
              ),
            ),
            const SizedBox(height: RodiSpace.m),
          ],
          FilledButton.icon(
            key: const Key('sharePdf'),
            onPressed: _sharing ? null : _share,
            icon: _sharing
                ? const SizedBox(
                    width: 20,
                    height: 20,
                    child: CircularProgressIndicator(strokeWidth: 2),
                  )
                : const Icon(Icons.ios_share),
            label: Text(
              _sharing ? Strings.reportPreparingPdf : Strings.reportSharePdf,
            ),
          ),
          const SizedBox(height: RodiSpace.s),
          OutlinedButton.icon(
            key: const Key('downloadPdf'),
            onPressed: _sharing ? null : _download,
            icon: const Icon(Icons.download_rounded),
            label: const Text(Strings.downloadPdf),
          ),
          const SizedBox(height: RodiSpace.s),
          OutlinedButton(
            key: const Key('newInspection'),
            onPressed: widget.onNewInspection,
            child: const Text(Strings.reportNewInspection),
          ),
        ],
      ),
    );
  }
}

class _ReportPreview extends StatelessWidget {
  const _ReportPreview({required this.report});

  final ReportView report;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final plate = report.plate;
    return ListView(
      key: const Key('reportPreview'),
      padding: const EdgeInsets.symmetric(horizontal: RodiSpace.xl),
      children: [
        Text(report.workshopName, style: theme.textTheme.labelSmall),
        const SizedBox(height: RodiSpace.xs),
        Text(report.title, style: theme.textTheme.headlineSmall),
        const SizedBox(height: RodiSpace.xs),
        Text(
          [
            if (plate != null && plate.isNotEmpty)
              '${report.plateLabel}: $plate',
            '${report.dateLabel}: ${report.dateText}',
          ].join('  ·  '),
          style: theme.textTheme.bodySmall,
        ),
        const SizedBox(height: RodiSpace.l),
        if (report.isMock) _MockBanner(text: report.mockBanner),
        Text(report.recommendationTitle, style: theme.textTheme.titleLarge),
        const SizedBox(height: RodiSpace.m),
        for (final axle in report.axles) _AxleCard(axle: axle),
        const SizedBox(height: RodiSpace.s),
        for (final tyre in report.tyres) _TyreCard(tyre: tyre),
        if (report.notes.isNotEmpty) ...[
          const SizedBox(height: RodiSpace.s),
          for (final note in report.notes)
            Padding(
              padding: const EdgeInsets.only(bottom: RodiSpace.xs),
              child: Row(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  const Icon(
                    Icons.info_outline,
                    size: 18,
                    color: RodiColors.steel,
                  ),
                  const SizedBox(width: RodiSpace.s),
                  Expanded(child: Text(note)),
                ],
              ),
            ),
        ],
        const SizedBox(height: RodiSpace.l),
        Text(report.legendTitle, style: theme.textTheme.titleSmall),
        for (final line in report.legend)
          Padding(
            padding: const EdgeInsets.only(top: RodiSpace.xs),
            child: Text(line, style: theme.textTheme.bodySmall),
          ),
        const SizedBox(height: RodiSpace.l),
        Text(report.footer, style: theme.textTheme.bodySmall),
        const SizedBox(height: RodiSpace.l),
      ],
    );
  }
}

class _MockBanner extends StatelessWidget {
  const _MockBanner({required this.text});

  final String? text;

  @override
  Widget build(BuildContext context) {
    return Container(
      key: const Key('mockBanner'),
      margin: const EdgeInsets.only(bottom: RodiSpace.l),
      padding: const EdgeInsets.all(RodiSpace.m),
      decoration: BoxDecoration(
        color: RodiColors.yellowSoft,
        border: Border.all(color: RodiColors.ink, width: 1.5),
        borderRadius: BorderRadius.circular(RodiRadius.m),
      ),
      child: Row(
        children: [
          const Icon(Icons.science_outlined, color: RodiColors.ink),
          const SizedBox(width: RodiSpace.s),
          Expanded(
            child: Text(
              text ?? '',
              style: Theme.of(context).textTheme.titleSmall,
            ),
          ),
        ],
      ),
    );
  }
}

/// Icon + word + colour, so the state reads in greyscale too.
class _StateBadge extends StatelessWidget {
  const _StateBadge({
    required this.state,
    required this.label,
    this.large = false,
  });

  final ReportState state;
  final String label;
  final bool large;

  @override
  Widget build(BuildContext context) {
    final color = reportStateColor(state);
    final word = label.isEmpty ? Strings.treadUnknown : label;
    return Container(
      key: Key('badge-${state.name}'),
      padding: EdgeInsets.symmetric(
        horizontal: large ? RodiSpace.m : RodiSpace.s,
        vertical: RodiSpace.xs,
      ),
      decoration: BoxDecoration(
        color: color.withValues(alpha: 0.12),
        border: Border.all(color: color, width: 1.5),
        borderRadius: BorderRadius.circular(RodiRadius.s),
      ),
      child: Row(
        mainAxisSize: MainAxisSize.min,
        children: [
          Icon(reportStateIcon(state), size: large ? 24 : 18, color: color),
          const SizedBox(width: RodiSpace.xs + 2),
          // Ink text: the amber state colour is not readable as text on white.
          Text(
            word,
            style: Theme.of(context).textTheme.labelLarge?.copyWith(
              color: RodiColors.ink,
              fontSize: large ? 16 : 14,
            ),
          ),
        ],
      ),
    );
  }
}

class _AxleCard extends StatelessWidget {
  const _AxleCard({required this.axle});

  final ReportAxleBlock axle;

  @override
  Widget build(BuildContext context) {
    final color = reportStateColor(axle.state);
    return Card(
      key: Key('axle-${axle.axle}'),
      margin: const EdgeInsets.only(bottom: RodiSpace.m),
      shape: RoundedRectangleBorder(
        side: BorderSide(color: color, width: 2),
        borderRadius: BorderRadius.circular(RodiRadius.m),
      ),
      child: Padding(
        padding: const EdgeInsets.all(RodiSpace.l),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(axle.headline, style: Theme.of(context).textTheme.titleLarge),
            const SizedBox(height: RodiSpace.s),
            _StateBadge(state: axle.state, label: axle.stateLabel, large: true),
            const SizedBox(height: RodiSpace.s),
            for (final s in axle.sentences)
              Padding(
                padding: const EdgeInsets.only(bottom: RodiSpace.xs),
                child: Text(s),
              ),
          ],
        ),
      ),
    );
  }
}

class _TyreCard extends StatelessWidget {
  const _TyreCard({required this.tyre});

  final ReportTyreRow tyre;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final depth = tyre.depthText ?? tyre.unmeasuredText ?? '';
    return Card(
      key: Key('tyre-${tyre.position.wire}'),
      margin: const EdgeInsets.only(bottom: RodiSpace.s),
      child: Padding(
        padding: const EdgeInsets.all(RodiSpace.l),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              children: [
                Expanded(
                  child: Text(
                    tyre.positionLabel,
                    style: theme.textTheme.titleMedium,
                  ),
                ),
                _StateBadge(state: tyre.state, label: tyre.stateLabel),
              ],
            ),
            const SizedBox(height: RodiSpace.xs),
            Text(
              depth,
              style: theme.textTheme.titleLarge?.copyWith(
                fontFeatures: tabularFigures,
              ),
            ),
            if (tyre.reliabilityLabel != null)
              Row(
                children: [
                  if (tyre.needsVerification)
                    const Padding(
                      padding: EdgeInsets.only(right: RodiSpace.xs),
                      child: Icon(Icons.visibility_outlined, size: 16),
                    ),
                  Text(tyre.reliabilityLabel!),
                ],
              ),
            Text(tyre.sizeText, style: theme.textTheme.bodySmall),
            Text(tyre.ageText, style: theme.textTheme.bodySmall),
          ],
        ),
      ),
    );
  }
}

/// Calm stand-in for a card while the report loads (static: no endless animation).
class _PlaceholderCard extends StatelessWidget {
  const _PlaceholderCard();

  @override
  Widget build(BuildContext context) => Card(
    margin: const EdgeInsets.only(bottom: RodiSpace.m),
    child: Padding(
      padding: const EdgeInsets.all(RodiSpace.l),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          for (final f in const [0.5, 0.8, 0.35]) ...[
            FractionallySizedBox(
              widthFactor: f,
              child: Container(
                height: 12,
                decoration: BoxDecoration(
                  color: RodiColors.mist,
                  borderRadius: BorderRadius.circular(RodiRadius.s / 2),
                ),
              ),
            ),
            const SizedBox(height: RodiSpace.m),
          ],
        ],
      ),
    ),
  );
}
