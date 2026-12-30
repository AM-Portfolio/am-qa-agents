import 'package:equatable/equatable.dart';
import 'package:flutter_bloc/flutter_bloc.dart';

import '../../runs/data/runs_repository.dart';
import '../../services/data/services_repository.dart';
import '../../specs/data/specs_repository.dart';

enum ReleaseGateVerdict { pass, hold, unknown }

class DashboardState extends Equatable {
  const DashboardState({
    this.healthLoading = true,
    this.catalogLoading = true,
    this.runsLoading = true,
    this.health = const {},
    this.services = const [],
    this.serviceLabels = const {},
    this.recentRuns = const [],
    this.runsTotal = 0,
    this.healthError,
    this.catalogError,
    this.runsError,
  });

  final bool healthLoading;
  final bool catalogLoading;
  final bool runsLoading;
  final Map<String, dynamic> health;
  final List<String> services;
  final Map<String, String> serviceLabels;
  final List<Map<String, dynamic>> recentRuns;
  final int runsTotal;
  final String? healthError;
  final String? catalogError;
  final String? runsError;

  bool get anyLoading => healthLoading || catalogLoading || runsLoading;

  String get apiStatusRaw =>
      '${health['status'] ?? (healthError == null ? (healthLoading ? 'loading' : 'unknown') : 'down')}';

  bool get isApiHealthy {
    final s = apiStatusRaw.toLowerCase();
    return s == 'ok' || s == 'healthy' || s == 'up';
  }

  bool get k6Ready => health['k6_binary'] == true;

  String? get grafanaUrl => health['grafana_url']?.toString();
  String? get prometheusUrl => health['prometheus_url']?.toString();
  String? get minioUrl =>
      health['minio_console_url']?.toString() ??
      (health['minio'] is Map
          ? (health['minio'] as Map)['console_url']?.toString()
          : null);
  String? get qaPortalUrl =>
      health['qa_portal_url']?.toString() ?? health['portal_url']?.toString();

  int get passedCount => recentRuns.where(isRunPassed).length;
  int get failedCount => recentRuns.where(isRunFailed).length;
  int get runningCount => recentRuns.where(isRunRunning).length;
  int get otherCount {
    final accounted = passedCount + failedCount + runningCount;
    final rem = recentRuns.length - accounted;
    return rem < 0 ? 0 : rem;
  }

  ReleaseGateVerdict get releaseGateVerdict {
    if (runsLoading && recentRuns.isEmpty) return ReleaseGateVerdict.unknown;
    if (recentRuns.isEmpty) return ReleaseGateVerdict.unknown;
    if (failedCount > 0) return ReleaseGateVerdict.hold;
    if (passedCount > 0) return ReleaseGateVerdict.pass;
    return ReleaseGateVerdict.unknown;
  }

  List<Map<String, dynamic>> get failedRuns =>
      recentRuns.where(isRunFailed).toList(growable: false);

  Map<String, dynamic>? latestRunForService(String serviceId) {
    final target = serviceId.toLowerCase();
    for (final r in recentRuns) {
      final svc = '${r['service'] ?? ''}'.toLowerCase();
      if (svc == target) return r;
    }
    return null;
  }

  static bool isRunPassed(Map<String, dynamic> r) {
    final s = '${r['status'] ?? ''}'.toLowerCase();
    return r['passed'] == true || s == 'passed' || s == 'completed';
  }

  static bool isRunFailed(Map<String, dynamic> r) {
    final s = '${r['status'] ?? ''}'.toLowerCase();
    return r['passed'] == false || s == 'failed' || s == 'error';
  }

  static bool isRunRunning(Map<String, dynamic> r) {
    final s = '${r['status'] ?? ''}'.toLowerCase();
    return s == 'running' || s == 'pending' || s == 'queued';
  }

  DashboardState copyWith({
    bool? healthLoading,
    bool? catalogLoading,
    bool? runsLoading,
    Map<String, dynamic>? health,
    List<String>? services,
    Map<String, String>? serviceLabels,
    List<Map<String, dynamic>>? recentRuns,
    int? runsTotal,
    String? healthError,
    String? catalogError,
    String? runsError,
    bool clearHealthError = false,
    bool clearCatalogError = false,
    bool clearRunsError = false,
  }) {
    return DashboardState(
      healthLoading: healthLoading ?? this.healthLoading,
      catalogLoading: catalogLoading ?? this.catalogLoading,
      runsLoading: runsLoading ?? this.runsLoading,
      health: health ?? this.health,
      services: services ?? this.services,
      serviceLabels: serviceLabels ?? this.serviceLabels,
      recentRuns: recentRuns ?? this.recentRuns,
      runsTotal: runsTotal ?? this.runsTotal,
      healthError:
          clearHealthError ? null : (healthError ?? this.healthError),
      catalogError:
          clearCatalogError ? null : (catalogError ?? this.catalogError),
      runsError: clearRunsError ? null : (runsError ?? this.runsError),
    );
  }

  @override
  List<Object?> get props => [
        healthLoading,
        catalogLoading,
        runsLoading,
        health,
        services,
        serviceLabels,
        recentRuns,
        runsTotal,
        healthError,
        catalogError,
        runsError,
      ];
}

class DashboardCubit extends Cubit<DashboardState> {
  DashboardCubit(this._specs, this._runs, this._services)
      : super(const DashboardState());

  final SpecsRepository _specs;
  final RunsRepository _runs;
  final ServicesRepository _services;

  /// Loads each source independently so a slow runs query never blocks
  /// platform health or the service catalog from rendering.
  Future<void> load() async {
    emit(
      state.copyWith(
        healthLoading: true,
        catalogLoading: true,
        runsLoading: true,
        clearHealthError: true,
        clearCatalogError: true,
        clearRunsError: true,
      ),
    );
    await Future.wait([
      _loadHealth(),
      _loadCatalog(),
      _loadRuns(),
    ]);
  }

  Future<void> _loadHealth() async {
    try {
      final health = await _specs.platformHealth();
      if (isClosed) return;
      emit(state.copyWith(
        healthLoading: false,
        health: health,
        clearHealthError: true,
      ));
    } catch (e) {
      if (isClosed) return;
      emit(state.copyWith(healthLoading: false, healthError: e.toString()));
    }
  }

  Future<void> _loadCatalog() async {
    try {
      final catalog = await _services.listServices();
      if (isClosed) return;
      emit(state.copyWith(
        catalogLoading: false,
        services: catalog.ids,
        serviceLabels: catalog.labels,
        clearCatalogError: true,
      ));
    } catch (e) {
      if (isClosed) return;
      emit(state.copyWith(catalogLoading: false, catalogError: e.toString()));
    }
  }

  Future<void> _loadRuns() async {
    try {
      final runs = await _runs.listRuns(limit: 12, offset: 0);
      if (isClosed) return;
      emit(state.copyWith(
        runsLoading: false,
        recentRuns: runs.runs,
        runsTotal: runs.total,
        clearRunsError: true,
      ));
    } catch (e) {
      if (isClosed) return;
      emit(state.copyWith(runsLoading: false, runsError: e.toString()));
    }
  }
}
