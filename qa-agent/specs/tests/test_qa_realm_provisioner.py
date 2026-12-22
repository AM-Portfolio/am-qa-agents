import asyncio
import json

import httpx
import pytest

from specs.security.qa_realm_provisioner import (
    QARealmIdentityConflict,
    QARealmProvisioningError,
    ensure_qa_realm_user,
)


IDENTITY = {
    "sub": "am-subject", "email": "operator@asrax.in",
    "email_verified": True, "preferred_username": "operator",
}


def _client(monkeypatch, handler):
    real_client = httpx.AsyncClient
    monkeypatch.setattr(
        "specs.security.qa_realm_provisioner.httpx.AsyncClient",
        lambda **kwargs: real_client(transport=httpx.MockTransport(handler)),
    )
    monkeypatch.setenv("QA_PROVISIONER_CLIENT_ID", "qa-provisioner")
    monkeypatch.setenv("QA_PROVISIONER_CLIENT_SECRET", "test-secret")


def test_new_am_user_is_created_linked_and_has_qa_role(monkeypatch):
    calls = []
    created = False
    linked = False
    attributes = {}

    def handler(request):
        nonlocal created, linked
        calls.append((request.method, request.url.path))
        path = request.url.path
        if path.endswith("/protocol/openid-connect/token"):
            return httpx.Response(200, json={"access_token": "admin-token"})
        if path.endswith("/users") and request.method == "GET":
            return httpx.Response(200, json=[{
                "id": "qa-id", "email": IDENTITY["email"],
                "username": "amdev_am-subject", "enabled": True,
            }] if created else [])
        if path.endswith("/users") and request.method == "POST":
            created = True
            return httpx.Response(201)
        if path.endswith("/federated-identity"):
            return httpx.Response(200, json=[{
                "identityProvider": "am-dev", "userId": "am-subject",
            }] if linked else [])
        if path.endswith("/federated-identity/am-dev"):
            linked = True
            return httpx.Response(204)
        if path.endswith("/role-mappings/realm/composite"):
            return httpx.Response(200, json=[{"name": "access-qa-portal"}])
        if path.endswith("/users/qa-id") and request.method == "GET":
            return httpx.Response(200, json={"attributes": attributes})
        if path.endswith("/users/qa-id") and request.method == "PUT":
            attributes.update(json.loads(request.content)["attributes"])
            return httpx.Response(204)
        raise AssertionError(path)

    _client(monkeypatch, handler)
    user = asyncio.run(ensure_qa_realm_user(IDENTITY))
    assert user.user_id == "qa-id"
    assert "access-qa-portal" in user.roles
    assert created and linked
    assert attributes["qaPortalFirstAccessAt"] == attributes["qaPortalLastAccessAt"]
    assert all("am-qa-agents-dev" in path for _, path in calls)


def test_existing_unlinked_email_is_not_silently_claimed(monkeypatch):
    def handler(request):
        path = request.url.path
        if path.endswith("/protocol/openid-connect/token"):
            return httpx.Response(200, json={"access_token": "admin-token"})
        if path.endswith("/users"):
            return httpx.Response(200, json=[{
                "id": "old-qa-id", "email": IDENTITY["email"],
                "username": "old-user", "enabled": True,
            }])
        if path.endswith("/federated-identity"):
            return httpx.Response(200, json=[])
        raise AssertionError(path)

    _client(monkeypatch, handler)
    with pytest.raises(QARealmIdentityConflict):
        asyncio.run(ensure_qa_realm_user(IDENTITY))


def test_stale_identity_link_is_rejected(monkeypatch):
    def handler(request):
        path = request.url.path
        if path.endswith("/protocol/openid-connect/token"):
            return httpx.Response(200, json={"access_token": "admin-token"})
        if path.endswith("/users"):
            return httpx.Response(200, json=[{
                "id": "qa-id", "email": IDENTITY["email"],
                "username": "amdev_am-subject", "enabled": True,
            }])
        if path.endswith("/federated-identity"):
            return httpx.Response(200, json=[{
                "identityProvider": "am-dev", "userId": "other-subject",
            }])
        raise AssertionError(path)

    _client(monkeypatch, handler)
    with pytest.raises(QARealmIdentityConflict):
        asyncio.run(ensure_qa_realm_user(IDENTITY))


def test_unverified_email_is_rejected_before_keycloak_call(monkeypatch):
    with pytest.raises(QARealmProvisioningError):
        asyncio.run(ensure_qa_realm_user({**IDENTITY, "email_verified": False}))


def test_missing_qa_role_is_assigned_and_verified(monkeypatch):
    assigned = False
    attributes = {}

    def handler(request):
        nonlocal assigned
        path = request.url.path
        if path.endswith("/protocol/openid-connect/token"):
            return httpx.Response(200, json={"access_token": "admin-token"})
        if path.endswith("/users"):
            return httpx.Response(200, json=[{
                "id": "qa-id", "email": IDENTITY["email"],
                "username": "amdev_am-subject", "enabled": True,
            }])
        if path.endswith("/federated-identity"):
            return httpx.Response(200, json=[{
                "identityProvider": "am-dev", "userId": "am-subject",
            }])
        if path.endswith("/roles/access-qa-portal"):
            return httpx.Response(200, json={
                "id": "role-id", "name": "access-qa-portal",
            })
        if path.endswith("/role-mappings/realm/composite"):
            return httpx.Response(200, json=[{
                "name": "access-qa-portal",
            }] if assigned else [])
        if path.endswith("/role-mappings/realm") and request.method == "POST":
            assigned = True
            return httpx.Response(204)
        if path.endswith("/users/qa-id") and request.method == "GET":
            return httpx.Response(200, json={"attributes": attributes})
        if path.endswith("/users/qa-id") and request.method == "PUT":
            attributes.update(json.loads(request.content)["attributes"])
            return httpx.Response(204)
        raise AssertionError(path)

    _client(monkeypatch, handler)
    user = asyncio.run(ensure_qa_realm_user(IDENTITY))
    assert assigned
    assert user.roles == ["access-qa-portal"]


def test_existing_user_found_by_email_username_with_empty_email_preserves_profile(monkeypatch):
    put_body = {}
    attributes = {}

    def handler(request):
        path = request.url.path
        if path.endswith("/protocol/openid-connect/token"):
            return httpx.Response(200, json={"access_token": "admin-token"})
        if path.endswith("/users") and request.method == "GET":
            if request.url.params.get("email"):
                return httpx.Response(200, json=[])
            if request.url.params.get("username") == IDENTITY["email"]:
                return httpx.Response(200, json=[{
                    "id": "qa-id", "username": IDENTITY["email"],
                    "email": "", "enabled": True,
                }])
            return httpx.Response(200, json=[])
        if path.endswith("/federated-identity"):
            return httpx.Response(200, json=[{
                "identityProvider": "am-dev", "userId": IDENTITY["sub"],
            }])
        if path.endswith("/role-mappings/realm/composite"):
            return httpx.Response(200, json=[{"name": "access-qa-portal"}])
        if path.endswith("/users/qa-id") and request.method == "GET":
            return httpx.Response(200, json={
                "id": "qa-id", "username": IDENTITY["email"],
                "firstName": "Md", "lastName": "Sahimuzzaman",
                "enabled": True, "attributes": attributes,
            })
        if path.endswith("/users/qa-id") and request.method == "PUT":
            put_body.update(json.loads(request.content))
            attributes.update(put_body["attributes"])
            return httpx.Response(204)
        raise AssertionError(path)

    _client(monkeypatch, handler)
    user = asyncio.run(ensure_qa_realm_user(IDENTITY))
    assert user.user_id == "qa-id"
    assert put_body["email"] == IDENTITY["email"]
    assert put_body["emailVerified"] is True
    assert put_body["firstName"] == "Md"
    assert put_body["lastName"] == "Sahimuzzaman"


def test_create_conflict_with_empty_lookup_raises_provisioning_error(monkeypatch):
    def handler(request):
        path = request.url.path
        if path.endswith("/protocol/openid-connect/token"):
            return httpx.Response(200, json={"access_token": "admin-token"})
        if path.endswith("/users") and request.method == "GET":
            return httpx.Response(200, json=[])
        if path.endswith("/users") and request.method == "POST":
            return httpx.Response(409)
        raise AssertionError(path)

    _client(monkeypatch, handler)
    with pytest.raises(QARealmProvisioningError, match="not found after creation"):
        asyncio.run(ensure_qa_realm_user(IDENTITY))
