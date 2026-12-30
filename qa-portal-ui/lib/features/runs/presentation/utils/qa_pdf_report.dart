import 'dart:convert';
import 'dart:typed_data';

import 'package:pdf/pdf.dart';
import 'package:pdf/widgets.dart' as pw;

const _ink = PdfColor.fromInt(0xff202033);
const _muted = PdfColor.fromInt(0xff646477);
const _purple = PdfColor.fromInt(0xff5b35a5);
const _purpleTint = PdfColor.fromInt(0xfff1edfa);
const _green = PdfColor.fromInt(0xff147a56);
const _greenTint = PdfColor.fromInt(0xffe8f5ef);
const _red = PdfColor.fromInt(0xffb42332);
const _redTint = PdfColor.fromInt(0xffffeef0);
const _line = PdfColor.fromInt(0xffd9d7e2);
const _latencyLimitMs = 3000.0;
const _notRecorded = 'N/R';

String _text(dynamic value, [String fallback = '—']) {
  final result = value?.toString().trim() ?? '';
  return result.isEmpty ? fallback : result;
}

Object? _redact(Object? value, [String? key]) {
  if (key != null &&
      RegExp(
        r'(authorization|cookie|token|secret|password|api[_-]?key|email|phone|mobile|address|full[_-]?name|first[_-]?name|last[_-]?name|date[_-]?of[_-]?birth|dob|account[_-]?number|pan|aadhaar|ssn)',
        caseSensitive: false,
      ).hasMatch(key)) {
    return '[REDACTED]';
  }
  if (value is Map) {
    return value.map(
      (key, nested) => MapEntry('$key', _redact(nested, '$key')),
    );
  }
  if (value is List) return value.map((item) => _redact(item)).toList();
  if (value is String) {
    return value
        .replaceAll(
          RegExp(r'Bearer\s+[A-Za-z0-9._~+/-]+=*', caseSensitive: false),
          'Bearer [REDACTED]',
        )
        .replaceAll(
          RegExp(r'[\w.+-]+@[\w.-]+\.[a-z]{2,}', caseSensitive: false),
          '[REDACTED_EMAIL]',
        )
        .replaceAll(RegExp(r'(?<!\d)\d{10}(?!\d)'), '[REDACTED_PHONE]');
  }
  return value;
}

String _pretty(Object? value, {int maxChars = 5000}) {
  if (value == null) return 'No details were recorded.';
  Object? parsed = value;
  if (value is String) {
    try {
      parsed = jsonDecode(value);
    } catch (_) {}
  }
  final raw = parsed is String
      ? '${_redact(parsed)}'
      : const JsonEncoder.withIndent('  ').convert(_redact(parsed));
  return raw.length <= maxChars
      ? raw
      : '${raw.substring(0, maxChars)}\n… [truncated]';
}

int _number(dynamic value, [int fallback = 0]) {
  if (value is num) return value.round();
  return int.tryParse('$value') ?? fallback;
}

String _apiResult(Map<String, dynamic> api) {
  final status = api['status'] ?? api['http_status'] ?? api['status_code'];
  final statusCode = int.tryParse('$status');
  final maxLatency = _maxObservedLatency(api);
  final failed =
      api['checks_passed'] == false ||
      api['passed'] == false ||
      api['failed'] == true ||
      (statusCode != null && (statusCode < 200 || statusCode >= 300)) ||
      (maxLatency != null && maxLatency > _latencyLimitMs) ||
      _number(api['fail_count'] ?? api['failed_count']) > 0 ||
      (api['error'] != null && '${api['error']}'.trim().isNotEmpty);
  final passed =
      !failed &&
      (api['checks_passed'] == true ||
          api['passed'] == true ||
          (api['pass_count'] is num && _number(api['pass_count']) > 0));
  final state = passed
      ? 'PASS'
      : failed
      ? 'FAIL'
      : _text(api['result'], 'UNKNOWN');
  if (status == null) return state;
  return '$state · HTTP $status';
}

bool _apiFailed(Map<String, dynamic> api) =>
    _apiResult(api).startsWith('FAIL') || _latencySla(api) == 'FAIL';

String _latency(Map<String, dynamic> api) {
  final value =
      api['duration_ms'] ??
      api['latency_ms'] ??
      api['avg_ms'] ??
      api['sample_duration_ms'] ??
      (api['timings'] is Map ? (api['timings'] as Map)['duration_ms'] : null);
  if (value == null) return '—';
  return _formatMs(value);
}

dynamic _durationField(Map<String, dynamic> api, String percentile) {
  final aliases = switch (percentile) {
    'min' => ['duration_min_ms', 'min_ms'],
    'p50' => ['duration_p50_ms', 'p50_ms', 'median_ms'],
    'p90' => ['duration_p90_ms', 'p90_ms'],
    'p95' => ['duration_p95_ms', 'p95_ms'],
    'p99' => ['duration_p99_ms', 'p99_ms'],
    'max' => ['duration_max_ms', 'max_duration_ms', 'max_ms'],
    _ => const <String>[],
  };
  for (final key in aliases) {
    if (api[key] != null) return api[key];
  }
  // A single completed response has the same min, median, tail percentiles,
  // and max. Older QA runs persist only avg/p90/max for one-call profiles.
  // Never infer percentiles for multiple calls or a transport timeout.
  final calls = _number(api['request_count']);
  final status = _number(api['status'] ?? api['http_status']);
  if (calls == 1 && status > 0) {
    return api['duration_ms'] ?? api['latency_ms'] ?? api['avg_ms'];
  }
  return null;
}

double? _numberValue(dynamic value) {
  if (value is num) return value.toDouble();
  return double.tryParse('$value');
}

double? _maxObservedLatency(Map<String, dynamic> api) {
  // A transport timeout records elapsed time without a completed response.
  // Keep it out of the measured-response maximum and the 3-second SLA count.
  if (api['status'] != null && _number(api['status']) == 0) return null;
  final maxLatency = _numberValue(
    api['duration_max_ms'] ?? api['max_duration_ms'],
  );
  if (maxLatency != null && maxLatency > 0) return maxLatency;
  return _numberValue(
    api['sample_duration_ms'] ??
        api['duration_ms'] ??
        api['latency_ms'] ??
        api['avg_ms'],
  );
}

String _formatMs(dynamic value) {
  final ms = _numberValue(value);
  return ms == null ? 'N/R' : '${ms.toStringAsFixed(2)} ms';
}

String _latencySla(Map<String, dynamic> api) {
  final slowCalls = _slowCallCount(api);
  if (slowCalls != null) return slowCalls > 0 ? 'FAIL' : 'PASS';
  // HTTP 0 is a transport failure, not a completed response latency.
  if (_number(api['status'] ?? api['http_status']) == 0) return _notRecorded;
  final measured = _maxObservedLatency(api);
  if (measured == null) return _notRecorded;
  return measured > _latencyLimitMs ? 'FAIL' : 'PASS';
}

int? _slowCallCount(Map<String, dynamic> api) {
  for (final key in const [
    'over_3000_count',
    'over_3s_count',
    'slow_call_count',
    'sla_fail_count',
  ]) {
    if (api[key] != null) return _number(api[key]);
  }
  // A one-call SPT row has an exact slow-response count when its response
  // completed, even if the deployed runner omitted the dedicated counter.
  if (_number(api['request_count']) == 1 &&
      _number(api['status'] ?? api['http_status']) > 0) {
    final duration = _numberValue(
      api['duration_max_ms'] ?? api['duration_ms'] ?? api['latency_ms'],
    );
    if (duration != null) return duration > _latencyLimitMs ? 1 : 0;
  }
  return null;
}

String _failureReason(Map<String, dynamic> api) {
  final reason = api['failure_reason'] ?? api['error'] ?? api['message'];
  if (reason != null && '$reason'.trim().isNotEmpty) return '$reason';
  final maxLatency = _maxObservedLatency(api);
  final slowCalls = _slowCallCount(api);
  if (slowCalls != null && slowCalls > 0) {
    return '$slowCalls completed response(s) exceeded the 3,000 ms SPT limit; maximum observed latency was ${maxLatency == null ? 'N/R' : '${maxLatency.toStringAsFixed(2)} ms'}.';
  }
  if (maxLatency != null && maxLatency > _latencyLimitMs) {
    return 'Measured ${maxLatency.toStringAsFixed(2)} ms; exceeded 3000 ms SLA.';
  }
  return 'Checks failed (pass ${api['pass_count'] ?? 0}, fail ${api['fail_count'] ?? api['failed_count'] ?? 0}).';
}

String _counts(Map<String, dynamic> api) =>
    '${_apiPassedCalls(api)} / ${_apiFailedCalls(api)}';

String _endpointResult(Map<String, dynamic> api) {
  if (_latencySla(api) == 'FAIL') return 'FAIL / SLA';
  if (_apiResult(api).startsWith('FAIL')) return 'FAIL / API';
  if (_latencySla(api) == _notRecorded) return 'HOLD / N/R';
  return 'PASS';
}

String _httpStatusSummary(Map<String, dynamic> api) {
  final raw = api['http_status_counts'];
  if (raw is Map) {
    final labels = <String, String>{
      '2xx': '2xx',
      '3xx': '3xx',
      '4xx': '4xx',
      '5xx': '5xx',
      'other': 'other',
      '_other': 'other',
    };
    final parts = <String>[];
    for (final entry in labels.entries) {
      final count = _number(raw[entry.key]);
      if (count > 0) parts.add('${entry.value}: $count');
    }
    if (parts.isNotEmpty) return parts.join(' · ');
  }
  final status = api['status'] ?? api['http_status'] ?? api['status_code'];
  return status == null
      ? 'N/R; status distribution was not captured'
      : 'HTTP $status observed; full distribution was not captured';
}

int _apiCalls(Map<String, dynamic> api) {
  final explicit = api['request_count'] ?? api['calls'] ?? api['count'];
  if (explicit != null) return _number(explicit);
  final pass = api['pass_count'] ?? api['check_passes'] ?? api['passed_count'];
  final fail = api['fail_count'] ?? api['check_fails'] ?? api['failed_count'];
  return _number(pass) + _number(fail);
}

int _apiFailedCalls(Map<String, dynamic> api) {
  final calls = _apiCalls(api);
  final explicit = _number(
    api['fail_count'] ?? api['check_fails'] ?? api['failed_count'],
  );
  if (calls > 0 && api['request_count'] != null) {
    // Older QA backends stored check counts as request counts. A failed
    // one-call endpoint can have one passing assertion and one failing one.
    if (calls == 1) return _apiFailed(api) ? 1 : 0;
    return explicit.clamp(0, calls);
  }
  return explicit;
}

int _apiPassedCalls(Map<String, dynamic> api) {
  if (api['request_count'] != null) {
    return (_apiCalls(api) - _apiFailedCalls(api)).clamp(0, 1 << 30).toInt();
  }
  final explicit =
      api['pass_count'] ?? api['check_passes'] ?? api['passed_count'];
  if (explicit != null) return _number(explicit);
  return (_apiCalls(api) - _apiFailedCalls(api)).clamp(0, 1 << 30).toInt();
}

int _sumApiMetric(
  List<Map<String, dynamic>> apis,
  int Function(Map<String, dynamic>) value,
) => apis.fold(0, (sum, api) => sum + value(api));

String _runStatus(Map<String, dynamic> run) {
  if (run['passed'] == true) return 'PASSED';
  return _text(run['status'], 'UNKNOWN').toUpperCase();
}

String _runCounts(Map<String, dynamic> run, List<Map<String, dynamic>> apis) {
  final passed = run['api_pass_count'] ?? run['passed_count'];
  final failed = run['api_fail_count'] ?? run['failed_count'];
  if (passed != null || failed != null) {
    return '${_text(passed, '0')} pass · ${_text(failed, '0')} fail';
  }
  final bad = apis.where(_apiFailed).length;
  return '${apis.length - bad} pass · $bad fail';
}

String _metric(Map<String, dynamic> run, String key) {
  final params =
      <String, List<String>>{
        'min_ms': ['responseTime.min', 'min'],
        'avg_ms': ['responseTime.avg', 'avg'],
        'p50_ms': ['responseTime.p50', 'p50', 'med'],
        'p90_ms': ['p90_ms', 'responseTime.p90', 'p(90)', 'p90'],
        'p95_ms': ['responseTime.p95', 'p95', 'p(95)'],
        'p99_ms': ['responseTime.p99', 'p99', 'p(99)'],
        'max_ms': ['responseTime.max', 'max'],
        'rps': ['throughput.requestsPerSecond', 'requestsPerSecond', 'rps'],
        'error_rate': ['errorRate', 'fail_pct', 'error_rate'],
        'request_count': [
          'throughput.requestCount',
          'requestCount',
          'request_count',
        ],
      }[key] ??
      [key];
  final directKeys = <String>[key, ...params];
  for (final directKey in directKeys) {
    if (run[directKey] != null) return _metricString(run[directKey], key);
  }
  final raw = run['metrics_summary'] ?? run['metrics'];
  if (raw is! Map) return 'Not recorded';
  final normalized = params
      .map((value) => value.toLowerCase().replaceAll(RegExp(r'[^a-z0-9]'), ''))
      .toSet();
  for (final entry in raw.entries) {
    final name = '${entry.key}'.toLowerCase().replaceAll(
      RegExp(r'[^a-z0-9]'),
      '',
    );
    if (!normalized.contains(name) && !normalized.any(name.endsWith)) continue;
    return _metricString(entry.value, key);
  }
  return 'Not recorded';
}

String _metricString(dynamic value, String key) {
  dynamic metric = value;
  if (metric is Map) {
    final preferred = switch (key) {
      'min_ms' => ['min', 'value'],
      'avg_ms' => ['avg', 'value'],
      'p50_ms' => ['med', 'p(50)', 'value'],
      'p90_ms' => ['p(90)', 'p90', 'value'],
      'p95_ms' => ['p(95)', 'p95', 'value'],
      'p99_ms' => ['p(99)', 'p99', 'value'],
      'max_ms' => ['max', 'value'],
      'rps' => ['rate', 'value'],
      'error_rate' => ['rate', 'value'],
      _ => ['count', 'value'],
    };
    for (final field in preferred) {
      if (metric[field] != null) {
        metric = metric[field];
        break;
      }
    }
  }
  final number = _numberValue(metric);
  if (number == null) return _text(metric, 'Not recorded');
  if (key == 'error_rate' && number <= 1) {
    return '${(number * 100).toStringAsFixed(2)}%';
  }
  return key.endsWith('_ms')
      ? '${number.toStringAsFixed(2)} ms'
      : number.toStringAsFixed(2);
}

String _correlationId(Map<String, dynamic> api) {
  final response = api['response'];
  if (response is! Map) return _text(api['correlation_id']);
  final headers = response['headers'];
  if (headers is Map) {
    for (final entry in headers.entries) {
      if ('${entry.key}'.toLowerCase() == 'x-correlation-id') {
        return _text(entry.value);
      }
    }
  }
  return _text(api['correlation_id']);
}

pw.Widget _sectionTitle(String text) => pw.Padding(
  padding: const pw.EdgeInsets.only(top: 12, bottom: 6),
  child: pw.Text(
    text,
    style: pw.TextStyle(
      fontSize: 12,
      fontWeight: pw.FontWeight.bold,
      color: _ink,
    ),
  ),
);

pw.Widget _summaryCard(String label, String value, {bool danger = false}) =>
    pw.Container(
      width: 178,
      padding: const pw.EdgeInsets.symmetric(horizontal: 12, vertical: 9),
      decoration: pw.BoxDecoration(
        color: danger ? _redTint : _purpleTint,
        border: pw.Border.all(color: danger ? _redTint : _purpleTint),
        borderRadius: pw.BorderRadius.circular(5),
      ),
      child: pw.Column(
        crossAxisAlignment: pw.CrossAxisAlignment.start,
        children: [
          pw.Text(label, style: const pw.TextStyle(fontSize: 8, color: _muted)),
          pw.SizedBox(height: 2),
          pw.Text(
            value,
            style: pw.TextStyle(
              fontSize: 16,
              fontWeight: pw.FontWeight.bold,
              color: danger ? _red : _ink,
            ),
          ),
        ],
      ),
    );

pw.Widget _infoTable(List<List<String>> rows) => pw.TableHelper.fromTextArray(
  data: rows,
  headerCount: 0,
  cellPadding: const pw.EdgeInsets.symmetric(horizontal: 7, vertical: 5),
  border: pw.TableBorder(
    horizontalInside: const pw.BorderSide(color: _line, width: 0.5),
    bottom: const pw.BorderSide(color: _line, width: 0.5),
  ),
  columnWidths: const {0: pw.FixedColumnWidth(130)},
  cellStyle: const pw.TextStyle(fontSize: 8, color: _ink),
  cellBuilder: (index, data, rowNum) {
    if (index == 0) {
      return pw.Container(
        alignment: pw.Alignment.centerLeft,
        padding: const pw.EdgeInsets.symmetric(horizontal: 7, vertical: 5),
        color: _purpleTint,
        child: pw.Text(
          '$data',
          style: pw.TextStyle(
            fontSize: 8,
            fontWeight: pw.FontWeight.bold,
            color: _purple,
          ),
        ),
      );
    }
    return null;
  },
);

String _endpointLabel(Map<String, dynamic> api) {
  final route =
      '${_text(api['method'], 'N/R').toUpperCase()} ${_text(api['resolved_path'] ?? api['path'] ?? api['url'], 'N/R')}';
  final name = _text(api['name'] ?? api['api_id'] ?? api['id'], 'N/R');
  return name == route ? route : '$name - $route';
}

pw.Widget _apiTable(List<Map<String, dynamic>> apis) {
  String measured(double? value) => value == null ? '' : _formatMs(value);
  final data = <List<String>>[
    [
      'API / METHOD / ROUTE',
      'N',
      'PASS / FAIL',
      'P50',
      'P95',
      'P99',
      'Max',
      '>3s',
      'RESULT',
    ],
    for (var i = 0; i < apis.length; i++)
      [
        _endpointLabel(apis[i]),
        '${_apiCalls(apis[i])}',
        _counts(apis[i]),
        measured(_durationField(apis[i], 'p50')),
        measured(_durationField(apis[i], 'p95')),
        measured(_durationField(apis[i], 'p99')),
        measured(_durationField(apis[i], 'max')),
        _slowCallCount(apis[i])?.toString() ?? '',
        _endpointResult(apis[i]),
      ],
  ];
  return pw.TableHelper.fromTextArray(
    data: data,
    headerCount: 1,
    cellPadding: const pw.EdgeInsets.symmetric(horizontal: 3, vertical: 4),
    headerPadding: const pw.EdgeInsets.symmetric(horizontal: 3, vertical: 5),
    headerStyle: pw.TextStyle(
      fontSize: 7,
      fontWeight: pw.FontWeight.bold,
      color: PdfColors.white,
    ),
    headerDecoration: const pw.BoxDecoration(color: _purple),
    cellStyle: const pw.TextStyle(fontSize: 6.8, color: _ink),
    oddRowDecoration: const pw.BoxDecoration(color: PdfColors.grey100),
    border: pw.TableBorder(
      horizontalInside: const pw.BorderSide(color: _line, width: 0.45),
      bottom: const pw.BorderSide(color: _line, width: 0.6),
    ),
    columnWidths: const {
      0: pw.FlexColumnWidth(4.2),
      1: pw.FixedColumnWidth(38),
      2: pw.FixedColumnWidth(50),
      3: pw.FixedColumnWidth(52),
      4: pw.FixedColumnWidth(52),
      5: pw.FixedColumnWidth(52),
      6: pw.FixedColumnWidth(52),
      7: pw.FixedColumnWidth(32),
      8: pw.FixedColumnWidth(72),
    },
    cellBuilder: (index, cell, rowNum) {
      if (rowNum == 0) return null;
      final failed = _apiFailed(apis[rowNum - 1]);
      final color = failed ? _red : _green;
      return pw.Container(
        alignment: index == 8 ? pw.Alignment.topCenter : pw.Alignment.topLeft,
        padding: const pw.EdgeInsets.symmetric(horizontal: 3, vertical: 4),
        color: index == 8 ? (failed ? _redTint : _greenTint) : null,
        child: pw.Text(
          '$cell',
          style: pw.TextStyle(
            fontSize: 6.8,
            color: index == 8 ? color : _ink,
            fontWeight: index == 8 ? pw.FontWeight.bold : pw.FontWeight.normal,
          ),
        ),
      );
    },
  );
}

pw.Widget _failureEvidence(Map<String, dynamic> api, int index) {
  final response = api['response'];
  final request = api['request'];
  final status = _apiResult(api);
  final latency = _latency(api);
  final correlationId = _correlationId(api);
  final latencyParts = <String>[
    for (final field in const ['min', 'p50', 'p90', 'p95', 'p99', 'max'])
      if (_durationField(api, field) != null)
        '${field.toUpperCase()}: ${_formatMs(_durationField(api, field))}',
  ];
  if (latency != 'N/R') latencyParts.insert(1, 'Avg: $latency');
  return pw.Container(
    margin: const pw.EdgeInsets.only(bottom: 8),
    padding: const pw.EdgeInsets.symmetric(horizontal: 9, vertical: 6),
    decoration: pw.BoxDecoration(
      border: pw.Border.all(color: PdfColors.red200, width: 0.7),
      borderRadius: pw.BorderRadius.circular(4),
      color: PdfColors.white,
    ),
    child: pw.Column(
      crossAxisAlignment: pw.CrossAxisAlignment.start,
      children: [
        pw.Row(
          mainAxisAlignment: pw.MainAxisAlignment.spaceBetween,
          children: [
            pw.Expanded(
              child: pw.Text(
                '${index + 1}. ${_text(api['name'] ?? api['api_id'] ?? api['id'])}',
                style: pw.TextStyle(
                  fontSize: 8.5,
                  fontWeight: pw.FontWeight.bold,
                  color: _red,
                ),
              ),
            ),
            pw.Text(
              status,
              style: pw.TextStyle(
                fontSize: 7.5,
                fontWeight: pw.FontWeight.bold,
                color: _red,
              ),
            ),
          ],
        ),
        pw.SizedBox(height: 2),
        pw.Text(
          '${_text(api['method']).toUpperCase()} ${_text(api['resolved_path'] ?? api['path'] ?? api['url'])}',
          style: const pw.TextStyle(fontSize: 7.5, color: _muted),
        ),
        pw.SizedBox(height: 2),
        pw.Text(
          'Reason: ${_compactReason(_failureReason(api))}',
          style: const pw.TextStyle(fontSize: 7.8, color: _ink),
        ),
      ],
    ),
  );
}

String _compactReason(dynamic raw) {
  if (raw == null) return 'Request failed';
  dynamic value = raw;
  if (value is String) {
    final trimmed = value.trim();
    if (trimmed.isEmpty) return 'Request failed';
    if (trimmed.startsWith('{')) {
      try {
        value = jsonDecode(trimmed);
      } catch (_) {
        return trimmed.length > 180 ? '${trimmed.substring(0, 177)}...' : trimmed;
      }
    } else {
      return trimmed.length > 180 ? '${trimmed.substring(0, 177)}...' : trimmed;
    }
  }
  if (value is Map) {
    for (final key in ['message', 'detail', 'error', 'reason']) {
      final candidate = value[key];
      if (candidate is String && candidate.trim().isNotEmpty) {
        return candidate.trim();
      }
      if (candidate is Map && candidate['message'] is String) {
        final msg = (candidate['message'] as String).trim();
        if (msg.isNotEmpty) return msg;
      }
    }
  }
  final text = value.toString().replaceAll(RegExp(r'\s+'), ' ').trim();
  return text.length > 180 ? '${text.substring(0, 177)}...' : text;
}

Map<String, dynamic> _mapOf(Object? value) =>
    value is Map ? Map<String, dynamic>.from(value) : const <String, dynamic>{};

Map<String, dynamic> _sptEvidence(Map<String, dynamic> run) {
  for (final key in const [
    'observability_evidence',
    'release_observability',
    'observability',
    'comparisons',
    'release_evidence',
  ]) {
    final value = _mapOf(run[key]);
    if (value.isNotEmpty) {
      final nested = _mapOf(value['comparisons']);
      return nested.isNotEmpty ? nested : value;
    }
  }
  return const <String, dynamic>{};
}

String _scoreValue(Map<String, dynamic> health, String key) {
  final score = health[key];
  if (score is Map) {
    return _text(score['score'] ?? score['value'], 'N/R');
  }
  return _text(score, 'N/R');
}

String _releaseDecision(
  Map<String, dynamic> run,
  List<Map<String, dynamic>> apis,
  Map<String, dynamic> evidence,
) {
  final decision = _mapOf(evidence['release_decision']);
  // A failed QA run with unvalidated fixtures cannot establish a service
  // release blocker. Keep the run failed, but hold the release assessment.
  if (decision['qa_fixture_blockers'] == true) return 'HOLD';
  if (apis.any(_apiFailed) || _runStatus(run) == 'FAILED') return 'NO-GO';
  final explicit = _text(
    decision['status'] ?? decision['decision'],
  ).toUpperCase();
  if (const {
    'GO',
    'GO_WITH_CAVEATS',
    'GO-WITH-CAVEATS',
    'NO_GO',
    'NO-GO',
    'HOLD',
  }.contains(explicit)) {
    return explicit.replaceAll('_', '-');
  }
  return 'HOLD';
}

int _sumSlowCalls(List<Map<String, dynamic>> apis) =>
    apis.fold(0, (sum, api) => sum + (_slowCallCount(api) ?? 0));

pw.Widget _sptCard(String label, String value, {bool danger = false}) =>
    pw.Container(
      width: 145,
      padding: const pw.EdgeInsets.symmetric(horizontal: 9, vertical: 8),
      decoration: pw.BoxDecoration(
        color: danger ? _redTint : _purpleTint,
        borderRadius: pw.BorderRadius.circular(4),
      ),
      child: pw.Column(
        crossAxisAlignment: pw.CrossAxisAlignment.start,
        children: [
          pw.Text(label, style: const pw.TextStyle(fontSize: 7, color: _muted)),
          pw.SizedBox(height: 3),
          pw.Text(
            value,
            style: pw.TextStyle(
              fontSize: 11,
              fontWeight: pw.FontWeight.bold,
              color: danger ? _red : _ink,
            ),
          ),
        ],
      ),
    );

pw.Widget _sptContextCell(String label, String value, {double width = 148}) =>
    pw.Container(
      width: width,
      padding: const pw.EdgeInsets.symmetric(horizontal: 8, vertical: 8),
      decoration: const pw.BoxDecoration(color: PdfColors.grey100),
      child: pw.Column(
        crossAxisAlignment: pw.CrossAxisAlignment.start,
        children: [
          pw.Text(
            label,
            style: const pw.TextStyle(fontSize: 6.5, color: _muted),
          ),
          pw.SizedBox(height: 4),
          pw.Text(
            value,
            style: pw.TextStyle(
              fontSize: 8,
              fontWeight: pw.FontWeight.bold,
              color: _ink,
            ),
            maxLines: 2,
          ),
        ],
      ),
    );

List<pw.Widget> _sptRunSection(
  Map<String, dynamic> run,
  List<Map<String, dynamic>> apis,
) {
  final evidence = _sptEvidence(run);
  final navigation = _mapOf(run['observability_resources']);
  final identity = _mapOf(evidence['identity']);
  final collection = _mapOf(evidence['collection']);
  final windows = _mapOf(evidence['windows']);
  final health = _mapOf(evidence['health']);
  final decision = _mapOf(evidence['release_decision']);
  final workload = _mapOf(evidence['workload']);
  final scope = _mapOf(evidence['scope']);
  final failureTriage = evidence['failure_triage'] is List
      ? List<Map<String, dynamic>>.from(
          (evidence['failure_triage'] as List).whereType<Map>(),
        )
      : const <Map<String, dynamic>>[];
  final failures = apis.where(_apiFailed).toList();
  final calls = _sumApiMetric(apis, _apiCalls);
  final passedCalls = _sumApiMetric(apis, _apiPassedCalls);
  final failedCalls = _sumApiMetric(apis, _apiFailedCalls);
  final slowCalls = _sumSlowCalls(apis);
  final slowCallsKnown = apis.every((api) => _slowCallCount(api) != null);
  final slowEndpoints = apis.where((api) => _latencySla(api) == 'FAIL').length;
  final maxLatency = apis
      .map(_maxObservedLatency)
      .whereType<double>()
      .fold<double?>(
        null,
        (max, value) => max == null || value > max ? value : max,
      );
  final release = _releaseDecision(run, apis, evidence);
  final statusTint = release == 'NO-GO' ? _redTint : _purpleTint;
  final statusColor = release == 'NO-GO' ? _red : _purple;
  final baseHealth = _mapOf(health['baseline'] ?? health['before']);
  final afterHealth = _mapOf(health['after'] ?? health['run']);
  final missing = evidence['missing_signals'] ?? collection['missing_signals'];
  final liveMode = _text(
    collection['mode'] ?? evidence['mode'],
    'not collected',
  );
  final liveStatus = _text(collection['status'], 'missing');
  final evidenceSummary = '$liveMode · $liveStatus${collection['duration_ms'] == null ? '' : ' · ${collection['duration_ms']} ms'}';
  bool hasData(dynamic value) => value != null &&
      value.toString().trim().isNotEmpty && value.toString().trim() != 'N/R';
  final service = _text(run['service'] ?? identity['service'], 'N/R');
  final runId = _text(run['id'] ?? run['run_id']);
  final params = _reportParams(run);
  final dataset = _text(
    run['dataset_name'] ??
        run['payload_set_name'] ??
        run['payload_set_version'] ??
        params['dataset_name'] ??
        params['payload_set'] ??
        params['payload_set_version'],
    'N/R',
  );
  final namespace = _text(identity['namespace'] ?? run['namespace'], 'N/R');
  final deployment = _text(identity['deployment'] ?? run['deployment'], 'N/R');
  final image = _text(
    identity['image'] ?? identity['image_tag'] ?? run['image_tag'],
    'N/R',
  );
  final environment = _text(run['environment'] ?? identity['environment']);
  final started = _text(run['started_at'] ?? run['created_at']);
  final finished = _text(run['finished_at']);
  final startedAt = DateTime.tryParse(started);
  final finishedAt = DateTime.tryParse(finished);
  final wallSeconds = startedAt != null && finishedAt != null
      ? finishedAt.difference(startedAt).inMilliseconds / 1000
      : 0.0;
  final endpointRps = wallSeconds > 0
      ? '${(calls / wallSeconds).toStringAsFixed(2)} req/s'
      : 'N/R';
  final endpointErrorRate = calls > 0
      ? '${(failedCalls * 100 / calls).toStringAsFixed(2)}%'
      : 'N/R';
  final afterWindow = _mapOf(windows['after'] ?? windows['run']);
  final runWindow = _mapOf(windows['run']);
  final baselineWindow = _mapOf(windows['baseline']);

  final podRows = (workload['pods'] ?? evidence['pods']) is List
      ? List<Map<String, dynamic>>.from(
          ((workload['pods'] ?? evidence['pods']) as List).whereType<Map>(),
        )
      : const <Map<String, dynamic>>[];
  final resourceMatrix = workload['resource_matrix'] is List
      ? List<Map<String, dynamic>>.from(
          (workload['resource_matrix'] as List).whereType<Map>(),
        )
      : const <Map<String, dynamic>>[];
  final serviceSli = evidence['service_sli'] is List
      ? List<Map<String, dynamic>>.from(
          (evidence['service_sli'] as List).whereType<Map>(),
        )
      : const <Map<String, dynamic>>[];
  final explicitGates = decision['gates'];
  final gateRows = <List<String>>[];
  if (explicitGates is List) {
    for (final item in explicitGates.whereType<Map>()) {
      final gate = Map<String, dynamic>.from(item);
      gateRows.add([
        _text(gate['name'] ?? gate['gate'], 'N/R'),
        _text(gate['policy'] ?? gate['threshold'], 'N/R'),
        _text(gate['observed'] ?? gate['value'], 'N/R'),
        _text(gate['status'], 'HOLD').toUpperCase(),
        _text(gate['effect'] ?? gate['decision_effect'], 'N/R'),
      ]);
    }
  }
  gateRows.insert(0, [
    'SPT endpoint latency',
    'Every completed response <= 3,000 ms',
    '$slowEndpoints endpoint(s)${slowCallsKnown ? ' · $slowCalls slow call(s)' : ''}${maxLatency == null ? '' : ' · max ${_formatMs(maxLatency)}'}',
    slowEndpoints > 0 ? 'FAIL' : (apis.isEmpty ? 'HOLD' : 'PASS'),
    slowEndpoints > 0 ? 'Blocks release' : 'No latency blocker',
  ]);
  if (evidence.isEmpty ||
      collection.isEmpty ||
      missing is List && missing.isNotEmpty) {
    gateRows.add([
      'Live service evidence',
      'Fresh, matching Grafana and Kubernetes signals',
      'Required live signals were not fully collected',
      'HOLD',
      'Release decision not evaluable',
    ]);
  }

  return [
    pw.Container(
      width: double.infinity,
      padding: const pw.EdgeInsets.symmetric(horizontal: 12, vertical: 10),
      decoration: pw.BoxDecoration(
        color: _ink,
        borderRadius: pw.BorderRadius.circular(5),
      ),
      child: pw.Row(
        children: [
          pw.Container(
            padding: const pw.EdgeInsets.symmetric(horizontal: 12, vertical: 7),
            decoration: pw.BoxDecoration(color: statusTint),
            child: pw.Text(
              release,
              style: pw.TextStyle(
                fontSize: 9,
                fontWeight: pw.FontWeight.bold,
                color: statusColor,
              ),
            ),
          ),
          pw.SizedBox(width: 12),
          pw.Expanded(
            child: pw.Column(
              crossAxisAlignment: pw.CrossAxisAlignment.start,
              children: [
                pw.Text(
                  release == 'NO-GO'
                      ? 'Hold this service release'
                      : release == 'HOLD'
                      ? 'Release decision needs valid SPT evidence'
                      : 'Service release assessment',
                  style: pw.TextStyle(
                    fontSize: 12,
                    fontWeight: pw.FontWeight.bold,
                    color: PdfColors.white,
                  ),
                ),
                pw.SizedBox(height: 3),
                pw.Text(
                  decision['qa_fixture_blockers'] == true
                      ? 'QA run failed: $failedCalls request(s). Invalid fixtures and incomplete coverage prevent a service verdict.'
                      : slowEndpoints > 0
                      ? (slowCallsKnown
                            ? '$slowCalls completed response(s) exceeded the 3,000 ms limit; maximum was ${_formatMs(maxLatency)}.'
                            : 'One or more endpoints exceeded the 3,000 ms limit; maximum was ${_formatMs(maxLatency)}.')
                      : release == 'HOLD'
                      ? 'Live service telemetry is missing or incomplete; endpoint findings are shown below.'
                      : '$service completed with $passedCalls passing and $failedCalls failing requests.',
                  style: const pw.TextStyle(
                    fontSize: 8,
                    color: PdfColors.white,
                  ),
                ),
              ],
            ),
          ),
          pw.SizedBox(width: 12),
          pw.Column(
            crossAxisAlignment: pw.CrossAxisAlignment.end,
            children: [
              pw.Text(
                'EVIDENCE',
                style: const pw.TextStyle(
                  fontSize: 7,
                  color: PdfColors.grey300,
                ),
              ),
              pw.SizedBox(height: 3),
              if (evidence.isNotEmpty) pw.Text(
                evidenceSummary,
                style: const pw.TextStyle(fontSize: 8, color: PdfColors.white),
              ),
              pw.Text(
                'Policy: ${_text(decision['policy_version'], 'service-spt-v1')}',
                style: const pw.TextStyle(
                  fontSize: 7,
                  color: PdfColors.grey300,
                ),
              ),
            ],
          ),
        ],
      ),
    ),
    _sectionTitle('Service and deployment'),
    pw.Row(
      mainAxisAlignment: pw.MainAxisAlignment.spaceBetween,
      children: [
        _sptContextCell('SERVICE', service),
        _sptContextCell('ENVIRONMENT', environment),
        if (hasData(namespace)) _sptContextCell('NAMESPACE', namespace),
        if (hasData(deployment)) _sptContextCell('DEPLOYMENT', deployment),
        if (hasData(image)) _sptContextCell(
          'IMAGE / REVISION',
          '$image${hasData(identity['revision'] ?? run['commit']) ? ' / ${identity['revision'] ?? run['commit']}' : ''}',
        ),
        if (hasData(params['duration'] ?? run['duration']) || hasData(dataset)) _sptContextCell(
          'LOAD / DATASET',
          '${_runValue(run, params, 'vus')} VUs${hasData(params['duration'] ?? run['duration']) ? ' · ${params['duration'] ?? run['duration']}' : ''}${hasData(dataset) ? ' · $dataset' : ''}',
        ),
      ],
    ),
    pw.SizedBox(height: 5),
    pw.Text(
      'Run $runId · Started $started · Finished $finished',
      style: const pw.TextStyle(fontSize: 7, color: _muted),
    ),
    if (baseHealth.isNotEmpty && afterHealth.isNotEmpty && hasData(baseHealth['score']) && hasData(afterHealth['score'])) ...[
    _sectionTitle('Service health before and after'),
    pw.Row(
      mainAxisAlignment: pw.MainAxisAlignment.spaceBetween,
      children: [
        _sptContextCell(
          'BASELINE · T0',
          '${_scoreValue(baseHealth, 'score')} / 100\n${_text(baselineWindow['start'], 'N/R')} to ${_text(baselineWindow['end'], 'N/R')}',
          width: 240,
        ),
        _sptContextCell(
          'AFTER · T1',
          '${_scoreValue(afterHealth, 'score')} / 100\n${_text(afterWindow['start'], 'N/R')} to ${_text(afterWindow['end'], 'N/R')}',
          width: 240,
        ),
        _sptContextCell(
          'DERIVED SCORE COMPONENTS',
          _text(
            health['components'] ?? health['component_scores'],
            'N/R; no score evidence attached',
          ),
          width: 280,
        ),
      ],
    ),
    ],
    _sectionTitle('SPT result'),
    if (scope.isNotEmpty) pw.Text(
      'Coverage: ${_text(scope['tested'], '${apis.length}')} of ${_text(scope['catalog_total'], 'N/R')} catalog endpoints; ${_text(scope['method'], 'GET')} only. ${_text(scope['note'], '')}',
      style: const pw.TextStyle(fontSize: 8, color: _muted),
    ),
    pw.Wrap(
      spacing: 6,
      runSpacing: 6,
      children: [
        _sptCard('REQUESTS', '$calls'),
        _sptCard('THROUGHPUT', endpointRps),
        _sptCard(
          'PASS / FAIL',
          '$passedCalls / $failedCalls',
          danger: failedCalls > 0,
        ),
        _sptCard('ERROR RATE', endpointErrorRate),
        if (maxLatency != null) _sptCard('MAX', _formatMs(maxLatency), danger: slowEndpoints > 0),
      ],
    ),
    _sectionTitle('Endpoint evidence · complete catalog matrix'),
    pw.Text(
      'Every catalog endpoint has its own row. The matrix repeats its header across pages; completed responses over 3,000 ms retain their actual duration.',
      style: const pw.TextStyle(fontSize: 7, color: _muted),
    ),
    pw.SizedBox(height: 5),
    if (apis.isEmpty)
      pw.Text(
        'No endpoint rows were recorded for this run.',
        style: const pw.TextStyle(fontSize: 8, color: _red),
      )
    else
      _apiTable(apis),
    pw.NewPage(),
    pw.Text(
      'Service telemetry and release evidence',
      style: pw.TextStyle(
        fontSize: 17,
        fontWeight: pw.FontWeight.bold,
        color: _ink,
      ),
    ),
    pw.Text(
      evidence.isEmpty
          ? 'Measured SPT performance is shown below. Grafana service and pod metrics were not collected for this run.'
          : liveMode == 'live_kubernetes'
          ? 'Kubernetes kubelet measurements were captured before, during and after this SPT run. Grafana service SLI series were unavailable, so overall health remains N/R and release stays HOLD.'
          : 'Available Grafana/Prometheus evidence is tied to this exact SPT run. Uncollected signals are omitted from the metric tables; evidence completeness still affects the release decision.',
      style: const pw.TextStyle(fontSize: 8, color: _muted),
    ),
    if (evidence.isEmpty) ...[
      _sectionTitle('Measured in this SPT run'),
      pw.Wrap(
        spacing: 6,
        runSpacing: 6,
        children: [
          _sptCard('REQUESTS', '$calls'),
          _sptCard('PASS / FAIL', '$passedCalls / $failedCalls', danger: failedCalls > 0),
          _sptCard('P50', _metric(run, 'p50_ms')),
          _sptCard('P95', _metric(run, 'p95_ms')),
          _sptCard('THROUGHPUT', _metric(run, 'rps')),
        ],
      ),
      pw.SizedBox(height: 13),
      pw.Container(
        width: double.infinity,
        padding: const pw.EdgeInsets.all(13),
        decoration: pw.BoxDecoration(
          color: _purpleTint,
          border: pw.Border(left: pw.BorderSide(color: _purple, width: 3)),
        ),
        child: pw.Column(
          crossAxisAlignment: pw.CrossAxisAlignment.start,
          children: [
            pw.Text('Grafana evidence unavailable', style: pw.TextStyle(fontSize: 11, fontWeight: pw.FontWeight.bold, color: _ink)),
            pw.SizedBox(height: 5),
            pw.Text('No query results or baseline series are attached to this run. Service health, CPU, memory, readiness and restart gates remain unverified. Release decision: HOLD.', style: const pw.TextStyle(fontSize: 8, color: _muted)),
            pw.SizedBox(height: 7),
            pw.Text('Run window: $started to $finished', style: const pw.TextStyle(fontSize: 7, color: _ink)),
            pw.Text('Dashboard link: ${_text(navigation['grafana_dashboard_url'], 'not configured')}', style: const pw.TextStyle(fontSize: 7, color: _ink), maxLines: 2),
          ],
        ),
      ),
    ] else ...[
    _sectionTitle('Live data provenance'),
    _infoTable([
      ['Collection', evidenceSummary],
      if (hasData(collection['source'] ?? evidence['source'])) [
        'Query source',
        _text(collection['source'] ?? evidence['source'], 'N/R'),
      ],
      if (hasData(evidence['grafana_dashboard_url'] ?? evidence['dashboard_url'] ?? navigation['grafana_dashboard_url'])) [
        'Dashboard reference',
        _text(
          evidence['grafana_dashboard_url'] ??
              evidence['dashboard_url'] ??
              navigation['grafana_dashboard_url'],
          'N/R',
        ),
      ],
      if (baselineWindow.isNotEmpty) [
        'T0 baseline window',
        '${_text(baselineWindow['start'], 'N/R')} to ${_text(baselineWindow['end'], 'N/R')}',
      ],
      if (runWindow.isNotEmpty) [
        'T1 SPT window',
        '${_text(runWindow['start'], 'N/R')} to ${_text(runWindow['end'], 'N/R')}',
      ],
      if (afterWindow.isNotEmpty) [
        'T2 after window',
        '${_text(afterWindow['start'], 'N/R')} to ${_text(afterWindow['end'], 'N/R')}',
      ],
      if (hasData(collection['query_ids']) || hasData(collection['dashboard_uid'])) [
        'Query IDs / dashboard',
        '${hasData(collection['query_ids']) ? collection['query_ids'] : ''}${hasData(collection['query_ids']) && hasData(collection['dashboard_uid']) ? ' / ' : ''}${hasData(collection['dashboard_uid']) ? collection['dashboard_uid'] : ''}',
      ],
    ]),
    if (serviceSli.isNotEmpty) ...[
      _sectionTitle('Grafana service signals - before / during / after'),
      pw.TableHelper.fromTextArray(
        headers: const ['Signal', 'Baseline T0', 'SPT T1', 'After T2', 'Samples T0 / T1 / T2'],
        data: [
          for (final row in serviceSli)
            [
              _text(row['name']),
              _text(row['baseline']),
              _text(row['run']),
              _text(row['after']),
              _text(row['samples']),
            ],
        ],
        headerStyle: pw.TextStyle(fontSize: 7, fontWeight: pw.FontWeight.bold, color: PdfColors.white),
        headerDecoration: const pw.BoxDecoration(color: _ink),
        cellStyle: const pw.TextStyle(fontSize: 7, color: _ink),
        cellPadding: const pw.EdgeInsets.symmetric(horizontal: 5, vertical: 6),
        oddRowDecoration: const pw.BoxDecoration(color: PdfColors.grey100),
      ),
    ],
    if (serviceSli.isEmpty && (hasData(workload['cpu']) || hasData(workload['memory']) || hasData(workload['desired_replicas']) || hasData(workload['hpa_current']) || hasData(workload['restart_delta']))) ...[
    _sectionTitle('Resource headroom and rollout'),
    _infoTable([
      if (hasData(workload['cpu'])) ['CPU peak', _text(workload['cpu']).replaceAll(' / N/R', '')],
      if (hasData(workload['memory'])) ['Memory working set', _text(workload['memory']).replaceAll(' / N/R', '')],
      if (hasData(workload['desired_replicas']) && hasData(workload['available_replicas']) && hasData(workload['ready_replicas'])) [
        'Desired / available / ready',
        '${_text(workload['desired_replicas'], 'N/R')} / ${_text(workload['available_replicas'], 'N/R')} / ${_text(workload['ready_replicas'], 'N/R')}',
      ],
      if (hasData(workload['hpa_current']) && hasData(workload['hpa_min']) && hasData(workload['hpa_max'])) [
        'HPA current / min / max',
        '${_text(workload['hpa_current'], 'N/R')} / ${_text(workload['hpa_min'], 'N/R')} / ${_text(workload['hpa_max'], 'N/R')}',
      ],
      if (hasData(workload['restart_delta']) && hasData(workload['oom_kills'])) [
        'Restart delta / OOM kills',
        '${_text(workload['restart_delta'], 'N/R')} / ${_text(workload['oom_kills'], 'N/R')}',
      ],
    ]),
    ],
    if (resourceMatrix.isNotEmpty && serviceSli.isEmpty) ...[
      pw.NewPage(),
      _sectionTitle('Before / during / after resource matrix'),
      pw.TableHelper.fromTextArray(
        headers: const [
          'Phase',
          'UTC window',
          'Samples',
          'CPU peak',
          'Memory peak',
        ],
        data: [
          for (final row in resourceMatrix)
            [
              _text(row['phase'], 'N/R'),
              _text(row['window'], 'N/R'),
              _text(row['samples'], 'N/R'),
              _text(row['cpu_peak'], 'N/R').replaceAll(' / N/R', ''),
              _text(row['memory_peak'], 'N/R').replaceAll(' / N/R', ''),
            ],
        ],
        headerStyle: pw.TextStyle(
          fontSize: 7,
          fontWeight: pw.FontWeight.bold,
          color: PdfColors.white,
        ),
        headerDecoration: const pw.BoxDecoration(color: _ink),
        cellStyle: const pw.TextStyle(fontSize: 7, color: _ink),
        cellPadding: const pw.EdgeInsets.symmetric(horizontal: 4, vertical: 4),
        oddRowDecoration: const pw.BoxDecoration(color: PdfColors.grey100),
      ),
    ],
    ],
    if (evidence.isNotEmpty) ...[
    if (podRows.isNotEmpty && resourceMatrix.isEmpty) pw.NewPage(),
    if (podRows.isNotEmpty) ...[
    _sectionTitle('Pod-level detail (${podRows.length})'),
      pw.TableHelper.fromTextArray(
        headers: const [
          'Pod',
          'Ready / phase',
          'CPU / limit',
          'Memory / limit',
          'Restarts / delta',
          'Last termination / OOM',
        ],
        data: [
          for (final pod in podRows)
            [
              _text(pod['name'] ?? pod['pod']),
              '${_text(pod['ready'], 'N/R')} / ${_text(pod['phase'], 'N/R')}',
              _text(pod['cpu'], 'N/R'),
              _text(pod['memory'], 'N/R'),
              '${_text(pod['restarts'], 'N/R')} / ${_text(pod['restart_delta'], 'N/R')}',
              '${_text(pod['last_termination'], 'None')} / ${_text(pod['oom_kills'], 'N/R')}',
            ],
        ],
        headerStyle: pw.TextStyle(
          fontSize: 7,
          fontWeight: pw.FontWeight.bold,
          color: PdfColors.white,
        ),
        headerDecoration: const pw.BoxDecoration(color: _ink),
        cellStyle: const pw.TextStyle(fontSize: 7, color: _ink),
        cellPadding: const pw.EdgeInsets.symmetric(horizontal: 4, vertical: 4),
        oddRowDecoration: const pw.BoxDecoration(color: PdfColors.grey100),
      ),
    ],
    ],
    if (serviceSli.isNotEmpty) pw.NewPage(),
    _sectionTitle('Release gates and rationale'),
    if (decision['qa_fixture_blockers'] == true) pw.Text(
      'QA run result: FAILED. Release verdict: HOLD until valid fixtures and full catalog coverage are verified.',
      style: pw.TextStyle(fontSize: 8, fontWeight: pw.FontWeight.bold, color: _red),
    ),
    pw.TableHelper.fromTextArray(
      headers: const [
        'Gate',
        'Policy',
        'Observed',
        'Status',
        'Decision effect',
      ],
      data: gateRows,
      headerStyle: pw.TextStyle(
        fontSize: 7,
        fontWeight: pw.FontWeight.bold,
        color: PdfColors.white,
      ),
      headerDecoration: const pw.BoxDecoration(color: _ink),
      cellStyle: const pw.TextStyle(fontSize: 7, color: _ink),
      cellPadding: const pw.EdgeInsets.symmetric(horizontal: 4, vertical: 4),
      oddRowDecoration: const pw.BoxDecoration(color: PdfColors.grey100),
    ),
    pw.SizedBox(height: 7),
    pw.Container(
      width: double.infinity,
      padding: const pw.EdgeInsets.all(8),
      decoration: pw.BoxDecoration(
        color: release == 'NO-GO' ? _redTint : _purpleTint,
        border: pw.Border.all(
          color: release == 'NO-GO' ? _redTint : _purpleTint,
        ),
        borderRadius: pw.BorderRadius.circular(4),
      ),
      child: pw.Text(
        _text(
          decision['rationale'],
          release == 'NO-GO'
              ? 'NO-GO is caused by measured API failures or 3-second SLA breaches.'
              : 'HOLD: a release decision requires complete run-bound live service and pod evidence.',
        ),
        style: const pw.TextStyle(fontSize: 8, color: _ink),
      ),
    ),
    if (failureTriage.isNotEmpty) ...[
      _sectionTitle('Failed API triage - test issue versus service issue'),
      pw.TableHelper.fromTextArray(
        headers: const ['Endpoint', 'HTTP', 'Current evidence', 'Next action'],
        data: [
          for (final item in failureTriage)
            [
              _text(item['endpoint'], ''),
              _text(item['http'], ''),
              _text(item['finding'], ''),
              _text(item['action'], ''),
            ],
        ],
        headerStyle: pw.TextStyle(fontSize: 7, fontWeight: pw.FontWeight.bold, color: PdfColors.white),
        headerDecoration: const pw.BoxDecoration(color: _ink),
        cellStyle: const pw.TextStyle(fontSize: 7, color: _ink),
        cellPadding: const pw.EdgeInsets.symmetric(horizontal: 4, vertical: 5),
        oddRowDecoration: const pw.BoxDecoration(color: PdfColors.grey100),
        columnWidths: const {0: pw.FlexColumnWidth(1.2), 1: pw.FixedColumnWidth(38), 2: pw.FlexColumnWidth(2.2), 3: pw.FlexColumnWidth(1.8)},
      ),
    ],
    if (failures.isNotEmpty) ...[
      _sectionTitle('Failed endpoint details (${failures.length})'),
      ...failures.asMap().entries.map(
        (entry) => _failureEvidence(entry.value, entry.key),
      ),
    ],
    pw.SizedBox(height: 6),
    pw.Text(
      'Evidence source: QA SPT run $runId${serviceSli.isNotEmpty ? '; Grafana/Prometheus query results for T0, T1 and T2 (service-wide traffic)' : ''}.',
      style: const pw.TextStyle(fontSize: 6.5, color: _muted),
    ),
  ];
}

Map<String, dynamic> _reportParams(Map<String, dynamic> run) {
  final params = run['params'];
  if (params is Map) return Map<String, dynamic>.from(params);
  final payloads = run['payloads_used'];
  if (payloads is Map && payloads['run_params'] is Map) {
    return Map<String, dynamic>.from(payloads['run_params'] as Map);
  }
  return const <String, dynamic>{};
}

String _runValue(
  Map<String, dynamic> run,
  Map<String, dynamic> params,
  String key,
) => _text(run[key] ?? params[key], 'N/R');

List<pw.Widget> _runSection(
  Map<String, dynamic> run,
  List<Map<String, dynamic>> apis,
) {
  final runId = _text(run['id'] ?? run['run_id']);
  final params = _reportParams(run);
  final failures = apis.where(_apiFailed).toList();
  final metrics = [
    'Min ${_metric(run, 'min_ms')}',
    'Avg ${_metric(run, 'avg_ms')}',
    'P50 ${_metric(run, 'p50_ms')}',
    'P90 ${_metric(run, 'p90_ms')}',
    'P95 ${_metric(run, 'p95_ms')}',
    'P99 ${_metric(run, 'p99_ms')}',
    'Max ${_metric(run, 'max_ms')}',
  ].join(' | ');
  final totalCalls = _sumApiMetric(apis, _apiCalls);
  final passedCalls = _sumApiMetric(apis, _apiPassedCalls);
  final failedCalls = _sumApiMetric(apis, _apiFailedCalls);
  final dataset =
      run['dataset_name'] ??
      run['payload_set_name'] ??
      run['payload_set_version'] ??
      params['dataset_name'] ??
      params['payload_set'] ??
      params['payload_set_version'];
  final metadata = <List<String>>[
    ['Run ID', runId],
    [
      'Service / config',
      '${_text(run['service'], 'N/R')} / ${_text(run['config_name'] ?? run['name'], 'N/R')}',
    ],
    [
      'Status / environment',
      '${_runStatus(run)} / ${_text(run['environment'], 'N/R')}',
    ],
    [
      'Test type / profile',
      '${_text(run['test_type'], 'N/R')} / ${_text(run['run_profile'] ?? params['profile'], 'N/R')}',
    ],
    ['Target URL', _text(run['target_url'], 'N/R')],
    [
      'Started / finished',
      '${_text(run['started_at'] ?? run['created_at'], 'N/R')} / ${_text(run['finished_at'], 'N/R')}',
    ],
    [
      'Load settings',
      'VUs ${_runValue(run, params, 'vus')} | calls ${_text(params['iterations'] ?? params['calls'] ?? run['iterations'], 'N/R')} | duration ${_text(params['duration'] ?? run['duration'], 'N/R')}',
    ],
    ['Dataset / payload set', _text(dataset, 'N/R')],
    [
      'API coverage',
      '${apis.length} / ${_text(run['api_count'], 'N/R')} endpoints',
    ],
    ['Latency policy', '3,000 ms SLA ? 120,000 ms transport cap'],
    ['Service latency', metrics],
    [
      'Calls / RPS / error rate',
      '$totalCalls total ? $passedCalls pass ? $failedCalls fail ? ${_metric(run, 'rps')} RPS ? ${_metric(run, 'error_rate')} error rate',
    ],
    [
      'Trace / correlation',
      '${_text(run['trace_id'], 'N/R')} / ${_text(run['correlation_id'], 'N/R')}',
    ],
    if (_text(run['error']) != 'N/R') ['Run error', _text(run['error'])],
  ];
  return [
    pw.SizedBox(height: 10),
    pw.Container(
      width: double.infinity,
      padding: const pw.EdgeInsets.symmetric(horizontal: 9, vertical: 7),
      decoration: const pw.BoxDecoration(color: _purpleTint),
      child: pw.Text(
        '${_text(run['service'], 'Service')} | ${_text(run['config_name'] ?? run['name'], runId)}',
        style: pw.TextStyle(
          fontSize: 13,
          fontWeight: pw.FontWeight.bold,
          color: _purple,
        ),
      ),
    ),
    _sectionTitle('Run details'),
    _infoTable(metadata),
    _sectionTitle('Per-endpoint results (${apis.length}) | N/R = not recorded'),
    if (apis.isEmpty)
      pw.Text(
        'No per-endpoint result data was recorded for this run.',
        style: const pw.TextStyle(fontSize: 8, color: _muted),
      )
    else
      _apiTable(apis),
    if (failures.isNotEmpty) ...[
      _sectionTitle('Failed API evidence (${failures.length})'),
      ...failures.asMap().entries.map(
        (entry) => _failureEvidence(entry.value, entry.key),
      ),
    ],
  ];
}

Future<Uint8List> buildQaPdfReport({
  required String title,
  required List<Map<String, dynamic>> runs,
  required Map<String, List<Map<String, dynamic>>> apisByRun,
  String? scope,
}) async {
  final doc = pw.Document(title: title, author: 'AM QA');
  final allApis = apisByRun.values.expand((rows) => rows).toList();
  final failedApis = allApis.where(_apiFailed).toList();
  final failedRuns = runs.where((run) => _runStatus(run) == 'FAILED').length;
  final passCount = allApis.length - failedApis.length;
  final primaryRun = runs.length == 1 ? runs.first : null;
  final isSingleSpt =
      primaryRun != null && '${primaryRun['test_type']}'.toLowerCase() == 'k6';

  doc.addPage(
    pw.MultiPage(
      pageFormat: PdfPageFormat.a4.landscape,
      maxPages: 2000,
      margin: const pw.EdgeInsets.fromLTRB(30, 30, 30, 34),
      footer: (context) => pw.Container(
        padding: const pw.EdgeInsets.only(top: 5),
        decoration: const pw.BoxDecoration(
          border: pw.Border(top: pw.BorderSide(color: _line, width: 0.5)),
        ),
        child: pw.Row(
          mainAxisAlignment: pw.MainAxisAlignment.spaceBetween,
          children: [
            pw.Text(
              'AM QA · Confidential test data redacted',
              style: const pw.TextStyle(fontSize: 7, color: _muted),
            ),
            pw.Text(
              'Page ${context.pageNumber} of ${context.pagesCount}',
              style: const pw.TextStyle(fontSize: 7, color: _muted),
            ),
          ],
        ),
      ),
      build: (_) => [
        pw.Container(
          padding: const pw.EdgeInsets.only(bottom: 10),
          decoration: const pw.BoxDecoration(
            border: pw.Border(bottom: pw.BorderSide(color: _purple, width: 2)),
          ),
          child: pw.Row(
            crossAxisAlignment: pw.CrossAxisAlignment.end,
            mainAxisAlignment: pw.MainAxisAlignment.spaceBetween,
            children: [
              pw.Column(
                crossAxisAlignment: pw.CrossAxisAlignment.start,
                children: [
                  pw.Text(
                    'AM · QUALITY ENGINEERING',
                    style: pw.TextStyle(
                      fontSize: 8,
                      fontWeight: pw.FontWeight.bold,
                      color: _purple,
                    ),
                  ),
                  pw.SizedBox(height: 4),
                  pw.Text(
                    title,
                    style: pw.TextStyle(
                      fontSize: 23,
                      fontWeight: pw.FontWeight.bold,
                      color: _ink,
                    ),
                  ),
                  if (scope != null && scope.isNotEmpty) ...[
                    pw.SizedBox(height: 3),
                    pw.Text(
                      scope,
                      style: const pw.TextStyle(fontSize: 8, color: _muted),
                    ),
                  ],
                ],
              ),
              pw.Text(
                'Generated ${DateTime.now().toLocal().toString().split('.').first}',
                style: const pw.TextStyle(fontSize: 8, color: _muted),
              ),
            ],
          ),
        ),
        if (!isSingleSpt) ...[
          pw.SizedBox(height: 10),
          pw.Container(
            width: double.infinity,
            padding: const pw.EdgeInsets.symmetric(horizontal: 8, vertical: 6),
            decoration: const pw.BoxDecoration(color: _purpleTint),
            child: pw.Text(
              'Performance rule: response time above 3,000 ms is FAIL. Requests continue until response, with a 120,000 ms transport safety cap. Endpoint percentiles are measured during the SPT run. Trace sample latency is a separate post-run request.',
              style: pw.TextStyle(fontSize: 7.5, color: _ink),
            ),
          ),
          pw.SizedBox(height: 8),
          pw.Wrap(
            spacing: 8,
            runSpacing: 6,
            children: [
              _summaryCard('RUNS', '${runs.length}'),
              _summaryCard(
                'FAILED RUNS',
                '$failedRuns',
                danger: failedRuns > 0,
              ),
              _summaryCard('API ENDPOINTS', '${allApis.length}'),
              _summaryCard('PASSED APIs', '$passCount'),
              _summaryCard(
                'FAILED APIs',
                '${failedApis.length}',
                danger: failedApis.isNotEmpty,
              ),
            ],
          ),
        ],
        if (runs.length > 1) ...[
          _sectionTitle('Run overview'),
          pw.TableHelper.fromTextArray(
            headers: const [
              'Service',
              'Run ID',
              'Status',
              'Environment',
              'Started',
              'API pass / fail',
              'P90',
              'VUs / calls',
            ],
            data: [
              for (final run in runs)
                [
                  _text(run['service']),
                  _text(run['id'] ?? run['run_id']),
                  _runStatus(run),
                  _text(run['environment']),
                  _text(run['started_at'] ?? run['created_at']),
                  _runCounts(
                    run,
                    apisByRun[_text(run['id'] ?? run['run_id'])] ?? const [],
                  ),
                  _metric(run, 'p90_ms'),
                  '${_text(run['vus'])} / ${_text(run['iterations'])}',
                ],
            ],
            headerStyle: pw.TextStyle(
              fontSize: 7.2,
              fontWeight: pw.FontWeight.bold,
              color: PdfColors.white,
            ),
            headerDecoration: const pw.BoxDecoration(color: _purple),
            cellStyle: const pw.TextStyle(fontSize: 7, color: _ink),
            cellPadding: const pw.EdgeInsets.symmetric(
              horizontal: 5,
              vertical: 4,
            ),
            oddRowDecoration: const pw.BoxDecoration(color: PdfColors.grey100),
            border: pw.TableBorder(
              horizontalInside: const pw.BorderSide(color: _line, width: 0.45),
            ),
            columnWidths: const {
              0: pw.FlexColumnWidth(1.15),
              1: pw.FlexColumnWidth(1.55),
              2: pw.FixedColumnWidth(55),
              3: pw.FixedColumnWidth(48),
              4: pw.FlexColumnWidth(1.2),
              5: pw.FixedColumnWidth(75),
              6: pw.FixedColumnWidth(45),
              7: pw.FixedColumnWidth(58),
            },
          ),
        ],
        for (final run in runs)
          ...('${run['test_type']}'.toLowerCase() == 'k6'
              ? _sptRunSection(
                  run,
                  apisByRun[_text(run['id'] ?? run['run_id'])] ??
                      const <Map<String, dynamic>>[],
                )
              : _runSection(
                  run,
                  apisByRun[_text(run['id'] ?? run['run_id'])] ??
                      const <Map<String, dynamic>>[],
                )),
      ],
    ),
  );
  return doc.save();
}
