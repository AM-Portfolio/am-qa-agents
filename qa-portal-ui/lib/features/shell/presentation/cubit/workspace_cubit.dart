import 'package:flutter_bloc/flutter_bloc.dart';

import '../../../../core/config/connection_presets.dart';
import '../../../../core/config/portal_runtime.dart';
import '../../../../core/di/injection.dart';
import '../../data/workspace_store.dart';

class WorkspaceCubitState {
  const WorkspaceCubitState({
    this.workspaces = const [],
    this.active,
    this.loading = true,
  });

  final List<PortalWorkspace> workspaces;
  final PortalWorkspace? active;
  final bool loading;

  WorkspaceCubitState copyWith({
    List<PortalWorkspace>? workspaces,
    PortalWorkspace? active,
    bool? loading,
    bool clearActive = false,
  }) {
    return WorkspaceCubitState(
      workspaces: workspaces ?? this.workspaces,
      active: clearActive ? null : (active ?? this.active),
      loading: loading ?? this.loading,
    );
  }
}

class WorkspaceCubit extends Cubit<WorkspaceCubitState> {
  WorkspaceCubit(this._store) : super(const WorkspaceCubitState());

  final WorkspaceStore _store;

  void _applyConnection(PortalWorkspace? ws) {
    if (ws == null || !getIt.isRegistered<PortalRuntime>()) return;
    final runtime = getIt<PortalRuntime>();
    final hasExplicit = (ws.apiBase ?? '').trim().isNotEmpty ||
        (ws.connectionId ?? '').trim().isNotEmpty;
    // Explicit Environments choice overrides bake-time API_BASE.
    // Otherwise leave Dio on bake-time (localhost vs Contabo dig from npm script).
    if (!hasExplicit) return;
    final resolved = ws.resolvedApiBase(fallback: runtime.apiBase);
    final bake = runtime.apiBase;
    final bakeRemote = bake.startsWith('http') &&
        !bake.contains('localhost') &&
        !bake.contains('127.0.0.1');
    final resolvedLocal =
        resolved.contains('localhost') || resolved.contains('127.0.0.1');
    // `npm run run:dev` (API_BASE=am-dev…) must not be overridden by a leftover
    // Local workspace in SharedPreferences from a prior localhost session.
    if (bakeRemote && resolvedLocal) return;
    runtime.setApiBase(resolved);
  }

  Future<void> load() async {
    emit(state.copyWith(loading: true));
    var all = await _store.loadAll();
    var active = await _store.active() ?? (all.isNotEmpty ? all.first : null);
    // Align leftover Local workspace with bake-time remote (run:dev / run:preprod).
    if (active != null && getIt.isRegistered<PortalRuntime>()) {
      final bake = getIt<PortalRuntime>().apiBase;
      final bakeRemote = bake.startsWith('http') &&
          !bake.contains('localhost') &&
          !bake.contains('127.0.0.1');
      final resolved = active.resolvedApiBase(fallback: bake);
      final resolvedLocal =
          resolved.contains('localhost') || resolved.contains('127.0.0.1');
      if (bakeRemote && resolvedLocal) {
        final preset = ConnectionPreset.byApiBase(bake) ??
            ConnectionPreset.contaboDig;
        final next = active.copyWith(
          connectionId: preset.id,
          apiBase: preset.apiBase,
          environment: ConnectionPreset.amEnvironmentFor(preset),
        );
        await _store.upsert(next);
        all = await _store.loadAll();
        active = next;
      }
    }
    _applyConnection(active);
    emit(
      WorkspaceCubitState(
        workspaces: all,
        active: active,
        loading: false,
      ),
    );
  }

  Future<void> select(String id) async {
    await _store.setActiveId(id);
    final all = await _store.loadAll();
    final active = all.cast<PortalWorkspace?>().firstWhere(
          (w) => w?.id == id,
          orElse: () => all.isNotEmpty ? all.first : null,
        );
    _applyConnection(active);
    emit(state.copyWith(workspaces: all, active: active));
  }

  Future<void> saveActive({
    String? name,
    String? environment,
    String? defaultService,
    String? connectionId,
    String? apiBase,
    Map<String, String>? variables,
    bool clearService = false,
  }) async {
    final cur = state.active;
    if (cur == null) return;
    final next = cur.copyWith(
      name: name,
      environment: environment,
      defaultService: defaultService,
      connectionId: connectionId,
      apiBase: apiBase,
      variables: variables,
      clearService: clearService,
    );
    await _store.upsert(next);
    await load();
  }

  /// Specs/Services env dropdown: switch Contabo dig Contabo dig QA host with AM env.
  /// Local (:8150) stays local — only the `environment` query changes.
  Future<void> syncAmEnvironment(String environment) async {
    final cur = state.active;
    if (cur == null) return;
    final env = environment.trim().toLowerCase();
    final currentPreset = ConnectionPreset.byId(cur.connectionId) ??
        ConnectionPreset.byApiBase(cur.apiBase) ??
        ConnectionPreset.byApiBase(
          getIt.isRegistered<PortalRuntime>()
              ? getIt<PortalRuntime>().apiBase
              : null,
        );
    final nextPreset = ConnectionPreset.forAmEnvironment(
      env,
      current: currentPreset,
    );
    final keepLocal = currentPreset?.id == ConnectionPreset.local.id ||
        (cur.apiBase ?? '').contains('localhost') ||
        (getIt.isRegistered<PortalRuntime>() &&
            getIt<PortalRuntime>().apiBase.contains('localhost'));
    if (keepLocal) {
      await saveActive(environment: env);
      return;
    }
    await saveActive(
      environment: env,
      connectionId: nextPreset.id,
      apiBase: nextPreset.apiBase,
    );
  }

  Future<PortalWorkspace> create({
    required String name,
    required String environment,
    String? defaultService,
    String? connectionId,
    String? apiBase,
    Map<String, String>? variables,
  }) async {
    final bakeBase = getIt.isRegistered<PortalRuntime>()
        ? getIt<PortalRuntime>().apiBase
        : null;
    final preset = ConnectionPreset.byId(connectionId) ??
        ConnectionPreset.byApiBase(bakeBase) ??
        ConnectionPreset.local;
    final ws = PortalWorkspace(
      id: 'ws_${DateTime.now().millisecondsSinceEpoch}',
      name: name,
      environment: environment,
      defaultService: defaultService,
      connectionId: connectionId ?? preset.id,
      apiBase: apiBase ?? preset.apiBase,
      variables: variables ?? const {},
    );
    await _store.upsert(ws);
    await _store.setActiveId(ws.id);
    await load();
    return ws;
  }
}
