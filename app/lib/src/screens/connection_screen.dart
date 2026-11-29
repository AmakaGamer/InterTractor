import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import '../api/api_client.dart';
import '../l10n/strings.dart';
import '../theme/rodi_theme.dart';
import '../widgets/eu_plate.dart';
import '../widgets/fade_swap.dart';
import '../widgets/tyre_loader.dart';

/// M0 screen: the brand, and the server address with a check that the phone reaches it.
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
      HapticFeedback.selectionClick();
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
    // Small wheel while checking: on the soft secondary it sits on mist, on the yellow primary on yellow.
    final checkIcon = _checking
        ? TyreLoader(
            size: 22,
            paper: hasContinue ? RodiColors.mist : RodiColors.yellow,
            fillColor: hasContinue ? RodiColors.yellow : RodiColors.white,
            semanticsLabel: Strings.connectionChecking,
          )
        : const Icon(Icons.wifi_tethering);
    return Scaffold(
      backgroundColor: RodiColors.white,
      body: SafeArea(
        child: CustomScrollView(
          slivers: [
            SliverFillRemaining(
              hasScrollBody: false,
              child: Padding(
                padding: const EdgeInsets.fromLTRB(
                  RodiSpace.xl - 2,
                  RodiSpace.xl,
                  RodiSpace.xl - 2,
                  RodiSpace.xl,
                ),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  children: [
                    const SizedBox(height: RodiSpace.l),
                    const Align(
                      alignment: Alignment.centerLeft,
                      child: SizedBox(width: 190, child: RodiLogo(height: 110)),
                    ),
                    const SizedBox(height: RodiSpace.l),
                    Text(
                      Strings.connectionTagline,
                      style: text.headlineSmall?.copyWith(
                        fontWeight: FontWeight.w700,
                        letterSpacing: -0.3,
                      ),
                    ),
                    const Spacer(),
                    const SizedBox(height: RodiSpace.xl),
                    TextField(
                      controller: _urlController,
                      keyboardType: TextInputType.url,
                      autocorrect: false,
                      decoration: const InputDecoration(
                        labelText: Strings.serverAddressLabel,
                        prefixIcon: Icon(Icons.dns_outlined),
                      ),
                    ),
                    const SizedBox(height: RodiSpace.m),
                    // The yellow primary is "Continuar" when it exists; the check is then a secondary action.
                    if (hasContinue)
                      OutlinedButton.icon(
                        onPressed: _checking ? null : _check,
                        icon: checkIcon,
                        label: checkLabel,
                        style: OutlinedButton.styleFrom(
                          backgroundColor: RodiColors.mist,
                          side: BorderSide.none,
                        ),
                      )
                    else
                      FilledButton.icon(
                        onPressed: _checking ? null : _check,
                        icon: checkIcon,
                        label: checkLabel,
                      ),
                    AnimatedSize(
                      duration: RodiMotion.of(context, RodiMotion.base),
                      curve: RodiMotion.curve,
                      alignment: Alignment.topCenter,
                      child: _message == null
                          ? const SizedBox(width: double.infinity)
                          : Padding(
                              padding: const EdgeInsets.only(top: RodiSpace.m),
                              child: FadeSwap(
                                value: _message,
                                slide: const Offset(0, 0.1),
                                child: _ok ?? false
                                    ? _OkLine(message: _message!)
                                    : _ErrorBanner(message: _message!),
                              ),
                            ),
                    ),
                    if (hasContinue) ...[
                      const SizedBox(height: RodiSpace.l),
                      FilledButton(
                        onPressed: () =>
                            widget.onContinue!(_urlController.text),
                        child: const Text(Strings.continueLabel),
                      ),
                    ],
                  ],
                ),
              ),
            ),
          ],
        ),
      ),
    );
  }
}

/// "Conectado" with a green dot: the word says it, the dot only underlines it.
class _OkLine extends StatelessWidget {
  const _OkLine({required this.message});

  final String message;

  @override
  Widget build(BuildContext context) => Row(
    key: const Key('connectionOk'),
    children: [
      Container(
        width: 9,
        height: 9,
        decoration: const BoxDecoration(
          color: RodiColors.ok,
          shape: BoxShape.circle,
        ),
      ),
      const SizedBox(width: RodiSpace.s),
      Expanded(
        child: Text(
          message,
          style: Theme.of(context).textTheme.titleSmall?.copyWith(
            color: RodiColors.ok,
            fontWeight: FontWeight.w700,
          ),
        ),
      ),
    ],
  );
}

/// Error shown with icon + text + tint (colour is never the only signal), with what to check.
class _ErrorBanner extends StatelessWidget {
  const _ErrorBanner({required this.message});

  final String message;

  @override
  Widget build(BuildContext context) {
    final text = Theme.of(context).textTheme;
    return Container(
      key: const Key('connectionError'),
      padding: const EdgeInsets.all(RodiSpace.l),
      decoration: BoxDecoration(
        color: RodiColors.illegalSoft,
        border: Border.all(color: RodiColors.illegal),
        borderRadius: BorderRadius.circular(RodiRadius.m),
      ),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          const Icon(Icons.error, color: RodiColors.illegal),
          const SizedBox(width: RodiSpace.m),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(message, style: text.bodyMedium),
                const SizedBox(height: RodiSpace.xs),
                Text(Strings.connectionErrorHint, style: text.bodySmall),
              ],
            ),
          ),
        ],
      ),
    );
  }
}
