// flutter_markdown_plus still uses Flutter's legacy Material types.
// ignore: deprecated_member_use
import 'package:flutter/material.dart' as material;
import 'package:flutter_markdown_plus/flutter_markdown_plus.dart';
import 'package:material_ui/material_ui.dart';

/// Bridge the renderer's Material theme to the application's material_ui theme.
class ChatMarkdown extends StatelessWidget {
  const ChatMarkdown({super.key, required this.text, required this.onOpen});
  final String text;
  final ValueChanged<String> onOpen;

  void open(String? url) {
    final uri = Uri.tryParse(url ?? '');
    if (uri != null &&
        const {'http', 'https'}.contains(uri.scheme) &&
        uri.host.isNotEmpty) {
      onOpen(uri.toString());
    }
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context), colors = theme.colorScheme;
    final rendererTheme = material.ThemeData(
      brightness: theme.brightness,
      textTheme: material.TextTheme(bodyMedium: theme.textTheme.bodyMedium),
      colorScheme: material.ColorScheme.fromSeed(
        seedColor: colors.primary,
        brightness: theme.brightness,
      ),
    );
    return material.Theme(
      data: rendererTheme,
      child: Localizations.override(
        context: context,
        delegates: const [material.DefaultMaterialLocalizations.delegate],
        child: material.Material(
          type: material.MaterialType.transparency,
          child: MarkdownBody(
            data: text,
            selectable: true,
            contextMenuBuilder: (_, state) =>
                AdaptiveTextSelectionToolbar.editableText(
                  editableTextState: state,
                ),
            onTapLink: (_, href, _) => open(href),
            imageBuilder: (uri, title, alt) => TextButton.icon(
              onPressed: () => open(uri.toString()),
              icon: const Icon(Icons.image_outlined, size: 18),
              label: Text(alt?.isNotEmpty == true ? alt! : 'Open image'),
            ),
            styleSheet: MarkdownStyleSheet.fromTheme(rendererTheme).copyWith(
              p: theme.textTheme.bodyMedium?.copyWith(
                height: 1.5,
                color: colors.onSurface,
              ),
              h1: theme.textTheme.titleLarge,
              h2: theme.textTheme.titleMedium,
              h3: theme.textTheme.titleSmall,
              a: TextStyle(
                color: colors.primary,
                decoration: TextDecoration.underline,
              ),
              code: theme.textTheme.bodySmall?.copyWith(
                fontFamily: 'monospace',
                color: colors.onSurface,
              ),
              codeblockDecoration: BoxDecoration(
                color: colors.surfaceContainerHighest,
                borderRadius: BorderRadius.circular(8),
              ),
              blockquoteDecoration: BoxDecoration(
                border: Border(
                  left: BorderSide(color: colors.outlineVariant, width: 3),
                ),
              ),
              tableColumnWidth: const IntrinsicColumnWidth(),
              tableBody: theme.textTheme.bodySmall,
              tableHead: theme.textTheme.labelLarge,
              tableBorder: TableBorder.all(color: colors.outlineVariant),
            ),
          ),
        ),
      ),
    );
  }
}

class ChatActivity extends StatelessWidget {
  const ChatActivity({super.key, required this.entries, required this.onOpen});
  final List entries;
  final ValueChanged<String> onOpen;

  @override
  Widget build(BuildContext context) {
    final colors = Theme.of(context).colorScheme;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        for (final entry in entries)
          Padding(
            padding: const EdgeInsets.only(bottom: 4),
            child: ExpansionTile(
              key: ValueKey('${key ?? ''}:${entry['id']}'),
              dense: true,
              tilePadding: const EdgeInsets.symmetric(horizontal: 8),
              childrenPadding: const EdgeInsets.fromLTRB(12, 0, 12, 12),
              shape: RoundedRectangleBorder(
                borderRadius: BorderRadius.circular(10),
                side: BorderSide(color: colors.outlineVariant),
              ),
              collapsedShape: RoundedRectangleBorder(
                borderRadius: BorderRadius.circular(10),
              ),
              leading: Icon(
                entry['kind'] == 'thinking'
                    ? Icons.psychology_outlined
                    : entry['kind'] == 'tool'
                    ? Icons.manage_search
                    : Icons.notes_outlined,
                size: 20,
              ),
              title: Text(
                entry['kind'] == 'thinking'
                    ? 'Thinking'
                    : entry['kind'] == 'note'
                    ? 'Note'
                    : toolName(entry['name'] ?? 'Tool'),
                style: Theme.of(context).textTheme.labelLarge,
              ),
              subtitle: entry['kind'] == 'tool'
                  ? Text(
                      toolStatus(entry['status']),
                      style: Theme.of(context).textTheme.labelSmall,
                    )
                  : null,
              children: [
                if (entry['kind'] != 'tool')
                  ChatMarkdown(text: entry['text'] ?? '', onOpen: onOpen)
                else ...[
                  detail(context, 'Arguments', entry['arguments'] ?? ''),
                  if (entry['result'] != null)
                    detail(context, 'Result', entry['result']),
                  for (final url in entry['sources'] ?? [])
                    Align(
                      alignment: Alignment.centerLeft,
                      child: TextButton(
                        onPressed: () => onOpen(url),
                        child: Text(
                          url,
                          maxLines: 2,
                          overflow: TextOverflow.ellipsis,
                        ),
                      ),
                    ),
                ],
              ],
            ),
          ),
      ],
    );
  }

  Widget detail(BuildContext context, String label, String value) => Column(
    crossAxisAlignment: CrossAxisAlignment.stretch,
    children: [
      Padding(
        padding: const EdgeInsets.symmetric(vertical: 8),
        child: Text(label, style: Theme.of(context).textTheme.labelMedium),
      ),
      ConstrainedBox(
        constraints: const BoxConstraints(maxHeight: 240),
        child: SingleChildScrollView(
          child: SelectableText(
            value,
            style: Theme.of(context).textTheme.bodySmall
                ?.copyWith(fontFamily: 'monospace'),
          ),
        ),
      ),
    ],
  );
}

String toolName(String name) => switch (name) {
  'read_card' => 'Read card',
  'deepseek_search' || 'tavily__tavily_search' => 'Web search',
  'local_google_news' => 'Search Google News',
  'local_arxiv' => 'Search arXiv',
  'local_github' => 'Search GitHub',
  _ => name.replaceAll('__', ' / ').replaceAll('_', ' '),
};

String toolStatus(String? status) => switch (status) {
  'running' => 'Running',
  'complete' => 'Completed',
  'failed' => 'Failed',
  'interrupted' => 'Interrupted',
  _ => 'Waiting',
};
