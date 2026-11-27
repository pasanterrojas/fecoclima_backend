"""Credential maintenance is admin-only and never returns stored secrets."""

import json
import os
from types import SimpleNamespace
from uuid import UUID

import pytest
from sqlalchemy import select
from test_plot_integration import setup as setup

from app.core.crypto import decrypt_secret, encrypt_secret
from app.db.models import AuditLog, IntegrationConfig, Role
from app.services import satellite


@pytest.mark.skipif(not os.environ.get("FECOCLIMA_TEST_DB_URL"), reason="Requires disposable database")
async def test_admin_can_rotate_encrypted_keys_without_exposing_or_overwriting_config(setup, monkeypatch):  # noqa: F811
    from app.api.endpoints.integrations import router
    from app.core.config import settings

    db, user, _, _, client = setup
    client._transport.app.include_router(router)
    monkeypatch.setattr(settings, "copernicus_client_id", None)
    monkeypatch.setattr(settings, "copernicus_client_secret", None)
    monkeypatch.setattr(settings, "satellite_processing_backend", "OPEN_DATA")
    route = "/integrations/copernicus/settings"
    assert (await client.get(route)).status_code == 403
    role = await db.get(Role, user.role_id)
    role.code = "administrador"
    await db.commit()
    payload = {"client_id": "fixture-client", "client_secret": "fixture-secret-first"}
    denied = await client.put(route, json=payload, headers={"X-CSRF-Token": "wrong"})
    assert denied.status_code == 403
    saved = await client.put(route, json=payload)
    assert saved.status_code == 200, saved.text
    assert saved.json()["processing_backend"] == "OPEN_DATA"
    assert saved.json()["has_secret"] is True
    assert "fixture-secret" not in saved.text
    row = await db.get(IntegrationConfig, UUID(saved.json()["integration_id"]))
    assert decrypt_secret(row.encrypted_secret) == payload["client_secret"]
    assert payload["client_secret"].encode() not in row.encrypted_secret
    row.non_sensitive_config = {**row.non_sensitive_config, "refresh_hours": 48, "other_option": "preserve"}
    # Compatibility with older deployments storing the ID in an encrypted JSON object.
    row.encrypted_secret = encrypt_secret(
        json.dumps({"client_id": "embedded-old-id", "client_secret": "legacy-secret"})
    )
    await db.commit()
    rotated = await client.put(route, json={"client_id": "updated-client", "client_secret": "   "})
    assert rotated.status_code == 200, rotated.text
    await db.refresh(row)
    assert satellite._oauth_credentials(row) == ("updated-client", "legacy-secret")
    assert row.non_sensitive_config["refresh_hours"] == 48
    assert row.non_sensitive_config["other_option"] == "preserve"
    second = await client.put(
        route, json={"client_id": "updated-client", "client_secret": "fixture-secret-new"}
    )
    assert second.status_code == 200
    await db.refresh(row)
    assert satellite._oauth_credentials(row) == ("updated-client", "fixture-secret-new")
    fetched = await client.get(route)
    assert fetched.json()["credential_source"] == "database"
    assert "fixture-secret" not in fetched.text
    audits = (
        await db.scalars(select(AuditLog).where(AuditLog.action == "COPERNICUS_CREDENTIALS_UPDATE"))
    ).all()
    assert audits
    assert all("fixture-secret" not in str(audit.after_data) for audit in audits)


async def test_rotating_secret_does_not_reuse_previous_token(monkeypatch):
    calls = []

    class Client:
        def __init__(self, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            pass

        async def post(self, url, data):
            calls.append(data["client_secret"])
            return SimpleNamespace(
                status_code=200, json=lambda: {"access_token": f"token-{len(calls)}", "expires_in": 3600}
            )

    monkeypatch.setattr(satellite.httpx, "AsyncClient", Client)
    monkeypatch.setattr(satellite, "_token_cache", {})
    monkeypatch.setattr(satellite, "_oauth_credentials", lambda row: ("same-id", row.secret))
    row = SimpleNamespace(secret="old-secret", non_sensitive_config={})
    assert await satellite._access_token(row) == "token-1"
    assert await satellite._access_token(row) == "token-1"
    row.secret = "new-secret"
    assert await satellite._access_token(row) == "token-2"
    assert await satellite._access_token(row) == "token-2"
    assert calls == ["old-secret", "new-secret"]
