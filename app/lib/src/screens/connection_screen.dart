import 'package:flutter/material.dart';

import '../api/api_client.dart';

/// M0 screen: set the backend address and check that the phone reaches it.
class ConnectionScreen extends StatefulWidget {
  const ConnectionScreen({super.key, this.clientFactory = ApiClient.new});

  final ApiClient Function(String baseUrl) clientFactory;

  @override
  State<ConnectionScreen> createState() => _ConnectionScreenState();
}

class _ConnectionScreenState extends State<ConnectionScreen> {
  final _urlController = TextEditingController(text: defaultApiBase);
  bool _checking = false;
  String? _message;
  bool? _ok;

  @override
  void dispose() {
    _urlController.dispose();
    super.dispose();
  }

  Future<void> _check() async {
    setState(() {
      _checking = true;
      _message = null;
      _ok = null;
    });
    try {
      final status = await widget.clientFactory(_urlController.text).health();
      setState(() {
        _ok = true;
        _message = 'Connectat · API ${status.version}${status.mocks ? ' (dades de prova)' : ''}';
      });
    } on ApiException catch (e) {
      setState(() {
        _ok = false;
        _message = e.message;
      });
    } finally {
      if (mounted) setState(() => _checking = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(title: const Text('Rodi Vision')),
      body: Padding(
        padding: const EdgeInsets.all(24),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            TextField(
              controller: _urlController,
              keyboardType: TextInputType.url,
              decoration: const InputDecoration(
                labelText: 'Adreça del servidor',
                border: OutlineInputBorder(),
              ),
            ),
            const SizedBox(height: 16),
            FilledButton.icon(
              onPressed: _checking ? null : _check,
              icon: _checking
                  ? const SizedBox.square(dimension: 20, child: CircularProgressIndicator(strokeWidth: 2))
                  : const Icon(Icons.wifi_tethering),
              label: const Text('Comprovar connexió'),
              style: FilledButton.styleFrom(minimumSize: const Size.fromHeight(56)),
            ),
            const SizedBox(height: 24),
            if (_message != null)
              _StatusBanner(ok: _ok ?? false, message: _message!),
          ],
        ),
      ),
    );
  }
}

/// Status shown with icon + text + colour (colour is never the only signal).
class _StatusBanner extends StatelessWidget {
  const _StatusBanner({required this.ok, required this.message});

  final bool ok;
  final String message;

  @override
  Widget build(BuildContext context) {
    final color = ok ? Colors.green.shade700 : Colors.red.shade700;
    return Row(
      children: [
        Icon(ok ? Icons.check_circle : Icons.error, color: color),
        const SizedBox(width: 12),
        Expanded(child: Text(message, style: TextStyle(color: color))),
      ],
    );
  }
}
