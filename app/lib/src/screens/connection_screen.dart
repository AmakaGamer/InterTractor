import 'package:flutter/material.dart';

import '../api/api_client.dart';
import '../l10n/strings.dart';
import '../theme/rodi_theme.dart';
import '../widgets/fade_swap.dart';

/// M0 screen: set the backend address and check that the phone reaches it.
class ConnectionScreen extends StatefulWidget {
  const ConnectionScreen({
    super.key,
    this.clientFactory = ApiClient.new,
    this.onContinue,
  });

  final ApiClient Function(String baseUrl) clientFactory;

  /// Called with the server address when the user taps "Continuar" (hidden when null).
  final void Function(String baseUrl)? onContinue;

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
        _message =
            '${Strings.connected} · API ${status.version}${status.mocks ? ' ${Strings.mockDataSuffix}' : ''}';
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
    final text = Theme.of(context).textTheme;
    final hasContinue = widget.onContinue != null;
    final checkLabel = Text(
      _checking ? Strings.connectionChecking : Strings.checkConnection,
    );
    final checkIcon = _checking
        ? const SizedBox.square(
            dimension: 20,
            child: CircularProgressIndicator(strokeWidth: 2),
          )
        : const Icon(Icons.wifi_tethering);
    return Scaffold(
      body: SafeArea(
        child: Padding(
          padding: const EdgeInsets.all(RodiSpace.xl),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              const SizedBox(height: RodiSpace.xxl),
              const _BrandMark(),
              const SizedBox(height: RodiSpace.l),
              Text(Strings.appName, style: text.displaySmall),
              const SizedBox(height: RodiSpace.s),
              Text(Strings.connectionTagline, style: text.bodyLarge),
              const SizedBox(height: RodiSpace.xxl),
              TextField(
                controller: _urlController,
                keyboardType: TextInputType.url,
                autocorrect: false,
                decoration: const InputDecoration(
                  labelText: Strings.serverAddressLabel,
                  prefixIcon: Icon(Icons.dns_outlined),
                ),
              ),
              const SizedBox(height: RodiSpace.l),
              // The yellow primary is "Continuar" when it exists; the check is then a secondary action.
              if (hasContinue)
                OutlinedButton.icon(
                  onPressed: _checking ? null : _check,
                  icon: checkIcon,
                  label: checkLabel,
                )
              else
                FilledButton.icon(
                  onPressed: _checking ? null : _check,
                  icon: checkIcon,
                  label: checkLabel,
                ),
              const SizedBox(height: RodiSpace.l),
              AnimatedSize(
                duration: RodiMotion.of(context, RodiMotion.base),
                curve: RodiMotion.curve,
                alignment: Alignment.topCenter,
                child: _message == null
                    ? const SizedBox(width: double.infinity)
                    : FadeSwap(
                        value: _message,
                        slide: const Offset(0, 0.1),
                        child: _StatusBanner(
                          ok: _ok ?? false,
                          message: _message!,
                        ),
                      ),
              ),
              const Spacer(),
              if (hasContinue)
                FilledButton(
                  onPressed: () => widget.onContinue!(_urlController.text),
                  child: const Text(Strings.continueLabel),
                ),
            ],
          ),
        ),
      ),
    );
  }
}

/// Yellow tag with the brand name; yellow is a background here, the text is ink.
class _BrandMark extends StatelessWidget {
  const _BrandMark();

  @override
  Widget build(BuildContext context) => Align(
    alignment: Alignment.centerLeft,
    child: Container(
      padding: const EdgeInsets.symmetric(
        horizontal: RodiSpace.m,
        vertical: RodiSpace.xs,
      ),
      decoration: BoxDecoration(
        color: RodiColors.yellow,
        borderRadius: BorderRadius.circular(RodiRadius.s),
      ),
      child: Text(
        Strings.brandWordmark,
        style: Theme.of(context).textTheme.titleLarge?.copyWith(
          color: RodiColors.ink,
          fontWeight: FontWeight.w800,
          letterSpacing: 2,
        ),
      ),
    ),
  );
}

/// Status shown with icon + text + colour (colour is never the only signal).
class _StatusBanner extends StatelessWidget {
  const _StatusBanner({required this.ok, required this.message});

  final bool ok;
  final String message;

  @override
  Widget build(BuildContext context) {
    final color = ok ? RodiColors.ok : RodiColors.danger;
    final text = Theme.of(context).textTheme;
    return Container(
      key: Key(ok ? 'connectionOk' : 'connectionError'),
      padding: const EdgeInsets.all(RodiSpace.l),
      decoration: BoxDecoration(
        color: color.withValues(alpha: 0.08),
        border: Border.all(color: color),
        borderRadius: BorderRadius.circular(RodiRadius.m),
      ),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Icon(ok ? Icons.check_circle : Icons.error, color: color),
          const SizedBox(width: RodiSpace.m),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(message, style: text.bodyMedium),
                if (!ok) ...[
                  const SizedBox(height: RodiSpace.xs),
                  Text(Strings.connectionErrorHint, style: text.bodySmall),
                ],
              ],
            ),
          ),
        ],
      ),
    );
  }
}
