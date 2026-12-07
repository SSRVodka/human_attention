import 'dart:convert';
import 'dart:io';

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
      if (path == '/search' && [400, 410, 503].contains(response.statusCode)) {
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
}
