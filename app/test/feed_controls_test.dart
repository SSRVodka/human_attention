import 'dart:async';

import 'package:flutter_test/flutter_test.dart';
import 'package:flutter/rendering.dart' show RenderParagraph;
import 'package:material_ui/material_ui.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:human_attention/data/api.dart';
import 'package:human_attention/app.dart';
import 'package:human_attention/features/feed/feed_screen.dart';
import 'package:human_attention/features/feed/saved_list.dart';
import 'package:human_attention/features/feed/status_badge.dart';
import 'package:human_attention/features/media/media.dart';
import 'package:human_attention/features/settings/appearance.dart';
import 'package:human_attention/features/settings/source_preferences.dart';
import 'package:human_attention/features/feed/timeline_rail.dart';

class StoredFeed extends Api {
  StoredFeed(this.count, {this.pageSize, this.itemsPerDay});
  final int count;
  final int? pageSize, itemsPerDay;
  int pulls = 0;
  final requests = <String>[];
  List<Map<String, dynamic>> updates = [];
  final completion = Completer<Map<String, dynamic>>();
  @override
  Future<Map<String, dynamic>> request(
    String path, {
    String method = 'GET',
    Object? body,
    RequestCancellation? cancellation,
  }) async {
    requests.add(path);
    if (path.startsWith('/timeline')) {
      return {
        'days': count == 0
            ? <String>[]
            : itemsPerDay == null
            ? ['2026-12-05']
            : [
                for (var i = 0; i < count; i += itemsPerDay!)
                  '2026-12-${(6 - i ~/ itemsPerDay!).toString().padLeft(2, '0')}',
              ],
      };
    }
    if (path == '/refresh' && method == 'POST') {
      pulls++;
      return completion.future;
    }
    if (path.startsWith('/feed')) {
      final query = Uri.parse(path).queryParameters;
      final start =
          int.tryParse(query['cursor'] ?? '') ??
          (query['start_day'] == '2026-12-05' && itemsPerDay != null
              ? itemsPerDay!
              : 0);
      final end = pageSize == null
          ? count
          : (start + pageSize!).clamp(0, count);
      return {
        'items': [
          for (var i = start; i < end; i++)
            {
              'id': '$i',
              'source': 'github',
              'kind': 'repository',
              'title': 'Repository $i',
              'text': itemsPerDay == null
                  ? 'A useful tool.'
                  : 'A useful tool. ' * (1 + i % 15),
              'url': 'https://example.org/$i',
              'author': 'Author',
              'stars': 10,
              'published': '2026-12-05',
              'collection_day': itemsPerDay == null
                  ? '2026-12-05'
                  : '2026-12-${(6 - i ~/ itemsPerDay!).toString().padLeft(2, '0')}',
              'refresh_id': 'base',
              'language': 'Dart',
            },
        ],
        'exhausted': end == count,
        'cursor': pageSize == null ? 'stored' : '$end',
        'watermark': '2026-12-05T00:00:00Z',
      };
    }
    if (path.startsWith('/updates')) {
      final batch = updates;
      updates = [];
      return {'items': batch, 'watermark': '2026-12-05T00:00:01Z'};
    }
    return {'sources': [], 'ai': 'off'};
  }
}

class SavedFeed extends StoredFeed {
  SavedFeed() : super(0);
  @override
  Future<Map<String, dynamic>> request(
    String path, {
    String method = 'GET',
    Object? body,
    RequestCancellation? cancellation,
  }) async {
    if (path == '/saved') {
      return {
        'items': [
          for (var i = 0; i < 3; i++)
            {
              'id': 'saved$i',
              'source': 'google_news_test',
              'source_kind': 'google_news',
              'source_name': 'A long subscription name',
              'title': 'Saved story $i',
              'collection_day': i < 2 ? '2026-12-05' : '2026-11-03',
              'saved': true,
            },
        ],
      };
    }
    return super.request(path, method: method, body: body);
  }
}

void main() {
  testWidgets('page surfaces follow preset and custom palettes in both modes', (
    tester,
  ) async {
    SharedPreferences.setMockInitialValues({});
    await appearance.update(reset: true);
    await tester.pumpWidget(AttentionApp(api: StoredFeed(1)));
    await tester.pumpAndSettle();
    for (final mode in [ThemeMode.light, ThemeMode.dark]) {
      for (final accent in ['Blue', 'Purple', 'Custom']) {
        await appearance.update(
          theme: mode,
          color: accent,
          customColor: accent == 'Custom' ? const Color(0xff127faa) : null,
        );
        await tester.pumpAndSettle();
        final theme = Theme.of(tester.element(find.byType(Scaffold).first));
        expect(theme.scaffoldBackgroundColor, theme.colorScheme.surface);
        expect(
          theme.brightness,
          mode == ThemeMode.dark ? Brightness.dark : Brightness.light,
        );
        expect(find.text('Repository 0'), findsOneWidget);
        expect(tester.takeException(), isNull);
      }
    }
    await tester.pumpWidget(const SizedBox.shrink());
    await appearance.update(reset: true);
  });

  for (final width in [320.0, 360.0, 412.0, 1200.0]) {
    for (final scale in [1.0, 1.5]) {
      testWidgets('header fits at width $width and text scale $scale', (
        tester,
      ) async {
        tester.view.physicalSize = Size(width, 900);
        tester.view.devicePixelRatio = 1;
        addTearDown(tester.view.resetPhysicalSize);
        addTearDown(tester.view.resetDevicePixelRatio);
        SharedPreferences.setMockInitialValues({});
        await tester.pumpWidget(
          MaterialApp(
            builder: (context, child) => MediaQuery(
              data: MediaQuery.of(context)
                  .copyWith(textScaler: TextScaler.linear(scale)),
              child: child!,
            ),
            home: FeedScreen(api: StoredFeed(0)),
          ),
        );
        // Check connecting, loaded Discover, and Saved headers.
        for (var pass = 0; pass < 3; pass++) {
          if (pass == 2) {
            await tester.tap(find.text('Saved'));
            await tester.pumpAndSettle();
          }
          expect(tester.takeException(), isNull);
          for (final title in ['human attention', 'attention']) {
            final found = find.text(title);
            if (found.evaluate().isNotEmpty) {
              final paragraph = tester.renderObject<RenderParagraph>(
                find.descendant(of: found, matching: find.byType(RichText)),
              );
              expect(paragraph.didExceedMaxLines, isFalse);
              expect(
                tester.getTopLeft(find.byType(StatusBadge)).dx -
                    tester.getTopRight(found).dx,
                greaterThanOrEqualTo(12),
              );
            }
          }
          expect(find.byKey(const ValueKey('header-brand')), findsOneWidget);
          expect(find.byTooltip('Filters'), findsOneWidget);
          expect(find.byTooltip('Refresh'), findsOneWidget);
          if (width == 1200) {
            expect(find.text('human attention'), findsOneWidget);
          }
          await tester.pumpAndSettle();
        }
        await tester.pumpWidget(const SizedBox.shrink());
      });
    }
  }

  for (final width in [390.0, 1582.0]) {
    testWidgets(
      'timeline scrolls to unloaded dates and preserves newer content above at $width',
      (tester) async {
        tester.view.physicalSize = Size(width, 900);
        tester.view.devicePixelRatio = 1;
        addTearDown(tester.view.resetPhysicalSize);
        addTearDown(tester.view.resetDevicePixelRatio);
        appearance.timelineVisible = true;
        final api = StoredFeed(145, pageSize: 20, itemsPerDay: 115);
        await tester.pumpWidget(MaterialApp(home: FeedScreen(api: api)));
        await tester.pumpAndSettle();
        final older = width < 1000
            ? find.byKey(const ValueKey('timeline-2026-12-05'))
            : find.text('12/05');
        final newer = width < 1000
            ? find.byKey(const ValueKey('timeline-2026-12-06'))
            : find.text('12/06');
        expect(older, findsOneWidget);
        expect(find.text('Repository 115'), findsNothing);
        await tester.ensureVisible(older);
        await tester.tap(older);
        await tester.pumpAndSettle();
        expect(find.text('Repository 115'), findsOneWidget);
        expect(
          api.requests.where((p) => p.startsWith('/feed')).length,
          greaterThanOrEqualTo(6),
        );
        expect(api.requests.any((p) => p.contains('start_day=')), false);
        final view = find.byType(CustomScrollView);
        expect(
          tester.getRect(find.text('Collected 2026-12-05')).top,
          closeTo(tester.getRect(view).top, 1),
        );
        tester.widget<CustomScrollView>(view).controller!.jumpTo(0);
        await tester.pumpAndSettle();
        expect(find.text('Repository 0'), findsOneWidget);
        await tester.ensureVisible(older);
        await tester.tap(older);
        await tester.pumpAndSettle();
        expect(find.text('Repository 115'), findsOneWidget);
        if (width < 1000) {
          await tester.drag(find.byType(TimelineStrip), const Offset(280, 0));
          await tester.pumpAndSettle();
        }
        await tester.ensureVisible(newer);
        await tester.tap(newer);
        await tester.pumpAndSettle();
        expect(find.text('Repository 0'), findsOneWidget);
        expect(api.pulls, 0);
        expect(tester.takeException(), isNull);
        await tester.pumpWidget(const SizedBox.shrink());
      },
    );
  }
  testWidgets(
    'Saved list collapses months, switches views and removes bookmarks',
    (tester) async {
      SharedPreferences.setMockInitialValues({});
      appearance.savedList = false;
      await tester.pumpWidget(MaterialApp(home: FeedScreen(api: SavedFeed())));
      await tester.pumpAndSettle();
      await tester.tap(find.text('Saved'));
      await tester.pumpAndSettle();
      await tester.tap(find.text('List'));
      await tester.pumpAndSettle();
      expect(find.text('Saved story 0'), findsOneWidget);
      expect(find.text('A long subscription name'), findsNothing);
      await tester.tap(find.byKey(const ValueKey('month-2026-12')));
      await tester.pumpAndSettle();
      expect(find.text('Saved story 0'), findsNothing);
      expect(find.text('Saved story 2'), findsOneWidget);
      await tester.tap(find.byTooltip('Remove bookmark'));
      await tester.pumpAndSettle();
      expect(find.text('Saved story 2'), findsNothing);
      expect(
        (await SharedPreferences.getInstance()).getBool('savedList'),
        true,
      );
      await tester.tap(find.text('Cards'));
      await tester.pumpAndSettle();
      expect(find.text('Saved story 0'), findsOneWidget);
      expect(find.text('Saved story 2'), findsNothing);
      expect(tester.takeException(), isNull);
      await tester.pumpWidget(const SizedBox.shrink());
    },
  );
  for (final width in [390.0, 1582.0]) {
    testWidgets('Saved views share heading and responsive margins at $width', (
      tester,
    ) async {
      tester.view.physicalSize = Size(width, 900);
      tester.view.devicePixelRatio = 1;
      addTearDown(tester.view.resetPhysicalSize);
      addTearDown(tester.view.resetDevicePixelRatio);
      SharedPreferences.setMockInitialValues({});
      appearance.savedList = true;
      await tester.pumpWidget(MaterialApp(home: FeedScreen(api: SavedFeed())));
      await tester.pumpAndSettle();
      await tester.tap(find.text('Saved'));
      await tester.pumpAndSettle();
      final initialHeading = tester.getRect(find.byType(SavedHeading));
      final initialSelector = tester.getRect(
        find.byType(SegmentedButton<bool>),
      );
      for (final list in [true, false]) {
        if (!list) {
          await tester.tap(find.text('Cards'));
          await tester.pumpAndSettle();
        }
        final heading = find.byType(SavedHeading);
        expect(heading, findsOneWidget);
        expect(
          find.descendant(of: heading, matching: find.text('Saved')),
          findsOneWidget,
        );
        expect(find.text('Your saved items.'), findsOneWidget);
        final rect = tester.getRect(heading);
        final railRight = width > 800
            ? tester.getRect(find.byType(NavigationRail)).right
            : 0.0;
        expect(
          rect.left - railRight,
          greaterThanOrEqualTo(width > 800 ? 48 : 20),
        );
        expect(width - rect.right, greaterThanOrEqualTo(width > 800 ? 48 : 20));
        expect(rect, initialHeading);
        expect(
          tester.getRect(find.byType(SegmentedButton<bool>)),
          initialSelector,
        );
        expect(rect.bottom, lessThan(initialSelector.top));
        expect(
          find.ancestor(of: heading, matching: find.byType(CustomScrollView)),
          findsNothing,
        );
        if (list) {
          final entry = tester.getRect(
            find.byKey(const ValueKey('saved-saved0')),
          );
          expect(entry.width, lessThanOrEqualTo(960));
          expect(entry.left - railRight, closeTo(width - entry.right, .1));
        } else if (width > 800) {
          expect(
            tester.getRect(find.text('Collected 2026-12-05')).left,
            rect.left,
          );
        }
        expect(tester.takeException(), isNull);
      }
      await tester.pumpWidget(const SizedBox.shrink());
    });
  }
  for (final width in [600.0, 1582.0]) {
    testWidgets(
      'swiping through paginated day boundaries stays continuous at $width',
      (tester) async {
        tester.view.physicalSize = Size(width, 900);
        tester.view.devicePixelRatio = 1;
        addTearDown(tester.view.resetPhysicalSize);
        addTearDown(tester.view.resetDevicePixelRatio);
        await tester.pumpWidget(
          MaterialApp(
            home: FeedScreen(
              api: StoredFeed(145, pageSize: 20, itemsPerDay: 115),
            ),
          ),
        );
        await tester.pumpAndSettle();
        final feed = find.byType(CustomScrollView);
        final scroll = tester.widget<CustomScrollView>(feed).controller!;
        var reachedOlder = false;
        for (var n = 0; n < 150; n++) {
          final before = scroll.offset;
          await tester.drag(feed, const Offset(0, -400));
          await tester.pumpAndSettle();
          await tester.pump(const Duration(milliseconds: 300));
          expect(
            scroll.offset,
            greaterThanOrEqualTo(before - 2),
            reason: 'Unexpected rewind at swipe $n',
          );
          if (find.text('Repository 125').evaluate().isNotEmpty) {
            reachedOlder = true;
            break;
          }
        }
        expect(reachedOlder, true);
        expect(tester.takeException(), isNull);
        await tester.pumpWidget(const SizedBox.shrink());
      },
    );
  }

  for (final count in [0, 2, 20]) {
    testWidgets('pull-to-refresh handles $count stored cards once', (
      tester,
    ) async {
      final api = StoredFeed(count);
      await tester.pumpWidget(MaterialApp(home: FeedScreen(api: api)));
      await tester.pump(const Duration(milliseconds: 300));
      expect(api.pulls, 0);
      expect(find.text('Fetch more for today'), findsNothing);
      await tester.drag(find.byType(CustomScrollView), const Offset(0, 500));
      await tester.pump();
      await tester.pump(const Duration(seconds: 1));
      expect(api.pulls, 1);
      await tester.drag(find.byType(CustomScrollView), const Offset(0, 500));
      await tester.pump(const Duration(milliseconds: 300));
      expect(api.pulls, 1);
      api.completion.complete({'done': true, 'sources': []});
      await tester.pump(const Duration(seconds: 1));
      await tester.pumpWidget(const SizedBox.shrink());
    });
  }

  testWidgets(
    'long feed mounts only visible cards and restores on scroll back',
    (tester) async {
      await tester.pumpWidget(
        MaterialApp(home: FeedScreen(api: StoredFeed(500))),
      );
      await tester.pumpAndSettle();
      expect(find.text('Repository 0'), findsOneWidget);
      expect(find.text('Repository 100'), findsNothing);
      final dynamic state = tester.state(find.byType(FeedScreen));
      expect(
        state.mountedCards.length,
        find.byType(Card, skipOffstage: false).evaluate().length,
      );
      expect(find.byType(Card).evaluate().length, lessThan(12));
      final view = tester.widget<CustomScrollView>(
        find.byType(CustomScrollView),
      );
      view.controller!.jumpTo(18000);
      await tester.pumpAndSettle();
      expect(find.text('Repository 0'), findsNothing);
      expect(find.byType(Card).evaluate().length, inInclusiveRange(1, 12));
      expect(
        state.mountedCards.length,
        find.byType(Card, skipOffstage: false).evaluate().length,
      );
      view.controller!.jumpTo(0);
      await tester.pumpAndSettle();
      expect(find.text('Repository 0'), findsOneWidget);
      expect(tester.takeException(), isNull);
      await tester.pumpWidget(const SizedBox.shrink());
    },
  );

  testWidgets('thumbnail loading starts only at its viewport intersection', (
    tester,
  ) async {
    final scroll = ScrollController();
    final viewport = GlobalKey();
    await tester.pumpWidget(
      MaterialApp(
        home: SizedBox(
          key: viewport,
          height: 600,
          child: SingleChildScrollView(
            controller: scroll,
            child: Column(
              children: [
                const SizedBox(height: 1200),
                SizedBox(
                  height: 300,
                  child: LazyPreview(
                    url: 'https://example.invalid/thumbnail',
                    controller: scroll,
                    viewport: viewport,
                  ),
                ),
              ],
            ),
          ),
        ),
      ),
    );
    await tester.pumpAndSettle();
    expect(find.byType(Image), findsNothing);
    scroll.jumpTo(1000);
    await tester.pumpAndSettle();
    expect(find.byType(Image), findsOneWidget);
    scroll.jumpTo(0);
    await tester.pumpAndSettle();
    expect(find.byType(Image), findsOneWidget);
    await tester.pumpWidget(const SizedBox.shrink());
    scroll.dispose();
  });

  for (final width in [390.0, 1400.0]) {
    testWidgets('Discover retains position across tab switches at $width', (
      tester,
    ) async {
      tester.view.physicalSize = Size(width, 900);
      tester.view.devicePixelRatio = 1;
      addTearDown(tester.view.resetPhysicalSize);
      addTearDown(tester.view.resetDevicePixelRatio);
      await tester.pumpWidget(
        MaterialApp(home: FeedScreen(api: StoredFeed(300, itemsPerDay: 100))),
      );
      await tester.pumpAndSettle();
      final scroll = tester
          .widget<CustomScrollView>(find.byType(CustomScrollView))
          .controller!;
      scroll.jumpTo(3000);
      await tester.pumpAndSettle();
      final offset = scroll.offset;
      for (final destination in ['Saved', 'Settings', 'Saved']) {
        await tester.tap(find.text(destination).last);
        await tester.pumpAndSettle();
        if (destination == 'Saved') {
          await tester.tap(find.text(appearance.savedList ? 'Cards' : 'List'));
          await tester.pumpAndSettle();
          final savedScroll = tester
              .widget<CustomScrollView>(find.byType(CustomScrollView))
              .controller!;
          savedScroll.jumpTo(
            savedScroll.position.maxScrollExtent.clamp(0, 150),
          );
          await tester.pumpAndSettle();
        }
        await tester.tap(find.text('Discover').last);
        await tester.pumpAndSettle();
        expect(scroll.offset, closeTo(offset, 1));
        expect(tester.takeException(), isNull);
      }
      await tester.pumpWidget(const SizedBox.shrink());
    });
  }

  testWidgets(
    'focus loss and hidden restoration retain cards and scroll offset',
    (tester) async {
      await tester.pumpWidget(
        MaterialApp(home: FeedScreen(api: StoredFeed(500))),
      );
      await tester.pumpAndSettle();
      final controller = tester
          .widget<CustomScrollView>(find.byType(CustomScrollView))
          .controller!;
      controller.jumpTo(2000);
      await tester.pumpAndSettle();
      final offset = controller.offset;
      final count = find.byType(Card).evaluate().length;
      for (final state in [
        AppLifecycleState.inactive,
        AppLifecycleState.hidden,
        AppLifecycleState.inactive,
        AppLifecycleState.resumed,
      ]) {
        tester.binding.handleAppLifecycleStateChanged(state);
        await tester.pumpAndSettle();
        expect(find.byType(Card).evaluate().length, count);
        expect(controller.offset, offset);
      }
      await tester.pumpWidget(const SizedBox.shrink());
    },
  );

  for (final staggered in [false, true]) {
    testWidgets('new cards preserve reading position (staggered: $staggered)', (
      tester,
    ) async {
      final api = StoredFeed(100);
      await tester.pumpWidget(MaterialApp(home: FeedScreen(api: api)));
      await tester.pumpAndSettle();
      final scroll = tester
          .widget<CustomScrollView>(find.byType(CustomScrollView))
          .controller!;
      scroll.jumpTo(3000);
      await tester.pumpAndSettle();
      await tester.pump(const Duration(milliseconds: 500));
      final top = tester.getTopLeft(find.byType(CustomScrollView)).dy;
      final cards =
          find
              .byType(Card)
              .evaluate()
              .where(
                (e) => tester.getBottomLeft(find.byWidget(e.widget)).dy > top,
              )
              .toList()
            ..sort(
              (a, b) => tester
                  .getTopLeft(find.byWidget(a.widget))
                  .dy
                  .compareTo(tester.getTopLeft(find.byWidget(b.widget)).dy),
            );
      final key = cards.first.widget.key!;
      final before = tester.getTopLeft(find.byKey(key)).dy;
      final rows = (await api.request('/feed'))['items'] as List;
      api.updates = [
        for (var i = 0; i < 10; i++)
          {
            ...rows[i] as Map<String, dynamic>,
            'id': 'new-$i',
            'source': 'new-source',
            'refresh_id': staggered ? 'base' : 'next',
          },
      ];
      await tester.pump(const Duration(seconds: 10));
      await tester.pumpAndSettle();
      expect(find.byKey(key), findsOneWidget);
      expect(tester.getTopLeft(find.byKey(key)).dy, closeTo(before, 2));
      await tester.pumpWidget(const SizedBox.shrink());
    });
  }

  testWidgets('resizing preserves a virtualized reading anchor', (
    tester,
  ) async {
    tester.view.physicalSize = const Size(1400, 1000);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.resetPhysicalSize);
    addTearDown(tester.view.resetDevicePixelRatio);
    await tester.pumpWidget(
      MaterialApp(home: FeedScreen(api: StoredFeed(500))),
    );
    await tester.pumpAndSettle();
    final view = tester.widget<CustomScrollView>(find.byType(CustomScrollView));
    view.controller!.jumpTo(6000);
    await tester.pumpAndSettle();
    await tester.pump(const Duration(milliseconds: 500));
    final top = tester.getTopLeft(find.byType(CustomScrollView)).dy;
    final cards =
        find
            .byType(Card)
            .evaluate()
            .where(
              (e) => tester.getBottomLeft(find.byWidget(e.widget)).dy > top,
            )
            .toList()
          ..sort(
            (a, b) => tester
                .getTopLeft(find.byWidget(a.widget))
                .dy
                .compareTo(tester.getTopLeft(find.byWidget(b.widget)).dy),
          );
    final key = cards.first.widget.key!;
    final before = tester.getTopLeft(find.byKey(key)).dy;
    tester.view.physicalSize = const Size(1000, 1000);
    await tester.pumpAndSettle();
    expect(find.byKey(key), findsOneWidget);
    final restored = tester.getRect(find.byKey(key));
    final resizedTop = tester.getTopLeft(find.byType(CustomScrollView)).dy;
    final minimumTop = resizedTop - restored.height + 32;
    expect(restored.top, closeTo(before < minimumTop ? minimumTop : before, 2));
    expect(restored.bottom, greaterThan(resizedTop));
    await tester.pumpWidget(const SizedBox.shrink());
  });

  testWidgets(
    'image choices require no provider selection or memorized category IDs',
    (tester) async {
      await tester.pumpWidget(
        MaterialApp(
          home: SourcePreferences(
            source: 'wallpaper',
            config: const {'topics': '', 'category_how': ''},
            options: const {
              'how': [
                {'id': 'photography', 'name': 'Photography'},
              ],
              'what': [
                {'id': 'landscape', 'name': 'Scenery'},
              ],
              'filters_available': false,
            },
          ),
        ),
      );
      expect(find.byType(TextField), findsNothing);
      expect(find.byType(DropdownButtonFormField<String>), findsNWidgets(2));
      await tester.tap(find.byType(DropdownButtonFormField<String>).last);
      await tester.pumpAndSettle();
      await tester.tap(find.text('Scenery').last);
      await tester.pumpAndSettle();
      expect(
        tester
            .widget<FilledButton>(find.widgetWithText(FilledButton, 'Save'))
            .onPressed,
        isNull,
      );
      expect(find.textContaining('client key'), findsOneWidget);
    },
  );

  for (final width in [320.0, 360.0, 412.0, 1400.0]) {
    testWidgets('timeline toggle persists and reclaims space at $width', (
      tester,
    ) async {
      SharedPreferences.setMockInitialValues({});
      await appearance.restore();
      tester.view.physicalSize = Size(width, 1000);
      tester.view.devicePixelRatio = 1;
      addTearDown(tester.view.resetPhysicalSize);
      addTearDown(tester.view.resetDevicePixelRatio);
      await tester.pumpWidget(
        MaterialApp(home: FeedScreen(api: StoredFeed(2))),
      );
      final timeline = find.byType(width < 1000 ? TimelineStrip : TimelineRail);
      await tester.pump(const Duration(milliseconds: 300));
      expect(timeline, findsOneWidget);
      await tester.tap(find.byTooltip('Hide timeline'));
      await tester.pump(const Duration(milliseconds: 300));
      expect(find.byType(TimelineRail), findsNothing);
      expect(find.byType(TimelineStrip), findsNothing);
      final restored = Appearance();
      await restored.restore();
      expect(restored.timelineVisible, isFalse);
      await tester.tap(find.byTooltip('Show timeline'));
      await tester.pump(const Duration(milliseconds: 300));
      expect(timeline, findsOneWidget);
      await tester.pumpWidget(const SizedBox.shrink());
    });
  }
}
