import 'package:material_ui/material_ui.dart';

import 'features/settings/appearance.dart';
import 'features/feed/feed_screen.dart';
import 'data/api.dart';

class AttentionApp extends StatelessWidget {
  const AttentionApp({super.key, this.api});
  final Api? api;
  @override
  Widget build(BuildContext context) {
    ThemeData theme(Brightness brightness) => ThemeData(
      colorScheme: ColorScheme.fromSeed(
        seedColor: appearance.seed,
        brightness: brightness,
      ),
      scaffoldBackgroundColor: brightness == Brightness.light
          ? const Color(0xfff7f5f0)
          : const Color(0xff181a18),
      useMaterial3: true,
      cardTheme: const CardThemeData(elevation: 0, margin: EdgeInsets.zero),
    );
    return ListenableBuilder(
      listenable: appearance,
      builder: (context, _) => MaterialApp(
        title: 'Human Attention',
        themeMode: appearance.mode,
        debugShowCheckedModeBanner: false,
        theme: theme(Brightness.light),
        darkTheme: theme(Brightness.dark),
        home: FeedScreen(api: api),
      ),
    );
  }
}
