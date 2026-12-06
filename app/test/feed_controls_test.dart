import 'dart:async';

import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:human_attention/data/api.dart';
import 'package:human_attention/features/feed/feed_screen.dart';
import 'package:human_attention/features/media/media.dart';
import 'package:human_attention/features/settings/appearance.dart';
import 'package:human_attention/features/settings/source_preferences.dart';
import 'package:human_attention/features/feed/timeline_rail.dart';

class StoredFeed extends Api {
  StoredFeed(this.count);
  final int count;
  int pulls = 0;
  List<Map<String, dynamic>> updates = [];
  final completion = Completer<Map<String, dynamic>>();
  @override
  Future<Map<String, dynamic>> request(
    String path, {
    String method = 'GET',
    Object? body,
  }) async {
    if (path == '/refresh' && method == 'POST') {
      pulls++;
      return completion.future;
    }
    if (path.startsWith('/feed')) {
      return {
        'items': [
          for (var i = 0; i < count; i++)
            {
              'id': '$i',
              'source': 'github',
              'kind': 'repository',
              'title': 'Repository $i',
              'text': 'A useful tool.',
              'url': 'https://example.org/$i',
              'author': 'Author',
              'stars': 10,
              'published': '2026-12-05',
              'collection_day': '2026-12-05',
              'refresh_id': 'base',
              'language': 'Dart',
            },
        ],
        'exhausted': true,
        'cursor': 'stored',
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

void main() {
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
      expect(find.byType(Card).evaluate().length, lessThan(12));
      final view = tester.widget<CustomScrollView>(
        find.byType(CustomScrollView),
      );
      view.controller!.jumpTo(18000);
      await tester.pumpAndSettle();
      expect(find.text('Repository 0'), findsNothing);
      expect(find.byType(Card).evaluate().length, inInclusiveRange(1, 12));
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
    expect(tester.getTopLeft(find.byKey(key)).dy, closeTo(before, 2));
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

  testWidgets('wide timeline toggle persists and reclaims the rail', (
    tester,
  ) async {
    SharedPreferences.setMockInitialValues({});
    await appearance.restore();
    tester.view.physicalSize = const Size(1400, 1000);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.resetPhysicalSize);
    addTearDown(tester.view.resetDevicePixelRatio);
    await tester.pumpWidget(MaterialApp(home: FeedScreen(api: StoredFeed(2))));
    await tester.pump(const Duration(milliseconds: 300));
    expect(find.byType(TimelineRail), findsOneWidget);
    await tester.tap(find.byTooltip('Hide timeline'));
    await tester.pump(const Duration(milliseconds: 300));
    expect(find.byType(TimelineRail), findsNothing);
    final restored = Appearance();
    await restored.restore();
    expect(restored.timelineVisible, isFalse);
    await tester.tap(find.byTooltip('Show timeline'));
    await tester.pump(const Duration(milliseconds: 300));
    expect(find.byType(TimelineRail), findsOneWidget);
    await tester.pumpWidget(const SizedBox.shrink());
  });
}
