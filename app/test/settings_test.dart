import 'package:flutter_test/flutter_test.dart';
import 'package:human_attention/data/api.dart';
import 'package:human_attention/data/models.dart';
import 'package:human_attention/data/repository.dart';
import 'package:human_attention/features/settings/settings_controller.dart';
import 'package:human_attention/features/settings/settings_screen.dart';
import 'package:human_attention/features/settings/subscription_preferences.dart';
import 'package:material_ui/material_ui.dart';
import 'package:human_attention/features/settings/source_preferences.dart';

class SettingsRepository extends Repository {
  SettingsRepository() : super(Api());
  @override
  Future<ServerStatus> status() async => ServerStatus.fromJson({
    'sources': [],
    'providers': [
      for (final kind in [
        'rss',
        'google_news',
        'telegram',
        'reddit',
        'x',
        'hacker_news',
      ])
        {
          'kind': kind,
          'name': kind,
          'enabled': false,
          'ready': kind != 'x',
          'setup': kind == 'x' ? 'Configure APIFY_TOKEN on the server.' : null,
        },
    ],
  });
}

void main() {
  testWidgets('Hacker News feed menu defaults to Top and saves selection', (
    tester,
  ) async {
    Map<String, dynamic>? saved;
    await tester.pumpWidget(
      MaterialApp(
        home: Builder(
          builder: (context) => Scaffold(
            body: TextButton(
              onPressed: () async {
                saved = await showDialog<Map<String, dynamic>>(
                  context: context,
                  builder: (_) => const SubscriptionPreferences(
                    kind: 'hacker_news',
                    options: {
                      'hacker_news_feeds': {
                        'top': 'Top',
                        'new': 'New',
                        'best': 'Best',
                        'ask': 'Ask HN',
                        'show': 'Show HN',
                      },
                    },
                  ),
                );
              },
              child: const Text('Configure'),
            ),
          ),
        ),
      ),
    );
    await tester.tap(find.text('Configure'));
    await tester.pumpAndSettle();
    expect(find.text('Top'), findsOneWidget);
    expect(find.byType(TextField), findsNWidgets(2));
    await tester.enterText(find.byType(TextField).first, 'My HN');
    await tester.tap(find.text('Top'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Show HN').last);
    await tester.pumpAndSettle();
    await tester.tap(find.text('Save'));
    await tester.pumpAndSettle();
    expect(saved!['target'], 'show');
    expect(saved!['kind'], 'hacker_news');
  });
  testWidgets('GitHub Trending permits empty topics and saves its period', (
    tester,
  ) async {
    Map<String, dynamic>? saved;
    await tester.pumpWidget(
      MaterialApp(
        home: Builder(
          builder: (context) => Scaffold(
            body: TextButton(
              onPressed: () async {
                saved = await showDialog<Map<String, dynamic>>(
                  context: context,
                  builder: (_) => const SourcePreferences(
                    source: 'github',
                    config: {'topics': '', 'enabled': true, 'interval': 600},
                    options: {
                      'suggestions': ['rust'],
                    },
                  ),
                );
              },
              child: const Text('Configure'),
            ),
          ),
        ),
      ),
    );
    await tester.tap(find.text('Configure'));
    await tester.pumpAndSettle();
    expect(
      tester
          .widget<FilledButton>(find.widgetWithText(FilledButton, 'Save'))
          .onPressed,
      isNull,
    );
    await tester.tap(find.text('GitHub Trending'));
    await tester.pumpAndSettle();
    expect(
      tester
          .widget<FilledButton>(find.widgetWithText(FilledButton, 'Save'))
          .onPressed,
      isNotNull,
    );
    await tester.tap(find.text('Daily'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Weekly').last);
    await tester.pumpAndSettle();
    await tester.tap(find.text('Save'));
    await tester.pumpAndSettle();
    expect(saved!['trending'], true);
    expect(saved!['trending_period'], 'weekly');
    expect(saved!['topics'], '');
    expect(tester.takeException(), isNull);
  });

  testWidgets(
    'empty providers remain configurable and missing X credentials disable its switch',
    (tester) async {
      final repository = SettingsRepository();
      final controller = SettingsController(repository);
      addTearDown(controller.dispose);
      addTearDown(repository.dispose);
      await controller.load();
      await tester.pumpWidget(
        MaterialApp(
          home: Scaffold(
            body: SettingsScreen(
              controller: controller,
              onConnectionChanged: () async {},
            ),
          ),
        ),
      );
      for (final kind in [
        'rss',
        'google_news',
        'telegram',
        'reddit',
        'x',
        'hacker_news',
      ]) {
        await tester.ensureVisible(find.text(kind));
        await tester.pumpAndSettle();
        final row = find
            .ancestor(of: find.text(kind), matching: find.byType(Row))
            .first;
        final toggle = tester.widget<Switch>(
          find.descendant(of: row, matching: find.byType(Switch)),
        );
        expect(toggle.value, false);
        expect(toggle.onChanged == null, kind == 'x');
      }
      expect(find.text('Configure APIFY_TOKEN on the server.'), findsOneWidget);
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets(
    'editing a paused Google News subscription retains its individual choice and locale',
    (tester) async {
      Map<String, dynamic>? result;
      await tester.pumpWidget(
        MaterialApp(
          home: Builder(
            builder: (context) => Scaffold(
              body: TextButton(
                onPressed: () async {
                  result = await showDialog<Map<String, dynamic>>(
                    context: context,
                    builder: (_) => const SubscriptionPreferences(
                      kind: 'google_news',
                      config: {
                        'name': 'AI',
                        'target': 'AI chips',
                        'enabled': false,
                        'subscription_enabled': true,
                        'language': 'zh-CN',
                        'country': 'CN',
                      },
                      options: {
                        'languages': {'en': 'English', 'zh-CN': '简体中文'},
                        'countries': {'US': 'United States', 'CN': 'China'},
                      },
                    ),
                  );
                },
                child: const Text('Edit'),
              ),
            ),
          ),
        ),
      );
      await tester.tap(find.text('Edit'));
      await tester.pumpAndSettle();
      expect(find.byType(DropdownButtonFormField<String>), findsNWidgets(2));
      await tester.tap(find.text('Save'));
      await tester.pumpAndSettle();
      expect(result?['enabled'], true);
      expect(result?['language'], 'zh-CN');
      expect(result?['country'], 'CN');
      expect(result?['target'], 'AI chips');
      expect(tester.takeException(), isNull);
    },
  );
}
