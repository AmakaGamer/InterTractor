import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import '../l10n/strings.dart';
import '../theme/rodi_theme.dart';
import '../widgets/sheet_action_bar.dart';
import '../widgets/signature_pad.dart';

/// Uploads the signature PNG; returns an error text to show, or null when it was saved.
typedef SignatureSubmit = Future<String?> Function(Uint8List png);

/// Full-screen pad for the customer's signature. Pops `true` once [onAccept] saved it.
/// The PNG lives only in memory for the duration of the call.
class SignatureScreen extends StatefulWidget {
  const SignatureScreen({
    super.key,
    required this.onAccept,
    this.closeOnError,
    this.summary,
  });

  final SignatureSubmit onAccept;

  /// When it returns true after a failed submit, the pad closes (pops `false`) instead of retrying.
  final bool Function()? closeOnError;

  /// What is being signed, in one line (customer, plate, number of damages); null hides it.
  final String? summary;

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
    HapticFeedback.selectionClick();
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
    final t = Theme.of(context).textTheme;
    final summary = widget.summary;
    return Scaffold(
      backgroundColor: RodiColors.white,
      appBar: AppBar(
        backgroundColor: RodiColors.white,
        title: const Text(Strings.signTitle),
      ),
      body: SafeArea(
        bottom: false,
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Padding(
              padding: const EdgeInsets.fromLTRB(
                RodiSpace.l + 2,
                RodiSpace.s,
                RodiSpace.l + 2,
                RodiSpace.m,
              ),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(
                    Strings.signHint,
                    key: const Key('signHeadline'),
                    style: t.displaySmall,
                  ),
                  if (summary != null && summary.isNotEmpty) ...[
                    const SizedBox(height: RodiSpace.s),
                    Text(
                      summary,
                      key: const Key('signSummary'),
                      style: t.bodyMedium?.copyWith(color: t.bodySmall?.color),
                    ),
                  ],
                ],
              ),
            ),
            Expanded(
              child: Padding(
                padding: const EdgeInsets.symmetric(
                  horizontal: RodiSpace.l + 2,
                ),
                child: _Paper(controller: _controller),
              ),
            ),
            if (_error != null)
              Padding(
                padding: const EdgeInsets.fromLTRB(
                  RodiSpace.l + 2,
                  RodiSpace.m,
                  RodiSpace.l + 2,
                  0,
                ),
                child: Row(
                  children: [
                    const Icon(Icons.error, color: RodiColors.danger),
                    const SizedBox(width: RodiSpace.s),
                    Expanded(
                      child: Text(
                        _error!,
                        key: const Key('signError'),
                        style: t.bodyMedium?.copyWith(
                          color: RodiColors.illegal,
                          fontWeight: FontWeight.w700,
                        ),
                      ),
                    ),
                  ],
                ),
              ),
            if (_saving)
              Padding(
                padding: const EdgeInsets.fromLTRB(
                  RodiSpace.l + 2,
                  RodiSpace.m,
                  RodiSpace.l + 2,
                  0,
                ),
                child: Row(
                  children: [
                    const SizedBox(
                      width: 18,
                      height: 18,
                      child: CircularProgressIndicator(strokeWidth: 2),
                    ),
                    const SizedBox(width: RodiSpace.s),
                    Text(
                      Strings.signSaving,
                      key: const Key('signSaving'),
                      style: t.bodyMedium,
                    ),
                  ],
                ),
              ),
            const SizedBox(height: RodiSpace.m),
            ListenableBuilder(
              listenable: _controller,
              builder: (context, _) => SheetActionBar(
                secondaryFirst: true,
                secondary: SizedBox(
                  height: 56,
                  child: OutlinedButton(
                    key: const Key('signClear'),
                    onPressed: _saving || _controller.isEmpty
                        ? null
                        : () {
                            HapticFeedback.selectionClick();
                            _controller.clear();
                          },
                    style: OutlinedButton.styleFrom(
                      backgroundColor: RodiColors.mist,
                      side: BorderSide.none,
                    ),
                    child: const Text(Strings.signClear),
                  ),
                ),
                primary: FilledButton(
                  key: const Key('signAccept'),
                  onPressed: _saving || !_controller.hasEnoughInk
                      ? null
                      : _accept,
                  child: const Text(Strings.signAccept),
                ),
              ),
            ),
          ],
        ),
      ),
    );
  }
}

/// The signature "paper": dashed frame, a baseline with a cross at its left end, and a faint hint
/// that goes away at the first stroke. The pad itself only draws ink.
class _Paper extends StatelessWidget {
  const _Paper({required this.controller});

  final SignatureController controller;

  @override
  Widget build(BuildContext context) {
    final t = Theme.of(context).textTheme;
    return Semantics(
      label: Strings.signAreaLabel,
      child: DecoratedBox(
        decoration: BoxDecoration(
          color: const Color(0xFFFCFCFC),
          borderRadius: BorderRadius.circular(RodiRadius.l - 6),
        ),
        child: CustomPaint(
          painter: const _PaperPainter(),
          child: Stack(
            children: [
              Positioned(
                left: RodiSpace.xl,
                bottom: 76,
                child: IgnorePointer(
                  child: Text(
                    '×',
                    style: t.headlineSmall?.copyWith(
                      color: RodiColors.steel,
                      fontSize: 24,
                    ),
                  ),
                ),
              ),
              Positioned.fill(
                child: ListenableBuilder(
                  listenable: controller,
                  builder: (context, _) => IgnorePointer(
                    child: AnimatedOpacity(
                      opacity: controller.isEmpty ? 1 : 0,
                      duration: RodiMotion.of(context, RodiMotion.base),
                      child: Center(
                        child: Text(
                          Strings.signHere,
                          style: t.titleLarge?.copyWith(
                            color: RodiColors.steel,
                          ),
                        ),
                      ),
                    ),
                  ),
                ),
              ),
              Positioned.fill(
                child: LayoutBuilder(
                  key: const Key('signaturePad'),
                  builder: (context, c) => SignaturePad(
                    controller: controller,
                    height: c.maxHeight,
                    chrome: false,
                  ),
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }
}

class _PaperPainter extends CustomPainter {
  const _PaperPainter();

  @override
  void paint(Canvas canvas, Size size) {
    final frame = RRect.fromRectAndRadius(
      Offset.zero & size,
      const Radius.circular(RodiRadius.l - 6),
    ).deflate(1);
    final dashed = Paint()
      ..style = PaintingStyle.stroke
      ..strokeWidth = 2
      ..color = RodiColors.steel.withValues(alpha: 0.6);
    final path = Path()..addRRect(frame);
    for (final metric in path.computeMetrics()) {
      var d = 0.0;
      while (d < metric.length) {
        canvas.drawPath(metric.extractPath(d, d + 8), dashed);
        d += 14;
      }
    }
    final y = size.height - 70;
    canvas.drawLine(
      Offset(RodiSpace.xl, y),
      Offset(size.width - RodiSpace.xl, y),
      Paint()
        ..color = RodiColors.steel.withValues(alpha: 0.6)
        ..strokeWidth = 1.5,
    );
  }

  @override
  bool shouldRepaint(_PaperPainter old) => false;
}
