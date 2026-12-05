import 'dart:convert';

import 'package:flutter/scheduler.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:integration_test/integration_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:human_attention/features/feed/feed_screen.dart';

import '../test/feed_controls_test.dart' show StoredFeed;

void main() {
  final binding = IntegrationTestWidgetsFlutterBinding.ensureInitialized();
  binding.framePolicy = LiveTestWidgetsFlutterBindingFramePolicy.fullyLive;
  testWidgets('500-card scrolling frame timings', (tester) async {
    await tester.pumpWidget(
      MaterialApp(home: FeedScreen(api: StoredFeed(500))),
    );
    await tester.pumpAndSettle();
    final scrollable = find.byType(Scrollable).last;
    final controller = tester.state<ScrollableState>(scrollable).position;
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
    expect(tester.takeException(), isNull);
    await tester.pumpWidget(const SizedBox.shrink());
  });
}
