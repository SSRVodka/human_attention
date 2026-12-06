import 'dart:math' as math;

import 'package:material_ui/material_ui.dart';

import '../../data/models.dart';
import 'source_identity.dart';

class SavedList extends StatefulWidget {
  const SavedList({
    super.key,
    required this.items,
    required this.scroll,
    required this.onRefresh,
    required this.onOpen,
    required this.onUnsave,
  });
  final List<FeedItem> items;
  final ScrollController scroll;
  final Future<void> Function() onRefresh;
  final ValueChanged<FeedItem> onOpen, onUnsave;

  @override
  State<SavedList> createState() => _SavedListState();
}

class _SavedListState extends State<SavedList> {
  final collapsed = <String>{};

  @override
  Widget build(BuildContext context) {
    final colors = Theme.of(context).colorScheme;
    final groups = <String, List<FeedItem>>{};
    for (final item in widget.items) {
      final day = item.collectionDay;
      final month = day == null ? 'Earlier collection' : day.substring(0, 7);
      groups.putIfAbsent(month, () => []).add(item);
    }
    final months = groups.keys.toList()
      ..sort(
        (a, b) => a == 'Earlier collection'
            ? 1
            : b == 'Earlier collection'
            ? -1
            : b.compareTo(a),
      );
    return LayoutBuilder(
      builder: (context, bounds) {
        final side = MediaQuery.sizeOf(context).width > 800
            ? math.max(48.0, (bounds.maxWidth - 960) / 2)
            : 24.0;
        return RefreshIndicator(
          onRefresh: widget.onRefresh,
          child: CustomScrollView(
            controller: widget.scroll,
            physics: const AlwaysScrollableScrollPhysics(),
            slivers: [
              SliverPadding(
                padding: EdgeInsets.fromLTRB(side, 24, side, 0),
                sliver: SliverToBoxAdapter(
                  child: SavedHeading(empty: widget.items.isEmpty),
                ),
              ),
              for (final month in months) ...[
                SliverToBoxAdapter(
                  child: ListTile(
                    key: ValueKey('month-$month'),
                    contentPadding: EdgeInsets.symmetric(horizontal: side),
                    leading: Icon(
                      collapsed.contains(month)
                          ? Icons.chevron_right
                          : Icons.expand_more,
                    ),
                    title: Text(
                      month == 'Earlier collection'
                          ? month
                          : 'Collected $month',
                      style: const TextStyle(fontWeight: FontWeight.w600),
                    ),
                    trailing: Text('${groups[month]!.length}'),
                    onTap: () => setState(() {
                      if (!collapsed.add(month)) collapsed.remove(month);
                    }),
                  ),
                ),
                if (!collapsed.contains(month))
                  SliverPadding(
                    padding: EdgeInsets.symmetric(horizontal: side),
                    sliver: SliverList.builder(
                      itemCount: groups[month]!.length,
                      itemBuilder: (context, index) {
                        final item = groups[month]![index];
                        return Stack(
                          key: ValueKey('saved-${item.id}'),
                          children: [
                            Positioned(
                              left: 15,
                              top: 0,
                              bottom: 0,
                              child: SizedBox(
                                width: 1,
                                child: ColoredBox(color: colors.outlineVariant),
                              ),
                            ),
                            ListTile(
                              contentPadding: EdgeInsets.zero,
                              leading: Container(
                                width: 31,
                                height: 31,
                                decoration: BoxDecoration(
                                  color: colors.surface,
                                  shape: BoxShape.circle,
                                ),
                                child: Icon(
                                  item.sourceIcon,
                                  size: 17,
                                  color: colors.onSurfaceVariant,
                                ),
                              ),
                              title: Text(
                                item.title,
                                maxLines: 2,
                                overflow: TextOverflow.ellipsis,
                              ),
                              subtitle: Tooltip(
                                message: item.kind == 'image'
                                    ? ''
                                    : item.sourceDateDetails,
                                child: Text(
                                  item.kind == 'image'
                                      ? item.sourceLabel
                                      : '${item.sourceLabel}, ${item.sourceDateLabel}',
                                  maxLines: 2,
                                  overflow: TextOverflow.ellipsis,
                                ),
                              ),
                              trailing: IconButton(
                                tooltip: 'Remove bookmark',
                                icon: const Icon(Icons.bookmark),
                                onPressed: () => widget.onUnsave(item),
                              ),
                              onTap: () => widget.onOpen(item),
                            ),
                          ],
                        );
                      },
                    ),
                  ),
              ],
              const SliverToBoxAdapter(child: SizedBox(height: 24)),
            ],
          ),
        );
      },
    );
  }
}

class SavedHeading extends StatelessWidget {
  const SavedHeading({super.key, required this.empty});
  final bool empty;

  @override
  Widget build(BuildContext context) => Column(
    crossAxisAlignment: CrossAxisAlignment.start,
    children: [
      const Text(
        'Saved',
        style: TextStyle(
          fontSize: 30,
          fontWeight: FontWeight.w700,
          letterSpacing: -1,
        ),
      ),
      const SizedBox(height: 8),
      Text(empty ? 'No saved items yet.' : 'Your saved items.'),
    ],
  );
}
