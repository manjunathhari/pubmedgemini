"""Dan's link (danlink.py): the owner's assistant asks and fetches answers over a token, with
the same checks as the Ask page, and nothing of the key, the token or the question in a log.

Every test runs the real routes on a dev app over fakes (`ask_env`): no test reaches the
network."""

import logging
import uuid

import pytest
from gemini_fakes import FAKE_KEY
from test_answer_page import hernia
from test_ask_page import BLOCKED, HAPPY_RUN, OWNER, QUESTION, HoldStarter, ask_env
from test_run_answer_layout import store

TOKEN = "t" * 40
AUTH = {"authorization": f"Bearer {TOKEN}", "x-gemini-key": FAKE_KEY}


@pytest.fixture
def env(db_url, upstream):
    with ask_env(db_url, upstream, HAPPY_RUN, dan_link_token=TOKEN) as e:
        e.c.cookies.clear()  # Dan has no browser cookie: the key comes in the header
        yield e


@pytest.fixture
def held(db_url, upstream):
    with ask_env(db_url, upstream, HAPPY_RUN, starter=HoldStarter(), dan_link_token=TOKEN) as e:
        e.c.cookies.clear()
        yield e


def ask(env, question=QUESTION, headers=AUTH):
    return env.c.post("/dan/v1/runs", json={"question": question}, headers=headers)


# ---------- the door ----------

def test_off_without_a_token_setting(db_url, upstream):
    with ask_env(db_url, upstream, HAPPY_RUN) as e:
        r = e.c.post("/dan/v1/runs", json={"question": QUESTION}, headers=AUTH)
        assert r.status_code == 404 and r.json()["error"] == "off"
        assert e.one("SELECT count(*) FROM runs") == 0


@pytest.mark.parametrize("auth", [None, "Bearer nope", f"Basic {TOKEN}", f"Bearer {TOKEN}x"])
def test_a_wrong_or_missing_token_is_refused(env, auth):
    headers = {"x-gemini-key": FAKE_KEY} | ({"authorization": auth} if auth else {})
    r = ask(env, headers=headers)
    assert r.status_code == 401 and r.json()["error"] == "token"
    r = env.c.get(f"/dan/v1/runs/{uuid.uuid4()}", headers=headers)
    assert r.status_code == 401
    assert env.one("SELECT count(*) FROM runs") == 0


def test_a_short_token_setting_is_refused():
    from pubmedgemini.config import Settings
    with pytest.raises(ValueError):
        Settings(app_env="dev", database_url="postgresql://u:p@h/x", owner_email=OWNER,
                 dan_link_token="short")


def test_a_missing_or_malformed_key_is_refused(env):
    for key in (None, "", "not a key!"):
        headers = {"authorization": f"Bearer {TOKEN}"} | ({"x-gemini-key": key} if key else {})
        r = ask(env, headers=headers)
        assert r.status_code == 400 and r.json()["error"] == "key"
    assert env.one("SELECT count(*) FROM runs") == 0 and env.gemini.sent == []


def test_the_gate_header_cannot_choose_the_user(env):
    env.add_user("b@example.com")
    r = ask(env, headers=AUTH | {"x-forwarded-email": "b@example.com",
                                 "x-dev-user-email": "b@example.com"})
    assert r.status_code == 202
    owner = env.user_id(OWNER)
    assert env.one("SELECT user_id FROM runs") == owner


# ---------- asking ----------

def test_a_question_runs_and_is_the_owners(env):
    r = ask(env)
    assert r.status_code == 202
    rid = r.json()["run_id"]
    assert r.json()["page"] == f"/runs/{rid}"
    s = env.c.get(f"/dan/v1/runs/{rid}", headers=AUTH)
    assert s.status_code == 200 and s.headers["cache-control"] == "no-store"
    j = s.json()
    assert j["finished"] is True and j["status"] in ("done", "partial")
    assert j["has_answer"] is True and j["steps"] > 0 and j["selected"] > 0
    # It is in the owner's Library like any other question.
    lib = env.c.get("/library", headers={"x-dev-user-email": OWNER})
    assert rid in lib.text


def test_while_it_runs_the_status_says_so(held):
    rid = ask(held).json()["run_id"]
    j = held.c.get(f"/dan/v1/runs/{rid}", headers=AUTH).json()
    assert j["finished"] is False and j["status"] == "queued" and j["outcome"] is None
    assert held.c.get(f"/dan/v1/runs/{rid}/text", headers=AUTH).status_code == 404
    # One active run per doctor, as on the Ask page.
    r = ask(held)
    assert r.status_code == 409 and r.json()["error"] == "active"
    assert r.json()["page"] == f"/runs/{rid}"


def test_the_patient_details_check_still_blocks(env):
    r = ask(env, "Mr. Ramesh Kumar, UHID 448812, hernia: mesh or suture?")
    assert r.status_code == 400
    j = r.json()
    assert j["error"] == "blocked" and j["message"] == BLOCKED and j["found"]
    assert env.one("SELECT count(*) FROM runs") == 0
    assert env.gemini.sent == [] and env.upstream.sent == []


def test_empty_and_too_long_are_refused(env):
    assert ask(env, "   ").json()["error"] == "empty"
    assert ask(env, "x" * 4001).json()["error"] == "too_long"
    assert env.one("SELECT count(*) FROM runs") == 0


def test_nothing_secret_is_logged(env, caplog):
    caplog.set_level(logging.DEBUG)
    ask(env, headers=AUTH | {"authorization": "Bearer wrong-token-but-long-enough-000000"})
    rid = ask(env).json()["run_id"]
    env.c.get(f"/dan/v1/runs/{rid}", headers=AUTH)
    text = caplog.text
    assert FAKE_KEY not in text and TOKEN not in text and QUESTION not in text
    assert "wrong-token" not in text


# ---------- the answer ----------

def test_text_and_pdf_of_a_finished_answer(env):
    url = store(env, hernia())
    rid = url.rsplit("/", 1)[1]
    t = env.c.get(f"/dan/v1/runs/{rid}/text", headers=AUTH)
    assert t.status_code == 200 and t.headers["content-type"].startswith("text/plain")
    assert len(t.text) > 200
    p = env.c.get(f"/dan/v1/runs/{rid}/pdf", headers=AUTH)
    assert p.status_code == 200 and p.headers["content-type"] == "application/pdf"
    assert p.content.startswith(b"%PDF-")


def test_another_users_run_or_a_bad_id_is_404(env):
    env.add_user("b@example.com")
    url = store(env, hernia(), email="b@example.com")
    rid = url.rsplit("/", 1)[1]
    for path in (rid, f"{rid}/text", f"{rid}/pdf", "not-a-uuid", str(uuid.uuid4())):
        r = env.c.get(f"/dan/v1/runs/{path}", headers=AUTH)
        assert r.status_code == 404 and r.json()["error"] == "not_found"
