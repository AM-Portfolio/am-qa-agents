import 'package:am_design_system/am_design_system.dart';
import 'package:flutter/material.dart';
import 'package:go_router/go_router.dart';

import '../../../../core/router/app_router.dart';
import '../dashboard_cubit.dart';

class DashboardHeader extends StatelessWidget {
  const DashboardHeader({
    super.key,
    required this.state,
    required this.onRefresh,
  });

  final DashboardState state;
  final VoidCallback onRefresh;

  @override
  Widget build(BuildContext context) {
    final c = context.colors;
    final apiColor = state.healthLoading
        ? context.statusInfo
        : state.isApiHealthy
            ? context.statusSuccess
            : context.statusError;
    final apiLabel = state.healthLoading
        ? 'Checking API…'
        : state.isApiHealthy
            ? 'API Live'
            : 'API ${state.apiStatusRaw.toUpperCase()}';

    return Container(
      padding: const EdgeInsets.only(bottom: 12),
      decoration: BoxDecoration(
        border: Border(bottom: BorderSide(color: c.border.withOpacity(0.6))),
      ),
      child: Wrap(
        spacing: 12,
        runSpacing: 10,
        alignment: WrapAlignment.spaceBetween,
        crossAxisAlignment: WrapCrossAlignment.center,
        children: [
          Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Row(
                mainAxisSize: MainAxisSize.min,
                children: [
                  Text(
                    'AM QA Control Center',
                    style: Theme.of(context).textTheme.titleLarge?.copyWith(
                          fontWeight: FontWeight.w800,
                          letterSpacing: -0.4,
                          color: c.textPrimary,
                        ),
                  ),
                  const SizedBox(width: 10),
                  _StatusPill(label: apiLabel, color: apiColor),
                ],
              ),
              const SizedBox(height: 2),
              Text(
                'Autonomous Dev ↔ QA · Platform health, catalog services & live run missions',
                style: Theme.of(context).textTheme.bodySmall?.copyWith(
                      color: c.textSecondary,
                    ),
              ),
            ],
          ),
          Wrap(
            spacing: 7,
            runSpacing: 6,
            crossAxisAlignment: WrapCrossAlignment.center,
            children: [
              IconButton(
                tooltip: 'Refresh dashboard',
                onPressed: onRefresh,
                icon: state.anyLoading
                    ? SizedBox(
                        width: 16,
                        height: 16,
                        child: CircularProgressIndicator(
                          strokeWidth: 2,
                          color: c.textSecondary,
                        ),
                      )
                    : Icon(Icons.refresh, size: 18, color: c.textSecondary),
              ),
              _HeaderBtn(
                label: '⇪ Import',
                onTap: () => context.go(AppRoutes.specs),
              ),
              _HeaderBtn(
                label: '+ Flow',
                onTap: () => context.go(AppRoutes.flows),
              ),
              _HeaderBtn(
                label: '+ Service',
                onTap: () => context.go(AppRoutes.services),
              ),
              Container(
                padding:
                    const EdgeInsets.symmetric(horizontal: 10, vertical: 6),
                decoration: BoxDecoration(
                  color: context.statusWarning.withOpacity(0.12),
                  borderRadius: AppRadii.input,
                  border: Border.all(
                    color: context.statusWarning.withOpacity(0.35),
                  ),
                ),
                child: Text(
                  'dev',
                  style: TextStyle(
                    fontSize: 11,
                    fontWeight: FontWeight.w700,
                    color: context.statusWarning,
                  ),
                ),
              ),
              _HeaderBtn(
                label: '▶ Run',
                primary: true,
                onTap: () => context.go(AppRoutes.runs),
              ),
            ],
          ),
        ],
      ),
    );
  }
}

class _StatusPill extends StatelessWidget {
  const _StatusPill({required this.label, required this.color});

  final String label;
  final Color color;

  @override
  Widget build(BuildContext context) {
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 3),
      decoration: BoxDecoration(
        color: color.withOpacity(0.14),
        borderRadius: BorderRadius.circular(999),
        border: Border.all(color: color.withOpacity(0.35)),
      ),
      child: Row(
        mainAxisSize: MainAxisSize.min,
        children: [
          Container(
            width: 6,
            height: 6,
            decoration: BoxDecoration(color: color, shape: BoxShape.circle),
          ),
          const SizedBox(width: 5),
          Text(
            label,
            style: TextStyle(
              fontSize: 10,
              fontWeight: FontWeight.w700,
              color: color,
            ),
          ),
        ],
      ),
    );
  }
}

class _HeaderBtn extends StatelessWidget {
  const _HeaderBtn({
    required this.label,
    required this.onTap,
    this.primary = false,
  });

  final String label;
  final VoidCallback onTap;
  final bool primary;

  @override
  Widget build(BuildContext context) {
    final c = context.colors;
    return InkWell(
      onTap: onTap,
      borderRadius: AppRadii.input,
      child: Container(
        padding: const EdgeInsets.symmetric(horizontal: 11, vertical: 7),
        decoration: BoxDecoration(
          color: primary ? context.statusSuccess : c.surface.withOpacity(0.7),
          borderRadius: AppRadii.input,
          border: primary ? null : Border.all(color: c.border.withOpacity(0.8)),
        ),
        child: Text(
          label,
          style: TextStyle(
            fontSize: 11,
            fontWeight: primary ? FontWeight.w800 : FontWeight.w600,
            color: primary ? const Color(0xFF041A13) : c.textPrimary,
          ),
        ),
      ),
    );
  }
}
