import 'package:am_auth_ui/am_auth_ui.dart' as auth_ui;
import 'package:am_design_system/am_design_system.dart';
import 'package:flutter/material.dart';
import 'package:flutter_bloc/flutter_bloc.dart';
import 'package:go_router/go_router.dart';

import 'core/auth/auth_service.dart';
import 'core/di/injection.dart';
import 'core/router/app_router.dart';

class QaPortalApp extends StatefulWidget {
  const QaPortalApp({super.key});

  @override
  State<QaPortalApp> createState() => _QaPortalAppState();
}

class _QaPortalAppState extends State<QaPortalApp> {
  late final ThemeCubit _themeCubit;
  late final GoRouter _router;

  @override
  void initState() {
    super.initState();
    _themeCubit = getIt<ThemeCubit>();
    _router = createPortalRouter();
  }

  @override
  Widget build(BuildContext context) {
    return MultiBlocProvider(
      providers: [
        BlocProvider.value(value: _themeCubit),
        BlocProvider<auth_ui.AuthCubit>(
          create: (_) => getIt<auth_ui.AuthCubit>(),
        ),
      ],
      child: BlocListener<auth_ui.AuthCubit, auth_ui.AuthState>(
        listener: (context, authState) async {
          if (authState is auth_ui.Unauthenticated) {
            final qaAuth = getIt<QaAuthService>();
            if (qaAuth.isAuthenticated) {
              await qaAuth.logout();
              _router.go(AppRoutes.login);
            }
          }
        },
        child: BlocBuilder<ThemeCubit, ThemeState>(
          builder: (context, themeState) {
            return MaterialApp.router(
              title: 'AM QA Portal',
              debugShowCheckedModeBanner: false,
              theme: themeState.lightTheme,
              darkTheme: themeState.darkTheme,
              themeMode: themeState.themeMode,
              routerConfig: _router,
            );
          },
        ),
      ),
    );
  }
}
