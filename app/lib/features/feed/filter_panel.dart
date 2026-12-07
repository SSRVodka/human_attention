import 'package:flutter/services.dart';
import 'package:material_ui/material_ui.dart';

import '../../data/feed_filters.dart';
import 'source_identity.dart';

Future<FeedFilters?> showFilters(BuildContext context, FeedFilters value) {
  if (MediaQuery.sizeOf(context).width < 600) {
    return showModalBottomSheet<FeedFilters>(
      context: context,
      isScrollControlled: true,
      useSafeArea: true,
      builder: (context) => Padding(
        padding: EdgeInsets.only(
          bottom: MediaQuery.viewInsetsOf(context).bottom,
        ),
        child: FilterPanel(initial: value),
      ),
    );
  }
  return showDialog<FeedFilters>(
    context: context,
    builder: (context) => Dialog(
      alignment: Alignment.topRight,
      insetPadding: const EdgeInsets.fromLTRB(24, 76, 24, 24),
      child: SizedBox(width: 360, child: FilterPanel(initial: value)),
    ),
  );
}

class FilterPanel extends StatefulWidget {
  const FilterPanel({super.key, required this.initial});
  final FeedFilters initial;
  @override
  State<FilterPanel> createState() => _FilterPanelState();
}

class _FilterPanelState extends State<FilterPanel> {
  late Set<String> sources = {...widget.initial.sources};
  late bool quality = widget.initial.qualityEnabled,
      unscored = widget.initial.unscored,
      user = widget.initial.ratingEnabled;
  late int rating = widget.initial.rating;
  late final score = TextEditingController(text: '${widget.initial.minimum}');
  bool get valid =>
      !quality ||
      (int.tryParse(score.text) != null && int.parse(score.text) <= 100);
  @override
  void dispose() {
    score.dispose();
    super.dispose();
  }

  void reset() => setState(() {
    sources.clear();
    quality = user = false;
    unscored = true;
    rating = 1;
    score.text = '0';
  });
  @override
  Widget build(BuildContext context) => SingleChildScrollView(
    padding: const EdgeInsets.all(20),
    child: Column(
      mainAxisSize: MainAxisSize.min,
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text('Filters', style: Theme.of(context).textTheme.titleLarge),
        const SizedBox(height: 16),
        const Text('Sources'),
        const SizedBox(height: 8),
        Wrap(
          spacing: 6,
          runSpacing: 4,
          children: [
            FilterChip(
              label: const Text('All sources'),
              selected: sources.isEmpty,
              onSelected: (_) => setState(sources.clear),
            ),
            for (final entry in sourceTypes.entries)
              FilterChip(
                label: Text(entry.value),
                avatar: Icon(sourceTypeIcon(entry.key), size: 18),
                selected: sources.contains(entry.key),
                onSelected: (on) => setState(() {
                  on ? sources.add(entry.key) : sources.remove(entry.key);
                }),
              ),
          ],
        ),
        const SizedBox(height: 12),
        SwitchListTile(
          contentPadding: EdgeInsets.zero,
          title: const Text('Minimum AI score'),
          value: quality,
          onChanged: (v) => setState(() => quality = v),
        ),
        TextField(
          controller: score,
          enabled: quality,
          keyboardType: TextInputType.number,
          inputFormatters: [
            FilteringTextInputFormatter.digitsOnly,
            LengthLimitingTextInputFormatter(3),
          ],
          decoration: InputDecoration(
            labelText: 'AI score (0–100)',
            errorText: valid ? null : 'Enter 0 to 100',
          ),
          onChanged: (_) => setState(() {}),
        ),
        CheckboxListTile(
          contentPadding: EdgeInsets.zero,
          title: const Text('Include unscored'),
          value: unscored,
          onChanged: quality ? (v) => setState(() => unscored = v!) : null,
        ),
        SwitchListTile(
          contentPadding: EdgeInsets.zero,
          title: const Text('Minimum user rating'),
          value: user,
          onChanged: (v) => setState(() => user = v),
        ),
        Wrap(
          children: [
            for (var n = 1; n <= 5; n++)
              IconButton(
                tooltip: '$n stars or higher',
                onPressed: user ? () => setState(() => rating = n) : null,
                icon: Icon(n <= rating ? Icons.star : Icons.star_border),
              ),
          ],
        ),
        const Text('Always includes unrated items'),
        const SizedBox(height: 16),
        Wrap(
          spacing: 8,
          children: [
            TextButton(
              onPressed: () => Navigator.pop(context),
              child: const Text('Cancel'),
            ),
            TextButton(onPressed: reset, child: const Text('Reset')),
            FilledButton(
              onPressed: valid
                  ? () => Navigator.pop(
                      context,
                      FeedFilters(
                        sources: sources,
                        qualityEnabled: quality,
                        minimum: int.tryParse(score.text) ?? 0,
                        unscored: unscored,
                        ratingEnabled: user,
                        rating: rating,
                      ),
                    )
                  : null,
              child: const Text('Apply'),
            ),
          ],
        ),
      ],
    ),
  );
}
