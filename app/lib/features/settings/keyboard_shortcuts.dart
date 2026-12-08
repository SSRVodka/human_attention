import 'dart:convert';

import 'package:flutter/services.dart';
import 'package:material_ui/material_ui.dart';
import 'package:shared_preferences/shared_preferences.dart';

class KeyBinding {
  const KeyBinding(
    this.key, {
    this.control = false,
    this.alt = false,
    this.shift = false,
    this.meta = false,
  });
  final LogicalKeyboardKey key;
  final bool control, alt, shift, meta;
  SingleActivator get activator => SingleActivator(
    key,
    control: control,
    alt: alt,
    shift: shift,
    meta: meta,
    includeRepeats: false,
  );
  String get label => [
    if (control) 'Ctrl',
    if (alt) 'Alt',
    if (shift) 'Shift',
    if (meta) 'Meta',
    key.keyLabel,
  ].join('+');
  Map<String, dynamic> get json => {
    'key': key.keyId,
    'control': control,
    'alt': alt,
    'shift': shift,
    'meta': meta,
  };
  factory KeyBinding.fromJson(Map<String, dynamic> value) => KeyBinding(
    LogicalKeyboardKey(value['key']),
    control: value['control'] == true,
    alt: value['alt'] == true,
    shift: value['shift'] == true,
    meta: value['meta'] == true,
  );
}

class DesktopBindings extends ChangeNotifier {
  static const defaults = {
    'search': KeyBinding(LogicalKeyboardKey.keyF, control: true),
    'chat': KeyBinding(LogicalKeyboardKey.keyJ, control: true),
  };
  final values = <String, KeyBinding?>{...defaults};
  bool disposed = false;
  Future<void> restore() async {
    final prefs = await SharedPreferences.getInstance();
    final stored = prefs.getString('desktopShortcuts');
    if (disposed) return;
    if (stored != null) {
      final data = jsonDecode(stored) as Map<String, dynamic>;
      for (final action in defaults.keys) {
        if (data.containsKey(action)) {
          values[action] = data[action] == null
              ? null
              : KeyBinding.fromJson(Map<String, dynamic>.from(data[action]));
        }
      }
    }
    notifyListeners();
  }

  String? validate(String action, KeyBinding binding) {
    if (!binding.control && !binding.alt && !binding.meta) {
      return 'Use Ctrl, Alt, or Meta with a key.';
    }
    if (values.entries.any(
      (e) => e.key != action && e.value?.label == binding.label,
    )) {
      return 'That shortcut is already assigned.';
    }
    if ((binding.control || binding.meta) &&
        !binding.alt &&
        !binding.shift &&
        {
          LogicalKeyboardKey.keyC,
          LogicalKeyboardKey.keyV,
          LogicalKeyboardKey.keyX,
          LogicalKeyboardKey.keyA,
          LogicalKeyboardKey.keyZ,
          LogicalKeyboardKey.keyY,
        }.contains(binding.key)) {
      return 'Keep this combination available for text editing.';
    }
    return null;
  }

  Future<void> set(String action, KeyBinding? value) async {
    if (value != null && validate(action, value) != null) {
      throw ArgumentError(validate(action, value));
    }
    values[action] = value;
    notifyListeners();
    await save();
  }

  Future<void> reset() async {
    values
      ..clear()
      ..addAll(defaults);
    notifyListeners();
    await save();
  }

  Future<void> save() async {
    final prefs = await SharedPreferences.getInstance();
    await prefs.setString(
      'desktopShortcuts',
      jsonEncode(values.map((k, v) => MapEntry(k, v?.json))),
    );
  }

  @override
  void dispose() {
    disposed = true;
    super.dispose();
  }
}

class KeyboardShortcutSettings extends StatelessWidget {
  const KeyboardShortcutSettings({super.key, required this.bindings});
  final DesktopBindings bindings;
  Future<void> record(BuildContext context, String action) async {
    String? error;
    final binding = await showDialog<KeyBinding>(
      context: context,
      builder: (dialogContext) => StatefulBuilder(
        builder: (context, setState) => Focus(
          autofocus: true,
          onKeyEvent: (_, event) {
            if (event is! KeyDownEvent) return KeyEventResult.handled;
            if (event.logicalKey == LogicalKeyboardKey.escape) {
              Navigator.pop(dialogContext);
              return KeyEventResult.handled;
            }
            if ({
              LogicalKeyboardKey.controlLeft,
              LogicalKeyboardKey.controlRight,
              LogicalKeyboardKey.altLeft,
              LogicalKeyboardKey.altRight,
              LogicalKeyboardKey.shiftLeft,
              LogicalKeyboardKey.shiftRight,
              LogicalKeyboardKey.metaLeft,
              LogicalKeyboardKey.metaRight,
            }.contains(event.logicalKey)) {
              return KeyEventResult.handled;
            }
            final keyboard = HardwareKeyboard.instance;
            final value = KeyBinding(
              event.logicalKey,
              control: keyboard.isControlPressed,
              alt: keyboard.isAltPressed,
              shift: keyboard.isShiftPressed,
              meta: keyboard.isMetaPressed,
            );
            final issue = bindings.validate(action, value);
            if (issue == null) {
              Navigator.pop(dialogContext, value);
            } else {
              setState(() => error = issue);
            }
            return KeyEventResult.handled;
          },
          child: AlertDialog(
            title: const Text('Record shortcut'),
            content: Text(
              error ?? 'Press the new key combination. Escape cancels.',
            ),
            actions: [
              TextButton(
                onPressed: () => Navigator.pop(dialogContext),
                child: const Text('Cancel'),
              ),
            ],
          ),
        ),
      ),
    );
    if (binding != null) await bindings.set(action, binding);
  }

  @override
  Widget build(BuildContext context) => ListenableBuilder(
    listenable: bindings,
    builder: (context, _) => Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text(
          'Keyboard shortcuts',
          style: Theme.of(context).textTheme.titleLarge,
        ),
        for (final entry in {
          'search': 'Open search',
          'chat': 'Toggle AI conversation',
        }.entries)
          ListTile(
            contentPadding: EdgeInsets.zero,
            title: Text(entry.value),
            subtitle: Text(bindings.values[entry.key]?.label ?? 'Disabled'),
            onTap: () => record(context, entry.key),
            trailing: IconButton(
              tooltip: 'Disable ${entry.value}',
              onPressed: () => bindings.set(entry.key, null),
              icon: const Icon(Icons.clear),
            ),
          ),
        TextButton(
          onPressed: bindings.reset,
          child: const Text('Reset shortcuts'),
        ),
        const SizedBox(height: 24),
      ],
    ),
  );
}
