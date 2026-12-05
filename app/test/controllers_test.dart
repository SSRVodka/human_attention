import 'dart:async';

import 'package:flutter_test/flutter_test.dart';
import 'package:human_attention/data/api.dart';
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
          {'id': '$source$n', 'source': source, 'collection_day': '2026-12-05'},
    ],
    'watermark': 'next',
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
