import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:human_attention/features/chat/chat_content.dart';

void main() {
  for (final width in [320.0, 1100.0]) {
    testWidgets(
      'Markdown streaming, selection, links and wide blocks at $width',
      (tester) async {
        tester.view.physicalSize = Size(width, 900);
        tester.view.devicePixelRatio = 1;
        addTearDown(tester.view.resetPhysicalSize);
        addTearDown(tester.view.resetDevicePixelRatio);
        final opened = <String>[];
        final data = ValueNotifier<String>(
          '## Answer\n\n**Useful** [source](https://example.org)\n\n![Preview](https://example.org/image.png)\n\n- First\n- Second\n\n> Evidence\n\n```dart\n',
        );
        await tester.pumpWidget(
          MaterialApp(
            home: Scaffold(
              body: SingleChildScrollView(
                child: ValueListenableBuilder<String>(
                  valueListenable: data,
                  builder: (_, text, _) =>
                      ChatMarkdown(text: text, onOpen: opened.add),
                ),
              ),
            ),
          ),
        );
        await tester.pumpAndSettle();
        expect(tester.takeException(), isNull);
        expect(find.byType(Image), findsNothing);
        await tester.tap(find.text('Preview'));
        expect(opened, ['https://example.org/image.png']);
        data.value +=
            'final longName = "${'x' * 250}";\n```\n\n| A | B | C |\n|---|---|---|\n| ${'wide' * 40} | content | other |';
        await tester.pumpAndSettle();
        expect(tester.takeException(), isNull);
        final horizontal = find.byWidgetPredicate(
          (w) =>
              w is SingleChildScrollView &&
              w.scrollDirection == Axis.horizontal,
        );
        expect(horizontal, findsAtLeastNWidgets(2));
        final selectable = find.byType(EditableText).first;
        expect(selectable, findsOneWidget);
        await tester.longPress(selectable);
        await tester.pumpAndSettle();
        expect(tester.takeException(), isNull);
        await tester.sendKeyEvent(LogicalKeyboardKey.escape);
        await tester.pumpWidget(const SizedBox.shrink());
        data.dispose();
      },
    );
  }

  testWidgets(
    'activity is collapsed, ordered, selectable and exposes sources',
    (tester) async {
      final opened = <String>[];
      await tester.pumpWidget(
        MaterialApp(
          home: Scaffold(
            body: SingleChildScrollView(
              child: ChatActivity(
                key: const ValueKey('session:2'),
                onOpen: opened.add,
                entries: const [
                  {
                    'id': 'reason',
                    'kind': 'thinking',
                    'text': 'Read the **source**.',
                  },
                  {
                    'id': 'tool',
                    'kind': 'tool',
                    'name': 'deepseek_search',
                    'status': 'complete',
                    'arguments': '{"query":"example"}',
                    'result': 'Source excerpt',
                    'sources': ['https://example.org'],
                  },
                ],
              ),
            ),
          ),
        ),
      );
      await tester.pumpAndSettle();
      expect(find.text('Source excerpt'), findsNothing);
      await tester.tap(find.text('Web search'));
      await tester.pumpAndSettle();
      expect(find.text('Source excerpt'), findsOneWidget);
      await tester.tap(find.text('https://example.org'));
      expect(opened, ['https://example.org']);
      await tester.tap(find.text('Thinking'));
      await tester.pumpAndSettle();
      expect(tester.takeException(), isNull);
    },
  );
}
