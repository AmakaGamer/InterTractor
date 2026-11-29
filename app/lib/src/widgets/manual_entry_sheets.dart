import 'package:flutter/material.dart';

import '../l10n/strings.dart';
import '../theme/rodi_theme.dart';

/// Gauge range accepted for manual depth entry (new tyres are ~8-9 mm; 20 is a generous sanity bound).
const double maxManualDepthMm = 20;

/// Parses a typed depth; accepts "3,5" and "3.5". Returns null if not a number in 0..[maxManualDepthMm].
double? parseDepthMm(String? text) {
  if (text == null) return null;
  final v = double.tryParse(text.trim().replaceAll(',', '.'));
  if (v == null || v.isNaN || v.isInfinite || v < 0 || v > maxManualDepthMm) {
    return null;
  }
  return v;
}

/// Form validator for one depth field; null means valid.
String? validateDepth(String? text) {
  if (text == null || text.trim().isEmpty) return Strings.depthRequired;
  return parseDepthMm(text) == null ? Strings.depthInvalid20 : null;
}

/// Typed tyre code form (e.g. "205/55 R16 91V"). The server parses it; here we only require non-empty text.
class TyreCodeForm extends StatefulWidget {
  const TyreCodeForm({super.key, required this.onSubmit, this.initial});

  final void Function(String code) onSubmit;
  final String? initial;

  @override
  State<TyreCodeForm> createState() => _TyreCodeFormState();
}

class _TyreCodeFormState extends State<TyreCodeForm> {
  final _key = GlobalKey<FormState>();
  late final _ctrl = TextEditingController(text: widget.initial);

  @override
  void dispose() {
    _ctrl.dispose();
    super.dispose();
  }

  void _submit() {
    if (_key.currentState?.validate() ?? false) {
      widget.onSubmit(_ctrl.text.trim());
    }
  }

  @override
  Widget build(BuildContext context) => Form(
    key: _key,
    child: Column(
      mainAxisSize: MainAxisSize.min,
      children: [
        TextFormField(
          key: const Key('tyreCodeField'),
          controller: _ctrl,
          textCapitalization: TextCapitalization.characters,
          decoration: const InputDecoration(labelText: Strings.tyreCodeLabel),
          validator: (v) =>
              (v == null || v.trim().isEmpty) ? Strings.tyreCodeRequired : null,
          onFieldSubmitted: (_) => _submit(),
        ),
        const SizedBox(height: RodiSpace.l),
        FilledButton(
          key: const Key('tyreCodeSave'),
          onPressed: _submit,
          child: const Text(Strings.save),
        ),
      ],
    ),
  );
}

/// Three gauge depths (inner / centre / outer) in mm.
typedef DepthsCallback =
    void Function({
      required double innerMm,
      required double centreMm,
      required double outerMm,
    });

class DepthsForm extends StatefulWidget {
  const DepthsForm({super.key, required this.onSubmit});

  final DepthsCallback onSubmit;

  @override
  State<DepthsForm> createState() => _DepthsFormState();
}

class _DepthsFormState extends State<DepthsForm> {
  final _key = GlobalKey<FormState>();
  final _inner = TextEditingController();
  final _centre = TextEditingController();
  final _outer = TextEditingController();

  @override
  void dispose() {
    _inner.dispose();
    _centre.dispose();
    _outer.dispose();
    super.dispose();
  }

  void _submit() {
    if (!(_key.currentState?.validate() ?? false)) return;
    widget.onSubmit(
      innerMm: parseDepthMm(_inner.text)!,
      centreMm: parseDepthMm(_centre.text)!,
      outerMm: parseDepthMm(_outer.text)!,
    );
  }

  Widget _field(Key k, TextEditingController c, String label) => Padding(
    padding: const EdgeInsets.only(bottom: RodiSpace.m),
    child: TextFormField(
      key: k,
      controller: c,
      keyboardType: const TextInputType.numberWithOptions(decimal: true),
      style: const TextStyle(fontFeatures: tabularFigures),
      decoration: InputDecoration(labelText: label, suffixText: 'mm'),
      validator: validateDepth,
    ),
  );

  @override
  Widget build(BuildContext context) => Form(
    key: _key,
    child: Column(
      mainAxisSize: MainAxisSize.min,
      children: [
        _field(const Key('depthInner'), _inner, Strings.depthInnerLabel),
        _field(const Key('depthCentre'), _centre, Strings.depthCentreLabel),
        _field(const Key('depthOuter'), _outer, Strings.depthOuterLabel),
        const SizedBox(height: RodiSpace.xs),
        FilledButton(
          key: const Key('depthsSave'),
          onPressed: _submit,
          child: const Text(Strings.save),
        ),
      ],
    ),
  );
}

Widget _sheet(BuildContext context, String title, Widget body) => Padding(
  padding: EdgeInsets.fromLTRB(
    RodiSpace.xl,
    RodiSpace.s,
    RodiSpace.xl,
    RodiSpace.xl + MediaQuery.of(context).viewInsets.bottom,
  ),
  child: SingleChildScrollView(
    child: Column(
      mainAxisSize: MainAxisSize.min,
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text(title, style: Theme.of(context).textTheme.headlineSmall),
        const SizedBox(height: RodiSpace.l),
        body,
      ],
    ),
  ),
);

/// Saves a manual entry; returns an error message to show in the sheet (it stays open) or null on success.
typedef SheetSubmit<T> = Future<String?> Function(T value);

class _SubmitSheet extends StatefulWidget {
  const _SubmitSheet({required this.title, required this.formBuilder});

  final String title;

  /// Builds the form; the given function runs the save action with busy/error handling.
  final Widget Function(void Function(Future<String?> Function() action) submit)
  formBuilder;

  @override
  State<_SubmitSheet> createState() => _SubmitSheetState();
}

class _SubmitSheetState extends State<_SubmitSheet> {
  bool _busy = false;
  String? _error;

  Future<void> _run(Future<String?> Function() action) async {
    if (_busy) return; // double-tap safe
    setState(() {
      _busy = true;
      _error = null;
    });
    final error = await action();
    if (!mounted) return;
    if (error == null) {
      Navigator.of(context).pop();
    } else {
      setState(() {
        _busy = false;
        _error = error;
      });
    }
  }

  @override
  Widget build(BuildContext context) => _sheet(
    context,
    widget.title,
    Column(
      mainAxisSize: MainAxisSize.min,
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        widget.formBuilder(_run),
        if (_busy)
          const Padding(
            padding: EdgeInsets.only(top: RodiSpace.m),
            child: LinearProgressIndicator(),
          ),
        if (_error != null)
          Padding(
            padding: const EdgeInsets.only(top: RodiSpace.m),
            child: Row(
              children: [
                const Icon(Icons.error, color: RodiColors.danger),
                const SizedBox(width: RodiSpace.s),
                Expanded(
                  child: Text(
                    _error!,
                    key: const Key('sheetError'),
                    style: const TextStyle(color: RodiColors.danger),
                  ),
                ),
              ],
            ),
          ),
      ],
    ),
  );
}

/// Bottom sheet for the typed tyre code. Closes after [onSubmit] returns null; an error text keeps it open.
Future<void> showTyreCodeSheet(
  BuildContext context, {
  required SheetSubmit<String> onSubmit,
}) => showModalBottomSheet<void>(
  context: context,
  isScrollControlled: true,
  builder: (ctx) => _SubmitSheet(
    title: Strings.manualTyreCodeTitle,
    formBuilder: (run) => TyreCodeForm(onSubmit: (c) => run(() => onSubmit(c))),
  ),
);

/// Bottom sheet for the three gauge depths. Closes after [onSubmit] returns null; an error keeps it open.
Future<void> showDepthsSheet(
  BuildContext context, {
  required Future<String?> Function({
    required double innerMm,
    required double centreMm,
    required double outerMm,
  })
  onSubmit,
}) => showModalBottomSheet<void>(
  context: context,
  isScrollControlled: true,
  builder: (ctx) => _SubmitSheet(
    title: Strings.manualDepthsTitle,
    formBuilder: (run) => DepthsForm(
      onSubmit: ({required innerMm, required centreMm, required outerMm}) =>
          run(
            () => onSubmit(
              innerMm: innerMm,
              centreMm: centreMm,
              outerMm: outerMm,
            ),
          ),
    ),
  ),
);
