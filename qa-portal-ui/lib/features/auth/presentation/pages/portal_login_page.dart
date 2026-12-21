import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:get_it/get_it.dart';
import 'package:go_router/go_router.dart';
import 'package:shared_preferences/shared_preferences.dart';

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
  bool _showSignedOut = false;

  @override
  void initState() {
    super.initState();
    _handleSsoOrRedirect();
  }

  void _handleSsoOrRedirect() {
    final auth = GetIt.instance<QaAuthService>();
    // A completed handoff leaves qa_sso in the URL until the router changes
    // location. On a hard refresh the one-time handoff is already consumed;
    // the persisted QA session is the source of truth in that case.
    if (auth.isAuthenticated) {
      WidgetsBinding.instance.addPostFrameCallback((_) {
        if (mounted) context.go(AppRoutes.uiFlows);
      });
      return;
    }

    if (Uri.base.queryParameters['qa_sso'] == '1') {
      WidgetsBinding.instance.addPostFrameCallback((_) async {
        if (!mounted) return;
        try {
          final nextPath = await auth.acceptCentralHandoff();
          if (mounted) context.go(nextPath);
        } catch (e) {
          if (mounted) {
            setState(() {
              _loginError = _readableAuthError(e);
            });
          }
        }
      });
      return;
    }

    // Explicit sign-out must stop here. Otherwise the page immediately sends
    // the still-live AM Central browser session back and looks like logout did
    // nothing.
    SharedPreferences.getInstance().then((prefs) {
      if (!mounted) return;
      if (prefs.getBool('qa_portal_signed_out') == true) {
        setState(() => _showSignedOut = true);
      } else {
        auth.redirectToCentralLogin();
      }
    });
  }

  String _readableAuthError(Object error) {
    if (error is DioException) {
      final data = error.response?.data;
      final detail = data is Map ? data['detail']?.toString() : null;
      if (error.response?.statusCode == 409) {
        return detail?.isNotEmpty == true
            ? 'Your AM account was verified, but its QA account link needs an administrator to review it. $detail'
            : 'Your AM account is not linked to a QA Portal account yet. Ask a QA administrator to link the account, then retry.';
      }
      if (detail?.isNotEmpty == true) return detail!;
      return 'Could not complete sign-in (HTTP ${error.response?.statusCode ?? 'network error'}). Please retry.';
    }
    return error.toString().replaceFirst('Exception: ', '');
  }

  Future<void> _startSignIn() async {
    final prefs = await SharedPreferences.getInstance();
    await prefs.remove('qa_portal_signed_out');
    if (!mounted) return;
    setState(() {
      _showSignedOut = false;
      _loginError = null;
    });
    GetIt.instance<QaAuthService>().redirectToCentralLogin();
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Scaffold(
      body: Center(
        child: _loginError == null && !_showSignedOut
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
                        _showSignedOut
                            ? 'You are signed out of the QA Portal.'
                            : _loginError!,
                        textAlign: TextAlign.center,
                        style: theme.textTheme.bodyMedium,
                      ),
                      const SizedBox(height: 20),
                      FilledButton.icon(
                        onPressed: _startSignIn,
                        icon: const Icon(Icons.login_rounded),
                        label: Text(
                          _showSignedOut
                              ? 'Sign in again'
                              : 'Retry Asrax Sign In',
                        ),
                      ),
                    ],
                  ),
                ),
              ),
      ),
    );
  }
}
