import 'package:material_ui/material_ui.dart';

import '../../data/models.dart';

extension SourceIdentity on FeedItem {
  String get sourceLabel => switch (sourceKind) {
    'google_news' => 'Google News',
    'github' => 'GitHub',
    'arxiv' => 'arXiv',
    'wallpaper' => 'Timeline',
    _ => sourceName ?? sourceKind,
  };

  IconData get sourceIcon => switch (sourceKind) {
    'google_news' => Icons.newspaper_outlined,
    'rss' => Icons.rss_feed,
    'telegram' => Icons.send_outlined,
    'reddit' => Icons.forum_outlined,
    'x' => Icons.alternate_email,
    'arxiv' => Icons.science_outlined,
    'github' => Icons.code,
    'wallpaper' => Icons.photo_outlined,
    _ => Icons.article_outlined,
  };
}
