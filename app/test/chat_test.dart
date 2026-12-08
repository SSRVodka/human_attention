import 'dart:async';
import 'dart:convert';

import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:human_attention/data/api.dart';
import 'package:human_attention/data/feed_filters.dart';
import 'package:human_attention/data/repository.dart';
import 'package:human_attention/features/chat/chat_controller.dart';
import 'package:human_attention/features/feed/feed_screen.dart';

import 'feed_controls_test.dart' show StoredFeed;

import 'package:human_attention/features/chat/chat_panel.dart';
import 'package:human_attention/features/chat/chat_content.dart';
import 'package:human_attention/features/settings/keyboard_shortcuts.dart';

class ChatApi extends Api {
  final updates = StreamController<Map<String, dynamic>>.broadcast();
  final sent = <Map<String, dynamic>>[];
  bool fail = false;
  int listReads = 0;
  @override
  Stream<Map<String, dynamic>> events(String path) => updates.stream;
  @override
  Future<Map<String, dynamic>> request(
    String path, {
    String method = 'GET',
    Object? body,
    RequestCancellation? cancellation,
  }) async {
    if (path == '/chat/status') return {'enabled': true};
    if (path == '/chat/sessions') {
      listReads++;
      return method == 'POST'
          ? {'id': 'one'}
          : {
              'sessions': [
                {'id': 'one', 'title': 'First', 'status': 'complete'},
                {'id': 'two', 'title': 'Second', 'status': 'running'},
              ],
            };
    }
    if (path.endsWith('/messages')) {
      if (method == 'POST') {
        sent.add(Map<String, dynamic>.from(body as Map));
        if (fail) throw Exception('offline');
        return {'accepted': true};
      }
      return {
        'messages': [
          {
            'position': 1,
            'message': {'role': 'assistant', 'content': 'Stored reply'},
          },
        ],
      };
    }
    if (path == '/search') {
      return {
        'items': [
          {'id': 'card', 'title': 'A stored card', 'source': 'rss'},
        ],
      };
    }
    return {
      'id': path.split('/')[3],
      'title': 'First',
      'status': 'complete',
      'activation': 'a',
      'progress': {},
    };
  }
}

class ChatFeed extends StoredFeed {
  ChatFeed() : super(0);
  final chat = ChatApi();
  @override
  Future<Map<String, dynamic>> request(
    String path, {
    String method = 'GET',
    Object? body,
    RequestCancellation? cancellation,
  }) => path == '/status'
      ? Future.value({'sources': [], 'ai': 'general:test'})
      : path.startsWith('/chat/')
      ? chat.request(path, method: method, body: body)
      : super.request(path, method: method, body: body);
  @override
  Stream<Map<String, dynamic>> events(String path) => chat.events(path);
}

void main() {
  setUp(() => SharedPreferences.setMockInitialValues({}));
  test(
    'shortcuts persist and reject conflicts and editing combinations',
    () async {
      final bindings = DesktopBindings();
      await bindings.set(
        'chat',
        const KeyBinding(LogicalKeyboardKey.keyK, control: true, shift: true),
      );
      expect(bindings.validate('search', bindings.values['chat']!), isNotNull);
      expect(
        bindings.validate('chat', const KeyBinding(LogicalKeyboardKey.keyA)),
        isNotNull,
      );
      expect(
        bindings.validate(
          'chat',
          const KeyBinding(LogicalKeyboardKey.keyC, control: true),
        ),
        isNotNull,
      );
      final restored = DesktopBindings();
      await restored.restore();
      expect(restored.values['chat']!.label, 'Ctrl+Shift+K');
      await restored.set('search', null);
      await bindings.restore();
      expect(bindings.values['search'], isNull);
      await bindings.reset();
      expect(bindings.values['search']!.label, 'Ctrl+F');
      restored.dispose();
      bindings.dispose();
    },
  );
  test('drafts are isolated and retries retain their request ID', () async {
    final api = ChatApi(), chat = ChatController(ChatApi());
    chat.dispose();
    final controller = ChatController(api);
    await controller.open();
    await controller.select('one');
    controller.editDraft('First draft');
    controller.draft.references.add({'id': 'card', 'title': 'Card'});
    await controller.select('two');
    controller.editDraft('Second draft');
    await controller.select('one');
    expect(controller.draft.text, 'First draft');
    expect(controller.draft.references.single['id'], 'card');
    api.fail = true;
    await controller.send();
    expect(controller.draft.text, 'First draft');
    api.fail = false;
    await controller.send();
    expect(api.sent.first['request_id'], api.sent.last['request_id']);
    expect(controller.draft.text, '');
    await controller.select('two');
    expect(controller.draft.text, 'Second draft');
    await controller.close();
    controller.dispose();
    await api.updates.close();
  });
  testWidgets(
    'remapped chat shortcut toggles one dialog and preserves editing',
    (tester) async {
      SharedPreferences.setMockInitialValues({
        'desktopShortcuts': jsonEncode({
          'chat': const KeyBinding(LogicalKeyboardKey.keyK, control: true).json,
        }),
      });
      final api = ChatFeed();
      await tester.pumpWidget(
        MaterialApp(
          theme: ThemeData(platform: TargetPlatform.linux),
          home: FeedScreen(api: api),
        ),
      );
      await tester.pumpAndSettle();
      Future<void> key(LogicalKeyboardKey value) async {
        await tester.sendKeyDownEvent(LogicalKeyboardKey.controlLeft);
        await tester.sendKeyEvent(value);
        await tester.sendKeyUpEvent(LogicalKeyboardKey.controlLeft);
        await tester.pumpAndSettle();
      }

      await key(LogicalKeyboardKey.keyJ);
      expect(find.byType(ChatPanel), findsNothing);
      await key(LogicalKeyboardKey.keyK);
      expect(find.byType(ChatPanel), findsOneWidget);
      await key(LogicalKeyboardKey.keyK);
      expect(find.byType(ChatPanel), findsNothing);
      await key(LogicalKeyboardKey.keyK);
      final composer = tester.widget<TextField>(find.byType(TextField));
      expect(composer.minLines, 2);
      expect(composer.maxLines, 6);
      await tester.enterText(find.byType(TextField), 'Draft survives closing');
      await key(LogicalKeyboardKey.keyK);
      expect(find.byType(ChatPanel), findsNothing);
      await key(LogicalKeyboardKey.keyK);
      expect(find.byType(ChatPanel), findsOneWidget);
      expect(
        tester.widget<TextField>(find.byType(TextField)).controller!.text,
        'Draft survives closing',
      );
      await tester.sendKeyEvent(LogicalKeyboardKey.escape);
      await tester.pumpAndSettle();
      expect(find.byType(ChatPanel), findsNothing);
      await tester.pumpWidget(const SizedBox.shrink());
      await api.chat.updates.close();
    },
  );
  testWidgets('general AI disabled hides chat button and shortcut', (
    tester,
  ) async {
    await tester.pumpWidget(
      MaterialApp(
        theme: ThemeData(platform: TargetPlatform.linux),
        home: FeedScreen(api: StoredFeed(0)),
      ),
    );
    await tester.pumpAndSettle();
    expect(find.byTooltip('AI conversation'), findsNothing);
    await tester.sendKeyDownEvent(LogicalKeyboardKey.controlLeft);
    await tester.sendKeyEvent(LogicalKeyboardKey.keyJ);
    await tester.sendKeyUpEvent(LogicalKeyboardKey.controlLeft);
    await tester.pumpAndSettle();
    expect(find.byType(ChatPanel), findsNothing);
    await tester.pumpWidget(const SizedBox.shrink());
  });
  for (final width in [320.0, 360.0, 412.0, 1100.0]) {
    testWidgets('chat references and streaming fit $width with keyboard', (
      tester,
    ) async {
      tester.view.physicalSize = Size(width, 900);
      tester.view.devicePixelRatio = 1;
      addTearDown(tester.view.resetPhysicalSize);
      addTearDown(tester.view.resetDevicePixelRatio);
      addTearDown(tester.view.resetViewInsets);
      final api = ChatApi(), shortcuts = DesktopBindings();
      final chat = ChatController(api);
      await tester.pumpWidget(
        MaterialApp(
          theme: ThemeData(
            platform: width > 600
                ? TargetPlatform.linux
                : TargetPlatform.android,
          ),
          builder: (context, child) => MediaQuery(
            data: MediaQuery.of(context)
                .copyWith(textScaler: const TextScaler.linear(1.5)),
            child: child!,
          ),
          home: ChatPanel(
            controller: chat,
            repository: Repository(api),
            initialFilters: const FeedFilters(),
            debounce: const Duration(milliseconds: 200),
            shortcuts: shortcuts,
            onOpen: (_) {},
          ),
        ),
      );
      await tester.pumpAndSettle();
      unawaited(chat.select('one'));
      await tester.pumpAndSettle();
      tester.view.viewInsets = const FakeViewPadding(bottom: 300);
      await tester.pumpAndSettle();
      IconButton sendButton() => tester.widget<IconButton>(
        find.widgetWithIcon(IconButton, Icons.arrow_upward),
      );
      expect(sendButton().onPressed, isNull);
      await tester.enterText(find.byType(TextField), '   ');
      await tester.pump();
      expect(sendButton().onPressed, isNull);
      final composerBottom = tester.getBottomLeft(find.byType(TextField)).dy;
      await tester.enterText(find.byType(TextField), '#');
      await tester.pumpAndSettle();
      expect(
        tester.getBottomLeft(find.byType(TextField)).dy,
        closeTo(composerBottom, .01),
      );
      await tester.enterText(find.byType(TextField), '#stored');
      await tester.pump(const Duration(milliseconds: 201));
      await tester.pumpAndSettle();
      expect(sendButton().onPressed, isNull);
      expect(find.text('A stored card'), findsOneWidget);
      await tester.ensureVisible(find.text('A stored card'));
      await tester.pumpAndSettle();
      expect(
        tester.getBottomLeft(find.byType(TextField)).dy,
        closeTo(composerBottom, .01),
      );
      expect(
        tester.getBottomLeft(find.text('A stored card')).dy,
        lessThan(tester.getTopLeft(find.byType(TextField)).dy),
      );
      await tester.tap(find.text('A stored card'));
      await tester.pumpAndSettle();
      expect(chat.draft.references.single['id'], 'card');
      expect(find.byType(InputChip), findsOneWidget);
      expect(sendButton().onPressed, isNull);
      await tester.enterText(find.byType(TextField), 'Summarize it');
      await tester.pump();
      expect(sendButton().onPressed, isNotNull);
      await tester.tap(find.byTooltip('Send message'));
      await tester.pumpAndSettle();
      expect(api.sent.single['references'], ['card']);
      expect(api.sent.single['text'], 'Summarize it');
      final reads = api.listReads;
      await tester.pump(const Duration(seconds: 15));
      expect(api.listReads, reads);
      api.updates.addError(Exception('Disconnected'));
      await tester.pump();
      expect(chat.reconnecting, isTrue);
      api.updates.add({
        'status': 'running',
        'activation': 'b',
        'current': [
          {
            'position': 2,
            'message': {
              'role': 'assistant',
              'content': 'Partial output',
              '_status': 'running',
              '_activity': [
                {
                  'id': 'reasoning',
                  'kind': 'thinking',
                  'text': 'Check the source.',
                },
                {
                  'id': 'search',
                  'kind': 'tool',
                  'name': 'deepseek_search',
                  'status': 'running',
                  'arguments': '{"query":"example"}',
                },
              ],
            },
          },
        ],
      });
      await tester.pumpAndSettle();
      expect(
        find.byWidgetPredicate(
          (w) => w is ChatMarkdown && w.text == 'Partial output',
        ),
        findsOneWidget,
      );
      expect(find.text('Web search'), findsOneWidget);
      expect(find.text('Check the source.'), findsNothing);
      final count = chat.messages.length;
      await chat.loadMessages();
      expect(chat.messages.length, count);
      expect(chat.messages.last['message']['content'], 'Partial output');
      expect(chat.reconnecting, isFalse);
      expect(find.byTooltip('Stop reply'), findsOneWidget);
      expect(tester.takeException(), isNull);
      await tester.pumpWidget(const SizedBox.shrink());
      unawaited(chat.close());
      await tester.pump();
      chat.dispose();
      shortcuts.dispose();
      await api.updates.close();
    });
  }
}
