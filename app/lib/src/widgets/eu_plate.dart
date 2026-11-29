import 'package:flutter/material.dart';

import '../l10n/strings.dart';
import '../theme/rodi_theme.dart';

/// Spanish/EU number plate (blue "E" band + black-on-white text), read-only display (UI v2).
class EuPlate extends StatelessWidget {
  const EuPlate({super.key, required this.text, this.large = false});

  final String text;

  /// Large variant for the vehicle screen (64 dp tall); small for headers (34 dp).
  final bool large;

  @override
  Widget build(BuildContext context) {
    final h = large ? 64.0 : 34.0;
    final band = large ? 30.0 : 16.0;
    return Container(
      height: h,
      decoration: BoxDecoration(
        color: RodiColors.white,
        border: Border.all(color: RodiColors.ink, width: large ? 3 : 2),
        borderRadius: BorderRadius.circular(large ? 10 : 6),
      ),
      clipBehavior: Clip.antiAlias,
      child: Row(
        mainAxisSize: large ? MainAxisSize.max : MainAxisSize.min,
        children: [
          Container(
            width: band,
            color: RodiColors.plateBlue,
            alignment: Alignment.bottomCenter,
            padding: EdgeInsets.only(bottom: large ? 6 : 3),
            child: Text(
              'E',
              style: TextStyle(
                fontFamily: rodiFontFamily,
                color: RodiColors.white,
                fontSize: large ? 14 : 10,
                fontWeight: FontWeight.w700,
              ),
            ),
          ),
          Flexible(
            child: Padding(
              padding: EdgeInsets.symmetric(horizontal: large ? 14 : 8),
              child: Text(
                text.toUpperCase(),
                maxLines: 1,
                overflow: TextOverflow.ellipsis,
                style: TextStyle(
                  fontFamily: rodiFontFamily,
                  color: RodiColors.ink,
                  fontSize: large ? 34 : 18,
                  fontWeight: FontWeight.w800,
                  letterSpacing: large ? 2 : 1,
                  fontFeatures: tabularFigures,
                ),
              ),
            ),
          ),
        ],
      ),
    );
  }
}

/// The RODI Motor Services logo (bundled asset, used with RODI's permission for the demo).
class RodiLogo extends StatelessWidget {
  const RodiLogo({super.key, this.height = 44});

  final double height;

  @override
  Widget build(BuildContext context) => Image.asset(
    'assets/images/rodi_logo.png',
    height: height,
    fit: BoxFit.contain,
    semanticLabel: Strings.brandLogoLabel,
    errorBuilder: (context, error, stack) => Text(
      Strings.brandWordmark,
      style: Theme.of(context).textTheme.headlineMedium,
    ),
  );
}
