import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'dart:math' as math;

import 'package:material_ui/material_ui.dart';
import 'package:url_launcher/url_launcher.dart';

import 'appearance.dart';
import 'source_preferences.dart';
import 'timeline_rail.dart';
import 'feed_order.dart';

import 'package:flutter_staggered_grid_view/flutter_staggered_grid_view.dart';

import 'media.dart';

Future<void> main() async {
  WidgetsFlutterBinding.ensureInitialized();
  PaintingBinding.instance.imageCache.maximumSizeBytes = 64 * 1024 * 1024;
  await appearance.restore();
  runApp(const AttentionApp());
}

class Api {
  String base = const String.fromEnvironment(
    'API_URL',
    defaultValue: 'http://127.0.0.1:8787',
  );
  final HttpClient client = HttpClient()
    ..connectionTimeout = const Duration(seconds: 10);
  Future<Map<String, dynamic>> request(
    String path, {
    String method = 'GET',
    Object? body,
  }) async {
    final request = await client.openUrl(method, Uri.parse('$base$path'));
    if (body != null) {
      request.headers.contentType = ContentType.json;
      request.write(jsonEncode(body));
    }
    final response = await request.close().timeout(const Duration(seconds: 30));
    final text = await utf8.decoder.bind(response).join();
    if (response.statusCode >= 400) {
      throw HttpException(
        'Request failed (${response.statusCode}). ${response.statusCode == 410 ? 'Refresh your feed.' : 'Try again.'}',
      );
    }
    return jsonDecode(text) as Map<String, dynamic>;
  }
}

class AttentionApp extends StatelessWidget {
  const AttentionApp({super.key});
  @override
  Widget build(BuildContext context) {
    ThemeData theme(Brightness brightness) => ThemeData(
      colorScheme: ColorScheme.fromSeed(
        seedColor: appearance.seed,
        brightness: brightness,
      ),
      scaffoldBackgroundColor: brightness == Brightness.light
          ? const Color(0xfff7f5f0)
          : const Color(0xff181a18),
      useMaterial3: true,
      cardTheme: const CardThemeData(elevation: 0, margin: EdgeInsets.zero),
    );
    return ListenableBuilder(
      listenable: appearance,
      builder: (context, _) => MaterialApp(
        title: 'Human Attention',
        themeMode: appearance.mode,
        debugShowCheckedModeBanner: false,
        theme: theme(Brightness.light),
        darkTheme: theme(Brightness.dark),
        home: const FeedScreen(),
      ),
    );
  }
}

class FeedScreen extends StatefulWidget {
  const FeedScreen({super.key, this.api});
  final Api? api;
  @override
  State<FeedScreen> createState() => _FeedScreenState();
}

class _FeedScreenState extends State<FeedScreen> with WidgetsBindingObserver {
  late final api = widget.api ?? Api();
  final scroll = ScrollController();
  final savedScroll = ScrollController();
  final downloads = <String, double?>{};
  final viewport = GlobalKey();
  final keys = <String, GlobalKey>{};
  final visibleSince = <String, DateTime>{};
  final viewed = <String>{};
  List<Map<String, dynamic>> items = [];
  List<Map<String, dynamic>> saved = [];
  Map<String, dynamic>? status;
  String? cursor, error;
  bool busy = false, exhausted = false, active = true;
  int tab = 0, generation = 0;
  late final Timer timer;
  Timer? updatesTimer;
  String? watermark, refreshId;
  bool refreshing = false, checkingUpdates = false;
  int newItems = 0;
  String selectedDay = 'Earlier collection';
  final dayKeys = <String, GlobalKey>{};

  (String, double)? anchor;
  double lastWidth = 0;
  int columns = 1;
  Map<String, int> layoutIndexes = {};

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    scroll.addListener(() {
      if (scroll.position.extentAfter < 1200 &&
          !busy &&
          !exhausted &&
          error == null &&
          tab == 0) {
        load();
      }
    });
    timer = Timer.periodic(
      const Duration(milliseconds: 250),
      (_) => trackViews(),
    );
    load();
    loadStatus();
    updatesTimer = Timer.periodic(
      const Duration(seconds: 10),
      (_) => checkUpdates(),
    );
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    active = state == AppLifecycleState.resumed;
    if (!active) visibleSince.clear();
  }

  @override
  void dispose() {
    timer.cancel();
    updatesTimer?.cancel();
    WidgetsBinding.instance.removeObserver(this);
    scroll.dispose();
    savedScroll.dispose();
    api.client.close();
    super.dispose();
  }

  void trackViews() {
    if (!active || tab != 0) return;
    final box = viewport.currentContext?.findRenderObject() as RenderBox?;
    if (box == null || !box.hasSize) return;
    final start = box.localToGlobal(Offset.zero).dy;
    final end = start + box.size.height;
    rememberAnchor(start);
    final now = DateTime.now();
    for (final entry in keys.entries) {
      if (viewed.contains(entry.key)) continue;
      final card = entry.value.currentContext?.findRenderObject() as RenderBox?;
      if (card == null || !card.attached || !card.hasSize) {
        visibleSince.remove(entry.key);
        continue;
      }
      final top = card.localToGlobal(Offset.zero).dy;
      final overlap = math.max(
        0,
        math.min(end, top + card.size.height) - math.max(start, top),
      );
      if (overlap >= card.size.height / 2) {
        visibleSince.putIfAbsent(entry.key, () => now);
        if (now.difference(visibleSince[entry.key]!).inMilliseconds >= 1000) {
          viewed.add(entry.key);
          api
              .request(
                '/items/${Uri.encodeComponent(entry.key)}',
                method: 'PATCH',
                body: {'viewed': true},
              )
              .catchError((Object e) {
                viewed.remove(entry.key);
                return <String, dynamic>{};
              });
        }
      } else {
        visibleSince.remove(entry.key);
      }
    }
  }

  Future<void> load({bool refresh = false}) async {
    if (busy && !refresh) return;
    if (refresh) {
      generation++;
      cursor = null;
      items = [];
      keys.clear();
      visibleSince.clear();
      exhausted = false;
      if (scroll.hasClients) scroll.jumpTo(0);
    }
    final current = generation;
    setState(() {
      busy = true;
      error = null;
    });
    try {
      final data = await api.request(
        '/feed${cursor == null ? '' : '?cursor=${Uri.encodeComponent(cursor!)}'}',
      );
      if (!mounted || current != generation) return;
      final batch = (data['items'] as List).cast<Map<String, dynamic>>();
      setState(() {
        final known = items.map((r) => r['id']).toSet();
        items.addAll(batch.where((r) => !known.contains(r['id'])));
        watermark ??= data['watermark'];
        cursor = data['cursor'];
        exhausted = data['exhausted'];
      });
    } catch (e) {
      if (mounted && current == generation) {
        setState(
          () => error = e is HttpException
              ? e.message
              : 'Cannot reach the feed. Check the backend address in Sources.',
        );
      }
    } finally {
      if (mounted && current == generation) setState(() => busy = false);
    }
  }

  Future<void> loadStatus() async {
    try {
      final data = await api.request('/status');
      if (mounted) setState(() => status = data);
    } catch (_) {
      /* Feed request displays connection failures. */
    }
  }

  Future<void> switchTab(int next) async {
    setState(() {
      tab = next;
      visibleSince.clear();
    });
    if (next == 1) {
      try {
        final data = await api.request('/saved');
        if (mounted) {
          setState(
            () => saved = (data['items'] as List).cast<Map<String, dynamic>>(),
          );
        }
      } catch (_) {
        message('Could not load saved items. Try again.');
      }
    }
    if (next == 2) await loadStatus();
  }

  void message(String text) {
    if (mounted) {
      ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(text)));
    }
  }

  Future<void> feedback(
    Map<String, dynamic> item,
    String field,
    bool value,
  ) async {
    try {
      await api.request(
        '/items/${Uri.encodeComponent(item['id'])}',
        method: 'PATCH',
        body: {field: value},
      );
      if (!mounted) return;
      setState(() {
        item[field] = value;
        for (final other in items.where((r) => r['id'] == item['id'])) {
          other[field] = value;
        }
        if (field == 'saved' && !value) {
          saved.removeWhere((r) => r['id'] == item['id']);
        }
      });
      if (field == 'disliked') message('Hidden from future feeds.');
    } catch (_) {
      message('Could not save that change. Try again.');
    }
  }

  Future<void> open(String url) async {
    try {
      final uri = Uri.parse(url);
      if (!['https', 'http'].contains(uri.scheme) ||
          !await launchUrl(uri, mode: LaunchMode.externalApplication)) {
        message('Could not open the source.');
      }
    } catch (_) {
      message('Could not open the source.');
    }
  }

  @override
  Widget build(BuildContext context) {
    final colors = Theme.of(context).colorScheme;
    final wide = MediaQuery.sizeOf(context).width > 800;
    return Scaffold(
      body: SafeArea(
        child: Row(
          children: [
            if (wide)
              NavigationRail(
                selectedIndex: tab,
                onDestinationSelected: switchTab,
                labelType: NavigationRailLabelType.all,
                leading: const Padding(
                  padding: EdgeInsets.symmetric(vertical: 24),
                  child: Icon(Icons.blur_on, size: 34),
                ),
                destinations: const [
                  NavigationRailDestination(
                    icon: Icon(Icons.explore_outlined),
                    selectedIcon: Icon(Icons.explore),
                    label: Text('Discover'),
                  ),
                  NavigationRailDestination(
                    icon: Icon(Icons.bookmark_border),
                    selectedIcon: Icon(Icons.bookmark),
                    label: Text('Saved'),
                  ),
                  NavigationRailDestination(
                    icon: Icon(Icons.tune),
                    label: Text('Settings'),
                  ),
                ],
              ),
            Expanded(
              child: Column(
                children: [
                  Container(
                    padding: const EdgeInsets.fromLTRB(24, 18, 16, 14),
                    decoration: BoxDecoration(
                      border: Border(
                        bottom: BorderSide(color: colors.outlineVariant),
                      ),
                    ),
                    child: Row(
                      children: [
                        Icon(Icons.blur_on, color: colors.primary),
                        const SizedBox(width: 10),
                        const Expanded(
                          child: Text(
                            'human attention',
                            style: TextStyle(
                              fontSize: 19,
                              fontWeight: FontWeight.w700,
                              letterSpacing: -.6,
                            ),
                          ),
                        ),
                        Container(
                          padding: const EdgeInsets.symmetric(
                            horizontal: 10,
                            vertical: 6,
                          ),
                          decoration: BoxDecoration(
                            color: colors.surfaceContainerHighest,
                            borderRadius: BorderRadius.circular(20),
                          ),
                          child: Text(
                            status?['ai'] == null || status?['ai'] == 'off'
                                ? 'AI off'
                                : 'AI on',
                            style: const TextStyle(fontSize: 11),
                          ),
                        ),
                        if (tab == 0 &&
                            MediaQuery.sizeOf(context).width >= 1100)
                          IconButton(
                            tooltip: appearance.timelineVisible
                                ? 'Hide timeline'
                                : 'Show timeline',
                            icon: Icon(
                              appearance.timelineVisible
                                  ? Icons.view_sidebar_outlined
                                  : Icons.view_sidebar,
                            ),
                            onPressed: () {
                              final savedAnchor = anchor;
                              setState(() {
                                appearance.updateTimeline(
                                  !appearance.timelineVisible,
                                );
                              });
                              restoreAnchor(savedAnchor);
                            },
                          ),
                        IconButton(
                          tooltip: 'Refresh',
                          onPressed: refreshing
                              ? null
                              : () {
                                  if (tab == 0) {
                                    fetchMore();
                                    loadStatus();
                                  } else {
                                    switchTab(tab);
                                  }
                                },
                          icon: refreshing
                              ? const SizedBox(
                                  width: 18,
                                  height: 18,
                                  child: CircularProgressIndicator(
                                    strokeWidth: 2,
                                  ),
                                )
                              : const Icon(Icons.refresh, size: 21),
                        ),
                      ],
                    ),
                  ),
                  Expanded(child: tab == 2 ? settingsView() : collectionView()),
                ],
              ),
            ),
          ],
        ),
      ),
      bottomNavigationBar: wide
          ? null
          : NavigationBar(
              selectedIndex: tab,
              onDestinationSelected: switchTab,
              destinations: const [
                NavigationDestination(
                  icon: Icon(Icons.explore_outlined),
                  selectedIcon: Icon(Icons.explore),
                  label: 'Discover',
                ),
                NavigationDestination(
                  icon: Icon(Icons.bookmark_border),
                  selectedIcon: Icon(Icons.bookmark),
                  label: 'Saved',
                ),
                NavigationDestination(
                  icon: Icon(Icons.tune),
                  label: 'Settings',
                ),
              ],
            ),
    );
  }

  void rememberAnchor(double start) {
    final visible = <(String, double)>[];
    for (final entry in keys.entries) {
      final box = entry.value.currentContext?.findRenderObject() as RenderBox?;
      if (box == null || !box.attached || !box.hasSize) continue;
      final top = box.localToGlobal(Offset.zero).dy;
      if (top + box.size.height > start) visible.add((entry.key, top));
    }
    visible.sort((a, b) => a.$2.compareTo(b.$2));
    anchor = visible.firstOrNull;
    if (anchor != null) {
      final row = items.where((r) => r['id'] == anchor!.$1).firstOrNull;
      final day = row?['collection_day'] as String? ?? 'Earlier collection';
      if (day != selectedDay && mounted) setState(() => selectedDay = day);
    }
  }

  void restoreAnchor((String, double)? savedAnchor, [int attempt = 0]) {
    if (savedAnchor == null) return;
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (!mounted || !scroll.hasClients) return;
      final box =
          keys[savedAnchor.$1]?.currentContext?.findRenderObject()
              as RenderBox?;
      final top = box != null && box.attached && box.hasSize
          ? box.localToGlobal(Offset.zero).dy
          : null;
      double delta;
      if (top == null) {
        // Structural changes can move the anchor outside the sliver cache.
        // Seek using nearby mounted cards, then correct to its measured offset.
        final target = layoutIndexes[savedAnchor.$1];
        if (target == null || attempt >= 12) return;
        final nearby =
            keys.entries
                .where(
                  (e) =>
                      layoutIndexes.containsKey(e.key) &&
                      e.value.currentContext != null,
                )
                .toList()
              ..sort(
                (a, b) => (layoutIndexes[a.key]! - target).abs().compareTo(
                  (layoutIndexes[b.key]! - target).abs(),
                ),
              );
        if (nearby.isEmpty) return;
        final entry = nearby.first;
        final candidate =
            entry.value.currentContext!.findRenderObject() as RenderBox;
        if (!candidate.hasSize) return;
        delta =
            candidate.localToGlobal(Offset.zero).dy -
            savedAnchor.$2 +
            (target - layoutIndexes[entry.key]!) *
                (candidate.size.height + 16) /
                columns;
      } else {
        delta = top - savedAnchor.$2;
      }
      scroll.jumpTo(
        (scroll.offset + delta).clamp(0.0, scroll.position.maxScrollExtent),
      );
      if (top == null) restoreAnchor(savedAnchor, attempt + 1);
    });
  }

  Future<void> checkUpdates() async {
    if (watermark == null || checkingUpdates || !active) return;
    checkingUpdates = true;
    try {
      final data = await api.request(
        '/updates?since=${Uri.encodeComponent(watermark!)}',
      );
      if (!mounted) return;
      final added = mixNewCards(
        (data['items'] as List).cast<Map<String, dynamic>>(),
        items,
      );
      if (added.isEmpty) {
        watermark = data['watermark'];
        return;
      }
      final oldAnchor = scroll.hasClients && scroll.offset > 20 ? anchor : null;
      setState(() {
        watermark = data['watermark'];
        items.insertAll(0, added);
        if (oldAnchor != null) newItems += added.length;
      });
      restoreAnchor(oldAnchor);
    } catch (_) {
      // The next stored-state check retries from the same watermark.
    } finally {
      checkingUpdates = false;
    }
  }

  Future<void> fetchMore() async {
    if (refreshing) return;
    setState(() => refreshing = true);
    final random = math.Random.secure();
    final bytes = List.generate(16, (_) => random.nextInt(256));
    bytes[6] = (bytes[6] & 15) | 64;
    bytes[8] = (bytes[8] & 63) | 128;
    final hex = bytes.map((b) => b.toRadixString(16).padLeft(2, '0')).join();
    refreshId ??=
        '${hex.substring(0, 8)}-${hex.substring(8, 12)}-${hex.substring(12, 16)}-${hex.substring(16, 20)}-${hex.substring(20)}';
    try {
      var result = await api.request(
        '/refresh',
        method: 'POST',
        body: {'request_id': refreshId},
      );
      while (mounted && result['done'] != true) {
        await Future<void>.delayed(const Duration(seconds: 2));
        if (!mounted) return;
        await checkUpdates();
        result = await api.request('/refresh/$refreshId');
      }
      if (!mounted) return;
      await checkUpdates();
      await loadStatus();
      message(
        (result['sources'] as List)
            .map(
              (s) =>
                  "${s['source']}: ${s['collected']} collected, ${s['pending']} pending, ${s['filtered']} filtered · ${s['state']}",
            )
            .join('\n'),
      );
      refreshId = null;
    } catch (_) {
      message(
        'Collection status unavailable. Pull to refresh or use Refresh to retry the same request.',
      );
    } finally {
      if (mounted) setState(() => refreshing = false);
    }
  }

  void jumpToDay(String day) {
    final context = dayKeys[day]?.currentContext;
    if (context != null) {
      Scrollable.ensureVisible(
        context,
        duration: const Duration(milliseconds: 250),
      );
    }
  }

  Widget collectionView() {
    final groups = <String, List<Map<String, dynamic>>>{};
    for (final row in (tab == 0 ? items : saved)) {
      if (row['disliked'] == true) continue;
      final day = row['collection_day'] as String? ?? 'Earlier collection';
      groups.putIfAbsent(day, () => []).add(row);
    }
    final days = groups.keys.toList()
      ..sort(
        (a, b) => a == 'Earlier collection'
            ? 1
            : b == 'Earlier collection'
            ? -1
            : b.compareTo(a),
      );
    final ordered = [for (final day in days) ...groups[day]!];
    layoutIndexes = {
      for (var i = 0; i < ordered.length; i++) ordered[i]['id'] as String: i,
    };
    return LayoutBuilder(
      builder: (context, constraints) {
        if (lastWidth != 0 && lastWidth != constraints.maxWidth && tab == 0) {
          restoreAnchor(anchor);
        }
        lastWidth = constraints.maxWidth;
        final wide = constraints.maxWidth >= 1000;
        return Row(
          children: [
            if (wide && tab == 0 && appearance.timelineVisible)
              TimelineRail(
                days: days,
                selected: selectedDay,
                onSelect: jumpToDay,
              ),
            Expanded(
              child: Column(
                children: [
                  if ((!wide || !appearance.timelineVisible) &&
                      days.isNotEmpty &&
                      tab == 0)
                    DropdownButton<String>(
                      value: days.contains(selectedDay)
                          ? selectedDay
                          : days.first,
                      underline: const SizedBox.shrink(),
                      items: days
                          .map(
                            (d) => DropdownMenuItem(value: d, child: Text(d)),
                          )
                          .toList(),
                      onChanged: (day) {
                        if (day != null) jumpToDay(day);
                      },
                    ),
                  if (newItems > 0 && tab == 0)
                    TextButton(
                      onPressed: () {
                        scroll.jumpTo(0);
                        setState(() => newItems = 0);
                      },
                      child: Text('$newItems new items · Back to top'),
                    ),
                  Expanded(
                    child: RefreshIndicator(
                      onRefresh: tab == 0 ? fetchMore : () => switchTab(1),
                      child: SizedBox.expand(
                        key: viewport,
                        child: LayoutBuilder(
                          builder: (context, bounds) {
                            columns = math.max(
                              1,
                              ((bounds.maxWidth - 40 + 16) / 360).floor(),
                            );
                            return CustomScrollView(
                              physics: const AlwaysScrollableScrollPhysics(),
                              controller: tab == 0 ? scroll : savedScroll,
                              scrollCacheExtent: const ScrollCacheExtent.pixels(
                                250,
                              ),
                              slivers: [
                                SliverPadding(
                                  padding: const EdgeInsets.fromLTRB(
                                    20,
                                    24,
                                    20,
                                    0,
                                  ),
                                  sliver: SliverToBoxAdapter(
                                    child: Column(
                                      crossAxisAlignment:
                                          CrossAxisAlignment.start,
                                      children: [
                                        Text(
                                          tab == 0
                                              ? 'A little more perspective.'
                                              : 'Worth coming back to.',
                                          style: const TextStyle(
                                            fontSize: 30,
                                            fontWeight: FontWeight.w700,
                                            letterSpacing: -1,
                                          ),
                                        ),
                                        const SizedBox(height: 8),
                                        const Text(
                                          'Ideas, useful tools, and a moment outside.',
                                        ),
                                      ],
                                    ),
                                  ),
                                ),
                                for (final day in days) ...[
                                  SliverPadding(
                                    padding: const EdgeInsets.symmetric(
                                      horizontal: 20,
                                      vertical: 16,
                                    ),
                                    sliver: SliverToBoxAdapter(
                                      child: Text(
                                        day,
                                        key: tab == 0
                                            ? dayKeys.putIfAbsent(
                                                day,
                                                () => GlobalKey(),
                                              )
                                            : null,
                                        style: const TextStyle(
                                          fontSize: 18,
                                          fontWeight: FontWeight.w600,
                                        ),
                                      ),
                                    ),
                                  ),
                                  SliverPadding(
                                    padding: const EdgeInsets.symmetric(
                                      horizontal: 20,
                                    ),
                                    sliver: SliverMasonryGrid(
                                      key: ValueKey('$tab-$day'),
                                      gridDelegate:
                                          SliverSimpleGridDelegateWithFixedCrossAxisCount(
                                            crossAxisCount: columns,
                                          ),
                                      mainAxisSpacing: 16,
                                      crossAxisSpacing: 16,
                                      delegate: SliverChildBuilderDelegate(
                                        (context, i) => KeyedSubtree(
                                          key: ValueKey(groups[day]![i]['id']),
                                          child: contentCard(groups[day]![i]),
                                        ),
                                        childCount: groups[day]!.length,
                                        findChildIndexCallback: (key) {
                                          final i = groups[day]!.indexWhere(
                                            (r) =>
                                                r['id'] ==
                                                (key as ValueKey).value,
                                          );
                                          return i < 0 ? null : i;
                                        },
                                        addAutomaticKeepAlives: false,
                                      ),
                                    ),
                                  ),
                                ],
                                SliverPadding(
                                  padding: const EdgeInsets.all(24),
                                  sliver: SliverToBoxAdapter(
                                    child: tab == 0
                                        ? Column(
                                            children: [
                                              if (busy)
                                                const Center(
                                                  child:
                                                      CircularProgressIndicator(),
                                                ),
                                              if (!busy) ...[
                                                Text(
                                                  error ??
                                                      (exhausted
                                                          ? 'You’re caught up with the stored collection.'
                                                          : 'More collected items available.'),
                                                  textAlign: TextAlign.center,
                                                ),
                                                if (!exhausted || error != null)
                                                  TextButton(
                                                    onPressed: load,
                                                    child: Text(
                                                      error != null
                                                          ? 'Retry'
                                                          : 'Load older items',
                                                    ),
                                                  ),
                                              ],
                                            ],
                                          )
                                        : const SizedBox.shrink(),
                                  ),
                                ),
                              ],
                            );
                          },
                        ),
                      ),
                    ),
                  ),
                ],
              ),
            ),
          ],
        );
      },
    );
  }

  Widget centered(Widget child) => Align(
    alignment: Alignment.topCenter,
    child: ConstrainedBox(
      constraints: const BoxConstraints(maxWidth: 700),
      child: SizedBox(width: double.infinity, child: child),
    ),
  );

  Widget tag(String text) => Container(
    padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 7),
    decoration: BoxDecoration(
      border: Border.all(color: Theme.of(context).colorScheme.outlineVariant),
      borderRadius: BorderRadius.circular(30),
    ),
    child: Text(text, style: const TextStyle(fontSize: 12)),
  );

  Future<void> download(Map<String, dynamic> row) async {
    final id = row['id'] as String;
    if (downloads.containsKey(id)) return;
    setState(() => downloads[id] = null);
    try {
      final saved = await downloadOriginal(
        '${api.base}/items/${Uri.encodeComponent(id)}/original',
        (progress) {
          if (mounted) setState(() => downloads[id] = progress);
        },
      );
      if (mounted) {
        message(saved ? 'Original image saved.' : 'Download cancelled.');
      }
    } catch (_) {
      if (mounted) {
        message('Could not download the original. Please try again.');
      }
    } finally {
      if (mounted) setState(() => downloads.remove(id));
    }
  }

  Widget contentCard(Map<String, dynamic> row) {
    final colors = Theme.of(context).colorScheme;
    final image = row['kind'] == 'image';
    final repo = row['kind'] == 'repository';
    final dark = Theme.of(context).brightness == Brightness.dark;
    final accent = image
        ? (dark ? const Color(0xff98d5b5) : const Color(0xff3c745b))
        : repo
        ? (dark ? const Color(0xffffb68b) : const Color(0xffa15b30))
        : (dark ? const Color(0xffbfc1ff) : const Color(0xff6262a1));
    final key = tab == 0
        ? keys.putIfAbsent(row['id'], () => GlobalKey())
        : null;
    return Card(
      key: key,
      color: colors.surface,
      clipBehavior: Clip.antiAlias,
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.circular(18),
        side: BorderSide(color: colors.outlineVariant.withValues(alpha: .65)),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          if (image)
            AspectRatio(
              aspectRatio:
                  ((row['width'] as num?)?.toDouble() ?? 16) /
                  ((row['height'] as num?)?.toDouble() ?? 9),
              child: LazyPreview(
                url:
                    '${api.base}/items/${Uri.encodeComponent(row['id'])}/thumbnail',
                controller: tab == 0 ? scroll : savedScroll,
                viewport: viewport,
              ),
            ),
          Padding(
            padding: const EdgeInsets.fromLTRB(22, 20, 22, 8),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Row(
                  children: [
                    Icon(
                      image
                          ? Icons.landscape_outlined
                          : repo
                          ? Icons.code
                          : Icons.auto_stories_outlined,
                      size: 16,
                      color: accent,
                    ),
                    const SizedBox(width: 7),
                    Flexible(
                      child: Text(
                        image
                            ? 'OUTSIDE'
                            : repo
                            ? 'GITHUB'
                            : row['source_name'] ?? 'ARXIV',
                        maxLines: 1,
                        overflow: TextOverflow.ellipsis,
                        style: TextStyle(
                          color: accent,
                          fontSize: 11,
                          letterSpacing: 1.5,
                          fontWeight: FontWeight.w700,
                        ),
                      ),
                    ),
                    const Spacer(),
                    if (repo)
                      Text(
                        '★ ${row['stars'] ?? 0}',
                        style: TextStyle(
                          fontSize: 12,
                          color: colors.onSurfaceVariant,
                        ),
                      ),
                  ],
                ),
                const SizedBox(height: 13),
                GestureDetector(
                  onTap: () => open(row['url']),
                  child: Text(
                    row['title'],
                    maxLines: 3,
                    overflow: TextOverflow.ellipsis,
                    style: TextStyle(
                      fontSize: image ? 19 : 22,
                      height: 1.25,
                      fontWeight: FontWeight.w600,
                      letterSpacing: -.5,
                    ),
                  ),
                ),
                if ((row['text'] ?? '').isNotEmpty)
                  Padding(
                    padding: const EdgeInsets.only(top: 12),
                    child: Text(
                      row['text'],
                      maxLines: 4,
                      overflow: TextOverflow.ellipsis,
                      style: TextStyle(
                        color: colors.onSurfaceVariant,
                        height: 1.6,
                        fontSize: 14,
                      ),
                    ),
                  ),
                Padding(
                  padding: const EdgeInsets.only(top: 13),
                  child: Text(
                    [
                      if ((row['language'] ?? '').isNotEmpty) row['language'],
                      row['author'] ?? '',
                      if (row['published'] != null)
                        row['published'].toString().split('T').first,
                    ].where((e) => e.toString().isNotEmpty).join(' · '),
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                    style: TextStyle(
                      fontSize: 11,
                      color: colors.onSurfaceVariant,
                    ),
                  ),
                ),
                if (row['evaluation'] != null)
                  Padding(
                    padding: const EdgeInsets.only(top: 8),
                    child: Text(
                      'Relevance ${((row['evaluation']['relevance'] as num) * 100).round()}%',
                      style: TextStyle(fontSize: 11, color: colors.primary),
                    ),
                  ),
              ],
            ),
          ),
          Padding(
            padding: const EdgeInsets.fromLTRB(12, 0, 10, 8),
            child: Row(
              children: [
                TextButton.icon(
                  onPressed: () => open(row['url']),
                  icon: const Icon(Icons.north_east, size: 15),
                  label: const Text('Open source'),
                ),
                const Spacer(),
                if (image && row['original'] != null)
                  downloads.containsKey(row['id'])
                      ? SizedBox(
                          width: 28,
                          height: 28,
                          child: CircularProgressIndicator(
                            value: downloads[row['id']],
                            strokeWidth: 2,
                          ),
                        )
                      : IconButton(
                          tooltip: 'Download original',
                          onPressed: () => download(row),
                          icon: const Icon(Icons.download_outlined, size: 20),
                        ),
                IconButton(
                  tooltip: 'Less like this',
                  onPressed: () =>
                      feedback(row, 'disliked', !(row['disliked'] == true)),
                  icon: Icon(
                    row['disliked'] == true
                        ? Icons.visibility_off
                        : Icons.remove_circle_outline,
                    size: 20,
                  ),
                ),
                IconButton(
                  key: ValueKey('save-${row['id']}'),
                  tooltip: row['saved'] == true ? 'Unsave' : 'Save',
                  onPressed: () =>
                      feedback(row, 'saved', !(row['saved'] == true)),
                  icon: Icon(
                    row['saved'] == true
                        ? Icons.bookmark
                        : Icons.bookmark_border,
                    size: 21,
                  ),
                ),
              ],
            ),
          ),
        ],
      ),
    );
  }

  Widget settingsView() {
    final list = (status?['sources'] as List?) ?? [];
    return ListView(
      padding: const EdgeInsets.all(24),
      children: [
        centered(
          Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              const Text(
                'Make room for what matters.',
                style: TextStyle(
                  fontSize: 28,
                  fontWeight: FontWeight.w700,
                  letterSpacing: -.8,
                ),
              ),
              const SizedBox(height: 10),
              const Text(
                'Choose your appearance, sources, and interests. Source changes apply to the next scheduled or manual pull.',
              ),
              const SizedBox(height: 24),
              const AppearanceSettings(),
              Text(
                "Collection: ${status?['collection']?['timezone'] ?? '—'} · ${(status?['collection']?['times'] as List? ?? []).join(', ')}",
              ),
              const SizedBox(height: 16),
              ...list.map(
                (source) => Padding(
                  padding: const EdgeInsets.only(bottom: 16),
                  child: Card(
                    child: Padding(
                      padding: const EdgeInsets.all(18),
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Row(
                            children: [
                              Expanded(
                                child: Text(
                                  source['config']['name'] ??
                                      source['id'].toString().toUpperCase(),
                                  style: const TextStyle(
                                    fontWeight: FontWeight.w700,
                                    letterSpacing: 1,
                                  ),
                                ),
                              ),
                              Switch(
                                value: source['config']['enabled'],
                                onChanged: (value) => updateSource(source, {
                                  ...source['config'],
                                  'enabled': value,
                                }),
                              ),
                            ],
                          ),
                          if (source['config']['url'] != null)
                            Text(source['config']['url']),
                          Text(
                            source['id'] == 'wallpaper' &&
                                    source['config']['topics']
                                        .toString()
                                        .isEmpty
                                ? 'All categories · random images'
                                : source['config']['topics'],
                          ),
                          const SizedBox(height: 8),
                          Text(
                            '${source['count']} collected · scheduled or manual pulls',
                            style: const TextStyle(fontSize: 12),
                          ),
                          const SizedBox(height: 6),
                          Text(
                            source['error'] ??
                                (source['success'] == null
                                    ? 'Waiting for first collection'
                                    : 'Last collected: ${source['success'].toString().replaceFirst('T', ' ').split('.').first}'),
                            style: TextStyle(
                              fontSize: 12,
                              color: source['error'] == null
                                  ? null
                                  : Theme.of(context).colorScheme.error,
                            ),
                          ),
                          if (source['error'] != null)
                            Text(
                              'Next retry: ${(source['jobs'] as List).map((j) => j['due']).join(', ')}',
                              style: const TextStyle(fontSize: 11),
                            ),
                          TextButton(
                            onPressed: () => editSource(source),
                            child: Text(
                              source['config']['url'] != null
                                  ? 'Edit subscription'
                                  : 'Edit interests',
                            ),
                          ),
                          if (source['config']['url'] != null)
                            TextButton(
                              onPressed: () => removeSubscription(source),
                              child: const Text('Remove subscription'),
                            ),
                        ],
                      ),
                    ),
                  ),
                ),
              ),
              OutlinedButton.icon(
                onPressed: () => editSubscription(),
                icon: const Icon(Icons.rss_feed),
                label: const Text('Add RSS / Atom feed'),
              ),
              const SizedBox(height: 12),
              const Text(
                'MODEL',
                style: TextStyle(fontWeight: FontWeight.w700, letterSpacing: 1),
              ),
              const SizedBox(height: 8),
              Text(
                status?['ai'] == null || status?['ai'] == 'off'
                    ? 'AI is off. Discovery uses your source preferences.'
                    : '${status?['ai']} · ${status?['pending_evaluations']} pending',
              ),
              const SizedBox(height: 28),
              ListTile(
                contentPadding: EdgeInsets.zero,
                title: const Text('Backend connection'),
                subtitle: Text(api.base),
                trailing: const Icon(Icons.edit_outlined),
                onTap: editConnection,
              ),
            ],
          ),
        ),
      ],
    );
  }

  Future<void> updateSource(dynamic source, Map<String, dynamic> config) async {
    try {
      await api.request(
        source['config']['url'] != null
            ? '/subscriptions/${source['id']}'
            : '/sources/${source['id']}',
        method: 'PUT',
        body: config,
      );
      await loadStatus();
    } catch (_) {
      message('Could not update this source.');
    }
  }

  Future<void> editSource(dynamic source) async {
    if (source['config']['url'] != null) {
      await editSubscription(source);
      return;
    }
    try {
      final options = await api.request('/sources/${source['id']}/options');
      if (!mounted) return;
      final config = await showDialog<Map<String, dynamic>>(
        context: context,
        builder: (_) => SourcePreferences(
          source: source['id'],
          config: Map<String, dynamic>.from(source['config']),
          options: options,
        ),
      );
      if (config != null) await updateSource(source, config);
    } catch (_) {
      message(
        'Could not load source choices. Check the connection and try again.',
      );
    }
  }

  Future<void> editSubscription([dynamic source]) async {
    final config = await showDialog<Map<String, dynamic>>(
      context: context,
      builder: (_) => RssPreferences(
        config: source == null
            ? const {}
            : Map<String, dynamic>.from(source['config']),
      ),
    );
    if (config == null) return;
    if (source != null) {
      await updateSource(source, config);
      return;
    }
    try {
      await api.request('/subscriptions', method: 'POST', body: config);
      await loadStatus();
    } catch (_) {
      message(
        'Could not add feed. Check the URL and whether it is already subscribed.',
      );
    }
  }

  Future<void> removeSubscription(dynamic source) async {
    try {
      await api.request('/subscriptions/${source['id']}', method: 'DELETE');
      await loadStatus();
      message('Subscription removed. Saved articles remain available.');
    } catch (_) {
      message('Could not remove subscription.');
    }
  }

  Future<void> editConnection() async {
    final controller = TextEditingController(text: api.base);
    final accepted = await showDialog<bool>(
      context: context,
      builder: (context) => AlertDialog(
        title: const Text('Backend address'),
        content: TextField(
          controller: controller,
          decoration: const InputDecoration(hintText: 'http://127.0.0.1:8787'),
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(context, false),
            child: const Text('Cancel'),
          ),
          FilledButton(
            onPressed: () => Navigator.pop(context, true),
            child: const Text('Connect'),
          ),
        ],
      ),
    );
    if (accepted == true) {
      final uri = Uri.tryParse(controller.text.trim());
      if (uri != null &&
          ['http', 'https'].contains(uri.scheme) &&
          uri.host.isNotEmpty) {
        api.base = controller.text.trim().replaceFirst(RegExp(r'/+$'), '');
        await loadStatus();
        await load(refresh: true);
      } else {
        message('Enter an HTTP or HTTPS address.');
      }
    }
    controller.dispose();
  }
}
