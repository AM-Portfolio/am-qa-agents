import 'dart:html' as html;

import 'package:dio/dio.dart';

const _authBaseUrl = String.fromEnvironment(
  'AUTH_BASE_URL',
  defaultValue: 'https://am-dev.asrax.in',
);

const _identityBaseUrl = String.fromEnvironment(
  'IDENTITY_BASE_URL',
  defaultValue: 'https://am-dev.asrax.in/identity',
);

const _accessTokenKey = 'am_qa_access_token';
const _refreshTokenKey = 'am_qa_refresh_token';

bool hasCentralSession() {
  final token = html.window.localStorage[_accessTokenKey]?.trim() ?? '';
  return token.isNotEmpty;
}

Future<bool> bootstrapCentralSso() async {
  final uri = Uri.base;
  final code = uri.queryParameters['handoff']?.trim();
  if (code == null || code.isEmpty) {
    return hasCentralSession();
  }

  var exchanged = false;
  try {
    final dio = Dio(
      BaseOptions(
        connectTimeout: const Duration(seconds: 15),
        receiveTimeout: const Duration(seconds: 15),
      ),
    );
    final resp = await dio.post<Map<String, dynamic>>(
      '${_identityBaseUrl.replaceAll(RegExp(r'/$'), '')}/auth/handoff/exchange',
      data: {'code': code},
    );
    final access = resp.data?['access_token'] as String?;
    final refresh = resp.data?['refresh_token'] as String?;
    if (access != null && access.isNotEmpty) {
      html.window.localStorage[_accessTokenKey] = access;
      if (refresh != null && refresh.isNotEmpty) {
        html.window.localStorage[_refreshTokenKey] = refresh;
      }
      exchanged = true;
    }
  } catch (_) {}

  final nextParams = Map<String, String>.from(uri.queryParameters)
    ..remove('handoff');
  final cleaned = uri.replace(
    queryParameters: nextParams.isEmpty ? null : nextParams,
  );
  html.window.history.replaceState(null, '', cleaned.toString());
  return exchanged || hasCentralSession();
}

void redirectToCentralLogin() {
  final base = _authBaseUrl.replaceAll(RegExp(r'/$'), '');
  final target =
      '$base/login?redirect=${Uri.encodeComponent(Uri.base.toString())}';
  html.window.location.replace(target);
}
