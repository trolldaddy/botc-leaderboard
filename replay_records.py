"""Validated data-only replay storage; HTML is generated from our own template."""
import copy
import hashlib
import json
from pathlib import Path
from uuid import UUID

from fastapi import HTTPException

TEMPLATE = Path(__file__).parent / "static" / "replay-template.html"
MAX_RECORD_BYTES = 3 * 1024 * 1024


def validate_record(record):
    if not isinstance(record, dict) or record.get("format") != "clocktower-full-record" or record.get("version") != 1:
        raise HTTPException(400, "完整覆盤資料格式不正確")
    encoded = json.dumps(record, ensure_ascii=False, allow_nan=False)
    if len(encoded.encode("utf-8")) > MAX_RECORD_BYTES:
        raise HTTPException(413, "覆盤資料請小於 3 MB")
    players, stages = record.get("players"), record.get("stages")
    if not isinstance(players, list) or not 1 <= len(players) <= 30 or not isinstance(stages, list) or len(stages) > 198:
        raise HTTPException(400, "覆盤玩家或日夜清單不正確")
    seats = set()
    for p in players:
        if not isinstance(p, dict) or type(p.get("seat")) is not int or not 1 <= p["seat"] <= 40 or p["seat"] in seats or not isinstance(p.get("name"), str):
            raise HTTPException(400, "覆盤座號或姓名不正確")
        seats.add(p["seat"])
        for field in ("role", "roleId", "hiddenIdentity", "supplement"):
            if field in p and not isinstance(p[field], str):
                raise HTTPException(400, "覆盤角色或補充欄位不正確")
    for stage in stages:
        if not isinstance(stage, dict) or type(stage.get("day")) is not int or not 1 <= stage["day"] <= 99 or stage.get("phase") not in ("夜晚", "白天") or not isinstance(stage.get("players"), list) or not isinstance(stage.get("events"), list):
            raise HTTPException(400, "覆盤日夜資料不正確")
        if not isinstance(stage.get("label"), str) or not isinstance(stage.get("result", ""), str):
            raise HTTPException(400, "覆盤日夜標題或結果不正確")
        for note in stage["players"]:
            if not isinstance(note, dict) or note.get("seat") not in seats or any(not isinstance(note.get(field), str) for field in ("name", "role", "content")):
                raise HTTPException(400, "覆盤玩家資訊格式不正確")
        hidden = stage.get("hiddenIdentities", [])
        if not isinstance(hidden, list) or any(not isinstance(e, dict) or e.get("seat") not in seats or not isinstance(e.get("identity"), str) for e in hidden):
            raise HTTPException(400, "覆盤隱藏身分格式不正確")
    for events in [record.get("unplacedEvents", []), *(s["events"] for s in stages)]:
        if not isinstance(events, list) or any(not isinstance(e, dict) or not isinstance(e.get("text"), str) or not isinstance(e.get("time", ""), str) for e in events):
            raise HTTPException(400, "覆盤事件格式不正確")
    if not isinstance(record.get("rules", []), list) or any(not isinstance(r, str) for r in record.get("rules", [])):
        raise HTTPException(400, "覆盤規則格式不正確")
    return record


def source_key(record):
    validate_record(record)
    if record.get("matchId"):
        try:
            identity = str(UUID(str(record["matchId"])))
        except ValueError:
            raise HTTPException(400, "覆盤場次編號不正確")
        return "replay:" + identity
    if record.get("source") == "botc-recorder" and isinstance(record.get("recorderState"), dict):
        encoded = json.dumps(record["recorderState"], sort_keys=True, ensure_ascii=False, separators=(",", ":"))
        return "recorder-file:" + hashlib.sha256(encoded.encode("utf-8")).hexdigest()
    raise HTTPException(400, "覆盤缺少固定場次編號，請重新下載最新版 HTML／JSON")


def version_of(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def confirmed_record(record, match, players):
    result = copy.deepcopy(record)
    result["recordedMatch"] = {
        "id": match.id, "script": match.script, "date": match.date.strftime("%Y-%m-%d"),
        "location": match.location, "storyteller": match.storyteller, "winning_team": match.winning_team,
        "players": [{"seat_number": p["seat_number"], "name": p["name"], "initial_character": p["initial_character"],
                     "final_character": p["final_character"], "alignment": p["alignment"], "survived": p["survived"]} for p in players],
    }
    return json.dumps(result, ensure_ascii=False, allow_nan=False, separators=(",", ":"))


def reader_record(stored):
    report = json.loads(stored)
    confirmed = report["recordedMatch"]
    report.update({"title": confirmed["script"] + "・對局覆盤", "script": confirmed["script"], "storyteller": confirmed["storyteller"],
                   "gameDate": confirmed["date"], "location": confirmed["location"], "exportedAtTaipei": confirmed["date"] + " 對局"})
    winner = confirmed["winning_team"]
    report["outcome"] = {**(report.get("outcome") or {}), "winner": winner,
                         "label": "善良陣營獲勝" if winner == "good" else "邪惡陣營獲勝",
                         "stage": (report.get("outcome") or {}).get("stage") or "已錄入戰績"}
    by_seat = {p["seat_number"]: p for p in confirmed["players"]}
    for p in report["players"]:
        actual = by_seat.get(p["seat"])
        if actual:
            original_role = p.get("role", "")
            p.update({"name": actual["name"], "initialRole": actual["initial_character"], "finalAlignment": actual["alignment"], "dead": not actual["survived"]})
            p["role"] = original_role if p.get("hiddenIdentity") == actual["final_character"] else actual["final_character"]
            if p.get("hiddenIdentity") != actual["final_character"]:
                p["hiddenIdentity"] = ""
    report.setdefault("rules", [])
    report.setdefault("unplacedEvents", [])
    report.setdefault("notice", "原始紀錄保留；角色、日期與勝負已由錄入者核對。")
    return report


def render_html(report):
    payload = json.dumps(report, ensure_ascii=False, allow_nan=False).replace("<", "\\u003c").replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")
    return TEMPLATE.read_text(encoding="utf-8").replace("/*REPORT*/", payload)
