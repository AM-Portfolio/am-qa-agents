import 'package:am_design_system/am_design_system.dart';
import 'package:flutter/material.dart';
import 'package:url_launcher/url_launcher.dart';

import '../dashboard_cubit.dart';

class DashboardConsolesFooter extends StatelessWidget {
  const DashboardConsolesFooter({super.key, required this.state});

  final DashboardState state;

  Future<void> _open(String? url) async {
    if (url == null || url.isEmpty) return;
    final uri = Uri.tryParse(url);
    if (uri == null) return;
    await launchUrl(uri, mode: LaunchMode.externalApplication);
  }

  @override
  Widget build(BuildContext context) {
    final c = context.colors;
    return GlassCard(
      padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 10),
      child: Wrap(
        spacing: 8,
        runSpacing: 8,
        crossAxisAlignment: WrapCrossAlignment.center,
        alignment: WrapAlignment.spaceBetween,
        children: [
          Wrap(
            spacing: 6,
            runSpacing: 6,
            crossAxisAlignment: WrapCrossAlignment.center,
            children: [
              Text(
                'Consoles:',
                style: TextStyle(
                  fontSize: 10.5,
                  fontWeight: FontWeight.w600,
                  color: c.textSecondary,
                ),
              ),
              _FooterLink(
                label: 'Grafana ↗',
                url: state.grafanaUrl,
                onTap: () => _open(state.grafanaUrl),
              ),
              _FooterLink(
                label: 'Prometheus ↗',
                url: state.prometheusUrl,
                onTap: () => _open(state.prometheusUrl),
              ),
              _FooterLink(
                label: 'MinIO ↗',
                url: state.minioUrl,
                onTap: () => _open(state.minioUrl),
              ),
              _FooterLink(
                label: 'Cluster Portal ↗',
                url: state.qaPortalUrl,
                onTap: () => _open(state.qaPortalUrl),
              ),
            ],
          ),
          Text(
            '${state.services.length} services · ${state.runsTotal} total runs',
            style: TextStyle(fontSize: 10.5, color: c.textSecondary),
          ),
        ],
      ),
    );
  }
}

class _FooterLink extends StatelessWidget {
  const _FooterLink({
    required this.label,
    required this.url,
    required this.onTap,
  });

  final String label;
  final String? url;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    final c = context.colors;
    final enabled = url != null && url!.isNotEmpty;
    return InkWell(
      onTap: enabled ? onTap : null,
      borderRadius: BorderRadius.circular(6),
      child: Container(
        padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 4),
        decoration: BoxDecoration(
          color: c.surface.withOpacity(enabled ? 0.65 : 0.25),
          borderRadius: BorderRadius.circular(6),
          border: Border.all(color: c.border.withOpacity(enabled ? 0.7 : 0.35)),
        ),
        child: Text(
          label,
          style: TextStyle(
            fontSize: 10.5,
            fontWeight: FontWeight.w600,
            color: enabled ? c.textPrimary : c.textSecondary.withOpacity(0.55),
          ),
        ),
      ),
    );
  }
}
