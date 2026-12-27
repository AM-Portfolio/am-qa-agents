import 'package:am_design_system/am_design_system.dart';
import 'package:flutter/material.dart';
import 'package:go_router/go_router.dart';

import '../../../../core/router/app_router.dart';
import '../dashboard_cubit.dart';

class DashboardServiceTiles extends StatelessWidget {
  const DashboardServiceTiles({super.key, required this.state});

  final DashboardState state;

  @override
  Widget build(BuildContext context) {
    final c = context.colors;

    if (state.catalogLoading && state.services.isEmpty) {
      return GlassCard(
        padding: const EdgeInsets.all(14),
        child: Row(
          children: [
            SizedBox(
              width: 14,
              height: 14,
              child: CircularProgressIndicator(
                strokeWidth: 2,
                color: c.textSecondary,
              ),
            ),
            const SizedBox(width: 10),
            Text(
              'Loading catalog services…',
              style: TextStyle(fontSize: 12, color: c.textSecondary),
            ),
          ],
        ),
      );
    }

    if (state.services.isEmpty) {
      return GlassCard(
        padding: const EdgeInsets.all(14),
        child: Text(
          state.catalogError ?? 'No services in catalog yet.',
          style: TextStyle(fontSize: 12, color: c.textSecondary),
        ),
      );
    }

    final featured = state.services.take(3).toList();
    final remaining = state.services.length - featured.length;

    return LayoutBuilder(
      builder: (context, constraints) {
        final isWide = constraints.maxWidth >= 900;
        final tiles = <Widget>[
          for (final id in featured) _ServiceTile(state: state, serviceId: id),
          if (remaining > 0)
            _MoreServicesTile(
              count: remaining,
              onTap: () => context.go(AppRoutes.services),
            )
          else if (state.services.length > featured.length)
            const SizedBox.shrink(),
        ];

        if (isWide) {
          return Row(
            children: [
              for (var i = 0; i < tiles.length; i++) ...[
                Expanded(child: tiles[i]),
                if (i != tiles.length - 1) const SizedBox(width: 12),
              ],
            ],
          );
        }

        return Wrap(
          spacing: 10,
          runSpacing: 10,
          children: [
            for (final t in tiles)
              SizedBox(
                width: (constraints.maxWidth - 10) / 2,
                child: t,
              ),
          ],
        );
      },
    );
  }
}

class _ServiceTile extends StatelessWidget {
  const _ServiceTile({required this.state, required this.serviceId});

  final DashboardState state;
  final String serviceId;

  @override
  Widget build(BuildContext context) {
    final c = context.colors;
    final label = state.serviceLabels[serviceId] ?? serviceId;
    final latest = state.latestRunForService(serviceId);

    final (pillText, color, meta, progress) = _resolveTile(context, latest);

    return InkWell(
      onTap: () => context.go('${AppRoutes.services}/$serviceId'),
      borderRadius: BorderRadius.circular(14),
      child: Container(
        padding: const EdgeInsets.all(13),
        decoration: BoxDecoration(
          color: c.surface.withOpacity(0.86),
          borderRadius: BorderRadius.circular(14),
          border: Border.all(color: color.withOpacity(0.32)),
        ),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              children: [
                Expanded(
                  child: Text(
                    label,
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                    style: TextStyle(
                      fontSize: 12.5,
                      fontWeight: FontWeight.w700,
                      color: c.textPrimary,
                    ),
                  ),
                ),
                const SizedBox(width: 6),
                Container(
                  padding:
                      const EdgeInsets.symmetric(horizontal: 7, vertical: 2),
                  decoration: BoxDecoration(
                    color: color.withOpacity(0.14),
                    borderRadius: BorderRadius.circular(999),
                    border: Border.all(color: color.withOpacity(0.34)),
                  ),
                  child: Text(
                    pillText,
                    style: TextStyle(
                      fontSize: 9.5,
                      fontWeight: FontWeight.w700,
                      color: color,
                    ),
                  ),
                ),
              ],
            ),
            const SizedBox(height: 8),
            Text(
              meta,
              maxLines: 1,
              overflow: TextOverflow.ellipsis,
              style: TextStyle(fontSize: 10.5, color: c.textSecondary),
            ),
            const SizedBox(height: 10),
            ClipRRect(
              borderRadius: BorderRadius.circular(99),
              child: LinearProgressIndicator(
                value: progress,
                minHeight: 5,
                backgroundColor: c.border.withOpacity(0.3),
                valueColor: AlwaysStoppedAnimation<Color>(color),
              ),
            ),
          ],
        ),
      ),
    );
  }

  (String, Color, String, double) _resolveTile(
    BuildContext context,
    Map<String, dynamic>? latest,
  ) {
    if (latest == null) {
      return ('IDLE', context.colors.textSecondary, 'No recent run loaded', 0.15);
    }
    final type = '${latest['test_type'] ?? 'run'}';
    final status = '${latest['status'] ?? 'unknown'}'.toUpperCase();
    if (DashboardState.isRunPassed(latest)) {
      return ('PASS', context.statusSuccess, 'Latest: $type · $status', 1.0);
    }
    if (DashboardState.isRunFailed(latest)) {
      return ('FAIL', context.statusError, 'Latest: $type · $status', 0.45);
    }
    if (DashboardState.isRunRunning(latest)) {
      return ('RUN', context.statusInfo, 'Latest: $type · $status', 0.65);
    }
    return (status, context.statusWarning, 'Latest: $type', 0.35);
  }
}

class _MoreServicesTile extends StatelessWidget {
  const _MoreServicesTile({required this.count, required this.onTap});

  final int count;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    final c = context.colors;
    return InkWell(
      onTap: onTap,
      borderRadius: BorderRadius.circular(14),
      child: Container(
        padding: const EdgeInsets.all(13),
        decoration: BoxDecoration(
          color: c.surface.withOpacity(0.7),
          borderRadius: BorderRadius.circular(14),
          border: Border.all(color: c.border.withOpacity(0.7)),
        ),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              children: [
                Expanded(
                  child: Text(
                    '+$count Fleet Services',
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                    style: TextStyle(
                      fontSize: 12.5,
                      fontWeight: FontWeight.w700,
                      color: c.textPrimary,
                    ),
                  ),
                ),
                Container(
                  padding:
                      const EdgeInsets.symmetric(horizontal: 7, vertical: 2),
                  decoration: BoxDecoration(
                    color: c.surface,
                    borderRadius: BorderRadius.circular(999),
                    border: Border.all(color: c.border),
                  ),
                  child: Text(
                    'VIEW',
                    style: TextStyle(
                      fontSize: 9.5,
                      fontWeight: FontWeight.w700,
                      color: c.textSecondary,
                    ),
                  ),
                ),
              ],
            ),
            const SizedBox(height: 8),
            Text(
              'Open full service catalog',
              style: TextStyle(fontSize: 10.5, color: c.textSecondary),
            ),
            const SizedBox(height: 10),
            ClipRRect(
              borderRadius: BorderRadius.circular(99),
              child: LinearProgressIndicator(
                value: 0.28,
                minHeight: 5,
                backgroundColor: c.border.withOpacity(0.3),
                valueColor: AlwaysStoppedAnimation<Color>(c.textSecondary),
              ),
            ),
          ],
        ),
      ),
    );
  }
}
