import 'package:material_ui/material_ui.dart';

import '../../data/models.dart';

class CollectionPreferences extends StatefulWidget {
  const CollectionPreferences({super.key, required this.budget});
  final CollectionBudget budget;

  @override
  State<CollectionPreferences> createState() => _CollectionPreferencesState();
}

class _CollectionPreferencesState extends State<CollectionPreferences> {
  final form = GlobalKey<FormState>();
  late final daily = TextEditingController(text: '${widget.budget.dailyLimit}');
  late final manual = TextEditingController(
    text: '${widget.budget.manualBatch}',
  );
  late final weights = {
    for (final sub in widget.budget.subscriptions)
      sub.id: TextEditingController(text: '${sub.weight}'),
  };

  @override
  void dispose() {
    daily.dispose();
    manual.dispose();
    for (final value in weights.values) {
      value.dispose();
    }
    super.dispose();
  }

  Widget number(
    TextEditingController controller,
    String label, {
    bool weight = false,
  }) => TextFormField(
    controller: controller,
    keyboardType: TextInputType.number,
    decoration: InputDecoration(labelText: label),
    onChanged: weight ? (_) => setState(() {}) : null,
    validator: (value) {
      final n = int.tryParse(value ?? '');
      final minimum = weight ? 1 : 0;
      final maximum = weight ? 1000 : 100000;
      return n == null || n < minimum || n > maximum
          ? 'Use $minimum–$maximum'
          : null;
    },
  );

  @override
  Widget build(BuildContext context) {
    final total = widget.budget.subscriptions
        .where((s) => s.enabled)
        .fold<int>(
          0,
          (sum, s) => sum + (int.tryParse(weights[s.id]!.text) ?? 0),
        );
    return AlertDialog(
      title: const Text('Collection settings'),
      content: SizedBox(
        width: 480,
        child: SingleChildScrollView(
          child: Form(
            key: form,
            child: Column(
              mainAxisSize: MainAxisSize.min,
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                const Text(
                  'Shared across your devices. Applies to the next refresh.',
                ),
                number(daily, 'Daily limit'),
                number(manual, 'Per manual refresh'),
                const Padding(
                  padding: EdgeInsets.symmetric(vertical: 16),
                  child: Text('Manual refreshes are extra.'),
                ),
                if (widget.budget.subscriptions.isNotEmpty) ...[
                  const Text('Subscription weights'),
                  const SizedBox(height: 8),
                  const Text(
                    'Weight 2 gets twice the share of weight 1, when enough content is available.',
                  ),
                  const SizedBox(height: 16),
                ],
                for (final sub in widget.budget.subscriptions)
                  Padding(
                    padding: const EdgeInsets.only(bottom: 12),
                    child: Row(
                      children: [
                        Expanded(
                          child: Text(
                            '${sub.name}\n${!sub.enabled
                                ? 'Paused'
                                : total <= 0
                                ? '—'
                                : '${((int.tryParse(weights[sub.id]!.text) ?? 0) * 100 / total).toStringAsFixed(1)}% share'}',
                          ),
                        ),
                        const SizedBox(width: 12),
                        SizedBox(
                          width: 96,
                          child: number(
                            weights[sub.id]!,
                            'Weight',
                            weight: true,
                          ),
                        ),
                      ],
                    ),
                  ),
                if (widget.budget.subscriptions.isEmpty)
                  const Text('New subscriptions start with equal weights.'),
              ],
            ),
          ),
        ),
      ),
      actions: [
        TextButton(
          onPressed: () => Navigator.pop(context),
          child: const Text('Cancel'),
        ),
        FilledButton(
          onPressed: () {
            if (form.currentState!.validate()) {
              Navigator.pop(context, {
                'revision': widget.budget.revision,
                'daily_limit': int.parse(daily.text),
                'manual_batch': int.parse(manual.text),
                'weights': {
                  for (final entry in weights.entries)
                    entry.key: int.parse(entry.value.text),
                },
              });
            }
          },
          child: const Text('Save'),
        ),
      ],
    );
  }
}
