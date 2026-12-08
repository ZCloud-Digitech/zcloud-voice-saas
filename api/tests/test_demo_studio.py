"""Phase 4: Live Demo Studio. SSRF, OTP limits, the call gate, the 120s clock, grounding, mood
and zero-PII retention. Uses an in-memory Redis fake; no database or network."""

import io
import json
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from api import constants
from api.hq import deps as hq_deps
from api.hq.demo import analyzer, clock, guard, ingest, mood, prompt, routes, session, ssrf, store
from api.hq.demo.processors import DemoTurnProcessor


class FakeRedis:
    def __init__(self):
        self.data, self.ttl = {}, {}

    async def get(self, k):
        return self.data.get(k)

    async def set(self, k, v, ex=None, nx=False):
        if nx and k in self.data:
            return None
        self.data[k] = str(v)
        if ex:
            self.ttl[k] = ex
        return True

    async def incr(self, k):
        self.data[k] = str(int(self.data.get(k, 0)) + 1)
        return int(self.data[k])

    async def decr(self, k):
        self.data[k] = str(int(self.data.get(k, 0)) - 1)
        return int(self.data[k])

    async def expire(self, k, s):
        self.ttl[k] = s

    async def delete(self, *keys):
        n = 0
        for k in keys:
            n += self.data.pop(k, None) is not None
            self.ttl.pop(k, None)
        return n

    async def scan_iter(self, match):
        prefix = match.rstrip("*")
        for k in [k for k in self.data if k.startswith(prefix)]:
            yield k


@pytest.fixture
def redis():
    return FakeRedis()


@pytest.fixture
def demo_store(redis):
    return store.DemoStore(redis)


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.setattr(constants, "DEMO_ALLOWED_COUNTRY_CODES", "+91")
    monkeypatch.setattr(constants, "OSS_JWT_SECRET", "test-secret")
    sent = []

    async def fake_send(phone, code):
        sent.append((phone, code))

    monkeypatch.setitem(guard.guard_deps, "send_otp", fake_send)
    return sent


# ------------------------------------------------------------------ SSRF


def _resolver(mapping):
    async def resolve(host):
        return mapping[host]

    return resolve


@pytest.mark.asyncio
@pytest.mark.parametrize("url", [
    "http://127.0.0.1/", "http://localhost/", "http://10.0.0.5/", "http://192.168.1.1/",
    "http://169.254.169.254/latest/meta-data/", "http://[::1]/", "http://[::ffff:127.0.0.1]/",
    "http://100.64.0.1/", "http://0.0.0.0/", "file:///etc/passwd", "ftp://example.com/",
    "http://user:pw@example.com/", "http://example.com:8080/", "http://service.internal/",
])
async def test_ssrf_blocks_unsafe_urls(url, monkeypatch):
    monkeypatch.setitem(ssrf.ssrf_deps, "resolve", _resolver({"example.com": ["93.184.216.34"]}))
    with pytest.raises(ssrf.SsrfError):
        await ssrf.validate_public_url(url)


@pytest.mark.asyncio
async def test_ssrf_blocks_host_resolving_to_private_and_mixed(monkeypatch):
    monkeypatch.setitem(ssrf.ssrf_deps, "resolve", _resolver({"evil.com": ["10.1.1.1"], "mixed.com": ["8.8.8.8", "127.0.0.1"]}))
    for host in ("evil.com", "mixed.com"):
        with pytest.raises(ssrf.SsrfError):
            await ssrf.validate_public_url(f"https://{host}/")


@pytest.mark.asyncio
async def test_ssrf_allows_public_and_revalidates_redirects(monkeypatch):
    monkeypatch.setitem(ssrf.ssrf_deps, "resolve", _resolver({"ok.com": ["93.184.216.34"], "evil.com": ["169.254.169.254"]}))
    assert await ssrf.validate_public_url("https://ok.com/page") == "https://ok.com/page"

    async def get(url):
        if "ok.com" in url:
            return 302, {"location": "http://evil.com/x"}, b""
        return 200, {"content-type": "text/html"}, b"secret"

    monkeypatch.setitem(ssrf.ssrf_deps, "get", get)
    with pytest.raises(ssrf.SsrfError):
        await ssrf.safe_fetch("https://ok.com/")


@pytest.mark.asyncio
async def test_ssrf_rejects_wrong_content_type_and_redirect_loops(monkeypatch):
    monkeypatch.setitem(ssrf.ssrf_deps, "resolve", _resolver({"ok.com": ["93.184.216.34"]}))

    async def binary(url):
        return 200, {"content-type": "application/octet-stream"}, b"x"

    monkeypatch.setitem(ssrf.ssrf_deps, "get", binary)
    with pytest.raises(ssrf.SsrfError):
        await ssrf.safe_fetch("https://ok.com/")

    async def loop(url):
        return 301, {"location": "https://ok.com/"}, b""

    monkeypatch.setitem(ssrf.ssrf_deps, "get", loop)
    with pytest.raises(ssrf.SsrfError):
        await ssrf.safe_fetch("https://ok.com/")


# ------------------------------------------------------------------ ingestion


@pytest.mark.asyncio
async def test_scraper_caps_at_five_pages_and_stays_on_site(monkeypatch):
    monkeypatch.setitem(ssrf.ssrf_deps, "resolve", _resolver({"ok.com": ["93.184.216.34"], "other.com": ["8.8.8.8"]}))
    fetched = []

    async def get(url):
        fetched.append(url)
        links = "".join(f'<a href="/p{i}">x</a>' for i in range(10)) + '<a href="https://other.com/z">o</a>'
        return 200, {"content-type": "text/html"}, f"<html><body><script>bad()</script><p>Page {len(fetched)} fact.</p>{links}</body></html>".encode()

    monkeypatch.setitem(ssrf.ssrf_deps, "get", get)
    chunks = await ingest.scrape_website("https://ok.com/")
    assert len(fetched) == 5 and all("ok.com" in u for u in fetched)
    assert "bad()" not in " ".join(chunks) and "fact" in " ".join(chunks)


def test_file_parsing_and_limits():
    csv_chunks = ingest.parse_upload("prices.csv", b"plan,price\nBasic,499\nPro,999\n")
    assert "plan: Basic; price: 499" in " ".join(csv_chunks)
    import docx

    doc = docx.Document()
    doc.add_paragraph("We open at nine.")
    buf = io.BytesIO()
    doc.save(buf)
    assert "nine" in " ".join(ingest.parse_upload("hours.docx", buf.getvalue()))
    for bad in ("evil.exe", "noext"):
        with pytest.raises(ingest.IngestError):
            ingest.parse_upload(bad, b"x")
    with pytest.raises(ingest.IngestError):
        ingest.parse_upload("big.csv", b"a" * (ingest.MAX_UPLOAD_BYTES + 1))
    with pytest.raises(ingest.IngestError):
        ingest.parse_upload("broken.pdf", b"not a pdf")


def test_chunking_is_bounded():
    chunks = ingest.chunk_text("Sentence number one is here. " * 200)
    assert chunks and all(len(c) <= ingest.CHUNK_CHARS + 5 for c in chunks)


# ------------------------------------------------------------------ Redis-only store


@pytest.mark.asyncio
async def test_everything_has_a_15_minute_ttl_and_purge_removes_it(demo_store, redis):
    sid = await demo_store.create_session(persona="Asha", gender="female")
    await demo_store.save_knowledge(sid, ["Refunds take 5 days."])
    await demo_store.set_phone(sid, "+919876543210")
    await demo_store.set_telemetry(sid, {"mood": "neutral"})
    assert redis.data and all(redis.ttl[k] == 900 for k in redis.data)
    assert await demo_store.purge(sid) == len(["meta", "chunks", "phone", "tele"])
    assert redis.data == {}


@pytest.mark.asyncio
async def test_retrieval_only_returns_relevant_knowledge(demo_store):
    sid = await demo_store.create_session(persona="Asha", gender="male")
    await demo_store.save_knowledge(sid, ["Refunds are processed within five days.", "Our office is in Chennai."])
    assert await demo_store.retrieve(sid, "How long do refunds take?") == ["Refunds are processed within five days."]
    assert await demo_store.retrieve(sid, "Who won the cricket match?") == []


# ------------------------------------------------------------------ strict grounding + mood


def test_prompt_forbids_outside_answers_and_marks_missing_facts():
    system = prompt.build_system_prompt("Asha")
    assert "ONLY with facts" in system and "NEVER guess" in system and "never use outside knowledge" in system
    assert prompt.NO_FACTS in prompt.build_turn_context([], "neutral")
    ctx = prompt.build_turn_context(["Fact A"], "angry")
    assert "Fact A" in ctx and "calm" in ctx.lower()
    assert "fast and crisp" in prompt.build_turn_context([], "urgent")


@pytest.mark.parametrize("text,expected", [
    ("This is RIDICULOUS, your service is useless!", "angry"),
    ("I need this urgently, quickly please", "urgent"),
    ("How does the pricing work?", "curious"),
    ("Okay thanks.", "neutral"),
    ("", "neutral"),
])
def test_mood_detection(text, expected):
    assert mood.detect_mood(text) == expected


@pytest.mark.asyncio
async def test_turn_processor_rewrites_context_with_only_retrieved_facts(demo_store):
    sid = await demo_store.create_session(persona="Asha", gender="female")
    await demo_store.save_knowledge(sid, ["Refunds are processed within five days."])
    demo = session.LiveDemo(sid, demo_store, "female")

    class Ctx:
        messages = [{"role": "system", "content": "old"}, {"role": "user", "content": "ARE refunds slow?! this is ridiculous"}]

        def set_messages(self, m):
            self.messages = m

    proc = DemoTurnProcessor.__new__(DemoTurnProcessor)
    proc.demo, proc.persona, proc.language = demo, "Asha", "English"
    proc.turn_started, proc._pending_user_text, proc._interrupted = None, "", False
    ctx = Ctx()
    await proc._ground(SimpleNamespace(context=ctx))
    system = ctx.messages[0]["content"]
    assert ctx.messages[0]["role"] == "system" and "old" not in system
    assert "five days" in system and "calm" in system.lower()
    assert demo.mood == "angry" and demo.grounded_last is True

    ctx.messages = [{"role": "user", "content": "Who is the prime minister?"}]
    await proc._ground(SimpleNamespace(context=ctx))
    assert prompt.NO_FACTS in ctx.messages[0]["content"] and demo.grounded_last is False


# ------------------------------------------------------------------ OTP + gate


PHONE = "+919876543210"


@pytest.mark.asyncio
async def test_otp_flow_attempt_limit_and_expiry(demo_store, redis, _env):
    sid = await demo_store.create_session(persona="A", gender="female")
    g = guard.DemoGuard(demo_store)
    await g.send_otp(sid, PHONE)
    code = _env[-1][1]
    assert len(code) == 6 and code.isdigit() and redis.ttl[f"demo:{sid}:otp"] == 300
    assert not any(code in v for v in redis.data.values())  # only a hash is stored
    for _ in range(2):
        with pytest.raises(guard.DemoGuardError) as e:
            await g.verify_otp(sid, "000000" if code != "000000" else "111111")
        assert e.value.code == "otp_wrong"
    with pytest.raises(guard.DemoGuardError):  # third wrong attempt locks the code
        await g.verify_otp(sid, "000000" if code != "000000" else "111111")
    with pytest.raises(guard.DemoGuardError) as e:  # even the right code no longer works
        await g.verify_otp(sid, code)
    assert e.value.code == "otp_expired"


@pytest.mark.asyncio
async def test_otp_resend_cooldown_hourly_cap_and_delivery_failure(demo_store, redis, monkeypatch):
    sid = await demo_store.create_session(persona="A", gender="female")
    g = guard.DemoGuard(demo_store)
    await g.send_otp(sid, PHONE)
    with pytest.raises(guard.DemoGuardError) as e:
        await g.send_otp(sid, PHONE)
    assert e.value.code == "cooldown"
    for _ in range(guard.OTP_MAX_SENDS_PER_HOUR):
        redis.data.pop(f"demo_rl:{guard.phone_key(PHONE)}:cooldown", None)
        try:
            await g.send_otp(sid, PHONE)
        except guard.DemoGuardError as exc:
            assert exc.code == "otp_rate_limited"
            break
    else:
        pytest.fail("hourly OTP cap not enforced")

    async def boom(phone, code):
        raise RuntimeError("down")

    monkeypatch.setitem(guard.guard_deps, "send_otp", boom)
    sid2 = await demo_store.create_session(persona="A", gender="female")
    with pytest.raises(guard.DemoGuardError) as e:
        await g.send_otp(sid2, "+919000000001")
    assert e.value.code == "otp_delivery" and f"demo:{sid2}:otp" not in redis.data


@pytest.mark.asyncio
@pytest.mark.parametrize("phone", ["9876543210", "+91123", "+1 415 555 0100", "abc", ""])
async def test_bad_or_blocked_numbers_are_rejected(demo_store, phone):
    sid = await demo_store.create_session(persona="A", gender="female")
    with pytest.raises(guard.DemoGuardError):
        await guard.DemoGuard(demo_store).send_otp(sid, phone)


@pytest.mark.asyncio
async def test_can_i_call_now_gate_and_two_calls_per_day(demo_store, redis, _env):
    g = guard.DemoGuard(demo_store)

    async def verified_session():
        sid = await demo_store.create_session(persona="A", gender="female")
        redis.data.pop(f"demo_rl:{guard.phone_key(PHONE)}:cooldown", None)
        await g.send_otp(sid, PHONE)
        await g.verify_otp(sid, _env[-1][1])
        return sid

    sid = await verified_session()
    with pytest.raises(guard.DemoGuardError) as e:  # verified but not confirmed
        await g.confirm_and_reserve_call(sid, confirmed=False)
    assert e.value.code == "not_confirmed"
    fresh = await demo_store.create_session(persona="A", gender="female")
    with pytest.raises(guard.DemoGuardError) as e:  # confirmed but never verified
        await g.confirm_and_reserve_call(fresh, confirmed=True)
    assert e.value.code == "not_verified"
    assert await g.confirm_and_reserve_call(sid, confirmed=True) == PHONE
    with pytest.raises(guard.DemoGuardError):  # verification is single use
        await g.confirm_and_reserve_call(sid, confirmed=True)
    sid2 = await verified_session()
    await g.confirm_and_reserve_call(sid2, confirmed=True)
    sid3 = await demo_store.create_session(persona="A", gender="female")
    redis.data.pop(f"demo_rl:{guard.phone_key(PHONE)}:cooldown", None)
    with pytest.raises(guard.DemoGuardError) as e:  # third call in 24h never even gets an OTP
        await g.send_otp(sid3, PHONE)
    assert e.value.code == "call_limit"
    assert all(PHONE not in k for k in redis.data)  # raw numbers never appear in key names
    assert redis.ttl[f"demo_rl:{guard.phone_key(PHONE)}:calls"] == 86400


# ------------------------------------------------------------------ 120s cutoff


def test_phases_and_carrier_cap():
    assert clock.HARD_LIMIT_SECONDS == 120 and clock.WRAPUP_AT_SECONDS == 110 and clock.CARRIER_MAX_DURATION == 120
    assert [clock.phase(t) for t in (0, 109.9, 110, 119.9, 120, 500)] == ["live", "live", "wrapup", "wrapup", "hangup", "hangup"]
    assert clock.format_countdown(clock.remaining(0)) == "02:00" and clock.format_countdown(clock.remaining(119.5)) == "00:01"


@pytest.mark.asyncio
async def test_clock_fires_wrapup_at_110_and_hangup_at_120_once():
    t = {"now": 0.0}
    events = []

    async def fake_sleep(seconds):
        t["now"] += seconds

    async def wrapup():
        events.append(("wrapup", t["now"]))

    async def hangup():
        events.append(("hangup", t["now"]))

    c = clock.DemoClock(wrapup, hangup, sleep=fake_sleep, now=lambda: t["now"])
    await c.run()
    assert events == [("wrapup", 110.0), ("hangup", 120.0)]


@pytest.mark.asyncio
async def test_clock_still_hangs_up_if_wrapup_fails():
    t = {"now": 0.0}
    hung = []

    async def fake_sleep(s):
        t["now"] += s

    async def bad():
        raise RuntimeError("tts down")

    async def hangup():
        hung.append(t["now"])

    with pytest.raises(RuntimeError):
        await clock.DemoClock(bad, hangup, sleep=fake_sleep, now=lambda: t["now"]).run()
    assert hung == [120.0]


# ------------------------------------------------------------------ zero-PII retention


def test_analyzer_keeps_numbers_only():
    acc = analyzer.PatternAccumulator("female")
    secret = "My name is Ravi Kumar and my number is 9876543210, email ravi@example.com"
    acc.record_turn(user_text=secret, response_latency_ms=800, mood="angry", grounded=True, interrupted=True, recovered=True)
    acc.record_turn(user_text="ok thanks", response_latency_ms=600, mood="neutral", grounded=True)
    row = acc.finalize(75)
    assert row["mood_shift_success"] is True and row["duration_bucket"] == "60to90" and row["turns"] == 2
    blob = json.dumps(row)
    for pii in ("Ravi", "9876543210", "example.com", "name"):
        assert pii not in blob
    assert not any(isinstance(v, str) and len(v) > 12 for v in row.values())


def test_validate_row_rejects_free_text_and_extra_fields():
    good = analyzer.PatternAccumulator("male")
    good.record_turn(user_text="hi", response_latency_ms=1, mood="neutral", grounded=False)
    row = good.finalize(10)
    with pytest.raises(ValueError):
        analyzer.validate_row({**row, "transcript": "hello"})
    with pytest.raises(ValueError):
        analyzer.validate_row({**row, "mood_start": "Ravi Kumar 98765"})
    with pytest.raises(ValueError):
        analyzer.validate_row({**row, "turns": True})


@pytest.mark.asyncio
async def test_db_client_rejects_non_whitelisted_columns():
    from api.db.demo_patterns_client import DemoPatternsClient

    client = DemoPatternsClient.__new__(DemoPatternsClient)
    with pytest.raises(ValueError):
        await client.demo_pattern_insert({"transcript": "hello"})


def test_pattern_table_has_no_identifying_columns():
    from api.db.models import DemoTrainingPatternModel

    cols = {c.name for c in DemoTrainingPatternModel.__table__.columns}
    assert cols.isdisjoint({"organization_id", "user_id", "phone", "phone_number", "session_id", "transcript", "text", "email", "name"})
    assert cols - {"id", "created_at"} == set(analyzer.ROW_FIELDS)


@pytest.mark.asyncio
async def test_session_end_stores_only_pattern_row_then_purges_everything(demo_store, redis, monkeypatch):
    stored = []

    async def fake_insert(row):
        stored.append(row)
        return 1

    monkeypatch.setattr(session.db_client, "demo_pattern_insert", fake_insert)
    sid = await demo_store.create_session(persona="Asha", gender="female")
    await demo_store.save_knowledge(sid, ["Secret company fact."])
    await demo_store.set_phone(sid, PHONE)
    demo = session.start_live(sid, demo_store, "female")
    demo.patterns.record_turn(user_text="call me on 9876543210", response_latency_ms=500, mood="neutral", grounded=True)
    await demo.end()
    assert redis.data == {} and session.get_live(sid) is None
    assert len(stored) == 1 and set(stored[0]) == set(analyzer.ROW_FIELDS)
    assert "9876543210" not in json.dumps(stored) and "Secret" not in json.dumps(stored)
    assert await demo.end() is None and len(stored) == 1  # idempotent


@pytest.mark.asyncio
async def test_purge_happens_even_if_pattern_insert_fails(demo_store, redis, monkeypatch):
    async def boom(row):
        raise RuntimeError("db down")

    monkeypatch.setattr(session.db_client, "demo_pattern_insert", boom)
    sid = await demo_store.create_session(persona="A", gender="male")
    await demo_store.set_phone(sid, PHONE)
    demo = session.start_live(sid, demo_store, "male")
    demo.patterns.record_turn(user_text="x", response_latency_ms=1, mood="neutral", grounded=False)
    await demo.end()
    assert redis.data == {}


def test_voice_mapping_with_fallback_order(monkeypatch):
    monkeypatch.setattr(constants, "DEMO_FEMALE_VOICES", "simran, ritu")
    monkeypatch.setattr(constants, "DEMO_MALE_VOICES", "shubh,aditya")
    assert session.voice_candidates("female") == ["simran", "ritu"]
    assert session.voice_candidates("male") == ["shubh", "aditya"]


# ------------------------------------------------------------------ HTTP routes


@pytest.fixture
def client(demo_store, monkeypatch):
    app = FastAPI()
    app.include_router(routes.router)
    app.dependency_overrides[hq_deps.get_hq_principal] = lambda: hq_deps.HqPrincipal(
        user=SimpleNamespace(id=1), admin={"role": "SUPER_ADMIN"}
    )
    monkeypatch.setattr(routes, "_store", lambda: demo_store)
    return TestClient(app)


def test_outbound_call_is_refused_without_a_telephony_bridge(client, monkeypatch):
    monkeypatch.setitem(routes.demo_deps, "bridge_ready", lambda: False)
    sid = client.post("/hq/demo/sessions", json={"persona": "Asha", "gender": "female"}).json()["session_id"]
    assert client.post(f"/hq/demo/sessions/{sid}/call/start", json={"confirmed": True}).status_code == 501


def test_http_gate_end_to_end_with_120s_carrier_cap(client, monkeypatch, _env, redis):
    placed = []

    async def place(phone, sid, max_duration):
        placed.append((phone, max_duration))

    monkeypatch.setitem(routes.demo_deps, "bridge_ready", lambda: True)
    monkeypatch.setitem(routes.demo_deps, "place_call", place)
    sid = client.post("/hq/demo/sessions", json={"persona": "Asha", "gender": "male"}).json()["session_id"]
    url = f"/hq/demo/sessions/{sid}"
    assert client.post(f"{url}/call/start", json={"confirmed": True}).status_code == 403  # not verified
    assert client.post(f"{url}/otp", json={"phone": PHONE}).status_code == 200
    code = _env[-1][1]
    assert client.post(f"{url}/otp/verify", json={"code": "000000" if code != "000000" else "111111"}).status_code == 401
    ok = client.post(f"{url}/otp/verify", json={"code": code})
    assert ok.status_code == 200 and ok.json()["prompt"] == "Can I call now?"
    assert client.post(f"{url}/call/start", json={"confirmed": False}).status_code == 409  # dialog not accepted
    assert placed == []
    started = client.post(f"{url}/call/start", json={"confirmed": True})
    assert started.status_code == 200 and started.json()["max_seconds"] == 120
    assert placed == [(PHONE, 120)]
    assert client.post(f"{url}/call/start", json={"confirmed": True}).status_code == 403  # single use
    assert client.delete(url).json() == {"purged": True}
    assert redis.data.get(f"demo:{sid}:meta") is None


def test_session_validation_and_file_upload_route(client):
    assert client.post("/hq/demo/sessions", json={"persona": "A", "gender": "robot"}).status_code == 422
    sid = client.post("/hq/demo/sessions", json={"persona": "Asha", "gender": "female"}).json()["session_id"]
    r = client.post(f"/hq/demo/sessions/{sid}/knowledge/file", files={"file": ("a.csv", b"q,a\nHours,9 to 5\n")})
    assert r.status_code == 200 and r.json()["chunks"] >= 1
    assert client.post(f"/hq/demo/sessions/{sid}/knowledge/file", files={"file": ("a.exe", b"x")}).status_code == 422
    assert client.post(f"/hq/demo/sessions/{sid}/knowledge/url", json={"url": "http://127.0.0.1/"}).status_code == 422
    assert client.post("/hq/demo/sessions/nope/knowledge/url", json={"url": "https://x.com"}).status_code == 404
