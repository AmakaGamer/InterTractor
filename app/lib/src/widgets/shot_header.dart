import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import '../api/rodi_api.dart';
import '../capture/capture_service.dart';
import '../capture/shot_plan.dart';
import '../l10n/strings.dart';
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

/// Round, translucent 42 dp button over the camera (48 dp touch target): close, back, torch. [on] fills it yellow.
/// Shrinks while pressed.
class CameraRoundButton extends StatefulWidget {
  const CameraRoundButton({
    super.key,
    required this.icon,
    required this.tooltip,
    required this.onPressed,
    this.on = false,
  });

  final IconData icon;
  final String tooltip;
  final VoidCallback? onPressed;
  final bool on;

  @override
  State<CameraRoundButton> createState() => _CameraRoundButtonState();
}

class _CameraRoundButtonState extends State<CameraRoundButton> {
  bool _down = false;

  @override
  Widget build(BuildContext context) {
    final enabled = widget.onPressed != null;
    final on = widget.on;
    return Tooltip(
      message: widget.tooltip,
      child: Semantics(
        button: true,
        enabled: enabled,
        toggled: on ? true : null,
        child: GestureDetector(
          behavior: HitTestBehavior.opaque,
          onTap: widget.onPressed,
          onTapDown: enabled ? (_) => setState(() => _down = true) : null,
          onTapUp: (_) => setState(() => _down = false),
          onTapCancel: () => setState(() => _down = false),
          child: SizedBox.square(
            dimension: 48,
            child: Center(
              child: AnimatedScale(
                scale: _down ? 0.88 : 1,
                duration: RodiMotion.of(context, RodiMotion.fast),
                curve: RodiMotion.curve,
                child: AnimatedContainer(
                  duration: RodiMotion.of(context, RodiMotion.fast),
                  width: 42,
                  height: 42,
                  decoration: BoxDecoration(
                    shape: BoxShape.circle,
                    color: on
                        ? RodiColors.yellow
                        : RodiColors.white.withValues(
                            alpha: _down ? 0.26 : 0.13,
                          ),
                  ),
                  child: Icon(
                    widget.icon,
                    size: 22,
                    color: !enabled
                        ? RodiColors.steel
                        : (on ? RodiColors.ink : RodiColors.white),
                  ),
                ),
              ),
            ),
          ),
        ),
      ),
    );
  }
}

/// 48 dp rounded-square secondary button of the tray (gallery, pick a video).
class CameraSquareButton extends StatefulWidget {
  const CameraSquareButton({
    super.key,
    required this.icon,
    required this.tooltip,
    required this.onPressed,
  });

  final IconData icon;
  final String tooltip;
  final VoidCallback? onPressed;

  @override
  State<CameraSquareButton> createState() => _CameraSquareButtonState();
}

class _CameraSquareButtonState extends State<CameraSquareButton> {
  bool _down = false;

  @override
  Widget build(BuildContext context) {
    final enabled = widget.onPressed != null;
    return Tooltip(
      message: widget.tooltip,
      child: Semantics(
        button: true,
        enabled: enabled,
        child: GestureDetector(
          behavior: HitTestBehavior.opaque,
          onTap: widget.onPressed,
          onTapDown: enabled ? (_) => setState(() => _down = true) : null,
          onTapUp: (_) => setState(() => _down = false),
          onTapCancel: () => setState(() => _down = false),
          child: AnimatedScale(
            scale: _down ? 0.9 : 1,
            duration: RodiMotion.of(context, RodiMotion.fast),
            curve: RodiMotion.curve,
            child: AnimatedContainer(
              duration: RodiMotion.of(context, RodiMotion.fast),
              width: 48,
              height: 48,
              decoration: BoxDecoration(
                color: _down ? RodiColors.steel : RodiColors.graphite,
                borderRadius: BorderRadius.circular(RodiRadius.s),
              ),
              child: Icon(
                widget.icon,
                size: 22,
                color: enabled
                    ? RodiColors.white
                    : RodiColors.steel.withValues(alpha: 0.6),
              ),
            ),
          ),
        ),
      ),
    );
  }
}

/// How the [CameraShutter] looks: white disc (photo), red dot (ready to record), red square (recording).
enum ShutterStyle { photo, record, recording }

/// 84 dp shutter: yellow ring (white while recording) around a disc. Shrinks while pressed; a spinner while [busy].
class CameraShutter extends StatefulWidget {
  const CameraShutter({
    super.key,
    required this.onPressed,
    required this.tooltip,
    this.style = ShutterStyle.photo,
    this.busy = false,
  });

  final VoidCallback? onPressed;
  final String tooltip;
  final ShutterStyle style;
  final bool busy;

  @override
  State<CameraShutter> createState() => _CameraShutterState();
}

class _CameraShutterState extends State<CameraShutter> {
  bool _down = false;

  @override
  Widget build(BuildContext context) {
    final enabled = widget.onPressed != null && !widget.busy;
    final style = widget.style;
    final recording = style == ShutterStyle.recording;
    final ring = widget.onPressed == null && !widget.busy
        ? RodiColors.steel.withValues(alpha: 0.5)
        : (recording ? RodiColors.white : RodiColors.yellow);
    final (discColor, discSize, discRadius) = switch (style) {
      ShutterStyle.photo => (
        enabled || widget.busy ? RodiColors.white : RodiColors.steel,
        64.0,
        32.0,
      ),
      ShutterStyle.record => (RodiColors.danger, 56.0, 28.0),
      ShutterStyle.recording => (RodiColors.danger, 32.0, 8.0),
    };
    return Tooltip(
      message: widget.tooltip,
      child: Semantics(
        button: true,
        enabled: enabled,
        child: GestureDetector(
          behavior: HitTestBehavior.opaque,
          onTap: enabled ? widget.onPressed : null,
          onTapDown: enabled ? (_) => setState(() => _down = true) : null,
          onTapUp: (_) => setState(() => _down = false),
          onTapCancel: () => setState(() => _down = false),
          child: AnimatedContainer(
            duration: RodiMotion.of(context, RodiMotion.fast),
            curve: RodiMotion.curve,
            width: 84,
            height: 84,
            alignment: Alignment.center,
            decoration: BoxDecoration(
              shape: BoxShape.circle,
              border: Border.all(color: ring, width: 5),
            ),
            child: AnimatedScale(
              scale: _down ? 0.88 : 1,
              duration: RodiMotion.of(context, RodiMotion.fast),
              curve: RodiMotion.curve,
              child: AnimatedContainer(
                duration: RodiMotion.of(context, RodiMotion.base),
                curve: RodiMotion.curve,
                width: discSize,
                height: discSize,
                decoration: BoxDecoration(
                  color: discColor,
                  borderRadius: BorderRadius.circular(discRadius),
                ),
                child: widget.busy
                    ? const Padding(
                        padding: EdgeInsets.all(RodiSpace.l),
                        child: CircularProgressIndicator(
                          strokeWidth: 3,
                          color: RodiColors.ink,
                        ),
                      )
                    : null,
              ),
            ),
          ),
        ),
      ),
    );
  }
}

/// Yellow chip with ink text: the kind of shot ("Flanco") or of capture ("Vídeo 360°").
class CameraChip extends StatelessWidget {
  const CameraChip({super.key, required this.text});

  final String text;

  @override
  Widget build(BuildContext context) {
    return Container(
      padding: const EdgeInsets.symmetric(
        horizontal: RodiSpace.s + 1,
        vertical: RodiSpace.xs - 1,
      ),
      decoration: BoxDecoration(
        color: RodiColors.yellow,
        borderRadius: BorderRadius.circular(RodiRadius.s - 3),
      ),
      child: Text(
        text,
        style: Theme.of(context).textTheme.titleSmall?.copyWith(
          color: RodiColors.ink,
          fontWeight: FontWeight.w700,
        ),
      ),
    );
  }
}

/// Flashlight toggle: filled yellow while on. Only built for a torch-capable camera.
class CameraTorchButton extends StatefulWidget {
  const CameraTorchButton({super.key, required this.torch});

  final TorchCapable torch;

  @override
  State<CameraTorchButton> createState() => _CameraTorchButtonState();
}

class _CameraTorchButtonState extends State<CameraTorchButton> {
  @override
  Widget build(BuildContext context) {
    final on = widget.torch.torchOn;
    return CameraRoundButton(
      key: const Key('torch'),
      on: on,
      tooltip: on ? Strings.torchOff : Strings.torchOn,
      icon: on ? Icons.flashlight_on_rounded : Icons.flashlight_off_rounded,
      onPressed: () async {
        HapticFeedback.selectionClick();
        await widget.torch.setTorch(!on);
        if (mounted) setState(() {});
      },
    );
  }
}

/// Yellow pill ("Siguiente", "Revisar") with where it goes in a small caption; grey until it is allowed.
class CameraNextButton extends StatelessWidget {
  const CameraNextButton({
    super.key,
    required this.enabled,
    required this.caption,
    required this.label,
    required this.onPressed,
  });

  final bool enabled;
  final String caption;
  final String label;
  final VoidCallback onPressed;

  @override
  Widget build(BuildContext context) {
    final text = Theme.of(context).textTheme;
    return FilledButton(
      onPressed: enabled ? onPressed : null,
      style: FilledButton.styleFrom(
        minimumSize: const Size(48, 52),
        padding: const EdgeInsets.only(left: RodiSpace.l, right: RodiSpace.m),
        shape: const StadiumBorder(),
        backgroundColor: RodiColors.yellow,
        foregroundColor: RodiColors.ink,
        disabledBackgroundColor: RodiColors.graphite,
        disabledForegroundColor: RodiColors.steel,
        animationDuration: RodiMotion.of(context, RodiMotion.base),
      ),
      child: FittedBox(
        fit: BoxFit.scaleDown,
        child: Row(
          mainAxisSize: MainAxisSize.min,
          children: [
            Column(
              mainAxisSize: MainAxisSize.min,
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  caption,
                  style: text.labelMedium?.copyWith(
                    fontSize: 11.5,
                    letterSpacing: 0,
                    height: 1,
                    color: enabled ? RodiColors.ink : RodiColors.steel,
                  ),
                ),
                const SizedBox(height: 2),
                Text(
                  label,
                  style: text.labelLarge?.copyWith(
                    fontSize: 16,
                    fontWeight: FontWeight.w800,
                    height: 1.1,
                    color: enabled ? RodiColors.ink : RodiColors.steel,
                  ),
                ),
              ],
            ),
            const SizedBox(width: RodiSpace.xs),
            const Icon(Icons.chevron_right_rounded, size: 22),
          ],
        ),
      ),
    );
  }
}

/// Dark gradient over the camera: [bar] (close/back, middle, torch), then a big [title], the yellow [chip], one
/// muted [line] and the car [map] on the right.
class CameraTopOverlay extends StatelessWidget {
  const CameraTopOverlay({
    super.key,
    required this.leading,
    required this.center,
    required this.trailing,
    required this.title,
    required this.chip,
    required this.line,
    required this.map,
  });

  final Widget leading;
  final Widget center;
  final Widget trailing;
  final Widget title;
  final Widget chip;
  final Widget line;
  final Widget map;

  @override
  Widget build(BuildContext context) {
    return DecoratedBox(
      decoration: BoxDecoration(
        gradient: LinearGradient(
          begin: Alignment.topCenter,
          end: Alignment.bottomCenter,
          colors: [
            RodiColors.ink,
            RodiColors.ink,
            RodiColors.ink.withValues(alpha: 0),
          ],
          stops: const [0, 0.72, 1],
        ),
      ),
      child: SafeArea(
        bottom: false,
        child: Padding(
          padding: const EdgeInsets.fromLTRB(
            RodiSpace.m,
            RodiSpace.xs,
            RodiSpace.m,
            RodiSpace.xl,
          ),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              Row(
                children: [
                  leading,
                  Expanded(child: Center(child: center)),
                  trailing,
                ],
              ),
              const SizedBox(height: RodiSpace.xs),
              Row(
                crossAxisAlignment: CrossAxisAlignment.center,
                children: [
                  Expanded(
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      mainAxisSize: MainAxisSize.min,
                      children: [
                        title,
                        const SizedBox(height: RodiSpace.s - 2),
                        chip,
                        const SizedBox(height: RodiSpace.s),
                        line,
                      ],
                    ),
                  ),
                  const SizedBox(width: RodiSpace.m),
                  map,
                ],
              ),
            ],
          ),
        ),
      ),
    );
  }
}

/// Top overlay of the tyre photos: close (left), "Saltar al vídeo" (middle), torch (right); the position name, the
/// shot kind, how many photos are left and the car map (tap a wheel to jump to it). Replaces any progress bar.
class ShotHeader extends StatelessWidget {
  const ShotHeader({
    super.key,
    required this.slot,
    required this.photosLeft,
    this.wheels = const {},
    this.activePosition,
    this.activeKind,
    this.onWheelTap,
    this.onClose,
    this.onSkip,
    this.torch,
  });

  final ShotSlot slot;

  /// Required photos still missing (0 = all taken).
  final int photosLeft;
  final Map<TyrePosition, WheelStatus> wheels;
  final TyrePosition? activePosition;
  final TyreShotKind? activeKind;
  final ValueChanged<TyrePosition>? onWheelTap;
  final VoidCallback? onClose;

  /// "Saltar al vídeo"; null hides it (every photo is taken).
  final VoidCallback? onSkip;
  final TorchCapable? torch;

  @override
  Widget build(BuildContext context) {
    final text = Theme.of(context).textTheme;
    return CameraTopOverlay(
      leading: CameraRoundButton(
        key: const Key('capture-close'),
        icon: Icons.close_rounded,
        tooltip: Strings.camClose,
        onPressed: onClose,
      ),
      center: onSkip == null
          ? const SizedBox.shrink()
          : TextButton.icon(
              key: const Key('skip-photos'),
              onPressed: onSkip,
              icon: const Icon(Icons.skip_next_rounded, size: 20),
              label: const Text(Strings.skipPhotos),
              style: TextButton.styleFrom(
                foregroundColor: RodiColors.white,
                minimumSize: const Size(48, 48),
                padding: const EdgeInsets.symmetric(horizontal: RodiSpace.s),
              ),
            ),
      trailing: torch == null
          ? const SizedBox(width: 48, height: 48)
          : CameraTorchButton(torch: torch!),
      title: FadeSwap(
        value: slot.position,
        child: Text(
          positionName(slot.position),
          maxLines: 2,
          overflow: TextOverflow.ellipsis,
          style: text.headlineSmall?.copyWith(color: RodiColors.white),
        ),
      ),
      chip: FadeSwap(
        value: slot.kind,
        child: CameraChip(text: kindName(slot.kind)),
      ),
      line: FadeSwap(
        value: photosLeft,
        slide: const Offset(0, 0.2),
        child: Text(
          photosLeft == 0
              ? Strings.camPhotosAllDone
              : Strings.camPhotosLeftTap(photosLeft),
          style: text.bodySmall?.copyWith(fontFeatures: tabularFigures),
        ),
      ),
      map: Semantics(
        container: true,
        label: Strings.camCarMapLabel,
        child: CarTyreMap(
          height: 148,
          wheels: wheels,
          active: activePosition,
          activeKind: activeKind,
          onWheelTap: onWheelTap,
        ),
      ),
    );
  }
}
