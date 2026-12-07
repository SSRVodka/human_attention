import 'package:material_ui/material_ui.dart';

class RatingPicker extends StatelessWidget {
  const RatingPicker({super.key, required this.value, required this.onChanged});
  final int? value;
  final ValueChanged<int>? onChanged;

  @override
  Widget build(BuildContext context) {
    final colors = Theme.of(context).colorScheme;
    return IconButton(
      tooltip: value == null ? 'Not rated' : '$value stars',
      icon: Icon(
        value == null ? Icons.star_outline : Icons.star,
        color: value == null ? colors.onSurfaceVariant : colors.primary,
        size: 20,
      ),
      onPressed: onChanged == null
          ? null
          : () async {
              final rating = await showDialog<int>(
                context: context,
                builder: (context) => Dialog(
                  insetPadding: const EdgeInsets.all(16),
                  child: SizedBox(
                    width: 280,
                    child: Padding(
                      padding: const EdgeInsets.all(16),
                      child: Column(
                        mainAxisSize: MainAxisSize.min,
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Text(
                            'Rate usefulness',
                            style: Theme.of(context).textTheme.titleMedium,
                          ),
                          const SizedBox(height: 12),
                          Wrap(
                            children: [
                              for (var n = 1; n <= 5; n++)
                                IconButton(
                                  tooltip: '$n stars',
                                  onPressed: () => Navigator.pop(context, n),
                                  isSelected: value != null && n <= value!,
                                  selectedIcon: const Icon(Icons.star),
                                  icon: const Icon(Icons.star_border),
                                ),
                            ],
                          ),
                          const SizedBox(height: 8),
                          Wrap(
                            alignment: WrapAlignment.spaceBetween,
                            children: [
                              TextButton(
                                onPressed: () => Navigator.pop(context, 0),
                                child: const Text('0 stars'),
                              ),
                              TextButton(
                                onPressed: () => Navigator.pop(context),
                                child: const Text('Cancel'),
                              ),
                            ],
                          ),
                        ],
                      ),
                    ),
                  ),
                ),
              );
              if (rating != null && context.mounted) onChanged?.call(rating);
            },
    );
  }
}
