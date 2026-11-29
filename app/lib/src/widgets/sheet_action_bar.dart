import 'package:flutter/material.dart';

import '../theme/rodi_theme.dart';

/// Widest a customer screen's content gets: phone-first, centred on larger screens (tablet, desktop tests).
const double kCustomerContentMaxWidth = 560;

/// Centres [child] and caps its width at [kCustomerContentMaxWidth].
class CenteredContent extends StatelessWidget {
  const CenteredContent({super.key, required this.child});

  final Widget child;

  @override
  Widget build(BuildContext context) => Align(
    alignment: Alignment.topCenter,
    child: ConstrainedBox(
      constraints: const BoxConstraints(maxWidth: kCustomerContentMaxWidth),
      child: child,
    ),
  );
}

/// Sticky bottom bar of the customer screens: one primary action (yellow) and an optional square
/// secondary icon button, on white with a hairline on top. Honours the bottom safe area.
class SheetActionBar extends StatelessWidget {
  const SheetActionBar({
    super.key,
    required this.primary,
    this.secondary,
    this.secondaryFirst = false,
    this.hint,
  });

  /// The main button (a [FilledButton]); it fills the row.
  final Widget primary;

  /// Usually a [SquareIconButton] or a secondary button.
  final Widget? secondary;

  /// Put [secondary] before [primary] (signature screen: "Borrar" on the left).
  final bool secondaryFirst;

  /// One short line above the buttons (why the primary action is disabled).
  final Widget? hint;

  @override
  Widget build(BuildContext context) {
    final secondary = this.secondary;
    final row = <Widget>[
      if (secondary != null && secondaryFirst) ...[
        secondary,
        const SizedBox(width: RodiSpace.s),
      ],
      Expanded(child: primary),
      if (secondary != null && !secondaryFirst) ...[
        const SizedBox(width: RodiSpace.s),
        secondary,
      ],
    ];
    return DecoratedBox(
      decoration: const BoxDecoration(
        color: RodiColors.white,
        border: Border(top: BorderSide(color: RodiColors.line)),
      ),
      child: SafeArea(
        top: false,
        child: Padding(
          padding: const EdgeInsets.fromLTRB(
            RodiSpace.l,
            RodiSpace.m,
            RodiSpace.l,
            RodiSpace.m,
          ),
          child: CenteredContent(
            child: Column(
              mainAxisSize: MainAxisSize.min,
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                if (hint != null)
                  Padding(
                    padding: const EdgeInsets.only(bottom: RodiSpace.s),
                    child: hint,
                  ),
                Row(children: row),
              ],
            ),
          ),
        ),
      ),
    );
  }
}

/// 56 dp square secondary button with only an icon (mist fill, no border), with a tooltip as its label.
/// It is an [OutlinedButton] underneath so it gets the same pressed state and a11y as the other buttons.
class SquareIconButton extends StatelessWidget {
  const SquareIconButton({
    super.key,
    required this.icon,
    required this.tooltip,
    required this.onPressed,
    this.buttonKey,
  });

  /// Key of the inner [OutlinedButton] (tests read its `onPressed`).
  final Key? buttonKey;
  final IconData icon;
  final String tooltip;
  final VoidCallback? onPressed;

  @override
  Widget build(BuildContext context) {
    return Tooltip(
      message: tooltip,
      child: SizedBox.square(
        dimension: 56,
        child: OutlinedButton(
          key: buttonKey,
          onPressed: onPressed,
          style: OutlinedButton.styleFrom(
            backgroundColor: RodiColors.mist,
            foregroundColor: RodiColors.ink,
            disabledForegroundColor: RodiColors.steel,
            minimumSize: const Size.square(56),
            padding: EdgeInsets.zero,
            side: BorderSide.none,
          ),
          child: Icon(icon, size: 24),
        ),
      ),
    );
  }
}
