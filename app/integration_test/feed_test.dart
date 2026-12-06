import 'package:flutter_test/flutter_test.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:integration_test/integration_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:human_attention/main.dart' as app;
import 'package:human_attention/features/settings/appearance.dart';
import 'package:human_attention/features/feed/timeline_rail.dart';

void main() {
  IntegrationTestWidgetsFlutterBinding.ensureInitialized();
  testWidgets('live feed, saved items, and source settings', (tester) async {
    final preferences = await SharedPreferences.getInstance();
    final before = {
      for (final key in [
        'theme',
        'accent',
        'customAccent',
        'timelineVisible',
        'savedList',
      ])
        key: preferences.get(key),
    };
    addTearDown(() async {
      for (final entry in before.entries) {
        final value = entry.value;
        if (value is String) {
          await preferences.setString(entry.key, value);
        } else if (value is int) {
          await preferences.setInt(entry.key, value);
        } else if (value is bool) {
          await preferences.setBool(entry.key, value);
        } else {
          await preferences.remove(entry.key);
        }
      }
    });
    await app.main();
    for (
      var i = 0;
      i < 30 && find.text('Open source').evaluate().isEmpty;
      i++
    ) {
      await tester.pump(const Duration(milliseconds: 500));
      await Future<void>.delayed(const Duration(milliseconds: 500));
    }
    expect(find.text('Open source'), findsWidgets);
    expect(find.textContaining(RegExp(r'^AI (on|off)$')), findsOneWidget);
    final rail = find.byType(TimelineRail);
    final dropdown = find.byType(DropdownButton<String>);
    final days = rail.evaluate().isNotEmpty
        ? tester.widget<TimelineRail>(rail).days
        : tester
              .widget<DropdownButton<String>>(dropdown)
              .items!
              .map((item) => item.value!)
              .toList();
    if (days.length > 1) {
      final select = rail.evaluate().isNotEmpty
          ? tester.widget<TimelineRail>(rail).onSelect
          : (String day) =>
                tester.widget<DropdownButton<String>>(dropdown).onChanged!(day);
      select(days.last);
      await tester.pump(const Duration(seconds: 1));
      await Future<void>.delayed(const Duration(seconds: 1));
      await tester.pump();
      for (
        var i = 0;
        i < 40 && find.text('Open source').evaluate().isEmpty;
        i++
      ) {
        await tester.pump(const Duration(milliseconds: 250));
        await Future<void>.delayed(const Duration(milliseconds: 250));
      }
      expect(find.text('Open source'), findsWidgets);
      select(days.first);
      await tester.pump(const Duration(seconds: 1));
      await Future<void>.delayed(const Duration(seconds: 1));
      await tester.pump();
    }
    final view = find.byType(CustomScrollView);
    final scroll = tester.widget<CustomScrollView>(view).controller!;
    for (var i = 0; i < 3; i++) {
      final before = scroll.offset;
      await tester.drag(view, const Offset(0, -300));
      await tester.pump(const Duration(milliseconds: 500));
      expect(scroll.offset, greaterThanOrEqualTo(before - 2));
    }
    scroll.jumpTo(0);
    await tester.pump(const Duration(milliseconds: 500));
    final savedKey = tester
        .widget<IconButton>(
          find
              .byWidgetPredicate((w) => w is IconButton && w.tooltip == 'Save')
              .first,
        )
        .key!;
    await tester.ensureVisible(find.byKey(savedKey));
    await tester.pump(const Duration(milliseconds: 300));
    await tester.tap(find.byKey(savedKey));
    await tester.pump(const Duration(seconds: 1));
    await Future<void>.delayed(const Duration(seconds: 1));
    await tester.tap(find.text('Saved').first);
    await tester.pump(const Duration(seconds: 1));
    await Future<void>.delayed(const Duration(seconds: 1));
    await tester.pump();
    expect(find.text('Your saved items.'), findsOneWidget);
    await tester.tap(find.text('List'));
    await tester.pump(const Duration(milliseconds: 500));
    expect(find.byTooltip('Remove bookmark'), findsWidgets);
    await tester.tap(find.text('Cards'));
    await tester.pump(const Duration(milliseconds: 500));
    expect(find.byTooltip('Unsave'), findsWidgets);
    await tester.ensureVisible(find.byKey(savedKey));
    await tester.pump(const Duration(milliseconds: 300));
    await tester.tap(find.byKey(savedKey));
    await tester.pump(const Duration(seconds: 1));
    await tester.tap(find.text('Settings').first);
    await tester.pump(const Duration(seconds: 1));
    await Future<void>.delayed(const Duration(seconds: 1));
    await tester.pump();
    expect(
      find.text('Changes to sources apply to the next refresh.'),
      findsOneWidget,
    );
    expect(find.text('GITHUB'), findsOneWidget);
    expect(find.text('ARXIV'), findsOneWidget);
    expect(find.byType(Switch), findsWidgets);
    await tester.ensureVisible(find.text('Dark'));
    await tester.tap(find.text('Dark'));
    await tester.pump(const Duration(milliseconds: 400));
    await tester.tap(find.text('Purple'));
    await tester.pump(const Duration(milliseconds: 400));
    final restored = Appearance();
    await restored.restore();
    expect(restored.mode, ThemeMode.dark);
    expect(restored.accent, 'Purple');
    expect(
      Theme.of(tester.element(find.text('Appearance'))).brightness,
      Brightness.dark,
    );
    await tester.ensureVisible(find.text('Custom color…'));
    await tester.tap(find.text('Custom color…'));
    await tester.pump(const Duration(milliseconds: 500));
    await tester.enterText(find.byType(TextField), '247D89');
    await tester.tap(find.text('Apply'));
    await tester.pump(const Duration(milliseconds: 500));
    await restored.restore();
    expect(restored.seed, const Color(0xff247d89));
    await tester.tap(find.text('Reset appearance'));
    await tester.pump(const Duration(milliseconds: 400));
    expect(tester.takeException(), isNull);
    await tester.pumpWidget(const SizedBox.shrink());
  });
}
