import 'package:am_design_system/am_design_system.dart';
import 'package:dio/dio.dart';
import 'package:get_it/get_it.dart';

import '../auth/auth_service.dart';
import '../config/portal_config.dart';
import '../config/portal_runtime.dart';
import '../network/api_client.dart';
import '../../features/runs/data/runs_repository.dart';
import '../../features/profiles/data/profiles_repository.dart';
import '../../features/execute/data/execute_repository.dart';
import '../../features/services/data/services_repository.dart';
import '../../features/specs/data/specs_repository.dart';
import '../../features/flows/data/flows_repository.dart';
import '../../features/ui_flows/data/ui_flows_repository.dart';

final getIt = GetIt.instance;

Future<void> configureDependencies() async {
  if (!getIt.isRegistered<PortalConfig>()) {
    getIt.registerSingleton<PortalConfig>(PortalConfig.fromEnvironment());
  }
  if (!getIt.isRegistered<PortalRuntime>()) {
    getIt.registerSingleton<PortalRuntime>(
      PortalRuntime.fromConfig(getIt<PortalConfig>()),
    );
  }

  if (!getIt.isRegistered<ThemeRepository>()) {
    getIt.registerLazySingleton<ThemeRepository>(() => ThemeRepository());
  }
  if (!getIt.isRegistered<ThemeCubit>()) {
    getIt.registerLazySingleton<ThemeCubit>(
      () => ThemeCubit(getIt<ThemeRepository>()),
    );
  }

  if (!getIt.isRegistered<Dio>()) {
    getIt.registerLazySingleton<Dio>(() {
      final runtime = getIt<PortalRuntime>();
      return Dio(
        BaseOptions(
          baseUrl: runtime.apiBase,
          connectTimeout: const Duration(seconds: 45),
          receiveTimeout: const Duration(seconds: 90),
          headers: {'Accept': 'application/json'},
        ),
      );
    });
  }

  if (!getIt.isRegistered<QaAuthService>()) {
    final auth = QaAuthService(config: getIt<PortalConfig>(), dio: getIt<Dio>());
    await auth.init();
    getIt.registerSingleton<QaAuthService>(auth);
  }

  if (!getIt.isRegistered<ApiClient>()) {
    getIt.registerLazySingleton<ApiClient>(() => ApiClient(getIt<Dio>()));
  }
  if (!getIt.isRegistered<RunsRepository>()) {
    getIt.registerLazySingleton<RunsRepository>(
      () => RunsRepository(getIt<ApiClient>()),
    );
  }
  if (!getIt.isRegistered<ProfilesRepository>()) {
    getIt.registerLazySingleton<ProfilesRepository>(
      () => ProfilesRepository(getIt<ApiClient>()),
    );
  }
  if (!getIt.isRegistered<ExecuteRepository>()) {
    getIt.registerLazySingleton<ExecuteRepository>(
      () => ExecuteRepository(getIt<ApiClient>()),
    );
  }
  if (!getIt.isRegistered<SpecsRepository>()) {
    getIt.registerLazySingleton<SpecsRepository>(
      () => SpecsRepository(getIt<ApiClient>()),
    );
  }
  if (!getIt.isRegistered<ServicesRepository>()) {
    getIt.registerLazySingleton<ServicesRepository>(
      () => ServicesRepository(getIt<ApiClient>(), getIt<SpecsRepository>()),
    );
  }
  if (!getIt.isRegistered<UiFlowsRepository>()) {
    getIt.registerLazySingleton<UiFlowsRepository>(
      () => UiFlowsRepository(getIt<ApiClient>()),
    );
  }
  if (!getIt.isRegistered<FlowsRepository>()) {
    getIt.registerLazySingleton<FlowsRepository>(
      () => FlowsRepository(getIt<ApiClient>()),
    );
  }
}
