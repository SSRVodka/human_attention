import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:human_attention/data/models.dart';
import 'package:human_attention/features/settings/collection_preferences.dart';
import 'package:human_attention/features/feed/status_badge.dart';

void main() {
  testWidgets('budget editor validates weights and submits shared revision', (
    tester,
  ) async {
    Map<String, dynamic>? saved;
    final budget = CollectionBudget.fromJson({
      'kind': 'rss',
      'revision': 7,
      'daily_limit': 200,
      'manual_batch': 20,
      'scheduled_used': 50,
      'subscriptions': [
        {'id': 'a', 'name': 'Feed A', 'weight': 3, 'enabled': true},
        {'id': 'b', 'name': 'Feed B', 'weight': 1, 'enabled': true},
      ],
    });
    await tester.pumpWidget(
      MaterialApp(
        home: Scaffold(
          body: Builder(
            builder: (context) => TextButton(
              onPressed: () async {
                saved = await showDialog<Map<String, dynamic>>(
                  context: context,
                  builder: (_) => CollectionPreferences(budget: budget),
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
    expect(find.textContaining('75.0% share'), findsOneWidget);
    expect(find.textContaining('Manual refreshes are extra.'), findsOneWidget);
    final fields = find.byType(TextFormField);
    await tester.enterText(fields.at(2), '0');
    await tester.tap(find.text('Save'));
    await tester.pumpAndSettle();
    expect(saved, isNull);
    expect(find.text('Use 1–1000'), findsOneWidget);
    await tester.enterText(fields.at(2), '2');
    await tester.enterText(fields.first, '300');
    await tester.tap(find.text('Save'));
    await tester.pumpAndSettle();
    expect(saved, {
      'revision': 7,
      'daily_limit': 300,
      'manual_batch': 20,
      'weights': {'a': 2, 'b': 1},
    });
  });

  testWidgets(
    'AI badge distinguishes unknown, off, and activity in both themes',
    (tester) async {
      for (final brightness in Brightness.values) {
        for (final state in [
          (null, 'idle', 'Connecting', 'Connecting'),
          ('off', 'idle', 'AI off', 'Scoring: off\nSummaries: off'),
          ('openjev:laya', 'idle', 'AI on', 'Scoring: laya\nSummaries: off'),
          ('off', 'collecting', 'Collecting', 'Scoring: off\nSummaries: off'),
          (
            'openjev:laya',
            'analyzing',
            'Analyzing',
            'Scoring: laya\nSummaries: off',
          ),
          (
            'openjev:laya, general:example',
            'idle',
            'AI on',
            'Scoring: laya\nSummaries: example',
          ),
        ]) {
          await tester.pumpWidget(
            MaterialApp(
              theme: ThemeData(brightness: brightness),
              home: Scaffold(
                body: Center(
                  child: StatusBadge(ai: state.$1, phase: state.$2),
                ),
              ),
            ),
          );
          expect(find.text(state.$3), findsOneWidget);
          expect(
            tester.getSize(find.byType(StatusBadge)).width,
            state.$1 != null && state.$2 == 'idle'
                ? lessThan(110)
                : lessThanOrEqualTo(120),
          );
          expect(
            find.byTooltip('${state.$4}\nActivity: ${state.$2}'),
            findsOneWidget,
          );
          expect(tester.takeException(), isNull);
        }
      }
    },
  );
}
