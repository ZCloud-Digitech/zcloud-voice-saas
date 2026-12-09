"""zc_live_ key generation, welcome e-mail delivery and subscription validation."""

import hashlib
from datetime import UTC, datetime, timedelta

import pytest

from api.billing import emails, zcloud_key
from api.db import db_client
from api.hq import mailer
from api.utils.api_key import generate_zcloud_key, is_zcloud_key

pytestmark = pytest.mark.asyncio


def test_generate_key_shape_and_hash():
    raw, key_hash, prefix = generate_zcloud_key()
    assert raw.startswith("zc_live_") and is_zcloud_key(raw)
    assert key_hash == hashlib.sha256(raw.encode()).hexdigest()
    assert prefix == raw[:12] and raw not in prefix + key_hash
    assert generate_zcloud_key()[0] != raw


@pytest.mark.parametrize("bad", [None, "", "zc_live_", "dgr_abcdefghijklmnopqrstuv", "zc_live_short"])
def test_is_zcloud_key_rejects(bad):
    assert not is_zcloud_key(bad)


def test_welcome_email_contains_key_once_and_escapes():
    _, text, html = emails.render_welcome(plan_name="Pro", plan_expires_at=None, api_key="zc_live_<b>x")
    assert "zc_live_<b>x" in text and html.count("zc_live_&lt;b&gt;x") == 1
    _, text2, html2 = emails.render_welcome(plan_name="Pro", plan_expires_at=None)
    assert "zc_live_" not in text2 and "zc_live_" not in html2


class _Org(dict):
    pass


def _org(status="ACTIVE", expires=None):
    return {"account_status": status, "plan_name": "Pro", "plan_expires_at": expires}


@pytest.fixture
def fake_db(monkeypatch):
    raw, key_hash, prefix = generate_zcloud_key()
    state = {"org": _org(), "row": {"organization_id": 7, "key_prefix": prefix}}

    async def lookup(k):
        return state["row"] if k == raw else None

    async def get_org(_):
        return state["org"]

    monkeypatch.setattr(db_client, "zcloud_key_lookup", lookup, raising=False)
    monkeypatch.setattr(db_client, "billing_get_org", get_org, raising=False)
    return raw, state


async def test_validate_active_key(fake_db):
    raw, _ = fake_db
    res = await zcloud_key.validate_key(raw, organization_id=7)
    assert res["valid"] and res["plan_name"] == "Pro" and "llm" in res["providers"]
    assert "key_hash" not in res


async def test_validate_rejections(fake_db):
    raw, state = fake_db
    assert (await zcloud_key.validate_key("nope"))["reason"] == "malformed_key"
    assert (await zcloud_key.validate_key("zc_live_" + "a" * 30))["reason"] == "unknown_key"
    assert (await zcloud_key.validate_key(raw, organization_id=8))["reason"] == "wrong_organization"
    state["org"] = _org("SUSPENDED")
    assert (await zcloud_key.validate_key(raw))["reason"] == "subscription_inactive"
    state["org"] = _org("ACTIVE", datetime.now(UTC) - timedelta(days=1))
    assert (await zcloud_key.validate_key(raw))["reason"] == "subscription_expired"


def test_provider_fallback():
    assert zcloud_key.pick_provider("llm") == "openai"
    assert zcloud_key.pick_provider("llm", {"openai"}) == "google"
    assert zcloud_key.pick_provider("stt", {"deepgram", "sarvam"}) is None


async def test_welcome_email_issues_key_and_sends(monkeypatch):
    sent = {}

    async def fake_send(to, subject, text, html):
        sent.update(to=to, text=text)
        return mailer.MailResult(sent=True)

    async def issue(org_id, rotate=False):
        return "zc_live_" + "z" * 30

    monkeypatch.setattr(mailer, "send_email", fake_send)
    monkeypatch.setattr(zcloud_key, "issue_for_org", issue)
    res = await emails.send_welcome_email(1, plan_name="Pro", plan_expires_at=None, to="c@example.com")
    assert res.sent and "zc_live_" + "z" * 30 in sent["text"]
