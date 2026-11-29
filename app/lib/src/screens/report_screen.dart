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
import '../widgets/report_tyre_map.dart';
import '../widgets/report_tyre_tile.dart';
import '../widgets/sheet_action_bar.dart';
import '../widgets/tyre_loader.dart';

export '../widgets/report_status.dart'
    show reportStateColor, reportStateIcon, reportStateTextColor;

/// "Informe para el cliente": native preview of the server's localised report plus PDF sharing.
/// All report texts come from the server; this screen only lays them out. The tyre cross-section, the sidewall
/// code and the body-work plan use the inspection and intake sheet, fetched best-effort: a block whose data is
/// missing is left out (never filled in).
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
  Inspection? _inspection;
  IntakeView? _intake;
  String? _error;
  bool _loading = true;
  bool _sharing = false;
  bool _extrasRequested = false;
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
      if (!_extrasRequested) {
        _extrasRequested = true;
        _loadExtras();
      }
    } on ApiException catch (e) {
      if (!mounted || ticket != _request) return;
      setState(() {
        _error = e.statusCode == 404 ? Strings.reportNotFound : e.message;
        _loading = false;
      });
    }
  }

  /// Inspection (zones, sidewall code) and intake sheet (damages, pins): extras that never block the report.
  Future<void> _loadExtras() async {
    Inspection? inspection;
    IntakeView? intake;
    await Future.wait([
      () async {
        try {
          inspection = await widget.api.getInspection(widget.inspectionId);
        } on Exception {
          inspection = null;
        }
      }(),
      () async {
        try {
          intake = await widget.api.getIntake(widget.inspectionId);
        } on Exception {
          intake = null;
        }
      }(),
    ]);
    if (!mounted) return;
    setState(() {
      _inspection = inspection;
      _intake = intake;
    });
  }

  void _setLang(ReportLang lang) {
    if (lang == _lang) return;
    HapticFeedback.selectionClick();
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
      if (await widget.saver.savePdf(pdf)) {
        HapticFeedback.lightImpact();
        _snack(Strings.pdfSaved);
      }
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
    final report = _report;
    return Scaffold(
      backgroundColor: RodiColors.white,
      appBar: AppBar(
        backgroundColor: RodiColors.white,
        title: const Text(
          Strings.reportScreenTitle,
          maxLines: 1,
          overflow: TextOverflow.ellipsis,
        ),
        actions: [
          Padding(
            padding: const EdgeInsets.only(right: RodiSpace.m),
            child: _LangSwitch(lang: _lang, onChanged: _setLang),
          ),
        ],
        bottom: const PreferredSize(
          preferredSize: Size.fromHeight(1),
          child: Divider(height: 1),
        ),
      ),
      body: SafeArea(
        bottom: false,
        child: Column(
          children: [
            Expanded(child: _body()),
            if (report != null && _error == null) _actions(),
          ],
        ),
      ),
    );
  }

  Widget _body() {
    final report = _report;
    if (_loading && report == null) {
      return const TyreLoadingView(
        key: Key('reportLoading'),
        title: Strings.reportLoadingTitle,
      );
    }
    if (_error != null || report == null) {
      return _ErrorView(
        key: const Key('reportError'),
        title: Strings.reportErrorTitle,
        message: _error ?? Strings.errBadResponse,
        retryKey: const Key('reportRetry'),
        onRetry: _load,
      );
    }
    return Stack(
      children: [
        _ReportPreview(
          report: report,
          inspection: _inspection,
          intake: _intake,
          onOpenIntake: widget.onOpenIntake,
          onNewInspection: widget.onNewInspection,
        ),
        // Switching language keeps the old report visible under a thin bar instead of blanking the screen.
        if (_loading)
          const Positioned(
            left: 0,
            right: 0,
            top: 0,
            child: LinearProgressIndicator(key: Key('reportReloading')),
          ),
      ],
    );
  }

  Widget _actions() {
    return SheetActionBar(
      primary: FilledButton.icon(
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
      secondary: SquareIconButton(
        buttonKey: const Key('downloadPdf'),
        icon: Icons.download_rounded,
        tooltip: Strings.downloadPdf,
        onPressed: _sharing ? null : _download,
      ),
    );
  }
}

/// ES / CA switch: two 48 dp-tall segments, the chosen one lifted on white.
class _LangSwitch extends StatelessWidget {
  const _LangSwitch({required this.lang, required this.onChanged});

  final ReportLang lang;
  final ValueChanged<ReportLang> onChanged;

  @override
  Widget build(BuildContext context) {
    Widget segment(ReportLang value, String short, String full) {
      final on = value == lang;
      return Semantics(
        button: true,
        selected: on,
        label: full,
        excludeSemantics: true,
        onTap: () => onChanged(value),
        child: InkWell(
          key: Key('lang-${value.wire}'),
          borderRadius: BorderRadius.circular(RodiRadius.s),
          onTap: () => onChanged(value),
          child: AnimatedContainer(
            duration: RodiMotion.of(context, RodiMotion.fast),
            curve: RodiMotion.curve,
            constraints: const BoxConstraints(minWidth: 44, minHeight: 40),
            alignment: Alignment.center,
            padding: const EdgeInsets.symmetric(horizontal: RodiSpace.m),
            decoration: BoxDecoration(
              color: on ? RodiColors.white : Colors.transparent,
              borderRadius: BorderRadius.circular(RodiRadius.s - 2),
              border: Border.all(
                color: on ? RodiColors.line : Colors.transparent,
              ),
            ),
            child: Text(
              short,
              style: Theme.of(context).textTheme.labelLarge?.copyWith(
                fontSize: 13,
                fontWeight: FontWeight.w800,
                letterSpacing: 0.4,
                color: on ? RodiColors.ink : const Color(0xFF5C5C63),
              ),
            ),
          ),
        ),
      );
    }

    return Container(
      key: const Key('langToggle'),
      padding: const EdgeInsets.all(2),
      decoration: BoxDecoration(
        color: RodiColors.mist,
        borderRadius: BorderRadius.circular(RodiRadius.s),
      ),
      child: Row(
        mainAxisSize: MainAxisSize.min,
        children: [
          segment(
            ReportLang.es,
            Strings.reportLangEsShort,
            Strings.reportLangEs,
          ),
          segment(
            ReportLang.ca,
            Strings.reportLangCaShort,
            Strings.reportLangCa,
          ),
        ],
      ),
    );
  }
}

class _ErrorView extends StatelessWidget {
  const _ErrorView({
    super.key,
    required this.title,
    required this.message,
    required this.retryKey,
    required this.onRetry,
  });

  final String title;
  final String message;
  final Key retryKey;
  final VoidCallback onRetry;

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
              child: const Icon(
                Icons.cloud_off_rounded,
                size: 36,
                color: RodiColors.graphite,
              ),
            ),
            const SizedBox(height: RodiSpace.l),
            Text(title, style: t.headlineSmall, textAlign: TextAlign.center),
            const SizedBox(height: RodiSpace.s),
            Text(message, style: t.bodyLarge, textAlign: TextAlign.center),
            const SizedBox(height: RodiSpace.xl),
            FilledButton(
              key: retryKey,
              onPressed: onRetry,
              style: FilledButton.styleFrom(minimumSize: const Size(160, 56)),
              child: const Text(Strings.retry),
            ),
          ],
        ),
      ),
    );
  }
}

class _ReportPreview extends StatelessWidget {
  const _ReportPreview({
    required this.report,
    required this.inspection,
    required this.intake,
    required this.onOpenIntake,
    required this.onNewInspection,
  });

  final ReportView report;
  final Inspection? inspection;
  final IntakeView? intake;
  final VoidCallback? onOpenIntake;
  final VoidCallback onNewInspection;

  static const _pad = EdgeInsets.symmetric(horizontal: RodiSpace.l);

  /// The inspection's three zone depths (interior, centre, exterior) when all three were measured.
  List<double>? _zones(TyrePosition p) {
    final tread = inspection?.tyre(p)?.tread;
    if (tread == null) return null;
    final out = <double>[];
    for (final zone in const [
      TreadZone.inner,
      TreadZone.centre,
      TreadZone.outer,
    ]) {
      final d = tread.zoneOf(zone)?.depthMm;
      if (d == null) return null;
      out.add(d);
    }
    return out;
  }

  @override
  Widget build(BuildContext context) {
    final t = Theme.of(context).textTheme;
    final measured = [
      for (final r in report.tyres)
        if (parseDepthMm(r.depthText) != null) r,
    ];
    final legend = gaugeLegend(report.legend);
    final extraLegend = _extraLegend(report.legend);
    // Open the worst tyre first (never an "ok" one: nothing to look at there).
    ReportTyreRow? worst;
    for (final r in report.tyres) {
      if (reportStateSeverity(r.state) > 0 &&
          (worst == null ||
              reportStateSeverity(r.state) >
                  reportStateSeverity(worst.state))) {
        worst = r;
      }
    }
    return SingleChildScrollView(
      key: const Key('reportPreview'),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          _Header(report: report, vehicle: inspection?.vehicle.makeModel),
          if (report.isMock) _MockBanner(text: report.mockBanner),
          _Verdict(report: report),
          CenteredContent(
            child: Padding(
              padding: _pad,
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  const SizedBox(height: RodiSpace.xl),
                  Text(Strings.reportDepthTitle, style: t.headlineSmall),
                  const SizedBox(height: RodiSpace.xs),
                  Text(Strings.reportDepthSub, style: t.bodyMedium),
                  const SizedBox(height: RodiSpace.m),
                  ReportTyreMap(tyres: report.tyres),
                  if (measured.isNotEmpty) ...[
                    const SizedBox(height: RodiSpace.s),
                    DepthGauge(
                      brackets: gaugeBrackets(report.tyres, report.axles),
                      legend: legend,
                      extraLines: extraLegend,
                    ),
                  ],
                  const SizedBox(height: RodiSpace.xl),
                  Text(Strings.reportTyresTitle, style: t.headlineSmall),
                  const SizedBox(height: RodiSpace.s),
                  Container(
                    decoration: const BoxDecoration(
                      border: Border(top: BorderSide(color: RodiColors.line)),
                    ),
                    child: Column(
                      children: [
                        for (final tyre in report.tyres)
                          ReportTyreTile(
                            row: tyre,
                            zones: _zones(tyre.position),
                            spec: inspection
                                ?.tyre(tyre.position)
                                ?.sidewall
                                ?.spec,
                            fieldConfidence:
                                inspection
                                    ?.tyre(tyre.position)
                                    ?.sidewall
                                    ?.fieldConfidence ??
                                const {},
                            initiallyExpanded: identical(tyre, worst),
                          ),
                      ],
                    ),
                  ),
                  if (report.notes.isNotEmpty) ...[
                    const SizedBox(height: RodiSpace.l),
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
                            Expanded(child: Text(note, style: t.bodyMedium)),
                          ],
                        ),
                      ),
                  ],
                  if (intake != null) _Bodywork(intake: intake!),
                  if (onOpenIntake != null) ...[
                    const SizedBox(height: RodiSpace.l),
                    _IntakeLink(intake: intake, onTap: onOpenIntake!),
                  ],
                  const SizedBox(height: RodiSpace.xl),
                  Text(report.footer, style: t.bodySmall),
                  const SizedBox(height: RodiSpace.l),
                  OutlinedButton(
                    key: const Key('newInspection'),
                    onPressed: onNewInspection,
                    child: const Text(Strings.reportNewInspection),
                  ),
                  const SizedBox(height: RodiSpace.xl),
                ],
              ),
            ),
          ),
        ],
      ),
    );
  }

  /// Legend lines after the four state definitions (e.g. "Medido: lectura clara ...").
  List<String> _extraLegend(List<String> lines) {
    var taken = 0;
    final out = <String>[];
    for (final line in lines) {
      final i = line.indexOf(':');
      if (taken < 4 && i > 0 && i < line.length - 1) {
        taken++;
        continue;
      }
      if (taken >= 4) out.add(line);
    }
    // Fewer than four state lines: the gauge uses the app texts, so show the server lines as they are.
    return taken < 4 ? List.of(lines) : out;
  }
}

class _Header extends StatelessWidget {
  const _Header({required this.report, required this.vehicle});

  final ReportView report;
  final String? vehicle;

  @override
  Widget build(BuildContext context) {
    final t = Theme.of(context).textTheme;
    final plate = report.plate;
    final meta = [
      if (report.workshopName.isNotEmpty) report.workshopName,
      if (vehicle != null && vehicle!.isNotEmpty) vehicle!,
      if (report.dateText.isNotEmpty) report.dateText,
    ].join('  ·  ');
    return Padding(
      padding: const EdgeInsets.fromLTRB(
        RodiSpace.l,
        RodiSpace.l,
        RodiSpace.l,
        RodiSpace.m,
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Row(
            crossAxisAlignment: CrossAxisAlignment.center,
            children: [
              const RodiLogo(height: 44),
              const Spacer(),
              if (plate != null && plate.isNotEmpty)
                Semantics(
                  label: '${report.plateLabel} $plate',
                  child: ExcludeSemantics(child: EuPlate(text: plate)),
                ),
            ],
          ),
          const SizedBox(height: RodiSpace.s),
          Text(
            meta,
            key: const Key('reportMeta'),
            textAlign: TextAlign.right,
            style: t.bodyMedium?.copyWith(color: t.bodySmall?.color),
          ),
        ],
      ),
    );
  }
}

/// Full-width yellow band: the recommendation first, in big type.
class _Verdict extends StatelessWidget {
  const _Verdict({required this.report});

  final ReportView report;

  @override
  Widget build(BuildContext context) {
    final t = Theme.of(context).textTheme;
    final axles = [...report.axles]
      ..sort(
        (a, b) => reportStateSeverity(
          b.state,
        ).compareTo(reportStateSeverity(a.state)),
      );
    final lead = axles.isEmpty ? null : axles.first;
    final others = axles.skip(1).toList();
    return Container(
      key: const Key('reportVerdict'),
      width: double.infinity,
      color: RodiColors.yellow,
      padding: const EdgeInsets.fromLTRB(
        RodiSpace.l,
        RodiSpace.xl - 2,
        RodiSpace.l,
        RodiSpace.xl - 4,
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(
            report.recommendationTitle.toUpperCase(),
            style: t.labelMedium?.copyWith(color: RodiColors.ink),
          ),
          const SizedBox(height: RodiSpace.xs),
          if (lead != null) ...[
            Text(
              lead.headline,
              style: t.displaySmall?.copyWith(color: RodiColors.ink),
            ),
            const SizedBox(height: RodiSpace.s),
            for (final s in lead.sentences)
              Padding(
                padding: const EdgeInsets.only(bottom: RodiSpace.xs),
                child: Text(
                  s,
                  style: t.bodyLarge?.copyWith(
                    color: RodiColors.ink,
                    fontSize: 15.5,
                  ),
                ),
              ),
            for (final a in others) ...[
              const SizedBox(height: RodiSpace.m),
              Container(
                height: 1,
                color: RodiColors.ink.withValues(alpha: 0.18),
              ),
              const SizedBox(height: RodiSpace.m),
              Text(
                a.headline,
                style: t.titleLarge?.copyWith(color: RodiColors.ink),
              ),
              for (final s in a.sentences)
                Text(
                  s,
                  style: t.bodyMedium?.copyWith(
                    color: RodiColors.ink,
                    fontSize: 15,
                  ),
                ),
            ],
            const SizedBox(height: RodiSpace.m),
            Row(
              key: const Key('reportVerdictFine'),
              children: [
                Icon(
                  reportStateIcon(lead.state),
                  size: 18,
                  color: RodiColors.ink,
                ),
                const SizedBox(width: RodiSpace.s),
                Expanded(
                  child: Text(
                    lead.stateLabel.isEmpty
                        ? Strings.reportRecommended
                        : '${lead.stateLabel} · ${Strings.reportRecommended}',
                    style: t.titleSmall?.copyWith(
                      color: RodiColors.ink,
                      fontWeight: FontWeight.w700,
                    ),
                  ),
                ),
              ],
            ),
          ],
        ],
      ),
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
      margin: const EdgeInsets.fromLTRB(
        RodiSpace.l,
        0,
        RodiSpace.l,
        RodiSpace.m,
      ),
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

/// "Carrocería": plan with numbered pins and one line per mark, from the intake sheet.
class _Bodywork extends StatelessWidget {
  const _Bodywork({required this.intake});

  final IntakeView intake;

  @override
  Widget build(BuildContext context) {
    final t = Theme.of(context).textTheme;
    final rows = intake.rows;
    final pins = [
      for (final p in intake.pins)
        DamagePlanPin(
          number: p.number,
          x: p.x,
          y: p.y,
          style: planPinStyleFor(p.status),
        ),
    ];
    return Column(
      key: const Key('reportBodywork'),
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        const SizedBox(height: RodiSpace.xl),
        Text(
          rows.isEmpty
              ? Strings.reportBodyTitle
              : Strings.reportBodyCount(rows.length),
          style: t.headlineSmall,
        ),
        const SizedBox(height: RodiSpace.s),
        if (pins.isNotEmpty) DamagePlan(pins: pins),
        if (rows.isEmpty)
          Padding(
            padding: const EdgeInsets.only(top: RodiSpace.xs),
            child: Text(
              intake.summary.isNotEmpty
                  ? intake.summary
                  : Strings.intakeNoDamages,
              style: t.bodyMedium,
            ),
          ),
        for (var i = 0; i < rows.length; i++)
          DamageLine(
            key: Key('reportDamage-${rows[i].number}'),
            first: i == 0,
            number: rows[i].number,
            style: planPinStyleFor(rows[i].status),
            title: rows[i].damageText,
            subtitle: [
              rows[i].zoneText,
              if (rows[i].status != IntakeRowStatus.confirmed)
                rows[i].statusLabel.isNotEmpty
                    ? rows[i].statusLabel
                    : Strings.intakePending,
            ].where((s) => s.isNotEmpty).join(' · '),
            trailing: rows[i].status == IntakeRowStatus.confirmed
                ? null
                : const Icon(
                    Icons.help_outline,
                    size: 20,
                    color: RodiColors.changeInk,
                  ),
          ),
        for (final line in [intake.cleanLine, intake.unseenLine])
          if (line != null)
            Padding(
              padding: const EdgeInsets.only(top: RodiSpace.s),
              child: Text(line, style: t.bodySmall),
            ),
      ],
    );
  }
}

/// Card to the intake sheet and signature: dark square icon, yellow glyph.
class _IntakeLink extends StatelessWidget {
  const _IntakeLink({required this.intake, required this.onTap});

  final IntakeView? intake;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    final t = Theme.of(context).textTheme;
    final sub = switch (intake?.conformity.state) {
      SignatureState.signed => Strings.reportLinkSubSigned,
      SignatureState.stale => Strings.intakeStale,
      SignatureState.unsigned => Strings.reportLinkSubUnsigned,
      _ => Strings.intakeEntryHint,
    };
    return Material(
      key: const Key('intakeCard'),
      color: RodiColors.white,
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.circular(RodiRadius.m),
        side: const BorderSide(color: RodiColors.line, width: 1.5),
      ),
      child: InkWell(
        borderRadius: BorderRadius.circular(RodiRadius.m),
        onTap: onTap,
        child: ConstrainedBox(
          constraints: const BoxConstraints(minHeight: 72),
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
                  child: const Icon(
                    Icons.assignment_outlined,
                    size: 22,
                    color: RodiColors.yellow,
                  ),
                ),
                const SizedBox(width: RodiSpace.m),
                Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Text(
                        Strings.intakeEntryCard,
                        style: t.titleMedium?.copyWith(fontSize: 15.5),
                      ),
                      Text(sub, style: t.bodySmall),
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
