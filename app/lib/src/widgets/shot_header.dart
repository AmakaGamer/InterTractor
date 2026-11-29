import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import '../api/rodi_api.dart';
import '../capture/shot_plan.dart';
import '../l10n/strings.dart';
import '../capture/capture_service.dart';
import '../models/models.dart';
import '../theme/rodi_theme.dart';
import 'car_tyre_map.dart';
import 'fade_swap.dart';

/// Spanish name of a tyre position.
String positionName(TyrePosition position) => switch (position) {
  TyrePosition.fl => Strings.posFl,
  TyrePosition.fr => Strings.posFr,
  TyrePosition.rr => Strings.posRr,
  TyrePosition.rl => Strings.posRl,
  _ => position.wire,
};

String kindName(TyreShotKind kind) => switch (kind) {
  TyreShotKind.sidewall => Strings.kindSidewall,
  TyreShotKind.tread => Strings.kindTread,
};

/// "Delantera izquierda · Flanco"
String slotLabel(ShotSlot slot) =>
    '${positionName(slot.position)} · ${kindName(slot.kind)}';

/// Glass panel over the camera: the car map (tap a wheel), step, current slot, Flanco/Banda switch, photos left,
/// progress and the torch.
class ShotHeader extends StatelessWidget {
  const ShotHeader({
    super.key,
    required this.slot,
    required this.taken,
    required this.total,
    this.wheels = const {},
    this.activePosition,
    this.activeKind,
    this.onWheelTap,
    this.onKindTap,
    this.shotsOfKind,
    this.allDone = false,
    this.torch,
  });

  final ShotSlot slot;
  final int taken;
  final int total;
  final Map<TyrePosition, WheelStatus> wheels;
  final TyrePosition? activePosition;
  final TyreShotKind? activeKind;
  final ValueChanged<TyrePosition>? onWheelTap;
  final ValueChanged<TyreShotKind>? onKindTap;

  /// Photos already taken of each kind for the tyre shown.
  final int Function(TyreShotKind kind)? shotsOfKind;

  /// Every required photo exists and nothing is selected: the panel congratulates instead of instructing.
  final bool allDone;
  final TorchCapable? torch;

  @override
  Widget build(BuildContext context) {
    final text = Theme.of(context).textTheme;
    final left = (total - taken).clamp(0, total);
    final step = (taken + 1).clamp(1, total == 0 ? 1 : total);
    return Padding(
      padding: const EdgeInsets.fromLTRB(
        RodiSpace.m,
        RodiSpace.s,
        RodiSpace.m,
        0,
      ),
      child: DecoratedBox(
        decoration: BoxDecoration(
          color: RodiColors.ink.withValues(alpha: 0.82),
          borderRadius: BorderRadius.circular(RodiRadius.l),
          border: Border.all(color: Colors.white.withValues(alpha: 0.08)),
        ),
        child: Padding(
          padding: const EdgeInsets.all(RodiSpace.m),
          child: Row(
            crossAxisAlignment: CrossAxisAlignment.center,
            children: [
              CarTyreMap(
                height: 136,
                wheels: wheels,
                active: allDone ? null : activePosition,
                activeKind: allDone ? null : activeKind,
                onWheelTap: onWheelTap,
              ),
              const SizedBox(width: RodiSpace.m),
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  mainAxisSize: MainAxisSize.min,
                  children: [
                    Row(
                      children: [
                        Expanded(
                          child: Text(
                            allDone
                                ? Strings.eyebrowTyres
                                : Strings.stepOf(step, total),
                            style: text.labelSmall?.copyWith(
                              color: RodiColors.yellow,
                              fontFeatures: tabularFigures,
                            ),
                          ),
                        ),
                        if (torch != null) _TorchButton(torch: torch!),
                      ],
                    ),
                    const SizedBox(height: RodiSpace.xs),
                    FadeSwap(
                      value: allDone ? 'done' : slot.id,
                      child: Text(
                        allDone ? Strings.allTyresDone : slotLabel(slot),
                        maxLines: 2,
                        style: text.titleLarge?.copyWith(
                          color: RodiColors.white,
                        ),
                      ),
                    ),
                    const SizedBox(height: RodiSpace.s),
                    if (allDone)
                      Text(Strings.allTyresDoneBody, style: text.bodySmall)
                    else
                      _KindSwitch(
                        active: activeKind,
                        onTap: onKindTap,
                        shotsOfKind: shotsOfKind,
                      ),
                    const SizedBox(height: RodiSpace.m),
                    Row(
                      children: [
                        Expanded(
                          child: Text(
                            left == 0
                                ? Strings.chipDone
                                : Strings.photosLeft(left),
                            style: text.bodySmall?.copyWith(
                              fontFeatures: tabularFigures,
                            ),
                          ),
                        ),
                        Text(
                          '$taken/$total',
                          style: text.labelMedium?.copyWith(
                            color: RodiColors.white,
                            fontFeatures: tabularFigures,
                          ),
                        ),
                      ],
                    ),
                    const SizedBox(height: RodiSpace.xs),
                    ClipRRect(
                      borderRadius: BorderRadius.circular(99),
                      child: TweenAnimationBuilder<double>(
                        tween: Tween(end: total == 0 ? 0 : taken / total),
                        duration: RodiMotion.of(context, RodiMotion.slow),
                        curve: RodiMotion.curve,
                        builder: (context, v, _) => LinearProgressIndicator(
                          value: v,
                          minHeight: 6,
                          backgroundColor: Colors.white.withValues(alpha: 0.12),
                        ),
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

/// Flanco / Banda segmented switch for the current tyre; a check when that photo exists.
class _KindSwitch extends StatelessWidget {
  const _KindSwitch({
    required this.active,
    required this.onTap,
    this.shotsOfKind,
  });

  final TyreShotKind? active;
  final ValueChanged<TyreShotKind>? onTap;
  final int Function(TyreShotKind kind)? shotsOfKind;

  @override
  Widget build(BuildContext context) {
    return Container(
      padding: const EdgeInsets.all(3),
      decoration: BoxDecoration(
        color: Colors.white.withValues(alpha: 0.08),
        borderRadius: BorderRadius.circular(RodiRadius.s + 2),
      ),
      child: Row(
        children: [
          for (final kind in TyreShotKind.values)
            Expanded(child: _segment(context, kind)),
        ],
      ),
    );
  }

  Widget _segment(BuildContext context, TyreShotKind kind) {
    final selected = kind == active;
    final has = (shotsOfKind?.call(kind) ?? 0) > 0;
    final fg = selected ? RodiColors.ink : RodiColors.white;
    final label = kind == TyreShotKind.sidewall
        ? Strings.kindSidewall
        : Strings.kindTreadShort;
    return Semantics(
      button: true,
      selected: selected,
      child: GestureDetector(
        key: Key('kind-${kind.pathSegment}'),
        behavior: HitTestBehavior.opaque,
        onTap: onTap == null
            ? null
            : () {
                HapticFeedback.selectionClick();
                onTap!(kind);
              },
        child: AnimatedContainer(
          duration: RodiMotion.of(context, RodiMotion.base),
          curve: RodiMotion.curve,
          height: 36,
          alignment: Alignment.center,
          decoration: BoxDecoration(
            color: selected ? RodiColors.yellow : Colors.transparent,
            borderRadius: BorderRadius.circular(RodiRadius.s),
          ),
          child: Row(
            mainAxisSize: MainAxisSize.min,
            children: [
              Icon(
                has
                    ? Icons.check_circle_rounded
                    : Icons.radio_button_unchecked_rounded,
                size: 16,
                color: has && !selected ? RodiColors.success : fg,
              ),
              const SizedBox(width: RodiSpace.xs),
              Flexible(
                child: Text(
                  label,
                  overflow: TextOverflow.ellipsis,
                  style: Theme.of(
                    context,
                  ).textTheme.titleSmall?.copyWith(color: fg),
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }
}

class _TorchButton extends StatefulWidget {
  const _TorchButton({required this.torch});

  final TorchCapable torch;

  @override
  State<_TorchButton> createState() => _TorchButtonState();
}

class _TorchButtonState extends State<_TorchButton> {
  @override
  Widget build(BuildContext context) {
    final on = widget.torch.torchOn;
    return IconButton(
      key: const Key('torch'),
      tooltip: on ? Strings.torchOff : Strings.torchOn,
      visualDensity: VisualDensity.compact,
      style: IconButton.styleFrom(
        backgroundColor: on
            ? RodiColors.yellow
            : Colors.white.withValues(alpha: 0.1),
        foregroundColor: on ? RodiColors.ink : RodiColors.white,
      ),
      onPressed: () async {
        HapticFeedback.selectionClick();
        await widget.torch.setTorch(!on);
        if (mounted) setState(() {});
      },
      icon: Icon(
        on ? Icons.flashlight_on_rounded : Icons.flashlight_off_rounded,
        size: 20,
      ),
    );
  }
}
