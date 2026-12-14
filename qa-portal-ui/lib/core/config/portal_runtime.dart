import 'package:dio/dio.dart';

import '../di/injection.dart';
import 'connection_presets.dart';
import 'portal_config.dart';

/// Mutable API base used after bake-time [PortalConfig] (workspace connection switch).
class PortalRuntime {
  PortalRuntime(this._apiBase);

  String _apiBase;

  String get apiBase => _apiBase;

  void setApiBase(String base) {
    final next = base.replaceAll(RegExp(r'/$'), '');
    if (next.isEmpty || next == _apiBase) return;
    _apiBase = next;
    if (getIt.isRegistered<Dio>()) {
      getIt<Dio>().options.baseUrl = next;
    }
  }

  void applyPreset(ConnectionPreset preset) => setApiBase(preset.apiBase);

  /// Switch Contabo dig Contabo dig QA host when Specs env changes.
  /// Localhost agent stays put (env is a query param only).
  void syncAmEnvironment(String environment) {
    final current = ConnectionPreset.byApiBase(_apiBase);
    if (current?.id == ConnectionPreset.local.id ||
        _apiBase.contains('localhost')) {
      return;
    }
    final next = ConnectionPreset.forAmEnvironment(
      environment,
      current: current,
    );
    setApiBase(next.apiBase);
  }

  factory PortalRuntime.fromConfig(PortalConfig cfg) =>
      PortalRuntime(cfg.apiBase);
}
