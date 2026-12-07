import 'package:flutter/services.dart';
import 'package:material_ui/material_ui.dart';

import '../../data/models.dart';

class ItemContextMenu extends StatelessWidget {
  const ItemContextMenu({super.key, required this.item, required this.child});
  final FeedItem item;
  final Widget child;

  String get content =>
      [item.title, item.text].where((text) => text.isNotEmpty).join('\n\n');

  Future<void> open(BuildContext context, Offset position) async {
    final overlay =
        Overlay.of(context).context.findRenderObject()! as RenderBox;
    final local = overlay.globalToLocal(position);
    final action = await showMenu<String>(
      context: context,
      position: RelativeRect.fromRect(
        local & Size.zero,
        Offset.zero & overlay.size,
      ),
      items: [
        const PopupMenuItem(value: 'link', child: Text('Copy link')),
        const PopupMenuItem(value: 'content', child: Text('Copy content')),
        PopupMenuItem(
          value: 'summary',
          enabled: item.summary.isNotEmpty,
          child: const Text('Copy AI summary'),
        ),
        const PopupMenuItem(value: 'select', child: Text('Select')),
      ],
    );
    if (action == null || !context.mounted) return;
    if (action == 'select') {
      await showDialog<void>(
        context: context,
        builder: (context) => AlertDialog(
          title: const Text('Select'),
          content: SizedBox(
            width: 640,
            child: SingleChildScrollView(
              child: SelectionArea(
                child: Column(
                  mainAxisSize: MainAxisSize.min,
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                      item.title,
                      style: Theme.of(context).textTheme.titleMedium,
                    ),
                    if (item.text.isNotEmpty) ...[
                      const SizedBox(height: 16),
                      Text(item.text),
                    ],
                    if (item.summary.isNotEmpty) ...[
                      const SizedBox(height: 16),
                      Text(
                        'AI Summary',
                        style: Theme.of(context).textTheme.labelLarge,
                      ),
                      const SizedBox(height: 6),
                      Text(item.summary),
                    ],
                  ],
                ),
              ),
            ),
          ),
          actions: [
            TextButton(
              onPressed: () => Navigator.pop(context),
              child: const Text('Close'),
            ),
          ],
        ),
      );
      return;
    }
    await Clipboard.setData(
      ClipboardData(
        text: switch (action) {
          'link' => item.url,
          'summary' => item.summary,
          _ => content,
        },
      ),
    );
    if (context.mounted) {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text('Copied'), duration: Duration(seconds: 2)),
      );
    }
  }

  @override
  Widget build(BuildContext context) => GestureDetector(
    behavior: HitTestBehavior.translucent,
    onSecondaryTapDown: (details) => open(context, details.globalPosition),
    onLongPressStart: (details) => open(context, details.globalPosition),
    child: child,
  );
}
