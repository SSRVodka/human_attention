import 'package:material_ui/material_ui.dart';

import '../../data/models.dart';
import '../../data/repository.dart';

class SettingsController extends ChangeNotifier {
  SettingsController(this.repository);
  final Repository repository;
  ServerStatus? status;
  bool _disposed = false;
  @override
  void dispose() {
    _disposed = true;
    super.dispose();
  }

  Future<void> load() async {
    final value = await repository.status();
    if (!_disposed) {
      status = value;
      notifyListeners();
    }
  }

  Future<void> save(SourceEntry source, Map<String, dynamic> config) async {
    await repository.saveSource(source, config);
    await load();
  }

  Future<void> saveBudget(String kind, Map<String, dynamic> body) async {
    try {
      await repository.saveBudget(kind, body);
    } finally {
      await load();
    }
  }

  Future<void> setProvider(String kind, bool enabled) async {
    await repository.setProvider(kind, enabled);
    await load();
  }

  Future<void> add(Map<String, dynamic> config) async {
    await repository.addSubscription(config);
    await load();
  }

  Future<void> remove(SourceEntry source) async {
    await repository.removeSubscription(source.id);
    await load();
  }

  Future<Map<String, dynamic>> options(SourceEntry source) =>
      repository.options(source.id);
}
