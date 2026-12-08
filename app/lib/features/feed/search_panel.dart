import 'dart:async';
import 'dart:io';

import 'package:material_ui/material_ui.dart';

import '../../data/api.dart';

import '../../data/feed_filters.dart';
import '../../data/models.dart';
import '../../data/repository.dart';
import 'filter_panel.dart';
import 'item_context_menu.dart';
import 'source_identity.dart';

Future<void> showSearchPanel(
  BuildContext context,
  Repository repository,
  FeedFilters filters,
  bool saved,
  ValueChanged<String> onOpen, {
  Duration debounce = defaultSearchDebounce,
}) => showDialog<void>(
  context: context,
  builder: (_) => SearchPanel(
    repository: repository,
    initial: filters,
    saved: saved,
    onOpen: onOpen,
    debounce: debounce,
  ),
);

class SearchPanel extends StatefulWidget {
  const SearchPanel({
    super.key,
    required this.repository,
    required this.initial,
    required this.saved,
    required this.onOpen,
    this.debounce = defaultSearchDebounce,
  });
  final Duration debounce;
  final Repository repository;
  final FeedFilters initial;
  final bool saved;
  final ValueChanged<String> onOpen;
  @override
  State<SearchPanel> createState() => _SearchPanelState();
}

class _SearchPanelState extends State<SearchPanel> {
  final input = TextEditingController();
  late FeedFilters filters = widget.initial;
  late bool saved = widget.saved;
  List<FeedItem> items = [];
  Timer? debounce;
  RequestCancellation? searchRequest;
  int generation = 0;
  bool loading = false, capped = false, indexing = false;
  String? cursor, error;
  @override
  void dispose() {
    generation++;
    searchRequest?.cancel();
    debounce?.cancel();
    input.dispose();
    super.dispose();
  }

  void changed() {
    debounce?.cancel();
    generation++;
    searchRequest?.cancel();
    setState(() {
      items = [];
      cursor = error = null;
      capped = indexing = false;
      loading = input.text.trim().isNotEmpty;
    });
    if (input.text.trim().isNotEmpty) {
      debounce = Timer(widget.debounce, () => search());
    }
  }

  Future<void> search({bool more = false}) async {
    debounce?.cancel();
    final query = input.text.trim();
    if (query.isEmpty) {
      changed();
      return;
    }
    final current = ++generation;
    searchRequest?.cancel();
    final cancellation = searchRequest = RequestCancellation();
    setState(() {
      loading = true;
      error = null;
      if (!more) {
        items = [];
        cursor = null;
      }
    });
    try {
      final response = await widget.repository.search(
        query,
        filters,
        saved,
        cursor: more ? cursor : null,
        cancellation: cancellation,
      );
      if (!mounted || current != generation) return;
      setState(() {
        items.addAll(FeedPage.fromJson(response).items);
        cursor = response['cursor'];
        capped = response['capped'] == true;
        indexing = response['indexing'] == true;
      });
    } catch (e) {
      if (!mounted || current != generation) return;
      setState(
        () => error = e is HttpException
            ? e.message
            : 'Search unavailable. Try again.',
      );
    } finally {
      if (mounted && current == generation) setState(() => loading = false);
    }
  }

  Future<void> editFilters() async {
    final next = await showFilters(context, filters);
    if (next == null || !mounted) return;
    setState(() => filters = next);
    search();
  }

  @override
  Widget build(BuildContext context) {
    final media = MediaQuery.of(context);
    final desktop = media.size.width >= 600;
    final height =
        (media.size.height -
            media.viewInsets.bottom -
            media.padding.vertical -
            32) *
        (desktop ? .8 : 1);
    return Dialog(
      insetPadding: const EdgeInsets.all(16),
      child: SizedBox(
        width: 760,
        height: height.clamp(120, double.infinity),
        child: Padding(
          padding: const EdgeInsets.all(16),
          child: Column(
            children: [
              Row(
                children: [
                  Expanded(
                    child: Text(
                      'Search',
                      style: Theme.of(context).textTheme.titleLarge,
                    ),
                  ),
                  IconButton(
                    tooltip: 'Filters',
                    onPressed: editFilters,
                    icon: Icon(
                      filters.active
                          ? Icons.filter_alt
                          : Icons.filter_alt_outlined,
                    ),
                  ),
                  IconButton(
                    tooltip: 'Close',
                    onPressed: () => Navigator.pop(context),
                    icon: const Icon(Icons.close),
                  ),
                ],
              ),
              TextField(
                controller: input,
                autofocus: true,
                maxLength: 200,
                textInputAction: TextInputAction.search,
                decoration: InputDecoration(
                  hintText: 'Search stored content',
                  counterText: '',
                  prefixIcon: IconButton(
                    tooltip: 'Search',
                    onPressed: () => search(),
                    icon: const Icon(Icons.search),
                  ),
                  suffixIcon: IconButton(
                    tooltip: 'Clear query',
                    icon: const Icon(Icons.clear),
                    onPressed: () {
                      input.clear();
                      changed();
                    },
                  ),
                ),
                onChanged: (_) => changed(),
                onSubmitted: (_) => search(),
              ),
              CheckboxListTile(
                contentPadding: EdgeInsets.zero,
                dense: true,
                title: const Text('Saved only'),
                value: saved,
                onChanged: (v) {
                  setState(() => saved = v!);
                  search();
                },
              ),
              SizedBox(
                height: 4,
                child: loading ? const LinearProgressIndicator() : null,
              ),
              Expanded(
                child: ListView(
                  children: [
                    if (input.text.trim().isEmpty)
                      const Padding(
                        padding: EdgeInsets.all(16),
                        child: Text('Search titles, text, and AI summaries.'),
                      ),
                    if (error != null)
                      Padding(
                        padding: const EdgeInsets.all(12),
                        child: Column(
                          children: [
                            Text(error!),
                            TextButton(
                              onPressed: () => search(more: items.isNotEmpty),
                              child: const Text('Retry'),
                            ),
                          ],
                        ),
                      ),
                    if (indexing)
                      const Padding(
                        padding: EdgeInsets.all(8),
                        child: Text(
                          'Index updating. Search again for recent changes.',
                        ),
                      ),
                    if (capped)
                      const Padding(
                        padding: EdgeInsets.all(8),
                        child: Text(
                          'Showing the first 1,000 matches. Narrow your search.',
                        ),
                      ),
                    if (input.text.trim().isNotEmpty &&
                        !loading &&
                        error == null &&
                        items.isEmpty)
                      const Padding(
                        padding: EdgeInsets.all(16),
                        child: Text('No matching items.'),
                      ),
                    for (final item in items)
                      ItemContextMenu(
                        item: item,
                        child: ListTile(
                          contentPadding: const EdgeInsets.symmetric(
                            vertical: 8,
                          ),
                          leading: Icon(item.sourceIcon),
                          title: Text(
                            item.title,
                            maxLines: 2,
                            overflow: TextOverflow.ellipsis,
                          ),
                          subtitle: Column(
                            crossAxisAlignment: CrossAxisAlignment.start,
                            children: [
                              Text(
                                '${item.sourceLabel}  ${item.sourceDateLabel}',
                                maxLines: 2,
                                overflow: TextOverflow.ellipsis,
                              ),
                              if (item.excerpt.isNotEmpty)
                                Text.rich(
                                  highlight(
                                    item.excerpt,
                                    Theme.of(context).colorScheme,
                                  ),
                                  maxLines: 3,
                                  overflow: TextOverflow.ellipsis,
                                ),
                            ],
                          ),
                          onTap: () => widget.onOpen(item.url),
                        ),
                      ),
                    if (cursor != null)
                      TextButton(
                        onPressed: loading ? null : () => search(more: true),
                        child: const Text('More results'),
                      ),
                  ],
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }
}

TextSpan highlight(String text, ColorScheme colors) {
  final spans = <TextSpan>[];
  var marked = false;
  for (final part in text.split(
    RegExp(r'(?=[\uE000\uE001])|(?<=[\uE000\uE001])'),
  )) {
    if (part == '\uE000') {
      marked = true;
    } else if (part == '\uE001') {
      marked = false;
    } else {
      spans.add(
        TextSpan(
          text: part,
          style: marked
              ? TextStyle(
                  backgroundColor: colors.secondaryContainer,
                  color: colors.onSecondaryContainer,
                  fontWeight: FontWeight.w600,
                )
              : null,
        ),
      );
    }
  }
  return TextSpan(children: spans);
}
