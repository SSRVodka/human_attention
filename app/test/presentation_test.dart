import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:human_attention/appearance.dart';
import 'package:human_attention/waterfall.dart';

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  test('appearance survives a new controller and resets locally', () async {
    SharedPreferences.setMockInitialValues({});
    final first = Appearance();
    await first.update(theme: ThemeMode.dark, color: 'Purple');
    final restored = Appearance();
    await restored.restore();
    expect(restored.mode, ThemeMode.dark);
    expect(restored.accent, 'Purple');
    await restored.update(reset: true);
    await first.restore();
    expect(first.mode, ThemeMode.system);
    expect(first.accent, 'Terracotta');
  });

  testWidgets('waterfall uses shortest column and adapts to phone width', (
    tester,
  ) async {
    final heights = [100.0, 200.0, 80.0, 120.0];
    Widget layout(double width) => Directionality(
      textDirection: TextDirection.ltr,
      child: Align(
        alignment: Alignment.topLeft,
        child: SizedBox(
          width: width,
          child: Waterfall(
            children: [
              for (var i = 0; i < heights.length; i++)
                SizedBox(key: ValueKey(i), height: heights[i]),
            ],
          ),
        ),
      ),
    );
    await tester.pumpWidget(layout(740));
    final boxes = [
      for (var i = 0; i < 4; i++) tester.getRect(find.byKey(ValueKey(i))),
    ];
    expect(boxes[0].width, boxes[1].width);
    expect(boxes[1].left, greaterThan(boxes[0].right));
    expect(boxes[2].left, boxes[0].left);
    expect(boxes[2].top, boxes[0].bottom + 16);
    for (var i = 0; i < boxes.length; i++) {
      for (var j = i + 1; j < boxes.length; j++) {
        expect(boxes[i].overlaps(boxes[j]), isFalse);
      }
    }
    await tester.pumpWidget(layout(340));
    expect(tester.getRect(find.byKey(const ValueKey(1))).top, 116);
    expect(tester.getSize(find.byKey(const ValueKey(0))).width, 340);
    expect(tester.takeException(), isNull);
  });
}
