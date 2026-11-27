from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.config import Settings  # noqa: E402
from app.main import create_app  # noqa: E402
from tests import fake_services  # noqa: E402


@pytest.fixture(scope="session")
def fakes():
    holder: dict = {}
    web_app = fake_services.build_fake_web(holder)
    web = fake_services.ServerThread(web_app)
    holder["url"] = web.url
    web.start()
    llm = fake_services.ServerThread(fake_services.build_fake_llm()).start()
    yield {"llm": llm.url, "web": web.url, "web_app": web_app}
    llm.stop()
    web.stop()


def make_settings(tmp_path, fakes, *, llm=True, search=True, provider="openai_compatible", **kw) -> Settings:
    s = Settings(
        database_path=str(tmp_path / "test.db"),
        rate_limit_per_minute=0,
        research_allow_private_networks=True,
        llm_timeout=10,
        research_timeout=5,
    )
    if llm:
        s.llm_provider = provider
        s.llm_api_key = "test-llm-key"
        s.llm_model = "test-model"
        s.llm_base_url = fakes["llm"] + ("/v1" if provider == "openai_compatible" else "")
    if search:
        s.search_provider = "tavily"
        s.search_api_key = "test-search-key"
        s.search_base_url = fakes["web"]
    for k, v in kw.items():
        setattr(s, k, v)
    return s


@pytest.fixture()
def client(tmp_path, fakes):
    fake_services.CALLS.clear()
    with TestClient(create_app(make_settings(tmp_path, fakes))) as c:
        yield c


@pytest.fixture()
def make_client(tmp_path, fakes):
    clients = []

    def factory(**kw):
        fake_services.CALLS.clear()
        c = TestClient(create_app(make_settings(tmp_path, fakes, **kw)))
        c.__enter__()
        clients.append(c)
        return c

    yield factory
    for c in clients:
        c.__exit__(None, None, None)


def read_sse(response) -> list[dict]:
    events = []
    for line in response.iter_lines():
        if line.startswith("data: "):
            events.append(json.loads(line[6:]))
    return events


def chat(client, message, conversation_id=None, research="off", attachment_ids=None):
    with client.stream("POST", "/api/chat", json={
        "message": message, "conversation_id": conversation_id, "research": research, "attachment_ids": attachment_ids or []
    }) as r:
        assert r.status_code == 200, r.read()
        return read_sse(r)


def final_message(events):
    done = [e for e in events if e["type"] == "done"]
    assert done, f"no done event in {[e['type'] for e in events]}"
    return done[-1]["message"]


def post_sse(client, url, body=None):
    with client.stream("POST", url, json=body or {}) as r:
        assert r.status_code == 200, r.read()
        return read_sse(r)
