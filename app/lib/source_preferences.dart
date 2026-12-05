import 'package:material_ui/material_ui.dart';

class SourcePreferences extends StatefulWidget {
  const SourcePreferences({
    super.key,
    required this.source,
    required this.config,
    required this.options,
  });
  final String source;
  final Map<String, dynamic> config, options;
  @override
  State<SourcePreferences> createState() => _SourcePreferencesState();
}

class RssPreferences extends StatefulWidget {
  const RssPreferences({super.key, this.config = const {}});
  final Map<String, dynamic> config;
  @override
  State<RssPreferences> createState() => _RssPreferencesState();
}

class _RssPreferencesState extends State<RssPreferences> {
  late final name = TextEditingController(text: widget.config['name'] ?? '');
  late final url = TextEditingController(text: widget.config['url'] ?? '');
  late final topics = TextEditingController(
    text: widget.config['topics'] ?? '',
  );
  @override
  void dispose() {
    name.dispose();
    url.dispose();
    topics.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final uri = Uri.tryParse(url.text.trim());
    final valid =
        name.text.trim().isNotEmpty &&
        uri != null &&
        ['http', 'https'].contains(uri.scheme) &&
        uri.host.isNotEmpty &&
        uri.userInfo.isEmpty;
    return AlertDialog(
      title: Text(
        widget.config.isEmpty ? 'Add RSS / Atom feed' : 'Edit subscription',
      ),
      content: SizedBox(
        width: 440,
        child: SingleChildScrollView(
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              TextField(
                controller: name,
                maxLength: 100,
                decoration: const InputDecoration(labelText: 'Feed name'),
                onChanged: (_) => setState(() {}),
              ),
              TextField(
                controller: url,
                maxLength: 2048,
                keyboardType: TextInputType.url,
                decoration: const InputDecoration(
                  labelText: 'RSS / Atom URL',
                  hintText: 'https://example.org/feed.xml',
                ),
                onChanged: (_) => setState(() {}),
              ),
              TextField(
                controller: topics,
                maxLength: 300,
                maxLines: 2,
                decoration: const InputDecoration(
                  labelText: 'AI interests (optional)',
                  helperText:
                      'Used for AI filtering, not for fetching the feed.',
                ),
              ),
              const SizedBox(height: 12),
              const Text(
                'Collection starts on your next manual refresh or scheduled pull.',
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
          onPressed: valid
              ? () => Navigator.pop(context, <String, dynamic>{
                  'name': name.text.trim(),
                  'url': url.text.trim(),
                  'topics': topics.text.trim(),
                  'enabled': widget.config['enabled'] ?? true,
                })
              : null,
          child: const Text('Save'),
        ),
      ],
    );
  }
}

class _SourcePreferencesState extends State<SourcePreferences> {
  late final text = TextEditingController(text: widget.config['topics']);
  late final search = TextEditingController();
  late final selected = (widget.config['topics'] as String)
      .split(',')
      .map((s) => s.trim())
      .where((s) => s.isNotEmpty)
      .toSet();
  late String category = widget.config['topics'] ?? '';
  late String how = widget.config['category_how'] ?? '';
  late String mode = widget.config['query_mode'] == 'keywords'
      ? 'keywords'
      : selected.every(
          (id) => (widget.options['categories'] as List? ?? []).any(
            (r) => r['id'] == id,
          ),
        )
      ? 'categories'
      : 'keywords';
  @override
  void dispose() {
    text.dispose();
    search.dispose();
    super.dispose();
  }

  Widget menu(
    String label,
    String value,
    List<dynamic> choices,
    ValueChanged<String> change,
  ) => DropdownButtonFormField<String>(
    initialValue: value,
    isExpanded: true,
    decoration: InputDecoration(labelText: label),
    items: [
      const DropdownMenuItem(value: '', child: Text('All')),
      ...choices.map(
        (r) => DropdownMenuItem<String>(value: r['id'], child: Text(r['name'])),
      ),
    ],
    onChanged: (value) {
      if (value != null) setState(() => change(value));
    },
  );

  @override
  Widget build(BuildContext context) {
    final image = widget.source == 'wallpaper';
    final paper = widget.source == 'arxiv';
    final needsKey =
        image &&
        (category.isNotEmpty || how.isNotEmpty) &&
        widget.options['filters_available'] != true;
    final valid = image
        ? !needsKey
        : paper && mode == 'categories'
        ? selected.isNotEmpty
        : text.text.trim().isNotEmpty;
    return AlertDialog(
      title: Text(image ? 'Image preferences' : 'Edit ${widget.source}'),
      content: SizedBox(
        width: 440,
        height: image ? 240 : 370,
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            if (image) ...[
              const Text(
                'Random images from all available Timeline providers.',
              ),
              const SizedBox(height: 12),
              menu(
                'Content type',
                how,
                widget.options['how'],
                (value) => how = value,
              ),
              const SizedBox(height: 12),
              menu(
                'Category',
                category,
                widget.options['what'],
                (value) => category = value,
              ),
              const SizedBox(height: 12),
              if (widget.options['filters_available'] != true)
                Text(
                  'Category filters require a Timeline client key on the server. All categories works without one.',
                  style: TextStyle(
                    fontSize: 12,
                    color: needsKey
                        ? Theme.of(context).colorScheme.error
                        : null,
                  ),
                ),
            ] else ...[
              if (paper)
                SegmentedButton<String>(
                  segments: const [
                    ButtonSegment(
                      value: 'categories',
                      label: Text('Categories'),
                    ),
                    ButtonSegment(value: 'keywords', label: Text('Keywords')),
                  ],
                  selected: {mode},
                  onSelectionChanged: (value) =>
                      setState(() => mode = value.single),
                ),
              const SizedBox(height: 12),
              if (paper && mode == 'categories') ...[
                TextField(
                  controller: search,
                  decoration: const InputDecoration(
                    labelText: 'Find a category',
                    prefixIcon: Icon(Icons.search),
                  ),
                  onChanged: (_) => setState(() {}),
                ),
                Expanded(
                  child: ListView(
                    children: [
                      for (final row in widget.options['categories'] as List)
                        if ('${row['name']} ${row['id']}'
                            .toLowerCase()
                            .contains(search.text.toLowerCase()))
                          CheckboxListTile(
                            dense: true,
                            contentPadding: EdgeInsets.zero,
                            title: Text(row['name']),
                            subtitle: Text(row['id']),
                            value: selected.contains(row['id']),
                            onChanged: (value) => setState(() {
                              if (value == true) {
                                selected.add(row['id']);
                              } else {
                                selected.remove(row['id']);
                              }
                            }),
                          ),
                    ],
                  ),
                ),
              ] else ...[
                TextField(
                  controller: text,
                  maxLines: 2,
                  decoration: InputDecoration(
                    labelText: paper
                        ? 'Keywords, separated by commas'
                        : 'GitHub topic tags, separated by commas',
                  ),
                  onChanged: (_) => setState(() {}),
                ),
                if (!paper)
                  Expanded(
                    child: SingleChildScrollView(
                      child: Wrap(
                        spacing: 6,
                        children: [
                          for (final tag
                              in widget.options['suggestions'] as List)
                            ActionChip(
                              label: Text(tag),
                              onPressed: () => setState(() {
                                final tags =
                                    text.text
                                        .split(',')
                                        .map((s) => s.trim())
                                        .where((s) => s.isNotEmpty)
                                        .toSet()
                                      ..add(tag);
                                text.text = tags.join(', ');
                              }),
                            ),
                        ],
                      ),
                    ),
                  ),
              ],
            ],
          ],
        ),
      ),
      actions: [
        TextButton(
          onPressed: () => Navigator.pop(context),
          child: const Text('Cancel'),
        ),
        FilledButton(
          onPressed: valid
              ? () => Navigator.pop(context, <String, dynamic>{
                  ...widget.config,
                  'topics': image
                      ? category
                      : paper && mode == 'categories'
                      ? selected.join(', ')
                      : text.text.trim(),
                  if (image) 'category_how': how,
                  if (paper) 'query_mode': mode,
                })
              : null,
          child: const Text('Save'),
        ),
      ],
    );
  }
}
