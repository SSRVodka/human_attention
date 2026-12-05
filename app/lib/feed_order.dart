import 'dart:math';

/// Mix only unseen arrivals; build backwards to avoid repeating the existing
/// day's first source at the insertion boundary.
List<Map<String, dynamic>> mixNewCards(
  List<Map<String, dynamic>> incoming,
  List<Map<String, dynamic>> existing, {
  Random? random,
}) {
  final rng = random ?? Random();
  final known = existing.map((r) => r['id']).toSet();
  final days = <String?, Map<String, List<Map<String, dynamic>>>>{};
  for (final row in incoming) {
    if (!known.add(row['id'])) continue;
    days
        .putIfAbsent(row['collection_day'], () => {})
        .putIfAbsent(row['source'], () => [])
        .add(row);
  }
  final result = <Map<String, dynamic>>[];
  for (final day in days.entries) {
    final groups = day.value;
    for (final group in groups.values) {
      group.shuffle(rng);
    }
    String? last = existing
        .where((r) => r['collection_day'] == day.key)
        .firstOrNull?['source'];
    final reversed = <Map<String, dynamic>>[];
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
