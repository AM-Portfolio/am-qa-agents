import 'package:flutter/material.dart';
import 'package:get_it/get_it.dart';
import 'package:go_router/go_router.dart';

import '../../../../core/auth/auth_service.dart';
import '../../../../core/router/app_router.dart';

/// Auto-redirects unauthenticated users to Asrax Central Login and completes
/// the one-time handoff when returning with `?qa_sso=1`.
class PortalLoginPage extends StatefulWidget {
  const PortalLoginPage({super.key});

  @override
  State<PortalLoginPage> createState() => _PortalLoginPageState();
}

class _PortalLoginPageState extends State<PortalLoginPage> {
  String? _loginError;

  @override
  void initState() {
    super.initState();
    _handleSsoOrRedirect();
  }

  void _handleSsoOrRedirect() {
    final auth = GetIt.instance<QaAuthService>();
    if (Uri.base.queryParameters['qa_sso'] == '1') {
      WidgetsBinding.instance.addPostFrameCallback((_) async {
        if (!mounted) return;
        try {
          final nextPath = await auth.acceptCentralHandoff();
          if (mounted) context.go(nextPath);
        } catch (e) {
          if (mounted) {
            setState(() {
              _loginError = e.toString().replaceFirst('Exception: ', '');
            });
          }
        }
      });
      return;
    }

    if (auth.isAuthenticated) {
      WidgetsBinding.instance.addPostFrameCallback((_) {
        if (mounted) context.go(AppRoutes.uiFlows);
      });
      return;
    }

    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (mounted) auth.redirectToCentralLogin();
    });
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Scaffold(
      body: Center(
        child: _loginError == null
            ? Column(
                mainAxisSize: MainAxisSize.min,
                children: [
                  const CircularProgressIndicator(),
                  const SizedBox(height: 16),
                  Text(
                    'Signing in with Asrax…',
                    style: theme.textTheme.bodyMedium,
                  ),
                ],
              )
            : ConstrainedBox(
                constraints: const BoxConstraints(maxWidth: 420),
                child: Padding(
                  padding: const EdgeInsets.all(24),
                  child: Column(
                    mainAxisSize: MainAxisSize.min,
                    children: [
                      Icon(
                        Icons.error_outline_rounded,
                        size: 40,
                        color: theme.colorScheme.error,
                      ),
                      const SizedBox(height: 12),
                      Text(
                        _loginError!,
                        textAlign: TextAlign.center,
                        style: theme.textTheme.bodyMedium,
                      ),
                      const SizedBox(height: 20),
                      FilledButton.icon(
                        onPressed: () {
                          setState(() => _loginError = null);
                          GetIt.instance<QaAuthService>()
                              .redirectToCentralLogin();
                        },
                        icon: const Icon(Icons.login_rounded),
                        label: const Text('Retry Asrax Sign In'),
                      ),
                    ],
                  ),
                ),
              ),
      ),
    );
  }
}
