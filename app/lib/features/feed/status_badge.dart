import 'package:material_ui/material_ui.dart';

import '../../data/models.dart';

class StatusBadge extends StatelessWidget {
  const StatusBadge({super.key, required this.ai, required this.phase});

  final String? ai;
  final String phase;

  @override
  Widget build(BuildContext context) {
    final colors = Theme.of(context).colorScheme;
    final enabled = ai != null && ai != 'off';
    final active = phase != 'idle';
    final label = switch (phase) {
      'collecting' => 'Collecting',
      'analyzing' => 'Analyzing',
      'discovering' => 'Discovering',
      _ =>
        ai == null
            ? 'Connecting'
            : enabled
            ? 'AI on'
            : 'AI off',
    };
    final icon = switch (phase) {
      'collecting' => Icons.sync,
      'analyzing' => Icons.auto_awesome_outlined,
      'discovering' => Icons.travel_explore,
      _ =>
        ai == null
            ? Icons.more_horiz
            : enabled
            ? Icons.auto_awesome_outlined
            : Icons.pause_circle_outline,
    };
    final emphasized = active || enabled;
    final foreground = emphasized
        ? colors.onPrimaryContainer
        : colors.onSurfaceVariant;
    final details = '${aiDescription(ai)}\nActivity: $phase';
    return Tooltip(
      message: details,
      child: Semantics(
        label: details,
        child: Container(
          constraints: const BoxConstraints(maxWidth: 120),
          padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 6),
          decoration: BoxDecoration(
            color: emphasized
                ? colors.primaryContainer
                : colors.surfaceContainer,
            border: Border.all(color: colors.outlineVariant),
            borderRadius: BorderRadius.circular(20),
          ),
          child: Row(
            mainAxisSize: MainAxisSize.min,
            mainAxisAlignment: MainAxisAlignment.center,
            children: [
              Icon(icon, size: 14, color: foreground),
              const SizedBox(width: 6),
              Flexible(
                child: Text(
                  label,
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                  style: TextStyle(
                    fontSize: 11,
                    fontWeight: FontWeight.w600,
                    color: foreground,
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
