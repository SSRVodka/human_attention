import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'dart:math' as math;

import 'package:material_ui/material_ui.dart';
import 'package:url_launcher/url_launcher.dart';

void main() {
  WidgetsFlutterBinding.ensureInitialized();
  PaintingBinding.instance.imageCache.maximumSizeBytes = 64 * 1024 * 1024;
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
        seedColor: const Color(0xffbc5032),
        brightness: brightness,
      ),
      scaffoldBackgroundColor: brightness == Brightness.light
          ? const Color(0xfff7f5f0)
          : const Color(0xff181a18),
      useMaterial3: true,
      cardTheme: const CardThemeData(elevation: 0, margin: EdgeInsets.zero),
    );
    return MaterialApp(
      title: 'Human Attention',
      debugShowCheckedModeBanner: false,
      theme: theme(Brightness.light),
      darkTheme: theme(Brightness.dark),
      home: const FeedScreen(),
    );
  }
}

class FeedScreen extends StatefulWidget {
  const FeedScreen({super.key});
  @override
  State<FeedScreen> createState() => _FeedScreenState();
}

class _FeedScreenState extends State<FeedScreen> with WidgetsBindingObserver {
  final api = Api();
  final scroll = ScrollController();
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
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    active = state == AppLifecycleState.resumed;
    if (!active) visibleSince.clear();
  }

  @override
  void dispose() {
    timer.cancel();
    WidgetsBinding.instance.removeObserver(this);
    scroll.dispose();
    api.client.close();
    super.dispose();
  }

  void trackViews() {
    if (!active || tab != 0) return;
    final box = viewport.currentContext?.findRenderObject() as RenderBox?;
    if (box == null || !box.hasSize) return;
    final start = box.localToGlobal(Offset.zero).dy;
    final end = start + box.size.height;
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
        items.addAll(batch);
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
                    label: Text('Sources'),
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
                        IconButton(
                          tooltip: 'Refresh',
                          onPressed: () {
                            if (tab == 0) {
                              load(refresh: true);
                              loadStatus();
                            } else {
                              switchTab(tab);
                            }
                          },
                          icon: const Icon(Icons.refresh, size: 21),
                        ),
                      ],
                    ),
                  ),
                  Expanded(
                    key: viewport,
                    child: tab == 2
                        ? settingsView()
                        : RefreshIndicator(
                            onRefresh: () =>
                                tab == 0 ? load(refresh: true) : switchTab(1),
                            child: ListView.builder(
                              controller: tab == 0 ? scroll : null,
                              padding: const EdgeInsets.fromLTRB(20, 0, 20, 24),
                              itemCount:
                                  (tab == 0 ? items.length : saved.length) + 2,
                              itemBuilder: (context, index) {
                                final list = tab == 0 ? items : saved;
                                if (index == 0) {
                                  return centered(
                                    Padding(
                                      padding: const EdgeInsets.symmetric(
                                        vertical: 30,
                                      ),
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
                                              letterSpacing: -1.1,
                                            ),
                                          ),
                                          const SizedBox(height: 10),
                                          Text(
                                            tab == 0
                                                ? 'Ideas, useful tools, and a moment outside.'
                                                : 'Your saved discoveries, all in one place.',
                                            style: TextStyle(
                                              color: colors.onSurfaceVariant,
                                              height: 1.5,
                                            ),
                                          ),
                                          if (tab == 0)
                                            Padding(
                                              padding: const EdgeInsets.only(
                                                top: 20,
                                              ),
                                              child: Wrap(
                                                spacing: 8,
                                                runSpacing: 8,
                                                children: [
                                                  tag('AI & research'),
                                                  tag('Developer tools'),
                                                  tag('Landscape'),
                                                ],
                                              ),
                                            ),
                                        ],
                                      ),
                                    ),
                                  );
                                }
                                if (index == list.length + 1) {
                                  return centered(
                                    Padding(
                                      padding: const EdgeInsets.all(24),
                                      child: Column(
                                        children: [
                                          if (tab == 0 && busy)
                                            const CircularProgressIndicator(
                                              strokeWidth: 2,
                                            ),
                                          if (tab == 0 && !busy) ...[
                                            Text(
                                              error ??
                                                  (exhausted
                                                      ? 'You’re caught up with the current collection.'
                                                      : 'More to discover'),
                                              textAlign: TextAlign.center,
                                            ),
                                            const SizedBox(height: 10),
                                            OutlinedButton.icon(
                                              onPressed: () => load(),
                                              icon: const Icon(
                                                Icons.arrow_downward,
                                                size: 16,
                                              ),
                                              label: Text(
                                                error != null
                                                    ? 'Retry'
                                                    : 'Find more',
                                              ),
                                            ),
                                          ],
                                          if (tab == 1 && saved.isEmpty)
                                            const Text(
                                              'Save something that catches your eye.',
                                            ),
                                        ],
                                      ),
                                    ),
                                  );
                                }
                                final row = list[index - 1];
                                return centered(
                                  Padding(
                                    padding: const EdgeInsets.only(bottom: 16),
                                    child: contentCard(row),
                                  ),
                                );
                              },
                            ),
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
                NavigationDestination(icon: Icon(Icons.tune), label: 'Sources'),
              ],
            ),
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

  Widget contentCard(Map<String, dynamic> row) {
    final colors = Theme.of(context).colorScheme;
    final image = row['kind'] == 'image';
    final repo = row['kind'] == 'repository';
    final accent = image
        ? const Color(0xff3c745b)
        : repo
        ? const Color(0xffa15b30)
        : const Color(0xff6262a1);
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
              child: GestureDetector(
                onTap: () => open(row['original']),
                child: Image.network(
                  row['image'],
                  fit: BoxFit.cover,
                  cacheWidth: 1000,
                  loadingBuilder: (context, child, progress) => progress == null
                      ? child
                      : Container(
                          color: colors.surfaceContainerHighest,
                          child: const Center(
                            child: CircularProgressIndicator(strokeWidth: 2),
                          ),
                        ),
                  errorBuilder: (_, error, stack) => Container(
                    color: colors.surfaceContainerHighest,
                    child: const Center(
                      child: Column(
                        mainAxisSize: MainAxisSize.min,
                        children: [
                          Icon(Icons.broken_image_outlined, size: 36),
                          SizedBox(height: 10),
                          Text('Preview unavailable'),
                          SizedBox(height: 4),
                          Text(
                            'You can still open the source.',
                            style: TextStyle(fontSize: 12),
                          ),
                        ],
                      ),
                    ),
                  ),
                ),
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
                    Text(
                      image
                          ? 'OUTSIDE'
                          : repo
                          ? 'GITHUB'
                          : 'ARXIV',
                      style: TextStyle(
                        color: accent,
                        fontSize: 11,
                        letterSpacing: 1.5,
                        fontWeight: FontWeight.w700,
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
                'Choose your sources and interests. Changes apply when you refresh the feed.',
              ),
              const SizedBox(height: 24),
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
                          Text(source['config']['topics']),
                          const SizedBox(height: 8),
                          Text(
                            '${source['count']} collected · every ${(source['config']['interval'] / 60).round()} minutes',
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
                            child: const Text('Edit interests & interval'),
                          ),
                        ],
                      ),
                    ),
                  ),
                ),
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
        '/sources/${source['id']}',
        method: 'PUT',
        body: config,
      );
      await loadStatus();
    } catch (_) {
      message('Could not update this source.');
    }
  }

  Future<void> editSource(dynamic source) async {
    final topics = TextEditingController(text: source['config']['topics']);
    final minutes = TextEditingController(
      text: (source['config']['interval'] ~/ 60).toString(),
    );
    final accepted = await showDialog<bool>(
      context: context,
      builder: (context) => AlertDialog(
        title: Text('Edit ${source['id']}'),
        content: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            TextField(
              controller: topics,
              decoration: const InputDecoration(
                labelText: 'Topics, separated by commas',
              ),
            ),
            TextField(
              controller: minutes,
              keyboardType: TextInputType.number,
              decoration: const InputDecoration(
                labelText: 'Refresh interval (minutes)',
              ),
            ),
          ],
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(context, false),
            child: const Text('Cancel'),
          ),
          FilledButton(
            onPressed: () => Navigator.pop(context, true),
            child: const Text('Save'),
          ),
        ],
      ),
    );
    if (accepted == true) {
      final interval = int.tryParse(minutes.text);
      if (topics.text.trim().isEmpty ||
          interval == null ||
          interval < 1 ||
          interval > 1440) {
        message('Enter topics and an interval from 1 to 1440 minutes.');
      } else {
        await updateSource(source, {
          ...source['config'],
          'topics': topics.text.trim(),
          'interval': interval * 60,
        });
      }
    }
    topics.dispose();
    minutes.dispose();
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
