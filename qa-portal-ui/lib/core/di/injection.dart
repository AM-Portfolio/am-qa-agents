import 'package:am_auth_ui/am_auth_ui.dart' as auth_ui;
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

  _registerAuthModuleDependencies();
}

void _registerAuthModuleDependencies() {
  if (!getIt.isRegistered<auth_ui.SecureStorageService>()) {
    getIt.registerLazySingleton<auth_ui.SecureStorageService>(
      () => auth_ui.SecureStorageService(),
    );
  }
  if (!getIt.isRegistered<auth_ui.MockDataService>()) {
    getIt.registerLazySingleton<auth_ui.MockDataService>(
      () => auth_ui.MockDataService(),
    );
  }
  if (!getIt.isRegistered<auth_ui.GoogleSignInService>()) {
    getIt.registerLazySingleton<auth_ui.GoogleSignInService>(
      () => auth_ui.GoogleSignInService(),
    );
  }
  if (!getIt.isRegistered<Dio>(instanceName: 'authDio')) {
    getIt.registerLazySingleton<Dio>(
      () => Dio(
        BaseOptions(
          connectTimeout: const Duration(seconds: 15),
          receiveTimeout: const Duration(seconds: 30),
        ),
      ),
      instanceName: 'authDio',
    );
  }
  if (!getIt.isRegistered<auth_ui.MockAuthDataSource>()) {
    getIt.registerLazySingleton<auth_ui.MockAuthDataSource>(
      () => auth_ui.MockAuthDataSource(getIt<auth_ui.MockDataService>()),
    );
  }
  if (!getIt.isRegistered<auth_ui.AuthRemoteDataSource>()) {
    getIt.registerLazySingleton<auth_ui.AuthRemoteDataSource>(
      () => auth_ui.AuthRemoteDataSource(getIt<Dio>(instanceName: 'authDio')),
    );
  }
  if (!getIt.isRegistered<auth_ui.IdentityAuthRemoteDataSource>()) {
    getIt.registerLazySingleton<auth_ui.IdentityAuthRemoteDataSource>(
      () => auth_ui.IdentityAuthRemoteDataSource(
        getIt<Dio>(instanceName: 'authDio'),
      ),
    );
  }
  if (!getIt.isRegistered<auth_ui.AuthRepository>()) {
    getIt.registerLazySingleton<auth_ui.AuthRepository>(
      () => auth_ui.AuthRepositoryImpl(
        getIt<auth_ui.MockAuthDataSource>(),
        getIt<auth_ui.AuthRemoteDataSource>(),
        getIt<auth_ui.IdentityAuthRemoteDataSource>(),
        getIt<auth_ui.SecureStorageService>(),
        getIt<auth_ui.GoogleSignInService>(),
      ),
    );
  }
  if (!getIt.isRegistered<auth_ui.EmailLoginUseCase>()) {
    getIt.registerLazySingleton<auth_ui.EmailLoginUseCase>(
      () => auth_ui.EmailLoginUseCase(getIt<auth_ui.AuthRepository>()),
    );
  }
  if (!getIt.isRegistered<auth_ui.GoogleLoginUseCase>()) {
    getIt.registerLazySingleton<auth_ui.GoogleLoginUseCase>(
      () => auth_ui.GoogleLoginUseCase(getIt<auth_ui.AuthRepository>()),
    );
  }
  if (!getIt.isRegistered<auth_ui.DemoLoginUseCase>()) {
    getIt.registerLazySingleton<auth_ui.DemoLoginUseCase>(
      () => auth_ui.DemoLoginUseCase(getIt<auth_ui.AuthRepository>()),
    );
  }
  if (!getIt.isRegistered<auth_ui.LogoutUseCase>()) {
    getIt.registerLazySingleton<auth_ui.LogoutUseCase>(
      () => auth_ui.LogoutUseCase(getIt<auth_ui.AuthRepository>()),
    );
  }
  if (!getIt.isRegistered<auth_ui.CheckAuthStatusUseCase>()) {
    getIt.registerLazySingleton<auth_ui.CheckAuthStatusUseCase>(
      () => auth_ui.CheckAuthStatusUseCase(getIt<auth_ui.AuthRepository>()),
    );
  }
  if (!getIt.isRegistered<auth_ui.GetCurrentUserUseCase>()) {
    getIt.registerLazySingleton<auth_ui.GetCurrentUserUseCase>(
      () => auth_ui.GetCurrentUserUseCase(getIt<auth_ui.AuthRepository>()),
    );
  }
  if (!getIt.isRegistered<auth_ui.RegisterUseCase>()) {
    getIt.registerLazySingleton<auth_ui.RegisterUseCase>(
      () => auth_ui.RegisterUseCase(getIt<auth_ui.AuthRepository>()),
    );
  }
  if (!getIt.isRegistered<auth_ui.AuthCubit>()) {
    getIt.registerFactory<auth_ui.AuthCubit>(
      () => auth_ui.AuthCubit(
        emailLoginUseCase: getIt<auth_ui.EmailLoginUseCase>(),
        googleLoginUseCase: getIt<auth_ui.GoogleLoginUseCase>(),
        demoLoginUseCase: getIt<auth_ui.DemoLoginUseCase>(),
        logoutUseCase: getIt<auth_ui.LogoutUseCase>(),
        checkAuthStatusUseCase: getIt<auth_ui.CheckAuthStatusUseCase>(),
        getCurrentUserUseCase: getIt<auth_ui.GetCurrentUserUseCase>(),
        registerUseCase: getIt<auth_ui.RegisterUseCase>(),
        authRepository: getIt<auth_ui.AuthRepository>(),
      ),
    );
  }
}
