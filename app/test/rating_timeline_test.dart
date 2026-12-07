import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:human_attention/features/feed/rating_picker.dart';
import 'package:human_attention/features/feed/timeline_rail.dart';

void main() {
  for (final width in [320.0, 360.0, 412.0]) {
    testWidgets('star picker and timeline at $width with enlarged text', (
      tester,
    ) async {
      tester.view.physicalSize = Size(width, 800);
      tester.view.devicePixelRatio = 1;
      addTearDown(tester.view.resetPhysicalSize);
      addTearDown(tester.view.resetDevicePixelRatio);
      final ratings = <int>[], selected = <String>[];
      await tester.pumpWidget(
        MaterialApp(
          theme: ThemeData(
            platform: width == 320
                ? TargetPlatform.android
                : width == 360
                ? TargetPlatform.linux
                : TargetPlatform.windows,
            brightness: width == 360 ? Brightness.dark : Brightness.light,
          ),
          builder: (context, child) => MediaQuery(
            data: MediaQuery.of(context)
                .copyWith(textScaler: const TextScaler.linear(1.5)),
            child: child!,
          ),
          home: Scaffold(
            body: Column(
              children: [
                RatingPicker(value: 3, onChanged: ratings.add),
                TimelineStrip(
                  days: const [
                    '2027-02-02',
                    '2027-02-01',
                    '2027-01-30',
                    '2026-12-31',
                    '2026-12-30',
                    'Earlier collection',
                  ],
                  selected: '2027-02-02',
                  onSelect: selected.add,
                ),
              ],
            ),
          ),
        ),
      );
      await tester.tap(find.byTooltip('3 stars'));
      await tester.pumpAndSettle();
      expect(find.byType(PopupMenuItem<int>), findsNothing);
      await tester.tap(find.byTooltip('5 stars'));
      await tester.pumpAndSettle();
      expect(ratings, [5]);
      await tester.tap(find.byTooltip('3 stars'));
      await tester.pumpAndSettle();
      await tester.tap(find.text('Cancel'));
      await tester.pumpAndSettle();
      expect(ratings, [5]);
      await tester.tap(find.byTooltip('3 stars'));
      await tester.pumpAndSettle();
      await tester.tap(find.text('0 stars'));
      await tester.pumpAndSettle();
      expect(ratings, [5, 0]);
      final list = find.descendant(
        of: find.byType(TimelineStrip),
        matching: find.byType(ListView),
      );
      final swipe = await tester.startGesture(tester.getCenter(list));
      await swipe.moveBy(const Offset(-20, 0));
      await swipe.moveBy(const Offset(-330, 0));
      await tester.pump(const Duration(milliseconds: 300));
      await swipe.up();
      await tester.pumpAndSettle();
      expect(selected, isEmpty);
      expect(
        tester.widget<Text>(find.byKey(const ValueKey('timeline-year'))).data,
        '2026',
      );
      await tester.tap(find.byTooltip('Choose year'));
      await tester.pumpAndSettle();
      await tester.tap(find.text('2027').last);
      await tester.pumpAndSettle();
      expect(selected, isEmpty);
      expect(find.text('Feb'), findsWidgets);
      await tester.tap(find.byKey(const ValueKey('timeline-2027-02-01')));
      await tester.pumpAndSettle();
      expect(selected, ['2027-02-01']);
      final controller = tester.widget<ListView>(list).controller!;
      controller.jumpTo(controller.position.maxScrollExtent);
      await tester.pumpAndSettle();
      await tester.tap(find.text('Earlier'));
      await tester.pumpAndSettle();
      expect(selected.last, 'Earlier collection');
      expect(tester.takeException(), isNull);
    });
  }
  testWidgets('feed selection follows unless the strip is being dragged', (
    tester,
  ) async {
    var selected = '2027-01-04';
    late StateSetter update;
    await tester.pumpWidget(
      MaterialApp(
        home: Scaffold(
          body: StatefulBuilder(
            builder: (context, setState) {
              update = setState;
              return TimelineStrip(
                days: const [
                  '2027-01-04',
                  '2027-01-03',
                  '2027-01-02',
                  '2027-01-01',
                  '2026-12-31',
                  '2026-12-30',
                ],
                selected: selected,
                onSelect: (_) {},
              );
            },
          ),
        ),
      ),
    );
    await tester.pumpAndSettle();
    final list = find.byType(ListView);
    final controller = tester.widget<ListView>(list).controller!;
    update(() => selected = '2026-12-31');
    await tester.pumpAndSettle();
    expect(
      tester.widget<Text>(find.byKey(const ValueKey('timeline-year'))).data,
      '2026',
    );
    final gesture = await tester.startGesture(tester.getCenter(list));
    await gesture.moveBy(const Offset(30, 0));
    await tester.pump();
    final offset = controller.offset;
    update(() => selected = '2027-01-04');
    await tester.pump();
    expect(controller.offset, offset);
    await gesture.up();
    await tester.pumpAndSettle();
    expect(tester.takeException(), isNull);
  });
}
