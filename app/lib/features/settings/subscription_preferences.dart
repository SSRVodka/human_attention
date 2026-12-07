import 'package:material_ui/material_ui.dart';

class SubscriptionPreferences extends StatefulWidget {
  const SubscriptionPreferences({
    super.key,
    required this.kind,
    this.config = const {},
    this.options = const {},
  });
  final String kind;
  final Map<String, dynamic> config, options;
  @override
  State<SubscriptionPreferences> createState() =>
      _SubscriptionPreferencesState();
}

class _SubscriptionPreferencesState extends State<SubscriptionPreferences> {
  late final name = TextEditingController(text: widget.config['name'] ?? '');
  late final target = TextEditingController(
    text:
        widget.config[widget.kind == 'rss' ? 'url' : 'target'] ??
        (widget.kind == 'hacker_news' ? 'top' : ''),
  );
  late final topics = TextEditingController(
    text: widget.config['topics'] ?? '',
  );
  late String mode =
      widget.config['mode'] ??
      (widget.kind == 'reddit' ? 'subreddit' : 'account');
  late String language = widget.config['language'] ?? 'en';
  late String country = widget.config['country'] ?? 'US';
  late String sort = widget.config['sort'] ?? 'new';
  late String timeFilter = widget.config['time_filter'] ?? 'day';

  @override
  void dispose() {
    name.dispose();
    target.dispose();
    topics.dispose();
    super.dispose();
  }

  Widget menu(
    String label,
    String value,
    Map<String, dynamic> choices,
    ValueChanged<String> update,
  ) => DropdownButtonFormField<String>(
    initialValue: value,
    decoration: InputDecoration(labelText: label),
    items: choices.entries
        .map(
          (e) =>
              DropdownMenuItem(value: e.key, child: Text(e.value.toString())),
        )
        .toList(),
    onChanged: (value) {
      if (value != null) setState(() => update(value));
    },
  );

  @override
  Widget build(BuildContext context) {
    final rss = widget.kind == 'rss';
    final uri = Uri.tryParse(target.text.trim());
    final valid =
        name.text.trim().isNotEmpty &&
        target.text.trim().isNotEmpty &&
        (!rss ||
            (uri != null &&
                ['http', 'https'].contains(uri.scheme) &&
                uri.host.isNotEmpty &&
                uri.userInfo.isEmpty));
    final label = switch (widget.kind) {
      'rss' => 'RSS / Atom URL',
      'google_news' => 'News search query',
      'telegram' => 'Public channel name or URL',
      'reddit' =>
        mode == 'subreddit' ? 'Subreddit name or URL' : 'User name or URL',
      _ => mode == 'search' ? 'Search query' : 'Account name or URL',
    };
    return AlertDialog(
      title: Text(
        widget.config.isEmpty ? 'Add subscription' : 'Edit subscription',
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
                decoration: const InputDecoration(
                  labelText: 'Subscription name',
                ),
                onChanged: (_) => setState(() {}),
              ),
              if (widget.kind == 'reddit')
                menu('Subscribe to', mode, const {
                  'subreddit': 'Subreddit',
                  'user': 'User',
                }, (v) => mode = v),
              if (widget.kind == 'x')
                menu('Subscribe to', mode, const {
                  'account': 'Account',
                  'search': 'Search',
                }, (v) => mode = v),
              if (widget.kind == 'hacker_news')
                menu(
                  'Feed',
                  target.text,
                  Map<String, dynamic>.from(
                    widget.options['hacker_news_feeds'] ?? {'top': 'Top'},
                  ),
                  (v) => target.text = v,
                )
              else
                TextField(
                  controller: target,
                  maxLength: rss ? 2048 : 300,
                  decoration: InputDecoration(labelText: label),
                  onChanged: (_) => setState(() {}),
                ),
              if (widget.kind == 'google_news') ...[
                menu(
                  'Language',
                  language,
                  Map<String, dynamic>.from(
                    widget.options['languages'] ?? {'en': 'English'},
                  ),
                  (v) => language = v,
                ),
                menu(
                  'Region',
                  country,
                  Map<String, dynamic>.from(
                    widget.options['countries'] ?? {'US': 'United States'},
                  ),
                  (v) => country = v,
                ),
              ],
              if (widget.kind == 'reddit') ...[
                menu('Order', sort, const {
                  'new': 'Newest',
                  'hot': 'Hot',
                  'top': 'Top',
                  'controversial': 'Controversial',
                }, (v) => sort = v),
                if (['top', 'controversial'].contains(sort))
                  menu('Time range', timeFilter, const {
                    'hour': 'Hour',
                    'day': 'Day',
                    'week': 'Week',
                    'month': 'Month',
                    'year': 'Year',
                    'all': 'All time',
                  }, (v) => timeFilter = v),
              ],
              TextField(
                controller: topics,
                maxLength: 300,
                maxLines: 2,
                decoration: const InputDecoration(
                  labelText: 'AI interests (optional)',
                  helperText: 'Guides AI scores and summaries.',
                ),
              ),
              const Text('Starts with the next refresh.'),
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
                  'kind': widget.kind,
                  'name': name.text.trim(),
                  'url': rss ? target.text.trim() : '',
                  'target': rss ? '' : target.text.trim(),
                  'topics': topics.text.trim(),
                  'mode': mode,
                  'language': language,
                  'country': country,
                  'sort': sort,
                  'time_filter': timeFilter,
                  'enabled':
                      widget.config['subscription_enabled'] ??
                      widget.config['enabled'] ??
                      true,
                })
              : null,
          child: const Text('Save'),
        ),
      ],
    );
  }
}
