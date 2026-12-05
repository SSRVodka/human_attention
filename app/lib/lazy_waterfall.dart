import 'dart:math' as math;

import 'package:flutter/rendering.dart';
import 'package:flutter/widgets.dart';

/// Keep lightweight geometry for all records, but mount only visible cards.
class LazyWaterfall extends StatefulWidget {
  const LazyWaterfall({
    super.key,
    required this.ids,
    required this.controller,
    required this.viewport,
    required this.estimate,
    required this.builder,
    required this.active,
    required this.onGeometryChanged,
  });
  final List<String> ids;
  final ScrollController controller;
  final GlobalKey viewport;
  final double Function(int, double) estimate;
  final Widget Function(int) builder;
  final bool active;
  final VoidCallback onGeometryChanged;
  @override
  State<LazyWaterfall> createState() => LazyWaterfallState();
}

class LazyWaterfallState extends State<LazyWaterfall> {
  final heights = <String, double>{};
  final positions = <String, Rect>{};
  double? globalTop(String id) {
    final rect = positions[id];
    final box = context.findRenderObject() as RenderBox?;
    return rect != null && box != null && box.hasSize
        ? box.localToGlobal(rect.topLeft).dy
        : null;
  }

  double width = 0;
  Rect visible = Rect.zero;
  bool queued = false;
  @override
  void initState() {
    super.initState();
    widget.controller.addListener(update);
  }

  @override
  void didUpdateWidget(LazyWaterfall oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.controller != widget.controller) {
      oldWidget.controller.removeListener(update);
      widget.controller.addListener(update);
    }
    schedule();
  }

  @override
  void dispose() {
    widget.controller.removeListener(update);
    super.dispose();
  }

  void schedule() {
    if (queued) return;
    queued = true;
    WidgetsBinding.instance.addPostFrameCallback((_) {
      queued = false;
      update();
    });
  }

  void update() {
    if (!mounted) return;
    final box = context.findRenderObject() as RenderBox?;
    final port =
        widget.viewport.currentContext?.findRenderObject() as RenderBox?;
    if (box == null || port == null || !box.hasSize || !port.hasSize) return;
    final top = box.globalToLocal(port.localToGlobal(Offset.zero));
    final next = top & port.size;
    if (next != visible) setState(() => visible = next);
  }

  @override
  Widget build(BuildContext context) => LayoutBuilder(
    builder: (context, constraints) {
      final columns = math.max(1, ((constraints.maxWidth + 16) / 360).floor());
      final cardWidth = (constraints.maxWidth - (columns - 1) * 16) / columns;
      // Text scaling changes also invalidate measurements.
      final signature =
          cardWidth + MediaQuery.textScalerOf(context).scale(10000);
      if (width != signature) {
        width = signature;
        heights.clear();
      }
      final bottoms = List<double>.filled(columns, 0);
      final children = <Widget>[];
      positions.clear();
      for (var i = 0; i < widget.ids.length; i++) {
        final id = widget.ids[i];
        final col = bottoms.indexOf(bottoms.reduce(math.min));
        final height = heights.putIfAbsent(
          id,
          () => widget.estimate(i, cardWidth),
        );
        final rect = Rect.fromLTWH(
          col * (cardWidth + 16),
          bottoms[col],
          cardWidth,
          height,
        );
        positions[id] = rect;
        bottoms[col] += height + 16;
        if (widget.active && rect.overlaps(visible)) {
          children.add(
            Positioned(
              key: ValueKey(id),
              left: rect.left,
              top: rect.top,
              width: cardWidth,
              child: _Measure(
                onSize: (size) {
                  if (!mounted ||
                      (heights[id] != null &&
                          (heights[id]! - size.height).abs() < .5)) {
                    return;
                  }
                  setState(() => heights[id] = size.height);
                  widget.onGeometryChanged();
                  schedule();
                },
                child: widget.builder(i),
              ),
            ),
          );
        }
      }
      schedule();
      return SizedBox(
        height: math.max(0, bottoms.reduce(math.max) - 16),
        width: constraints.maxWidth,
        child: Stack(clipBehavior: Clip.none, children: children),
      );
    },
  );
}

class _Measure extends SingleChildRenderObjectWidget {
  const _Measure({required this.onSize, required super.child});
  final ValueChanged<Size> onSize;
  @override
  RenderObject createRenderObject(BuildContext context) => _MeasureBox(onSize);
  @override
  void updateRenderObject(
    BuildContext context,
    covariant _MeasureBox renderObject,
  ) => renderObject.onSize = onSize;
}

class _MeasureBox extends RenderProxyBox {
  _MeasureBox(this.onSize);
  ValueChanged<Size> onSize;
  Size? previous;
  @override
  void performLayout() {
    super.performLayout();
    if (size != previous) {
      previous = size;
      final measured = size;
      WidgetsBinding.instance.addPostFrameCallback((_) {
        if (attached) onSize(measured);
      });
    }
  }
}
