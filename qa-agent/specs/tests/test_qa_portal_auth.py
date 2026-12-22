import asyncio
import base64
import json
import time

import pytest
from fastapi import HTTPException
from starlette.requests import Request

from specs.main import qa_portal_auth_callback, qa_portal_central_session


def _request(path: str, body: dict) -> Request:
    raw = json.dumps(body).encode()

    async def receive():
        return {"type": "http.request", "body": raw, "more_body": False}

    return Request(
        {
            "type": "http",
            "method": "POST",
            "path": path,
            "headers": [],
            "query_string": b"",
            "scheme": "https",
            "server": ("localhost", 443),
            "client": ("127.0.0.1", 1),
        },
        receive,
    )


def _unsigned_jwt(payload: dict) -> str:
    header = base64.urlsafe_b64encode(b'{"alg":"none"}').decode().rstrip("=")
    body = base64.urlsafe_b64encode(json.dumps(payload).encode()).decode().rstrip("=")
    return f"{header}.{body}.sig"


def test_callback_rejects_mock_code_and_caller_claims_without_pkce():
    request = _request(
        "/api/v1/auth/callback",
        {
            "code": "mock_admin",
            "email": "attacker@example.com",
            "roles": ["access-qa-portal"],
        },
    )

    with pytest.raises(HTTPException) as exc:
        asyncio.run(qa_portal_auth_callback(request))

    assert exc.value.status_code == 400
    assert exc.value.detail == "Invalid PKCE verifier"


def test_central_session_accepts_am_dev_token_with_qa_role():
    token = _unsigned_jwt(
        {
            "iss": "https://auth.asrax.in/realms/am-dev-realm",
            "exp": int(time.time()) + 600,
            "email": "operator@asrax.in",
            "preferred_username": "operator",
            "realm_access": {"roles": ["qa_operator"]},
        }
    )
    result = asyncio.run(
        qa_portal_central_session(
            _request(
                "/api/v1/auth/central-session",
                {"access_token": token, "state": "/ui-flows"},
            )
        )
    )
    assert result["access_token"] == token
    assert result["state"] == "/ui-flows"
    assert "qa_operator" in result["user"]["roles"]


def test_central_session_rejects_untrusted_issuer():
    token = _unsigned_jwt(
        {
            "iss": "https://evil.example/realms/x",
            "exp": int(time.time()) + 600,
            "email": "operator@asrax.in",
            "realm_access": {"roles": ["qa_operator"]},
        }
    )
    with pytest.raises(HTTPException) as exc:
        asyncio.run(
            qa_portal_central_session(
                _request("/api/v1/auth/central-session", {"access_token": token})
            )
        )
    assert exc.value.status_code == 401
    assert "Untrusted" in str(exc.value.detail)


def test_central_handoff_mint_and_redeem(monkeypatch):
    from specs.main import qa_portal_central_handoff_mint

    monkeypatch.setattr(
        "specs.main._validated_dev_identity",
        lambda _: {"sub": "am-user", "email": "operator@asrax.in"},
    )

    token = _unsigned_jwt(
        {
            "iss": "https://auth.asrax.in/realms/am-dev-realm",
            "exp": int(time.time()) + 600,
            "email": "operator@asrax.in",
            "preferred_username": "operator",
            "realm_access": {"roles": ["access-qa-portal"]},
        }
    )
    minted = asyncio.run(
        qa_portal_central_handoff_mint(
            _request(
                "/api/v1/auth/central-handoff-mint",
                {"access_token": token},
            )
        )
    )
    assert minted["handoff"]
    redeemed = asyncio.run(
        qa_portal_central_session(
            _request(
                "/api/v1/auth/central-session",
                {"handoff": minted["handoff"], "state": "/ui-flows"},
            )
        )
    )
    assert redeemed["access_token"] == token
    assert "access-qa-portal" in redeemed["user"]["roles"]
    with pytest.raises(HTTPException) as exc:
        asyncio.run(
            qa_portal_central_session(
                _request(
                    "/api/v1/auth/central-session",
                    {"handoff": minted["handoff"]},
                )
            )
        )
    assert exc.value.status_code == 401


def test_linked_session_matches_brokered_user_and_consumes_handoff(monkeypatch):
    from specs.main import _CENTRAL_HANDOFFS, qa_portal_linked_session

    qa_token = _unsigned_jwt({
        "iss": "https://auth.asrax.in/realms/am-qa-agents-dev",
        "sub": "qa-user",
        "exp": int(time.time()) + 600,
        "realm_access": {"roles": ["access-qa-portal"]},
    })
    monkeypatch.setattr(
        "specs.main._verify_central_token_with_keycloak",
        lambda *_: {"sub": "qa-user", "email": "operator@asrax.in", "email_verified": True},
    )
    monkeypatch.setattr(
        "specs.main._validated_dev_identity",
        lambda _: {"sub": "am-user", "email": "operator@asrax.in", "email_verified": True},
    )
    _CENTRAL_HANDOFFS["one-use"] = ("am-token", time.time() + 60)
    result = asyncio.run(qa_portal_linked_session(_request(
        "/api/v1/auth/linked-session",
        {"qa_access_token": qa_token, "handoff": "one-use"},
    )))
    assert result["access_token"] == qa_token
    assert result["user"]["email"] == "operator@asrax.in"
    assert "one-use" not in _CENTRAL_HANDOFFS


def test_linked_session_rejects_different_am_account(monkeypatch):
    from specs.main import qa_portal_linked_session

    qa_token = _unsigned_jwt({
        "iss": "https://auth.asrax.in/realms/am-qa-agents-dev",
        "sub": "qa-user",
        "exp": int(time.time()) + 600,
        "realm_access": {"roles": ["access-qa-portal"]},
    })
    monkeypatch.setattr(
        "specs.main._verify_central_token_with_keycloak",
        lambda *_: {"sub": "qa-user", "email": "first@asrax.in", "email_verified": True},
    )
    monkeypatch.setattr(
        "specs.main._validated_dev_identity",
        lambda _: {"sub": "am-user", "email": "other@asrax.in", "email_verified": True},
    )
    with pytest.raises(HTTPException) as exc:
        asyncio.run(qa_portal_linked_session(_request(
            "/api/v1/auth/linked-session",
            {"qa_access_token": qa_token, "access_token": "am-token"},
        )))
    assert exc.value.status_code == 403


def test_provisioned_session_uses_qa_realm_roles(monkeypatch):
    from specs.security.qa_realm_provisioner import QARealmUser

    token = _unsigned_jwt({
        "iss": "https://auth.asrax.in/realms/am-dev-realm",
        "sub": "am-user",
        "exp": int(time.time()) + 600,
        "realm_access": {"roles": ["untrusted-am-role"]},
    })
    monkeypatch.setenv("QA_PORTAL_PROVISIONING_ENABLED", "true")
    monkeypatch.setattr("specs.main._validated_dev_identity", lambda _: {
        "sub": "am-user", "email": "operator@asrax.in", "email_verified": True,
    })

    async def provision(identity):
        assert identity["sub"] == "am-user"
        return QARealmUser("qa-user", "operator@asrax.in", ["access-qa-portal"])

    monkeypatch.setattr(
        "specs.security.qa_realm_provisioner.ensure_qa_realm_user", provision
    )
    result = asyncio.run(qa_portal_central_session(_request(
        "/api/v1/auth/central-session", {"access_token": token}
    )))
    assert result["user"]["roles"] == ["access-qa-portal"]
    assert result["user"]["email"] == "operator@asrax.in"


def test_provisioned_session_fails_closed_on_conflicting_identity(monkeypatch):
    from specs.security.qa_realm_provisioner import QARealmIdentityConflict

    token = _unsigned_jwt({"exp": int(time.time()) + 600})
    monkeypatch.setenv("QA_PORTAL_PROVISIONING_ENABLED", "true")
    monkeypatch.setattr("specs.main._validated_dev_identity", lambda _: {
        "sub": "am-user", "email": "operator@asrax.in", "email_verified": True,
    })

    async def provision(_):
        raise QARealmIdentityConflict("Identity link conflict")

    monkeypatch.setattr(
        "specs.security.qa_realm_provisioner.ensure_qa_realm_user", provision
    )
    with pytest.raises(HTTPException) as exc:
        asyncio.run(qa_portal_central_session(_request(
            "/api/v1/auth/central-session", {"access_token": token}
        )))
    assert exc.value.status_code == 409


def test_central_session_exchanges_identity_handoff_when_not_in_memory(monkeypatch):
    token = _unsigned_jwt(
        {
            "iss": "https://auth.asrax.in/realms/am-dev-realm",
            "exp": int(time.time()) + 600,
            "email": "operator@asrax.in",
            "preferred_username": "operator",
            "realm_access": {"roles": ["qa_operator"]},
        }
    )

    async def fake_exchange(code: str) -> str:
        assert code == "identity-minted-code"
        return token

    monkeypatch.setattr("specs.main._exchange_identity_handoff", fake_exchange)
    monkeypatch.setenv("QA_PORTAL_PROVISIONING_ENABLED", "false")
    result = asyncio.run(
        qa_portal_central_session(
            _request(
                "/api/v1/auth/central-session",
                {"handoff": "identity-minted-code", "state": "/ui-flows"},
            )
        )
    )
    assert result["access_token"] == token
    assert result["user"]["email"] == "operator@asrax.in"
