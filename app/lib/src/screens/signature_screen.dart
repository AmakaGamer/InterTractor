import 'dart:typed_data';

import 'package:flutter/material.dart';

import '../l10n/strings.dart';
import '../theme/rodi_theme.dart';
import '../widgets/signature_pad.dart';

/// Uploads the signature PNG; returns an error text to show, or null when it was saved.
typedef SignatureSubmit = Future<String?> Function(Uint8List png);

/// Full-screen pad for the customer's signature. Pops `true` once [onAccept] saved it.
/// The PNG lives only in memory for the duration of the call.
class SignatureScreen extends StatefulWidget {
  const SignatureScreen({super.key, required this.onAccept, this.closeOnError});

  final SignatureSubmit onAccept;

  /// When it returns true after a failed submit, the pad closes (pops `false`) instead of retrying.
  final bool Function()? closeOnError;

  @override
  State<SignatureScreen> createState() => _SignatureScreenState();
}

class _SignatureScreenState extends State<SignatureScreen> {
  final SignatureController _controller = SignatureController();
  bool _saving = false;
  String? _error;

  @override
  void dispose() {
    _controller.dispose();
    super.dispose();
  }

  Future<void> _accept() async {
    if (_saving) return;
    setState(() {
      _saving = true;
      _error = null;
    });
    String? error;
    try {
      final png = await _controller.toPng();
      error = png == null ? Strings.signEmpty : await widget.onAccept(png);
    } on Exception {
      error = Strings.signFailed;
    }
    if (!mounted) return;
    if (error == null) {
      Navigator.of(context).pop(true);
      return;
    }
    if (widget.closeOnError?.call() ?? false) {
      Navigator.of(context).pop(false);
      return;
    }
    setState(() {
      _saving = false;
      _error = error;
    });
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(title: const Text(Strings.signTitle)),
      body: SafeArea(
        child: Padding(
          padding: const EdgeInsets.all(RodiSpace.xl),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              Text(
                Strings.signHint,
                style: Theme.of(context).textTheme.bodyLarge,
              ),
              const SizedBox(height: RodiSpace.m),
              Expanded(
                child: LayoutBuilder(
                  key: const Key('signaturePad'),
                  builder: (context, c) => SignaturePad(
                    controller: _controller,
                    height: c.maxHeight,
                  ),
                ),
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
                          key: const Key('signError'),
                          style: const TextStyle(color: RodiColors.danger),
                        ),
                      ),
                    ],
                  ),
                ),
              if (_saving)
                const Padding(
                  padding: EdgeInsets.only(top: RodiSpace.m),
                  child: Text(Strings.signSaving, key: Key('signSaving')),
                ),
              const SizedBox(height: RodiSpace.l),
              ListenableBuilder(
                listenable: _controller,
                builder: (context, _) => Row(
                  children: [
                    Expanded(
                      child: OutlinedButton(
                        key: const Key('signClear'),
                        onPressed: _saving || _controller.isEmpty
                            ? null
                            : _controller.clear,
                        child: const Text(Strings.signClear),
                      ),
                    ),
                    const SizedBox(width: RodiSpace.m),
                    Expanded(
                      flex: 2,
                      child: FilledButton(
                        key: const Key('signAccept'),
                        onPressed: _saving || !_controller.hasEnoughInk
                            ? null
                            : _accept,
                        child: const Text(Strings.signAccept),
                      ),
                    ),
                  ],
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }
}
