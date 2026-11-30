import 'package:am_design_system/am_design_system.dart';
import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_bloc/flutter_bloc.dart';
import 'package:go_router/go_router.dart';
import 'package:shared_preferences/shared_preferences.dart';

import '../../../../core/auth/auth_service.dart';
import '../../../../core/di/injection.dart';
import '../../../../core/network/json_lists.dart';
import '../../../../core/router/app_router.dart';
import '../../../execute/presentation/pages/execute_bar.dart';

/// QA operator shell — product [GlobalSidebar] + portal-specific destinations.
class OperatorShell extends StatelessWidget {
  const OperatorShell({super.key, required this.child});

  final Widget child;

  static const _nav = <(String route, String title, IconData icon)>[
    (AppRoutes.runs, 'Runs', Icons.play_circle_outline),
    (AppRoutes.profiles, 'Profiles', Icons.tune),
    (AppRoutes.specs, 'OpenAPI', Icons.api_outlined),
    (AppRoutes.uiFlows, 'UI flows', Icons.web_asset),
  ];

  static List<SidebarItem> get _items => [
        for (final d in _nav) SidebarItem(title: d.$2, icon: d.$3, route: d.$1),
      ];

  String _activeTitle(String location) {
    for (final d in _nav) {
      if (location.startsWith(d.$1)) return d.$2;
    }
    return _nav.first.$2;
  }

  void _onNavigate(BuildContext context, String title) {
    for (final d in _nav) {
      if (d.$2 == title) {
        context.go(d.$1);
        return;
      }
    }
  }

  Future<void> _handleLogout(BuildContext context) async {
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: const Row(
          children: [
            Icon(Icons.logout_rounded, color: Colors.redAccent),
            SizedBox(width: 8),
            Text('Sign Out of QA Portal'),
          ],
        ),
        content: const Text(
          'Are you sure you want to log out of your operator session? '
          'This will clear active platform tokens and operator caches.',
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(ctx, false),
            child: const Text('Cancel'),
          ),
          ElevatedButton(
            style: ElevatedButton.styleFrom(
              backgroundColor: Colors.redAccent,
              foregroundColor: Colors.white,
            ),
            onPressed: () => Navigator.pop(ctx, true),
            child: const Text('Sign Out'),
          ),
        ],
      ),
    );

    if (confirmed == true && context.mounted) {
      await getIt<QaAuthService>().logout();
      await context.read<_ShellCubit>().logout();
      if (context.mounted) {
        context.go(AppRoutes.login);
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(
            content: Text('Successfully signed out of QA Portal session'),
            backgroundColor: Colors.blueGrey,
          ),
        );
      }
    }
  }

  Future<void> _showProfile(BuildContext context, _ShellState state) async {
    final op = state.operator;
    if (state.isLoggedOut || op == null) {
      await showDialog<void>(
        context: context,
        builder: (ctx) => AlertDialog(
          title: const Row(
            children: [
              Icon(Icons.account_circle_outlined),
              SizedBox(width: 8),
              Text('Operator Sign In'),
            ],
          ),
          content: SizedBox(
            width: 360,
            child: Column(
              mainAxisSize: MainAxisSize.min,
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                const Text(
                  'You are currently signed out of the QA Portal operator session.',
                ),
                const SizedBox(height: 12),
                Text(
                  'Connect to resume operator access using the configured environment credentials.',
                  style: Theme.of(ctx).textTheme.bodySmall,
                ),
              ],
            ),
          ),
          actions: [
            TextButton(
              onPressed: () => Navigator.pop(ctx),
              child: const Text('Cancel'),
            ),
            FilledButton.icon(
              icon: const Icon(Icons.login_rounded),
              label: const Text('Sign In as Operator'),
              onPressed: () {
                Navigator.pop(ctx);
                getIt<QaAuthService>().redirectToCentralLogin();
              },
            ),
          ],
        ),
      );
      return;
    }

    await showDialog<void>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: const Text('Profile & Settings'),
        content: SizedBox(
          width: 360,
          child: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              ListTile(
                contentPadding: EdgeInsets.zero,
                leading: CircleAvatar(
                  backgroundColor:
                      Theme.of(ctx).colorScheme.primary.withValues(alpha: 0.2),
                  child: Text(
                    () {
                      final name =
                          '${op['display_name'] ?? op['email'] ?? 'O'}';
                      return name.isEmpty ? 'O' : name[0].toUpperCase();
                    }(),
                    style: const TextStyle(fontWeight: FontWeight.bold),
                  ),
                ),
                title: Text('${op['display_name'] ?? 'Operator'}'),
                subtitle: Text('${op['email'] ?? '—'}'),
              ),
              const Divider(),
              Text('User id: ${op['user_id'] ?? '—'}'),
              const SizedBox(height: 8),
              Text(
                'QA portal uses SPT operator credentials from api-load (.env). '
                'Theme toggle is on the sidebar.',
                style: Theme.of(ctx).textTheme.bodySmall,
              ),
            ],
          ),
        ),
        actions: [
          OutlinedButton(
            style: OutlinedButton.styleFrom(foregroundColor: Colors.redAccent),
            onPressed: () {
              Navigator.pop(ctx);
              _handleLogout(context);
            },
            child: const Text('Sign Out'),
          ),
          TextButton(
              onPressed: () => Navigator.pop(ctx), child: const Text('Close')),
        ],
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final location = GoRouterState.of(context).uri.path;
    final theme = Theme.of(context);
    final isDark = theme.brightness == Brightness.dark;

    return BlocProvider(
      create: (_) => _ShellCubit(getIt<Dio>())..refresh(),
      child: Scaffold(
        body: Row(
          children: [
            BlocBuilder<_ShellCubit, _ShellState>(
              builder: (context, shell) {
                return BlocBuilder<ThemeCubit, ThemeState>(
                  builder: (context, themeState) {
                    final op = shell.operator;
                    final isLoggedOut = shell.isLoggedOut || op == null;
                    return GlobalSidebar(
                      activeNavItem: _activeTitle(location),
                      items: _items,
                      isDarkMode: themeState.isDarkMode || isDark,
                      userName: isLoggedOut
                          ? null
                          : (op['display_name']?.toString() ?? 'Operator'),
                      userEmail:
                          isLoggedOut ? 'Signed out' : op['email']?.toString(),
                      onThemeToggle: () =>
                          context.read<ThemeCubit>().toggleTheme(),
                      onProfileTap: () => _showProfile(context, shell),
                      onLogout:
                          isLoggedOut ? null : () => _handleLogout(context),
                      onNavigate: (title) => _onNavigate(context, title),
                    );
                  },
                );
              },
            ),
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  Material(
                    elevation: 0,
                    color: theme.colorScheme.surface,
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.stretch,
                      children: [
                        BlocBuilder<_ShellCubit, _ShellState>(
                          builder: (context, shell) {
                            return ExecuteBar(
                              apiOk: shell.apiOk && shell.k6Ok != false,
                              apiMessage: shell.k6Ok == false
                                  ? 'k6 missing'
                                  : shell.message,
                              onClearCache: () =>
                                  context.read<_ShellCubit>().clearCache(),
                            );
                          },
                        ),
                        BlocBuilder<_ShellCubit, _ShellState>(
                          builder: (context, shell) {
                            final auth = getIt<QaAuthService>();
                            final isAuth = auth.isAuthenticated &&
                                auth.currentUser != null;
                            if (isAuth) return const SizedBox.shrink();

                            return Container(
                              padding: const EdgeInsets.symmetric(
                                  horizontal: 20, vertical: 10),
                              decoration: const BoxDecoration(
                                color: Color(0xFF1E293B),
                                border: Border(
                                  top: BorderSide(color: Color(0xFF334155)),
                                  bottom: BorderSide(color: Color(0xFF334155)),
                                ),
                              ),
                              child: Row(
                                children: [
                                  const Icon(Icons.shield_outlined,
                                      color: Color(0xFF38BDF8), size: 20),
                                  const SizedBox(width: 12),
                                  const Expanded(
                                    child: Text(
                                      'You are browsing as Guest. Sign in with AM Apps Dev to access QA operator controls.',
                                      style: TextStyle(
                                        color: Color(0xFFCBD5E1),
                                        fontSize: 13,
                                      ),
                                    ),
                                  ),
                                  FilledButton.icon(
                                    style: FilledButton.styleFrom(
                                      backgroundColor: const Color(0xFF38BDF8),
                                      foregroundColor: const Color(0xFF0F172A),
                                      padding: const EdgeInsets.symmetric(
                                          horizontal: 16, vertical: 8),
                                    ),
                                    icon: const Icon(Icons.login_rounded,
                                        size: 16),
                                    label: const Text(
                                      'Sign In with AM Apps Dev',
                                      style: TextStyle(
                                          fontWeight: FontWeight.bold),
                                    ),
                                    onPressed: () {
                                      getIt<QaAuthService>()
                                          .redirectToCentralLogin();
                                    },
                                  ),
                                ],
                              ),
                            );
                          },
                        ),
                      ],
                    ),
                  ),
                  const Divider(height: 1),
                  Expanded(child: child),
                ],
              ),
            ),
          ],
        ),
      ),
    );
  }
}

class _ShellState {
  const _ShellState({
    this.apiOk = false,
    this.k6Ok,
    this.grafanaUrl,
    this.minioUrl,
    this.operator,
    this.message,
    this.isLoggedOut = false,
  });

  final bool apiOk;
  final bool? k6Ok;
  final String? grafanaUrl;
  final String? minioUrl;
  final Map<String, dynamic>? operator;
  final String? message;
  final bool isLoggedOut;

  _ShellState copyWith({
    bool? apiOk,
    bool? k6Ok,
    String? grafanaUrl,
    String? minioUrl,
    Map<String, dynamic>? operator,
    String? message,
    bool? isLoggedOut,
    bool clearOperator = false,
  }) {
    return _ShellState(
      apiOk: apiOk ?? this.apiOk,
      k6Ok: k6Ok ?? this.k6Ok,
      grafanaUrl: grafanaUrl ?? this.grafanaUrl,
      minioUrl: minioUrl ?? this.minioUrl,
      operator: clearOperator ? null : (operator ?? this.operator),
      message: message,
      isLoggedOut: isLoggedOut ?? this.isLoggedOut,
    );
  }
}

class _ShellCubit extends Cubit<_ShellState> {
  _ShellCubit(this._dio) : super(const _ShellState());

  static const _signedOutKey = 'qa_portal_signed_out';
  final Dio _dio;

  Future<void> refresh() async {
    try {
      final auth = getIt<QaAuthService>();
      final isAuth = auth.isAuthenticated && auth.currentUser != null;

      final prefs = await SharedPreferences.getInstance();
      final isSignedOut = !isAuth && (prefs.getBool(_signedOutKey) ?? false);
      if (isSignedOut) {
        emit(
          state.copyWith(
            apiOk: true,
            isLoggedOut: true,
            clearOperator: true,
            message: 'Signed out',
          ),
        );
        return;
      }

      Map<String, dynamic>? op;
      if (isAuth) {
        op = {
          'display_name': auth.currentUser!.username,
          'email': auth.currentUser!.email ?? auth.currentUser!.username,
          'roles': auth.currentUser!.roles,
        };
      }

      Map<String, dynamic> data = {};
      try {
        final res = await _dio.get<dynamic>('/api/platform/health');
        data = asMap(res.data);
        op ??= data['operator'] is Map
            ? Map<String, dynamic>.from(data['operator'] as Map)
            : null;
      } catch (_) {}

      emit(
        _ShellState(
          apiOk: true,
          k6Ok: data['k6_binary'] == true,
          grafanaUrl: data['grafana_url']?.toString(),
          minioUrl: data['minio_console_url']?.toString() ??
              (data['minio'] is Map
                  ? (data['minio'] as Map)['console_url']?.toString()
                  : null),
          operator: op,
          message:
              data['k6_binary'] == true ? null : 'k6 binary missing on agent',
          isLoggedOut: !isAuth && op == null,
        ),
      );
    } catch (e) {
      emit(
        _ShellState(
          apiOk: false,
          k6Ok: false,
          message: e.toString(),
          operator: state.operator,
          grafanaUrl: state.grafanaUrl,
          minioUrl: state.minioUrl,
          isLoggedOut: state.isLoggedOut,
        ),
      );
    }
  }

  Future<void> clearCache() async {
    try {
      await _dio.post<dynamic>('/api/platform/clear-cache');
      emit(state.copyWith(message: 'Cache cleared'));
      await refresh();
    } catch (e) {
      emit(state.copyWith(message: e.toString()));
    }
  }

  Future<void> logout() async {
    try {
      await _dio.post<dynamic>('/api/platform/clear-cache');
    } catch (_) {}
    try {
      final prefs = await SharedPreferences.getInstance();
      await prefs.setBool(_signedOutKey, true);
    } catch (_) {}
    emit(
      state.copyWith(
        isLoggedOut: true,
        clearOperator: true,
        message: 'Logged out of QA portal',
      ),
    );
  }

  Future<void> login() async {
    try {
      final prefs = await SharedPreferences.getInstance();
      await prefs.remove(_signedOutKey);
    } catch (_) {}
    emit(state.copyWith(isLoggedOut: false));
    await refresh();
  }
}
