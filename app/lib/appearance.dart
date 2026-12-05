import 'package:material_ui/material_ui.dart';
import 'package:shared_preferences/shared_preferences.dart';

class Appearance extends ChangeNotifier {
  ThemeMode mode = ThemeMode.system;
  String accent = 'Terracotta';
  static const accents = {
    'Terracotta': Color(0xffbc5032),
    'Blue': Color(0xff315da8),
    'Green': Color(0xff33734e),
    'Purple': Color(0xff8051a4),
  };
  Future<void> restore() async {
    final prefs = await SharedPreferences.getInstance();
    mode = ThemeMode.values.firstWhere(
      (m) => m.name == prefs.getString('theme'),
      orElse: () => ThemeMode.system,
    );
    final stored = prefs.getString('accent');
    accent = accents.containsKey(stored) ? stored! : 'Terracotta';
    notifyListeners();
  }

  Future<void> update({
    ThemeMode? theme,
    String? color,
    bool reset = false,
  }) async {
    mode = reset ? ThemeMode.system : theme ?? mode;
    accent = reset ? 'Terracotta' : color ?? accent;
    notifyListeners();
    final prefs = await SharedPreferences.getInstance();
    await prefs.setString('theme', mode.name);
    await prefs.setString('accent', accent);
  }
}

final appearance = Appearance();

class AppearanceSettings extends StatelessWidget {
  const AppearanceSettings({super.key});
  @override
  Widget build(BuildContext context) => ListenableBuilder(
    listenable: appearance,
    builder: (context, _) => Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        const Text(
          'Appearance',
          style: TextStyle(fontSize: 20, fontWeight: FontWeight.w700),
        ),
        const SizedBox(height: 12),
        Wrap(
          spacing: 8,
          children: ThemeMode.values
              .map(
                (mode) => ChoiceChip(
                  label: Text(
                    '${mode.name[0].toUpperCase()}${mode.name.substring(1)}',
                  ),
                  selected: appearance.mode == mode,
                  onSelected: (_) => appearance.update(theme: mode),
                ),
              )
              .toList(),
        ),
        const SizedBox(height: 8),
        Wrap(
          spacing: 8,
          children: Appearance.accents.entries
              .map(
                (entry) => ChoiceChip(
                  avatar: CircleAvatar(backgroundColor: entry.value, radius: 7),
                  label: Text(entry.key),
                  selected: appearance.accent == entry.key,
                  onSelected: (_) => appearance.update(color: entry.key),
                ),
              )
              .toList(),
        ),
        TextButton(
          onPressed: () => appearance.update(reset: true),
          child: const Text('Reset appearance'),
        ),
        const SizedBox(height: 24),
      ],
    ),
  );
}
