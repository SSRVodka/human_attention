import 'package:material_ui/material_ui.dart';
import 'package:shared_preferences/shared_preferences.dart';

class Appearance extends ChangeNotifier {
  ThemeMode mode = ThemeMode.system;
  String accent = 'Terracotta';
  Color? custom;
  bool timelineVisible = true;
  bool savedList = false;
  Color get seed => accent == 'Custom' ? custom! : accents[accent]!;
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
    timelineVisible = prefs.getBool('timelineVisible') ?? true;
    savedList = prefs.getBool('savedList') ?? false;
    final stored = prefs.getString('accent');
    final rgb = prefs.getInt('customAccent');
    custom = rgb == null ? null : Color(0xff000000 | (rgb & 0xffffff));
    accent = stored == 'Custom' && custom != null
        ? 'Custom'
        : accents.containsKey(stored)
        ? stored!
        : 'Terracotta';
    notifyListeners();
  }

  Future<void> updateTimeline(bool visible) async {
    timelineVisible = visible;
    notifyListeners();
    final prefs = await SharedPreferences.getInstance();
    await prefs.setBool('timelineVisible', visible);
  }

  Future<void> updateSavedList(bool value) async {
    savedList = value;
    notifyListeners();
    final prefs = await SharedPreferences.getInstance();
    await prefs.setBool('savedList', value);
  }

  Future<void> update({
    ThemeMode? theme,
    String? color,
    Color? customColor,
    bool reset = false,
  }) async {
    mode = reset ? ThemeMode.system : theme ?? mode;
    if (customColor != null) custom = customColor.withValues(alpha: 1);
    accent = reset
        ? 'Terracotta'
        : customColor != null
        ? 'Custom'
        : color ?? accent;
    notifyListeners();
    final prefs = await SharedPreferences.getInstance();
    await prefs.setString('theme', mode.name);
    await prefs.setString('accent', accent);
    if (custom != null) {
      await prefs.setInt('customAccent', custom!.toARGB32() & 0xffffff);
    }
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
        TextButton.icon(
          icon: const Icon(Icons.palette_outlined),
          label: Text(
            appearance.accent == 'Custom'
                ? 'Custom #${colorHex(appearance.seed)}'
                : 'Custom color…',
          ),
          onPressed: () async {
            final color = await showDialog<Color>(
              context: context,
              builder: (_) => AccentPicker(initial: appearance.seed),
            );
            if (color != null) await appearance.update(customColor: color);
          },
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

String colorHex(Color color) => (color.toARGB32() & 0xffffff)
    .toRadixString(16)
    .padLeft(6, '0')
    .toUpperCase();

class AccentPicker extends StatefulWidget {
  const AccentPicker({super.key, required this.initial});
  final Color initial;
  @override
  State<AccentPicker> createState() => _AccentPickerState();
}

class _AccentPickerState extends State<AccentPicker> {
  late HSVColor hsv = HSVColor.fromColor(widget.initial);
  late final hex = TextEditingController(text: colorHex(widget.initial));
  String? error;
  @override
  void dispose() {
    hex.dispose();
    super.dispose();
  }

  void choose(HSVColor color) => setState(() {
    hsv = color;
    hex.text = colorHex(color.toColor());
    error = null;
  });
  @override
  Widget build(BuildContext context) => AlertDialog(
    title: const Text('Custom accent'),
    content: SizedBox(
      width: 340,
      child: SingleChildScrollView(
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            LayoutBuilder(
              builder: (context, constraints) {
                void select(Offset point) => choose(
                  hsv
                      .withSaturation(
                        (point.dx / constraints.maxWidth).clamp(0.0, 1.0),
                      )
                      .withValue((1 - point.dy / 160).clamp(0.0, 1.0)),
                );
                return Semantics(
                  label: 'Saturation and brightness palette',
                  child: GestureDetector(
                    key: const ValueKey('accentPalette'),
                    onPanDown: (d) => select(d.localPosition),
                    onPanUpdate: (d) => select(d.localPosition),
                    child: SizedBox(
                      height: 160,
                      child: Stack(
                        children: [
                          Positioned.fill(
                            child: DecoratedBox(
                              decoration: BoxDecoration(
                                gradient: LinearGradient(
                                  colors: [
                                    Colors.white,
                                    HSVColor.fromAHSV(
                                      1,
                                      hsv.hue,
                                      1,
                                      1,
                                    ).toColor(),
                                  ],
                                ),
                              ),
                            ),
                          ),
                          const Positioned.fill(
                            child: DecoratedBox(
                              decoration: BoxDecoration(
                                gradient: LinearGradient(
                                  begin: Alignment.topCenter,
                                  end: Alignment.bottomCenter,
                                  colors: [Colors.transparent, Colors.black],
                                ),
                              ),
                            ),
                          ),
                          Positioned(
                            left: (hsv.saturation * constraints.maxWidth - 7)
                                .clamp(0, constraints.maxWidth - 14),
                            top: ((1 - hsv.value) * 160 - 7).clamp(0, 146),
                            child: Container(
                              width: 14,
                              height: 14,
                              decoration: BoxDecoration(
                                shape: BoxShape.circle,
                                border: Border.all(
                                  color: Colors.white,
                                  width: 2,
                                ),
                                boxShadow: const [
                                  BoxShadow(
                                    color: Colors.black54,
                                    blurRadius: 2,
                                  ),
                                ],
                              ),
                            ),
                          ),
                        ],
                      ),
                    ),
                  ),
                );
              },
            ),
            Slider(
              value: hsv.hue,
              min: 0,
              max: 360,
              label: 'Hue ${hsv.hue.round()}°',
              activeColor: HSVColor.fromAHSV(1, hsv.hue, 1, 1).toColor(),
              semanticFormatterCallback: (v) => 'Hue ${v.round()} degrees',
              onChanged: (v) => choose(hsv.withHue(v)),
            ),
            TextField(
              controller: hex,
              decoration: InputDecoration(
                labelText: 'HEX color',
                prefixText: '#',
                errorText: error,
              ),
              onChanged: (value) {
                final text = value.trim().replaceFirst('#', '');
                setState(() {
                  error = RegExp(r'^[0-9a-fA-F]{6}$').hasMatch(text)
                      ? null
                      : 'Enter six hexadecimal digits';
                  if (error == null) {
                    hsv = HSVColor.fromColor(
                      Color(0xff000000 | int.parse(text, radix: 16)),
                    );
                  }
                });
              },
            ),
            const SizedBox(height: 16),
            Row(
              children: [
                for (final brightness in Brightness.values)
                  Expanded(
                    child: Padding(
                      padding: const EdgeInsets.all(3),
                      child: Builder(
                        builder: (context) {
                          final scheme = ColorScheme.fromSeed(
                            seedColor: hsv.toColor(),
                            brightness: brightness,
                          );
                          return Container(
                            padding: const EdgeInsets.all(12),
                            decoration: BoxDecoration(
                              color: scheme.surface,
                              borderRadius: BorderRadius.circular(12),
                              border: Border.all(color: scheme.outlineVariant),
                            ),
                            child: Column(
                              children: [
                                Text(
                                  brightness == Brightness.light
                                      ? 'Light preview'
                                      : 'Dark preview',
                                  style: TextStyle(color: scheme.onSurface),
                                ),
                                const SizedBox(height: 10),
                                Container(
                                  padding: const EdgeInsets.symmetric(
                                    horizontal: 12,
                                    vertical: 8,
                                  ),
                                  decoration: BoxDecoration(
                                    color: scheme.primary,
                                    borderRadius: BorderRadius.circular(20),
                                  ),
                                  child: Text(
                                    'Discover',
                                    style: TextStyle(color: scheme.onPrimary),
                                  ),
                                ),
                              ],
                            ),
                          );
                        },
                      ),
                    ),
                  ),
              ],
            ),
          ],
        ),
      ),
    ),
    actions: [
      TextButton(
        onPressed: () => Navigator.pop(context),
        child: const Text('Cancel'),
      ),
      FilledButton(
        onPressed: error == null
            ? () => Navigator.pop(context, hsv.toColor())
            : null,
        child: const Text('Apply'),
      ),
    ],
  );
}
