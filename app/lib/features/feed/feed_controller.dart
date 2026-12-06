import 'dart:io';
import 'dart:math';

import 'package:material_ui/material_ui.dart';

import '../../data/models.dart';
import '../../data/repository.dart';
import 'feed_order.dart';

class FeedController extends ChangeNotifier {
  FeedController(this.repository);
  final Repository repository;
  List<FeedItem> items = [], saved = [];
  List<String> days = [];
  String? startDay, timelineError;
  int _indexGeneration = 0;
  String? cursor, watermark, error, refreshId;
  bool busy = false, exhausted = false, refreshing = false, checking = false;
  String phase = 'idle';
  int minimumQuality = 0;
  bool includeUnscored = true;
  List<FeedItem> get visibleItems => items
      .where(
        (r) => r.relevance == null
            ? includeUnscored
            : r.relevance! >= minimumQuality,
      )
      .toList();
  Future<void> filter(int minimum, bool unscored) async {
    minimumQuality = minimum;
    includeUnscored = unscored;
    await load(refresh: true);
  }

  Future<void> loadTimeline() async {
    final request = ++_indexGeneration;
    try {
      final result = await repository.timeline(minimumQuality, includeUnscored);
      if (_disposed || request != _indexGeneration) return;
      days = result;
      timelineError = null;
    } catch (_) {
      if (_disposed || request != _indexGeneration) return;
      timelineError = 'Could not load timeline dates. Retry';
    }
    changed();
  }

  bool _disposed = false;
  int _generation = 0;
  VoidCallback? beforePrepend, afterPrepend;
  @override
  void dispose() {
    _disposed = true;
    super.dispose();
  }

  void changed() {
    if (!_disposed) notifyListeners();
  }

  Future<void> load({bool refresh = false}) async {
    if (busy && !refresh) return;
    if (refresh) {
      _generation++;
      cursor = null;
      watermark = null;
      items = [];
      exhausted = false;
    }
    if (cursor == null) loadTimeline();
    final current = _generation;
    busy = true;
    error = null;
    changed();
    try {
      final page =
          cursor == null &&
              (startDay != null || minimumQuality != 0 || !includeUnscored)
          ? await repository.pageFrom(startDay, minimumQuality, includeUnscored)
          : await repository.page(cursor);
      if (_disposed || current != _generation) return;
      final known = items.map((r) => r.id).toSet();
      items.addAll(page.items.where((r) => known.add(r.id)));
      watermark ??= page.watermark;
      phase = page.phase;
      cursor = page.cursor;
      exhausted = page.exhausted;
    } catch (e) {
      if (!_disposed && current == _generation) {
        error = e is HttpException
            ? e.message
            : 'Cannot reach the feed. Check the backend address in Settings.';
      }
    } finally {
      if (!_disposed && current == _generation) {
        busy = false;
        changed();
      }
    }
  }

  Future<void> loadSaved() async {
    saved = await repository.saved();
    changed();
  }

  Future<void> feedback(FeedItem item, String field, bool value) async {
    await repository.feedback(item.id, field, value);
    for (final row in {
      ...items,
      ...saved,
      item,
    }.where((r) => r.id == item.id)) {
      if (field == 'saved') row.saved = value;
      if (field == 'disliked') row.disliked = value;
    }
    if (field == 'saved' && !value) saved.removeWhere((r) => r.id == item.id);
    changed();
  }

  Future<void> viewed(String id) => repository.feedback(id, 'viewed', true);

  Future<void> checkUpdates() async {
    if (watermark == null || checking) return;
    final current = _generation;
    checking = true;
    try {
      final page = await repository.updates(watermark!);
      if (_disposed || current != _generation) return;
      final scoped = page.items
          .where(
            (r) =>
                startDay == null ||
                r.collectionDay == null ||
                (startDay != 'earlier' &&
                    r.collectionDay!.compareTo(startDay!) <= 0),
          )
          .toList();
      final added = mixNewCards(scoped, items);
      if (page.items.isNotEmpty || days.isEmpty || timelineError != null) {
        loadTimeline();
      }
      watermark = page.watermark;
      final phaseChanged = phase != page.phase;
      phase = page.phase;
      final incoming = {for (final row in page.items) row.id: row};
      final hasUpdates = items.any((r) => incoming.containsKey(r.id));
      final expired = items.any(
        (r) => r.canAnalyze && page.day != null && r.collectionDay != page.day,
      );
      if (added.isEmpty && !hasUpdates && !expired) {
        if (phaseChanged) changed();
        return;
      }
      beforePrepend?.call();
      for (var i = 0; i < items.length; i++) {
        items[i] = incoming[items[i].id] ?? items[i];
        if (page.day != null && items[i].collectionDay != page.day) {
          items[i].canAnalyze = false;
        }
      }
      for (var i = 0; i < saved.length; i++) {
        saved[i] = incoming[saved[i].id] ?? saved[i];
      }
      items = mergeArrivals(added, items);
      changed();
      afterPrepend?.call();
    } catch (_) {
      /* Retry from the last committed watermark. */
    } finally {
      checking = false;
    }
  }

  Future<String?> refresh({String? source}) async {
    if (refreshing || phase != 'idle') return null;
    refreshing = true;
    changed();
    final bytes = List.generate(16, (_) => Random.secure().nextInt(256));
    bytes[6] = (bytes[6] & 15) | 64;
    bytes[8] = (bytes[8] & 63) | 128;
    final hex = bytes.map((b) => b.toRadixString(16).padLeft(2, '0')).join();
    refreshId ??=
        '${hex.substring(0, 8)}-${hex.substring(8, 12)}-${hex.substring(12, 16)}-${hex.substring(16, 20)}-${hex.substring(20)}';
    try {
      final result = source == null
          ? await repository.refresh(refreshId!)
          : await repository.refreshSource(refreshId!, source);
      if (_disposed) return null;
      phase = result.done ? 'idle' : result.phase;
      refreshId = null;
      return result.accepted
          ? 'Refresh accepted'
          : 'Already updating · ${result.phase}';
    } catch (_) {
      return 'Collection status unavailable. Refresh to retry the same request.';
    } finally {
      refreshing = false;
      changed();
    }
  }

  Future<void> analyze(FeedItem item) async {
    if (!item.canAnalyze || item.analysisState == 'pending') return;
    item.analysisState = 'pending';
    changed();
    try {
      await repository.analyze(item.id);
      item.canAnalyze = false;
      phase = 'analyzing';
    } catch (_) {
      item.analysisState = null;
      rethrow;
    } finally {
      changed();
    }
  }

  Future<void> rate(FeedItem item, int score) async {
    await repository.rate(item.id, score);
    item.rating = score;
    changed();
  }
}
