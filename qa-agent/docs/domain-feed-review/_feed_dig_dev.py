"""Feed Contabo dig Contabo dig QA portal: OpenAPI + datasets + env/token mapping + flows.

Target: https://am-dev.asrax.in/qa (override with QA_BASE_URL).

  python _feed_dig_dev.py
  python _feed_dig_dev.py --skip-generate-all   # import only
  python _feed_dig_dev.py --services am-news,am-portfolio
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

import yaml

REVIEW = Path(__file__).resolve().parent
SPECS = Path(os.environ.get("AM_SPECS_DIR", r"f:\am-repos\am-repos\am-specs"))
BASE = os.environ.get("QA_BASE_URL", "https://am-dev.asrax.in/qa").rstrip("/")
ENV = "dev"
REPORT = REVIEW / "DIG_FEED_REPORT.json"

# Sensible Contabo dig Contabo dig defaults for {{placeholders}} (token filled when try-token works).
DEFAULT_ENV: dict[str, str] = {
    "token": "",
    "Authorization": "Bearer {{token}}",
    "symbol": "RELIANCE",
    "symbols": "RELIANCE,TCS",
    "query": "reliance",
    "exchange": "NSE",
    "indexSymbol": "NIFTY",
    "isIndexSymbol": "false",
    "timeFrame": "1D",
    "schemeCode": "120503",
    "ipoId": "1",
    "watchlistId": "1",
    "userId": "1",
    "user_id": "1",
    "portfolioId": "1",
    "basketId": "1",
    "draftId": "1",
    "interval": "1d",
    "type": "equity",
}


def http_json(
    method: str,
    url: str,
    body: dict | list | None = None,
    *,
    timeout: int = 300,
) -> tuple[int, Any]:
    data = None
    # Cloudflare Contabo dig Contabo dig bans default Python-urllib UA (1010).
    headers = {
        "Accept": "application/json",
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/120.0.0.0 Safari/537.36 am-qa-feed/1.0"
        ),
    }
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as res:
            raw = res.read().decode("utf-8")
            try:
                return res.status, json.loads(raw) if raw else {}
            except Exception:
                return res.status, raw
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", errors="replace")
        try:
            return e.code, json.loads(raw)
        except Exception:
            return e.code, raw
    except Exception as exc:
        return 0, {"error": str(exc)}


def load_catalog_services() -> list[dict]:
    cat = yaml.safe_load((REVIEW / "catalog.yaml").read_text(encoding="utf-8"))
    return list(cat.get("services") or [])


def load_openapi(sid: str) -> dict | None:
    j = SPECS / "services" / sid / "openapi.json"
    y = SPECS / "services" / sid / "openapi.yaml"
    if j.exists():
        return json.loads(j.read_text(encoding="utf-8"))
    if y.exists():
        return yaml.safe_load(y.read_text(encoding="utf-8"))
    return None


def load_payload_set(sid: str) -> dict | None:
    p = SPECS / "postman" / "datasets" / sid / "payload_set.json"
    if not p.exists():
        return None
    return json.loads(p.read_text(encoding="utf-8"))


def payload_set_from_openapi(sid: str, doc: dict) -> dict:
    """Build a minimal per-op mapping from am-specs OpenAPI (client-side)."""
    apis: dict[str, Any] = {}
    paths = doc.get("paths") if isinstance(doc.get("paths"), dict) else {}
    for path, item in paths.items():
        if not isinstance(item, dict):
            continue
        for method, op in item.items():
            m = str(method).lower()
            if m not in ("get", "post", "put", "patch", "delete", "head", "options"):
                continue
            if not isinstance(op, dict):
                continue
            oid = str(op.get("operationId") or f"{m}_{path}").strip()
            api_id = re.sub(r"[^a-zA-Z0-9_.-]+", ".", oid).strip(".") or f"{m}.{path}"
            path_params = {
                p["name"]: f"{{{{{p['name']}}}}}"
                for p in (op.get("parameters") or [])
                if isinstance(p, dict) and p.get("in") == "path" and p.get("name")
            }
            query = {
                p["name"]: f"{{{{{p['name']}}}}}"
                for p in (op.get("parameters") or [])
                if isinstance(p, dict) and p.get("in") == "query" and p.get("name")
            }
            # Prefer examples for required path/query when present
            for p in op.get("parameters") or []:
                if not isinstance(p, dict) or not p.get("name"):
                    continue
                ex = p.get("example")
                if ex is None and isinstance(p.get("schema"), dict):
                    ex = p["schema"].get("example") or p["schema"].get("default")
                if ex is None:
                    continue
                if p.get("in") == "path":
                    path_params[p["name"]] = str(ex)
                elif p.get("in") == "query":
                    query[p["name"]] = str(ex)
            headers = {"Accept": "application/json", "Authorization": "Bearer {{token}}"}
            body = None
            if m in ("post", "put", "patch"):
                rb = op.get("requestBody") if isinstance(op.get("requestBody"), dict) else {}
                content = rb.get("content") if isinstance(rb.get("content"), dict) else {}
                app = content.get("application/json") if isinstance(content.get("application/json"), dict) else {}
                if app.get("example") is not None:
                    body = app.get("example")
                elif isinstance(app.get("examples"), dict) and app["examples"]:
                    first = next(iter(app["examples"].values()))
                    if isinstance(first, dict) and "value" in first:
                        body = first["value"]
            req: dict[str, Any] = {
                "method": m.upper(),
                "path": path,
                "headers": headers,
                "query": query,
                "path_params": path_params,
            }
            if body is not None:
                req["body"] = body
            apis[api_id] = {
                "name": str(op.get("summary") or oid),
                "request": req,
                "meta": {"operationId": oid, "source": "am-specs-openapi"},
            }
    return {
        "service": sid,
        "label": "dig-feed-openapi",
        "apis": apis,
        "source": "am-specs-openapi",
        "env": dict(DEFAULT_ENV),
    }


def collect_placeholders(*blobs: Any) -> set[str]:
    found: set[str] = set()
    for b in blobs:
        if b is None:
            continue
        raw = b if isinstance(b, str) else json.dumps(b)
        found |= set(re.findall(r"\{\{(\w+)\}\}", raw))
    return found


def build_env(sid: str, payload_set: dict | None) -> dict[str, str]:
    env = dict(DEFAULT_ENV)
    working = SPECS / "postman" / "datasets" / sid / "working.json"
    blobs: list[Any] = [payload_set]
    if working.exists():
        blobs.append(working.read_text(encoding="utf-8"))
    for key in collect_placeholders(*blobs):
        env.setdefault(key, DEFAULT_ENV.get(key, f"{{{{{key}}}}}"))
    # Prefer live try-token when Contabo dig Contabo dig identity works
    code, tok = http_json("GET", f"{BASE}/api/platform/try-token?environment={ENV}", timeout=60)
    if code == 200 and isinstance(tok, dict) and tok.get("access_token"):
        env["token"] = str(tok["access_token"])
    return env


def seed_openapi(sid: str, entry: dict) -> dict:
    doc = load_openapi(sid)
    if not doc:
        return {"ok": False, "error": "no openapi snapshot"}
    envs = entry.get("environments") or {}
    body = {
        "document": doc,
        "target_url": envs.get(ENV) or "",
        "openapi_url": f"am-specs://services/{sid}/openapi",
    }
    code, out = http_json(
        "POST",
        f"{BASE}/api/catalog/{sid}/openapi/seed?environment={ENV}&from_payload_set=false",
        body,
        timeout=180,
    )
    if code in (200, 201) and (not isinstance(out, dict) or out.get("ok") is not False):
        return {"ok": True, "http": code, "out": _slim(out)}
    # fallback sync
    scode, sout = http_json(
        "POST",
        f"{BASE}/api/catalog/{sid}/openapi/sync?environment={ENV}",
        {},
        timeout=180,
    )
    return {
        "ok": scode in (200, 201),
        "http": code,
        "seed_out": _slim(out),
        "sync_http": scode,
        "sync_out": _slim(sout),
    }


# Suites → data-gen disk profiles (default→prod, full, premium).
FEED_PROFILES = ("default", "full", "premium")


def import_dataset(
    sid: str,
    payload_set: dict,
    env: dict[str, str],
    *,
    profiles: tuple[str, ...] = FEED_PROFILES,
) -> dict:
    """Import payload set once per suite so dg_*_{prod,full,premium}_* flows all exist."""
    by_profile: dict[str, Any] = {}
    last_ok: dict[str, Any] | None = None
    for i, profile in enumerate(profiles):
        # Prefer data-gen import (persists env + optional dg workflows)
        body = {
            "service": sid,
            "profile": profile,
            "environment": ENV,
            "payload_set": {
                **payload_set,
                "label": f"data-gen-{profile}",
            },
            "env": env,
            # Keep last profile active so UI lands on premium when all three import.
            "make_active": True,
            "sync_workflows": True,
            "bump_set": True,
        }
        code, out = http_json("POST", f"{BASE}/api/data-gen/import", body, timeout=300)
        if code in (200, 201) and isinstance(out, dict) and out.get("ok") is not False:
            by_profile[profile] = {"ok": True, "via": "data-gen/import", "http": code, "out": _slim(out)}
            last_ok = by_profile[profile]
            continue
        # Fallback payloads/import (workflows still sync when supported)
        code2, out2 = http_json(
            "POST",
            f"{BASE}/api/payloads/import",
            {
                "service": sid,
                "format": "am-specs-dataset",
                "payload_set": payload_set,
                "environment": env,
                "make_active": True,
                "bump_set": True,
                "sync_workflows": True,
                "label": f"dig-feed-{profile}",
                "profile": profile,
            },
            timeout=300,
        )
        ok = code2 in (200, 201) and (not isinstance(out2, dict) or out2.get("ok") is not False)
        by_profile[profile] = {
            "ok": ok,
            "via": "payloads/import",
            "http": code2,
            "out": _slim(out2),
            "data_gen_http": code,
            "data_gen_out": _slim(out),
        }
        if ok:
            last_ok = by_profile[profile]
        # Avoid hammering if first profile already fails hard
        if i == 0 and not ok:
            break
    any_ok = any(bool(v.get("ok")) for v in by_profile.values())
    return {
        "ok": any_ok,
        "via": "multi-profile",
        "profiles": by_profile,
        "out": (last_ok or {}).get("out"),
    }


def ensure_then_generate(sid: str, *, try_each: bool) -> dict:
    http_json(
        "POST",
        f"{BASE}/api/payload-sets/{sid}/ensure?label=working",
        {},
        timeout=60,
    )
    code, out = http_json(
        "POST",
        f"{BASE}/api/payloads/generate-all",
        {
            "service": sid,
            "environment": ENV,
            "try_each": try_each,
            "write_back": True,
            "allow_llm": False,
            "prefer_stored": True,
            "max_attempts": 1,
        },
        timeout=900,
    )
    return {"ok": code in (200, 201), "http": code, "out": _slim(out)}


def patch_env_on_active(sid: str, env: dict[str, str]) -> dict:
    """Re-import active set with env merged — never overwrite with empty apis."""
    code, meta = http_json("GET", f"{BASE}/api/payload-sets/{sid}", timeout=60)
    if code != 200 or not isinstance(meta, dict):
        return {"ok": False, "http": code, "out": _slim(meta)}
    active = meta.get("active_version")
    if active is None:
        return {"ok": False, "error": "no active_version"}
    scode, sdoc = http_json(
        "GET",
        f"{BASE}/api/payload-sets/{sid}/{active}",
        timeout=60,
    )
    if scode != 200 or not isinstance(sdoc, dict):
        return {"ok": False, "get_http": scode, "out": _slim(sdoc)}
    apis = sdoc.get("apis")
    if not isinstance(apis, dict):
        apis = (sdoc.get("set") or {}).get("apis") or {}
    if not isinstance(apis, dict) or not apis:
        return {"ok": False, "skipped": "active set has no apis; refuse empty env-only import"}
    merged_env = {}
    if isinstance(sdoc.get("env"), dict):
        merged_env.update({str(k): str(v) for k, v in sdoc["env"].items()})
    merged_env.update(env)
    ps = {
        "service": sid,
        "label": sdoc.get("label") or "dig-feed-env",
        "apis": apis,
        "env": merged_env,
        "source": "dig-feed-env-merge",
    }
    return import_dataset(sid, ps, merged_env)


def seed_credentials() -> dict:
    code, listing = http_json("GET", f"{BASE}/api/credentials", timeout=30)
    if code == 200 and isinstance(listing, dict):
        rows = listing.get("credentials") or []
        if any(str(r.get("id") or "") == f"spt-login-{ENV}" for r in rows):
            return {"ok": True, "already": True, "count": len(rows)}
    user = (os.environ.get("SPT_AUTH_USERNAME") or "").strip()
    password = os.environ.get("SPT_AUTH_PASSWORD") or ""
    # Optional local asrax file (never print)
    if not user or not password:
        cred_path = Path.home() / ".asrax" / "credentials.env"
        if cred_path.exists():
            for line in cred_path.read_text(encoding="utf-8", errors="replace").splitlines():
                if line.strip().startswith("#") or "=" not in line:
                    continue
                k, _, v = line.partition("=")
                k, v = k.strip(), v.strip().strip('"').strip("'")
                if k == "SPT_AUTH_USERNAME" and v:
                    user = v
                if k == "SPT_AUTH_PASSWORD" and v:
                    password = v
    if not user or not password:
        return {
            "ok": False,
            "error": "no SPT_AUTH_USERNAME/PASSWORD in env or ~/.asrax/credentials.env; Contabo dig Contabo dig Vault injector may be missing keys",
            "credentials_http": code,
        }
    identity = (
        os.environ.get("SPT_IDENTITY_URL")
        or "https://am-dev.asrax.in/identity"
    ).rstrip("/")
    body = {
        "id": f"spt-login-{ENV}",
        "name": f"SPT login ({ENV})",
        "kind": "identity_login",
        "env": ENV,
        "username": user,
        "password": password,
        "base_url": identity,
        "app_id": "asrax-identity",
    }
    pcode, pout = http_json("POST", f"{BASE}/api/credentials", body, timeout=60)
    return {"ok": pcode in (200, 201), "http": pcode, "out": _slim(pout, drop_secrets=True)}


def upsert_flows() -> dict:
    # Reuse authored flow docs from sibling module without changing its API const
    import importlib.util

    path = REVIEW / "_upsert_authored_flows.py"
    spec = importlib.util.spec_from_file_location("upsert_authored_flows", path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    # Point module API at dig Contabo dig Contabo dig before exec
    # pylint: disable=exec-used
    spec.loader.exec_module(mod)
    docs = list(mod.FLOWS) + [mod.xd_parser_portfolio(), mod.xd_market_portfolio()]
    docs = [d for d in docs if d["id"] != "FLOW_XD_MARKET_TO_PORTFOLIO"]
    report = []
    for doc in docs:
        # Ensure domain flows default to dig Contabo dig Contabo dig + spt-login-dev
        doc.setdefault("env_default", ENV)
        doc.setdefault("credential_id", f"spt-login-{ENV}")
        if isinstance(doc.get("variables"), dict):
            doc["variables"].setdefault("token", "{{token}}")
        code, out = http_json("POST", f"{BASE}/api/flows", doc, timeout=60)
        report.append({"id": doc["id"], "http": code, "ok": code in (200, 201)})
        print("flow", doc["id"], code)
    authored = REVIEW / "AUTHORED_FLOWS_REPORT.json"
    authored.write_text(json.dumps(report, indent=2), encoding="utf-8")
    return {"ok": all(r["ok"] for r in report), "count": len(report), "flows": report}


def verify_service(sid: str) -> dict:
    code, meta = http_json("GET", f"{BASE}/api/payload-sets/{sid}", timeout=60)
    apis_code, apis = http_json(
        "GET", f"{BASE}/api/catalog/{sid}/apis?environment={ENV}", timeout=60
    )
    api_list = []
    if isinstance(apis, dict):
        api_list = apis.get("apis") or []
    active = meta.get("active_version") if isinstance(meta, dict) else None
    sets = (meta.get("sets") or []) if isinstance(meta, dict) else []
    # find active set api_count
    api_count = 0
    sample_auth = None
    for s in sets:
        if active is not None and s.get("version") == active:
            api_count = int(s.get("api_count") or s.get("count") or 0)
            break
    if not api_count and sets:
        api_count = int(sets[0].get("api_count") or sets[0].get("count") or 0)
    # spot-check mapping for token
    if active is not None:
        scode, sdoc = http_json(
            "GET", f"{BASE}/api/payload-sets/{sid}/{active}", timeout=60
        )
        if scode == 200 and isinstance(sdoc, dict):
            env = sdoc.get("env") or (sdoc.get("set") or {}).get("env") or {}
            apis_map = sdoc.get("apis") or (sdoc.get("set") or {}).get("apis") or {}
            if isinstance(apis_map, dict) and apis_map:
                api_count = max(api_count, len(apis_map))
            raw = json.dumps(sdoc)
            sample_auth = {
                "has_token_env": bool(isinstance(env, dict) and env.get("token") is not None),
                "has_bearer_placeholder": "Bearer {{token}}" in raw or "{{token}}" in raw,
                "env_keys": sorted(list(env.keys()))[:20] if isinstance(env, dict) else [],
            }
    return {
        "payload_sets_http": code,
        "active_version": active,
        "set_count": len(sets) if isinstance(sets, list) else 0,
        "api_count": api_count,
        "openapi_api_count": len(api_list),
        "apis_http": apis_code,
        "auth_mapping": sample_auth,
    }


def _slim(obj: Any, *, drop_secrets: bool = False) -> Any:
    if not isinstance(obj, dict):
        return str(obj)[:400]
    skip = {"document", "payload_set", "apis", "collection"}
    if drop_secrets:
        skip |= {"password", "token", "access_token", "secret"}
    return {k: (v if k not in skip else f"<{type(v).__name__}>") for k, v in list(obj.items())[:40]}


def feed_one(entry: dict, *, skip_generate: bool, try_each: bool) -> dict:
    sid = entry["id"]
    print("====", sid)
    row: dict[str, Any] = {"id": sid}
    row["openapi"] = seed_openapi(sid, entry)
    print("  openapi", row["openapi"].get("ok"), row["openapi"].get("http"))
    doc = load_openapi(sid)
    ps = load_payload_set(sid)
    # Prefer am-specs dataset; else synthesize full OpenAPI mapping locally.
    if not ps and doc:
        ps = payload_set_from_openapi(sid, doc)
        row["payload_source"] = "synthesized-openapi"
    elif ps:
        row["payload_source"] = "am-specs-dataset"
        # Expand thin packs: merge missing ops from OpenAPI
        if doc:
            syn = payload_set_from_openapi(sid, doc)
            merged = dict(syn.get("apis") or {})
            merged.update(ps.get("apis") or {})
            ps = {**ps, "apis": merged, "label": ps.get("label") or "dig-feed-merged"}
            row["payload_source"] = "am-specs-dataset+openapi"
    env = build_env(sid, ps)
    # Attach env onto payload set document too
    if isinstance(ps, dict):
        ps = {**ps, "env": env}
    row["env_keys"] = sorted(env.keys())
    if ps and (ps.get("apis") or {}):
        row["import"] = import_dataset(sid, ps, env)
        prof = row["import"].get("profiles") or {}
        ok_profiles = [p for p, r in prof.items() if isinstance(r, dict) and r.get("ok")]
        print(
            "  import",
            row["import"].get("ok"),
            row["import"].get("via"),
            "profiles",
            ",".join(ok_profiles) or "-",
            "apis",
            len(ps.get("apis") or {}),
            row.get("payload_source"),
        )
    else:
        row["import"] = {"ok": False, "skipped": "no payload apis"}
        print("  import skipped (no payload apis)")
    if not skip_generate:
        # Optional live enrich; do not let failures wipe imported maps
        row["generate_all"] = ensure_then_generate(sid, try_each=try_each)
        print("  generate-all", row["generate_all"].get("ok"), row["generate_all"].get("http"))
        row["env_patch"] = patch_env_on_active(sid, env)
    row["verify"] = verify_service(sid)
    print(
        "  verify active=",
        row["verify"].get("active_version"),
        "api_count=",
        row["verify"].get("api_count"),
        "openapi=",
        row["verify"].get("openapi_api_count"),
    )
    return row


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--services", default="", help="comma ids; default=all catalog.yaml")
    ap.add_argument("--skip-generate-all", action="store_true")
    ap.add_argument(
        "--try-each",
        action="store_true",
        help="generate-all live Try (slow); default schema-only mapping",
    )
    ap.add_argument("--skip-flows", action="store_true")
    args = ap.parse_args()

    print("BASE", BASE)
    hcode, health = http_json("GET", f"{BASE}/health", timeout=30)
    print("health", hcode, _slim(health) if isinstance(health, dict) else health)
    if hcode != 200:
        print("abort: Contabo dig Contabo dig QA unhealthy")
        return 1

    report: dict[str, Any] = {"base": BASE, "environment": ENV, "services": []}
    report["credentials"] = seed_credentials()
    print("credentials", report["credentials"].get("ok"), report["credentials"].get("error") or "")

    want = {s.strip() for s in args.services.split(",") if s.strip()}
    entries = load_catalog_services()
    if want:
        entries = [e for e in entries if e["id"] in want]

    for entry in entries:
        report["services"].append(
            feed_one(
                entry,
                skip_generate=args.skip_generate_all,
                try_each=bool(args.try_each),
            )
        )

    if not args.skip_flows:
        report["flows"] = upsert_flows()
        fcode, flist = http_json("GET", f"{BASE}/api/flows", timeout=60)
        flows = (flist or {}).get("flows") if isinstance(flist, dict) else []
        report["flows_list"] = {
            "http": fcode,
            "count": len(flows) if isinstance(flows, list) else 0,
            "ids": [f.get("id") for f in (flows or [])][:40],
        }
        print("flows total", report["flows_list"]["count"])

    REPORT.write_text(json.dumps(report, indent=2, default=str), encoding="utf-8")
    print("wrote", REPORT)
    bad = [
        s["id"]
        for s in report["services"]
        if int((s.get("verify") or {}).get("api_count") or 0) <= 0
    ]
    if bad:
        print("WARN empty datasets:", ",".join(bad))
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
