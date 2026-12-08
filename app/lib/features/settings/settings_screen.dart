import 'package:material_ui/material_ui.dart';

import '../../data/models.dart';
import 'appearance.dart';
import 'keyboard_shortcuts.dart';
import 'collection_preferences.dart';
import 'source_preferences.dart';
import 'subscription_preferences.dart';
import 'settings_controller.dart';

class SettingsScreen extends StatefulWidget {
  const SettingsScreen({
    super.key,
    required this.controller,
    required this.onConnectionChanged,
    this.onRefresh,
    this.shortcuts,
  });
  final SettingsController controller;
  final DesktopBindings? shortcuts;
  final Future<void> Function() onConnectionChanged;
  final Future<void> Function(String)? onRefresh;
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
                'Settings',
                style: TextStyle(
                  fontSize: 28,
                  fontWeight: FontWeight.w700,
                  letterSpacing: -.8,
                ),
              ),
              const SizedBox(height: 10),
              const Text('Changes to sources apply to the next refresh.'),
              const SizedBox(height: 24),
              const AppearanceSettings(),
              if (widget.shortcuts != null &&
                  {
                    TargetPlatform.linux,
                    TargetPlatform.windows,
                    TargetPlatform.macOS,
                  }.contains(Theme.of(context).platform))
                KeyboardShortcutSettings(bindings: widget.shortcuts!),
              Text(
                "Schedule: ${(status?.times ?? []).join(', ')} (${status?.timezone ?? '—'})",
              ),
              const SizedBox(height: 16),
              ...list.where((source) => !source.subscription).map(sourceCard),
              for (final provider in status?.providers ?? <ProviderEntry>[])
                Padding(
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
                                  provider.name,
                                  style: const TextStyle(
                                    fontWeight: FontWeight.w700,
                                  ),
                                ),
                              ),
                              Switch(
                                value: provider.enabled && provider.ready,
                                onChanged: provider.ready
                                    ? (value) => toggleProvider(provider, value)
                                    : null,
                              ),
                            ],
                          ),
                          budgetButton(provider.kind),
                          if (provider.setup != null) Text(provider.setup!),
                          if (!provider.enabled && provider.ready)
                            const Text(
                              'Paused. Your subscriptions and saved articles are kept.',
                            ),
                          ...list
                              .where((source) => source.kind == provider.kind)
                              .map(sourceCard),
                          TextButton.icon(
                            onPressed: () =>
                                editSubscription(kind: provider.kind),
                            icon: const Icon(Icons.add),
                            label: Text('Add ${provider.name} subscription'),
                          ),
                        ],
                      ),
                    ),
                  ),
                ),
              const SizedBox(height: 12),
              const Text(
                'AI',
                style: TextStyle(fontWeight: FontWeight.w700, letterSpacing: 1),
              ),
              const SizedBox(height: 8),
              Text(
                '${aiDescription(status?.ai)}\n${status?.pending ?? 0} tasks pending',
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

  Widget sourceCard(SourceEntry source) {
    final config = source.config;
    final enabled =
        config['subscription_enabled'] ?? config['enabled'] ?? false;
    return Padding(
      padding: const EdgeInsets.only(bottom: 12),
      child: Card(
        child: Padding(
          padding: const EdgeInsets.all(16),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Row(
                children: [
                  Expanded(
                    child: Text(
                      config['name'] ?? source.id.toUpperCase(),
                      style: const TextStyle(fontWeight: FontWeight.w700),
                    ),
                  ),
                  Switch(
                    value: enabled,
                    onChanged: (value) =>
                        updateSource(source, {...config, 'enabled': value}),
                  ),
                ],
              ),
              if (!source.subscription) budgetButton(source.kind),
              if (source.subscription)
                Text(
                  config['url'] == ''
                      ? config['target'] ?? ''
                      : config['url'] ?? '',
                ),
              if (source.kind == 'github' && config['trending'] == true)
                Text(
                  'Trending first (${config['trending_period'] ?? 'daily'})',
                ),
              Text(
                source.kind == 'wallpaper' && (config['topics'] ?? '').isEmpty
                    ? 'Random images from all categories'
                    : config['topics'] ?? '',
              ),
              Text(
                '${source.count} collected',
                style: const TextStyle(fontSize: 12),
              ),
              Text(
                source.error ??
                    (source.success == null
                        ? 'Waiting for first collection'
                        : 'Last collected: ${source.success}'),
                style: TextStyle(
                  fontSize: 12,
                  color: source.error == null
                      ? null
                      : Theme.of(context).colorScheme.error,
                ),
              ),
              Wrap(
                children: [
                  if (widget.onRefresh != null)
                    TextButton.icon(
                      onPressed: config['enabled'] == true
                          ? () => widget.onRefresh!(source.id)
                          : null,
                      icon: const Icon(Icons.refresh, size: 16),
                      label: const Text('Refresh source'),
                    ),
                  TextButton(
                    onPressed: () => editSource(source),
                    child: Text(
                      source.subscription
                          ? 'Edit subscription'
                          : source.kind == 'github'
                          ? 'Edit discovery'
                          : 'Edit interests',
                    ),
                  ),
                  if (source.subscription)
                    TextButton(
                      onPressed: () => removeSubscription(source),
                      child: const Text('Remove subscription'),
                    ),
                ],
              ),
            ],
          ),
        ),
      ),
    );
  }

  Widget budgetButton(String kind) {
    final budget = status?.budgets.where((b) => b.kind == kind).firstOrNull;
    if (budget == null) return const SizedBox.shrink();
    return TextButton.icon(
      icon: const Icon(Icons.tune, size: 16),
      label: Text(
        'Daily: ${budget.scheduledUsed}/${budget.dailyLimit}\nManual refresh: ${budget.manualBatch}',
        textAlign: TextAlign.start,
      ),
      onPressed: () async {
        final body = await showDialog<Map<String, dynamic>>(
          context: context,
          builder: (_) => CollectionPreferences(budget: budget),
        );
        if (body == null) return;
        try {
          await widget.controller.saveBudget(kind, body);
          message('Collection settings saved for all devices.');
        } catch (error) {
          message('Could not save collection settings. $error');
        }
      },
    );
  }

  Future<void> toggleProvider(ProviderEntry provider, bool enabled) async {
    try {
      await widget.controller.setProvider(provider.kind, enabled);
    } catch (_) {
      message('Could not update source. Check your server connection.');
    }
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
    if (source.subscription) {
      await editSubscription(source: source, kind: source.kind);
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

  Future<void> editSubscription({
    SourceEntry? source,
    String kind = 'rss',
  }) async {
    final config = await showDialog<Map<String, dynamic>>(
      context: context,
      builder: (_) => SubscriptionPreferences(
        kind: kind,
        options: status?.subscriptionOptions ?? const {},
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
        'Could not add subscription. Check its fields and whether it already exists.',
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
        await widget.controller.repository.saveConnection(
          controller.text.trim().replaceFirst(RegExp(r'/+$'), ''),
        );

        await widget.onConnectionChanged();
      } else {
        message('Enter an HTTP or HTTPS address.');
      }
    }
    controller.dispose();
  }
}
