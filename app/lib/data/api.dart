import 'dart:convert';
import 'dart:io';

class Api {
  String base = const String.fromEnvironment(
    'API_URL',
    defaultValue: 'http://127.0.0.1:8787',
  );
  final HttpClient client = HttpClient()
    ..connectionTimeout = const Duration(seconds: 10);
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
