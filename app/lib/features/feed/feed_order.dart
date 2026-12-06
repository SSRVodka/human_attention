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

/// Spread later batches across cards from the same refresh without moving any
/// existing card relative to another. Annotation-only updates never enter here.
List<FeedItem> mergeArrivals(List<FeedItem> arrivals, List<FeedItem> existing) {
  final groups = <(String?, String?), List<FeedItem>>{};
  for (final row in arrivals) {
    groups.putIfAbsent((row.collectionDay, row.refreshId), () => []).add(row);
  }
  final insertions = <int, List<FeedItem>>{};
  for (final entry in groups.entries) {
    final (day, refresh) = entry.key;
    final positions = [
      if (refresh != null)
        for (var i = 0; i < existing.length; i++)
          if (existing[i].collectionDay == day &&
              existing[i].refreshId == refresh)
            i,
    ];
    final start = existing.indexWhere(
      (r) => (r.collectionDay ?? '').compareTo(day ?? '') <= 0,
    );
    for (var n = 0; n < entry.value.length; n++) {
      final position = positions.isEmpty
          ? (start < 0 ? existing.length : start)
          : positions[n * positions.length ~/ entry.value.length];
      insertions.putIfAbsent(position, () => []).add(entry.value[n]);
    }
  }
  return [
    for (var i = 0; i <= existing.length; i++) ...[
      ...?insertions[i],
      if (i < existing.length) existing[i],
    ],
  ];
}
