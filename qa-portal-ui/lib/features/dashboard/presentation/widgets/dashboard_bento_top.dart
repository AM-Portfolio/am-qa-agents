import 'dart:math' as math;

import 'package:am_design_system/am_design_system.dart';
import 'package:flutter/material.dart';

import '../dashboard_cubit.dart';

class DashboardBentoTop extends StatelessWidget {
  const DashboardBentoTop({super.key, required this.state});

  final DashboardState state;

  @override
  Widget build(BuildContext context) {
    return LayoutBuilder(
      builder: (context, constraints) {
        final isWide = constraints.maxWidth >= 960;
        final cards = [
          _FleetHealthHaloCard(state: state),
          _McpHeartbeatCard(state: state),
          _ReleaseGateCard(state: state),
        ];

        if (isWide) {
          return IntrinsicHeight(
            child: Row(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                Expanded(flex: 115, child: cards[0]),
                const SizedBox(width: 13),
                Expanded(flex: 105, child: cards[1]),
                const SizedBox(width: 13),
                Expanded(flex: 100, child: cards[2]),
              ],
            ),
          );
        }
        return Column(
          children: [
            cards[0],
            const SizedBox(height: 12),
            cards[1],
            const SizedBox(height: 12),
            cards[2],
          ],
        );
      },
    );
  }
}

class _CardHeader extends StatelessWidget {
  const _CardHeader({required this.title, required this.badge});

  final String title;
  final Widget badge;

  @override
  Widget build(BuildContext context) {
    return Row(
      mainAxisAlignment: MainAxisAlignment.spaceBetween,
      children: [
        Text(
          title,
          style: TextStyle(
            fontSize: 12,
            fontWeight: FontWeight.w700,
            color: context.colors.textPrimary,
          ),
        ),
        badge,
      ],
    );
  }
}

class _MiniPill extends StatelessWidget {
  const _MiniPill({required this.label, required this.color});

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
      child: Text(
        label,
        style: TextStyle(
          fontSize: 10,
          fontWeight: FontWeight.w700,
          color: color,
        ),
      ),
    );
  }
}

class _FleetHealthHaloCard extends StatefulWidget {
  const _FleetHealthHaloCard({required this.state});

  final DashboardState state;

  @override
  State<_FleetHealthHaloCard> createState() => _FleetHealthHaloCardState();
}

class _FleetHealthHaloCardState extends State<_FleetHealthHaloCard>
    with SingleTickerProviderStateMixin {
  late final AnimationController _ctrl;

  @override
  void initState() {
    super.initState();
    _ctrl = AnimationController(
      vsync: this,
      duration: const Duration(milliseconds: 900),
    )..forward();
  }

  @override
  void dispose() {
    _ctrl.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final s = widget.state;
    final c = context.colors;
    final passed = s.passedCount;
    final failed = s.failedCount;
    final running = s.runningCount;
    final other = s.otherCount;
    final total = s.recentRuns.length;
    final pct = total > 0 ? ((passed / total) * 100).round() : null;

    return GlassCard(
      padding: const EdgeInsets.all(15),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          _CardHeader(
            title: 'Fleet Health Halo',
            badge: _MiniPill(
              label: s.runsLoading ? 'Loading…' : 'Live',
              color: s.runsLoading ? context.statusInfo : context.statusSuccess,
            ),
          ),
          const SizedBox(height: 12),
          Row(
            children: [
              SizedBox(
                width: 126,
                height: 126,
                child: AnimatedBuilder(
                  animation: _ctrl,
                  builder: (_, __) => CustomPaint(
                    painter: _HaloPainter(
                      progress: CurvedAnimation(
                        parent: _ctrl,
                        curve: Curves.easeOutCubic,
                      ).value,
                      passed: passed,
                      failed: failed,
                      running: running,
                      other: other,
                      trackColor: c.border.withOpacity(0.35),
                      passColor: context.statusSuccess,
                      warnColor: context.statusWarning,
                      failColor: context.statusError,
                      infoColor: context.statusInfo,
                    ),
                    child: Center(
                      child: Column(
                        mainAxisSize: MainAxisSize.min,
                        children: [
                          Text(
                            pct != null ? '$pct%' : '—',
                            style: TextStyle(
                              fontSize: 24,
                              fontWeight: FontWeight.w800,
                              color: c.textPrimary,
                            ),
                          ),
                          Text(
                            total > 0 ? '$passed / $total pass' : 'No runs',
                            style: TextStyle(
                              fontSize: 10,
                              fontWeight: FontWeight.w600,
                              color: c.textSecondary,
                            ),
                          ),
                        ],
                      ),
                    ),
                  ),
                ),
              ),
              const SizedBox(width: 16),
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    _LegendRow(
                      color: context.statusSuccess,
                      label: 'Passed',
                      value: s.runsLoading && total == 0 ? '—' : '$passed',
                    ),
                    const SizedBox(height: 8),
                    _LegendRow(
                      color: context.statusError,
                      label: 'Failed',
                      value: s.runsLoading && total == 0 ? '—' : '$failed',
                    ),
                    const SizedBox(height: 8),
                    _LegendRow(
                      color: context.statusInfo,
                      label: 'Running',
                      value: s.runsLoading && total == 0 ? '—' : '$running',
                    ),
                    const SizedBox(height: 8),
                    _LegendRow(
                      color: c.textSecondary,
                      label: 'Services',
                      value: s.catalogLoading && s.services.isEmpty
                          ? '—'
                          : '${s.services.length}',
                    ),
                  ],
                ),
              ),
            ],
          ),
        ],
      ),
    );
  }
}

class _LegendRow extends StatelessWidget {
  const _LegendRow({
    required this.color,
    required this.label,
    required this.value,
  });

  final Color color;
  final String label;
  final String value;

  @override
  Widget build(BuildContext context) {
    return Row(
      children: [
        Container(
          width: 7,
          height: 7,
          decoration: BoxDecoration(color: color, shape: BoxShape.circle),
        ),
        const SizedBox(width: 8),
        Text(
          label,
          style: TextStyle(fontSize: 11.5, color: context.colors.textSecondary),
        ),
        const Spacer(),
        Text(
          value,
          style: TextStyle(
            fontSize: 12,
            fontWeight: FontWeight.w700,
            color: context.colors.textPrimary,
          ),
        ),
      ],
    );
  }
}

class _HaloPainter extends CustomPainter {
  _HaloPainter({
    required this.progress,
    required this.passed,
    required this.failed,
    required this.running,
    required this.other,
    required this.trackColor,
    required this.passColor,
    required this.warnColor,
    required this.failColor,
    required this.infoColor,
  });

  final double progress;
  final int passed;
  final int failed;
  final int running;
  final int other;
  final Color trackColor;
  final Color passColor;
  final Color warnColor;
  final Color failColor;
  final Color infoColor;

  @override
  void paint(Canvas canvas, Size size) {
    final center = Offset(size.width / 2, size.height / 2);
    final radius = (math.min(size.width, size.height) - 14) / 2;
    final rect = Rect.fromCircle(center: center, radius: radius);

    final trackPaint = Paint()
      ..style = PaintingStyle.stroke
      ..strokeWidth = 11
      ..color = trackColor;
    canvas.drawCircle(center, radius, trackPaint);

    final total = passed + failed + running + other;
    if (total <= 0) return;

    final segments = [
      (passed, passColor),
      (running, infoColor),
      (failed, failColor),
      (other, warnColor),
    ];

    double start = -math.pi / 2;
    const gap = 0.06;
    for (final (count, color) in segments) {
      if (count <= 0) continue;
      final sweep = (count / total) * (2 * math.pi) * progress;
      final drawSweep = (sweep - gap).clamp(0.0, 2 * math.pi);
      if (drawSweep <= 0.01) {
        start += sweep;
        continue;
      }
      final p = Paint()
        ..style = PaintingStyle.stroke
        ..strokeWidth = 11
        ..strokeCap = StrokeCap.round
        ..color = color;
      canvas.drawArc(rect, start, drawSweep, false, p);
      start += sweep;
    }
  }

  @override
  bool shouldRepaint(covariant _HaloPainter old) =>
      old.progress != progress ||
      old.passed != passed ||
      old.failed != failed ||
      old.running != running ||
      old.other != other;
}

class _McpHeartbeatCard extends StatefulWidget {
  const _McpHeartbeatCard({required this.state});

  final DashboardState state;

  @override
  State<_McpHeartbeatCard> createState() => _McpHeartbeatCardState();
}

class _McpHeartbeatCardState extends State<_McpHeartbeatCard>
    with SingleTickerProviderStateMixin {
  late final AnimationController _pulse;

  @override
  void initState() {
    super.initState();
    _pulse = AnimationController(
      vsync: this,
      duration: const Duration(seconds: 3),
    )..repeat();
  }

  @override
  void dispose() {
    _pulse.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final s = widget.state;
    final c = context.colors;
    final healthy = s.isApiHealthy;
    final accent = s.healthLoading
        ? context.statusInfo
        : healthy
            ? context.statusSuccess
            : context.statusError;

    return GlassCard(
      padding: const EdgeInsets.all(15),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          _CardHeader(
            title: 'MCP Heartbeat',
            badge: _MiniPill(
              label: s.healthLoading
                  ? 'Polling'
                  : healthy
                      ? 'Connected'
                      : 'Degraded',
              color: accent,
            ),
          ),
          const SizedBox(height: 10),
          Row(
            crossAxisAlignment: CrossAxisAlignment.baseline,
            textBaseline: TextBaseline.alphabetic,
            children: [
              Text(
                s.healthLoading ? '—' : s.apiStatusRaw.toUpperCase(),
                style: TextStyle(
                  fontSize: 26,
                  fontWeight: FontWeight.w800,
                  color: accent,
                ),
              ),
              const SizedBox(width: 8),
              Text(
                'k6: ${s.healthLoading ? '—' : (s.k6Ready ? 'Ready' : 'Missing')}',
                style: TextStyle(fontSize: 11.5, color: c.textSecondary),
              ),
            ],
          ),
          const SizedBox(height: 10),
          SizedBox(
            height: 62,
            width: double.infinity,
            child: AnimatedBuilder(
              animation: _pulse,
              builder: (_, __) => CustomPaint(
                painter: _WaveformPainter(
                  phase: _pulse.value,
                  color: accent,
                  secondaryColor: context.statusInfo,
                ),
              ),
            ),
          ),
          const SizedBox(height: 8),
          Row(
            mainAxisAlignment: MainAxisAlignment.spaceBetween,
            children: [
              Text(
                'Latency: Not captured',
                style: TextStyle(fontSize: 10.5, color: c.textSecondary),
              ),
              Text(
                healthy ? '● Healthy' : '● Check API',
                style: TextStyle(
                  fontSize: 10.5,
                  fontWeight: FontWeight.w600,
                  color: accent,
                ),
              ),
            ],
          ),
        ],
      ),
    );
  }
}

class _WaveformPainter extends CustomPainter {
  _WaveformPainter({
    required this.phase,
    required this.color,
    required this.secondaryColor,
  });

  final double phase;
  final Color color;
  final Color secondaryColor;

  @override
  void paint(Canvas canvas, Size size) {
    final path = Path();
    final midY = size.height * 0.58;
    const steps = 60;
    for (var i = 0; i <= steps; i++) {
      final t = i / steps;
      final x = t * size.width;
      final env = math.sin(t * math.pi);
      final wave = math.sin((t * 6.0 - phase * 2.0) * math.pi) * 14 * env;
      final spike = ((t - phase).abs() < 0.04)
          ? math.sin(((t - phase) / 0.04) * math.pi) * -22
          : 0.0;
      final y = midY + wave * 0.45 + spike;
      if (i == 0) {
        path.moveTo(x, y);
      } else {
        path.lineTo(x, y);
      }
    }

    final paint = Paint()
      ..style = PaintingStyle.stroke
      ..strokeWidth = 2.4
      ..strokeCap = StrokeCap.round
      ..shader = LinearGradient(
        colors: [color, secondaryColor, color.withOpacity(0.6)],
      ).createShader(Rect.fromLTWH(0, 0, size.width, size.height));
    canvas.drawPath(path, paint);
  }

  @override
  bool shouldRepaint(covariant _WaveformPainter old) => old.phase != phase;
}

class _ReleaseGateCard extends StatelessWidget {
  const _ReleaseGateCard({required this.state});

  final DashboardState state;

  @override
  Widget build(BuildContext context) {
    final c = context.colors;
    final verdict = state.releaseGateVerdict;
    final (label, color, detail) = switch (verdict) {
      ReleaseGateVerdict.pass => (
          'PASS',
          context.statusSuccess,
          'All ${state.recentRuns.length} latest loaded runs are passing or completed.',
        ),
      ReleaseGateVerdict.hold => (
          'HOLD',
          context.statusWarning,
          '${state.failedCount} failed run(s) in the latest ${state.recentRuns.length} loaded runs. Review before release.',
        ),
      ReleaseGateVerdict.unknown => (
          'UNKNOWN',
          c.textSecondary,
          state.runsLoading
              ? 'Loading latest run verdicts from QA backend…'
              : 'No recent runs available to compute a release verdict.',
        ),
    };

    return GlassCard(
      padding: const EdgeInsets.all(15),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          _CardHeader(
            title: 'Release Gate Verdict',
            badge: _MiniPill(label: 'dev', color: context.statusWarning),
          ),
          const SizedBox(height: 12),
          Text(
            label,
            style: TextStyle(
              fontSize: 30,
              fontWeight: FontWeight.w800,
              letterSpacing: -0.8,
              color: color,
            ),
          ),
          const SizedBox(height: 6),
          Text(
            detail,
            style: TextStyle(
              fontSize: 11.5,
              height: 1.4,
              color: c.textSecondary,
            ),
          ),
          const Spacer(),
          const SizedBox(height: 12),
          Wrap(
            spacing: 6,
            runSpacing: 6,
            children: [
              _MiniPill(
                label: state.k6Ready ? 'k6 Ready' : 'k6 Missing',
                color: state.k6Ready
                    ? context.statusSuccess
                    : context.statusWarning,
              ),
              _MiniPill(
                label: state.runsLoading && state.runsTotal == 0
                    ? '— Runs'
                    : '${state.runsTotal} Runs',
                color: context.statusInfo,
              ),
            ],
          ),
        ],
      ),
    );
  }
}
