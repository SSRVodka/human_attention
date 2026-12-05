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
  String? cursor, watermark, error, refreshId;
  bool busy = false, exhausted = false, refreshing = false, checking = false;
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
    final current = _generation;
    busy = true;
    error = null;
    changed();
    try {
      final page = await repository.page(cursor);
      if (_disposed || current != _generation) return;
      final known = items.map((r) => r.id).toSet();
      items.addAll(page.items.where((r) => known.add(r.id)));
      watermark ??= page.watermark;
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
      final added = mixNewCards(page.items, items);
      watermark = page.watermark;
      if (added.isEmpty) return;
      beforePrepend?.call();
      items.insertAll(0, added);
      changed();
      afterPrepend?.call();
    } catch (_) {
      /* Retry from the last committed watermark. */
    } finally {
      checking = false;
    }
  }

  Future<String?> refresh() async {
    if (refreshing) return null;
    refreshing = true;
    changed();
    final bytes = List.generate(16, (_) => Random.secure().nextInt(256));
    bytes[6] = (bytes[6] & 15) | 64;
    bytes[8] = (bytes[8] & 63) | 128;
    final hex = bytes.map((b) => b.toRadixString(16).padLeft(2, '0')).join();
    refreshId ??=
        '${hex.substring(0, 8)}-${hex.substring(8, 12)}-${hex.substring(12, 16)}-${hex.substring(16, 20)}-${hex.substring(20)}';
    try {
      var result = await repository.refresh(refreshId!);
      while (!_disposed && !result.done) {
        await Future<void>.delayed(const Duration(seconds: 2));
        if (_disposed) return null;
        await checkUpdates();
        result = await repository.refreshStatus(refreshId!);
      }
      if (_disposed) return null;
      await checkUpdates();
      refreshId = null;
      return result.summary;
    } catch (_) {
      return 'Collection status unavailable. Refresh to retry the same request.';
    } finally {
      refreshing = false;
      changed();
    }
  }
}
