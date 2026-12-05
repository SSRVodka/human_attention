import 'dart:async';

import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:human_attention/main.dart';
import 'package:human_attention/appearance.dart';
import 'package:human_attention/source_preferences.dart';
import 'package:human_attention/timeline_rail.dart';

class StoredFeed extends Api {
  StoredFeed(this.count);
  final int count;
  int pulls = 0;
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
              'language': 'Dart',
            },
        ],
        'exhausted': true,
        'cursor': 'stored',
        'watermark': '2026-12-05T00:00:00Z',
      };
    }
    if (path.startsWith('/updates')) {
      return {'items': [], 'watermark': '2026-12-05T00:00:01Z'};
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
      await tester.drag(
        find.byType(SingleChildScrollView),
        const Offset(0, 500),
      );
      await tester.pump();
      await tester.pump(const Duration(seconds: 1));
      expect(api.pulls, 1);
      await tester.drag(
        find.byType(SingleChildScrollView),
        const Offset(0, 500),
      );
      await tester.pump(const Duration(milliseconds: 300));
      expect(api.pulls, 1);
      api.completion.complete({'done': true, 'sources': []});
      await tester.pump(const Duration(seconds: 1));
      await tester.pumpWidget(const SizedBox.shrink());
    });
  }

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
