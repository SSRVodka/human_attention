import 'package:material_ui/material_ui.dart';
import 'package:flutter/foundation.dart' show listEquals;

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

class TimelineStrip extends StatefulWidget {
  const TimelineStrip({
    super.key,
    required this.days,
    required this.selected,
    required this.onSelect,
  });
  final List<String> days;
  final String selected;
  final ValueChanged<String> onSelect;
  @override
  State<TimelineStrip> createState() => _TimelineStripState();
}

class _TimelineStripState extends State<TimelineStrip> {
  final scroll = ScrollController();
  double extent = 88;
  int first = 0;
  bool dragging = false;
  static const months = [
    'Jan',
    'Feb',
    'Mar',
    'Apr',
    'May',
    'Jun',
    'Jul',
    'Aug',
    'Sep',
    'Oct',
    'Nov',
    'Dec',
  ];
  String year(String day) => day.length == 10 ? day.substring(0, 4) : '';
  @override
  void initState() {
    super.initState();
    scroll.addListener(() {
      final next = (scroll.offset / extent).floor().clamp(
        0,
        widget.days.length - 1,
      );
      if (next != first) setState(() => first = next);
    });
    reveal(widget.selected);
  }

  @override
  void didUpdateWidget(TimelineStrip oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (dragging) return;
    if (widget.selected != oldWidget.selected) {
      reveal(widget.selected);
    } else if (!listEquals(widget.days, oldWidget.days)) {
      reveal(oldWidget.days[first.clamp(0, oldWidget.days.length - 1)]);
    }
  }

  void reveal(String day) {
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (!mounted || dragging || !scroll.hasClients) return;
      final index = widget.days.indexOf(day);
      if (index < 0) return;
      scroll.jumpTo((index * extent).clamp(0, scroll.position.maxScrollExtent));
    });
  }

  @override
  void dispose() {
    scroll.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final colors = Theme.of(context).colorScheme;
    extent = 64 + MediaQuery.textScalerOf(context).scale(12) * 2;
    final years = widget.days
        .map(year)
        .where((y) => y.isNotEmpty)
        .toSet()
        .toList();
    final current = year(widget.days[first.clamp(0, widget.days.length - 1)]);
    return SizedBox(
      height: 32 + MediaQuery.textScalerOf(context).scale(28),
      child: Row(
        children: [
          Padding(
            padding: const EdgeInsets.symmetric(horizontal: 8),
            child: PopupMenuButton<String>(
              tooltip: 'Choose year',
              initialValue: current.isEmpty ? null : current,
              onSelected: (value) =>
                  reveal(widget.days.firstWhere((day) => year(day) == value)),
              itemBuilder: (_) => [
                for (final value in years)
                  PopupMenuItem(value: value, child: Text(value)),
              ],
              child: Padding(
                padding: const EdgeInsets.symmetric(vertical: 12),
                child: Row(
                  children: [
                    Text(
                      current.isEmpty ? 'Year' : current,
                      key: const ValueKey('timeline-year'),
                      style: Theme.of(context).textTheme.labelLarge,
                    ),
                    const Icon(Icons.arrow_drop_down, size: 18),
                  ],
                ),
              ),
            ),
          ),
          Expanded(
            child: LayoutBuilder(
              builder: (context, constraints) =>
                  NotificationListener<ScrollNotification>(
                    onNotification: (notification) {
                      if (notification is ScrollStartNotification &&
                          notification.dragDetails != null) {
                        dragging = true;
                      }
                      if (notification is ScrollEndNotification) {
                        dragging = false;
                      }
                      return false;
                    },
                    child: ListView.builder(
                      controller: scroll,
                      padding: EdgeInsets.only(
                        right: (constraints.maxWidth - extent).clamp(
                          0,
                          double.infinity,
                        ),
                      ),
                      scrollDirection: Axis.horizontal,
                      itemExtent: extent,
                      itemCount: widget.days.length,
                      itemBuilder: (context, index) {
                        final day = widget.days[index];
                        final dated = day.length == 10;
                        final selected = day == widget.selected;
                        final monthStart =
                            dated &&
                            (index == first ||
                                index == 0 ||
                                widget.days[index - 1].substring(0, 7) !=
                                    day.substring(0, 7));
                        return Semantics(
                          selected: selected,
                          button: true,
                          label: 'Collection day: $day',
                          child: Tooltip(
                            message: 'Collection day: $day',
                            child: InkWell(
                              key: ValueKey('timeline-$day'),
                              onTap: () => widget.onSelect(day),
                              borderRadius: BorderRadius.circular(8),
                              child: Container(
                                margin: const EdgeInsets.symmetric(
                                  horizontal: 2,
                                  vertical: 4,
                                ),
                                decoration: BoxDecoration(
                                  color: selected
                                      ? colors.primaryContainer
                                      : null,
                                  borderRadius: BorderRadius.circular(8),
                                ),
                                child: Column(
                                  mainAxisAlignment: MainAxisAlignment.center,
                                  children: [
                                    Text(
                                      monthStart
                                          ? months[int.parse(
                                                  day.substring(5, 7),
                                                ) -
                                                1]
                                          : '',
                                      style: Theme.of(context)
                                          .textTheme
                                          .labelSmall,
                                    ),
                                    Text(
                                      dated ? day.substring(8) : 'Earlier',
                                      maxLines: 1,
                                      overflow: TextOverflow.ellipsis,
                                      style: TextStyle(
                                        fontSize: 14,
                                        height: 1.2,
                                        fontWeight: selected
                                            ? FontWeight.w700
                                            : FontWeight.normal,
                                        color: selected
                                            ? colors.onPrimaryContainer
                                            : colors.onSurface,
                                      ),
                                    ),
                                  ],
                                ),
                              ),
                            ),
                          ),
                        );
                      },
                    ),
                  ),
            ),
          ),
        ],
      ),
    );
  }
}
