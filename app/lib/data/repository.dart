import 'api.dart';
import 'feed_filters.dart';
import 'models.dart';

class Repository {
  Repository(this.api);
  final Api api;
  String get base => api.base;
  Future<void> saveConnection(String value) => api.saveConnection(value);
  void dispose() => api.client.close();
  Future<FeedPage> page(String? cursor) async => FeedPage.fromJson(
    await api.request(
      '/feed${cursor == null ? '' : '?cursor=${Uri.encodeComponent(cursor)}'}',
    ),
  );
  Future<FeedPage> updates(String watermark) async => FeedPage.fromJson(
    await api.request('/updates?since=${Uri.encodeComponent(watermark)}'),
  );
  Future<FeedPage> pageFrom(
    String? day,
    int minimum,
    bool unscored,
  ) async => FeedPage.fromJson(
    await api.request(
      '/feed?${Uri(queryParameters: {'start_day': ?day, 'minimum': '$minimum', 'unscored': '$unscored'}).query}',
    ),
  );
  Future<List<String>> timeline(int minimum, bool unscored) async {
    final data = await api.request(
      '/timeline?minimum=$minimum&unscored=$unscored',
    );
    return (data['days'] as List? ?? []).cast<String>();
  }

  Future<List<FeedItem>> saved() async =>
      FeedPage.fromJson(await api.request('/saved')).items;
  Future<FeedPage> filteredPage(String? cursor, FeedFilters filters) async {
    if (cursor != null || !filters.active) return page(cursor);
    return FeedPage.fromJson(await api.request('/feed?${filters.query}'));
  }

  Future<List<String>> filteredTimeline(FeedFilters filters) async {
    if (!filters.active) return timeline(0, true);
    final data = await api.request('/timeline?${filters.query}');
    return (data['days'] as List).cast<String>();
  }

  Future<Map<String, dynamic>> search(
    String query,
    FeedFilters filters,
    bool saved, {
    String? cursor,
    RequestCancellation? cancellation,
  }) => api.request(
    '/search',
    cancellation: cancellation,
    method: 'POST',
    body: {
      'query': query,
      'filters': filters.json,
      'saved': saved,
      'cursor': cursor,
    },
  );
  Future<ServerStatus> status() async =>
      ServerStatus.fromJson(await api.request('/status'));
  Future<void> feedback(String id, String field, bool value) async {
    await api.request(
      '/items/${Uri.encodeComponent(id)}',
      method: 'PATCH',
      body: {field: value},
    );
  }

  Future<RefreshResult> refresh(String id) async => RefreshResult.fromJson(
    await api.request('/refresh', method: 'POST', body: {'request_id': id}),
  );
  Future<RefreshResult> refreshSource(String request, String source) async =>
      RefreshResult.fromJson(
        await api.request(
          '/refresh',
          method: 'POST',
          body: {'request_id': request, 'source': source},
        ),
      );
  Future<void> analyze(String id) async {
    await api.request(
      '/items/${Uri.encodeComponent(id)}/analysis',
      method: 'POST',
    );
  }

  Future<void> rate(String id, int score) async {
    await api.request(
      '/items/${Uri.encodeComponent(id)}',
      method: 'PATCH',
      body: {'rating': score},
    );
  }

  Future<RefreshResult> refreshStatus(String id) async =>
      RefreshResult.fromJson(await api.request('/refresh/$id'));
  Future<Map<String, dynamic>> options(String id) =>
      api.request('/sources/$id/options');
  Future<void> saveSource(
    SourceEntry source,
    Map<String, dynamic> config,
  ) async {
    await api.request(
      '/${source.subscription ? 'subscriptions' : 'sources'}/${source.id}',
      method: 'PUT',
      body: {...config, if (source.subscription) 'kind': source.kind},
    );
  }

  Future<void> saveBudget(String kind, Map<String, dynamic> body) async {
    await api.request('/collection-settings/$kind', method: 'PUT', body: body);
  }

  Future<void> setProvider(String kind, bool enabled) async {
    await api.request(
      '/providers/$kind',
      method: 'PUT',
      body: {'enabled': enabled},
    );
  }

  Future<void> addSubscription(Map<String, dynamic> config) async {
    await api.request('/subscriptions', method: 'POST', body: config);
  }

  Future<void> removeSubscription(String id) async {
    await api.request('/subscriptions/$id', method: 'DELETE');
  }

  String thumbnail(String id) =>
      '$base/items/${Uri.encodeComponent(id)}/thumbnail';
}
