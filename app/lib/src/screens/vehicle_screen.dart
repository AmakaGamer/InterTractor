import 'package:flutter/material.dart';

import '../api/api_client.dart';
import '../api/rodi_api.dart';
import '../l10n/strings.dart';
import '../models/models.dart';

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
    return Scaffold(
      appBar: AppBar(title: const Text(Strings.vehicleTitle)),
      body: SafeArea(
        child: Padding(
          padding: const EdgeInsets.all(24),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              TextField(
                controller: _plate,
                textCapitalization: TextCapitalization.characters,
                textInputAction: TextInputAction.next,
                autocorrect: false,
                enableSuggestions: false,
                decoration: const InputDecoration(
                  labelText: Strings.plateLabel,
                  border: OutlineInputBorder(),
                ),
              ),
              const SizedBox(height: 16),
              TextField(
                controller: _makeModel,
                textInputAction: TextInputAction.done,
                decoration: const InputDecoration(
                  labelText: Strings.makeModelLabel,
                  border: OutlineInputBorder(),
                ),
              ),
              const SizedBox(height: 24),
              if (_error != null)
                Row(
                  children: [
                    Icon(Icons.error, color: Colors.red.shade700),
                    const SizedBox(width: 12),
                    Expanded(
                      child: Text(
                        _error!,
                        style: TextStyle(color: Colors.red.shade700),
                      ),
                    ),
                  ],
                ),
              const Spacer(),
              FilledButton(
                onPressed: _busy ? null : _start,
                style: FilledButton.styleFrom(
                  minimumSize: const Size.fromHeight(64),
                ),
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
