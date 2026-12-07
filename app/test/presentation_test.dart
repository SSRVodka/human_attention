import 'dart:math';

import 'package:human_attention/data/models.dart';
import 'package:human_attention/features/feed/content_card.dart';
import 'package:human_attention/features/feed/source_identity.dart';
import 'package:human_attention/features/media/media.dart';

import 'package:flutter_test/flutter_test.dart';
import 'package:human_attention/features/feed/feed_order.dart';
import 'package:material_ui/material_ui.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:human_attention/features/settings/appearance.dart';
import 'package:flutter_staggered_grid_view/flutter_staggered_grid_view.dart';

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  test('publication date never falls back to update or collection time', () {
    final item = FeedItem.fromJson({
      'published': '2026-12-01T01:00:00+08:00',
      'updated': '2026-12-03T01:00:00+08:00',
      'collection_day': '2026-12-06',
    });
    final local = DateTime.parse('2026-12-01T01:00:00+08:00').toLocal();
    expect(item.publishedTime, local);
    expect(
      item.sourceDateLabel,
      'Published ${local.toIso8601String().split('T').first}',
    );
    for (final published in [null, 'bad']) {
      final unknown = FeedItem.fromJson({
        'published': published,
        'updated': '2026-12-03T00:00:00Z',
        'collection_day': '2026-12-06',
      });
      expect(unknown.sourceDateLabel, 'Publication date unavailable');
    }
    final repo = FeedItem.fromJson({
      'kind': 'repository',
      'published': '2026-12-03T00:00:00Z',
    });
    expect(repo.sourceDateDetails, contains('Repository created'));
  });
  testWidgets(
    'news previews use lazy thumbnails and source icons are distinct',
    (tester) async {
      final kinds = [
        'google_news',
        'rss',
        'telegram',
        'reddit',
        'x',
        'arxiv',
        'github',
        'wallpaper',
        'hacker_news',
      ];
      expect(
        kinds
            .map((kind) => FeedItem.fromJson({'source_kind': kind}).sourceIcon)
            .toSet()
            .length,
        9,
      );
      final scroll = ScrollController();
      addTearDown(scroll.dispose);
      await tester.pumpWidget(
        MaterialApp(
          home: Scaffold(
            body: SingleChildScrollView(
              child: ContentCard(
                row: FeedItem.fromJson({
                  'source_kind': 'google_news',
                  'source_name': 'Private topic',
                  'evaluation': {'recommended': true},
                  'kind': 'article',
                  'title': 'Headline',
                  'image': 'https://source.example/photo.jpg',
                }),
                thumbnail: 'http://localhost/items/news/thumbnail',
                scroll: scroll,
                viewport: GlobalKey(),
                downloading: false,
                onOpen: () {},
                onDownload: () {},
                onFeedback: (_, _) {},
              ),
            ),
          ),
        ),
      );
      expect(find.text('Google News'), findsOneWidget);
      expect(find.text('Private topic'), findsNothing);
      expect(find.text('AI Recommended'), findsOneWidget);
      expect(
        tester.widget<LazyPreview>(find.byType(LazyPreview)).url,
        'http://localhost/items/news/thumbnail',
      );
      expect(
        find.byType(Image),
        findsNothing,
      ); // The preview is outside a mounted viewport.
      expect(find.text('Headline'), findsOneWidget);
    },
  );
  testWidgets('GitHub stars align with the right edge of the header', (
    tester,
  ) async {
    final scroll = ScrollController();
    addTearDown(scroll.dispose);
    for (final width in [360.0, 600.0]) {
      await tester.pumpWidget(
        MaterialApp(
          home: Align(
            alignment: Alignment.topLeft,
            child: SizedBox(
              width: width,
              child: ContentCard(
                row: FeedItem.fromJson({
                  'id': 'repo',
                  'source': 'github',
                  'kind': 'repository',
                  'title': 'Repository',
                  'stars': 1234567,
                }),
                thumbnail: '',
                scroll: scroll,
                viewport: GlobalKey(),
                downloading: false,
                onOpen: () {},
                onDownload: () {},
                onFeedback: (_, _) {},
              ),
            ),
          ),
        ),
      );
      final stars = find.text('★ 1234567');
      final header = find.ancestor(of: stars, matching: find.byType(Row)).first;
      expect(
        tester.getRect(stars).right,
        closeTo(tester.getRect(header).right, 0.1),
      );
      expect(tester.takeException(), isNull);
    }
  });
  testWidgets(
    'rating replaces removal and literature retains expandable abstract',
    (tester) async {
      final scroll = ScrollController();
      addTearDown(scroll.dispose);
      int? rating;
      await tester.pumpWidget(
        MaterialApp(
          home: Scaffold(
            body: SingleChildScrollView(
              child: SizedBox(
                width: 360,
                child: ContentCard(
                  row: FeedItem.fromJson({
                    'id': 'paper',
                    'can_analyze': true,
                    'source': 'arxiv',
                    'category': 'literature',
                    'author': 'A very long author name, ' * 20,
                    'published': '2026-12-06T00:00:00Z',
                    'text': 'Original abstract. ' * 30,
                    'evaluation': {
                      'quality': 80,
                      'summary': ['AI summary.'],
                    },
                  }),
                  thumbnail: '',
                  scroll: scroll,
                  viewport: GlobalKey(),
                  downloading: false,
                  onOpen: () {},
                  onDownload: () {},
                  onFeedback: (_, _) {},
                  onRating: (value) {
                    rating = value;
                  },
                ),
              ),
            ),
          ),
        ),
      );
      expect(find.byTooltip('Less like this'), findsNothing);
      final rate = find.byTooltip('Rate usefulness');
      final save = find.byTooltip('Save');
      final openRect = tester.getRect(find.text('Open source'));
      final rateRect = tester.getRect(rate);
      expect(
        rateRect.left > openRect.right || rateRect.top > openRect.bottom,
        isTrue,
      );
      expect(
        tester.getRect(save).right,
        closeTo(tester.getRect(find.byType(Card)).right - 18, 1),
      );
      final star = tester.widget<Icon>(
        find.descendant(of: rate, matching: find.byType(Icon)).first,
      );
      expect(
        star.color,
        tester
            .widget<IconButton>(find.byKey(const ValueKey('save-paper')))
            .color,
      );

      expect(find.text('AI summary.'), findsOneWidget);
      expect(find.text('Expand summary'), findsNothing);
      expect(find.byTooltip('AI Summary'), findsOneWidget);
      expect(find.text('Quality 80/100'), findsOneWidget);
      final quality = find.text('Quality 80/100');
      final header = find
          .ancestor(of: quality, matching: find.byType(Row))
          .first;
      expect(
        tester.getRect(quality).right,
        closeTo(tester.getRect(header).right, .1),
      );
      final date = find.text('Published 2026-12-06');
      final author = find.text('A very long author name, ' * 20);
      expect(tester.getRect(author).right, lessThan(tester.getRect(date).left));
      expect(tester.widget<Text>(author).overflow, TextOverflow.ellipsis);
      final metadata = find
          .ancestor(of: author, matching: find.byType(Row))
          .first;
      expect(
        tester.getSize(author).width,
        greaterThan(tester.getSize(metadata).width * .38),
      );
      expect(
        tester.getRect(date).right,
        closeTo(tester.getRect(header).right, .1),
      );

      await tester.tap(find.text('Expand abstract'));
      await tester.pump();
      expect(find.text('Collapse abstract'), findsOneWidget);
      await tester.ensureVisible(find.byTooltip('Rate usefulness'));
      await tester.tap(find.byTooltip('Rate usefulness'));
      await tester.pumpAndSettle();
      await tester.tap(find.text('0 / 5'));
      await tester.pumpAndSettle();
      expect(rating, 0);
      expect(tester.takeException(), isNull);
    },
  );

  test('staggered source batches interleave within a refresh and preserve existing order', () {
    FeedItem card(String id, String source, String refresh) =>
        FeedItem.fromJson({
          'id': id,
          'source': source,
          'refresh_id': refresh,
          'collection_day': '2026-12-06',
        });
    final earlier = card('earlier', 'a', 'old-refresh');
    final existing = [
      for (var n = 0; n < 4; n++) card('a$n', 'a', 'current'),
      earlier,
    ];
    final arrivals = [for (var n = 0; n < 4; n++) card('b$n', 'b', 'current')];
    final mixed = mergeArrivals(
      mixNewCards(arrivals, existing, random: Random(2)),
      existing,
    );
    expect(mixed.take(8).map((r) => r.source), [
      'b',
      'a',
      'b',
      'a',
      'b',
      'a',
      'b',
      'a',
    ]);
    expect(
      mixed.where((r) => r.source == 'a').map((r) => r.id),
      existing.map((r) => r.id),
    );
    expect(mixed.last, earlier);
    expect(mergeArrivals(mixNewCards(arrivals, mixed), mixed), mixed);
    final next = card('next', 'c', 'next-refresh');
    expect(mergeArrivals([next], mixed).first, next);
  });

  testWidgets('news source and AI summaries expand and collapse', (
    tester,
  ) async {
    final scroll = ScrollController();
    addTearDown(scroll.dispose);
    for (final analyzed in [false, true]) {
      final text = (analyzed ? 'AI summary. ' : 'Source summary. ') * 100;
      await tester.pumpWidget(
        MaterialApp(
          home: Scaffold(
            body: SingleChildScrollView(
              child: SizedBox(
                width: 360,
                child: ContentCard(
                  key: ValueKey(analyzed),
                  row: FeedItem.fromJson({
                    'id': 'news',
                    'source': 'rss',
                    'category': 'news',
                    'text': analyzed ? 'Original' : text,
                    if (analyzed)
                      'evaluation': {
                        'quality': 80,
                        'summary': [text],
                      },
                  }),
                  thumbnail: '',
                  scroll: scroll,
                  viewport: GlobalKey(),
                  downloading: false,
                  onOpen: () {},
                  onDownload: () {},
                  onFeedback: (_, _) {},
                ),
              ),
            ),
          ),
        ),
      );
      expect(tester.widget<Text>(find.text(text)).maxLines, 5);
      await tester.tap(
        find.text(analyzed ? 'Expand summary' : 'Expand description'),
      );
      await tester.pump();
      expect(tester.widget<Text>(find.text(text)).maxLines, isNull);
      await tester.tapAt(
        tester.getTopLeft(find.text(text)) + const Offset(20, 20),
      );
      await tester.pump();
      expect(tester.widget<Text>(find.text(text)).maxLines, 5);
      expect(tester.takeException(), isNull);
    }
  });

  test('appearance survives a new controller and resets locally', () async {
    SharedPreferences.setMockInitialValues({});
    final first = Appearance();
    await first.update(theme: ThemeMode.dark, color: 'Purple');
    final restored = Appearance();
    await restored.restore();
    expect(restored.mode, ThemeMode.dark);
    expect(restored.accent, 'Purple');
    await restored.update(customColor: const Color(0xff127faa));
    await first.restore();
    expect(first.accent, 'Custom');
    expect(first.seed, const Color(0xff127faa));
    await restored.update(reset: true);
    await first.restore();
    expect(first.mode, ThemeMode.system);
    expect(first.accent, 'Terracotta');
  });

  test('new arrivals mix at the boundary without changing existing cards', () {
    final existing = [
      FeedItem.fromJson({
        'id': 'old',
        'source': 'a',
        'collection_day': '2026-12-05',
      }),
    ];
    final incoming = [
      for (var n = 0; n < 9; n++)
        FeedItem.fromJson({
          'id': '$n',
          'source': ['a', 'b', 'c'][n % 3],
          'collection_day': '2026-12-05',
        }),
      existing.first,
    ];
    final mixed = mixNewCards(incoming, existing, random: Random(42));
    expect(mixed.length, 9);
    expect(mixed.last.source, isNot('a'));
    expect(existing.single.id, 'old');
    expect(mixed.map((r) => r.id).toSet().length, 9);
    final reverse = [existing.first, ...mixed.reversed];
    for (var i = 1; i < reverse.length; i++) {
      if (reverse[i].source == reverse[i - 1].source) {
        expect(
          reverse.skip(i).every((r) => r.source == reverse[i].source),
          isTrue,
        );
      }
    }
  });

  testWidgets('picker previews validates cancels and applies HEX colors', (
    tester,
  ) async {
    SharedPreferences.setMockInitialValues({});
    await appearance.update(reset: true);
    await tester.pumpWidget(
      const MaterialApp(home: Scaffold(body: AppearanceSettings())),
    );
    await tester.tap(find.text('Custom color…'));
    await tester.pumpAndSettle();
    await tester.enterText(find.byType(TextField), 'bad');
    await tester.pump();
    expect(
      tester
          .widget<FilledButton>(find.widgetWithText(FilledButton, 'Apply'))
          .onPressed,
      isNull,
    );
    await tester.enterText(find.byType(TextField), '123ABC');
    await tester.pump();
    expect(find.text('Light preview'), findsOneWidget);
    expect(find.text('Dark preview'), findsOneWidget);
    await tester.tap(find.text('Cancel'));
    await tester.pumpAndSettle();
    expect(appearance.accent, 'Terracotta');
    await tester.tap(find.text('Custom color…'));
    await tester.pumpAndSettle();
    await tester.tapAt(
      tester.getCenter(find.byKey(const ValueKey('accentPalette'))),
    );
    await tester.pump();
    expect(
      tester.widget<TextField>(find.byType(TextField)).controller!.text,
      isNot('BC5032'),
    );
    await tester.enterText(find.byType(TextField), '123ABC');
    await tester.tap(find.text('Apply'));
    await tester.pumpAndSettle();
    expect(appearance.seed, const Color(0xff123abc));
    final restored = Appearance();
    await restored.restore();
    expect(restored.seed, const Color(0xff123abc));
  });

  testWidgets(
    'uneven day grids scroll past their end and back without rewinding',
    (tester) async {
      final scroll = ScrollController();
      addTearDown(scroll.dispose);
      await tester.pumpWidget(
        MaterialApp(
          home: SizedBox(
            height: 500,
            child: CustomScrollView(
              controller: scroll,
              slivers: [
                for (final day in [0, 1]) ...[
                  SliverToBoxAdapter(child: Text('Day $day')),
                  SliverMasonryGrid.count(
                    crossAxisCount: 3,
                    mainAxisSpacing: 16,
                    crossAxisSpacing: 16,
                    childCount: day == 0 ? 3 : 30,
                    itemBuilder: (_, i) => SizedBox(
                      height: day == 0
                          ? (i == 0 ? 1000 : 100)
                          : 200 + (i % 4) * 50,
                      child: Text('Card $day/$i'),
                    ),
                  ),
                ],
              ],
            ),
          ),
        ),
      );
      for (var step = 0; step < 6; step++) {
        final before = scroll.offset;
        await tester.drag(find.byType(CustomScrollView), const Offset(0, -350));
        await tester.pumpAndSettle();
        expect(scroll.offset, greaterThanOrEqualTo(before));
      }
      expect(scroll.offset, greaterThan(1200));
      for (var step = 0; step < 8; step++) {
        final before = scroll.offset;
        await tester.drag(find.byType(CustomScrollView), const Offset(0, 350));
        await tester.pumpAndSettle();
        expect(scroll.offset, lessThanOrEqualTo(before));
      }
      expect(scroll.offset, 0);
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets('waterfall uses shortest column and adapts to phone width', (
    tester,
  ) async {
    final heights = [100.0, 200.0, 80.0, 120.0];
    final controller = ScrollController();
    final viewport = GlobalKey();
    addTearDown(controller.dispose);
    Widget layout(double width) => MaterialApp(
      home: Align(
        alignment: Alignment.topLeft,
        child: SizedBox(
          key: viewport,
          width: width,
          height: 600,
          child: CustomScrollView(
            controller: controller,
            slivers: [
              SliverMasonryGrid.count(
                crossAxisCount: width >= 720 ? 2 : 1,
                mainAxisSpacing: 16,
                crossAxisSpacing: 16,
                childCount: heights.length,
                itemBuilder: (context, i) =>
                    SizedBox(key: ValueKey(i), height: heights[i]),
              ),
            ],
          ),
        ),
      ),
    );
    await tester.pumpWidget(layout(740));
    await tester.pumpAndSettle();
    final boxes = [
      for (var i = 0; i < 4; i++) tester.getRect(find.byKey(ValueKey(i))),
    ];
    expect(boxes[0].width, boxes[1].width);
    expect(boxes[1].left, greaterThan(boxes[0].right));
    expect(boxes[2].left, boxes[0].left);
    expect(boxes[2].top, boxes[0].bottom + 16);
    for (var i = 0; i < boxes.length; i++) {
      for (var j = i + 1; j < boxes.length; j++) {
        expect(boxes[i].overlaps(boxes[j]), isFalse);
      }
    }
    await tester.pumpWidget(layout(340));
    await tester.pumpAndSettle();
    expect(tester.getRect(find.byKey(const ValueKey(1))).top, 116);
    expect(tester.getSize(find.byKey(const ValueKey(0))).width, 340);
    expect(tester.takeException(), isNull);
  });
}
