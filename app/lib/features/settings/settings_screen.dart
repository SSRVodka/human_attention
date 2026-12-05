import 'package:material_ui/material_ui.dart';

import '../../data/models.dart';
import 'appearance.dart';
import 'source_preferences.dart';
import 'settings_controller.dart';

class SettingsScreen extends StatefulWidget {
  const SettingsScreen({
    super.key,
    required this.controller,
    required this.onConnectionChanged,
  });
  final SettingsController controller;
  final Future<void> Function() onConnectionChanged;
  @override
  State<SettingsScreen> createState() => _SettingsScreenState();
}

class _SettingsScreenState extends State<SettingsScreen> {
  ServerStatus? get status => widget.controller.status;
  void message(String text) {
    if (mounted) {
      ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(text)));
    }
  }

  Widget centered(Widget child) => Align(
    alignment: Alignment.topCenter,
    child: ConstrainedBox(
      constraints: const BoxConstraints(maxWidth: 700),
      child: SizedBox(width: double.infinity, child: child),
    ),
  );
  @override
  Widget build(BuildContext context) {
    final list = status?.sources ?? <SourceEntry>[];
    return ListView(
      padding: const EdgeInsets.all(24),
      children: [
        centered(
          Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              const Text(
                'Make room for what matters.',
                style: TextStyle(
                  fontSize: 28,
                  fontWeight: FontWeight.w700,
                  letterSpacing: -.8,
                ),
              ),
              const SizedBox(height: 10),
              const Text(
                'Choose your appearance, sources, and interests. Source changes apply to the next scheduled or manual pull.',
              ),
              const SizedBox(height: 24),
              const AppearanceSettings(),
              Text(
                "Collection: ${status?.timezone ?? '—'} · ${(status?.times ?? []).join(', ')}",
              ),
              const SizedBox(height: 16),
              ...list.map(
                (source) => Padding(
                  padding: const EdgeInsets.only(bottom: 16),
                  child: Card(
                    child: Padding(
                      padding: const EdgeInsets.all(18),
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Row(
                            children: [
                              Expanded(
                                child: Text(
                                  source.config['name'] ??
                                      source.id.toString().toUpperCase(),
                                  style: const TextStyle(
                                    fontWeight: FontWeight.w700,
                                    letterSpacing: 1,
                                  ),
                                ),
                              ),
                              Switch(
                                value: source.config['enabled'],
                                onChanged: (value) => updateSource(source, {
                                  ...source.config,
                                  'enabled': value,
                                }),
                              ),
                            ],
                          ),
                          if (source.config['url'] != null)
                            Text(source.config['url']),
                          Text(
                            source.id == 'wallpaper' &&
                                    source.config['topics'].toString().isEmpty
                                ? 'All categories · random images'
                                : source.config['topics'],
                          ),
                          const SizedBox(height: 8),
                          Text(
                            '${source.count} collected · scheduled or manual pulls',
                            style: const TextStyle(fontSize: 12),
                          ),
                          const SizedBox(height: 6),
                          Text(
                            source.error ??
                                (source.success == null
                                    ? 'Waiting for first collection'
                                    : 'Last collected: ${source.success.toString().replaceFirst('T', ' ').split('.').first}'),
                            style: TextStyle(
                              fontSize: 12,
                              color: source.error == null
                                  ? null
                                  : Theme.of(context).colorScheme.error,
                            ),
                          ),
                          if (source.error != null)
                            Text(
                              'Next retry: ${(source.jobs as List).map((j) => j['due']).join(', ')}',
                              style: const TextStyle(fontSize: 11),
                            ),
                          TextButton(
                            onPressed: () => editSource(source),
                            child: Text(
                              source.config['url'] != null
                                  ? 'Edit subscription'
                                  : 'Edit interests',
                            ),
                          ),
                          if (source.config['url'] != null)
                            TextButton(
                              onPressed: () => removeSubscription(source),
                              child: const Text('Remove subscription'),
                            ),
                        ],
                      ),
                    ),
                  ),
                ),
              ),
              OutlinedButton.icon(
                onPressed: () => editSubscription(),
                icon: const Icon(Icons.rss_feed),
                label: const Text('Add RSS / Atom feed'),
              ),
              const SizedBox(height: 12),
              const Text(
                'MODEL',
                style: TextStyle(fontWeight: FontWeight.w700, letterSpacing: 1),
              ),
              const SizedBox(height: 8),
              Text(
                status?.ai == null || status?.ai == 'off'
                    ? 'AI is off. Discovery uses your source preferences.'
                    : '${status?.ai} · ${status?.pending} pending',
              ),
              const SizedBox(height: 28),
              ListTile(
                contentPadding: EdgeInsets.zero,
                title: const Text('Backend connection'),
                subtitle: Text(widget.controller.repository.base),
                trailing: const Icon(Icons.edit_outlined),
                onTap: editConnection,
              ),
            ],
          ),
        ),
      ],
    );
  }

  Future<void> updateSource(
    SourceEntry source,
    Map<String, dynamic> config,
  ) async {
    try {
      await widget.controller.save(source, config);
    } catch (_) {
      message('Could not update this source.');
    }
  }

  Future<void> editSource(SourceEntry source) async {
    if (source.config['url'] != null) {
      await editSubscription(source);
      return;
    }
    try {
      final options = await widget.controller.options(source);
      if (!mounted) return;
      final config = await showDialog<Map<String, dynamic>>(
        context: context,
        builder: (_) => SourcePreferences(
          source: source.id,
          config: Map<String, dynamic>.from(source.config),
          options: options,
        ),
      );
      if (config != null) await updateSource(source, config);
    } catch (_) {
      message(
        'Could not load source choices. Check the connection and try again.',
      );
    }
  }

  Future<void> editSubscription([SourceEntry? source]) async {
    final config = await showDialog<Map<String, dynamic>>(
      context: context,
      builder: (_) => RssPreferences(
        config: source == null
            ? const {}
            : Map<String, dynamic>.from(source.config),
      ),
    );
    if (config == null) return;
    if (source != null) {
      await updateSource(source, config);
      return;
    }
    try {
      await widget.controller.add(config);
    } catch (_) {
      message(
        'Could not add feed. Check the URL and whether it is already subscribed.',
      );
    }
  }

  Future<void> removeSubscription(SourceEntry source) async {
    try {
      await widget.controller.remove(source);

      message('Subscription removed. Saved articles remain available.');
    } catch (_) {
      message('Could not remove subscription.');
    }
  }

  Future<void> editConnection() async {
    final controller = TextEditingController(
      text: widget.controller.repository.base,
    );
    final accepted = await showDialog<bool>(
      context: context,
      builder: (context) => AlertDialog(
        title: const Text('Backend address'),
        content: TextField(
          controller: controller,
          decoration: const InputDecoration(hintText: 'http://127.0.0.1:8787'),
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(context, false),
            child: const Text('Cancel'),
          ),
          FilledButton(
            onPressed: () => Navigator.pop(context, true),
            child: const Text('Connect'),
          ),
        ],
      ),
    );
    if (accepted == true) {
      final uri = Uri.tryParse(controller.text.trim());
      if (uri != null &&
          ['http', 'https'].contains(uri.scheme) &&
          uri.host.isNotEmpty) {
        widget.controller.repository.base = controller.text.trim().replaceFirst(
          RegExp(r'/+$'),
          '',
        );

        await widget.onConnectionChanged();
      } else {
        message('Enter an HTTP or HTTPS address.');
      }
    }
    controller.dispose();
  }
}
