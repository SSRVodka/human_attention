import 'dart:async';
import 'dart:math' as math;

import 'package:material_ui/material_ui.dart';
import 'package:url_launcher/url_launcher.dart';
import 'package:flutter_staggered_grid_view/flutter_staggered_grid_view.dart';

import '../../data/api.dart';
import '../../data/models.dart';
import '../../data/repository.dart';
import '../settings/appearance.dart';
import '../settings/keyboard_shortcuts.dart';
import '../chat/chat_controller.dart';
import '../chat/chat_panel.dart';
import '../settings/settings_controller.dart';
import '../settings/settings_screen.dart';
import '../media/media.dart';
import 'feed_controller.dart';
import 'content_card.dart';
import 'timeline_rail.dart';
import 'saved_list.dart';
import 'status_badge.dart';
import 'filter_panel.dart';
import 'search_panel.dart';

class FeedScreen extends StatefulWidget {
  const FeedScreen({super.key, this.api});
  final Api? api;
  @override
  State<FeedScreen> createState() => _FeedScreenState();
}

class _FeedScreenState extends State<FeedScreen> with WidgetsBindingObserver {
  late final repository = Repository(widget.api ?? Api());
  late final controller = FeedController(repository);
  late final settings = SettingsController(repository);
  late final chat = ChatController(repository.api);
  final shortcuts = DesktopBindings();
  final scroll = ScrollController(), savedScroll = ScrollController();
  final downloads = <String, double?>{};
  final viewport = GlobalKey();
  final mountedCards = <String, ({BuildContext context, String day})>{};
  final visibleSince = <String, DateTime>{};
  final viewed = <String>{};
  final dayKeys = <String, GlobalKey>{};
  List<FeedItem> get items => controller.visibleItems;
  List<FeedItem> get saved => controller.visibleSaved;
  ServerStatus? get status => settings.status;
  bool get busy => controller.busy;
  bool get exhausted => controller.exhausted;
  bool get refreshing => controller.refreshing;
  String? get error => controller.error;
  bool active = true;
  int tab = 0, newItems = 0;
  Timer? viewTimer;
  bool viewCheckQueued = false;
  Timer? updatesTimer;
  int dayNavigation = 0;
  bool navigatingDay = false;
  String selectedDay = 'Earlier collection';

  (String, double)? anchor;
  double lastWidth = 0;
  int columns = 1;
  Map<String, int> layoutIndexes = {};

  @override
  void initState() {
    super.initState();
    controller.addListener(changed);
    settings.addListener(changed);
    shortcuts.addListener(changed);
    shortcuts.restore();
    (String, double)? insertionAnchor;
    int beforeCount = 0;
    controller.beforePrepend = () {
      insertionAnchor = scroll.hasClients && scroll.offset > 20 ? anchor : null;
      beforeCount = items.length;
    };
    controller.afterPrepend = () {
      if (insertionAnchor != null) newItems += items.length - beforeCount;
      restoreAnchor(insertionAnchor);
    };
    WidgetsBinding.instance.addObserver(this);
    scroll.addListener(() {
      scheduleViews();
      if (!navigatingDay &&
          scroll.position.extentAfter < 1200 &&
          !busy &&
          !exhausted &&
          error == null &&
          tab == 0) {
        load();
      }
    });
    scheduleViews();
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
    if (!active) {
      visibleSince.clear();
      viewTimer?.cancel();
    } else {
      scheduleViews();
    }
  }

  @override
  void dispose() {
    viewTimer?.cancel();
    updatesTimer?.cancel();
    WidgetsBinding.instance.removeObserver(this);
    scroll.dispose();
    savedScroll.dispose();
    controller.dispose();
    settings.dispose();
    chat.dispose();
    shortcuts.dispose();
    repository.dispose();
    super.dispose();
  }

  void scheduleViews() {
    if (!mounted || viewCheckQueued) return;
    viewCheckQueued = true;
    WidgetsBinding.instance.addPostFrameCallback((_) {
      viewCheckQueued = false;
      if (mounted) trackViews();
    });
    WidgetsBinding.instance.ensureVisualUpdate();
  }

  @override
  void didChangeMetrics() => scheduleViews();

  void trackViews() {
    viewTimer?.cancel();
    if (!active || tab != 0 || navigatingDay) return;
    final box = viewport.currentContext?.findRenderObject() as RenderBox?;
    if (box == null || !box.hasSize) return;
    final start = box.localToGlobal(Offset.zero).dy;
    final end = start + box.size.height;
    (String, double)? nextAnchor;
    String? anchorDay;
    final now = DateTime.now();
    Duration? nextCheck;
    for (final entry in mountedCards.entries) {
      final card = entry.value.context.findRenderObject() as RenderBox?;
      if (card == null || !card.attached || !card.hasSize) {
        visibleSince.remove(entry.key);
        continue;
      }
      final top = card.localToGlobal(Offset.zero).dy;
      if (top + card.size.height > start &&
          top < end &&
          (nextAnchor == null || top < nextAnchor.$2)) {
        nextAnchor = (entry.key, top);
        anchorDay = entry.value.day;
      }
      if (viewed.contains(entry.key)) continue;
      final overlap = math.max(
        0,
        math.min(end, top + card.size.height) - math.max(start, top),
      );
      if (overlap >= card.size.height / 2) {
        visibleSince.putIfAbsent(entry.key, () => now);
        final remaining =
            const Duration(seconds: 1) -
            now.difference(visibleSince[entry.key]!);
        if (remaining <= Duration.zero) {
          viewed.add(entry.key);
          visibleSince.remove(entry.key);
          controller.viewed(entry.key).catchError((Object e) {
            viewed.remove(entry.key);
          });
        } else if (nextCheck == null || remaining < nextCheck) {
          nextCheck = remaining;
        }
      } else {
        visibleSince.remove(entry.key);
      }
    }
    visibleSince.removeWhere((id, _) => !mountedCards.containsKey(id));
    anchor = nextAnchor;
    if (anchorDay != null && anchorDay != selectedDay) {
      setState(() => selectedDay = anchorDay!);
    }
    if (nextCheck != null) viewTimer = Timer(nextCheck, scheduleViews);
  }

  void changed() {
    if (mounted) setState(() {});
  }

  Future<void> load({bool refresh = false}) async {
    if (refresh) {
      dayNavigation++;
      navigatingDay = false;
      anchor = null;
      dayKeys.clear();
      visibleSince.clear();
      viewed.clear();
      if (scroll.hasClients) scroll.jumpTo(0);
    }
    await controller.load(refresh: refresh);
  }

  Future<void> loadStatus() async {
    try {
      await settings.load();
    } catch (_) {}
  }

  Future<void> switchTab(int next) async {
    dayNavigation++;
    navigatingDay = false;
    setState(() {
      tab = next;
      visibleSince.clear();
    });
    if (next == 1) {
      try {
        await controller.loadSaved();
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

  Future<void> feedback(FeedItem item, String field, bool value) async {
    try {
      await controller.feedback(item, field, value);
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

  Future<void> openSearch() async {
    if (tab == 2 || ModalRoute.of(context)?.isCurrent != true) return;
    await showSearchPanel(
      context,
      repository,
      controller.filters,
      tab == 1,
      open,
      debounce: status?.searchDebounce ?? defaultSearchDebounce,
    );
  }

  bool get generalEnabled =>
      status?.ai.split(',').any((mode) => mode.trim().startsWith('general:')) ??
      false;

  Future<void> openChat() async {
    if (!generalEnabled || ModalRoute.of(context)?.isCurrent != true) return;
    await showDialog<void>(
      context: context,
      builder: (_) => ChatPanel(
        controller: chat,
        repository: repository,
        initialFilters: controller.filters,
        debounce: status?.searchDebounce ?? defaultSearchDebounce,
        shortcuts: shortcuts,
        onOpen: open,
      ),
    );
    await chat.close();
  }

  @override
  Widget build(BuildContext context) {
    scheduleViews();
    final colors = Theme.of(context).colorScheme;
    final wide = MediaQuery.sizeOf(context).width > 800;
    final desktop = const {
      TargetPlatform.linux,
      TargetPlatform.windows,
      TargetPlatform.macOS,
    }.contains(Theme.of(context).platform);
    final scaffold = Scaffold(
      floatingActionButton: generalEnabled
          ? GestureDetector(
              onVerticalDragEnd: (details) {
                if ((details.primaryVelocity ?? 0) < -100) openChat();
              },
              child: FloatingActionButton.small(
                tooltip: 'AI conversation',
                onPressed: openChat,
                child: const Icon(Icons.chat_bubble_outline),
              ),
            )
          : null,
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
                    padding: MediaQuery.sizeOf(context).width < 360
                        ? const EdgeInsets.fromLTRB(12, 18, 12, 14)
                        : const EdgeInsets.fromLTRB(24, 18, 16, 14),
                    decoration: BoxDecoration(
                      border: Border(
                        bottom: BorderSide(color: colors.outlineVariant),
                      ),
                    ),
                    child: Row(
                      children: [
                        Expanded(
                          child: LayoutBuilder(
                            builder: (context, constraints) {
                              if (constraints.maxWidth < 24) {
                                return const SizedBox.shrink();
                              }
                              Widget? label;
                              final style = DefaultTextStyle.of(context).style
                                  .merge(
                                    const TextStyle(
                                      fontSize: 19,
                                      fontWeight: FontWeight.w700,
                                      letterSpacing: -.6,
                                    ),
                                  );
                              for (final title in [
                                'human attention',
                                'attention',
                              ]) {
                                final painter = TextPainter(
                                  text: TextSpan(text: title, style: style),
                                  textDirection: Directionality.of(context),
                                  textScaler: MediaQuery.textScalerOf(context),
                                  locale: Localizations.localeOf(context),
                                  maxLines: 1,
                                )..layout();
                                // Reserve the icon, title spacing, and a gap before the badge.
                                final fits =
                                    painter.width <=
                                    constraints.maxWidth - 24 - 10 - 12;
                                painter.dispose();
                                if (fits) {
                                  label = Text(
                                    title,
                                    maxLines: 1,
                                    style: style,
                                  );
                                  break;
                                }
                              }
                              return Row(
                                children: [
                                  Icon(
                                    Icons.blur_on,
                                    key: const ValueKey('header-brand'),
                                    color: colors.primary,
                                    semanticLabel: 'Human Attention',
                                  ),
                                  if (label != null) ...[
                                    const SizedBox(width: 10),
                                    label,
                                  ],
                                ],
                              );
                            },
                          ),
                        ),
                        ConstrainedBox(
                          constraints: BoxConstraints(
                            maxWidth: MediaQuery.sizeOf(context).width < 400
                                ? 80
                                : 120,
                          ),
                          child: StatusBadge(
                            ai: status?.ai,
                            phase: controller.phase,
                          ),
                        ),
                        if (tab == 0)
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
                        if (tab != 2) ...[
                          IconButton(
                            tooltip: 'Search',
                            icon: const Icon(Icons.search),
                            onPressed: openSearch,
                          ),
                          IconButton(
                            tooltip: 'Filters',
                            icon: Icon(
                              controller.filters.active
                                  ? Icons.filter_alt
                                  : Icons.filter_alt_outlined,
                            ),
                            onPressed: () async {
                              final filters = await showFilters(
                                context,
                                controller.filters,
                              );
                              if (filters == null || !mounted) return;
                              dayNavigation++;
                              navigatingDay = false;
                              anchor = null;
                              if (scroll.hasClients) scroll.jumpTo(0);
                              await controller.applyFilters(filters);
                            },
                          ),
                        ],
                        IconButton(
                          tooltip: 'Refresh',
                          onPressed: refreshing || controller.phase != 'idle'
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
                  Expanded(
                    child: tab == 2
                        ? SettingsScreen(
                            shortcuts: shortcuts,
                            controller: settings,
                            onRefresh: (source) async {
                              final result = await controller.refresh(
                                source: source,
                              );
                              if (result != null) message(result);
                            },
                            onConnectionChanged: () async {
                              await loadStatus();
                              await load(refresh: true);
                            },
                          )
                        : Column(
                            key: ValueKey(tab),
                            children: [
                              if (tab == 1)
                                Padding(
                                  padding: EdgeInsets.fromLTRB(
                                    wide ? 48 : 24,
                                    24,
                                    wide ? 48 : 24,
                                    0,
                                  ),
                                  child: SizedBox(
                                    width: double.infinity,
                                    child: SavedHeading(empty: saved.isEmpty),
                                  ),
                                ),
                              if (tab == 1)
                                Padding(
                                  padding: const EdgeInsets.only(top: 12),
                                  child: SegmentedButton<bool>(
                                    segments: const [
                                      ButtonSegment(
                                        value: true,
                                        icon: Icon(Icons.view_list_outlined),
                                        label: Text('List'),
                                      ),
                                      ButtonSegment(
                                        value: false,
                                        icon: Icon(Icons.grid_view_outlined),
                                        label: Text('Cards'),
                                      ),
                                    ],
                                    selected: {appearance.savedList},
                                    onSelectionChanged: (value) {
                                      if (savedScroll.hasClients) {
                                        savedScroll.jumpTo(0);
                                      }
                                      setState(() {
                                        appearance.updateSavedList(
                                          value.single,
                                        );
                                      });
                                    },
                                  ),
                                ),
                              Expanded(
                                child: tab == 1 && appearance.savedList
                                    ? SavedList(
                                        items: saved,
                                        scroll: savedScroll,
                                        onRefresh: () => controller.loadSaved(),
                                        onOpen: (item) => open(item.url),
                                        onUnsave: (item) =>
                                            feedback(item, 'saved', false),
                                      )
                                    : collectionView(),
                              ),
                            ],
                          ),
                  ),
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
    return CallbackShortcuts(
      bindings: {
        if (desktop && tab != 2 && shortcuts.values['search'] != null)
          shortcuts.values['search']!.activator: openSearch,
        if (desktop && generalEnabled && shortcuts.values['chat'] != null)
          shortcuts.values['chat']!.activator: openChat,
      },
      child: Focus(autofocus: desktop, child: scaffold),
    );
  }

  void restoreAnchor((String, double)? savedAnchor, [int attempt = 0]) {
    if (savedAnchor == null) return;
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (!mounted || !scroll.hasClients) return;
      final box =
          mountedCards[savedAnchor.$1]?.context.findRenderObject()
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
        String? nearest;
        var distance = double.infinity;
        for (final id in mountedCards.keys) {
          final index = layoutIndexes[id];
          if (index == null) continue;
          final next = (index - target).abs();
          if (next < distance) {
            distance = next.toDouble();
            nearest = id;
          }
        }
        if (nearest == null) return;
        final candidate =
            mountedCards[nearest]!.context.findRenderObject() as RenderBox;
        if (!candidate.hasSize) return;
        delta =
            candidate.localToGlobal(Offset.zero).dy -
            savedAnchor.$2 +
            (target - layoutIndexes[nearest]!) *
                (candidate.size.height + 16) /
                columns;
      } else {
        final viewportBox =
            viewport.currentContext?.findRenderObject() as RenderBox?;
        final viewportTop = viewportBox?.localToGlobal(Offset.zero).dy ?? 0;
        // A wider card can become shorter; keep part of the anchor visible.
        final desired = math.max(
          savedAnchor.$2,
          viewportTop - box!.size.height + 32,
        );
        delta = top - desired;
      }
      scroll.jumpTo(
        (scroll.offset + delta).clamp(0.0, scroll.position.maxScrollExtent),
      );
      if (attempt < 12 && (top == null || delta.abs() > .5)) {
        restoreAnchor(savedAnchor, attempt + 1);
      }
    });
  }

  Future<void> checkUpdates() async {
    if (active) await controller.checkUpdates();
  }

  Future<void> fetchMore() async {
    final result = await controller.refresh();
    if (result != null && result.isNotEmpty) message(result);
    await loadStatus();
  }

  Future<void> jumpToDay(String day) async {
    final request = ++dayNavigation;
    navigatingDay = true;
    anchor = null;
    setState(() => selectedDay = day);
    bool current() => mounted && request == dayNavigation && tab == 0;
    try {
      while (current() &&
          !items.any((r) => (r.collectionDay ?? 'Earlier collection') == day) &&
          !exhausted) {
        await controller.load();
        if (error != null) {
          if (current()) message('Could not load this date. Try again.');
          return;
        }
      }
      // Masonry slivers refine their height estimates as the destination mounts.
      // Correct against the actual day heading without replacing the feed.
      for (var attempt = 0; current() && attempt < 6; attempt++) {
        await WidgetsBinding.instance.endOfFrame;
        if (!current()) return;
        final target = dayKeys[day]?.currentContext;
        if (target == null || !target.mounted) return;
        await Scrollable.ensureVisible(target);
        if (!current()) return;
        if (scroll.position.extentAfter < 1 && !exhausted) {
          await controller.load();
          if (error != null) return;
        }
      }
    } finally {
      if (current()) {
        navigatingDay = false;
        anchor = null;
        setState(() => selectedDay = day);
      }
    }
  }

  Widget collectionView() {
    final groups = <String, List<FeedItem>>{};
    for (final row in (tab == 0 ? items : saved)) {
      if (row.disliked == true) continue;
      final day = row.collectionDay ?? 'Earlier collection';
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
    final timelineDays = controller.days.isEmpty
        ? days
        : controller.days
              .map((day) => day == 'earlier' ? 'Earlier collection' : day)
              .toList();
    layoutIndexes = {for (var i = 0; i < ordered.length; i++) ordered[i].id: i};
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
                days: timelineDays,
                selected: selectedDay,
                onSelect: jumpToDay,
              ),
            Expanded(
              child: Column(
                children: [
                  if (tab == 0 && controller.timelineError != null)
                    TextButton(
                      onPressed: controller.loadTimeline,
                      child: Text(controller.timelineError!),
                    ),
                  if (!wide &&
                      appearance.timelineVisible &&
                      timelineDays.isNotEmpty &&
                      tab == 0)
                    TimelineStrip(
                      days: timelineDays,
                      selected: selectedDay,
                      onSelect: jumpToDay,
                    ),
                  if (newItems > 0 && tab == 0)
                    TextButton(
                      onPressed: () {
                        scroll.jumpTo(0);
                        setState(() => newItems = 0);
                      },
                      child: Text('$newItems new items. Back to top'),
                    ),
                  Expanded(
                    child: RefreshIndicator(
                      onRefresh: tab == 0 ? fetchMore : () => switchTab(1),
                      child: SizedBox.expand(
                        key: viewport,
                        child: LayoutBuilder(
                          builder: (context, bounds) {
                            final side =
                                tab == 1 &&
                                    MediaQuery.sizeOf(context).width > 800
                                ? 48.0
                                : 20.0;
                            columns = math.max(
                              1,
                              ((bounds.maxWidth - side * 2 + 16) / 360).floor(),
                            );
                            return CustomScrollView(
                              key: PageStorageKey(
                                tab == 0 ? 'discover-feed' : 'saved-cards',
                              ),
                              physics: const AlwaysScrollableScrollPhysics(),
                              controller: tab == 0 ? scroll : savedScroll,
                              scrollCacheExtent: const ScrollCacheExtent.pixels(
                                250,
                              ),
                              slivers: [
                                if (tab == 0)
                                  SliverPadding(
                                    padding: EdgeInsets.fromLTRB(
                                      side,
                                      24,
                                      side,
                                      0,
                                    ),
                                    sliver: SliverToBoxAdapter(
                                      child: Column(
                                        crossAxisAlignment:
                                            CrossAxisAlignment.start,
                                        children: [
                                          Text(
                                            'Discover',
                                            style: const TextStyle(
                                              fontSize: 30,
                                              fontWeight: FontWeight.w700,
                                              letterSpacing: -1,
                                            ),
                                          ),
                                          const SizedBox(height: 8),
                                          Text('Updates from your sources.'),
                                        ],
                                      ),
                                    ),
                                  ),
                                for (final day in days) ...[
                                  SliverPadding(
                                    padding: EdgeInsets.symmetric(
                                      horizontal: side,
                                      vertical: 16,
                                    ),
                                    sliver: SliverToBoxAdapter(
                                      child: Text(
                                        day == 'Earlier collection'
                                            ? day
                                            : 'Collected $day',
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
                                    padding: EdgeInsets.symmetric(
                                      horizontal: side,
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
                                          key: ValueKey(groups[day]![i].id),
                                          child: contentCard(groups[day]![i]),
                                        ),
                                        childCount: groups[day]!.length,
                                        findChildIndexCallback: (key) {
                                          final i = groups[day]!.indexWhere(
                                            (r) =>
                                                r.id == (key as ValueKey).value,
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

  Future<void> download(FeedItem row) async {
    final id = row.id;
    if (downloads.containsKey(id)) return;
    setState(() => downloads[id] = null);
    try {
      final saved = await downloadOriginal(
        '${repository.base}/items/${Uri.encodeComponent(id)}/original',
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

  Widget contentCard(FeedItem row) => _MountedCard(
    id: row.id,
    day: row.collectionDay ?? 'Earlier collection',
    registry: tab == 0 ? mountedCards : null,
    child: NotificationListener<SizeChangedLayoutNotification>(
      onNotification: (_) {
        scheduleViews();
        return false;
      },
      child: SizeChangedLayoutNotifier(
        child: ContentCard(
          row: row,
          thumbnail: repository.thumbnail(row.id),
          scroll: tab == 0 ? scroll : savedScroll,
          viewport: viewport,
          downloading: downloads.containsKey(row.id),
          progress: downloads[row.id],
          onOpen: () => open(row.url),
          onDownload: () => download(row),
          onFeedback: (field, value) => feedback(row, field, value),
          onAnalyze: () async {
            try {
              await controller.analyze(row);
            } catch (_) {
              message('Could not request a summary.');
            }
          },
          onRating: (score) async {
            try {
              await controller.rate(row, score);
            } catch (_) {
              message('Could not save rating.');
            }
          },
        ),
      ),
    ),
  );
}

// Registers only live card elements; independent of the sliver implementation.
class _MountedCard extends StatefulWidget {
  const _MountedCard({
    required this.id,
    required this.day,
    required this.registry,
    required this.child,
  });
  final String id, day;
  final Map<String, ({BuildContext context, String day})>? registry;
  final Widget child;
  @override
  State<_MountedCard> createState() => _MountedCardState();
}

class _MountedCardState extends State<_MountedCard> {
  void register() {
    widget.registry?[widget.id] = (context: context, day: widget.day);
  }

  @override
  void initState() {
    super.initState();
    register();
  }

  @override
  void activate() {
    super.activate();
    register();
  }

  @override
  void didUpdateWidget(_MountedCard oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.id != widget.id || oldWidget.registry != widget.registry) {
      oldWidget.registry?.remove(oldWidget.id);
    }
    register();
  }

  @override
  void deactivate() {
    if (widget.registry?[widget.id]?.context == context) {
      widget.registry?.remove(widget.id);
    }
    super.deactivate();
  }

  @override
  Widget build(BuildContext context) => widget.child;
}
