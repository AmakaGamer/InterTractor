import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import '../api/api_client.dart';
import '../api/rodi_api.dart';
import '../l10n/strings.dart';
import '../models/models.dart';
import '../theme/rodi_theme.dart';
import '../widgets/tyre_loader.dart';

/// Step 2 of the flow: optional plate / make-model, then create the inspection.
/// The plate is personal data: it is only sent to our backend, never logged.
class VehicleScreen extends StatefulWidget {
  const VehicleScreen({super.key, required this.api, required this.onStarted});

  final RodiApi api;

  /// Called once the server has created the inspection.
  final void Function(Inspection inspection) onStarted;

  @override
  State<VehicleScreen> createState() => _VehicleScreenState();
}

class _VehicleScreenState extends State<VehicleScreen> {
  final _plate = TextEditingController();
  final _makeModel = TextEditingController();
  final _plateFocus = FocusNode();
  bool _busy = false;
  bool _skipping = false;
  String? _error;

  @override
  void initState() {
    super.initState();
    _plateFocus.addListener(_refresh);
  }

  @override
  void dispose() {
    _plateFocus.dispose();
    _plate.dispose();
    _makeModel.dispose();
    super.dispose();
  }

  void _refresh() => setState(() {});

  /// Creates the inspection. [skip] ignores whatever was typed (the "Saltar" button).
  Future<void> _start({bool skip = false}) async {
    if (_busy) return; // double-tap safe
    HapticFeedback.selectionClick();
    setState(() {
      _busy = true;
      _skipping = skip;
      _error = null;
    });
    final vehicle = skip
        ? const Vehicle()
        : Vehicle(
            plate: _plate.text.trim().toUpperCase(),
            makeModel: _makeModel.text.trim(),
          );
    try {
      final inspection = await widget.api.createInspection(
        vehicle: vehicle.isEmpty ? null : vehicle,
      );
      if (!mounted) return;
      widget.onStarted(inspection);
    } on ApiException catch (e) {
      if (mounted) setState(() => _error = e.message);
    } on Exception {
      if (mounted) setState(() => _error = Strings.errUnexpected);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final text = Theme.of(context).textTheme;
    return Scaffold(
      appBar: AppBar(title: const Text(Strings.vehicleTitle)),
      body: SafeArea(
        child: SingleChildScrollView(
          padding: const EdgeInsets.fromLTRB(
            RodiSpace.xl - 2,
            RodiSpace.l,
            RodiSpace.xl - 2,
            RodiSpace.xl,
          ),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              Text(Strings.vehicleHeadline, style: text.displaySmall),
              const SizedBox(height: RodiSpace.xs),
              Text(
                Strings.vehicleSubtitle,
                style: text.bodyMedium?.copyWith(color: text.bodySmall?.color),
              ),
              const SizedBox(height: RodiSpace.xl),
              _FieldLabel(Strings.plateLabel),
              Semantics(
                label: Strings.plateLabel,
                child: _PlateField(controller: _plate, focus: _plateFocus),
              ),
              const SizedBox(height: RodiSpace.l),
              _FieldLabel(Strings.makeModelLabel),
              Semantics(
                label: Strings.makeModelLabel,
                child: TextField(
                  controller: _makeModel,
                  textInputAction: TextInputAction.done,
                  style: text.bodyLarge,
                  decoration: const InputDecoration(
                    prefixIcon: Icon(Icons.directions_car_outlined),
                  ),
                ),
              ),
              AnimatedSize(
                duration: RodiMotion.of(context, RodiMotion.base),
                curve: RodiMotion.curve,
                alignment: Alignment.topCenter,
                child: _error == null
                    ? const SizedBox(width: double.infinity)
                    : Padding(
                        padding: const EdgeInsets.only(top: RodiSpace.l),
                        child: Container(
                          key: const Key('vehicleError'),
                          padding: const EdgeInsets.all(RodiSpace.l),
                          decoration: BoxDecoration(
                            color: RodiColors.illegalSoft,
                            border: Border.all(color: RodiColors.illegal),
                            borderRadius: BorderRadius.circular(RodiRadius.m),
                          ),
                          child: Row(
                            children: [
                              const Icon(
                                Icons.error,
                                color: RodiColors.illegal,
                              ),
                              const SizedBox(width: RodiSpace.m),
                              Expanded(child: Text(_error!)),
                            ],
                          ),
                        ),
                      ),
              ),
            ],
          ),
        ),
      ),
      bottomNavigationBar: Material(
        color: RodiColors.white,
        child: DecoratedBox(
          decoration: const BoxDecoration(
            border: Border(top: BorderSide(color: RodiColors.line)),
          ),
          child: SafeArea(
            top: false,
            child: Padding(
              padding: const EdgeInsets.all(RodiSpace.l),
              child: Row(
                children: [
                  OutlinedButton(
                    key: const Key('vehicleSkip'),
                    onPressed: _busy ? null : () => _start(skip: true),
                    style: OutlinedButton.styleFrom(
                      backgroundColor: RodiColors.mist,
                      side: BorderSide.none,
                      padding: const EdgeInsets.symmetric(
                        horizontal: RodiSpace.xl,
                      ),
                    ),
                    child: _busy && _skipping
                        ? const TyreLoader(
                            size: 24,
                            paper: RodiColors.mist,
                            semanticsLabel: Strings.skipShort,
                          )
                        : const Text(Strings.skipShort),
                  ),
                  const SizedBox(width: RodiSpace.s),
                  Expanded(
                    child: FilledButton(
                      key: const Key('vehicleStart'),
                      onPressed: _busy ? null : _start,
                      child: _busy && !_skipping
                          ? const TyreLoader(
                              size: 26,
                              fillColor: RodiColors.white,
                              paper: RodiColors.yellow,
                              semanticsLabel: Strings.startInspection,
                            )
                          : const Text(Strings.startInspection),
                    ),
                  ),
                ],
              ),
            ),
          ),
        ),
      ),
    );
  }
}

class _FieldLabel extends StatelessWidget {
  const _FieldLabel(this.text);

  final String text;

  @override
  Widget build(BuildContext context) => Padding(
    padding: const EdgeInsets.only(bottom: RodiSpace.s),
    child: Text(
      text,
      style: Theme.of(
        context,
      ).textTheme.titleSmall?.copyWith(fontWeight: FontWeight.w700),
    ),
  );
}

/// The plate field: a real [TextField] inside an EU number plate (blue "E" band, big w800 text).
class _PlateField extends StatelessWidget {
  const _PlateField({required this.controller, required this.focus});

  final TextEditingController controller;
  final FocusNode focus;

  @override
  Widget build(BuildContext context) {
    final focused = focus.hasFocus;
    const none = InputBorder.none;
    return AnimatedContainer(
      duration: RodiMotion.of(context, RodiMotion.fast),
      curve: RodiMotion.curve,
      height: 64,
      clipBehavior: Clip.antiAlias,
      decoration: BoxDecoration(
        color: RodiColors.white,
        border: Border.all(color: RodiColors.ink, width: 3),
        borderRadius: BorderRadius.circular(10),
        boxShadow: [
          BoxShadow(
            color: focused ? RodiColors.yellow : const Color(0x00F6D000),
            spreadRadius: focused ? 3 : 0,
          ),
        ],
      ),
      child: Row(
        children: [
          Container(
            width: 30,
            color: RodiColors.plateBlue,
            alignment: Alignment.bottomCenter,
            padding: const EdgeInsets.only(bottom: 6),
            child: const Text(
              'E',
              style: TextStyle(
                fontFamily: rodiFontFamily,
                color: RodiColors.white,
                fontSize: 14,
                fontWeight: FontWeight.w700,
              ),
            ),
          ),
          Expanded(
            child: TextField(
              controller: controller,
              focusNode: focus,
              textCapitalization: TextCapitalization.characters,
              textInputAction: TextInputAction.next,
              autocorrect: false,
              enableSuggestions: false,
              cursorColor: RodiColors.ink,
              cursorWidth: 2,
              inputFormatters: [
                LengthLimitingTextInputFormatter(12),
                TextInputFormatter.withFunction(
                  (old, value) =>
                      value.copyWith(text: value.text.toUpperCase()),
                ),
              ],
              style: const TextStyle(
                fontFamily: rodiFontFamily,
                color: RodiColors.ink,
                fontSize: 34,
                fontWeight: FontWeight.w800,
                letterSpacing: 2,
                fontFeatures: tabularFigures,
              ),
              decoration: const InputDecoration(
                hintText: Strings.plateHint,
                hintStyle: TextStyle(
                  fontFamily: rodiFontFamily,
                  color: RodiColors.steel,
                  fontSize: 34,
                  fontWeight: FontWeight.w800,
                  letterSpacing: 2,
                ),
                filled: false,
                border: none,
                enabledBorder: none,
                focusedBorder: none,
                errorBorder: none,
                disabledBorder: none,
                contentPadding: EdgeInsets.symmetric(horizontal: 14),
              ),
            ),
          ),
        ],
      ),
    );
  }
}
