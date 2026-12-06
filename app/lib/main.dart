import 'package:material_ui/material_ui.dart';

import 'app.dart';
import 'data/api.dart';
import 'features/settings/appearance.dart';

Future<void> main() async {
  WidgetsFlutterBinding.ensureInitialized();
  PaintingBinding.instance.imageCache.maximumSizeBytes = 64 * 1024 * 1024;
  await appearance.restore();
  final api = Api();
  await api.restoreConnection();
  runApp(AttentionApp(api: api));
}
