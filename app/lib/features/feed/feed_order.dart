import 'dart:math';

import '../../data/models.dart';

/// Mix only unseen arrivals; build backwards to avoid repeating the existing
/// day's first source at the insertion boundary.
List<FeedItem> mixNewCards(
  List<FeedItem> incoming,
  List<FeedItem> existing, {
  Random? random,
}) {
  final rng = random ?? Random();
  final known = existing.map((r) => r.id).toSet();
  final days = <String?, Map<String, List<FeedItem>>>{};
  for (final row in incoming) {
    if (!known.add(row.id)) continue;
    days
        .putIfAbsent(row.collectionDay, () => {})
        .putIfAbsent(row.source, () => [])
        .add(row);
  }
  final result = <FeedItem>[];
  for (final day in days.entries) {
    final groups = day.value;
    for (final group in groups.values) {
      group.shuffle(rng);
    }
    String? last = existing
        .where((r) => r.collectionDay == day.key)
        .firstOrNull
        ?.source;
    final reversed = <FeedItem>[];
    while (groups.isNotEmpty) {
      var choices = groups.keys.where((source) => source != last).toList();
      if (choices.isEmpty) choices = groups.keys.toList();
      final source = choices[rng.nextInt(choices.length)];
      reversed.add(groups[source]!.removeLast());
      last = source;
      if (groups[source]!.isEmpty) groups.remove(source);
    }
    result.addAll(reversed.reversed);
  }
  return result;
}
