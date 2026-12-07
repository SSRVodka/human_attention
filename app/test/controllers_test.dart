import 'dart:async';

import 'package:flutter_test/flutter_test.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:human_attention/data/api.dart';
import 'package:human_attention/data/feed_filters.dart';
import 'package:human_attention/data/models.dart';
import 'package:human_attention/data/repository.dart';
import 'package:human_attention/features/feed/feed_controller.dart';
import 'package:human_attention/features/settings/settings_controller.dart';

class MemoryRepository extends Repository {
  MemoryRepository() : super(Api());
  final requests = <String>[];
  final subscriptions = <Map<String, dynamic>>[];
  final pending = Completer<RefreshResult>();
  bool fail = true;
  int? quality;
  int analyses = 0;
  @override
  Future<void> rate(String id, int score) async {}
  String day = "2026-12-05";
  @override
  Future<List<String>> timeline(int minimum, bool unscored) async => [day];
  @override
  Future<FeedPage> filteredPage(String? cursor, FeedFilters filters) =>
      filters.active ? updates('start') : page(cursor);
  @override
  Future<List<String>> filteredTimeline(FeedFilters filters) async => [day];
  @override
  Future<void> analyze(String id) async {
    analyses++;
  }

  @override
  Future<FeedPage> page(String? cursor) async => FeedPage.fromJson({
    'items': [],
    'cursor': 'stored',
    'watermark': 'start',
    'exhausted': true,
  });
  @override
  Future<FeedPage> updates(String watermark) async => FeedPage.fromJson({
    'items': [
      for (final source in ['a', 'b', 'c'])
        for (var n = 0; n < 3; n++)
          {
            'id': '$source$n',
            'source': source,
            'collection_day': '2026-12-05',
            'can_analyze': true,
            if (quality != null && n == 0) 'evaluation': {'quality': quality},
          },
    ],
    'watermark': 'next',
    'day': day,
  });
  @override
  Future<RefreshResult> refresh(String id) async {
    requests.add(id);
    if (fail) {
      fail = false;
      throw Exception('Network interruption');
    }
    return pending.future;
  }

  @override
  Future<ServerStatus> status() async =>
      ServerStatus.fromJson({'sources': subscriptions, 'ai': 'off'});
  @override
  Future<void> addSubscription(Map<String, dynamic> config) async {
    subscriptions.add({'id': 'one', 'kind': 'rss', 'config': config});
  }

  @override
  Future<void> saveSource(
    SourceEntry source,
    Map<String, dynamic> config,
  ) async {
    subscriptions.single['config'] = config;
  }

  @override
  Future<void> removeSubscription(String id) async {
    subscriptions.clear();
  }
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  test('backend address persists across API instances', () async {
    SharedPreferences.setMockInitialValues({});
    final original = Api();
    final restored = Api();
    addTearDown(() {
      original.client.close();
      restored.client.close();
    });
    final initial = original.base;
    await original.restoreConnection();
    expect(original.base, initial);
    await original.saveConnection('https://backend.example.test');
    await restored.restoreConnection();
    expect(restored.base, 'https://backend.example.test');
    SharedPreferences.setMockInitialValues({});
  });
  test(
    'refresh retains request identity and mixes only new arrivals',
    () async {
      final repository = MemoryRepository();
      final controller = FeedController(repository);
      await controller.load();
      expect(await controller.refresh(), contains('retry'));
      final retry = controller.refresh();
      expect(await controller.refresh(), isNull);
      expect(repository.requests.length, 2);
      expect(repository.requests.toSet().length, 1);
      repository.pending.complete(
        RefreshResult.fromJson({'done': true, 'sources': []}),
      );
      await retry;
      expect(controller.items, isEmpty); // The spinner ends at acknowledgement.
      await controller.checkUpdates();
      expect(controller.items.length, 9);
      expect(
        controller.items.take(3).map((r) => r.source).toSet().length,
        greaterThan(1),
      );
      final order = controller.items.map((r) => r.id).toList();
      await controller.checkUpdates();
      expect(controller.items.map((r) => r.id), order);
      expect(controller.refreshId, isNull);
      controller.dispose();
      repository.dispose();
    },
  );

  test('annotations keep order, filters include unscored, analysis is single-flight', () async {
    final repository = MemoryRepository();
    final controller = FeedController(repository);
    await controller.load();
    await controller.checkUpdates();
    final order = controller.items.map((r) => r.id).toList();
    var anchors = 0;
    controller.afterPrepend = () {
      anchors++;
    };
    repository.quality = 80;
    await controller.checkUpdates();
    expect(controller.items.map((r) => r.id), order);
    expect(anchors, 1);
    await controller.filter(70, true);
    expect(controller.visibleItems.length, 9);
    await controller.filter(70, false);
    expect(controller.visibleItems.length, 3);
    final card = controller.items.first;
    await Future.wait([controller.analyze(card), controller.analyze(card)]);
    expect(repository.analyses, 1);
    repository.day = '2026-12-06';
    await controller.checkUpdates();
    expect(controller.items.every((r) => r.canAnalyze), true);
    controller.dispose();
    repository.dispose();
  });

  test('rating changes update both views and retain unrated items', () async {
    final repository = MemoryRepository();
    final controller = FeedController(repository);
    controller.filters = const FeedFilters(ratingEnabled: true, rating: 4);
    final row = FeedItem.fromJson({'id': 'rated', 'rating': 5});
    controller.items = [
      row,
      FeedItem.fromJson({'id': 'unrated'}),
    ];
    controller.saved = [
      FeedItem.fromJson({'id': 'rated', 'rating': 5, 'saved': true}),
    ];
    await controller.rate(row, 2);
    expect(controller.visibleItems.map((r) => r.id), ['unrated']);
    expect(controller.visibleSaved, isEmpty);
    expect(controller.saved.single.rating, 2);
    controller.dispose();
    repository.dispose();
  });

  test(
    'subscription CRUD changes settings without triggering collection',
    () async {
      final repository = MemoryRepository();
      final controller = SettingsController(repository);
      await controller.load();
      expect(controller.status!.sources, isEmpty);
      await controller.add({
        'name': 'Example',
        'url': 'https://example.org/feed',
        'enabled': true,
      });
      final source = controller.status!.sources.single;
      await controller.save(source, {...source.config, 'enabled': false});
      expect(controller.status!.sources.single.config['enabled'], false);
      await controller.remove(source);
      expect(controller.status!.sources, isEmpty);
      expect(repository.requests, isEmpty);
      controller.dispose();
      repository.dispose();
    },
  );
}
