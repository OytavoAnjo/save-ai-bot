import asyncio
import base64
import io
import hmac
import json
import os
import secrets
import time
from dataclasses import dataclass
from typing import Any

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel
from telethon import TelegramClient
from telethon.errors import SessionPasswordNeededError
from telethon.sessions import StringSession
import qrcode

app = FastAPI(title="Save Aí Oficial Processor", docs_url=None, redoc_url=None)

API_ID = int(os.getenv("API_ID", "0") or "0")
API_HASH = os.getenv("API_HASH", "")
INTERNAL_SECRET = os.getenv("PROCESSOR_INTERNAL_SECRET", "")
QR_TTL_SECONDS = 180
MAX_PENDING_PER_USER = 1

@dataclass
class PendingLogin:
    owner_id: int
    client: TelegramClient
    qr_login: Any
    created_at: float

pending: dict[str, PendingLogin] = {}

class QRStartRequest(BaseModel):
    telegram_id: int

class QRStatusRequest(BaseModel):
    challenge_id: str
    telegram_id: int

class QRCancelRequest(BaseModel):
    challenge_id: str
    telegram_id: int

@app.get("/health")
async def health():
    return {
        "status": "ok",
        "service": "save-ai-oficial-processor",
        "telegram_credentials_configured": bool(API_ID and API_HASH),
    }

def require_internal_secret(value: str | None):
    if not INTERNAL_SECRET or not value or not hmac.compare_digest(value, INTERNAL_SECRET):
        raise HTTPException(status_code=401, detail="Unauthorized")

@app.get("/internal/status")
async def internal_status(x_processor_secret: str | None = Header(default=None)):
    require_internal_secret(x_processor_secret)
    return {
        "status": "ready",
        "telegram_credentials_configured": bool(API_ID and API_HASH),
        "mtproto_authentication": "qr_endpoints_available",
    }

def _make_qr(value: str) -> bytes:
    image = qrcode.make(value)
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()

def get_challenge(challenge_id: str, telegram_id: int) -> PendingLogin:
    item = pending.get(challenge_id)
    if not item or item.owner_id != telegram_id:
        raise HTTPException(status_code=404, detail="Challenge not found")
    if time.time() - item.created_at > QR_TTL_SECONDS:
        pending.pop(challenge_id, None)
        raise HTTPException(status_code=410, detail="Challenge expired")
    return item

@app.post("/internal/auth/qr/start")
async def start_qr(
    body: QRStartRequest,
    x_processor_secret: str | None = Header(default=None),
):
    require_internal_secret(x_processor_secret)
    if not API_ID or not API_HASH:
        raise HTTPException(status_code=503, detail="Telegram API credentials are not configured")

    # One active QR login per Telegram bot user; never reuse another user's client.
    for key, item in list(pending.items()):
        if item.owner_id == body.telegram_id:
            if time.time() - item.created_at <= QR_TTL_SECONDS:
                raise HTTPException(status_code=409, detail="A QR login is already pending")
            pending.pop(key, None)
            try:
                await item.client.disconnect()
            except Exception:
                pass

    client = TelegramClient(StringSession(), API_ID, API_HASH)
    try:
        await client.connect()
        if await client.is_user_authorized():
            await client.disconnect()
            raise HTTPException(status_code=409, detail="This login client is already authorized")
        qr_login = await client.qr_login()
        challenge_id = secrets.token_urlsafe(24)
        pending[challenge_id] = PendingLogin(
            owner_id=body.telegram_id,
            client=client,
            qr_login=qr_login,
            created_at=time.time(),
        )
        return {
            "status": "pending",
            "challenge_id": challenge_id,
            "qr_url": qr_login.url,
            "qr_png_base64": base64.b64encode(_make_qr(qr_login.url)).decode("ascii"),
            "expires_in": QR_TTL_SECONDS,
        }
    except HTTPException:
        raise
    except Exception:
        await client.disconnect()
        raise HTTPException(status_code=502, detail="Could not start Telegram QR login")

@app.post("/internal/auth/qr/status")
async def qr_status(
    body: QRStatusRequest,
    x_processor_secret: str | None = Header(default=None),
):
    require_internal_secret(x_processor_secret)
    item = get_challenge(body.challenge_id, body.telegram_id)
    try:
        await item.qr_login.wait(timeout=1)
        session = StringSession.save(item.client.session)
        me = await item.client.get_me()
        await item.client.disconnect()
        pending.pop(body.challenge_id, None)
        return {
            "status": "authorized",
            "session_string": session,
            "telegram_user_id": me.id if me else None,
            "telegram_username": me.username if me else None,
        }
    except asyncio.TimeoutError:
        return {"status": "pending", "expires_in": max(0, int(QR_TTL_SECONDS - (time.time() - item.created_at)))}
    except SessionPasswordNeededError:
        return {"status": "password_required"}
    except Exception:
        pending.pop(body.challenge_id, None)
        try:
            await item.client.disconnect()
        except Exception:
            pass
        raise HTTPException(status_code=502, detail="Telegram QR authentication failed")

@app.post("/internal/auth/qr/cancel")
async def cancel_qr(
    body: QRCancelRequest,
    x_processor_secret: str | None = Header(default=None),
):
    require_internal_secret(x_processor_secret)
    item = pending.get(body.challenge_id)
    if not item or item.owner_id != body.telegram_id:
        return {"status": "cancelled"}
    pending.pop(body.challenge_id, None)
    await item.client.disconnect()
    return {"status": "cancelled"}


# Phone login is completed only in this HTTPS page; codes/passwords never enter bot chat.
from fastapi.responses import HTMLResponse, StreamingResponse
from fastapi import Form

PHONE_TTL_SECONDS = 300

@dataclass
class PendingPhoneLogin:
    owner_id: int
    client: TelegramClient
    phone_code_hash: str
    phone: str
    created_at: float
    web_token: str
    status: str = "waiting_code"
    session_string: str | None = None
    telegram_user_id: int | None = None
    telegram_username: str | None = None

phone_pending: dict[str, PendingPhoneLogin] = {}

class PhoneStartRequest(BaseModel):
    telegram_id: int
    phone: str

class PhoneStatusRequest(BaseModel):
    telegram_id: int
    challenge_id: str

def _phone_challenge(challenge_id: str, telegram_id: int) -> PendingPhoneLogin:
    item = phone_pending.get(challenge_id)
    if not item or item.owner_id != telegram_id:
        raise HTTPException(status_code=404, detail="Challenge not found")
    if time.time() - item.created_at > PHONE_TTL_SECONDS:
        phone_pending.pop(challenge_id, None)
        raise HTTPException(status_code=410, detail="Challenge expired")
    return item

@app.post("/internal/auth/phone/start")
async def start_phone(body: PhoneStartRequest, x_processor_secret: str | None = Header(default=None)):
    require_internal_secret(x_processor_secret)
    phone = body.phone.strip()
    if not API_ID or not API_HASH or not phone.startswith("+") or not phone[1:].isdigit() or len(phone) < 8 or len(phone) > 16:
        raise HTTPException(status_code=400, detail="Invalid phone number or Telegram API configuration")
    for key, item in list(phone_pending.items()):
        if item.owner_id == body.telegram_id:
            phone_pending.pop(key, None)
            try:
                await item.client.disconnect()
            except Exception:
                pass
    client = TelegramClient(StringSession(), API_ID, API_HASH)
    try:
        await client.connect()
        sent = await client.send_code_request(phone)
        challenge_id = secrets.token_urlsafe(24)
        web_token = secrets.token_urlsafe(32)
        phone_pending[challenge_id] = PendingPhoneLogin(body.telegram_id, client, sent.phone_code_hash, phone, time.time(), web_token)
        return {"status":"pending","challenge_id":challenge_id,"auth_url":f"https://save-ai-oficial-processor.onrender.com/auth/{web_token}","expires_in":PHONE_TTL_SECONDS}
    except Exception:
        await client.disconnect()
        raise HTTPException(status_code=502, detail="Could not request Telegram login code")

def _find_web_token(token: str) -> tuple[str, PendingPhoneLogin]:
    for challenge_id, item in phone_pending.items():
        if hmac.compare_digest(item.web_token, token):
            if time.time() - item.created_at > PHONE_TTL_SECONDS:
                raise HTTPException(status_code=410, detail="This login link expired")
            return challenge_id, item
    raise HTTPException(status_code=404, detail="Login link not found or expired")

@app.get("/auth/{token}", response_class=HTMLResponse)
async def phone_auth_page(token: str):
    _find_web_token(token)
    safe_token = token
    return HTMLResponse("""<!doctype html><html lang="pt-BR"><meta name="viewport" content="width=device-width,initial-scale=1"><meta charset="utf-8"><title>Save Aí Oficial — Login</title><body style="font:16px system-ui;max-width:440px;margin:40px auto;padding:20px"><h2>Conectar Telegram</h2><p>Digite aqui o código enviado pelo Telegram. Nunca compartilhe este link ou o código.</p><form id="f"><label>Código de acesso</label><input id="code" autocomplete="one-time-code" required style="display:block;width:100%;padding:12px;margin:8px 0"><div id="pwbox" hidden><label>Senha de verificação em duas etapas</label><input id="pw" type="password" autocomplete="current-password" style="display:block;width:100%;padding:12px;margin:8px 0"></div><button style="padding:12px;width:100%">Confirmar</button></form><p id="msg" role="status"></p><script>
const token=""" + json.dumps(safe_token) + """;
const form=document.getElementById('f'),msg=document.getElementById('msg'),pwbox=document.getElementById('pwbox');
form.addEventListener('submit',async e=>{e.preventDefault();msg.textContent='Verificando…';const body={code:document.getElementById('code').value.trim()};if(!pwbox.hidden)body.password=document.getElementById('pw').value;try{const r=await fetch('/auth/'+token+'/complete',{method:'POST',headers:{'content-type':'application/json'},body:JSON.stringify(body)});const d=await r.json();if(d.status==='password_required'){pwbox.hidden=false;msg.textContent='Digite a senha de duas etapas e confirme novamente.';}else if(d.status==='authorized'){form.hidden=true;msg.textContent='Conta conectada. Volte ao bot e envie /loginstatus.';}else{msg.textContent=d.message||'Não foi possível concluir. Confira o código.';}}catch(_){msg.textContent='Falha de conexão. Tente novamente.';}});
</script></body></html>""")

@app.post("/auth/{token}/complete")
async def complete_phone_auth(token: str, request_body: dict[str, Any]):
    challenge_id, item = _find_web_token(token)
    if item.status == "authorized":
        return {"status":"authorized"}
    code = str(request_body.get("code", "")).strip()
    password = request_body.get("password")
    try:
        if item.status == "waiting_password":
            if not isinstance(password, str) or not password:
                raise HTTPException(status_code=400, detail="Password required")
            await item.client.sign_in(password=password)
        else:
            if not code or len(code) > 16:
                raise HTTPException(status_code=400, detail="Invalid code")
            try:
                await item.client.sign_in(phone=item.phone, code=code, phone_code_hash=item.phone_code_hash)
            except SessionPasswordNeededError:
                item.status = "waiting_password"
                return {"status":"password_required"}
        me = await item.client.get_me()
        item.session_string = StringSession.save(item.client.session)
        item.telegram_user_id = me.id if me else None
        item.telegram_username = me.username if me else None
        item.status = "authorized"
        await item.client.disconnect()
        return {"status":"authorized"}
    except HTTPException:
        raise
    except Exception:
        return {"status":"error","message":"Código ou senha inválidos. Tente novamente."}

@app.post("/internal/auth/phone/status")
async def phone_status(body: PhoneStatusRequest, x_processor_secret: str | None = Header(default=None)):
    require_internal_secret(x_processor_secret)
    item = _phone_challenge(body.challenge_id, body.telegram_id)
    if item.status != "authorized":
        return {"status":item.status}
    phone_pending.pop(body.challenge_id, None)
    return {"status":"authorized","session_string":item.session_string,"telegram_user_id":item.telegram_user_id,"telegram_username":item.telegram_username}

@app.post("/internal/auth/phone/cancel")
async def cancel_phone(body: PhoneStatusRequest, x_processor_secret: str | None = Header(default=None)):
    require_internal_secret(x_processor_secret)
    item = phone_pending.get(body.challenge_id)
    if item and item.owner_id == body.telegram_id:
        phone_pending.pop(body.challenge_id, None)
        try:
            await item.client.disconnect()
        except Exception:
            pass
    return {"status":"cancelled"}


# Media inspection uses only the requesting user's own authenticated session.
# It returns metadata only; protected content is never downloaded or bypassed.
class MediaInspectRequest(BaseModel):
    session_string: str
    peer: str
    message_ids: list[int]
    expected_telegram_user_id: int

@app.post("/internal/media/inspect")
async def inspect_media(body: MediaInspectRequest, x_processor_secret: str | None = Header(default=None)):
    require_internal_secret(x_processor_secret)
    if not body.session_string or len(body.session_string) > 4096:
        raise HTTPException(status_code=400, detail="Invalid session")
    if not body.peer or len(body.peer) > 256 or not body.message_ids or len(body.message_ids) > 10:
        raise HTTPException(status_code=400, detail="Invalid post reference")
    if any(mid < 1 for mid in body.message_ids):
        raise HTTPException(status_code=400, detail="Invalid message ID")

    client = TelegramClient(StringSession(body.session_string), API_ID, API_HASH)
    try:
        await client.connect()
        if not await client.is_user_authorized():
            raise HTTPException(status_code=401, detail="Telegram session is not authorized")
        me = await client.get_me()
        if not me or me.id != body.expected_telegram_user_id:
            raise HTTPException(status_code=403, detail="Session owner mismatch")

        peer_value: Any = body.peer
        if body.peer.lstrip("-").isdigit():
            peer_value = int(body.peer)
        entity = await client.get_entity(peer_value)

        if bool(getattr(entity, "noforwards", False)):
            raise HTTPException(status_code=403, detail="This chat restricts saving or forwarding content")

        messages = await client.get_messages(entity, ids=body.message_ids)
        if not isinstance(messages, list):
            messages = [messages] if messages else []

        results = []
        for message in messages:
            if not message:
                continue
            media = getattr(message, "media", None)
            if not media:
                results.append({"message_id": message.id, "has_media": False, "media_type": None, "size_bytes": 0})
                continue
            if bool(getattr(message, "noforwards", False)):
                raise HTTPException(status_code=403, detail="This post restricts saving or forwarding content")
            media_type = "document" if getattr(media, "document", None) else "photo" if getattr(media, "photo", None) else "other"
            document = getattr(media, "document", None)
            size = int(getattr(document, "size", 0) or 0) if document else 0
            results.append({"message_id": message.id, "has_media": True, "media_type": media_type, "size_bytes": size})

        return {"status": "ok", "peer_id": str(getattr(entity, "id", "")), "protected": False, "messages": results}
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(status_code=502, detail="Could not inspect this Telegram post with the connected account")
    finally:
        await client.disconnect()


# Download only media that Telegram marks as saveable; protected posts are rejected.
class MediaDownloadRequest(BaseModel):
    session_string: str
    peer: str
    message_id: int
    expected_telegram_user_id: int

@app.post("/internal/media/download")
async def download_media_file(body: MediaDownloadRequest, x_processor_secret: str | None = Header(default=None)):
    require_internal_secret(x_processor_secret)
    if not body.session_string or len(body.session_string) > 4096 or not body.peer or len(body.peer) > 256 or body.message_id < 1:
        raise HTTPException(status_code=400, detail="Invalid download request")
    client = TelegramClient(StringSession(body.session_string), API_ID, API_HASH)
    try:
        await client.connect()
        if not await client.is_user_authorized():
            raise HTTPException(status_code=401, detail="Telegram session is not authorized")
        me = await client.get_me()
        if not me or me.id != body.expected_telegram_user_id:
            raise HTTPException(status_code=403, detail="Session owner mismatch")
        peer_value: Any = int(body.peer) if body.peer.lstrip("-").isdigit() else body.peer
        entity = await client.get_entity(peer_value)
        if bool(getattr(entity, "noforwards", False)):
            raise HTTPException(status_code=403, detail="This chat restricts saving or forwarding content")
        message = await client.get_messages(entity, ids=body.message_id)
        if not message or not getattr(message, "media", None):
            raise HTTPException(status_code=404, detail="No downloadable media found")
        if bool(getattr(message, "noforwards", False)):
            raise HTTPException(status_code=403, detail="This post restricts saving or forwarding content")
        buffer = io.BytesIO()
        downloaded = await client.download_media(message, file=buffer)
        if not downloaded:
            raise HTTPException(status_code=502, detail="Telegram media download failed")
        data = buffer.getvalue()
        if not data:
            raise HTTPException(status_code=404, detail="Downloaded media is empty")
        if len(data) > 45 * 1024 * 1024:
            raise HTTPException(status_code=413, detail="File exceeds the 45 MB delivery limit")
        filename = "telegram-media"
        document = getattr(message.media, "document", None)
        if document:
            for attr in getattr(document, "attributes", []) or []:
                name = getattr(attr, "file_name", None)
                if name:
                    filename = name
                    break
            if filename == "telegram-media":
                mime = getattr(document, "mime_type", "") or ""
                filename += ".bin" if not mime else ("." + mime.split("/")[-1].split(";")[0])
        elif getattr(message.media, "photo", None):
            filename = "telegram-photo.jpg"
        safe_name = "".join(ch for ch in filename if ch.isalnum() or ch in "._- ")[:120] or "telegram-media.bin"
        return StreamingResponse(io.BytesIO(data), media_type="application/octet-stream", headers={"Content-Disposition": "attachment; filename*=UTF-8''" + safe_name.replace(" ", "%20"), "X-File-Name": safe_name, "Content-Length": str(len(data))})
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(status_code=502, detail="Could not download this Telegram media")
    finally:
        await client.disconnect()