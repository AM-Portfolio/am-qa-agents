from __future__ import annotations

import json
from typing import Any


def generate_k6_script(
    apis: list[dict[str, Any]],
    *,
    service: str,
    vus: int,
    duration: str,
    iterations: int | None = None,
    capture_traces: bool = False,
    capture_failures: bool = True,
    capture_all_calls: bool = False,
    max_samples: int = 500,
    trace_body_max: int = 8000,
    progress_url: str | None = None,
) -> str:
    apis_literal = json.dumps(apis)
    opts_lines = [f"  vus: {vus},"]
    if iterations is not None:
        opts_lines.append(f"  iterations: {iterations},")
    else:
        opts_lines.append(f"  duration: '{duration}',")
    opts_block = "\n".join(opts_lines)

    return f"""import http from 'k6/http';
import {{ check, group }} from 'k6';
import {{ Trend, Counter, Gauge }} from 'k6/metrics';

const apis = {apis_literal};
const CAPTURE_TRACES = {'true' if capture_traces else 'false'};
const CAPTURE_FAILURES = {'true' if capture_failures else 'false'};
const CAPTURE_ALL = {'true' if capture_all_calls else 'false'};
const MAX_SAMPLES = {int(max_samples)};
const TRACE_BODY_MAX = {trace_body_max};
const MAX_RESPONSE_TIME_MS = 3000;
// Keep measurement timeout independent from the 3s SLA. Slow APIs must finish
// so their actual response latency is recorded and then classified as failed.
const REQUEST_TIMEOUT = '120s';
const BASE_URL = (__ENV.POC_BASE_URL || __ENV.POC_TARGET_URL || '').replace(/\\/$/, '');
const PROGRESS_URL = __ENV.SPT_PROGRESS_URL || {json.dumps(progress_url or "")};
const SAMPLE_URL = __ENV.SPT_SAMPLE_URL || '';
const TOTAL_ITERS = {iterations if iterations is not None else "null"};

function safeId(id) {{
  return String(id || 'api').replace(/[^a-zA-Z0-9_]/g, '_');
}}

// Per-API metrics (unique names) — k6 summary does not expand tagged custom metrics
const sptDur = {{}};
const sptHttp = {{}};
const sptReqs = {{}};
const sptFails = {{}};
const sptSlow = {{}};
const sptFunc = {{}};
const sptStatus = {{}};
for (const api of apis) {{
  const s = safeId(api.id);
  sptDur[api.id] = new Trend('spt_dur_' + s, true);
  sptHttp[api.id] = new Gauge('spt_http_' + s);
  sptReqs[api.id] = new Counter('spt_reqs_' + s);
  sptFails[api.id] = new Counter('spt_fails_' + s);
  sptSlow[api.id] = new Counter('spt_slow_' + s);
  sptFunc[api.id] = new Counter('spt_func_' + s);
  sptStatus[api.id] = {{
    '2xx': new Counter('spt_status2xx_' + s),
    '3xx': new Counter('spt_status3xx_' + s),
    '4xx': new Counter('spt_status4xx_' + s),
    '5xx': new Counter('spt_status5xx_' + s),
    other: new Counter('spt_statusother_' + s),
  }};
}}

export const options = {{
{opts_block}
  tags: {{ service: '{service}' }},
  summaryTrendStats: ['avg', 'min', 'med', 'max', 'p(90)', 'p(95)', 'p(99)'],
}};

function runCheck(res, checks, durationMs, api) {{
  const rules = checks && checks.length ? checks : ['status_2xx'];
  let ok = check(res, {{ 'not an HTML page': (r) => !isHtmlResponse(r, api) }});
  for (const rule of rules) {{
    if (rule === 'status_2xx') {{
      ok = check(res, {{ 'status 2xx': (r) => r.status >= 200 && r.status < 300 }}) && ok;
    }} else if (rule === 'status_3xx') {{
      ok = check(res, {{ 'status 3xx': (r) => r.status >= 300 && r.status < 400 }}) && ok;
    }} else if (rule.startsWith('status_')) {{
      const code = parseInt(rule.replace('status_', ''), 10);
      ok = check(res, {{ [`status ${{code}}`]: (r) => r.status === code }}) && ok;
    }}
  }}
  ok = check(
    {{ duration_ms: durationMs }},
    {{ 'response <= 3000ms': (r) => r.duration_ms <= MAX_RESPONSE_TIME_MS }}
  ) && ok;
  return ok;
}}

// A 2xx HTML page is an ingress/SPA fall-through, not an API answer.
function isHtmlResponse(res, api) {{
  if (api && api.allow_html) return false;
  const ct = String((res.headers && (res.headers['Content-Type'] || res.headers['content-type'])) || '').toLowerCase();
  if (ct.indexOf('text/html') !== -1 || ct.indexOf('application/xhtml') !== -1) return true;
  const head = String(res.body || '').slice(0, 256).replace(/^\s+/, '').toLowerCase();
  return head.indexOf('<!doctype html') === 0 || head.indexOf('<html') === 0;
}}

// Functional verdict (status rules only). Latency is judged separately so a slow
// but correct endpoint is reported as a performance finding, not a functional one.
function statusOk(res, checks, api) {{
  if (res.status >= 200 && res.status < 400 && isHtmlResponse(res, api)) return false;
  const rules = checks && checks.length ? checks : ['status_2xx'];
  for (const rule of rules) {{
    if (rule === 'status_2xx') {{
      if (!(res.status >= 200 && res.status < 300)) return false;
    }} else if (rule === 'status_3xx') {{
      if (!(res.status >= 300 && res.status < 400)) return false;
    }} else if (rule.startsWith('status_')) {{
      const code = parseInt(rule.replace('status_', ''), 10);
      if (!isNaN(code) && res.status !== code) return false;
    }}
  }}
  return true;
}}

function truncateBody(body) {{
  if (body == null) return null;
  const s = String(body);
  return s.length > TRACE_BODY_MAX ? s.slice(0, TRACE_BODY_MAX) + '…[truncated]' : s;
}}

function postSample(api, url, reqHeaders, reqBody, res, durationMs, passed) {{
  if (!SAMPLE_URL) return;
  const wantFail = CAPTURE_FAILURES && !passed;
  const wantOk = CAPTURE_TRACES && passed;
  if (!CAPTURE_ALL && !wantFail && !wantOk) return;
  if (!globalThis.__sptSampleCount) globalThis.__sptSampleCount = 0;
  if (globalThis.__sptSampleCount >= MAX_SAMPLES) return;
  // Legacy one-sample-per-API when not capturing every call
  if (!CAPTURE_ALL) {{
    if (!globalThis.__sptPosted) globalThis.__sptPosted = {{}};
    const prev = globalThis.__sptPosted[api.id];
    if (prev === 'fail') return;
    if (passed && prev === 'ok') return;
    if (passed && prev) return;
  }}
  const callIndex = globalThis.__sptSampleCount + 1;
  try {{
    http.post(
      SAMPLE_URL,
      JSON.stringify({{
        api_id: api.id,
        name: api.name,
        method: api.method,
        path: api.path,
        url,
        call_index: callIndex,
        vu: __VU,
        iter: __ITER,
        request: {{ headers: reqHeaders, body: reqBody }},
        response: {{
          status: res.status,
          headers: res.headers,
          body: truncateBody(res.body),
        }},
        timings: {{ duration_ms: durationMs }},
        checks_passed: passed,
      }}),
      {{
        headers: {{ 'Content-Type': 'application/json' }},
        timeout: '2s',
        tags: {{ name: 'spt_sample', api_id: 'spt.sample' }},
      }}
    );
    globalThis.__sptSampleCount = callIndex;
    if (!CAPTURE_ALL) {{
      if (!globalThis.__sptPosted) globalThis.__sptPosted = {{}};
      globalThis.__sptPosted[api.id] = passed ? 'ok' : 'fail';
    }}
  }} catch (e) {{ /* ignore */ }}
}}

function reportProgress(payload) {{
  if (!PROGRESS_URL) return;
  const body = Object.assign(
    {{
      vu: __VU,
      iter: __ITER,
      total: TOTAL_ITERS,
      api_count: apis.length,
    }},
    payload || {{ event: 'tick' }}
  );
  try {{
    http.post(PROGRESS_URL, JSON.stringify(body), {{
      headers: {{ 'Content-Type': 'application/json' }},
      timeout: '800ms',
      tags: {{ name: 'spt_progress', api_id: 'spt.progress' }},
    }});
  }} catch (e) {{ /* ignore progress errors */ }}
}}

function buildUrl(api) {{
  // `path` is the OpenAPI template; `resolved_path` contains generated
  // schema-valid path parameters. Prefer the latter so template parameters never
  // reaches a service as a literal placeholder.
  let url = BASE_URL + (api.resolved_path || api.path);
  const q = api.query || {{}};
  const keys = Object.keys(q);
  if (keys.length) {{
    url += '?' + keys.map((k) => encodeURIComponent(k) + '=' + encodeURIComponent(q[k])).join('&');
  }}
  return url;
}}

function doRequest(api) {{
  const url = buildUrl(api);
  const tags = {{ api_id: api.id, name: api.name }};
  const params = {{
    headers: api.headers || {{}},
    tags,
    // The SLA is checked after the response; this timeout only prevents a
    // permanently hung socket from blocking the load run indefinitely.
    timeout: REQUEST_TIMEOUT,
  }};
  const start = Date.now();
  let res;
  // k6 form-encodes plain JS objects; services expect JSON, so every object or
  // array body is serialised explicitly and tagged application/json.
  let body = api.body != null ? api.body : undefined;
  if (body !== undefined && typeof body === 'object') {{
    body = JSON.stringify(body);
    const hdrs = Object.assign({{}}, params.headers);
    if (!Object.keys(hdrs).some((h) => h.toLowerCase() === 'content-type')) {{
      hdrs['Content-Type'] = 'application/json';
    }}
    params.headers = hdrs;
  }}
  switch (api.method) {{
    case 'POST':
      res = http.post(url, body, params);
      break;
    case 'PUT':
      res = http.put(url, body, params);
      break;
    case 'PATCH':
      res = http.patch(url, body, params);
      break;
    case 'DELETE':
      res = http.del(url, body, params);
      break;
    default:
      res = http.get(url, params);
  }}
  const durationMs = Date.now() - start;
  const passed = runCheck(res, api.checks, durationMs, api);
  if (sptDur[api.id]) sptDur[api.id].add(durationMs);
  if (sptHttp[api.id]) sptHttp[api.id].add(res.status);
  if (sptReqs[api.id]) sptReqs[api.id].add(1);
  if (durationMs > MAX_RESPONSE_TIME_MS && sptSlow[api.id]) sptSlow[api.id].add(1);
  const statusFamily = res.status >= 200 && res.status < 300 ? '2xx'
    : res.status >= 300 && res.status < 400 ? '3xx'
    : res.status >= 400 && res.status < 500 ? '4xx'
    : res.status >= 500 && res.status < 600 ? '5xx' : 'other';
  if (sptStatus[api.id] && sptStatus[api.id][statusFamily]) sptStatus[api.id][statusFamily].add(1);
  if (!passed && sptFails[api.id]) sptFails[api.id].add(1);
  if (!statusOk(res, api.checks, api) && sptFunc[api.id]) sptFunc[api.id].add(1);
  postSample(api, url, params.headers, api.body, res, durationMs, passed);
  // Fine-grained progress so UI moves during slow multi-API iterations
  reportProgress({{ event: 'api', api_id: api.id }});
}}

export default function () {{
  reportProgress({{ event: 'tick_start' }});
  for (const api of apis) {{
    group(api.id, () => doRequest(api));
  }}
  reportProgress({{ event: 'tick' }});
}}

export function handleSummary(data) {{
  return {{ 'summary.json': JSON.stringify(data, null, 2) }};
}}
"""
