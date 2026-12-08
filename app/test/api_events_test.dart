import 'dart:async';
import 'dart:io';
import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';
import 'package:human_attention/data/api.dart';
import 'package:human_attention/features/chat/chat_controller.dart';
import 'package:shared_preferences/shared_preferences.dart';

void main() {
  for (final headers in [false, true]) {
    for (final cancel in [false, true]) {
      test(
        'JSON request ${cancel ? "cancels" : "times out"} with headers=$headers',
        () async {
          final server = await HttpServer.bind(InternetAddress.loopbackIPv4, 0);
          final api = Api(requestTimeout: const Duration(milliseconds: 150))
            ..base = 'http://127.0.0.1:${server.port}';
          final ready = Completer<void>();
          final requests = server.listen((request) async {
            if (headers) {
              request.response.bufferOutput = false;
              request.response.write('{');
              await request.response.flush();
            }
            ready.complete();
          });
          final cancellation = RequestCancellation();
          final pending = api.request(
            '/search',
            cancellation: cancel ? cancellation : null,
          );
          final checked = expectLater(
            pending,
            throwsA(cancel ? isA<Exception>() : isA<TimeoutException>()),
          );
          try {
            await ready.future.timeout(const Duration(seconds: 2));
            if (cancel) cancellation.cancel();
            await checked.timeout(const Duration(seconds: 2));
          } finally {
            cancellation.cancel();
            api.client.close(force: true);
            await server.close(force: true);
            await requests.cancel();
          }
        },
      );
    }
  }

  test('idle chat stream cancels without waiting for a new snapshot', () async {
    final server = await HttpServer.bind(InternetAddress.loopbackIPv4, 0);
    final api = Api()..base = 'http://127.0.0.1:${server.port}';
    SharedPreferences.setMockInitialValues({});
    final chat = ChatController(api);
    final received = Completer<void>();
    HttpResponse? response;
    Timer? heartbeat;
    final requests = server.listen((request) async {
      if (!request.uri.path.endsWith('/events')) {
        request.response.headers.contentType = ContentType.json;
        request.response.write(
          jsonEncode(switch (request.uri.path) {
            '/chat/status' => {'enabled': true},
            '/chat/sessions' => {'sessions': []},
            _ => {'status': 'complete', 'messages': []},
          }),
        );
        await request.response.close();
        return;
      }
      response = request.response;
      response!.bufferOutput = false;
      response!.headers.contentType = ContentType('text', 'event-stream');
      response!.write('data: {"status":"complete"}\n\n');
      await response!.flush();
      response!.write(': ready\n\n');
      await response!.flush();
      heartbeat = Timer.periodic(const Duration(milliseconds: 20), (_) {
        response!.write(': keepalive\n\n');
        response!.flush().catchError((Object _) {});
      });
    });
    final subscription = api.events('/events').listen((_) {
      if (!received.isCompleted) received.complete();
    });
    try {
      await received.future.timeout(const Duration(seconds: 2));
      await Future<void>.delayed(const Duration(milliseconds: 150));
      await subscription.cancel().timeout(const Duration(seconds: 1));
      heartbeat?.cancel();
      await chat.open();
      await chat.select('one');
      await Future<void>.delayed(const Duration(milliseconds: 150));
      await chat.close().timeout(const Duration(seconds: 1));
      heartbeat?.cancel();
      await chat.open().timeout(const Duration(seconds: 2));
      expect(chat.loading, isFalse);
      expect(chat.error, isNull);
      expect(chat.selected, 'one');
      await chat.close().timeout(const Duration(seconds: 1));
    } finally {
      chat.dispose();
      heartbeat?.cancel();
      response?.write('data: {}\n\n');
      await response?.flush().catchError((Object _) {});
      await server.close(force: true);
      await requests.cancel();
      api.client.close(force: true);
    }
  });

  test('chat stream cancels while waiting for response headers', () async {
    final server = await HttpServer.bind(InternetAddress.loopbackIPv4, 0);
    final api = Api()..base = 'http://127.0.0.1:${server.port}';
    final received = Completer<void>();
    final requests = server.listen((_) => received.complete());
    final subscription = api.events('/events').listen((_) {});
    try {
      await received.future.timeout(const Duration(seconds: 2));
      await subscription.cancel().timeout(const Duration(seconds: 1));
    } finally {
      await server.close(force: true);
      await requests.cancel();
      api.client.close(force: true);
    }
  });
}
