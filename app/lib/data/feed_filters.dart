import 'models.dart';

class FeedFilters {
  const FeedFilters({
    this.sources = const {},
    this.qualityEnabled = false,
    this.minimum = 0,
    this.unscored = true,
    this.ratingEnabled = false,
    this.rating = 1,
  });
  final Set<String> sources;
  final bool qualityEnabled, unscored, ratingEnabled;
  final int minimum, rating;
  bool get active => sources.isNotEmpty || qualityEnabled || ratingEnabled;
  Map<String, dynamic> get json => {
    'sources': sources.toList()..sort(),
    'minimum': qualityEnabled ? minimum : 0,
    'unscored': !qualityEnabled || unscored,
    'rating': ratingEnabled ? rating : 0,
  };
  String get query => Uri(
    queryParameters: {
      'sources': sources.toList()..sort(),
      'minimum': '${json['minimum']}',
      'unscored': '${json['unscored']}',
      'rating': '${json['rating']}',
    },
  ).query;
  bool matches(FeedItem item) =>
      (sources.isEmpty || sources.contains(item.sourceKind)) &&
      (!qualityEnabled ||
          (item.relevance == null ? unscored : item.relevance! >= minimum)) &&
      (!ratingEnabled || item.rating == null || item.rating! >= rating);
}
