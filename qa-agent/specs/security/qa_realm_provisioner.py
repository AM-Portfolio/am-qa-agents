"""Provision a verified AM Dev identity in the QA Keycloak realm.

The dedicated client credential must be granted only the QA realm user
permissions needed here. Never accept a realm or identity-provider alias from
the caller, and never merge accounts solely because their emails match.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import datetime, timezone

import httpx


@dataclass(frozen=True)
class QARealmUser:
    user_id: str
    email: str
    roles: list[str]


class QARealmProvisioningError(Exception):
    pass


class QARealmIdentityConflict(QARealmProvisioningError):
    pass


async def ensure_qa_realm_user(identity: dict) -> QARealmUser:
    """Create/link the QA user for a Keycloak-verified AM Dev subject."""
    subject = str(identity.get("sub") or "").strip()
    email = str(identity.get("email") or "").strip().casefold()
    if not subject or not email or identity.get("email_verified") is not True:
        raise QARealmProvisioningError("AM Dev account needs a verified email")

    client_id = os.environ.get("QA_PROVISIONER_CLIENT_ID", "").strip()
    client_secret = os.environ.get("QA_PROVISIONER_CLIENT_SECRET", "").strip()
    if not client_id or not client_secret:
        raise QARealmProvisioningError("QA realm provisioner is not configured")

    base = os.environ.get("KEYCLOAK_URL", "https://auth.asrax.in").rstrip("/")
    realm = os.environ.get("KEYCLOAK_REALM", "am-qa-agents-dev").strip()
    environment = os.environ.get("QA_AGENT_ENV", "dev").strip().lower() or "dev"
    alias = os.environ.get("KEYCLOAK_IDP_ALIAS", f"am-{environment}").strip()
    users_url = f"{base}/admin/realms/{realm}/users"
    async with httpx.AsyncClient(
        timeout=15,
        headers={"User-Agent": "Mozilla/5.0 (compatible; am-qa-portal/1.0; +https://asrax.in)"},
    ) as http:
        token_response = await http.post(
            f"{base}/realms/{realm}/protocol/openid-connect/token",
            data={
                "grant_type": "client_credentials",
                "client_id": client_id,
                "client_secret": client_secret,
            },
        )
        if token_response.status_code != 200:
            raise QARealmProvisioningError("QA realm provisioner authentication failed")
        admin_token = token_response.json().get("access_token")
        if not admin_token:
            raise QARealmProvisioningError("QA realm provisioner token missing")
        headers = {"Authorization": f"Bearer {admin_token}"}

        async def lookup() -> list[dict]:
            response = await http.get(
                users_url,
                params={"email": email, "exact": "true", "max": 2},
                headers=headers,
            )
            if response.status_code != 200:
                raise QARealmProvisioningError("Cannot look up QA realm user")
            matched = [
                user for user in response.json()
                if str(user.get("email") or "").casefold() == email
            ]
            if matched:
                return matched

            by_email_username = await http.get(
                users_url,
                params={"username": email, "exact": "true", "max": 2},
                headers=headers,
            )
            if by_email_username.status_code != 200:
                raise QARealmProvisioningError("Cannot look up QA realm user")
            matched = [
                user for user in by_email_username.json()
                if str(user.get("username") or "").casefold() == email
                and str(user.get("email") or "").casefold() in ("", email)
            ]
            if matched:
                return matched

            by_username = await http.get(
                users_url,
                params={"username": f"amdev_{subject}", "exact": "true", "max": 2},
                headers=headers,
            )
            if by_username.status_code != 200:
                raise QARealmProvisioningError("Cannot look up QA realm user")
            return [
                user for user in by_username.json()
                if str(user.get("username") or "").casefold() == f"amdev_{subject}".casefold()
                and str(user.get("email") or "").casefold() in ("", email)
            ]

        users = await lookup()
        created_here = False
        if not users:
            create = await http.post(
                users_url,
                json={
                    "username": f"amdev_{subject}",
                    "email": email,
                    "emailVerified": True,
                    "enabled": True,
                    "firstName": str(identity.get("given_name") or ""),
                    "lastName": str(identity.get("family_name") or ""),
                },
                headers=headers,
            )
            if create.status_code not in (201, 204, 409):
                raise QARealmProvisioningError("Cannot create QA realm user")
            created_here = create.status_code in (201, 204)
            users = await lookup()
        if not users:
            raise QARealmProvisioningError("QA realm user was not found after creation")
        if len(users) != 1:
            raise QARealmIdentityConflict("QA realm email is ambiguous")

        user = users[0]
        user_id = str(user.get("id") or "")
        if not user_id or not user.get("enabled", True):
            raise QARealmIdentityConflict("QA realm user is unavailable")

        link_url = f"{users_url}/{user_id}/federated-identity/{alias}"
        links_response = await http.get(
            f"{users_url}/{user_id}/federated-identity", headers=headers
        )
        if links_response.status_code != 200:
            raise QARealmProvisioningError("Cannot inspect QA realm identity link")
        links = [
            link for link in links_response.json()
            if link.get("identityProvider") == alias
        ]
        if links and str(links[0].get("userId")) != subject:
            raise QARealmIdentityConflict(
                "QA account is linked to another AM Dev identity; administrator review required"
            )
        if not links and not created_here:
            raise QARealmIdentityConflict(
                "Existing QA account has no AM Dev identity link; administrator review required"
            )
        if not links:
            linked = await http.post(
                link_url,
                json={
                    "identityProvider": alias,
                    "userId": subject,
                    "userName": str(identity.get("preferred_username") or email),
                },
                headers=headers,
            )
            if linked.status_code not in (201, 204, 409):
                raise QARealmProvisioningError("Cannot link QA realm identity")
            verify = await http.get(
                f"{users_url}/{user_id}/federated-identity", headers=headers
            )
            if verify.status_code != 200 or not any(
                link.get("identityProvider") == alias
                and str(link.get("userId")) == subject
                for link in verify.json()
            ):
                raise QARealmProvisioningError("QA realm identity link was not confirmed")

        role_response = await http.get(
            f"{users_url}/{user_id}/role-mappings/realm/composite", headers=headers
        )
        if role_response.status_code != 200:
            raise QARealmProvisioningError("Cannot verify QA realm roles")
        roles = [str(role.get("name")) for role in role_response.json()]
        if "access-qa-portal" not in roles:
            role_detail = await http.get(
                f"{base}/admin/realms/{realm}/roles/access-qa-portal", headers=headers
            )
            if role_detail.status_code != 200:
                raise QARealmProvisioningError("QA portal role is not configured")
            assigned = await http.post(
                f"{users_url}/{user_id}/role-mappings/realm",
                json=[role_detail.json()],
                headers=headers,
            )
            if assigned.status_code != 204:
                raise QARealmProvisioningError("Cannot assign QA portal role")
            role_response = await http.get(
                f"{users_url}/{user_id}/role-mappings/realm/composite", headers=headers
            )
            if role_response.status_code != 200:
                raise QARealmProvisioningError("Cannot confirm QA portal role")
            roles = [str(role.get("name")) for role in role_response.json()]
            if "access-qa-portal" not in roles:
                raise QARealmProvisioningError("QA portal role assignment was not confirmed")

        profile_response = await http.get(f"{users_url}/{user_id}", headers=headers)
        if profile_response.status_code != 200:
            raise QARealmProvisioningError("Cannot read QA realm access record")
        profile_data = dict(profile_response.json())
        attributes = dict(profile_data.get("attributes") or {})
        accessed_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
        attributes.setdefault("qaPortalFirstAccessAt", [accessed_at])
        attributes["qaPortalLastAccessAt"] = [accessed_at]
        # Preserve top-level user fields (PUT /users/{id} replaces the full representation in Keycloak).
        put_payload = {
            **profile_data,
            "email": profile_data.get("email") or email,
            "emailVerified": True,
            "enabled": profile_data.get("enabled", True),
            "attributes": attributes,
        }
        updated = await http.put(
            f"{users_url}/{user_id}", json=put_payload, headers=headers
        )
        if updated.status_code != 204:
            raise QARealmProvisioningError("Cannot record QA portal access")
        confirmed = await http.get(f"{users_url}/{user_id}", headers=headers)
        if confirmed.status_code != 200 or (
            confirmed.json().get("attributes") or {}
        ).get("qaPortalLastAccessAt") != [accessed_at]:
            raise QARealmProvisioningError("QA portal access record was not confirmed")
        return QARealmUser(user_id=user_id, email=email, roles=roles)
