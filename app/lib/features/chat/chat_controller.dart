import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:material_ui/material_ui.dart';
import 'package:shared_preferences/shared_preferences.dart';

import '../../data/api.dart';

class ChatDraft {
  String text = '';
  List<Map<String, dynamic>> references = [];
  String? request;
  Map<String, dynamic> get json => {
    'text': text,
    'references': references,
    'request': request,
  };
  ChatDraft();
  ChatDraft.fromJson(Map<String, dynamic> value) {
    text = value['text'] ?? '';
    references = List<Map<String, dynamic>>.from(value['references'] ?? []);
    request = value['request'];
  }
}

class ChatController extends ChangeNotifier {
  ChatController(this.api);
  final Api api;
  List<Map<String, dynamic>> sessions = [], messages = [];
  final drafts = <String, ChatDraft>{};
  Map<String, dynamic> state = {};
  String? selected, error, disabledReason, sessionsCursor;
  int? messagesCursor;
  bool enabled = false,
      loading = false,
      sending = false,
      disposed = false,
      visible = false,
      reconnecting = false;
  int generation = 0;
  String? restoredBase;
  StreamSubscription<Map<String, dynamic>>? stream;
  Timer? reconnect, saveTimer;
  ChatDraft get draft => drafts.putIfAbsent(selected ?? '', ChatDraft.new);
  bool get busy => ['pending', 'running'].contains(state['status']);
  void changed() {
    if (!disposed) notifyListeners();
  }

  void failed(Object e) {
    error = e is HttpException
        ? e.message
        : 'Conversation unavailable. Try again.';
    changed();
  }

  Future<void> open() async {
    visible = true;
    loading = true;
    reconnecting = false;
    error = null;
    changed();
    try {
      if (restoredBase != api.base) {
        await stream?.cancel();
        selected = null;
        drafts.clear();
        messages = [];
        state = {};
        final prefs = await SharedPreferences.getInstance();
        final data = jsonDecode(
          prefs.getString('chat:${api.base}') ?? '{}',
        ) as Map<String, dynamic>;
        selected = data['selected'];
        for (final entry
            in (data['drafts'] as Map<String, dynamic>? ?? {}).entries) {
          drafts[entry.key] = ChatDraft.fromJson(
            Map<String, dynamic>.from(entry.value),
          );
        }
        restoredBase = api.base;
      }
      final availability = await api.request('/chat/status');
      if (!visible || disposed) return;
      enabled = availability['enabled'] == true;
      disabledReason = availability['detail'];
      await loadSessions();
      if (!visible || disposed) return;
      if (selected != null) await select(selected!);
    } catch (e) {
      failed(e);
    } finally {
      loading = false;
      changed();
    }
  }

  Future<void> close() async {
    visible = false;
    generation++;
    reconnect?.cancel();
    await stream?.cancel();
    stream = null;
    await persist();
  }

  void editDraft(String text) {
    if (draft.text != text) {
      draft.text = text;
      draft.request = null;
    }
    saveTimer?.cancel();
    saveTimer = Timer(const Duration(milliseconds: 400), persist);
  }

  Future<void> persist() async {
    final base = restoredBase ?? api.base;
    final data = jsonEncode({
      'selected': selected,
      'drafts': drafts.map((k, v) => MapEntry(k, v.json)),
    });
    final prefs = await SharedPreferences.getInstance();
    await prefs.setString('chat:$base', data);
  }

  Future<void> loadSessions({bool more = false}) async {
    final data = await api.request(
      '/chat/sessions${more && sessionsCursor != null ? '?before=${Uri.encodeComponent(sessionsCursor!)}' : ''}',
    );
    if (disposed) return;
    final rows = List<Map<String, dynamic>>.from(data['sessions'] ?? []);
    if (more) {
      final ids = sessions.map((r) => r['id']).toSet();
      sessions.addAll(rows.where((r) => ids.add(r['id'])));
    } else {
      sessions = rows;
    }
    sessionsCursor = data['cursor'];
    error = null;
    changed();
  }

  Future<void> create() async {
    final data = await api.request('/chat/sessions', method: 'POST');
    await loadSessions();
    await select(data['id']);
  }

  Future<void> select(String id) async {
    final current = ++generation;
    await stream?.cancel();
    if (disposed || current != generation) return;
    reconnect?.cancel();
    selected = id;
    messages = [];
    state = {};
    messagesCursor = null;
    error = null;
    changed();
    try {
      final value = await api.request('/chat/sessions/$id');
      if (disposed || generation != current) return;
      state = value;
      await loadMessages();
      if (visible && generation == current) connect(current);
      await persist();
    } catch (e) {
      if (generation == current) failed(e);
    }
  }

  void connect(int current) {
    if (!visible || selected == null || disposed || current != generation) {
      return;
    }
    stream = api
        .events('/chat/sessions/$selected/events')
        .listen(
          (value) {
            if (disposed || current != generation) return;
            if (value['deleted'] == true) {
              selected = null;
              state = {};
              messages = [];
              changed();
              loadSessions().catchError((Object e) => failed(e));
              return;
            }
            final refresh =
                reconnecting ||
                state['activation'] != value['activation'] ||
                state['status'] != value['status'];
            reconnect?.cancel();
            reconnecting = false;
            state = value;
            mergeMessages([]);
            changed();
            if (refresh) loadMessages().catchError((Object e) => failed(e));
          },
          onError: (Object e) {
            if (current == generation) {
              scheduleReconnect(current);
            }
          },
          onDone: () => scheduleReconnect(current),
        );
  }

  void scheduleReconnect(int current) {
    if (!visible || disposed || selected == null || current != generation) {
      return;
    }
    reconnecting = true;
    changed();
    reconnect?.cancel();
    reconnect = Timer(const Duration(seconds: 2), () => connect(current));
  }

  void mergeMessages(List<Map<String, dynamic>> rows) {
    final byPosition = <int, Map<String, dynamic>>{
      for (final row in messages) row['position']: row,
      for (final row in rows) row['position']: row,
      for (final row in state['current'] ?? [])
        row['position']: Map<String, dynamic>.from(row),
    };
    messages = byPosition.values.toList()
      ..sort((a, b) => (a['position'] as int).compareTo(b['position'] as int));
  }

  Future<void> loadMessages({bool more = false}) async {
    final id = selected, current = generation;
    if (id == null) return;
    final data = await api.request(
      '/chat/sessions/$id/messages${more && messagesCursor != null ? '?before=$messagesCursor' : ''}',
    );
    if (disposed || current != generation) return;
    final rows = List<Map<String, dynamic>>.from(data['messages']);
    mergeMessages(rows);
    if (more || messagesCursor == null) messagesCursor = data['cursor'];
    changed();
  }

  Future<void> send() async {
    if (!enabled || sending || busy || draft.text.trim().isEmpty) return;
    sending = true;
    error = null;
    changed();
    try {
      if (selected == null) {
        final pending = draft;
        await create();
        drafts[selected!] = pending;
        drafts.remove('');
      }
      final id = selected!, pending = draft;
      pending.request ??= newRequestId();
      await persist();
      await api.request(
        '/chat/sessions/$id/messages',
        method: 'POST',
        body: {
          'request_id': pending.request,
          'text': pending.text,
          'references': pending.references.map((r) => r['id']).toList(),
        },
      );
      pending.text = '';
      pending.references = [];
      pending.request = null;
      if (selected == id) {
        state = await api.request('/chat/sessions/$id');
        await loadMessages();
      }
      await persist();
    } catch (e) {
      failed(e);
    } finally {
      sending = false;
      changed();
    }
  }

  Future<void> stop() async {
    if (selected != null) {
      await api.request('/chat/sessions/$selected/stop', method: 'POST');
      state = await api.request('/chat/sessions/$selected');
      changed();
    }
  }

  Future<void> rename(String title) async {
    await api.request(
      '/chat/sessions/$selected',
      method: 'PATCH',
      body: {'title': title},
    );
    state['title'] = title;
    await loadSessions();
  }

  Future<void> delete() async {
    final id = selected;
    if (id == null) return;
    await api.request('/chat/sessions/$id', method: 'DELETE');
    await stream?.cancel();
    generation++;
    drafts.remove(id);
    selected = null;
    messages = [];
    state = {};
    await persist();
    await loadSessions();
    changed();
  }

  @override
  void dispose() {
    disposed = true;
    visible = false;
    generation++;
    stream?.cancel();
    reconnect?.cancel();
    saveTimer?.cancel();
    super.dispose();
  }
}
