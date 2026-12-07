const defaultSearchDebounce = Duration(milliseconds: 300);

String aiDescription(String? identity) {
  if (identity == null) return 'Connecting';
  final modules = {
    for (final entry in identity.split(', '))
      if (entry.contains(':'))
        entry.substring(0, entry.indexOf(':')): entry.substring(
          entry.indexOf(':') + 1,
        ),
  };
  return 'Scoring: ${modules['openjev'] ?? 'off'}\nSummaries: ${modules['general'] ?? 'off'}';
}

class FeedItem {
  FeedItem.fromJson(Map<String, dynamic> json)
    : id = json['id'] as String? ?? '',
      source = json['source'] as String? ?? '',
      sourceKind =
          json['source_kind'] as String? ??
          (json['source'] as String? ?? '').replaceFirst(
            RegExp(r'_[0-9a-f-]+$'),
            '',
          ),
      kind = json['kind'] as String? ?? '',
      title = json['title'] as String? ?? '',
      url = json['url'] as String? ?? '',
      text = json['text'] as String? ?? '',
      excerpt = json['excerpt'] as String? ?? '',
      author = json['author'] as String? ?? '',
      language = json['language'] as String? ?? '',
      sourceName = json['source_name'] as String?,
      published = json['published'] as String?,
      collectionDay = json['collection_day'] as String?,
      refreshId = json['refresh_id'] as String?,
      original = json['original'] as String?,
      image = json['image'] as String?,
      width = (json['width'] as num?)?.toDouble() ?? 16,
      height = (json['height'] as num?)?.toDouble() ?? 9,
      stars = (json['stars'] as num?)?.toInt() ?? 0,
      relevance = (json['evaluation']?['quality'] as num?)?.toDouble(),
      recommended = json['evaluation']?['recommended'] == true,
      summary = (json['evaluation']?['summary'] as List? ?? []).join(' '),
      category = json['category'] ?? '',
      analysisState = json['analysis_state'],
      canAnalyze = json['can_analyze'] == true,
      rating = json['rating'] as int?,
      saved = json['saved'] == true,
      disliked = json['disliked'] == true,
      viewed = json['viewed'] == true;
  final String id;
  final String source;
  final String sourceKind;
  final String kind;
  final String title;
  final String url;
  final String text, excerpt;
  final String author;
  final String language;
  final String? sourceName;
  final String? published;

  DateTime? get publishedTime => DateTime.tryParse(published ?? '')?.toLocal();
  String get sourceDateLabel => publishedTime == null
      ? 'Publication date unavailable'
      : '${kind == 'repository' ? 'Created' : 'Published'} ${publishedTime!.toIso8601String().split('T').first}';
  String get sourceDateDetails => publishedTime == null
      ? 'Source publication date unavailable'
      : '${kind == 'repository' ? 'Repository created' : 'Published'}: $publishedTime\nLocal time (${publishedTime!.timeZoneName})';
  final String? collectionDay, refreshId;
  final String? original, image;
  final double width;
  final double height;
  final int stars;
  final double? relevance;
  final String summary, category;
  final bool recommended;
  String? analysisState;
  bool canAnalyze;
  int? rating;
  bool saved;
  bool disliked;
  bool viewed;
}

class FeedPage {
  FeedPage.fromJson(Map<String, dynamic> json)
    : items = (json['items'] as List)
          .map((r) => FeedItem.fromJson(Map<String, dynamic>.from(r)))
          .toList(),
      cursor = json['cursor'],
      watermark = json['watermark'],
      exhausted = json['exhausted'] ?? false,
      phase = json['activity']?['phase'] ?? 'idle',
      day = json['day'];
  final List<FeedItem> items;
  final String? cursor, watermark;
  final bool exhausted;
  final String phase;
  final String? day;
}

class SourceEntry {
  SourceEntry.fromJson(Map<String, dynamic> json)
    : id = json['id'],
      kind = json['kind'] ?? json['id'],
      config = Map<String, dynamic>.from(json['config']),
      count = json['count'] ?? 0,
      success = json['success'],
      error = json['error'],
      jobs = (json['jobs'] as List? ?? []).cast<Map<String, dynamic>>();
  bool get subscription => !['github', 'arxiv', 'wallpaper'].contains(kind);
  final String id, kind;
  final Map<String, dynamic> config;
  final int count;
  final String? success, error;
  final List<Map<String, dynamic>> jobs;
}

class ProviderEntry {
  ProviderEntry.fromJson(Map<String, dynamic> json)
    : kind = json['kind'],
      name = json['name'],
      enabled = json['enabled'] == true,
      ready = json['ready'] == true,
      setup = json['setup'];
  final String kind, name;
  final bool enabled, ready;
  final String? setup;
}

class ServerStatus {
  ServerStatus.fromJson(Map<String, dynamic> json)
    : sources = (json['sources'] as List? ?? [])
          .map((r) => SourceEntry.fromJson(Map<String, dynamic>.from(r)))
          .toList(),
      budgets = (json['collection']?['providers'] as List? ?? [])
          .map((r) => CollectionBudget.fromJson(Map<String, dynamic>.from(r)))
          .toList(),
      providers = (json['providers'] as List? ?? [])
          .map((r) => ProviderEntry.fromJson(Map<String, dynamic>.from(r)))
          .toList(),
      subscriptionOptions = Map<String, dynamic>.from(
        json['subscription_options'] ?? {},
      ),
      ai = json['ai'] ?? 'off',
      pending = json['pending_evaluations'] ?? 0,
      searchDebounce = Duration(
        milliseconds:
            json['search']?['debounce_ms'] as int? ??
            defaultSearchDebounce.inMilliseconds,
      ),
      timezone = json['collection']?['timezone'] ?? '—',
      times = (json['collection']?['times'] as List? ?? []).cast<String>();
  final List<SourceEntry> sources;
  final List<ProviderEntry> providers;
  final List<CollectionBudget> budgets;
  final Map<String, dynamic> subscriptionOptions;
  final Duration searchDebounce;
  final String ai, timezone;
  final int pending;
  final List<String> times;
}

class RefreshResult {
  RefreshResult.fromJson(Map<String, dynamic> json)
    : accepted = json['accepted'] ?? true,
      phase = json['phase'] ?? 'collecting',
      done = json['done'] == true,
      summary = (json['sources'] as List? ?? [])
          .map(
            (s) =>
                "${s['source']}: ${s['collected']} collected, ${s['pending']} pending, ${s['filtered']} filtered. ${s['state']}",
          )
          .join('\n');
  final bool done, accepted;
  final String phase;
  final String summary;
}

class CollectionBudget {
  CollectionBudget.fromJson(Map<String, dynamic> json)
    : kind = json['kind'],
      revision = json['revision'],
      dailyLimit = json['daily_limit'],
      manualBatch = json['manual_batch'],
      scheduledUsed = json['scheduled_used'],
      subscriptions = (json['subscriptions'] as List)
          .map((s) => BudgetSubscription.fromJson(Map<String, dynamic>.from(s)))
          .toList();
  final String kind;
  final int revision, dailyLimit, manualBatch, scheduledUsed;
  final List<BudgetSubscription> subscriptions;
}

class BudgetSubscription {
  BudgetSubscription.fromJson(Map<String, dynamic> json)
    : id = json['id'],
      name = json['name'],
      weight = json['weight'],
      enabled = json['enabled'];
  final String id, name;
  final int weight;
  final bool enabled;
}
