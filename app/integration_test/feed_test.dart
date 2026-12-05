import 'package:flutter_test/flutter_test.dart';
import 'package:integration_test/integration_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:human_attention/main.dart' as app;

void main() {
  IntegrationTestWidgetsFlutterBinding.ensureInitialized();
  testWidgets('live feed, saved items, and source settings', (tester) async {
    app.main();
    for (
      var i = 0;
      i < 30 && find.text('Open source').evaluate().isEmpty;
      i++
    ) {
      await tester.pump(const Duration(milliseconds: 500));
      await Future<void>.delayed(const Duration(milliseconds: 500));
    }
    expect(find.text('Open source'), findsWidgets);
    expect(find.text('AI off'), findsOneWidget);
    await tester.ensureVisible(find.byTooltip('Save').first);
    await tester.tap(find.byTooltip('Save').first);
    await tester.pump(const Duration(seconds: 1));
    await Future<void>.delayed(const Duration(seconds: 1));
    await tester.tap(find.text('Saved').first);
    await tester.pump(const Duration(seconds: 1));
    await Future<void>.delayed(const Duration(seconds: 1));
    await tester.pump();
    expect(find.text('Worth coming back to.'), findsOneWidget);
    expect(find.byTooltip('Unsave'), findsWidgets);
    await tester.tap(find.byTooltip('Unsave').first);
    await tester.pump(const Duration(seconds: 1));
    await tester.tap(find.text('Sources').first);
    await tester.pump(const Duration(seconds: 1));
    await Future<void>.delayed(const Duration(seconds: 1));
    await tester.pump();
    expect(find.text('Make room for what matters.'), findsOneWidget);
    expect(find.text('GITHUB'), findsOneWidget);
    expect(find.text('ARXIV'), findsOneWidget);
    expect(find.byType(Switch), findsWidgets);
    expect(tester.takeException(), isNull);
    await tester.pumpWidget(const SizedBox.shrink());
  });
}
