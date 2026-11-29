import 'package:flutter/material.dart';

import '../api/api_client.dart';
import '../api/rodi_api.dart';
import '../l10n/strings.dart';
import '../models/models.dart';
import '../theme/rodi_theme.dart';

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
  bool _busy = false;
  String? _error;

  @override
  void initState() {
    super.initState();
    _plate.addListener(_refresh);
    _makeModel.addListener(_refresh);
  }

  @override
  void dispose() {
    _plate.dispose();
    _makeModel.dispose();
    super.dispose();
  }

  void _refresh() => setState(() {});

  bool get _isEmpty =>
      _plate.text.trim().isEmpty && _makeModel.text.trim().isEmpty;

  Future<void> _start() async {
    if (_busy) return; // double-tap safe
    setState(() {
      _busy = true;
      _error = null;
    });
    final vehicle = Vehicle(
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
        child: Padding(
          padding: const EdgeInsets.all(RodiSpace.xl),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              Text(Strings.vehicleSubtitle, style: text.bodyMedium),
              const SizedBox(height: RodiSpace.l),
              Card(
                child: Padding(
                  padding: const EdgeInsets.all(RodiSpace.l),
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.stretch,
                    children: [
                      TextField(
                        controller: _plate,
                        textCapitalization: TextCapitalization.characters,
                        textInputAction: TextInputAction.next,
                        autocorrect: false,
                        enableSuggestions: false,
                        style: text.titleMedium?.copyWith(
                          letterSpacing: 2,
                          fontFeatures: tabularFigures,
                        ),
                        decoration: const InputDecoration(
                          labelText: Strings.plateLabel,
                          prefixIcon: Icon(Icons.pin_outlined),
                        ),
                      ),
                      const SizedBox(height: RodiSpace.l),
                      TextField(
                        controller: _makeModel,
                        textInputAction: TextInputAction.done,
                        decoration: const InputDecoration(
                          labelText: Strings.makeModelLabel,
                          prefixIcon: Icon(Icons.directions_car_outlined),
                        ),
                      ),
                    ],
                  ),
                ),
              ),
              const SizedBox(height: RodiSpace.l),
              AnimatedSize(
                duration: RodiMotion.of(context, RodiMotion.base),
                curve: RodiMotion.curve,
                alignment: Alignment.topCenter,
                child: _error == null
                    ? const SizedBox(width: double.infinity)
                    : Container(
                        key: const Key('vehicleError'),
                        padding: const EdgeInsets.all(RodiSpace.l),
                        decoration: BoxDecoration(
                          color: RodiColors.danger.withValues(alpha: 0.08),
                          border: Border.all(color: RodiColors.danger),
                          borderRadius: BorderRadius.circular(RodiRadius.m),
                        ),
                        child: Row(
                          children: [
                            const Icon(Icons.error, color: RodiColors.danger),
                            const SizedBox(width: RodiSpace.m),
                            Expanded(child: Text(_error!)),
                          ],
                        ),
                      ),
              ),
              const Spacer(),
              FilledButton(
                onPressed: _busy ? null : _start,
                child: _busy
                    ? const SizedBox.square(
                        dimension: 24,
                        child: CircularProgressIndicator(strokeWidth: 2),
                      )
                    : Text(
                        _isEmpty
                            ? Strings.skipVehicleData
                            : Strings.startInspection,
                      ),
              ),
            ],
          ),
        ),
      ),
    );
  }
}
