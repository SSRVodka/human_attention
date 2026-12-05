import 'package:material_ui/material_ui.dart';

import 'app.dart';
import 'features/settings/appearance.dart';

Future<void> main() async {
  WidgetsFlutterBinding.ensureInitialized();
  PaintingBinding.instance.imageCache.maximumSizeBytes = 64 * 1024 * 1024;
  await appearance.restore();
  runApp(const AttentionApp());
}
