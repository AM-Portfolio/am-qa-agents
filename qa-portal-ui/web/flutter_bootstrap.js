{{flutter_js}}
{{flutter_build_config}}

// Flutter's default loader gives main.dart.js a stable URL. Add the immutable
// release id so CDNs and existing service workers cannot reuse an older bundle.
const qaPortalBuildId = '__QA_PORTAL_BUILD_ID__';
for (const build of _flutter.buildConfig.builds) {
  if (build.mainJsPath) {
    const entrypoint = new URL(build.mainJsPath, document.baseURI);
    entrypoint.searchParams.set('v', qaPortalBuildId);
    build.mainJsPath = entrypoint.toString();
  }
}

_flutter.loader.load({
  serviceWorkerSettings: {
    serviceWorkerVersion: qaPortalBuildId,
  },
});
