import copy
import json
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import models
import match_override_routes as routes
from database import get_db
from replay_records import source_key
from runtime_schema import ensure_runtime_schema


def record():
    return {"format": "clocktower-full-record", "version": 1, "source": "clocktower-live-studio", "matchId": str(uuid4()),
            "script": "測試劇本", "storyteller": "說書人", "players": [
                {"seat": 1, "name": "甲", "role": "刀客", "hiddenIdentity": "酒鬼"},
                {"seat": 2, "name": "乙", "role": "方古"}],
            "stages": [{"day": 1, "phase": "夜晚", "label": "第一夜", "result": "", "players": [
                {"seat": 1, "name": "甲", "role": "刀客", "content": "秘密 </script><script>window.pwned=1</script>"}],
                "hiddenIdentities": [{"seat": 1, "name": "甲", "identity": "酒鬼", "roleName": "刀客"}], "events": []}],
            "rules": [], "unplacedEvents": []}


def payload(r):
    return {"script": "測試劇本", "date": "2026-12-02", "location": "線上", "storyteller": "說書人", "winning_team": "good",
            "replay_record": r, "replay_reviewed": True, "replay_log": "完整紀錄", "players": [
                {"seat_number": 1, "name": "甲", "initial_character": "酒鬼", "final_character": "酒鬼", "alignment": "good", "survived": False},
                {"seat_number": 2, "name": "乙", "initial_character": "方古", "final_character": "方古", "alignment": "evil", "survived": True}]}


@pytest.fixture
def setup():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    models.Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine)
    with factory() as db:
        db.add_all([models.StorytellerAccount(id=1, line_user_id="test-one"), models.StorytellerAccount(id=2, line_user_id="test-two")])
        db.commit()
    app = FastAPI()
    app.include_router(routes.router)
    def db_dependency():
        with factory() as session:
            yield session
    app.dependency_overrides[get_db] = db_dependency
    with TestClient(app) as client:
        yield app, client, factory
    engine.dispose()


def login(app, account_id=1):
    app.dependency_overrides[routes.require_upload_account] = lambda: SimpleNamespace(id=account_id)


def test_import_preview_auth_unknown_validation_and_legacy(setup):
    app, client, factory = setup
    data = payload(record())
    assert client.post("/api/matches", json=data).status_code == 401
    login(app)
    for field, value in [("replay_reviewed", False), ("date", ""), ("winning_team", "")]:
        bad = copy.deepcopy(data); bad[field] = value
        assert client.post("/api/matches", json=bad).status_code == 400
    for field, value in [("survived", None), ("alignment", ""), ("initial_character", "")]:
        bad = copy.deepcopy(data); bad["players"][0][field] = value
        assert client.post("/api/matches", json=bad).status_code == 400
    with factory() as db:
        assert db.query(models.Match).count() == 0
    legacy = copy.deepcopy(data); del legacy["replay_record"]
    response = client.post("/api/matches", json=legacy)
    assert response.status_code == 200
    assert response.json()["replay_url"] is None


def test_create_dedup_update_permissions_and_safe_reader(setup):
    app, client, factory = setup; login(app)
    data = payload(record())
    assert client.post("/api/replay-imports/check", json={"record": data["replay_record"]}).json() == {"exists": False}
    response = client.post("/api/matches", json=data)
    assert response.status_code == 200, response.text
    result = response.json(); match_id = result["match_id"]
    assert result["replay_url"] == f"/matches/{match_id}/replay"
    assert client.post("/api/matches", json=data).status_code == 409
    existing = client.post("/api/replay-imports/check", json={"record": data["replay_record"]}).json()
    assert existing["can_update"] is True
    public = client.get(result["replay_url"])
    assert public.status_code == 200
    assert "connect-src 'none'" in public.headers["content-security-policy"]
    assert "</script><script>window.pwned=1</script>" not in public.text
    assert 'id="clocktower-record"' in public.text
    report = client.get(f"/api/matches/{match_id}/replay").json()
    assert report["recordedMatch"]["players"][0]["final_character"] == "酒鬼"
    assert report["players"][0]["dead"] is True
    assert report["stages"][0]["players"][0]["content"] == data["replay_record"]["stages"][0]["players"][0]["content"]
    login(app, 2)
    other = client.post("/api/replay-imports/check", json={"record": data["replay_record"]}).json()
    assert other["can_update"] is False and other["version"] is None
    update = copy.deepcopy(data); update.update(replace_match_id=match_id, expected_import_version=existing["version"])
    assert client.post("/api/matches", json=update).status_code == 409
    login(app)
    update["players"][0]["name"] = "甲的新暱稱"
    update["winning_team"] = "evil"
    response = client.post("/api/matches", json=update)
    assert response.status_code == 200 and response.json()["updated"] is True
    assert response.json()["match_id"] == match_id
    assert client.post("/api/matches", json=update).status_code == 409  # stale confirmation
    before_admin_edit = client.post("/api/replay-imports/check", json={"record": data["replay_record"]}).json()
    with factory() as db:
        db.get(models.Match, match_id).storyteller = "管理員更正的說書人"
        db.commit()
    after_admin_edit = client.post("/api/replay-imports/check", json={"record": data["replay_record"]}).json()
    assert before_admin_edit["version"] != after_admin_edit["version"]
    assert client.get(f"/api/matches/{match_id}/replay").json()["storyteller"] == "管理員更正的說書人"
    with factory() as db:
        assert db.query(models.Match).count() == 1
        assert db.query(models.MatchPlayer).count() == 2
        assert db.query(models.ReplayImport).count() == 1
        match = db.get(models.Match, match_id)
        assert match.winning_team == "evil"
        db.delete(match); db.commit()
        assert db.query(models.ReplayImport).count() == 0
    assert client.get(result["replay_url"]).status_code == 404


def test_recorder_identity_and_idempotent_migration():
    raw = record(); raw.pop("matchId"); raw["source"] = "botc-recorder"; raw["recorderState"] = {"players": [], "logs": []}
    assert source_key(raw) == source_key(copy.deepcopy(raw))
    engine = create_engine("sqlite://")
    models.Base.metadata.create_all(engine)
    models.ReplayImport.__table__.drop(engine)
    ensure_runtime_schema(engine)
    assert "replay_imports" in inspect(engine).get_table_names()
    assert ensure_runtime_schema(engine) == 0
    engine.dispose()
