import 'dart:async';

import 'package:flutter/services.dart';
import 'package:material_ui/material_ui.dart';

import '../../data/api.dart';

import '../../data/feed_filters.dart';
import '../../data/models.dart';
import '../../data/repository.dart';
import '../feed/filter_panel.dart';
import '../feed/source_identity.dart';
import '../settings/keyboard_shortcuts.dart';
import 'chat_controller.dart';
import 'chat_content.dart';

class ChatPanel extends StatefulWidget {
  const ChatPanel({
    super.key,
    required this.controller,
    required this.repository,
    required this.initialFilters,
    required this.debounce,
    required this.shortcuts,
    required this.onOpen,
  });
  final ChatController controller;
  final Repository repository;
  final FeedFilters initialFilters;
  final Duration debounce;
  final DesktopBindings shortcuts;
  final ValueChanged<String> onOpen;
  @override
  State<ChatPanel> createState() => _ChatPanelState();
}

class _ChatPanelState extends State<ChatPanel> {
  ChatController get chat => widget.controller;
  final input = TextEditingController(), focus = FocusNode();
  late FeedFilters filters = widget.initialFilters;
  Timer? timer;
  List<FeedItem> matches = [];
  String? searchError, cursor;
  bool searching = false, pickerDismissed = false;
  RequestCancellation? searchRequest;
  int generation = 0, highlighted = 0;
  double fraction = .85;
  bool get picking => input.text.startsWith('#') && !pickerDismissed;
  bool get canSend =>
      chat.enabled &&
      !chat.sending &&
      !chat.busy &&
      !picking &&
      input.text.trim().isNotEmpty;
  @override
  void initState() {
    super.initState();
    chat.addListener(changed);
    chat.open();
  }

  void changed() {
    if (!mounted) return;
    if (input.text != chat.draft.text) {
      input.value = TextEditingValue(
        text: chat.draft.text,
        selection: TextSelection.collapsed(offset: chat.draft.text.length),
      );
      edited(input.text);
      return;
    }
    setState(() {});
  }

  @override
  void dispose() {
    generation++;
    searchRequest?.cancel();
    timer?.cancel();
    chat.removeListener(changed);
    input.dispose();
    focus.dispose();
    super.dispose();
  }

  Future<void> action(Future<void> Function() callback) async {
    try {
      await callback();
    } catch (e) {
      chat.failed(e);
    }
  }

  void edited(String value) {
    chat.editDraft(value);
    timer?.cancel();
    generation++;
    searchRequest?.cancel();
    setState(() {
      pickerDismissed = false;
      matches = [];
      cursor = null;
      searchError = null;
      highlighted = 0;
      searching = picking && value.substring(1).trim().isNotEmpty;
    });
    if (searching) timer = Timer(widget.debounce, () => search());
  }

  Future<void> search({bool more = false}) async {
    final query = input.text.substring(1).trim();
    if (query.isEmpty) return;
    final current = ++generation;
    searchRequest?.cancel();
    final cancellation = searchRequest = RequestCancellation();
    setState(() {
      searching = true;
      searchError = null;
    });
    try {
      final data = await widget.repository.search(
        query,
        filters,
        false,
        cursor: more ? cursor : null,
        cancellation: cancellation,
      );
      if (!mounted || current != generation) return;
      setState(() {
        if (!more) matches = [];
        matches.addAll(FeedPage.fromJson(data).items);
        cursor = data['cursor'];
      });
    } catch (e) {
      if (mounted && current == generation) {
        setState(() => searchError = 'Could not search cards. Try again.');
      }
    } finally {
      if (mounted && current == generation) setState(() => searching = false);
    }
  }

  void attach(FeedItem item) {
    if (!chat.draft.references.any((r) => r['id'] == item.id)) {
      chat.draft.references.add({
        'id': item.id,
        'title': item.title,
        'source': item.sourceLabel,
      });
    }
    chat.draft.request = null;
    input.clear();
    edited('');
    chat.persist();
    focus.requestFocus();
  }

  Future<void> preview(Map<String, dynamic> ref) async {
    await action(() async {
      final data = await widget.repository.api.request(
        '/items/${Uri.encodeComponent(ref['id'])}/card',
      );
      if (!mounted) return;
      final item = FeedItem.fromJson(data);
      await showDialog<void>(
        context: context,
        builder: (context) => AlertDialog(
          title: Text(item.title),
          content: SingleChildScrollView(
            child: SelectionArea(
              child: Column(
                mainAxisSize: MainAxisSize.min,
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(item.sourceLabel),
                  const SizedBox(height: 12),
                  Text(item.text),
                  if (item.summary.isNotEmpty) ...[
                    const SizedBox(height: 16),
                    const Text('AI Summary'),
                    Text(item.summary),
                  ],
                ],
              ),
            ),
          ),
          actions: [
            TextButton(
              onPressed: () => widget.onOpen(item.url),
              child: const Text('Open source'),
            ),
            TextButton(
              onPressed: () => Navigator.pop(context),
              child: const Text('Close'),
            ),
          ],
        ),
      );
    });
  }

  Future<void> sessions() async {
    await action(chat.loadSessions);
    if (!mounted) return;
    await showDialog<void>(
      context: context,
      builder: (dialog) => ListenableBuilder(
        listenable: chat,
        builder: (context, _) => AlertDialog(
          title: const Text('Conversations'),
          content: SizedBox(
            width: 420,
            height: 360,
            child: ListView(
              children: [
                ListTile(
                  leading: const Icon(Icons.add),
                  title: const Text('New conversation'),
                  onTap: () {
                    Navigator.pop(dialog);
                    action(chat.create);
                  },
                ),
                for (final row in chat.sessions)
                  ListTile(
                    selected: row['id'] == chat.selected,
                    title: Text(
                      row['title'],
                      maxLines: 2,
                      overflow: TextOverflow.ellipsis,
                    ),
                    subtitle: Text(row['status'] ?? 'complete'),
                    onTap: () {
                      Navigator.pop(dialog);
                      action(() => chat.select(row['id']));
                    },
                  ),
                if (chat.sessionsCursor != null)
                  TextButton(
                    onPressed: () =>
                        action(() => chat.loadSessions(more: true)),
                    child: const Text('Older conversations'),
                  ),
              ],
            ),
          ),
          actions: [
            TextButton(
              onPressed: () => Navigator.pop(dialog),
              child: const Text('Close'),
            ),
          ],
        ),
      ),
    );
  }

  Future<void> rename() async {
    final editor = TextEditingController(
      text: chat.state['title'] ?? 'New conversation',
    );
    final title = await showDialog<String>(
      context: context,
      builder: (context) => AlertDialog(
        title: const Text('Rename conversation'),
        content: TextField(controller: editor, autofocus: true, maxLength: 120),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(context),
            child: const Text('Cancel'),
          ),
          TextButton(
            onPressed: () => Navigator.pop(context, editor.text.trim()),
            child: const Text('Save'),
          ),
        ],
      ),
    );
    if (title != null && title.isNotEmpty) {
      await action(() => chat.rename(title));
    }
    // The dialog's closing animation still owns its text field for this frame.
    await Future<void>.delayed(const Duration(milliseconds: 300));
    editor.dispose();
  }

  Future<void> delete() async {
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (context) => AlertDialog(
        title: const Text('Delete conversation?'),
        content: const Text(
          'This removes its history and stops any active reply.',
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(context, false),
            child: const Text('Cancel'),
          ),
          TextButton(
            onPressed: () => Navigator.pop(context, true),
            child: const Text('Delete'),
          ),
        ],
      ),
    );
    if (confirmed == true) await action(chat.delete);
  }

  Widget reference(Map<String, dynamic> ref, {bool removable = false}) =>
      Padding(
        padding: const EdgeInsets.only(right: 6, bottom: 4),
        child: InputChip(
          label: ConstrainedBox(
            constraints: const BoxConstraints(maxWidth: 180),
            child: Text(
              ref['title'] ?? ref['id'],
              overflow: TextOverflow.ellipsis,
            ),
          ),
          tooltip: '${ref['source'] ?? ''}\n${ref['id']}',
          onPressed: () => preview(ref),
          onDeleted: removable && !chat.sending
              ? () {
                  setState(() => chat.draft.references.remove(ref));
                  chat.draft.request = null;
                  chat.persist();
                }
              : null,
        ),
      );
  Widget message(Map<String, dynamic> value, int position) {
    final mine = value['role'] == 'user';
    final colors = Theme.of(context).colorScheme;
    return Align(
      key: ValueKey('${chat.selected}:$position'),
      alignment: mine ? Alignment.centerRight : Alignment.centerLeft,
      child: Container(
        margin: EdgeInsets.only(
          top: 8,
          bottom: 12,
          left: mine ? 32 : 0,
          right: mine ? 0 : 16,
        ),
        padding: EdgeInsets.all(mine ? 12 : 4),
        decoration: mine
            ? BoxDecoration(
                color: colors.primaryContainer,
                borderRadius: BorderRadius.circular(16),
              )
            : null,
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            if (!mine && (value['_activity'] as List? ?? []).isNotEmpty)
              ChatActivity(
                key: ValueKey('${chat.selected}:$position'),
                entries: value['_activity'],
                onOpen: widget.onOpen,
              ),
            if (!mine &&
                value['_status'] != null &&
                value['_status'] != 'complete')
              Padding(
                padding: const EdgeInsets.symmetric(vertical: 8),
                child: Text(
                  {
                        'pending': 'Waiting',
                        'running': 'Responding',
                        'failed': 'Failed',
                        'stopped': 'Stopped',
                      }[value['_status']] ??
                      '',
                  style: Theme.of(context).textTheme.labelMedium,
                ),
              ),
            if ((value['content'] as String? ?? '').isNotEmpty)
              if (mine)
                SelectableText(
                  value['content'],
                  style: TextStyle(
                    height: 1.5,
                    color: colors.onPrimaryContainer,
                  ),
                )
              else
                ChatMarkdown(text: value['content'], onOpen: widget.onOpen),
            if (value['_error'] != null)
              Text(value['_error'], style: TextStyle(color: colors.error)),
            if ((value['_refs'] as List? ?? []).isNotEmpty)
              Wrap(
                children: [
                  for (final ref in value['_refs'])
                    reference(Map<String, dynamic>.from(ref)),
                ],
              ),
          ],
        ),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final media = MediaQuery.of(context), wide = media.size.width >= 700;
    final height =
        (media.size.height -
                media.viewInsets.bottom -
                media.padding.vertical -
                (wide ? 0 : 16))
            .clamp(100.0, double.infinity);
    final progress = Map<String, dynamic>.from(chat.state['progress'] ?? {});
    final desktop = {
      TargetPlatform.linux,
      TargetPlatform.windows,
      TargetPlatform.macOS,
    }.contains(Theme.of(context).platform);
    final toggle = widget.shortcuts.values['chat'];
    return CallbackShortcuts(
      bindings: {
        if (desktop && toggle != null)
          toggle.activator: () {
            if (ModalRoute.of(context)?.isCurrent == true) {
              Navigator.pop(context);
            }
          },
      },
      child: Focus(
        autofocus: true,
        child: Dialog(
          constraints: const BoxConstraints(maxWidth: 560),
          alignment: wide ? Alignment.topRight : Alignment.bottomCenter,
          insetPadding: EdgeInsets.only(
            left: wide ? 24 : 8,
            right: wide ? 0 : 8,
            top: wide ? 0 : 8,
          ),
          shape: RoundedRectangleBorder(
            borderRadius: BorderRadius.circular(wide ? 0 : 20),
          ),
          child: SizedBox(
            width: 560,
            height: height * (wide ? 1 : fraction),
            child: Padding(
              padding: const EdgeInsets.fromLTRB(16, 4, 16, 12),
              child: Column(
                children: [
                  if (!wide)
                    GestureDetector(
                      behavior: HitTestBehavior.opaque,
                      onVerticalDragUpdate: (details) => setState(
                        () => fraction = (fraction - details.delta.dy / height)
                            .clamp(.55, 1),
                      ),
                      child: const SizedBox(
                        height: 20,
                        width: double.infinity,
                        child: Center(child: Icon(Icons.drag_handle)),
                      ),
                    ),
                  Row(
                    children: [
                      Expanded(
                        child: Text(
                          chat.state['title'] as String? ?? 'AI conversation',
                          maxLines: 1,
                          overflow: TextOverflow.ellipsis,
                          style: Theme.of(context).textTheme.titleLarge,
                        ),
                      ),
                      IconButton(
                        tooltip: 'Close conversation',
                        onPressed: () => Navigator.pop(context),
                        icon: const Icon(Icons.close),
                      ),
                    ],
                  ),
                  const Divider(height: 16),
                  if (chat.loading) const LinearProgressIndicator(),
                  if (!chat.enabled && !chat.loading && chat.error == null)
                    Flexible(
                      child: SingleChildScrollView(
                        child: Text(
                          chat.disabledReason ?? 'Configure the general model and chat context on the server.',
                        ),
                      ),
                    ),
                  Expanded(
                    child:
                        chat.messages.isEmpty &&
                            !chat.busy &&
                            !chat.loading &&
                            chat.error == null &&
                            chat.enabled
                        ? Center(
                            child: Column(
                              mainAxisSize: MainAxisSize.min,
                              children: [
                                Icon(
                                  Icons.chat_bubble_outline,
                                  size: 32,
                                  color: Theme.of(context).colorScheme.primary,
                                ),
                                const SizedBox(height: 16),
                                Text(
                                  'Start a conversation',
                                  style: Theme.of(context)
                                      .textTheme
                                      .titleMedium,
                                ),
                                const SizedBox(height: 8),
                                const Text(
                                  'Type # to reference a card.',
                                  textAlign: TextAlign.center,
                                ),
                              ],
                            ),
                          )
                        : ListView(
                            reverse: true,
                            children: [
                              if (chat.state['current'] == null &&
                                  (chat.busy ||
                                      [
                                        'failed',
                                        'stopped',
                                      ].contains(chat.state['status'])))
                                Padding(
                                  padding: const EdgeInsets.symmetric(
                                    vertical: 12,
                                  ),
                                  child: Column(
                                    crossAxisAlignment:
                                        CrossAxisAlignment.start,
                                    children: [
                                      Text(
                                        {
                                              'pending': 'Waiting',
                                              'running': 'Responding',
                                              'failed': 'Failed',
                                              'stopped': 'Stopped',
                                            }[chat.state['status']] ??
                                            '',
                                        style: Theme.of(context)
                                            .textTheme
                                            .labelMedium,
                                      ),
                                      if (progress['tool'] != null)
                                        Text('Using ${progress['tool']}'),
                                      if ((progress['text'] as String? ?? '')
                                          .isNotEmpty)
                                        SelectableText(progress['text']),
                                      if (progress['error'] != null)
                                        Text(progress['error']),
                                    ],
                                  ),
                                ),
                              for (final row in chat.messages.reversed)
                                message(
                                  Map<String, dynamic>.from(row['message']),
                                  row['position'],
                                ),
                              if (chat.messagesCursor != null)
                                TextButton(
                                  onPressed: () => action(
                                    () => chat.loadMessages(more: true),
                                  ),
                                  child: const Text('Earlier messages'),
                                ),
                            ],
                          ),
                  ),
                  if (chat.reconnecting)
                    const Text('Connection interrupted. Reconnecting…'),
                  if (chat.error != null)
                    Text(
                      chat.error!,
                      maxLines: 3,
                      overflow: TextOverflow.ellipsis,
                      style: TextStyle(
                        color: Theme.of(context).colorScheme.error,
                      ),
                    ),
                  if (chat.error != null && !chat.enabled)
                    TextButton(
                      onPressed: chat.open,
                      child: const Text('Retry'),
                    ),
                  if (picking)
                    Expanded(
                      child: Align(
                        alignment: Alignment.bottomCenter,
                        child: ListView(
                          shrinkWrap: true,
                          children: [
                            Row(
                              children: [
                                const Expanded(child: Text('Reference a card')),
                                IconButton(
                                  tooltip: 'Reference filters',
                                  onPressed: () async {
                                    final next = await showFilters(
                                      context,
                                      filters,
                                    );
                                    if (next != null && mounted) {
                                      filters = next;
                                      search();
                                    }
                                  },
                                  icon: Icon(
                                    filters.active
                                        ? Icons.filter_alt
                                        : Icons.filter_alt_outlined,
                                  ),
                                ),
                                IconButton(
                                  tooltip: 'Dismiss references',
                                  onPressed: () =>
                                      setState(() => pickerDismissed = true),
                                  icon: const Icon(Icons.close),
                                ),
                              ],
                            ),
                            if (searching) const LinearProgressIndicator(),
                            if (input.text.substring(1).trim().isEmpty)
                              const Text(
                                'Type a title, topic, or phrase after #.',
                              ),
                            if (searchError != null)
                              TextButton(
                                onPressed: () => search(),
                                child: Text(searchError!),
                              ),
                            if (!searching &&
                                searchError == null &&
                                matches.isEmpty &&
                                input.text.substring(1).trim().isNotEmpty)
                              const Text('No matching cards.'),

                            for (var i = 0; i < matches.length; i++)
                              ListTile(
                                dense: true,
                                selected: i == highlighted,
                                title: Text(
                                  matches[i].title,
                                  maxLines: 2,
                                  overflow: TextOverflow.ellipsis,
                                ),
                                subtitle: Text(matches[i].sourceLabel),
                                onTap: () => attach(matches[i]),
                              ),
                            if (cursor != null)
                              TextButton(
                                onPressed: () => search(more: true),
                                child: const Text('More results'),
                              ),
                          ],
                        ),
                      ),
                    ),
                  if (chat.draft.references.isNotEmpty)
                    ConstrainedBox(
                      constraints: const BoxConstraints(maxHeight: 80),
                      child: SingleChildScrollView(
                        child: Wrap(
                          children: chat.draft.references
                              .map((r) => reference(r, removable: true))
                              .toList(),
                        ),
                      ),
                    ),
                  Row(
                    crossAxisAlignment: CrossAxisAlignment.end,
                    children: [
                      PopupMenuButton<String>(
                        tooltip: 'Session controls',
                        enabled: !chat.sending,
                        icon: const Icon(Icons.forum_outlined),
                        onSelected: (value) {
                          switch (value) {
                            case 'sessions':
                              sessions();
                            case 'new':
                              action(chat.create);
                            case 'rename':
                              rename();
                            case 'delete':
                              delete();
                          }
                        },
                        itemBuilder: (_) => [
                          const PopupMenuItem(
                            value: 'sessions',
                            child: Text('Switch conversation'),
                          ),
                          const PopupMenuItem(
                            value: 'new',
                            child: Text('New conversation'),
                          ),
                          if (chat.selected != null) ...[
                            const PopupMenuItem(
                              value: 'rename',
                              child: Text('Rename'),
                            ),
                            const PopupMenuItem(
                              value: 'delete',
                              child: Text('Delete'),
                            ),
                          ],
                        ],
                      ),
                      Expanded(
                        child: Focus(
                          onKeyEvent: (_, event) {
                            if (event is! KeyDownEvent) {
                              return KeyEventResult.ignored;
                            }
                            if (picking && matches.isNotEmpty) {
                              if (event.logicalKey ==
                                      LogicalKeyboardKey.arrowDown ||
                                  event.logicalKey ==
                                      LogicalKeyboardKey.arrowUp) {
                                setState(
                                  () => highlighted =
                                      (highlighted +
                                              (event.logicalKey ==
                                                      LogicalKeyboardKey
                                                          .arrowDown
                                                  ? 1
                                                  : -1))
                                          .clamp(0, matches.length - 1),
                                );
                                return KeyEventResult.handled;
                              }
                              if (event.logicalKey ==
                                  LogicalKeyboardKey.enter) {
                                attach(matches[highlighted]);
                                return KeyEventResult.handled;
                              }
                            }
                            if (desktop &&
                                event.logicalKey == LogicalKeyboardKey.enter &&
                                !HardwareKeyboard.instance.isShiftPressed &&
                                !input.value.composing.isValid) {
                              if (canSend) action(chat.send);
                              return KeyEventResult.handled;
                            }
                            return KeyEventResult.ignored;
                          },
                          child: TextField(
                            controller: input,
                            focusNode: focus,
                            enabled: chat.enabled && !chat.sending,
                            minLines: 2,
                            maxLines: 6,
                            keyboardType: TextInputType.multiline,
                            textInputAction: TextInputAction.newline,
                            onChanged: edited,
                            decoration: const InputDecoration(
                              hintText: 'Message or #reference',
                              border: OutlineInputBorder(
                                borderRadius: BorderRadius.all(
                                  Radius.circular(16),
                                ),
                              ),
                              contentPadding: EdgeInsets.all(12),
                            ),
                          ),
                        ),
                      ),
                      const SizedBox(width: 8),
                      IconButton.filled(
                        tooltip: chat.busy ? 'Stop reply' : 'Send message',
                        onPressed: chat.busy
                            ? () => action(chat.stop)
                            : canSend
                            ? () => action(chat.send)
                            : null,
                        icon: Icon(
                          chat.busy
                              ? Icons.stop_circle_outlined
                              : Icons.arrow_upward,
                        ),
                      ),
                    ],
                  ),
                ],
              ),
            ),
          ),
        ),
      ),
    );
  }
}
