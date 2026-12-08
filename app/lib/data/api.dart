import 'dart:convert';
import 'dart:io';
import 'dart:math';

import 'package:shared_preferences/shared_preferences.dart';

class Api {
  String base = const String.fromEnvironment(
    'API_URL',
    defaultValue: 'http://127.0.0.1:8787',
  );
  final HttpClient client = HttpClient()
    ..connectionTimeout = const Duration(seconds: 10);

  Future<void> restoreConnection() async {
    final preferences = await SharedPreferences.getInstance();
    base = preferences.getString('backendUrl') ?? base;
  }

  Future<void> saveConnection(String value) async {
    final preferences = await SharedPreferences.getInstance();
    await preferences.setString('backendUrl', value);
    base = value;
  }

  Future<Map<String, dynamic>> request(
    String path, {
    String method = 'GET',
    Object? body,
  }) async {
    final request = await client.openUrl(method, Uri.parse('$base$path'));
    if (body != null) {
      request.headers.contentType = ContentType.json;
      request.write(jsonEncode(body));
    }
    final response = await request.close().timeout(const Duration(seconds: 30));
    final text = await utf8.decoder.bind(response).join();
    if (response.statusCode >= 400) {
      if ((path == '/search' || path.startsWith('/chat/')) &&
          [400, 404, 409, 410, 503].contains(response.statusCode)) {
        final detail = jsonDecode(text)['detail'];
        if (detail is String) throw HttpException(detail);
      }
      throw HttpException(
        'Request failed (${response.statusCode}). ${response.statusCode == 409
            ? 'Settings changed. Reload and review the latest values.'
            : response.statusCode == 410
            ? 'Refresh your feed.'
            : 'Try again.'}',
      );
    }
    return jsonDecode(text) as Map<String, dynamic>;
  }

  Stream<Map<String, dynamic>> events(String path) async* {
    final streamClient = HttpClient()
      ..connectionTimeout = const Duration(seconds: 10);
    try {
      final request = await streamClient.getUrl(Uri.parse('$base$path'));
      request.headers.set(HttpHeaders.acceptHeader, 'text/event-stream');
      final response = await request.close().timeout(
        const Duration(seconds: 30),
      );
      if (response.statusCode >= 400) {
        throw HttpException(
          'Conversation stream unavailable (${response.statusCode}).',
        );
      }
      await for (final line
          in response
              .transform(utf8.decoder)
              .transform(const LineSplitter())
              .timeout(const Duration(seconds: 30))) {
        if (line == 'event: deleted') {
          yield {'deleted': true};
          return;
        }
        if (line.startsWith('data: ')) {
          yield Map<String, dynamic>.from(jsonDecode(line.substring(6)));
        }
      }
    } finally {
      streamClient.close(force: true);
    }
  }
}

String newRequestId() {
  final random = Random.secure();
  final bytes = List.generate(16, (_) => random.nextInt(256));
  bytes[6] = (bytes[6] & 15) | 64;
  bytes[8] = (bytes[8] & 63) | 128;
  final hex = bytes.map((b) => b.toRadixString(16).padLeft(2, '0')).join();
  return '${hex.substring(0, 8)}-${hex.substring(8, 12)}-${hex.substring(12, 16)}-${hex.substring(16, 20)}-${hex.substring(20)}';
}
