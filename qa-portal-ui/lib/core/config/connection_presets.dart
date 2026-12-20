/// Named API origins the portal can switch at runtime (desktop Contabo dig config).
class ConnectionPreset {
  const ConnectionPreset({
    required this.id,
    required this.label,
    required this.apiBase,
  });

  final String id;
  final String label;
  final String apiBase;

  static const local = ConnectionPreset(
    id: 'local',
    label: 'Local',
    apiBase: 'http://localhost:8150',
  );

  static const contaboDig = ConnectionPreset(
    id: 'contabo-dig',
    label: 'Contabo dig',
    apiBase: 'https://qa-dev.asrax.in/qa',
  );

  static const preprod = ConnectionPreset(
    id: 'preprod',
    label: 'Preprod',
    apiBase: 'https://am-preprod.asrax.in/qa',
  );

  static const prod = ConnectionPreset(
    id: 'prod',
    label: 'Prod',
    apiBase: 'https://am.asrax.in/qa',
  );

  static const all = <ConnectionPreset>[local, contaboDig, preprod, prod];

  static ConnectionPreset? byId(String? id) {
    if (id == null || id.isEmpty) return null;
    for (final p in all) {
      if (p.id == id) return p;
    }
    return null;
  }

  static ConnectionPreset? byApiBase(String? base) {
    final b = (base ?? '').replaceAll(RegExp(r'/$'), '');
    if (b.isEmpty) return null;
    for (final p in all) {
      if (p.apiBase == b) return p;
    }
    // Same-origin hosted under /qa on dig Contabo dig Contabo dig host.
    if (b == '/qa' ||
        b.endsWith('qa-dev.asrax.in/qa') ||
        b.endsWith('am-dev.asrax.in/qa')) {
      return contaboDig;
    }
    if (b.endsWith('am-preprod.asrax.in/qa')) return preprod;
    if (b.endsWith('am.asrax.in/qa') && !b.contains('preprod') && !b.contains('dev')) {
      return prod;
    }
    return null;
  }

  /// Map Specs AM env (dev|preprod|prod) → remote Contabo dig Contabo dig QA agent.
  /// Keeps [local] when already on localhost so laptop dig Contabo dig Contabo dig is unchanged.
  static ConnectionPreset forAmEnvironment(
    String environment, {
    ConnectionPreset? current,
  }) {
    final env = environment.trim().toLowerCase();
    if (current == local || (current?.apiBase.contains('localhost') ?? false)) {
      return local;
    }
    return switch (env) {
      'preprod' => preprod,
      'prod' => prod,
      _ => contaboDig, // dig Contabo dig Contabo dig / dig Contabo dig Contabo dig
    };
  }

  /// AM env implied by a connection (for keeping dropdowns in sync).
  static String amEnvironmentFor(ConnectionPreset preset) {
    if (preset.id == preprod.id) return 'preprod';
    if (preset.id == prod.id) return 'prod';
    if (preset.id == contaboDig.id) return 'dev';
    return 'dev';
  }
}
