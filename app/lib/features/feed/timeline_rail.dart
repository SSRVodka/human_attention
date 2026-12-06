import 'package:material_ui/material_ui.dart';

class TimelineRail extends StatelessWidget {
  const TimelineRail({
    super.key,
    required this.days,
    required this.selected,
    required this.onSelect,
  });
  final List<String> days;
  final String selected;
  final ValueChanged<String> onSelect;
  @override
  Widget build(BuildContext context) {
    final colors = Theme.of(context).colorScheme;
    String year = '';
    return SizedBox(
      width: 92,
      child: ListView(
        padding: const EdgeInsets.symmetric(vertical: 24, horizontal: 8),
        children: [
          for (final day in days) ...[
            if (day.length == 10 && day.substring(0, 4) != year)
              Padding(
                padding: const EdgeInsets.only(top: 8, bottom: 8, left: 14),
                child: Text(
                  year = day.substring(0, 4),
                  style: TextStyle(
                    fontSize: 12,
                    color: colors.onSurfaceVariant,
                  ),
                ),
              ),
            Tooltip(
              message: 'Collection day: $day',
              child: InkWell(
                onTap: () => onSelect(day),
                borderRadius: BorderRadius.circular(8),
                child: Container(
                  height: 38,
                  decoration: BoxDecoration(
                    border: Border(
                      left: BorderSide(color: colors.outlineVariant),
                    ),
                  ),
                  child: Row(
                    children: [
                      Transform.translate(
                        offset: const Offset(-3, 0),
                        child: Container(
                          width: 5,
                          height: 5,
                          decoration: BoxDecoration(
                            shape: BoxShape.circle,
                            color: day == selected
                                ? colors.primary
                                : colors.outlineVariant,
                          ),
                        ),
                      ),
                      const SizedBox(width: 7),
                      Text(
                        day.length == 10
                            ? day.substring(5).replaceFirst('-', '/')
                            : 'Earlier',
                        style: TextStyle(
                          fontSize: 12,
                          color: day == selected
                              ? colors.primary
                              : colors.onSurfaceVariant,
                          fontWeight: day == selected
                              ? FontWeight.w600
                              : FontWeight.normal,
                        ),
                      ),
                    ],
                  ),
                ),
              ),
            ),
          ],
        ],
      ),
    );
  }
}
