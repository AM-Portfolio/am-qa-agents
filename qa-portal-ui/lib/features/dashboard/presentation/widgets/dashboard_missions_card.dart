import 'package:am_design_system/am_design_system.dart';
import 'package:flutter/material.dart';
import 'package:go_router/go_router.dart';

import '../../../../core/router/app_router.dart';
import '../dashboard_cubit.dart';

class DashboardMissionsCard extends StatelessWidget {
  const DashboardMissionsCard({super.key, required this.state});

  final DashboardState state;

  @override
  Widget build(BuildContext context) {
    final c = context.colors;
    return GlassCard(
      padding: const EdgeInsets.all(15),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              Text(
                'Recent Autonomous Missions',
                style: TextStyle(
                  fontSize: 12.5,
                  fontWeight: FontWeight.w700,
                  color: c.textPrimary,
                ),
              ),
              const Spacer(),
              TextButton(
                onPressed: () => context.go(AppRoutes.runs),
                style: TextButton.styleFrom(
                  padding: const EdgeInsets.symmetric(horizontal: 8),
                  minimumSize: const Size(0, 28),
                ),
                child: Text(
                  'View all →',
                  style: TextStyle(
                    fontSize: 11,
                    fontWeight: FontWeight.w600,
                    color: context.statusSuccess,
                  ),
                ),
              ),
            ],
          ),
          const SizedBox(height: 8),
          if (state.runsLoading && state.recentRuns.isEmpty)
            const Padding(
              padding: EdgeInsets.symmetric(vertical: 20),
              child: Center(child: CircularProgressIndicator(strokeWidth: 2)),
            )
          else if (state.recentRuns.isEmpty)
            Padding(
              padding: const EdgeInsets.symmetric(vertical: 16),
              child: Text(
                state.runsError ?? 'No recent runs recorded yet.',
                style: TextStyle(fontSize: 12, color: c.textSecondary),
              ),
            )
          else
            for (final run in state.recentRuns.take(5)) ...[
              _MissionRow(run: run),
              const SizedBox(height: 8),
            ],
        ],
      ),
    );
  }
}

class _MissionRow extends StatelessWidget {
  const _MissionRow({required this.run});

  final Map<String, dynamic> run;

  @override
  Widget build(BuildContext context) {
    final c = context.colors;
    final id = '${run['id'] ?? ''}';
    final shortId = id.length > 8 ? id.substring(0, 8) : id;
    final service = '${run['service'] ?? '—'}';
    final type = '${run['test_type'] ?? 'run'}';
    final statusRaw = '${run['status'] ?? 'unknown'}'.toUpperCase();

    final isPassed = DashboardState.isRunPassed(run);
    final isFailed = DashboardState.isRunFailed(run);
    final isRunning = DashboardState.isRunRunning(run);

    final accent = isPassed
        ? context.statusSuccess
        : isFailed
            ? context.statusError
            : isRunning
                ? context.statusInfo
                : context.statusWarning;

    final stageIndex = isPassed || isFailed
        ? 3
        : isRunning
            ? 1
            : 2;

    return InkWell(
      onTap: id.isEmpty ? null : () => context.go('${AppRoutes.runs}/$id'),
      borderRadius: BorderRadius.circular(11),
      child: Container(
        padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 10),
        decoration: BoxDecoration(
          color: c.surface.withOpacity(0.55),
          borderRadius: BorderRadius.circular(11),
          border: Border.all(color: c.border.withOpacity(0.6)),
        ),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              children: [
                Expanded(
                  child: Text(
                    '$service · $type (#$shortId)',
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                    style: TextStyle(
                      fontSize: 11.5,
                      fontWeight: FontWeight.w600,
                      color: c.textPrimary,
                    ),
                  ),
                ),
                const SizedBox(width: 8),
                Container(
                  padding:
                      const EdgeInsets.symmetric(horizontal: 7, vertical: 2),
                  decoration: BoxDecoration(
                    color: accent.withOpacity(0.14),
                    borderRadius: BorderRadius.circular(999),
                    border: Border.all(color: accent.withOpacity(0.35)),
                  ),
                  child: Text(
                    statusRaw,
                    style: TextStyle(
                      fontSize: 9.5,
                      fontWeight: FontWeight.w700,
                      color: accent,
                    ),
                  ),
                ),
              ],
            ),
            const SizedBox(height: 8),
            _StageRail(activeIndex: stageIndex, doneColor: accent),
          ],
        ),
      ),
    );
  }
}

class _StageRail extends StatelessWidget {
  const _StageRail({required this.activeIndex, required this.doneColor});

  final int activeIndex;
  final Color doneColor;

  static const _stages = ['Seed', 'Run', 'Collect', 'Done'];

  @override
  Widget build(BuildContext context) {
    final c = context.colors;
    return Row(
      children: [
        for (var i = 0; i < _stages.length; i++) ...[
          Container(
            padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 2),
            decoration: BoxDecoration(
              color: i <= activeIndex
                  ? doneColor.withOpacity(0.16)
                  : c.surface.withOpacity(0.5),
              borderRadius: BorderRadius.circular(999),
              border: Border.all(
                color: i <= activeIndex
                    ? doneColor.withOpacity(0.45)
                    : c.border.withOpacity(0.5),
              ),
            ),
            child: Text(
              _stages[i],
              style: TextStyle(
                fontSize: 9.5,
                fontWeight: i == activeIndex ? FontWeight.w700 : FontWeight.w500,
                color: i <= activeIndex ? doneColor : c.textSecondary,
              ),
            ),
          ),
          if (i < _stages.length - 1)
            Expanded(
              child: Container(
                height: 2,
                margin: const EdgeInsets.symmetric(horizontal: 4),
                color: i < activeIndex
                    ? doneColor.withOpacity(0.6)
                    : c.border.withOpacity(0.35),
              ),
            ),
        ],
      ],
    );
  }
}
