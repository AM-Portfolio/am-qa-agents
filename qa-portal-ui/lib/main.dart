import 'package:flutter/foundation.dart' show kIsWeb;
import 'package:flutter/material.dart';

import 'app.dart';
import 'core/auth/central_sso.dart';
import 'core/di/injection.dart';
import 'core/update/desktop_updater.dart';

Future<void> main() async {
  WidgetsFlutterBinding.ensureInitialized();
  if (kIsWeb) {
    final signedIn = await bootstrapCentralSso();
    if (!signedIn) {
      redirectToCentralLogin();
      await Future<void>.delayed(const Duration(seconds: 5));
      return;
    }
  }
  await configureDependencies();
  // Fire-and-forget; no-op on web / unpackaged debug builds.
  // ignore: unawaited_futures
  checkDesktopUpdates();
  runApp(const QaPortalApp());
}
