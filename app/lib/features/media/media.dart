import 'dart:io';

import 'package:flutter/services.dart';
import 'package:material_ui/material_ui.dart';

const _downloads = MethodChannel('human_attention/downloads');

Future<bool> downloadOriginal(
  String url,
  ValueChanged<double?> progress,
) async {
  final directory = await Directory.systemTemp.createTemp(
    'attention-download-',
  );
  final client = HttpClient()..connectionTimeout = const Duration(seconds: 20);
  try {
    final response = await (await client.getUrl(Uri.parse(url)))
        .close()
        .timeout(const Duration(seconds: 30));
    if (response.statusCode != 200) {
      throw const HttpException('Original unavailable');
    }
    final disposition = response.headers.value('content-disposition') ?? '';
    final name =
        RegExp(r'filename="([\w.-]+)"').firstMatch(disposition)?.group(1) ??
        'timeline.image';
    final file = File('${directory.path}/$name');
    final sink = file.openWrite();
    var received = 0;
    try {
      await for (final chunk in response.timeout(const Duration(seconds: 30))) {
        sink.add(chunk);
        received += chunk.length;
        progress(
          response.contentLength > 0 ? received / response.contentLength : null,
        );
      }
    } finally {
      await sink.close();
    }
    return await _downloads.invokeMethod<bool>('save', {
          'path': file.path,
          'name': name,
          'mime':
              response.headers.contentType?.mimeType ??
              'application/octet-stream',
        }) ??
        false;
  } finally {
    client.close(force: true);
    await directory.delete(recursive: true);
  }
}

class LazyPreview extends StatefulWidget {
  const LazyPreview({
    super.key,
    required this.url,
    required this.controller,
    required this.viewport,
  });
  final String url;
  final ScrollController controller;
  final GlobalKey viewport;
  @override
  State<LazyPreview> createState() => _LazyPreviewState();
}

class _LazyPreviewState extends State<LazyPreview> with WidgetsBindingObserver {
  bool visible = false, queued = false;
  int retry = 0;
  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    widget.controller.addListener(schedule);
    schedule();
  }

  @override
  void dispose() {
    widget.controller.removeListener(schedule);
    WidgetsBinding.instance.removeObserver(this);
    super.dispose();
  }

  @override
  void didUpdateWidget(LazyPreview old) {
    super.didUpdateWidget(old);
    if (old.url != widget.url) {
      visible = false;
      retry = 0;
    }
    if (old.controller != widget.controller) {
      old.controller.removeListener(schedule);
      widget.controller.addListener(schedule);
    }
    schedule();
  }

  void schedule() {
    if (visible || queued) return;
    queued = true;
    WidgetsBinding.instance.addPostFrameCallback((_) {
      queued = false;
      check();
    });
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (state == AppLifecycleState.resumed ||
        state == AppLifecycleState.inactive) {
      schedule();
    }
  }

  void check() {
    if (!mounted || visible) return;
    final lifecycle = WidgetsBinding.instance.lifecycleState;
    if (lifecycle == AppLifecycleState.hidden ||
        lifecycle == AppLifecycleState.paused ||
        lifecycle == AppLifecycleState.detached) {
      return;
    }
    final box = context.findRenderObject() as RenderBox?;
    final port =
        widget.viewport.currentContext?.findRenderObject() as RenderBox?;
    if (box == null || port == null || !box.hasSize || !port.hasSize) return;
    final next = (box.localToGlobal(Offset.zero) & box.size).overlaps(
      port.localToGlobal(Offset.zero) & port.size,
    );
    if (next) setState(() => visible = true);
  }

  @override
  Widget build(BuildContext context) {
    if (!visible) return const SizedBox.expand();
    return Image.network(
      '${widget.url}${retry == 0 ? '' : '?retry=true&attempt=$retry'}',
      key: ValueKey(retry),
      fit: BoxFit.cover,
      cacheWidth: 1000,
      loadingBuilder: (context, child, progress) => progress == null
          ? child
          : const Center(child: CircularProgressIndicator(strokeWidth: 2)),
      errorBuilder: (_, error, stack) => Center(
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            const Icon(Icons.broken_image_outlined, size: 32),
            const Text('Preview unavailable'),
            TextButton(
              onPressed: () => setState(() => retry++),
              child: const Text('Retry preview'),
            ),
          ],
        ),
      ),
    );
  }
}
