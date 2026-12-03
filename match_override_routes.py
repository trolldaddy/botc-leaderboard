import base64
import hashlib
import hmac
import json
import os
import time
from datetime import datetime, timedelta
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session
from sqlalchemy.exc import IntegrityError
from fastapi.responses import HTMLResponse, JSONResponse
from urllib.parse import urlparse
import replay_records

import models
from database import get_db

router = APIRouter(tags=["match-upload"])

ADMIN_PASSWORD = os.getenv("ADMIN_PASSWORD", "mmmm")
SESSION_SECRET = os.getenv("SESSION_SECRET") or ADMIN_PASSWORD
SESSION_COOKIE = "botc_session"
ALLOWED_LINE_USER_IDS = {item.strip() for item in os.getenv("ALLOWED_LINE_USER_IDS", "").split(",") if item.strip()}
UPLOAD_LIMIT_PER_24H = int(os.getenv("UPLOAD_LIMIT_PER_24H", "10"))


def _b64decode(data: str) -> bytes:
    padding = "=" * (-len(data) % 4)
    return base64.urlsafe_b64decode(data + padding)


def _sign(value: str) -> str:
    return hmac.new(SESSION_SECRET.encode("utf-8"), value.encode("utf-8"), hashlib.sha256).hexdigest()


def read_session_cookie(request: Request) -> Optional[dict]:
    raw_cookie = request.cookies.get(SESSION_COOKIE)
    if not raw_cookie or "." not in raw_cookie:
        return None
    body, signature = raw_cookie.rsplit(".", 1)
    if not hmac.compare_digest(_sign(body), signature):
        return None
    try:
        payload = json.loads(_b64decode(body).decode("utf-8"))
    except Exception:
        return None
    if int(payload.get("exp", 0)) < int(time.time()):
        return None
    return payload


def get_optional_account(request: Request, db: Session = Depends(get_db)) -> Optional[models.StorytellerAccount]:
    session = read_session_cookie(request)
    if not session:
        return None
    account_id = session.get("account_id")
    if not account_id:
        return None
    return db.query(models.StorytellerAccount).filter(models.StorytellerAccount.id == account_id).first()


def account_can_upload(account: models.StorytellerAccount) -> bool:
    if bool(getattr(account, "is_banned", False)):
        return False
    if ALLOWED_LINE_USER_IDS:
        return account.line_user_id in ALLOWED_LINE_USER_IDS or bool(getattr(account, "is_allowed", False))
    return True


def require_upload_account(account: Optional[models.StorytellerAccount] = Depends(get_optional_account)) -> models.StorytellerAccount:
    if not account:
        raise HTTPException(status_code=401, detail="請先使用 LINE 登入")
    if not account_can_upload(account):
        if bool(getattr(account, "is_banned", False)):
            raise HTTPException(status_code=403, detail="此 LINE 帳號已被停權，無法上傳戰績")
        raise HTTPException(status_code=403, detail="此 LINE 帳號尚未開通上傳權限")
    return account


def enforce_upload_rate_limit(db: Session, account: models.StorytellerAccount):
    since = datetime.now() - timedelta(hours=24)
    recent_uploads = db.query(models.Match).filter(models.Match.uploaded_by_id == account.id, models.Match.created_at >= since).count()
    if recent_uploads >= UPLOAD_LIMIT_PER_24H:
        raise HTTPException(status_code=429, detail=f"此 LINE 帳號 24 小時內最多只能上傳 {UPLOAD_LIMIT_PER_24H} 筆紀錄")


def resolve_player(db: Session, payload: dict) -> Optional[models.Player]:
    raw_player_id = payload.get("player_id") or payload.get("playerId")
    if raw_player_id not in (None, "", 0, "0"):
        player = db.query(models.Player).filter(models.Player.id == int(raw_player_id)).first()
        if player:
            return player

    raw_account_id = payload.get("account_id") or payload.get("accountId")
    if raw_account_id not in (None, "", 0, "0"):
        account = db.query(models.StorytellerAccount).filter(models.StorytellerAccount.id == int(raw_account_id)).first()
        if account and getattr(account, "player_id", None):
            player = db.query(models.Player).filter(models.Player.id == account.player_id).first()
            if player:
                return player

    name = (payload.get("player_name") or payload.get("name") or "").strip()
    if not name:
        return None
    player = db.query(models.Player).filter(models.Player.name == name).first()
    if not player:
        player = models.Player(name=name)
        db.add(player)
        db.flush()
    return player


def current_replay_json(entry):
    players = [{"seat_number": p.seat_number, "name": p.player.name if p.player else "",
                "initial_character": p.initial_character, "final_character": p.final_character,
                "alignment": p.alignment, "survived": bool(p.survived)}
               for p in sorted(entry.match.players, key=lambda p: p.seat_number or 999)]
    return replay_records.confirmed_record(json.loads(entry.record_json), entry.match, players)


def replay_conflict(entry, uploader, message="這場覆盤已經錄入，請更新原對局，勿重複新增"):
    return HTTPException(409, {"message": message, "match_id": entry.match_id,
                               "replay_url": f"/matches/{entry.match_id}/replay",
                               "can_update": entry.match.uploaded_by_id == uploader.id})


def validate_replay_match(data, record):
    replay_records.validate_record(record)
    if data.get("replay_reviewed") is not True:
        raise HTTPException(400, "請先核對日期、玩家、角色、陣營與生死，再確認錄入")
    try:
        datetime.strptime(data.get("date", ""), "%Y-%m-%d")
    except (TypeError, ValueError):
        raise HTTPException(400, "請確認對局日期，格式為 YYYY-MM-DD")
    if data.get("winning_team") not in ("good", "evil"):
        raise HTTPException(400, "請確認勝利陣營")
    for field in ("script", "storyteller", "location"):
        if not isinstance(data.get(field), str) or not data[field].strip():
            raise HTTPException(400, "請補齊劇本、說書人與地點")
    players = data.get("players")
    if not isinstance(players, list) or len(players) != len(record["players"]):
        raise HTTPException(400, "請完整核對每一個玩家座位")
    source_seats = {p["seat"] for p in record["players"]}
    seats = set()
    names = set()
    for p in players:
        seat = p.get("seat_number") or p.get("seat")
        name = str(p.get("name") or p.get("player_name") or "").strip()
        if type(seat) is not int or seat not in source_seats or seat in seats:
            raise HTTPException(400, "玩家座號不符或重複")
        if not name or name in names:
            raise HTTPException(400, "請確認玩家姓名，不可空白或重複")
        seats.add(seat)
        names.add(name)
        if not p.get("initial_character") or not p.get("final_character") or p.get("alignment") not in ("good", "evil") or type(p.get("survived")) is not bool:
            raise HTTPException(400, f"請確認 {seat} 號的初始／最終角色、陣營與生死")


def safe_replay_source_url(value):
    if not value:
        return None
    import re
    parsed = urlparse(value)
    live = parsed.netloc == "clocktower-live-studio.ready-dream-4717.chatgpt.site" and re.fullmatch(r"/replay/[a-f0-9-]{36}", parsed.path)
    grimoire = parsed.netloc == "botc.larplus.com" and re.fullmatch(r"/matches/[1-9]\d*/replay", parsed.path)
    if parsed.scheme != "https" or parsed.query or parsed.fragment or not (live or grimoire):
        raise HTTPException(400, "覆盤來源網址不正確")
    return value


@router.post("/api/replay-imports/check")
async def check_replay_import(data: dict, db: Session = Depends(get_db), uploader: models.StorytellerAccount = Depends(require_upload_account)):
    key = replay_records.source_key(data.get("record"))
    entry = db.query(models.ReplayImport).filter(models.ReplayImport.source_key == key).first()
    if not entry:
        return {"exists": False}
    return {"exists": True, "match_id": entry.match_id, "can_update": entry.match.uploaded_by_id == uploader.id,
            "version": replay_records.version_of(current_replay_json(entry)) if entry.match.uploaded_by_id == uploader.id else None,
            "replay_url": f"/matches/{entry.match_id}/replay"}


@router.get("/api/matches/{match_id}/replay")
async def match_replay_data(match_id: int, db: Session = Depends(get_db)):
    entry = db.query(models.ReplayImport).filter(models.ReplayImport.match_id == match_id).first()
    if not entry:
        raise HTTPException(404, "找不到此對局的完整覆盤")
    return JSONResponse(replay_records.reader_record(current_replay_json(entry)), headers={"Cache-Control": "no-store"})


@router.get("/matches/{match_id}/replay")
async def match_replay_page(match_id: int, db: Session = Depends(get_db)):
    entry = db.query(models.ReplayImport).filter(models.ReplayImport.match_id == match_id).first()
    if not entry:
        raise HTTPException(404, "找不到此對局的完整覆盤")
    return HTMLResponse(replay_records.render_html(replay_records.reader_record(current_replay_json(entry))), headers={
        "Cache-Control": "no-store", "Referrer-Policy": "no-referrer", "X-Content-Type-Options": "nosniff",
        "Content-Security-Policy": "base-uri 'none'; object-src 'none'; connect-src 'none'; frame-ancestors 'self'"})


@router.post("/api/matches")
async def create_match_with_player_binding(data: dict, db: Session = Depends(get_db), uploader: models.StorytellerAccount = Depends(require_upload_account)):
    record = data.get("replay_record")
    entry = None
    updated = False
    key = None
    try:
        if record is not None:
            validate_replay_match(data, record)
            key = replay_records.source_key(record)
            entry = db.query(models.ReplayImport).filter(models.ReplayImport.source_key == key).with_for_update().first()
            if entry:
                if entry.match.uploaded_by_id != uploader.id or data.get("replace_match_id") != entry.match_id:
                    raise replay_conflict(entry, uploader)
                if not isinstance(data.get("expected_import_version"), str) or not hmac.compare_digest(data["expected_import_version"], replay_records.version_of(current_replay_json(entry))):
                    raise replay_conflict(entry, uploader, "這場紀錄已更新，請重新檢查後再確認覆寫")
                match = entry.match
                for player in list(match.players):
                    db.delete(player)
                db.flush()
                updated = True
            else:
                if data.get("replace_match_id") is not None:
                    raise HTTPException(409, "找不到要更新的原對局，請重新匯入確認")
                enforce_upload_rate_limit(db, uploader)
                match = models.Match(uploaded_by_id=uploader.id, created_at=datetime.now())
                db.add(match)
        else:
            enforce_upload_rate_limit(db, uploader)
            match = models.Match(uploaded_by_id=uploader.id, created_at=datetime.now())
            db.add(match)
        match.script = data.get("script")
        match.date = datetime.strptime(data.get("date"), "%Y-%m-%d") if data.get("date") else datetime.now()
        match.location = data.get("location")
        match.storyteller = data.get("storyteller")
        match.winning_team = data.get("winning_team")
        match.replay_log = data.get("replay_log")
        db.flush()
        confirmed_players = []
        for p in data.get("players", []):
            player = resolve_player(db, p)
            if not player:
                continue
            survived = p.get("survived")
            if survived is None:
                survived = p.get("status") != "dead"
            seat = p.get("seat_number") or p.get("seat")
            initial = p.get("initial_character") or p.get("initial_role")
            final = p.get("final_character") or p.get("final_role")
            db.add(models.MatchPlayer(match_id=match.id, player_id=player.id, seat_number=seat,
                initial_character=initial, final_character=final, alignment=p.get("alignment"), survived=bool(survived)))
            confirmed_players.append({"seat_number": seat, "name": player.name, "initial_character": initial,
                "final_character": final, "alignment": p.get("alignment"), "survived": bool(survived)})
        if record is not None:
            if not entry:
                entry = models.ReplayImport(match_id=match.id, source_key=key)
                db.add(entry)
            entry.source_url = safe_replay_source_url(data.get("replay_source_url"))
            entry.record_json = replay_records.confirmed_record(record, match, confirmed_players)
        db.commit()
        return {"status": "success", "match_id": match.id, "binding_aware": True, "updated": updated,
                "replay_url": f"/matches/{match.id}/replay" if record is not None else None}
    except HTTPException:
        db.rollback()
        raise
    except IntegrityError:
        db.rollback()
        existing = db.query(models.ReplayImport).filter(models.ReplayImport.source_key == key).first() if key else None
        if existing:
            raise replay_conflict(existing, uploader)
        raise HTTPException(409, "資料已更新或姓名重複，請重新核對後提交")
    except (TypeError, ValueError):
        db.rollback()
        raise HTTPException(400, "輸入資料格式不正確，請核對後重試")
    except Exception:
        db.rollback()
        raise HTTPException(500, "儲存失敗，請稍後重試")
