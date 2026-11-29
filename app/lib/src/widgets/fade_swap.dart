import 'package:flutter/widgets.dart';

import '../theme/rodi_theme.dart';

/// Fades and slides the new child in when [value] changes (the old one leaves at once). Keys children by a generation counter, so a value
/// that comes back while the old child is still fading out (e.g. "Repetir") never duplicates a key.
class FadeSwap extends StatefulWidget {
  const FadeSwap({
    super.key,
    required this.value,
    required this.child,
    this.slide = const Offset(0.06, 0),
  });

  final Object? value;
  final Widget child;
  final Offset slide;

  @override
  State<FadeSwap> createState() => _FadeSwapState();
}

class _FadeSwapState extends State<FadeSwap> {
  int _generation = 0;

  @override
  void didUpdateWidget(FadeSwap old) {
    super.didUpdateWidget(old);
    if (old.value != widget.value) _generation++;
  }

  @override
  Widget build(BuildContext context) {
    return AnimatedSwitcher(
      duration: RodiMotion.of(context, RodiMotion.base),
      switchInCurve: RodiMotion.curve,
      switchOutCurve: Curves.easeIn,
      // Only the new child is laid out: the old one leaves at once (no doubled text while reading quickly).
      layoutBuilder: (current, previous) => current ?? const SizedBox.shrink(),
      transitionBuilder: (child, a) => FadeTransition(
        opacity: a,
        child: SlideTransition(
          position: Tween(begin: widget.slide, end: Offset.zero).animate(a),
          child: child,
        ),
      ),
      child: KeyedSubtree(key: ValueKey(_generation), child: widget.child),
    );
  }
}
