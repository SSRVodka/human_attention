import 'dart:async';

import 'package:flutter_test/flutter_test.dart';
import 'package:flutter/services.dart';
import 'package:material_ui/material_ui.dart';
import 'package:human_attention/data/api.dart';
import 'package:human_attention/data/models.dart';
import 'package:human_attention/data/feed_filters.dart';
import 'package:human_attention/data/repository.dart';
import 'package:human_attention/features/feed/filter_panel.dart';
import 'package:human_attention/features/feed/search_panel.dart';
import 'package:human_attention/features/feed/feed_screen.dart';

import 'feed_controls_test.dart' show StoredFeed;

class SearchRepository extends Repository {
  SearchRepository() : super(Api());
  final requests = <String>[];
  final cancellations = <RequestCancellation?>[];
  final responses = <Completer<Map<String, dynamic>>>[];
  @override
  Future<Map<String, dynamic>> search(
    String query,
    FeedFilters filters,
    bool saved, {
    String? cursor,
    RequestCancellation? cancellation,
  }) {
    requests.add(query);
    cancellations.add(cancellation);
    final response = Completer<Map<String, dynamic>>();
    responses.add(response);
    return response.future;
  }
}

Map<String, dynamic> result(String title) => {
  'items': [
    {
      'id': title,
      'title': title,
      'source_kind': 'rss',
      'excerpt': 'Some \uE000matched\uE001 text',
    },
  ],
};

void main() {
  for (final platform in [TargetPlatform.linux, TargetPlatform.windows]) {
    for (final width in [360.0, 1200.0]) {
      testWidgets('Ctrl+F respects focus and scope on $platform at $width', (
        tester,
      ) async {
        tester.view.physicalSize = Size(width, 900);
        tester.view.devicePixelRatio = 1;
        addTearDown(tester.view.resetPhysicalSize);
        addTearDown(tester.view.resetDevicePixelRatio);
        await tester.pumpWidget(
          MaterialApp(
            theme: ThemeData(platform: platform),
            home: FeedScreen(api: StoredFeed(100)),
          ),
        );
        await tester.pumpAndSettle();
        Future<void> shortcut() async {
          await tester.sendKeyDownEvent(LogicalKeyboardKey.controlLeft);
          await tester.sendKeyEvent(LogicalKeyboardKey.keyF);
          await tester.sendKeyUpEvent(LogicalKeyboardKey.controlLeft);
          await tester.pumpAndSettle();
        }

        await tester.tap(find.byTooltip('Filters'));
        await tester.pumpAndSettle();
        await shortcut();
        expect(find.byType(SearchPanel), findsNothing);
        await tester.tap(find.widgetWithText(FilterChip, 'GitHub'));
        await tester.ensureVisible(find.text('Apply'));
        await tester.tap(find.text('Apply'));
        await tester.pumpAndSettle();
        final scroll = tester
            .widget<CustomScrollView>(find.byType(CustomScrollView))
            .controller!;
        scroll.jumpTo(1000);
        await tester.pumpAndSettle();
        final offset = scroll.offset;
        await shortcut();
        expect(find.byType(SearchPanel), findsOneWidget);
        var panel = tester.widget<SearchPanel>(find.byType(SearchPanel));
        expect(panel.saved, isFalse);
        expect(panel.initial.sources, {'github'});
        expect(
          tester
              .widget<EditableText>(find.byType(EditableText))
              .focusNode
              .hasFocus,
          isTrue,
        );
        await tester.enterText(find.byType(TextField), 'query');
        await shortcut();
        expect(find.byType(SearchPanel), findsOneWidget);
        expect(
          tester.widget<TextField>(find.byType(TextField)).controller!.text,
          'query',
        );
        await tester.sendKeyEvent(LogicalKeyboardKey.escape);
        await tester.pumpAndSettle();
        expect(find.byType(SearchPanel), findsNothing);
        expect(scroll.offset, offset);
        await tester.tap(find.text('Saved'));
        await tester.pumpAndSettle();
        await shortcut();
        panel = tester.widget<SearchPanel>(find.byType(SearchPanel));
        expect(panel.saved, isTrue);
        expect(panel.initial.sources, {'github'});
        await tester.tap(find.byTooltip('Close'));
        await tester.pumpAndSettle();
        await tester.tap(find.text('Settings'));
        await tester.pumpAndSettle();
        await shortcut();
        expect(find.byType(SearchPanel), findsNothing);
        await tester.ensureVisible(find.text('Custom color…'));
        await tester.tap(find.text('Custom color…'));
        await tester.pumpAndSettle();
        final field = find.byType(TextField).first;
        await tester.ensureVisible(field);
        await tester.tap(field);
        final text = tester.widget<TextField>(field).controller!.text;
        await shortcut();
        expect(find.byType(SearchPanel), findsNothing);
        expect(tester.widget<TextField>(field).controller!.text, text);
        await tester.tap(find.text('Cancel'));
        await tester.pumpAndSettle();
        expect(tester.takeException(), isNull);
        await tester.pumpWidget(const SizedBox.shrink());
      });
    }
  }
  testWidgets('Android retains search button without desktop shortcut', (
    tester,
  ) async {
    await tester.pumpWidget(
      MaterialApp(
        theme: ThemeData(platform: TargetPlatform.android),
        home: FeedScreen(api: StoredFeed(0)),
      ),
    );
    await tester.pumpAndSettle();
    await tester.sendKeyDownEvent(LogicalKeyboardKey.controlLeft);
    await tester.sendKeyEvent(LogicalKeyboardKey.keyF);
    await tester.sendKeyUpEvent(LogicalKeyboardKey.controlLeft);
    await tester.pumpAndSettle();
    expect(find.byType(SearchPanel), findsNothing);
    await tester.tap(find.byTooltip('Search'));
    await tester.pumpAndSettle();
    expect(find.byType(SearchPanel), findsOneWidget);
    await tester.pumpWidget(const SizedBox.shrink());
  });

  for (final width in [320.0, 360.0, 412.0, 1200.0]) {
    testWidgets('filter drafts and search fit $width with enlarged text', (
      tester,
    ) async {
      tester.view.physicalSize = Size(width, 900);
      tester.view.devicePixelRatio = 1;
      addTearDown(tester.view.resetPhysicalSize);
      addTearDown(tester.view.resetDevicePixelRatio);
      FeedFilters? applied;
      final repository = SearchRepository();
      addTearDown(repository.dispose);
      await tester.pumpWidget(
        MaterialApp(
          theme: ThemeData(
            brightness: width == 360 || width == 1200
                ? Brightness.dark
                : Brightness.light,
          ),
          builder: (context, child) => MediaQuery(
            data: MediaQuery.of(context)
                .copyWith(textScaler: const TextScaler.linear(1.5)),
            child: child!,
          ),
          home: Scaffold(
            body: Builder(
              builder: (context) => Column(
                children: [
                  TextButton(
                    onPressed: () async {
                      applied = await showFilters(context, const FeedFilters());
                    },
                    child: const Text('Open filters'),
                  ),
                  TextButton(
                    onPressed: () => showSearchPanel(
                      context,
                      repository,
                      const FeedFilters(),
                      false,
                      (_) {},
                    ),
                    child: const Text('Open search'),
                  ),
                ],
              ),
            ),
          ),
        ),
      );
      await tester.tap(find.text('Open filters'));
      await tester.pumpAndSettle();
      await tester.tap(find.text('RSS/Atom'));
      await tester.pump();
      final quality = find.widgetWithText(SwitchListTile, 'Minimum AI score');
      await tester.ensureVisible(quality);
      await tester.tap(quality);
      await tester.pumpAndSettle();
      await tester.enterText(find.byType(TextField), '101');
      await tester.pump();
      expect(
        tester
            .widget<FilledButton>(find.widgetWithText(FilledButton, 'Apply'))
            .onPressed,
        isNull,
      );
      await tester.enterText(find.byType(TextField), '70');
      await tester.pump();
      final user = find.widgetWithText(SwitchListTile, 'Minimum user rating');
      await tester.ensureVisible(user);
      await tester.tap(user);
      await tester.pump();
      await tester.ensureVisible(find.byTooltip('4 stars or higher'));
      await tester.tap(find.byTooltip('4 stars or higher'));
      await tester.pump();
      await tester.ensureVisible(find.text('Apply'));
      await tester.tap(find.text('Apply'));
      await tester.pumpAndSettle();
      expect(applied!.sources, {'rss'});
      expect(applied!.minimum, 70);
      expect(applied!.rating, 4);
      expect(applied!.qualityEnabled && applied!.ratingEnabled, true);
      await tester.tap(find.text('Open filters'));
      await tester.pumpAndSettle();
      await tester.tap(find.text('GitHub'));
      await tester.ensureVisible(find.text('Cancel'));
      await tester.tap(find.text('Cancel'));
      await tester.pumpAndSettle();
      expect(applied, isNull);
      await tester.tap(find.text('Open search'));
      await tester.pumpAndSettle();
      tester.view.viewInsets = const FakeViewPadding(bottom: 300);
      await tester.pumpAndSettle();
      expect(find.byTooltip('Close'), findsOneWidget);
      expect(tester.takeException(), isNull);
      await tester.tap(find.byTooltip('Close'));
      await tester.pumpAndSettle();
      tester.view.resetViewInsets();
    });
  }
  testWidgets('debounce, obsolete results, clear and dismissal', (
    tester,
  ) async {
    final repo = SearchRepository();
    addTearDown(repo.dispose);
    await tester.pumpWidget(
      MaterialApp(
        home: SearchPanel(
          debounce: ServerStatus.fromJson({
            'search': {'debounce_ms': 600},
          }).searchDebounce,
          repository: repo,
          initial: const FeedFilters(),
          saved: false,
          onOpen: (_) {},
        ),
      ),
    );
    await tester.enterText(find.byType(TextField), 'old');
    await tester.pump(const Duration(milliseconds: 599));
    expect(repo.requests, isEmpty);
    await tester.pump(const Duration(milliseconds: 1));
    expect(repo.requests, ['old']);
    await tester.enterText(find.byType(TextField), 'new');
    expect(repo.cancellations.first!.cancelled, isTrue);
    await tester.pump(const Duration(milliseconds: 600));
    repo.responses.last.complete(result('Latest'));
    await tester.pump();
    repo.responses.first.complete(result('Obsolete'));
    await tester.pumpAndSettle();
    expect(find.text('Latest'), findsOneWidget);
    expect(find.text('Obsolete'), findsNothing);
    expect(find.byType(Image), findsNothing);
    await tester.tap(find.byTooltip('Clear query'));
    await tester.pumpAndSettle();
    expect(find.text('Latest'), findsNothing);
    await tester.enterText(find.byType(TextField), 'closing');
    await tester.pump(const Duration(milliseconds: 600));
    await tester.pumpWidget(const SizedBox.shrink());
    expect(repo.cancellations.last!.cancelled, isTrue);
    repo.responses.last.complete(result('Closed'));
    await tester.pump();
    expect(tester.takeException(), isNull);
  });
  testWidgets('search dismissal preserves feed scroll', (tester) async {
    await tester.pumpWidget(
      MaterialApp(home: FeedScreen(api: StoredFeed(100))),
    );
    await tester.pumpAndSettle();
    final scroll = tester
        .widget<CustomScrollView>(find.byType(CustomScrollView))
        .controller!;
    scroll.jumpTo(1500);
    await tester.pumpAndSettle();
    final offset = scroll.offset;
    await tester.tap(find.byTooltip('Search'));
    await tester.pumpAndSettle();
    await tester.tap(find.byTooltip('Close'));
    await tester.pumpAndSettle();
    expect(scroll.offset, offset);
    await tester.pumpWidget(const SizedBox.shrink());
  });
}
