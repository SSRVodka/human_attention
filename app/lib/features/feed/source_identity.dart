import 'package:material_ui/material_ui.dart';

import '../../data/models.dart';

const sourceTypes = {
  'github': 'GitHub',
  'arxiv': 'arXiv',
  'wallpaper': 'Timeline',
  'rss': 'RSS/Atom',
  'google_news': 'Google News',
  'hacker_news': 'Hacker News',
  'telegram': 'Telegram',
  'reddit': 'Reddit',
  'x': 'X',
};

IconData sourceTypeIcon(String kind) => switch (kind) {
  'google_news' => Icons.newspaper_outlined,
  'rss' => Icons.rss_feed,
  'hacker_news' => Icons.local_fire_department_outlined,
  'telegram' => Icons.send_outlined,
  'reddit' => Icons.forum_outlined,
  'x' => Icons.alternate_email,
  'arxiv' => Icons.science_outlined,
  'github' => Icons.code,
  'wallpaper' => Icons.photo_outlined,
  _ => Icons.article_outlined,
};

extension SourceIdentity on FeedItem {
  String get sourceLabel => switch (sourceKind) {
    'google_news' => 'Google News',
    'github' => 'GitHub',
    'hacker_news' => 'Hacker News',
    'arxiv' => 'arXiv',
    'wallpaper' => 'Timeline',
    _ => sourceName ?? sourceKind,
  };

  IconData get sourceIcon => sourceTypeIcon(sourceKind);
}
