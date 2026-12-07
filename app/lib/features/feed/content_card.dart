import 'package:material_ui/material_ui.dart';

import 'source_identity.dart';
import 'item_context_menu.dart';

import '../../data/models.dart';
import '../media/media.dart';

class ContentCard extends StatelessWidget {
  const ContentCard({
    super.key,
    required this.row,
    this.cardKey,
    required this.thumbnail,
    required this.scroll,
    required this.viewport,
    required this.downloading,
    this.progress,
    required this.onOpen,
    required this.onDownload,
    required this.onFeedback,
    this.onAnalyze,
    this.onRating,
  });
  final FeedItem row;
  final Key? cardKey;
  final String thumbnail;
  final ScrollController scroll;
  final GlobalKey viewport;
  final bool downloading;
  final double? progress;
  final VoidCallback onOpen, onDownload;
  final void Function(String, bool) onFeedback;
  final VoidCallback? onAnalyze;
  final ValueChanged<int>? onRating;
  @override
  Widget build(BuildContext context) {
    final colors = Theme.of(context).colorScheme;
    final image = row.kind == 'image';
    final repo = row.kind == 'repository';
    final literature = row.category == 'literature' || row.source == 'arxiv';
    final dark = Theme.of(context).brightness == Brightness.dark;
    final accent = image
        ? (dark ? const Color(0xff98d5b5) : const Color(0xff3c745b))
        : repo
        ? (dark ? const Color(0xffffb68b) : const Color(0xffa15b30))
        : (dark ? const Color(0xffbfc1ff) : const Color(0xff6262a1));
    final card = Card(
      key: cardKey,
      color: colors.surface,
      clipBehavior: Clip.antiAlias,
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.circular(18),
        side: BorderSide(color: colors.outlineVariant.withValues(alpha: .65)),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          if (image || row.image != null)
            AspectRatio(
              aspectRatio: row.width / row.height,
              child: LazyPreview(
                url: thumbnail,
                controller: scroll,
                viewport: viewport,
              ),
            ),
          Padding(
            padding: const EdgeInsets.fromLTRB(22, 20, 22, 8),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Row(
                  children: [
                    Icon(row.sourceIcon, size: 16, color: accent),
                    const SizedBox(width: 7),
                    Expanded(
                      child: Text(
                        row.sourceLabel,
                        maxLines: 1,
                        overflow: TextOverflow.ellipsis,
                        style: TextStyle(
                          color: accent,
                          fontSize: 11,
                          letterSpacing: 1.5,
                          fontWeight: FontWeight.w700,
                        ),
                      ),
                    ),
                    const SizedBox(width: 8),
                    if (repo)
                      Text(
                        '★ ${row.stars}',
                        style: TextStyle(
                          fontSize: 12,
                          color: colors.onSurfaceVariant,
                        ),
                      ),
                    if (row.recommended || row.relevance != null) ...[
                      if (repo) const SizedBox(width: 8),
                      Text(
                        row.recommended
                            ? 'AI Recommended'
                            : 'Quality ${row.relevance!.round()}/100',
                        style: TextStyle(fontSize: 11, color: colors.primary),
                      ),
                    ],
                  ],
                ),
                const SizedBox(height: 13),
                GestureDetector(
                  onTap: onOpen,
                  child: Text(
                    row.title,
                    maxLines: 3,
                    overflow: TextOverflow.ellipsis,
                    style: TextStyle(
                      fontSize: image ? 19 : 22,
                      height: 1.25,
                      fontWeight: FontWeight.w600,
                      letterSpacing: -.5,
                    ),
                  ),
                ),
                if (row.text.isNotEmpty || row.summary.isNotEmpty)
                  Padding(
                    padding: const EdgeInsets.only(top: 12),
                    child: ExpandableAbstract(
                      text: row.text,
                      label: literature ? 'abstract' : 'description',
                    ),
                  ),
                if (row.summary.isNotEmpty) ...[
                  const Divider(),
                  Text(
                    'AI Summary',
                    style: Theme.of(context).textTheme.labelLarge
                        ?.copyWith(color: colors.onSurfaceVariant),
                  ),
                  const SizedBox(height: 6),
                  ExpandableAbstract(text: row.summary, label: 'summary'),
                ],
                Padding(
                  padding: const EdgeInsets.only(top: 13),
                  child: DefaultTextStyle(
                    style: TextStyle(
                      fontSize: 11,
                      color: colors.onSurfaceVariant,
                    ),
                    child: LayoutBuilder(
                      builder: (context, bounds) => Row(
                        children: [
                          Expanded(
                            child: Text(
                              [
                                if (row.language.isNotEmpty) row.language,
                                row.author,
                              ].where((value) => value.isNotEmpty).join(', '),
                              maxLines: 1,
                              overflow: TextOverflow.ellipsis,
                            ),
                          ),
                          if (!image) ...[
                            const SizedBox(width: 12),
                            ConstrainedBox(
                              constraints: BoxConstraints(
                                maxWidth: bounds.maxWidth * .55,
                              ),
                              child: Tooltip(
                                message: row.sourceDateDetails,
                                child: Text(
                                  row.sourceDateLabel,
                                  textAlign: TextAlign.right,
                                ),
                              ),
                            ),
                          ],
                        ],
                      ),
                    ),
                  ),
                ),
              ],
            ),
          ),
          Padding(
            padding: const EdgeInsets.fromLTRB(12, 0, 10, 8),
            child: SizedBox(
              width: double.infinity,
              child: OverflowBar(
                alignment: MainAxisAlignment.spaceBetween,
                overflowAlignment: OverflowBarAlignment.end,
                children: [
                  TextButton.icon(
                    onPressed: onOpen,
                    icon: const Icon(Icons.north_east, size: 15),
                    label: const Text('Open source'),
                  ),
                  Row(
                    mainAxisSize: MainAxisSize.min,
                    children: [
                      if (image && row.original != null)
                        downloading
                            ? SizedBox(
                                width: 28,
                                height: 28,
                                child: CircularProgressIndicator(
                                  value: progress,
                                  strokeWidth: 2,
                                ),
                              )
                            : IconButton(
                                color: colors.onSurfaceVariant,
                                tooltip: 'Download original',
                                onPressed: onDownload,
                                icon: const Icon(
                                  Icons.download_outlined,
                                  size: 20,
                                ),
                              ),
                      if (row.canAnalyze || row.analysisState == 'pending')
                        IconButton(
                          color: colors.onSurfaceVariant,
                          tooltip: row.analysisState == 'pending'
                              ? 'Generating summary'
                              : 'AI Summary',
                          onPressed: row.analysisState == 'pending'
                              ? null
                              : onAnalyze,
                          icon: Icon(
                            row.analysisState == 'pending'
                                ? Icons.hourglass_top
                                : Icons.auto_awesome_outlined,
                            size: 20,
                          ),
                        ),
                      PopupMenuButton<int>(
                        tooltip: row.rating == null
                            ? 'Rate usefulness'
                            : 'Your rating: ${row.rating}/5',
                        onSelected: onRating,
                        icon: Icon(
                          row.rating == null ? Icons.star_outline : Icons.star,
                          color: row.rating == null
                              ? colors.onSurfaceVariant
                              : colors.primary,
                          size: 20,
                        ),
                        itemBuilder: (_) => [
                          for (var n = 0; n <= 5; n++)
                            PopupMenuItem(value: n, child: Text('$n / 5')),
                        ],
                      ),
                      IconButton(
                        color: row.saved == true
                            ? colors.primary
                            : colors.onSurfaceVariant,
                        key: ValueKey('save-${row.id}'),
                        tooltip: row.saved == true ? 'Unsave' : 'Save',
                        onPressed: () =>
                            onFeedback('saved', !(row.saved == true)),
                        icon: Icon(
                          row.saved == true
                              ? Icons.bookmark
                              : Icons.bookmark_border,
                          size: 21,
                        ),
                      ),
                    ],
                  ),
                ],
              ),
            ),
          ),
        ],
      ),
    );
    return ItemContextMenu(item: row, child: card);
  }
}

class ExpandableAbstract extends StatefulWidget {
  const ExpandableAbstract({
    super.key,
    required this.text,
    this.label = 'abstract',
  });
  final String text, label;
  @override
  State<ExpandableAbstract> createState() => _ExpandableAbstractState();
}

class _ExpandableAbstractState extends State<ExpandableAbstract> {
  bool expanded = false;
  @override
  Widget build(BuildContext context) => LayoutBuilder(
    builder: (context, constraints) {
      final style = TextStyle(
        color: Theme.of(context).colorScheme.onSurfaceVariant,
        height: 1.6,
        fontSize: 14,
      );
      final painter = TextPainter(
        text: TextSpan(text: widget.text, style: style),
        textDirection: Directionality.of(context),
        textScaler: MediaQuery.textScalerOf(context),
        maxLines: 5,
      )..layout(maxWidth: constraints.maxWidth);
      final overflows = painter.didExceedMaxLines;
      painter.dispose();
      return InkWell(
        onTap: overflows ? () => setState(() => expanded = !expanded) : null,
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(
              widget.text,
              maxLines: expanded ? null : 5,
              overflow: expanded ? null : TextOverflow.ellipsis,
              style: style,
            ),
            if (overflows)
              Text(
                expanded
                    ? 'Collapse ${widget.label}'
                    : 'Expand ${widget.label}',
                style: const TextStyle(fontSize: 11),
              ),
          ],
        ),
      );
    },
  );
}
