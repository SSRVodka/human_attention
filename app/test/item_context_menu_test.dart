import 'package:flutter/gestures.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:human_attention/data/models.dart';
import 'package:human_attention/features/feed/content_card.dart';
import 'package:human_attention/features/feed/item_context_menu.dart';
import 'package:human_attention/features/feed/saved_list.dart';
import 'package:material_ui/material_ui.dart';

void main() {
  testWidgets('absent AI summary disables its copy action', (tester) async {
    await tester.pumpWidget(
      MaterialApp(
        home: Scaffold(
          body: ItemContextMenu(
            item: FeedItem.fromJson({'title': 'Plain story'}),
            child: const Text('Plain story'),
          ),
        ),
      ),
    );
    await tester.longPress(find.text('Plain story'));
    await tester.pumpAndSettle();
    expect(
      tester
          .widget<PopupMenuItem<String>>(
            find.widgetWithText(PopupMenuItem<String>, 'Copy AI summary'),
          )
          .enabled,
      false,
    );
  });
  for (final list in [false, true]) {
    testWidgets('copy and Select on ${list ? 'Saved list' : 'card'}', (
      tester,
    ) async {
      String? copied;
      TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
          .setMockMethodCallHandler(SystemChannels.platform, (call) async {
            if (call.method == 'Clipboard.setData') {
              copied = call.arguments['text'];
            }
            return null;
          });
      addTearDown(
        () => TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
            .setMockMethodCallHandler(SystemChannels.platform, null),
      );
      final scroll = ScrollController();
      addTearDown(scroll.dispose);
      var opened = 0;
      final item = FeedItem.fromJson({
        'id': 'one',
        'title': 'Story',
        'kind': 'article',
        'url': 'https://example.org/story',
        'text': 'Full source text. ' * 50,
        'evaluation': {
          'summary': ['AI summary.'],
        },
      });
      await tester.pumpWidget(
        MaterialApp(
          theme: ThemeData(
            platform: list ? TargetPlatform.linux : TargetPlatform.android,
          ),
          home: Scaffold(
            body: list
                ? SavedList(
                    items: [item],
                    scroll: scroll,
                    onRefresh: () async {},
                    onOpen: (_) => opened++,
                    onUnsave: (_) {},
                  )
                : SingleChildScrollView(
                    controller: scroll,
                    child: ContentCard(
                      row: item,
                      thumbnail: '',
                      scroll: scroll,
                      viewport: GlobalKey(),
                      downloading: false,
                      onOpen: () => opened++,
                      onDownload: () {},
                      onFeedback: (_, _) {},
                    ),
                  ),
          ),
        ),
      );
      for (final entry in {
        'Copy link': item.url,
        'Copy content': '${item.title}\n\n${item.text}',
        'Copy AI summary': item.summary,
      }.entries) {
        await tester.tap(find.text('Story'), buttons: kSecondaryMouseButton);
        await tester.pumpAndSettle();
        await tester.tap(find.text(entry.key));
        await tester.pumpAndSettle();
        expect(copied, entry.value);
        expect(opened, 0);
      }
      final offset = scroll.offset;
      await tester.longPress(find.text('Story'));
      await tester.pumpAndSettle();
      await tester.tap(find.text('Select'));
      await tester.pumpAndSettle();
      expect(find.byType(SelectionArea), findsOneWidget);
      expect(
        find.descendant(
          of: find.byType(SelectionArea),
          matching: find.text(item.text),
        ),
        findsOneWidget,
      );
      final title = find.descendant(
        of: find.byType(SelectionArea),
        matching: find.text('Story'),
      );
      if (list) {
        final rect = tester.getRect(title);
        final mouse = await tester.startGesture(
          rect.centerLeft,
          kind: PointerDeviceKind.mouse,
        );
        await mouse.moveTo(rect.centerRight + const Offset(1, 0));
        await mouse.up();
        await tester.pumpAndSettle();
        await tester.sendKeyDownEvent(LogicalKeyboardKey.controlLeft);
        await tester.sendKeyEvent(LogicalKeyboardKey.keyC);
        await tester.sendKeyUpEvent(LogicalKeyboardKey.controlLeft);
      } else {
        await tester.longPress(title);
        await tester.pumpAndSettle();
        await tester.tap(find.text('Copy').last);
      }
      await tester.pumpAndSettle();
      expect(copied, 'Story');
      await tester.tap(find.text('Close'));
      await tester.pumpAndSettle();
      expect(scroll.offset, offset);
      expect(opened, 0);
      await tester.tap(find.text('Story'));
      expect(opened, 1);
      expect(tester.takeException(), isNull);
    });
  }
}
