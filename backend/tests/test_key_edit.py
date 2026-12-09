"""Editing an API key, and letting an admin see it again."""

from typing import Any

import httpx

from llm_manager.db.models import ApiKey, AuditLog, Role
from tests.conftest import Stack, StackFactory
from tests.test_admin import NEW_PASSWORD

SECRET = "a-long-random-secret-for-tests"


async def admin_with_key(stack: Stack, **body: object) -> tuple[httpx.AsyncClient, dict[str, Any]]:
    await stack.create_user()
    admin = await stack.login()
    created = await admin.post("/api/keys", json={"label": "ci", **body})
    assert created.status_code == 201
    return admin, created.json()


# ------------------------------------------------------------------ editing
async def test_a_key_can_be_edited_and_the_change_applies_at_once(make_stack: StackFactory) -> None:
    stack = await make_stack()
    admin, key = await admin_with_key(stack, allowed_models=["a"], rpm_limit=100)
    assert (await stack.chat(key["token"], "b")).status_code == 403

    changed = await admin.patch(
        f"/api/keys/{key['id']}", json={"label": "ci-2", "allowed_models": ["a", "b"]}
    )
    assert changed.status_code == 200
    assert (changed.json()["label"], changed.json()["allowed_models"]) == ("ci-2", ["a", "b"])
    assert changed.json()["rpm_limit"] == 100  # not sent: unchanged
    assert (await stack.chat(key["token"], "b")).status_code == 200  # no new token needed

    changed = await admin.patch(f"/api/keys/{key['id']}", json={"allowed_models": None})
    assert changed.json()["allowed_models"] is None  # null lifts the restriction
    assert (await stack.chat(key["token"], "c")).status_code == 200
    changed = await admin.patch(f"/api/keys/{key['id']}", json={"rpm_limit": None})
    assert changed.json()["rpm_limit"] is None
    assert (await admin.get("/api/keys")).json()["items"][0]["label"] == "ci-2"


async def test_a_removed_model_is_refused_at_the_next_request(make_stack: StackFactory) -> None:
    stack = await make_stack()
    admin, key = await admin_with_key(stack, allowed_models=["a", "b"])
    assert (await stack.chat(key["token"], "b")).status_code == 200
    await admin.patch(f"/api/keys/{key['id']}", json={"allowed_models": ["a"]})
    assert (await stack.chat(key["token"], "b")).status_code == 403
    assert (await stack.chat(key["token"], "a")).status_code == 200


async def test_a_limit_added_to_a_key_applies_to_the_next_requests(
    make_stack: StackFactory,
) -> None:
    stack = await make_stack()
    admin, key = await admin_with_key(stack)
    await admin.patch(f"/api/keys/{key['id']}", json={"rpm_limit": 1})
    codes = [(await stack.chat(key["token"], "a")).status_code for _ in range(2)]
    assert codes == [200, 429]


async def test_bad_edits_are_refused_and_change_nothing(make_stack: StackFactory) -> None:
    stack = await make_stack()
    admin, key = await admin_with_key(stack, allowed_models=["a"])
    url = f"/api/keys/{key['id']}"
    assert (await admin.patch(url, json={"allowed_models": ["nope"]})).status_code == 422
    assert (await admin.patch(url, json={"label": ""})).status_code == 422
    assert (await admin.patch(url, json={"label": None})).status_code == 422
    assert (await admin.patch(url, json={"rpm_limit": 0})).status_code == 422
    assert (await admin.patch(url, json={"token": "x"})).status_code == 422  # not editable
    assert (await ApiKey.get(label="ci")).allowed_models == ["a"]
    assert (await admin.patch(f"/api/keys/{key['id'][::-1]}", json={})).status_code in (404, 422)


async def test_a_revoked_key_cannot_be_edited(make_stack: StackFactory) -> None:
    stack = await make_stack()
    admin, key = await admin_with_key(stack)
    assert (await admin.delete(f"/api/keys/{key['id']}")).status_code == 204
    assert (await admin.patch(f"/api/keys/{key['id']}", json={"label": "x"})).status_code == 404


async def test_edits_are_audited_with_what_changed(make_stack: StackFactory) -> None:
    stack = await make_stack()
    admin, key = await admin_with_key(stack, rpm_limit=5)
    await admin.patch(f"/api/keys/{key['id']}", json={"rpm_limit": 9, "label": "ci"})
    (entry,) = [e async for e in AuditLog.filter(action="apikey.update")]
    assert entry.detail == "rpm 5 -> 9"  # an unchanged label is not a change
    await admin.patch(f"/api/keys/{key['id']}", json={"rpm_limit": 9})
    assert await AuditLog.filter(action="apikey.update").count() == 1


async def test_only_admins_can_see_or_edit_keys(make_stack: StackFactory) -> None:
    stack = await make_stack(key_encryption_secret=SECRET)
    _, key = await admin_with_key(stack)
    await stack.create_user("viewer1", Role.VIEWER, NEW_PASSWORD)
    viewer = await stack.login("viewer1", NEW_PASSWORD)
    url = f"/api/keys/{key['id']}"
    assert (await viewer.get("/api/keys")).status_code == 403
    assert (await viewer.patch(url, json={"label": "x"})).status_code == 403
    assert (await viewer.post(f"{url}/reveal")).status_code == 403
    assert (await stack.anonymous().post(f"{url}/reveal")).status_code in (401, 403)


# ------------------------------------------------------------------ seeing the key again
async def test_an_admin_can_see_the_key_again_when_a_secret_is_set(
    make_stack: StackFactory,
) -> None:
    stack = await make_stack(key_encryption_secret=SECRET)
    admin, key = await admin_with_key(stack)
    assert key["can_reveal"] is True
    stored = await ApiKey.get(label="ci")
    assert stored.sealed_token
    assert key["token"] not in stored.sealed_token  # encrypted, not plain

    shown = await admin.post(f"/api/keys/{key['id']}/reveal")
    assert shown.status_code == 200
    assert shown.json() == {"token": key["token"]}
    assert shown.headers["cache-control"] == "no-store"
    listed = (await admin.get("/api/keys")).json()["items"][0]
    assert listed["can_reveal"] is True
    assert "token" not in listed  # never in the list
    (entry,) = [e async for e in AuditLog.filter(action="apikey.reveal")]
    assert entry.target == "ci"
    assert key["token"] not in str(entry.detail)  # who looked, not what


async def test_without_a_secret_keys_are_shown_once_and_not_kept(make_stack: StackFactory) -> None:
    stack = await make_stack()
    admin, key = await admin_with_key(stack)
    assert key["can_reveal"] is False
    assert (await ApiKey.get(label="ci")).sealed_token is None
    refused = await admin.post(f"/api/keys/{key['id']}/reveal")
    assert refused.status_code == 422
    assert "KEY_ENCRYPTION_SECRET" in refused.text


async def test_a_key_made_before_keys_were_kept_cannot_be_shown(make_stack: StackFactory) -> None:
    stack = await make_stack()
    admin, key = await admin_with_key(stack)
    stack.container.api_keys._vault = type(stack.container.api_keys._vault)(SECRET)
    refused = await admin.post(f"/api/keys/{key['id']}/reveal")
    assert refused.status_code == 422
    assert "made before" in refused.text


async def test_a_changed_secret_makes_stored_keys_unreadable(make_stack: StackFactory) -> None:
    stack = await make_stack(key_encryption_secret=SECRET)
    admin, key = await admin_with_key(stack)
    stack.container.api_keys._vault = type(stack.container.api_keys._vault)("another-secret-value")
    refused = await admin.post(f"/api/keys/{key['id']}/reveal")
    assert refused.status_code == 422
    assert "current KEY_ENCRYPTION_SECRET" in refused.text
    assert (await stack.chat(key["token"], "a")).status_code == 200  # the key itself still works


async def test_revoking_a_key_drops_its_stored_token(make_stack: StackFactory) -> None:
    stack = await make_stack(key_encryption_secret=SECRET)
    admin, key = await admin_with_key(stack)
    assert (await admin.delete(f"/api/keys/{key['id']}")).status_code == 204
    assert (await ApiKey.get(label="ci")).sealed_token is None
    assert (await admin.post(f"/api/keys/{key['id']}/reveal")).status_code == 404
