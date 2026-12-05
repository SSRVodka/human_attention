import 'dart:math' as math;

import 'package:flutter/rendering.dart';
import 'package:flutter/widgets.dart';

/// A day's cards share a width and occupy the shortest available column.
class Waterfall extends MultiChildRenderObjectWidget {
  const Waterfall({super.key, required super.children});
  @override
  RenderObject createRenderObject(BuildContext context) => _WaterfallRender();
}

class _CardParentData extends ContainerBoxParentData<RenderBox> {}

class _WaterfallRender extends RenderBox
    with
        ContainerRenderObjectMixin<
          RenderBox,
          ContainerBoxParentData<RenderBox>
        >,
        RenderBoxContainerDefaultsMixin<
          RenderBox,
          ContainerBoxParentData<RenderBox>
        > {
  @override
  void setupParentData(RenderBox child) {
    if (child.parentData is! ContainerBoxParentData<RenderBox>) {
      child.parentData = _CardParentData();
    }
  }

  @override
  void performLayout() {
    final columns = math.max(1, ((constraints.maxWidth + 16) / 360).floor());
    final width = (constraints.maxWidth - (columns - 1) * 16) / columns;
    final heights = List<double>.filled(columns, 0);
    var child = firstChild;
    while (child != null) {
      final column = heights.indexOf(heights.reduce(math.min));
      child.layout(BoxConstraints.tightFor(width: width), parentUsesSize: true);
      final data = child.parentData! as ContainerBoxParentData<RenderBox>;
      data.offset = Offset(column * (width + 16), heights[column]);
      heights[column] += child.size.height + 16;
      child = data.nextSibling;
    }
    size = constraints.constrain(
      Size(constraints.maxWidth, math.max(0, heights.reduce(math.max) - 16)),
    );
  }

  @override
  void paint(PaintingContext context, Offset offset) =>
      defaultPaint(context, offset);
  @override
  bool hitTestChildren(BoxHitTestResult result, {required Offset position}) =>
      defaultHitTestChildren(result, position: position);
}
