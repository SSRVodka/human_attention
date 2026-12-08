import 'dart:convert';

import 'package:flutter/scheduler.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:integration_test/integration_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:human_attention/app.dart';

import '../test/feed_controls_test.dart' show StoredFeed;

void main() {
  final binding = IntegrationTestWidgetsFlutterBinding.ensureInitialized();
  binding.framePolicy = LiveTestWidgetsFlutterBindingFramePolicy.fullyLive;
  testWidgets('500-card scrolling and tab restoration', (tester) async {
    await tester.pumpWidget(
      AttentionApp(api: StoredFeed(500, itemsPerDay: 100)),
    );
    await tester.pumpAndSettle();
    final controller = tester
        .widget<CustomScrollView>(find.byType(CustomScrollView))
        .controller!;
    // Let the desktop harness establish its window before warming the layout.
    await tester.runAsync(
      () => Future<void>.delayed(const Duration(seconds: 3)),
    );
    final timings = <FrameTiming>[];
    void collect(List<FrameTiming> frames) => timings.addAll(frames);
    // Warm layout and shaders, then replay the same viewport travel.
    await tester.runAsync(
      () => controller.animateTo(
        4000,
        duration: const Duration(seconds: 2),
        curve: Curves.linear,
      ),
    );
    await tester.runAsync(
      () => controller.animateTo(
        0,
        duration: const Duration(seconds: 2),
        curve: Curves.linear,
      ),
    );
    SchedulerBinding.instance.addTimingsCallback(collect);
    await tester.runAsync(
      () => controller.animateTo(
        8000,
        duration: const Duration(seconds: 5),
        curve: Curves.linear,
      ),
    );
    await tester.runAsync(
      () => controller.animateTo(
        0,
        duration: const Duration(seconds: 5),
        curve: Curves.linear,
      ),
    );
    await tester.runAsync(
      () => Future<void>.delayed(const Duration(milliseconds: 500)),
    );
    SchedulerBinding.instance.removeTimingsCallback(collect);
    final build =
        timings.map((t) => t.buildDuration.inMicroseconds / 1000).toList()
          ..sort();
    final raster =
        timings.map((t) => t.rasterDuration.inMicroseconds / 1000).toList()
          ..sort();
    final hz = tester.view.display.refreshRate;
    final budget = 1000 / hz;
    final slow = timings
        .where(
          (t) =>
              t.buildDuration.inMicroseconds / 1000 > budget ||
              t.rasterDuration.inMicroseconds / 1000 > budget,
        )
        .length;
    // ignore: avoid_print
    print(
      'SCROLL_METRICS ${jsonEncode({'frames': timings.length, 'hz': hz, 'width': tester.view.physicalSize.width, 'height': tester.view.physicalSize.height, 'build_p95_ms': build[(build.length * .95).floor()], 'raster_p95_ms': raster[(raster.length * .95).floor()], 'missed_ratio': slow / timings.length})}',
    );
    controller.jumpTo(3000);
    await tester.pumpAndSettle();
    final offset = controller.offset;
    for (final tab in ['Saved', 'Settings']) {
      await tester.tap(find.text(tab).last);
      await tester.pumpAndSettle();
      await tester.tap(find.text('Discover').last);
      await tester.pumpAndSettle();
      expect(controller.offset, closeTo(offset, 1));
    }
    expect(tester.takeException(), isNull);
    await tester.pumpWidget(const SizedBox.shrink());
  });
}
