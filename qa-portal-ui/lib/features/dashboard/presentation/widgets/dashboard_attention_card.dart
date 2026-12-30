import 'package:am_design_system/am_design_system.dart';
import 'package:flutter/material.dart';
import 'package:go_router/go_router.dart';

import '../../../../core/router/app_router.dart';
import '../dashboard_cubit.dart';

class DashboardAttentionCard extends StatelessWidget {
  const DashboardAttentionCard({super.key, required this.state});

  final DashboardState state;

  @override
  Widget build(BuildContext context) {
    final c = context.colors;
    final failed = state.failedRuns;

    return GlassCard(
      padding: const EdgeInsets.all(15),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              Text(
                'Needs Attention',
                style: TextStyle(
                  fontSize: 12.5,
                  fontWeight: FontWeight.w700,
                  color: c.textPrimary,
                ),
              ),
              const Spacer(),
              Container(
                padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 2),
                decoration: BoxDecoration(
                  color: (failed.isEmpty
                          ? context.statusSuccess
                          : context.statusError)
                      .withOpacity(0.14),
                  borderRadius: BorderRadius.circular(999),
                  border: Border.all(
                    color: (failed.isEmpty
                            ? context.statusSuccess
                            : context.statusError)
                        .withOpacity(0.35),
                  ),
                ),
                child: Text(
                  failed.isEmpty ? '0 open' : '${failed.length} open',
                  style: TextStyle(
                    fontSize: 9.5,
                    fontWeight: FontWeight.w700,
                    color: failed.isEmpty
                        ? context.statusSuccess
                        : context.statusError,
                  ),
                ),
              ),
            ],
          ),
          const SizedBox(height: 10),
          if (failed.isEmpty)
            Container(
              width: double.infinity,
              padding: const EdgeInsets.all(12),
              decoration: BoxDecoration(
                color: c.surface.withOpacity(0.5),
                borderRadius: BorderRadius.circular(10),
                border: Border.all(color: c.border.withOpacity(0.5)),
              ),
              child: Text(
                state.runsLoading
                    ? 'Checking latest runs for failures…'
                    : 'No failed runs in the latest loaded batch.',
                style: TextStyle(fontSize: 11.5, color: c.textSecondary),
              ),
            )
          else
            for (final r in failed.take(3)) ...[
              _FailedRunTile(run: r),
              const SizedBox(height: 7),
            ],
          const SizedBox(height: 12),
          Text(
            'Quick actions',
            style: TextStyle(
              fontSize: 11,
              fontWeight: FontWeight.w700,
              color: c.textSecondary,
            ),
          ),
          const SizedBox(height: 8),
          Wrap(
            spacing: 7,
            runSpacing: 7,
            children: [
              _QuickActionChip(
                label: 'Import OpenAPI',
                icon: Icons.api_outlined,
                onTap: () => context.go(AppRoutes.specs),
              ),
              _QuickActionChip(
                label: 'Flows',
                icon: Icons.account_tree_outlined,
                onTap: () => context.go(AppRoutes.flows),
              ),
              _QuickActionChip(
                label: 'Services',
                icon: Icons.hub_outlined,
                onTap: () => context.go(AppRoutes.services),
              ),
            ],
          ),
        ],
      ),
    );
  }
}

class _FailedRunTile extends StatelessWidget {
  const _FailedRunTile({required this.run});

  final Map<String, dynamic> run;

  @override
  Widget build(BuildContext context) {
    final c = context.colors;
    final id = '${run['id'] ?? ''}';
    final shortId = id.length > 8 ? id.substring(0, 8) : id;
    final service = '${run['service'] ?? '—'}';
    final type = '${run['test_type'] ?? 'run'}';
    final status = '${run['status'] ?? 'failed'}'.toUpperCase();

    return InkWell(
      onTap: id.isEmpty ? null : () => context.go('${AppRoutes.runs}/$id'),
      borderRadius: BorderRadius.circular(10),
      child: Container(
        padding: const EdgeInsets.symmetric(horizontal: 11, vertical: 9),
        decoration: BoxDecoration(
          color: c.surface.withOpacity(0.55),
          borderRadius: BorderRadius.circular(10),
          border: Border.all(color: context.statusError.withOpacity(0.28)),
        ),
        child: Row(
          children: [
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(
                    '$service · $type',
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                    style: TextStyle(
                      fontSize: 11.5,
                      fontWeight: FontWeight.w700,
                      color: c.textPrimary,
                    ),
                  ),
                  Text(
                    'Run #$shortId · $status',
                    style: TextStyle(fontSize: 10, color: c.textSecondary),
                  ),
                ],
              ),
            ),
            Container(
              padding: const EdgeInsets.symmetric(horizontal: 7, vertical: 2),
              decoration: BoxDecoration(
                color: context.statusError.withOpacity(0.14),
                borderRadius: BorderRadius.circular(999),
              ),
              child: Text(
                'FAIL',
                style: TextStyle(
                  fontSize: 9.5,
                  fontWeight: FontWeight.w700,
                  color: context.statusError,
                ),
              ),
            ),
          ],
        ),
      ),
    );
  }
}

class _QuickActionChip extends StatelessWidget {
  const _QuickActionChip({
    required this.label,
    required this.icon,
    required this.onTap,
  });

  final String label;
  final IconData icon;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    final c = context.colors;
    return ActionChip(
      avatar: Icon(icon, size: 14, color: c.textSecondary),
      label: Text(
        label,
        style: TextStyle(
          fontSize: 11,
          fontWeight: FontWeight.w600,
          color: c.textPrimary,
        ),
      ),
      visualDensity: VisualDensity.compact,
      side: BorderSide(color: c.border.withOpacity(0.75)),
      onPressed: onTap,
    );
  }
}
