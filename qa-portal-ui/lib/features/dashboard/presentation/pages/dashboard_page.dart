import 'package:flutter/material.dart';
import 'package:flutter_bloc/flutter_bloc.dart';

import '../../../../core/di/injection.dart';
import '../../../runs/data/runs_repository.dart';
import '../../../services/data/services_repository.dart';
import '../../../specs/data/specs_repository.dart';
import '../dashboard_cubit.dart';
import '../widgets/dashboard_attention_card.dart';
import '../widgets/dashboard_bento_top.dart';
import '../widgets/dashboard_consoles_footer.dart';
import '../widgets/dashboard_header.dart';
import '../widgets/dashboard_missions_card.dart';
import '../widgets/dashboard_service_tiles.dart';

/// AM QA Control Center — Final Hybrid Dashboard (Bento Glass + Command).
class DashboardPage extends StatelessWidget {
  const DashboardPage({super.key});

  @override
  Widget build(BuildContext context) {
    return BlocProvider(
      create: (_) => DashboardCubit(
        getIt<SpecsRepository>(),
        getIt<RunsRepository>(),
        getIt<ServicesRepository>(),
      )..load(),
      child: const _DashboardView(),
    );
  }
}

class _DashboardView extends StatelessWidget {
  const _DashboardView();

  @override
  Widget build(BuildContext context) {
    return BlocBuilder<DashboardCubit, DashboardState>(
      builder: (context, state) {
        return ListView(
          padding: const EdgeInsets.fromLTRB(18, 14, 18, 18),
          children: [
            DashboardHeader(
              state: state,
              onRefresh: () => context.read<DashboardCubit>().load(),
            ),
            if (state.healthError != null) ...[
              const SizedBox(height: 8),
              Text(
                state.healthError!,
                style: TextStyle(
                  fontSize: 12,
                  color: Theme.of(context).colorScheme.error,
                ),
              ),
            ],
            const SizedBox(height: 14),
            DashboardBentoTop(state: state),
            const SizedBox(height: 13),
            DashboardServiceTiles(state: state),
            const SizedBox(height: 13),
            LayoutBuilder(
              builder: (context, constraints) {
                final isWide = constraints.maxWidth >= 960;
                if (isWide) {
                  return Row(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Expanded(
                        flex: 145,
                        child: DashboardMissionsCard(state: state),
                      ),
                      const SizedBox(width: 13),
                      Expanded(
                        flex: 100,
                        child: DashboardAttentionCard(state: state),
                      ),
                    ],
                  );
                }
                return Column(
                  children: [
                    DashboardMissionsCard(state: state),
                    const SizedBox(height: 12),
                    DashboardAttentionCard(state: state),
                  ],
                );
              },
            ),
            const SizedBox(height: 13),
            DashboardConsolesFooter(state: state),
          ],
        );
      },
    );
  }
}
