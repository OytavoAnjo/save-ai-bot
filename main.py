#!/usr/bin/env python3
"""Save Aí Oficial — mídia de canal/grupo público E privado/protegido.

Aberto pra todo mundo, com planos FREE/BRONZE/SILVER/GOLD, cota diária,
suporte e multilíngue. Como usar, no privado do bot:
- Link de mensagem: https://t.me/<canal>/<id>
- Link privado: https://t.me/c/<canal_id>/<id>
- Convite de canal: https://t.me/+<hash>
- Ou: @<canal> <id>
- Ou encaminhar a mídia: o bot devolve como arquivo, pra salvar.

Duas camadas de acesso:
1. Bot API (padrão) — canal/grupo público sem proteção.
2. MTProto com sessão de conta — canal/grupo privado, convite e conteúdo
   com has_protected_content. O usuário conecta a conta pelo /login e a
   conta dele baixa; o bot entrega o arquivo no chat.
"""
from __future__ import annotations

import asyncio
import hashlib
import html
import json
import os
import re
import secrets
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

try:
    from zoneinfo import ZoneInfo

    TZ_SP = ZoneInfo("America/Sao_Paulo")
except Exception:  # pragma: no cover
    TZ_SP = timezone(timedelta(hours=-3))

# ---- dependência da camada de conta (instala sozinha se faltar) ----
try:
    import telethon  # noqa: F401
except ImportError:  # pragma: no cover
    print("Instalando telethon…", flush=True)
    subprocess.check_call(
        [sys.executable, "-m", "pip", "install", "--no-cache-dir", "telethon"]
    )

from telethon import TelegramClient
from telethon.errors import (
    AuthKeyDuplicatedError,
    AuthKeyUnregisteredError,
    FileReferenceExpiredError,
    FloodWaitError,
    SessionPasswordNeededError,
    UnauthorizedError,
)
from telethon.sessions import StringSession
from telethon.tl.types import MessageMediaWebPage, PeerChannel

BASE = Path(__file__).resolve().parent
DB_PATH = Path(os.environ.get("SAVEAI_DB", BASE / "dados.db"))
CONFIG_PATH = BASE / "config.json"
CREDENTIAL_NAME = "custom.telegram-salvar-midia"
API_HOST = "api.telegram.org"
INICIO_PROCESSO = time.time()

API_ID = int(os.environ.get("API_ID") or 0)
API_HASH = (os.environ.get("API_HASH") or "").strip()
MT_ATIVO = bool(API_ID and API_HASH)
BOT_ID: int | None = None
MARCA_ENTREGA = "📥 Salvo pelo Save Aí"

sys.path.insert(0, "/opt/muse/skills/custom-connector-setup/bin")

PLANOS = {
    "free": {"nome": "FREE", "preco": 0.0, "limite": 2},
    "bronze": {"nome": "BRONZE", "preco": 9.90, "limite": 20},
    "silver": {"nome": "SILVER", "preco": 19.90, "limite": 100},
    "gold": {"nome": "GOLD", "preco": 39.90, "limite": None},  # ilimitado
}
IDIOMAS = {
    "pt": "Português", "en": "English", "it": "Italiano", "fr": "Français",
    "ja": "日本語", "zh": "中文", "th": "ไทย", "es": "Español",
    "de": "Deutsch", "ru": "Русский",
}

TEXTOS = {
    "pt": {
        "menu": """📥 <b>SAVE AÍ</b>
<i>Baixe fotos, vídeos e arquivos de canais e grupos — públicos, privados e com salvamento bloqueado.</i>
━━━━━━━━━━━━━━
<b>Como funciona?</b> Manda um destes:

🔗 <b>Link da mensagem</b>
<code>https://t.me/canal/123</code>
<code>https://t.me/c/1234567890/123</code>

⌨️ <b>Canal + número da mensagem</b>
<code>@canal 123</code>

📤 <b>Mídia encaminhada</b>
Encaminha a foto ou o vídeo aqui que eu devolvo como arquivo, prontinho pra salvar.
━━━━━━━━━━━━━━
🔐 <i>Canal privado ou protegido só sai com a sua conta conectada. Toca em <b>Entrar na conta</b>.</i>
👇 <i>Ou escolhe uma opção no menu abaixo:</i>""",
        "help": """❓ <b>AJUDA — SAVE AÍ</b>
<i>Três jeitos de baixar, você escolhe:</i>
━━━━━━━━━━━━━━
🔗 <b>1. Link da mensagem</b>
<code>https://t.me/canal/123</code>
<code>https://t.me/c/1234567890/123</code>

⌨️ <b>2. Canal + número</b>
<code>@canal 123</code>

📤 <b>3. Encaminhar a mídia</b>
Encaminha aqui que eu devolvo como arquivo pra salvar.
━━━━━━━━━━━━━━
<b>Conta conectada</b>
<blockquote>/login — conectar sua conta
/sessao — ver a conta conectada
/logout — desconectar</blockquote>
<b>Comandos</b>
<blockquote>/mypremium — seu plano e uso de hoje
/upgrade — ver e assinar planos
/language — trocar o idioma
/status — suas solicitações
/suporte — falar com a gente
/myid — seu ID do Telegram</blockquote>
🔐 <i>Com a conta conectada, canal privado, convite e conteúdo com salvamento bloqueado funcionam normalmente.</i>""",
        "plans": """💎 <b>PLANOS SAVE AÍ</b>
<i>Mais arquivos por dia, sem complicação.</i>
━━━━━━━━━━━━━━
🆓 <b>FREE</b> · grátis
📁 <b>2</b> arquivos por dia

🥉 <b>BRONZE</b> · <b>R$ 9,90/mês</b>
📁 <b>20</b> arquivos por dia

🥈 <b>SILVER</b> · <b>R$ 19,90/mês</b>
📁 <b>100</b> arquivos por dia

👑 <b>GOLD</b> · <b>R$ 39,90/mês</b>
♾️ Arquivos <b>ilimitados</b>
━━━━━━━━━━━━━━
🗓️ Plano pago vale por <b>30 dias</b> e a cota renova todo dia à meia-noite.
👇 <i>Toca num plano pra assinar:</i>""",
        "quota": """⏳ <b>COTA DE HOJE ACABOU</b>
━━━━━━━━━━━━━━
Você já usou os <b>{limite} arquivos</b> de hoje no seu plano. 😕

🌙 A cota renova <b>à meia-noite</b> (horário de Brasília).
🚀 Quer baixar mais hoje? Faz upgrade pra um plano maior:""",
        "error": """😕 <b>NÃO CONSEGUI TRAZER</b>
━━━━━━━━━━━━━━
Pode ser que o número da mensagem não exista, que ela não tenha mídia, ou que a conta conectada não tenha acesso ao canal.

💡 <i>Dica: encaminha a mídia aqui que eu devolvo como arquivo pra salvar.</i>""",
        "support": """🆘 <b>SUPORTE SAVE AÍ</b>
<i>Precisou de ajuda? A gente responde por aqui mesmo.</i>
━━━━━━━━━━━━━━
Manda sua mensagem assim:

<code>/suporte sua mensagem aqui</code>

💬 Descreve o problema com calma — se for sobre um download, cola o link que você tentou usar.""",
        "support_opened": """✅ <b>CHAMADO #{id} ABERTO</b>
━━━━━━━━━━━━━━
A administração foi avisada e responde por aqui. 💬
<i>Enquanto isso, pode continuar usando o bot normalmente.</i>""",
        "private": """🔒 <b>ESSE LINK É PRIVADO</b>
━━━━━━━━━━━━━━
Pra trazer de canal/grupo privado, conecta sua conta primeiro: /login

Depois é só mandar o link de novo. ✅""",
        "protected": """🛡️ <b>CONTEÚDO PROTEGIDO</b>
━━━━━━━━━━━━━━
Esse canal/grupo bloqueou o salvamento. Pra trazer mesmo assim, conecta sua conta: /login

Depois manda o link de novo. ✅""",
        "unavailable": """🚫 <b>FUNÇÃO INDISPONÍVEL</b>
━━━━━━━━━━━━━━
Essa função não faz parte desta versão do Save Aí. 📥""",
        "checkout_missing": """🧾 <b>QUASE LÁ!</b>
━━━━━━━━━━━━━━
O checkout do plano <b>{plano}</b> ainda não foi configurado. 😕

🔖 Sua referência: <code>{referencia}</code>

💬 Chama o suporte aqui embaixo, manda essa referência, que a gente conclui sua assinatura.""",
        "buy_intro": """🛒 <b>ASSINAR {plano}</b>
━━━━━━━━━━━━━━
💎 Plano: <b>{plano}</b>
💰 Valor: <b>R$ {preco}/mês</b>
🗓️ Validade: <b>30 dias</b> após a confirmação
🔖 Referência: <code>{referencia}</code>
━━━━━━━━━━━━━━
👇 <i>Toca no botão pra pagar. Assim que o pagamento for confirmado, seu plano é ativado automaticamente.</i>""",
        "searching": """🔎 <b>Buscando sua mídia…</b> ⏳""",
        "done": """✅ <b>Pronto!</b> 📥 Toca e segura na mídia pra salvar.""",
        "only_id": """🤔 <b>FALTOU O CANAL</b>
━━━━━━━━━━━━━━
Só o número do ID não diz de qual canal é a mídia. 😅

Manda o link completo ou assim:
<code>@canal {id}</code>""",
        "not_found": """🔍 <b>CANAL NÃO ENCONTRADO</b>
━━━━━━━━━━━━━━
Não achei esse canal/grupo. 😕

Confere se o nome está certinho e se a conta conectada tem acesso a ele.""",
        "choose_language": """🌐 <b>IDIOMA</b>
<i>Escolhe o idioma do bot:</i>
━━━━━━━━━━━━━━""",
        "myplan": """👤 <b>MEU PLANO</b>
━━━━━━━━━━━━━━
{emoji} Plano atual: <b>{plano}</b>

📊 Uso de hoje: <b>{usado} de {limite}</b> arquivos
{barra}

🗓️ Validade: <b>{validade}</b>
━━━━━━━━━━━━━━
<i>A cota renova todo dia à meia-noite (horário de Brasília).</i>""",
        "cancelled": """🧹 <b>Limpeza feita!</b> Operações pendentes canceladas: <b>{n}</b>.""",
        "status_empty": """📋 <b>SUAS SOLICITAÇÕES</b>
━━━━━━━━━━━━━━
Você ainda não tem solicitações por aqui. 📭

<i>Manda um link ou encaminha uma mídia pra começar!</i>""",
        "myid": """🪪 <b>SEU ID DO TELEGRAM</b>
━━━━━━━━━━━━━━
<code>{id}</code>

<i>Toca no número pra copiar.</i>""",
        "mt_off": """⚙️ <b>CONTA INDISPONÍVEL</b>
━━━━━━━━━━━━━━
O servidor não tem API_ID/API_HASH configurados, então não dá pra conectar conta.

Manda um link público ou encaminha a mídia que eu resolvo. 📥""",
        "login_phone": """🔐 <b>CONECTAR CONTA</b>
━━━━━━━━━━━━━━
Manda seu número com DDI. Ex:
<code>+5511999998888</code>

⚠️ <i>A sessão fica salva no bot e dá acesso à sua conta. Usa /logout quando quiser revogar.</i>""",
        "login_code": """📩 <b>CÓDIGO ENVIADO</b>
━━━━━━━━━━━━━━
Manda o código que chegou no app. Se tiver espaço, pode mandar com espaço que eu arrumo.""",
        "login_2fa": """🔑 <b>SENHA EM 2 ETAPAS</b>
━━━━━━━━━━━━━━
Sua conta tem verificação em duas etapas. Manda a senha.""",
        "login_ok": """✅ <b>CONTA CONECTADA</b>
━━━━━━━━━━━━━━
Agora manda o link do canal privado ou protegido que eu trago a mídia. 📥""",
        "login_fail": """❌ <b>NÃO DEU</b>
━━━━━━━━━━━━━━
{erro}

Manda /login pra tentar de novo.""",
        "logout_ok": """👋 <b>CONTA DESCONECTADA</b>
━━━━━━━━━━━━━━
A sessão foi revogada. Pra conectar de novo: /login""",
        "session_on": """👤 <b>CONTA CONECTADA</b>
━━━━━━━━━━━━━━
<code>@{username}</code>

Pra desconectar: /logout""",
        "session_off": """👤 <b>SEM CONTA CONECTADA</b>
━━━━━━━━━━━━━━
Pra trazer de canal privado ou protegido: /login""",
        "searching_conta": """🔎 <b>Baixando com a sua conta…</b> ⏳""",
    },
    "en": {
        "menu": """📥 <b>SAVE AÍ</b>
<i>Download photos, videos and files from public, private and save-blocked channels and groups.</i>
━━━━━━━━━━━━━━
<b>How it works:</b> send one of these:

🔗 <b>Message link</b>
<code>https://t.me/channel/123</code>
<code>https://t.me/c/1234567890/123</code>

⌨️ <b>Channel + message number</b>
<code>@channel 123</code>

📤 <b>Forwarded media</b>
Forward the photo or video here and I'll send it back as a file, ready to save.
━━━━━━━━━━━━━━
🔐 <i>Private or protected channels need your account connected. Tap <b>Connect account</b>.</i>""",
        "help": """❓ <b>HELP — SAVE AÍ</b>
<i>Three ways to download, your choice:</i>
━━━━━━━━━━━━━━
🔗 <b>1. Message link</b>
<code>https://t.me/channel/123</code>
<code>https://t.me/c/1234567890/123</code>

⌨️ <b>2. Channel + number</b>
<code>@channel 123</code>

📤 <b>3. Forward the media</b>
Forward it here and I'll return it as a file to save.
━━━━━━━━━━━━━━
<b>Connected account</b>
<blockquote>/login — connect your account
/sessao — show the connected account
/logout — disconnect</blockquote>
<b>Commands</b>
<blockquote>/mypremium — your plan and today's usage
/upgrade — view and subscribe to plans
/language — change language
/status — your requests
/suporte — talk to us
/myid — your Telegram ID</blockquote>
🔐 <i>With an account connected, private channels, invites and save-blocked content work normally.</i>""",
        "plans": """💎 <b>SAVE AÍ PLANS</b>
<i>More files per day, no hassle.</i>
━━━━━━━━━━━━━━
🆓 <b>FREE</b> · free
📁 <b>2</b> files per day

🥉 <b>BRONZE</b> · <b>R$ 9.90/month</b>
📁 <b>20</b> files per day

🥈 <b>SILVER</b> · <b>R$ 19.90/month</b>
📁 <b>100</b> files per day

👑 <b>GOLD</b> · <b>R$ 39.90/month</b>
♾️ <b>Unlimited</b> files
━━━━━━━━━━━━━━
🗓️ Paid plans last <b>30 days</b> and the quota renews daily at midnight.
👇 <i>Tap a plan to subscribe:</i>""",
        "quota": """⏳ <b>TODAY'S QUOTA IS OVER</b>
━━━━━━━━━━━━━━
You've used today's <b>{limite} files</b> on your plan. 😕

🌙 The quota renews <b>at midnight</b> (Brasília time).
🚀 Want more today? Upgrade to a bigger plan:""",
        "error": """😕 <b>COULDN'T FETCH THAT</b>
━━━━━━━━━━━━━━
The message number may not exist, it may have no media, or the connected account may not have access.

💡 <i>Tip: forward the media here and I'll return it as a file to save.</i>""",
        "support": """🆘 <b>SAVE AÍ SUPPORT</b>
<i>Need help? We reply right here.</i>
━━━━━━━━━━━━━━
Send your message like this:

<code>/suporte your message here</code>

💬 Describe the problem — if it's about a download, paste the link you tried.""",
        "support_opened": """✅ <b>TICKET #{id} OPENED</b>
━━━━━━━━━━━━━━
The admin team was notified and will reply here. 💬
<i>Meanwhile, keep using the bot as usual.</i>""",
        "private": """🔒 <b>THAT LINK IS PRIVATE</b>
━━━━━━━━━━━━━━
To fetch from a private channel/group, connect your account first: /login

Then send the link again. ✅""",
        "protected": """🛡️ <b>PROTECTED CONTENT</b>
━━━━━━━━━━━━━━
That channel/group blocked saving. To fetch it anyway, connect your account: /login

Then send the link again. ✅""",
        "unavailable": """🚫 <b>FEATURE UNAVAILABLE</b>
━━━━━━━━━━━━━━
That feature is not part of this version of Save Aí. 📥""",
        "checkout_missing": """🧾 <b>ALMOST THERE!</b>
━━━━━━━━━━━━━━
Checkout for the <b>{plano}</b> plan is not configured yet. 😕

🔖 Your reference: <code>{referencia}</code>

💬 Contact support below with this reference and we'll finish your subscription.""",
        "buy_intro": """🛒 <b>SUBSCRIBE TO {plano}</b>
━━━━━━━━━━━━━━
💎 Plan: <b>{plano}</b>
💰 Price: <b>R$ {preco}/month</b>
🗓️ Valid: <b>30 days</b> after confirmation
🔖 Reference: <code>{referencia}</code>
━━━━━━━━━━━━━━
👇 <i>Tap the button to pay. Once payment is confirmed, your plan activates automatically.</i>""",
        "searching": """🔎 <b>Searching for your media…</b> ⏳""",
        "done": """✅ <b>Done!</b> 📥 Press and hold the media to save it.""",
        "only_id": """🤔 <b>WHICH CHANNEL?</b>
━━━━━━━━━━━━━━
The ID number alone doesn't say which channel it is. 😅

Send the full link or like this:
<code>@channel {id}</code>""",
        "not_found": """🔍 <b>CHANNEL NOT FOUND</b>
━━━━━━━━━━━━━━
I couldn't find that channel/group. 😕

Check the name and that the connected account has access to it.""",
        "choose_language": """🌐 <b>LANGUAGE</b>
<i>Choose the bot language:</i>
━━━━━━━━━━━━━━""",
        "myplan": """👤 <b>MY PLAN</b>
━━━━━━━━━━━━━━
{emoji} Current plan: <b>{plano}</b>

📊 Used today: <b>{usado} of {limite}</b> files
{barra}

🗓️ Valid until: <b>{validade}</b>
━━━━━━━━━━━━━━
<i>The quota renews daily at midnight (Brasília time).</i>""",
        "cancelled": """🧹 <b>Cleaned up!</b> Pending operations cancelled: <b>{n}</b>.""",
        "status_empty": """📋 <b>YOUR REQUESTS</b>
━━━━━━━━━━━━━━
You have no requests yet. 📭

<i>Send a link or forward some media to get started!</i>""",
        "myid": """🪪 <b>YOUR TELEGRAM ID</b>
━━━━━━━━━━━━━━
<code>{id}</code>

<i>Tap the number to copy.</i>""",
        "mt_off": """⚙️ <b>ACCOUNT UNAVAILABLE</b>
━━━━━━━━━━━━━━
The server has no API_ID/API_HASH configured, so accounts can't be connected.""",
        "login_phone": """🔐 <b>CONNECT ACCOUNT</b>
━━━━━━━━━━━━━━
Send your number with country code. Ex:
<code>+5511999998888</code>

⚠️ <i>The session stays on the bot and grants access to your account. Use /logout to revoke.</i>""",
        "login_code": """📩 <b>CODE SENT</b>
━━━━━━━━━━━━━━
Send the code that arrived in the app.""",
        "login_2fa": """🔑 <b>TWO-STEP PASSWORD</b>
━━━━━━━━━━━━━━
Your account has 2FA enabled. Send the password.""",
        "login_ok": """✅ <b>ACCOUNT CONNECTED</b>
━━━━━━━━━━━━━━
Now send the private/protected link and I'll fetch the media. 📥""",
        "login_fail": """❌ <b>FAILED</b>
━━━━━━━━━━━━━━
{erro}

Send /login to try again.""",
        "logout_ok": """👋 <b>ACCOUNT DISCONNECTED</b>
━━━━━━━━━━━━━━
Session revoked. To connect again: /login""",
        "session_on": """👤 <b>ACCOUNT CONNECTED</b>
━━━━━━━━━━━━━━
<code>@{username}</code>

To disconnect: /logout""",
        "session_off": """👤 <b>NO ACCOUNT CONNECTED</b>
━━━━━━━━━━━━━━
To fetch from private or protected channels: /login""",
        "searching_conta": """🔎 <b>Downloading with your account…</b> ⏳""",
    },
    "es": {
        "menu": """📥 <b>SAVE AÍ</b>
<i>Descarga fotos, videos y archivos de canales y grupos públicos, privados y con guardado bloqueado.</i>
━━━━━━━━━━━━━━
<b>¿Cómo funciona?</b> Envía uno de estos:

🔗 <b>Enlace del mensaje</b>
<code>https://t.me/canal/123</code>
<code>https://t.me/c/1234567890/123</code>

⌨️ <b>Canal + número del mensaje</b>
<code>@canal 123</code>

📤 <b>Medio reenviado</b>
Reenvía la foto o el video aquí y te lo devuelvo como archivo, listo para guardar.
━━━━━━━━━━━━━━
🔐 <i>Canal privado o protegido requiere tu cuenta conectada. Toca <b>Conectar cuenta</b>.</i>""",
        "help": """❓ <b>AYUDA — SAVE AÍ</b>
<i>Tres formas de descargar, tú eliges:</i>
━━━━━━━━━━━━━━
🔗 <b>1. Enlace del mensaje</b>
<code>https://t.me/canal/123</code>
<code>https://t.me/c/1234567890/123</code>

⌨️ <b>2. Canal + número</b>
<code>@canal 123</code>

📤 <b>3. Reenviar el medio</b>
Reenvíalo aquí y lo devuelvo como archivo para guardar.
━━━━━━━━━━━━━━
<b>Cuenta conectada</b>
<blockquote>/login — conectar tu cuenta
/sessao — ver la cuenta conectada
/logout — desconectar</blockquote>
<b>Comandos</b>
<blockquote>/mypremium — tu plan y uso de hoy
/upgrade — ver y suscribir planes
/language — cambiar idioma
/status — tus solicitudes
/suporte — hablar con nosotros
/myid — tu ID de Telegram</blockquote>
🔐 <i>Con la cuenta conectada, canal privado, invitación y contenido bloqueado funcionan normalmente.</i>""",
        "plans": """💎 <b>PLANES SAVE AÍ</b>
<i>Más archivos por día, sin complicaciones.</i>
━━━━━━━━━━━━━━
🆓 <b>FREE</b> · gratis
📁 <b>2</b> archivos por día

🥉 <b>BRONZE</b> · <b>R$ 9,90/mes</b>
📁 <b>20</b> archivos por día

🥈 <b>SILVER</b> · <b>R$ 19,90/mes</b>
📁 <b>100</b> archivos por día

👑 <b>GOLD</b> · <b>R$ 39,90/mes</b>
♾️ Archivos <b>ilimitados</b>
━━━━━━━━━━━━━━
🗓️ El plan pago dura <b>30 días</b> y la cuota se renueva cada día a medianoche.
👇 <i>Toca un plan para suscribirte:</i>""",
        "quota": """⏳ <b>CUOTA DE HOY AGOTADA</b>
━━━━━━━━━━━━━━
Ya usaste los <b>{limite} archivos</b> de hoy en tu plan. 😕

🌙 La cuota se renueva <b>a medianoche</b> (hora de Brasilia).
🚀 ¿Quieres más hoy? Mejora a un plan mayor:""",
        "error": """😕 <b>NO PUDE TRAERLO</b>
━━━━━━━━━━━━━━
Puede que el número del mensaje no exista, que no tenga medio, o que la cuenta conectada no tenga acceso.

💡 <i>Consejo: reenvía el medio aquí y lo devuelvo como archivo para guardar.</i>""",
        "support": """🆘 <b>SOPORTE SAVE AÍ</b>
<i>¿Necesitas ayuda? Respondemos por aquí.</i>
━━━━━━━━━━━━━━
Envía tu mensaje así:

<code>/suporte tu mensaje aquí</code>

💬 Describe el problema — si es sobre una descarga, pega el enlace que intentaste.""",
        "support_opened": """✅ <b>TICKET #{id} ABIERTO</b>
━━━━━━━━━━━━━━
La administración fue avisada y responde por aquí. 💬
<i>Mientras tanto, sigue usando el bot normalmente.</i>""",
        "private": """🔒 <b>ESE ENLACE ES PRIVADO</b>
━━━━━━━━━━━━━━
Para traer de canal/grupo privado, conecta tu cuenta primero: /login

Después envía el enlace otra vez. ✅""",
        "protected": """🛡️ <b>CONTENIDO PROTEGIDO</b>
━━━━━━━━━━━━━━
Ese canal/grupo bloqueó el guardado. Para traerlo igual, conecta tu cuenta: /login

Después envía el enlace otra vez. ✅""",
        "unavailable": """🚫 <b>FUNCIÓN NO DISPONIBLE</b>
━━━━━━━━━━━━━━
Esa función no forma parte de esta versión de Save Aí. 📥""",
        "checkout_missing": """🧾 <b>¡CASI LISTO!</b>
━━━━━━━━━━━━━━
El pago del plan <b>{plano}</b> aún no está configurado. 😕

🔖 Tu referencia: <code>{referencia}</code>

💬 Habla con soporte aquí abajo con esa referencia y completamos tu suscripción.""",
        "buy_intro": """🛒 <b>SUSCRIBIR {plano}</b>
━━━━━━━━━━━━━━
💎 Plan: <b>{plano}</b>
💰 Valor: <b>R$ {preco}/mes</b>
🗓️ Validez: <b>30 días</b> tras la confirmación
🔖 Referencia: <code>{referencia}</code>
━━━━━━━━━━━━━━
👇 <i>Toca el botón para pagar. Cuando se confirme el pago, tu plan se activa automáticamente.</i>""",
        "searching": """🔎 <b>Buscando tu medio…</b> ⏳""",
        "done": """✅ <b>¡Listo!</b> 📥 Mantén presionado el medio para guardarlo.""",
        "only_id": """🤔 <b>¿QUÉ CANAL?</b>
━━━━━━━━━━━━━━
Solo el número de ID no dice de qué canal es. 😅

Envía el enlace completo o así:
<code>@canal {id}</code>""",
        "not_found": """🔍 <b>CANAL NO ENCONTRADO</b>
━━━━━━━━━━━━━━
No encontré ese canal/grupo. 😕

Revisa el nombre y que la cuenta conectada tenga acceso.""",
        "choose_language": """🌐 <b>IDIOMA</b>
<i>Elige el idioma del bot:</i>
━━━━━━━━━━━━━━""",
        "myplan": """👤 <b>MI PLAN</b>
━━━━━━━━━━━━━━
{emoji} Plan actual: <b>{plano}</b>

📊 Uso de hoy: <b>{usado} de {limite}</b> archivos
{barra}

🗓️ Validez: <b>{validade}</b>
━━━━━━━━━━━━━━
<i>La cuota se renueva cada día a medianoche (hora de Brasilia).</i>""",
        "cancelled": """🧹 <b>¡Limpieza hecha!</b> Operaciones pendientes canceladas: <b>{n}</b>.""",
        "status_empty": """📋 <b>TUS SOLICITUDES</b>
━━━━━━━━━━━━━━
Aún no tienes solicitudes. 📭

<i>¡Envía un enlace o reenvía un medio para empezar!</i>""",
        "myid": """🪪 <b>TU ID DE TELEGRAM</b>
━━━━━━━━━━━━━━
<code>{id}</code>

<i>Toca el número para copiar.</i>""",
    },
    "it": {
        "menu": """📥 <b>SAVE AÍ</b>
<i>Scarica foto, video e file da canali e gruppi pubblici, privati e con salvataggio bloccato.</i>
━━━━━━━━━━━━━━
<b>Come funziona?</b>

🔗 <b>Link del messaggio</b>
<code>https://t.me/canal/123</code>
<code>https://t.me/c/1234567890/123</code>

⌨️ <b>Canale + numero del messaggio</b>
<code>@canal 123</code>

📤 <b>Media inoltrato</b>
Inoltra qui la foto o il video e te lo rimando come file, pronto da salvare.
━━━━━━━━━━━━━━
🔐 <i>Canale privato o protetto richiede l'account connesso. Tocca <b>Connetti account</b>.</i>""",
        "help": """❓ <b>AIUTO — SAVE AÍ</b>
<i>Tre modi per scaricare, scegli tu:</i>
━━━━━━━━━━━━━━
🔗 <b>1. Link del messaggio</b>
<code>https://t.me/canal/123</code>
<code>https://t.me/c/1234567890/123</code>

⌨️ <b>2. Canale + numero del messaggio</b>
<code>@canal 123</code>

📤 <b>3. Media inoltrato</b>
Inoltralo qui e lo rimando come file da salvare.
━━━━━━━━━━━━━━
<blockquote>/mypremium — il tuo piano e l'uso di oggi
/upgrade — vedere e abbonarsi ai piani
/language — cambiare lingua
/status — le tue richieste
/suporte — parlare con noi
/myid — il tuo ID Telegram</blockquote>
🔐 <i>Con l'account connesso, canale privato, invito e contenuto bloccato funzionano normalmente.</i>""",
        "plans": """💎 <b>PIANI SAVE AÍ</b>
<i>Più file al giorno, senza complicazioni.</i>
━━━━━━━━━━━━━━
🆓 <b>FREE</b> · gratis
📁 <b>2</b> file al giorno

🥉 <b>BRONZE</b> · <b>R$ 9,90/mese</b>
📁 <b>20</b> file al giorno

🥈 <b>SILVER</b> · <b>R$ 19,90/mese</b>
📁 <b>100</b> file al giorno

👑 <b>GOLD</b> · <b>R$ 39,90/mese</b>
♾️ File <b>illimitati</b>
━━━━━━━━━━━━━━
🗓️ Il piano a pagamento dura <b>30 giorni</b> e la quota si rinnova ogni giorno a mezzanotte.
👇 <i>Tocca un piano per abbonarti:</i>""",
        "quota": """⏳ <b>QUOTA DI OGGI FINITA</b>
━━━━━━━━━━━━━━
Hai già usato i <b>{limite} file</b> di oggi del tuo piano. 😕

🌙 La quota si rinnova <b>a mezzanotte</b> (ora di Brasilia).
🚀 Vuoi di più oggi? Passa a un piano più grande:""",
        "error": """😕 <b>NON SONO RIUSCITO A PRENDERLO</b>
━━━━━━━━━━━━━━
Forse il numero del messaggio non esiste, non c'è media, o l'account connesso non ha accesso.

💡 <i>Consiglio: inoltra il media qui e lo rimando come file da salvare.</i>""",
        "support": """🆘 <b>SUPPORTO SAVE AÍ</b>
<i>Ti serve aiuto? Rispondiamo proprio qui.</i>
━━━━━━━━━━━━━━
Invia il tuo messaggio così:

<code>/suporte il tuo messaggio</code>

💬 Descrivi il problema — se riguarda un download, incolla il link che hai provato.""",
        "support_opened": """✅ <b>TICKET #{id} APERTO</b>
━━━━━━━━━━━━━━
L'amministrazione è stata avvisata e risponde qui. 💬
<i>Nel frattempo continua a usare il bot normalmente.</i>""",
        "private": """🔒 <b>QUEL LINK È PRIVATO</b>
━━━━━━━━━━━━━━
Per prendere da canale/gruppo privato, connetti prima il tuo account: /login

Poi invia di nuovo il link. ✅""",
        "protected": """🛡️ <b>CONTENUTO PROTETTO</b>
━━━━━━━━━━━━━━
Quel canale/gruppo ha bloccato il salvataggio. Per prenderlo lo stesso, connetti il tuo account: /login

Poi invia di nuovo il link. ✅""",
        "unavailable": """🚫 <b>FUNZIONE NON DISPONIBILE</b>
━━━━━━━━━━━━━━
Questa funzione non fa parte di questa versione di Save Aí. 📥""",
        "checkout_missing": """🧾 <b>QUASI FATTO!</b>
━━━━━━━━━━━━━━
Il checkout del piano <b>{plano}</b> non è ancora configurato. 😕

🔖 Riferimento: <code>{referencia}</code>

💬 Contatta il supporto qui sotto con questo riferimento e completiamo il tuo abbonamento.""",
        "buy_intro": """🛒 <b>ABBONATI A {plano}</b>
━━━━━━━━━━━━━━
💎 Piano: <b>{plano}</b>
💰 Prezzo: <b>R$ {preco}/mese</b>
🗓️ Validità: <b>30 giorni</b> dopo la conferma
🔖 Riferimento: <code>{referencia}</code>
━━━━━━━━━━━━━━
👇 <i>Tocca il pulsante per pagare. Appena il pagamento è confermato, il piano si attiva automaticamente.</i>""",
        "searching": """🔎 <b>Cerco il tuo media…</b> ⏳""",
        "done": """✅ <b>Fatto!</b> 📥 Tieni premuto il media per salvarlo.""",
        "only_id": """🤔 <b>QUALE CANALE?</b>
━━━━━━━━━━━━━━
Il solo numero ID non dice di quale canale è. 😅

Invia il link completo o così:
<code>@canal {id}</code>""",
        "not_found": """🔍 <b>CANALE NON TROVATO</b>
━━━━━━━━━━━━━━
Non ho trovato quel canale/gruppo. 😕

Controlla il nome e che l'account connesso abbia accesso.""",
        "choose_language": """🌐 <b>LINGUA</b>
<i>Scegli la lingua del bot:</i>
━━━━━━━━━━━━━━""",
        "myplan": """👤 <b>IL MIO PIANO</b>
━━━━━━━━━━━━━━
{emoji} Piano attuale: <b>{plano}</b>

📊 Usati oggi: <b>{usado} di {limite}</b> file
{barra}

🗓️ Valido fino a: <b>{validade}</b>
━━━━━━━━━━━━━━
<i>La quota si rinnova ogni giorno a mezzanotte (ora di Brasilia).</i>""",
        "cancelled": """🧹 <b>Pulizia fatta!</b> Operazioni in attesa annullate: <b>{n}</b>.""",
        "status_empty": """📋 <b>LE TUE RICHIESTE</b>
━━━━━━━━━━━━━━
Non hai ancora richieste. 📭

<i>Invia un link o inoltra un media per iniziare!</i>""",
        "myid": """🪪 <b>IL TUO ID TELEGRAM</b>
━━━━━━━━━━━━━━
<code>{id}</code>

<i>Tocca il numero per copiarlo.</i>""",
    },
    "fr": {
        "menu": """📥 <b>SAVE AÍ</b>
<i>Télécharge photos, vidéos et fichiers de canaux et groupes publics, privés et avec sauvegarde bloquée.</i>
━━━━━━━━━━━━━━
<b>Comment ça marche ?</b>

🔗 <b>Lien du message</b>
<code>https://t.me/canal/123</code>
<code>https://t.me/c/1234567890/123</code>

⌨️ <b>Canal + numéro du message</b>
<code>@canal 123</code>

📤 <b>Média transféré</b>
Transfère la photo ou la vidéo ici et je te la renvoie en fichier, prêt à enregistrer.
━━━━━━━━━━━━━━
🔐 <i>Un canal privé ou protégé exige ton compte connecté. Touche <b>Connecter le compte</b>.</i>""",
        "help": """❓ <b>AIDE — SAVE AÍ</b>
<i>Trois façons de télécharger, à toi de choisir :</i>
━━━━━━━━━━━━━━
🔗 <b>1. Lien du message</b>
<code>https://t.me/canal/123</code>
<code>https://t.me/c/1234567890/123</code>

⌨️ <b>2. Canal + numéro du message</b>
<code>@canal 123</code>

📤 <b>3. Média transféré</b>
Transfère-le ici, je le renvoie en fichier à enregistrer.
━━━━━━━━━━━━━━
<blockquote>/mypremium — ton plan et ton usage du jour
/upgrade — voir et s'abonner aux plans
/language — changer de langue
/status — tes demandes
/suporte — nous parler
/myid — ton ID Telegram</blockquote>
🔐 <i>Avec un compte connecté, canal privé, invitation et contenu bloqué fonctionnent normalement.</i>""",
        "plans": """💎 <b>PLANS SAVE AÍ</b>
<i>Plus de fichiers par jour, sans complication.</i>
━━━━━━━━━━━━━━
🆓 <b>FREE</b> · gratuit
📁 <b>2</b> fichiers par jour

🥉 <b>BRONZE</b> · <b>R$ 9,90/mois</b>
📁 <b>20</b> fichiers par jour

🥈 <b>SILVER</b> · <b>R$ 19,90/mois</b>
📁 <b>100</b> fichiers par jour

👑 <b>GOLD</b> · <b>R$ 39,90/mois</b>
♾️ Fichiers <b>illimités</b>
━━━━━━━━━━━━━━
🗓️ Le plan payant dure <b>30 jours</b> et le quota se renouvelle chaque jour à minuit.
👇 <i>Touche un plan pour t'abonner :</i>""",
        "quota": """⏳ <b>QUOTA DU JOUR ÉPUISÉ</b>
━━━━━━━━━━━━━━
Tu as déjà utilisé les <b>{limite} fichiers</b> du jour de ton plan. 😕

🌙 Le quota se renouvelle <b>à minuit</b> (heure de Brasília).
🚀 Tu en veux plus aujourd'hui ? Passe à un plan supérieur :""",
        "error": """😕 <b>JE N'AI PAS PU LE RÉCUPÉRER</b>
━━━━━━━━━━━━━━
Le numéro du message n'existe peut-être pas, il n'y a pas de média, ou le compte connecté n'a pas accès.

💡 <i>Astuce : transfère le média ici et je le renvoie en fichier à enregistrer.</i>""",
        "support": """🆘 <b>SUPPORT SAVE AÍ</b>
<i>Besoin d'aide ? On répond ici même.</i>
━━━━━━━━━━━━━━
Envoie ton message comme ceci :

<code>/suporte ton message</code>

💬 Décris le problème — si c'est un téléchargement, colle le lien essayé.""",
        "support_opened": """✅ <b>TICKET #{id} OUVERT</b>
━━━━━━━━━━━━━━
L'administration a été prévenue et répond ici. 💬
<i>En attendant, continue d'utiliser le bot normalement.</i>""",
        "private": """🔒 <b>CE LIEN EST PRIVÉ</b>
━━━━━━━━━━━━━━
Pour récupérer depuis un canal/groupe privé, connecte d'abord ton compte : /login

Puis renvoie le lien. ✅""",
        "protected": """🛡️ <b>CONTENU PROTÉGÉ</b>
━━━━━━━━━━━━━━
Ce canal/groupe a bloqué la sauvegarde. Pour le récupérer quand même, connecte ton compte : /login

Puis renvoie le lien. ✅""",
        "unavailable": """🚫 <b>FONCTION INDISPONIBLE</b>
━━━━━━━━━━━━━━
Cette fonction ne fait pas partie de cette version de Save Aí. 📥""",
        "checkout_missing": """🧾 <b>PRESQUE !</b>
━━━━━━━━━━━━━━
Le paiement du plan <b>{plano}</b> n'est pas encore configuré. 😕

🔖 Référence: <code>{referencia}</code>

💬 Contacte le support ci-dessous avec cette référence et on termine ton abonnement.""",
        "buy_intro": """🛒 <b>S'ABONNER À {plano}</b>
━━━━━━━━━━━━━━
💎 Plan: <b>{plano}</b>
💰 Prix: <b>R$ {preco}/mois</b>
🗓️ Validité : <b>30 jours</b> après confirmation
🔖 Référence: <code>{referencia}</code>
━━━━━━━━━━━━━━
👇 <i>Touche le bouton pour payer. Dès le paiement confirmé, ton plan s'active automatiquement.</i>""",
        "searching": """🔎 <b>Recherche de ton média…</b> ⏳""",
        "done": """✅ <b>Prêt !</b> 📥 Appuie longuement sur le média pour l'enregistrer.""",
        "only_id": """🤔 <b>QUEL CANAL ?</b>
━━━━━━━━━━━━━━
Le numéro d'ID seul ne dit pas de quel canal il s'agit. 😅

Envoie le lien complet ou comme ceci :
<code>@canal {id}</code>""",
        "not_found": """🔍 <b>CANAL INTROUVABLE</b>
━━━━━━━━━━━━━━
Je n'ai pas trouvé ce canal/groupe. 😕

Vérifie le nom et que le compte connecté y a accès.""",
        "choose_language": """🌐 <b>LANGUE</b>
<i>Choisis la langue du bot :</i>
━━━━━━━━━━━━━━""",
        "myplan": """👤 <b>MON PLAN</b>
━━━━━━━━━━━━━━
{emoji} Plan actuel: <b>{plano}</b>

📊 Utilisés aujourd'hui : <b>{usado} sur {limite}</b> fichiers
{barra}

🗓️ Valide jusqu'au: <b>{validade}</b>
━━━━━━━━━━━━━━
<i>Le quota se renouvelle chaque jour à minuit (heure de Brasília).</i>""",
        "cancelled": """🧹 <b>Nettoyage fait !</b> Opérations en attente annulées : <b>{n}</b>.""",
        "status_empty": """📋 <b>TES DEMANDES</b>
━━━━━━━━━━━━━━
Tu n'as pas encore de demandes. 📭

<i>Envoie un lien ou transfère un média pour commencer !</i>""",
        "myid": """🪪 <b>TON ID TELEGRAM</b>
━━━━━━━━━━━━━━
<code>{id}</code>

<i>Touche le numéro pour le copier.</i>""",
    },
    "de": {
        "menu": """📥 <b>SAVE AÍ</b>
<i>Lade Fotos, Videos und Dateien aus öffentlichen, privaten und speichergeschützten Kanälen und Gruppen.</i>
━━━━━━━━━━━━━━
<b>So geht's:</b>

🔗 <b>Nachrichten-Link</b>
<code>https://t.me/canal/123</code>
<code>https://t.me/c/1234567890/123</code>

⌨️ <b>Kanal + Nachrichtennummer</b>
<code>@canal 123</code>

📤 <b>Weitergeleitete Medien</b>
Leite Foto oder Video hier weiter, ich schicke es als Datei zum Speichern zurück.
━━━━━━━━━━━━━━
🔐 <i>Privater oder geschützter Kanal braucht dein verbundenes Konto. Tippe <b>Konto verbinden</b>.</i>""",
        "help": """❓ <b>HILFE — SAVE AÍ</b>
<i>Drei Wege zum Download, du entscheidest:</i>
━━━━━━━━━━━━━━
🔗 <b>1. Nachrichten-Link</b>
<code>https://t.me/canal/123</code>
<code>https://t.me/c/1234567890/123</code>

⌨️ <b>2. Kanal + Nachrichtennummer</b>
<code>@canal 123</code>

📤 <b>3. Weitergeleitete Medien</b>
Hier weiterleiten, ich schicke es als Datei zurück.
━━━━━━━━━━━━━━
<blockquote>/mypremium — dein Plan und heutige Nutzung
/upgrade — Pläne ansehen und abonnieren
/language — Sprache wechseln
/status — deine Anfragen
/suporte — mit uns sprechen
/myid — deine Telegram-ID</blockquote>
🔐 <i>Mit verbundenem Konto funktionieren privater Kanal, Einladung und geschützte Inhalte normal.</i>""",
        "plans": """💎 <b>SAVE-AÍ-PLÄNE</b>
<i>Mehr Dateien pro Tag, ohne Umstände.</i>
━━━━━━━━━━━━━━
🆓 <b>FREE</b> · kostenlos
📁 <b>2</b> Dateien pro Tag

🥉 <b>BRONZE</b> · <b>R$ 9,90/Monat</b>
📁 <b>20</b> Dateien pro Tag

🥈 <b>SILVER</b> · <b>R$ 19,90/Monat</b>
📁 <b>100</b> Dateien pro Tag

👑 <b>GOLD</b> · <b>R$ 39,90/Monat</b>
♾️ <b>Unbegrenzte</b> Dateien
━━━━━━━━━━━━━━
🗓️ Bezahlte Pläne gelten <b>30 Tage</b>, das Limit erneuert sich täglich um Mitternacht.
👇 <i>Tippe auf einen Plan zum Abonnieren:</i>""",
        "quota": """⏳ <b>TAGESLIMIT ERREICHT</b>
━━━━━━━━━━━━━━
Du hast die <b>{limite} Dateien</b> von heute in deinem Plan schon genutzt. 😕

🌙 Das Limit erneuert sich <b>um Mitternacht</b> (Brasília-Zeit).
🚀 Mehr für heute? Upgrade auf einen größeren Plan:""",
        "error": """😕 <b>KONNTE ICH NICHT HOLEN</b>
━━━━━━━━━━━━━━
Vielleicht gibt es die Nachrichtennummer nicht, es gibt keine Medien, oder das verbundene Konto hat keinen Zugang.

💡 <i>Tipp: Leite die Medien hier weiter, ich schicke sie als Datei zurück.</i>""",
        "support": """🆘 <b>SAVE-AÍ-SUPPORT</b>
<i>Brauchst du Hilfe? Wir antworten direkt hier.</i>
━━━━━━━━━━━━━━
Schick deine Nachricht so:

<code>/suporte deine Nachricht</code>

💬 Beschreib das Problem — bei einem Download füge den versuchten Link ein.""",
        "support_opened": """✅ <b>TICKET #{id} GEÖFFNET</b>
━━━━━━━━━━━━━━
Die Verwaltung wurde benachrichtigt und antwortet hier. 💬
<i>Nutze den Bot inzwischen ganz normal weiter.</i>""",
        "private": """🔒 <b>DIESER LINK IST PRIVAT</b>
━━━━━━━━━━━━━━
Um aus einem privaten Kanal/einer Gruppe zu holen, verbinde zuerst dein Konto: /login

Dann schick den Link erneut. ✅""",
        "protected": """🛡️ <b>GESCHÜTZTE INHALTE</b>
━━━━━━━━━━━━━━
Dieser Kanal/diese Gruppe hat das Speichern blockiert. Um es trotzdem zu holen, verbinde dein Konto: /login

Dann schick den Link erneut. ✅""",
        "unavailable": """🚫 <b>FUNKTION NICHT VERFÜGBAR</b>
━━━━━━━━━━━━━━
Diese Funktion ist nicht Teil dieser Save-Aí-Version. 📥""",
        "checkout_missing": """🧾 <b>FAST GESCHAFFT!</b>
━━━━━━━━━━━━━━
Der Checkout für den Plan <b>{plano}</b> ist noch nicht eingerichtet. 😕

🔖 Referenz: <code>{referencia}</code>

💬 Schreib dem Support unten mit dieser Referenz, wir schließen dein Abo ab.""",
        "buy_intro": """🛒 <b>{plano} ABONNIEREN</b>
━━━━━━━━━━━━━━
💎 Plan: <b>{plano}</b>
💰 Preis: <b>R$ {preco}/Monat</b>
🗓️ Gültig: <b>30 Tage</b> nach Bestätigung
🔖 Referenz: <code>{referencia}</code>
━━━━━━━━━━━━━━
👇 <i>Tippe auf den Button zum Zahlen. Nach bestätigter Zahlung aktiviert sich dein Plan automatisch.</i>""",
        "searching": """🔎 <b>Suche deine Medien…</b> ⏳""",
        "done": """✅ <b>Fertig!</b> 📥 Medien gedrückt halten, um zu speichern.""",
        "only_id": """🤔 <b>WELCHER KANAL?</b>
━━━━━━━━━━━━━━
Die ID-Nummer allein sagt nicht, welcher Kanal es ist. 😅

Schick den ganzen Link oder so:
<code>@canal {id}</code>""",
        "not_found": """🔍 <b>KANAL NICHT GEFUNDEN</b>
━━━━━━━━━━━━━━
Diesen Kanal/diese Gruppe habe ich nicht gefunden. 😕

Prüfe den Namen und ob das verbundene Konto Zugang hat.""",
        "choose_language": """🌐 <b>SPRACHE</b>
<i>Wähle die Bot-Sprache:</i>
━━━━━━━━━━━━━━""",
        "myplan": """👤 <b>MEIN PLAN</b>
━━━━━━━━━━━━━━
{emoji} Aktueller Plan: <b>{plano}</b>

📊 Heute genutzt: <b>{usado} von {limite}</b> Dateien
{barra}

🗓️ Gültig bis: <b>{validade}</b>
━━━━━━━━━━━━━━
<i>Das Limit erneuert sich täglich um Mitternacht (Brasília-Zeit).</i>""",
        "cancelled": """🧹 <b>Aufgeräumt!</b> Ausstehende Vorgänge abgebrochen: <b>{n}</b>.""",
        "status_empty": """📋 <b>DEINE ANFRAGEN</b>
━━━━━━━━━━━━━━
Du hast noch keine Anfragen. 📭

<i>Schick einen Link oder leite Medien weiter, um zu starten!</i>""",
        "myid": """🪪 <b>DEINE TELEGRAM-ID</b>
━━━━━━━━━━━━━━
<code>{id}</code>

<i>Tippe auf die Nummer zum Kopieren.</i>""",
    },
    "ru": {
        "menu": """📥 <b>SAVE AÍ</b>
<i>Скачивай фото, видео и файлы из публичных, частных и защищённых от сохранения каналов и групп.</i>
━━━━━━━━━━━━━━
<b>Как это работает?</b>

🔗 <b>Ссылка на сообщение</b>
<code>https://t.me/canal/123</code>
<code>https://t.me/c/1234567890/123</code>

⌨️ <b>Канал + номер сообщения</b>
<code>@canal 123</code>

📤 <b>Пересланное медиа</b>
Перешли фото или видео сюда — верну его файлом, готовым к сохранению.
━━━━━━━━━━━━━━
🔐 <i>Частный или защищённый канал требует подключённого аккаунта. Нажми <b>Подключить аккаунт</b>.</i>""",
        "help": """❓ <b>ПОМОЩЬ — SAVE AÍ</b>
<i>Три способа скачать, выбирай:</i>
━━━━━━━━━━━━━━
🔗 <b>1. Ссылка на сообщение</b>
<code>https://t.me/canal/123</code>
<code>https://t.me/c/1234567890/123</code>

⌨️ <b>2. Канал + номер сообщения</b>
<code>@canal 123</code>

📤 <b>3. Пересланное медиа</b>
Перешли сюда — верну файлом для сохранения.
━━━━━━━━━━━━━━
<blockquote>/mypremium — твой план и использование сегодня
/upgrade — посмотреть и оформить планы
/language — сменить язык
/status — твои запросы
/suporte — написать нам
/myid — твой ID Telegram</blockquote>
🔐 <i>С подключённым аккаунтом частный канал, приглашение и защищённый контент работают нормально.</i>""",
        "plans": """💎 <b>ПЛАНЫ SAVE AÍ</b>
<i>Больше файлов в день, без сложностей.</i>
━━━━━━━━━━━━━━
🆓 <b>FREE</b> · бесплатно
📁 <b>2</b> файлов в день

🥉 <b>BRONZE</b> · <b>R$ 9,90/месяц</b>
📁 <b>20</b> файлов в день

🥈 <b>SILVER</b> · <b>R$ 19,90/месяц</b>
📁 <b>100</b> файлов в день

👑 <b>GOLD</b> · <b>R$ 39,90/месяц</b>
♾️ <b>Безлимитные</b> файлы
━━━━━━━━━━━━━━
🗓️ Платный план действует <b>30 дней</b>, лимит обновляется каждый день в полночь.
👇 <i>Нажми на план, чтобы оформить:</i>""",
        "quota": """⏳ <b>ДНЕВНОЙ ЛИМИТ ИСЧЕРПАН</b>
━━━━━━━━━━━━━━
Ты уже использовал сегодняшние <b>{limite} файлов</b> своего плана. 😕

🌙 Лимит обновится <b>в полночь</b> (время Бразилиа).
🚀 Хочешь больше сегодня? Перейди на план побольше:""",
        "error": """😕 <b>НЕ УДАЛОСЬ ПОЛУЧИТЬ</b>
━━━━━━━━━━━━━━
Возможно, номера сообщения не существует, медиа нет, или у подключённого аккаунта нет доступа.

💡 <i>Совет: перешли медиа сюда — верну его файлом для сохранения.</i>""",
        "support": """🆘 <b>ПОДДЕРЖКА SAVE AÍ</b>
<i>Нужна помощь? Отвечаем прямо здесь.</i>
━━━━━━━━━━━━━━
Отправь сообщение так:

<code>/suporte твоё сообщение</code>

💬 Опиши проблему — если про скачивание, вставь ссылку, которую пробовал.""",
        "support_opened": """✅ <b>ОБРАЩЕНИЕ #{id} ОТКРЫТО</b>
━━━━━━━━━━━━━━
Администрация уведомлена и ответит здесь. 💬
<i>А пока продолжай пользоваться ботом как обычно.</i>""",
        "private": """🔒 <b>ЭТА ССЫЛКА ЧАСТНАЯ</b>
━━━━━━━━━━━━━━
Чтобы получить из частного канала/группы, сначала подключи аккаунт: /login

Потом пришли ссылку снова. ✅""",
        "protected": """🛡️ <b>ЗАЩИЩЁННЫЙ КОНТЕНТ</b>
━━━━━━━━━━━━━━
В этом канале/группе запрещено сохранение. Чтобы получить всё равно, подключи аккаунт: /login

Потом пришли ссылку снова. ✅""",
        "unavailable": """🚫 <b>ФУНКЦИЯ НЕДОСТУПНА</b>
━━━━━━━━━━━━━━
Эта функция не входит в эту версию Save Aí. 📥""",
        "checkout_missing": """🧾 <b>ПОЧТИ ГОТОВО!</b>
━━━━━━━━━━━━━━
Оплата плана <b>{plano}</b> ещё не настроена. 😕

🔖 Код: <code>{referencia}</code>

💬 Напиши в поддержку ниже с этим кодом — завершим твою подписку.""",
        "buy_intro": """🛒 <b>ОФОРМИТЬ {plano}</b>
━━━━━━━━━━━━━━
💎 План: <b>{plano}</b>
💰 Цена: <b>R$ {preco}/месяц</b>
🗓️ Срок: <b>30 дней</b> после подтверждения
🔖 Код: <code>{referencia}</code>
━━━━━━━━━━━━━━
👇 <i>Нажми кнопку для оплаты. После подтверждения оплаты план активируется автоматически.</i>""",
        "searching": """🔎 <b>Ищу твоё медиа…</b> ⏳""",
        "done": """✅ <b>Готово!</b> 📥 Нажми и держи медиа, чтобы сохранить.""",
        "only_id": """🤔 <b>КАКОЙ КАНАЛ?</b>
━━━━━━━━━━━━━━
Один номер ID не говорит, какой это канал. 😅

Пришли полную ссылку или так:
<code>@canal {id}</code>""",
        "not_found": """🔍 <b>КАНАЛ НЕ НАЙДЕН</b>
━━━━━━━━━━━━━━
Не нашёл этот канал/группу. 😕

Проверь название и что у подключённого аккаунта есть доступ.""",
        "choose_language": """🌐 <b>ЯЗЫК</b>
<i>Выбери язык бота:</i>
━━━━━━━━━━━━━━""",
        "myplan": """👤 <b>МОЙ ПЛАН</b>
━━━━━━━━━━━━━━
{emoji} Текущий план: <b>{plano}</b>

📊 Использовано сегодня: <b>{usado} из {limite}</b> файлов
{barra}

🗓️ Действует до: <b>{validade}</b>
━━━━━━━━━━━━━━
<i>Лимит обновляется каждый день в полночь (время Бразилиа).</i>""",
        "cancelled": """🧹 <b>Готово!</b> Отменено ожидающих операций: <b>{n}</b>.""",
        "status_empty": """📋 <b>ТВОИ ЗАПРОСЫ</b>
━━━━━━━━━━━━━━
У тебя пока нет запросов. 📭

<i>Пришли ссылку или перешли медиа, чтобы начать!</i>""",
        "myid": """🪪 <b>ТВОЙ ID TELEGRAM</b>
━━━━━━━━━━━━━━
<code>{id}</code>

<i>Нажми на номер, чтобы скопировать.</i>""",
    },
    "ja": {
        "menu": """📥 <b>SAVE AÍ</b>
<i>公開・非公開・保存ブロック中のチャンネルやグループの写真・動画・ファイルを、Telegramを離れずにここでダウンロード。</i>
━━━━━━━━━━━━━━
<b>使い方は？</b>

🔗 <b>メッセージのリンク</b>
<code>https://t.me/canal/123</code>
<code>https://t.me/c/1234567890/123</code>

⌨️ <b>チャンネル＋メッセージ番号</b>
<code>@canal 123</code>

📤 <b>転送したメディア</b>
写真や動画をここに転送してください。保存できるファイルで返します。
━━━━━━━━━━━━━━
🔐 <i>非公開・保護チャンネルはアカウント接続が必要です。<b>アカウントを接続</b>をタップ。</i>""",
        "help": """❓ <b>ヘルプ — SAVE AÍ</b>
<i>ダウンロード方法は3つ：</i>
━━━━━━━━━━━━━━
🔗 <b>1. メッセージのリンク</b>
<code>https://t.me/canal/123</code>
<code>https://t.me/c/1234567890/123</code>

⌨️ <b>2. チャンネル＋メッセージ番号</b>
<code>@canal 123</code>

📤 <b>3. 転送したメディア</b>
ここに転送すれば、保存できるファイルで返します。
━━━━━━━━━━━━━━
<blockquote>/mypremium — プランと今日の使用量
/upgrade — プラン一覧と登録
/language — 言語を変更
/status — リクエスト一覧
/suporte — サポートへ連絡
/myid — あなたのTelegram ID</blockquote>
🔐 <i>アカウント接続中は、非公開チャンネル・招待・保護コンテンツも通常どおり動きます。</i>""",
        "plans": """💎 <b>SAVE AÍ プラン</b>
<i>1日に使えるファイルがもっと増えます。</i>
━━━━━━━━━━━━━━
🆓 <b>FREE</b> · 無料
📁 1日 <b>2</b> ファイル

🥉 <b>BRONZE</b> · <b>R$ 9,90/月</b>
📁 1日 <b>20</b> ファイル

🥈 <b>SILVER</b> · <b>R$ 19,90/月</b>
📁 1日 <b>100</b> ファイル

👑 <b>GOLD</b> · <b>R$ 39,90/月</b>
♾️ ファイル<b>無制限</b>
━━━━━━━━━━━━━━
🗓️ 有料プランは<b>30日間</b>有効で、上限は毎日深夜0時に更新されます。
👇 <i>プランをタップして登録：</i>""",
        "quota": """⏳ <b>今日の上限に達しました</b>
━━━━━━━━━━━━━━
今日のプラン上限 <b>{limite} ファイル</b>を使い切りました。😕

🌙 上限は<b>深夜0時</b>（ブラジリア時間）に更新されます。
🚀 今日もっと使いたい？上位プランへ：""",
        "error": """😕 <b>取得できませんでした</b>
━━━━━━━━━━━━━━
メッセージ番号が存在しない、メディアがない、または接続中のアカウントにアクセス権がない可能性があります。

💡 <i>ヒント：メディアをここに転送すれば、保存できるファイルで返します。</i>""",
        "support": """🆘 <b>SAVE AÍ サポート</b>
<i>お困りですか？ここで返信します。</i>
━━━━━━━━━━━━━━
次のように送ってください：

<code>/suporte メッセージ</code>

💬 問題を説明してください。ダウンロードの場合は、試したリンクを貼ってください。""",
        "support_opened": """✅ <b>チケット #{id} を開きました</b>
━━━━━━━━━━━━━━
管理者に通知済みです。ここで返信します。💬
<i>その間も通常通り使えます。</i>""",
        "private": """🔒 <b>そのリンクは非公開です</b>
━━━━━━━━━━━━━━
非公開チャンネル/グループから取得するには、先にアカウントを接続してください：/login

その後もう一度リンクを送ってください。✅""",
        "protected": """🛡️ <b>保護されたコンテンツ</b>
━━━━━━━━━━━━━━
そのチャンネル/グループは保存がブロックされています。それでも取得するには、アカウントを接続してください：/login

その後もう一度リンクを送ってください。✅""",
        "unavailable": """🚫 <b>利用できない機能</b>
━━━━━━━━━━━━━━
この機能はこのバージョンの Save Aí にはありません。📥""",
        "checkout_missing": """🧾 <b>あと少し！</b>
━━━━━━━━━━━━━━
{plano} プランの決済はまだ設定されていません。😕

🔖 参照コード: <code>{referencia}</code>

💬 下のサポートにこのコードを送ってください。登録を完了します。""",
        "buy_intro": """🛒 <b>{plano} に登録</b>
━━━━━━━━━━━━━━
💎 プラン: <b>{plano}</b>
💰 料金: <b>R$ {preco}/月</b>
🗓️ 有効期間：確認後<b>30日間</b>
🔖 参照コード: <code>{referencia}</code>
━━━━━━━━━━━━━━
👇 <i>ボタンをタップして支払ってください。支払い確認後、プランが自動で有効になります。</i>""",
        "searching": """🔎 <b>メディアを検索中…</b> ⏳""",
        "done": """✅ <b>完了！</b> 📥 メディアを長押しして保存してください。""",
        "only_id": """🤔 <b>どのチャンネル？</b>
━━━━━━━━━━━━━━
ID番号だけではチャンネルが分かりません。😅

完全なリンクか、次のように送ってください：
<code>@canal {id}</code>""",
        "not_found": """🔍 <b>チャンネルが見つかりません</b>
━━━━━━━━━━━━━━
そのチャンネル/グループが見つかりません。😕

名前と、接続中のアカウントにアクセス権があるかを確認してください。""",
        "choose_language": """🌐 <b>言語</b>
<i>ボットの言語を選んでください：</i>
━━━━━━━━━━━━━━""",
        "myplan": """👤 <b>マイプラン</b>
━━━━━━━━━━━━━━
{emoji} 現在のプラン: <b>{plano}</b>

📊 今日の使用：<b>{usado} / {limite}</b> ファイル
{barra}

🗓️ 有効期限: <b>{validade}</b>
━━━━━━━━━━━━━━
<i>上限は毎日深夜0時（ブラジリア時間）に更新されます。</i>""",
        "cancelled": """🧹 <b>完了！</b>保留中の操作をキャンセルしました：<b>{n}</b>。""",
        "status_empty": """📋 <b>リクエスト一覧</b>
━━━━━━━━━━━━━━
まだリクエストがありません。📭

<i>リンクを送るか、メディアを転送して始めましょう！</i>""",
        "myid": """🪪 <b>あなたのTELEGRAM ID</b>
━━━━━━━━━━━━━━
<code>{id}</code>

<i>番号をタップしてコピー。</i>""",
    },
    "zh": {
        "menu": """📥 <b>SAVE AÍ</b>
<i>直接在这里下载公开、私人和禁止保存的频道和群组的照片、视频和文件。</i>
━━━━━━━━━━━━━━
<b>怎么用？</b>

🔗 <b>消息链接</b>
<code>https://t.me/canal/123</code>
<code>https://t.me/c/1234567890/123</code>

⌨️ <b>频道＋消息编号</b>
<code>@canal 123</code>

📤 <b>转发的媒体</b>
把照片或视频转发到这里，我会以可保存的文件形式返回。
━━━━━━━━━━━━━━
🔐 <i>私人或受保护的频道需要连接账户。点<b>连接账户</b>。</i>""",
        "help": """❓ <b>帮助 — SAVE AÍ</b>
<i>三种下载方式，任你选：</i>
━━━━━━━━━━━━━━
🔗 <b>1. 消息链接</b>
<code>https://t.me/canal/123</code>
<code>https://t.me/c/1234567890/123</code>

⌨️ <b>2. 频道＋消息编号</b>
<code>@canal 123</code>

📤 <b>3. 转发的媒体</b>
转发到这里，我以可保存的文件返回。
━━━━━━━━━━━━━━
<blockquote>/mypremium — 你的套餐和今日用量
/upgrade — 查看并订阅套餐
/language — 更换语言
/status — 你的请求
/suporte — 联系我们
/myid — 你的 Telegram ID</blockquote>
🔐 <i>连接账户后，私人频道、邀请链接和受保护内容都能正常使用。</i>""",
        "plans": """💎 <b>SAVE AÍ 套餐</b>
<i>每天更多文件，简单无忧。</i>
━━━━━━━━━━━━━━
🆓 <b>FREE</b> · 免费
📁 每天 <b>2</b> 个文件

🥉 <b>BRONZE</b> · <b>R$ 9,90/月</b>
📁 每天 <b>20</b> 个文件

🥈 <b>SILVER</b> · <b>R$ 19,90/月</b>
📁 每天 <b>100</b> 个文件

👑 <b>GOLD</b> · <b>R$ 39,90/月</b>
♾️ <b>无限</b>文件
━━━━━━━━━━━━━━
🗓️ 付费套餐有效期<b>30天</b>，额度每天午夜刷新。
👇 <i>点一个套餐订阅：</i>""",
        "quota": """⏳ <b>今日额度已用完</b>
━━━━━━━━━━━━━━
你已用完套餐今天的 <b>{limite} 个文件</b>。😕

🌙 额度在<b>午夜</b>（巴西利亚时间）刷新。
🚀 今天想下更多？升级到更大的套餐：""",
        "error": """😕 <b>无法获取</b>
━━━━━━━━━━━━━━
可能是消息编号不存在、没有媒体，或连接的账户没有访问权限。

💡 <i>提示：把媒体转发到这里，我会以可保存的文件返回。</i>""",
        "support": """🆘 <b>SAVE AÍ 支持</b>
<i>需要帮助？我们就在这里回复。</i>
━━━━━━━━━━━━━━
这样发送你的消息：

<code>/suporte 你的消息</code>

💬 描述一下问题——如果是下载问题，贴上你试过的链接。""",
        "support_opened": """✅ <b>工单 #{id} 已创建</b>
━━━━━━━━━━━━━━
管理员已收到通知，会在这里回复。💬
<i>同时你可以照常使用机器人。</i>""",
        "private": """🔒 <b>该链接是私人的</b>
━━━━━━━━━━━━━━
要从私人频道/群组获取，请先连接你的账户：/login

然后再发一次链接。✅""",
        "protected": """🛡️ <b>受保护的内容</b>
━━━━━━━━━━━━━━
该频道/群组禁止保存。仍要获取，请连接你的账户：/login

然后再发一次链接。✅""",
        "unavailable": """🚫 <b>功能不可用</b>
━━━━━━━━━━━━━━
此功能不属于此版本的 Save Aí。📥""",
        "checkout_missing": """🧾 <b>就差一点！</b>
━━━━━━━━━━━━━━
{plano} 套餐的付款尚未配置。😕

🔖 参考码: <code>{referencia}</code>

💬 把这个参考码发给下方支持，我们帮你完成订阅。""",
        "buy_intro": """🛒 <b>订阅 {plano}</b>
━━━━━━━━━━━━━━
💎 套餐: <b>{plano}</b>
💰 价格: <b>R$ {preco}/月</b>
🗓️ 有效期：确认后<b>30天</b>
🔖 参考码: <code>{referencia}</code>
━━━━━━━━━━━━━━
👇 <i>点按钮付款。付款确认后，套餐会自动激活。</i>""",
        "searching": """🔎 <b>正在查找你的媒体…</b> ⏳""",
        "done": """✅ <b>完成！</b> 📥 长按媒体即可保存。""",
        "only_id": """🤔 <b>是哪个频道？</b>
━━━━━━━━━━━━━━
只有ID号码无法知道是哪个频道。😅

发送完整链接，或这样：
<code>@canal {id}</code>""",
        "not_found": """🔍 <b>找不到频道</b>
━━━━━━━━━━━━━━
找不到该频道/群组。😕

检查名称以及连接的账户是否有权限。""",
        "choose_language": """🌐 <b>语言</b>
<i>选择机器人语言：</i>
━━━━━━━━━━━━━━""",
        "myplan": """👤 <b>我的套餐</b>
━━━━━━━━━━━━━━
{emoji} 当前套餐: <b>{plano}</b>

📊 今日已用：<b>{usado} / {limite}</b> 个文件
{barra}

🗓️ 有效期至: <b>{validade}</b>
━━━━━━━━━━━━━━
<i>额度每天午夜（巴西利亚时间）刷新。</i>""",
        "cancelled": """🧹 <b>清理完成！</b>已取消待处理操作：<b>{n}</b>。""",
        "status_empty": """📋 <b>你的请求</b>
━━━━━━━━━━━━━━
你还没有任何请求。📭

<i>发送链接或转发媒体开始吧！</i>""",
        "myid": """🪪 <b>你的 TELEGRAM ID</b>
━━━━━━━━━━━━━━
<code>{id}</code>

<i>点号码即可复制。</i>""",
    },
    "th": {
        "menu": """📥 <b>SAVE AÍ</b>
<i>ดาวน์โหลดรูป วิดีโอ และไฟล์จากช่องและกลุ่มสาธารณะ ส่วนตัว และที่บล็อกการบันทึก</i>
━━━━━━━━━━━━━━
<b>ใช้ยังไง?</b>

🔗 <b>ลิงก์ข้อความ</b>
<code>https://t.me/canal/123</code>
<code>https://t.me/c/1234567890/123</code>

⌨️ <b>ช่อง + เลขข้อความ</b>
<code>@canal 123</code>

📤 <b>สื่อที่ส่งต่อ</b>
ส่งต่อรูปหรือวิดีโอมาที่นี่ แล้วฉันจะส่งกลับเป็นไฟล์พร้อมบันทึก
━━━━━━━━━━━━━━
🔐 <i>ช่องส่วนตัวหรือที่ป้องกันไว้ต้องเชื่อมบัญชี แตะ <b>เชื่อมบัญชี</b></i>""",
        "help": """❓ <b>ช่วยเหลือ — SAVE AÍ</b>
<i>ดาวน์โหลดได้ 3 วิธี เลือกเลย:</i>
━━━━━━━━━━━━━━
🔗 <b>1. ลิงก์ข้อความ</b>
<code>https://t.me/canal/123</code>
<code>https://t.me/c/1234567890/123</code>

⌨️ <b>2. ช่อง + เลขข้อความ</b>
<code>@canal 123</code>

📤 <b>3. สื่อที่ส่งต่อ</b>
ส่งต่อมาที่นี่ ฉันจะส่งกลับเป็นไฟล์ให้บันทึก
━━━━━━━━━━━━━━
<blockquote>/mypremium — แพ็กเกจและการใช้วันนี้ของคุณ
/upgrade — ดูและสมัครแพ็กเกจ
/language — เปลี่ยนภาษา
/status — คำขอของคุณ
/suporte — คุยกับเรา
/myid — ID Telegram ของคุณ</blockquote>
🔐 <i>เมื่อเชื่อมบัญชีแล้ว ช่องส่วนตัว คำเชิญ และเนื้อหาที่ป้องกันไว้จะใช้ได้ตามปกติ</i>""",
        "plans": """💎 <b>แพ็กเกจ SAVE AÍ</b>
<i>ไฟล์ต่อวันมากขึ้น ไม่ยุ่งยาก</i>
━━━━━━━━━━━━━━
🆓 <b>FREE</b> · ฟรี
📁 <b>2</b> ไฟล์ต่อวัน

🥉 <b>BRONZE</b> · <b>R$ 9,90/เดือน</b>
📁 <b>20</b> ไฟล์ต่อวัน

🥈 <b>SILVER</b> · <b>R$ 19,90/เดือน</b>
📁 <b>100</b> ไฟล์ต่อวัน

👑 <b>GOLD</b> · <b>R$ 39,90/เดือน</b>
♾️ ไฟล์<b>ไม่จำกัด</b>
━━━━━━━━━━━━━━
🗓️ แพ็กเกจแบบจ่ายใช้ได้ <b>30 วัน</b> และโควตารีเซ็ตทุกวันตอนเที่ยงคืน
👇 <i>แตะแพ็กเกจเพื่อสมัคร:</i>""",
        "quota": """⏳ <b>โควตาวันนี้หมดแล้ว</b>
━━━━━━━━━━━━━━
คุณใช้ <b>{limite} ไฟล์</b>ของวันนี้ในแพ็กเกจหมดแล้ว 😕

🌙 โควตาจะรีเซ็ต<b>ตอนเที่ยงคืน</b> (เวลาบราซิเลีย)
🚀 อยากได้เพิ่มวันนี้? อัปเกรดเป็นแพ็กเกจใหญ่กว่า:""",
        "error": """😕 <b>ดึงไม่ได้</b>
━━━━━━━━━━━━━━
เลขข้อความอาจไม่มีอยู่ ไม่มีสื่อ หรือบัญชีที่เชื่อมไม่มีสิทธิ์เข้าถึง

💡 <i>เคล็ดลับ: ส่งต่อสื่อมาที่นี่ แล้วฉันจะส่งกลับเป็นไฟล์ให้บันทึก</i>""",
        "support": """🆘 <b>ฝ่ายสนับสนุน SAVE AÍ</b>
<i>ต้องการความช่วยเหลือ? เราตอบที่นี่เลย</i>
━━━━━━━━━━━━━━
ส่งข้อความของคุณแบบนี้:

<code>/suporte ข้อความของคุณ</code>

💬 อธิบายปัญหา — ถ้าเกี่ยวกับการดาวน์โหลด วางลิงก์ที่ลองใช้มาด้วย""",
        "support_opened": """✅ <b>เปิดเคส #{id} แล้ว</b>
━━━━━━━━━━━━━━
แจ้งผู้ดูแลแล้ว จะตอบที่นี่ 💬
<i>ระหว่างนี้ใช้บอทต่อได้ตามปกติ</i>""",
        "private": """🔒 <b>ลิงก์นั้นเป็นส่วนตัว</b>
━━━━━━━━━━━━━━
จะดึงจากช่อง/กลุ่มส่วนตัว ต้องเชื่อมบัญชีก่อน: /login

แล้วส่งลิงก์มาอีกครั้ง ✅""",
        "protected": """🛡️ <b>เนื้อหาที่ป้องกันไว้</b>
━━━━━━━━━━━━━━
ช่อง/กลุ่มนั้นบล็อกการบันทึกไว้ จะดึงให้ได้ก็ต้องเชื่อมบัญชี: /login

แล้วส่งลิงก์มาอีกครั้ง ✅""",
        "unavailable": """🚫 <b>ฟีเจอร์ใช้ไม่ได้</b>
━━━━━━━━━━━━━━
ฟีเจอร์นี้ไม่มีใน Save Aí เวอร์ชันนี้ 📥""",
        "checkout_missing": """🧾 <b>เกือบเสร็จแล้ว!</b>
━━━━━━━━━━━━━━
การชำระเงินแพ็กเกจ {plano} ยังไม่ได้ตั้งค่า 😕

🔖 รหัสอ้างอิง: <code>{referencia}</code>

💬 ติดต่อฝ่ายสนับสนุนด้านล่างพร้อมรหัสนี้ แล้วเราจะสมัครให้เสร็จ""",
        "buy_intro": """🛒 <b>สมัคร {plano}</b>
━━━━━━━━━━━━━━
💎 แพ็กเกจ: <b>{plano}</b>
💰 ราคา: <b>R$ {preco}/เดือน</b>
🗓️ ใช้ได้: <b>30 วัน</b>หลังยืนยัน
🔖 รหัสอ้างอิง: <code>{referencia}</code>
━━━━━━━━━━━━━━
👇 <i>แตะปุ่มเพื่อชำระเงิน เมื่อยืนยันการชำระเงิน แพ็กเกจจะเปิดใช้โดยอัตโนมัติ</i>""",
        "searching": """🔎 <b>กำลังค้นหาสื่อของคุณ…</b> ⏳""",
        "done": """✅ <b>เสร็จแล้ว!</b> 📥 กดสื่อค้างไว้เพื่อบันทึก""",
        "only_id": """🤔 <b>ช่องไหน?</b>
━━━━━━━━━━━━━━
เลข ID อย่างเดียวไม่บอกว่าเป็นช่องไหน 😅

ส่งลิงก์เต็ม หรือแบบนี้:
<code>@canal {id}</code>""",
        "not_found": """🔍 <b>ไม่พบช่อง</b>
━━━━━━━━━━━━━━
ไม่พบช่อง/กลุ่มนั้น 😕

ตรวจสอบชื่อและว่าบัญชีที่เชื่อมมีสิทธิ์เข้าถึง""",
        "choose_language": """🌐 <b>ภาษา</b>
<i>เลือกภาษาของบอท:</i>
━━━━━━━━━━━━━━""",
        "myplan": """👤 <b>แพ็กเกจของฉัน</b>
━━━━━━━━━━━━━━
{emoji} แพ็กเกจปัจจุบัน: <b>{plano}</b>

📊 ใช้วันนี้: <b>{usado} จาก {limite}</b> ไฟล์
{barra}

🗓️ ใช้ได้ถึง: <b>{validade}</b>
━━━━━━━━━━━━━━
<i>โควตารีเซ็ตทุกวันตอนเที่ยงคืน (เวลาบราซิเลีย)</i>""",
        "cancelled": """🧹 <b>เรียบร้อย!</b> ยกเลิกการดำเนินการที่รออยู่: <b>{n}</b>""",
        "status_empty": """📋 <b>คำขอของคุณ</b>
━━━━━━━━━━━━━━
คุณยังไม่มีคำขอ 📭

<i>ส่งลิงก์หรือส่งต่อสื่อเพื่อเริ่มเลย!</i>""",
        "myid": """🪪 <b>ID TELEGRAM ของคุณ</b>
━━━━━━━━━━━━━━
<code>{id}</code>

<i>แตะตัวเลขเพื่อคัดลอก</i>""",
    },
}

# preenchimento dos idiomas com o que faltar (cai no pt)
for _codigo in IDIOMAS:
    TEXTOS.setdefault(_codigo, {})
    for _chave, _valor in TEXTOS["pt"].items():
        TEXTOS[_codigo].setdefault(_chave, _valor)


def t(idioma: str, chave: str, **kw) -> str:
    texto = TEXTOS.get(idioma, TEXTOS["pt"]).get(chave) or TEXTOS["pt"][chave]
    return texto.format(**kw) if kw else texto


def detectar_idioma(language_code: str | None) -> str:
    codigo = (language_code or "").split("-")[0].lower()
    return codigo if codigo in IDIOMAS else "pt"


# ---------------------------------------------------------------- API
class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        raise RuntimeError("redirect refused")


def api(method: str, payload: dict | None = None, timeout: int = 65) -> dict:
    data = json.dumps(payload or {}).encode("utf-8")
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    if token:  # uso fora do Muse (hospedagem própria)
        url = f"https://{API_HOST}/bot{token}/{method}"
    else:  # token no cofre do Muse; substituto com ":" cru no caminho
        from dynamic_credentials import dynamic_credential_entry

        entry = dynamic_credential_entry(CREDENTIAL_NAME)
        url = f"https://{API_HOST}/bot{entry['surrogate']}/{method}"
    req = urllib.request.Request(
        url, data=data, headers={"Content-Type": "application/json"}
    )
    try:
        with urllib.request.build_opener(NoRedirect()).open(
            req, timeout=timeout
        ) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        try:
            return json.loads(e.read().decode("utf-8"))
        except Exception:
            return {"ok": False, "description": f"HTTP {e.code}"}


def send(chat_id: int, text: str, botoes=None) -> None:
    payload = {
        "chat_id": chat_id,
        "text": text,
        "parse_mode": "HTML",
        "disable_web_page_preview": True,
    }
    if botoes:
        payload["reply_markup"] = {"inline_keyboard": botoes}
    api("sendMessage", payload, timeout=30)


ROTULOS = {
    "pt": dict(planos="💎 Planos", meuplano="👤 Meu plano", idioma="🌐 Idioma",
               ajuda="❓ Ajuda", suporte="🆘 Suporte",
               voltar="⬅️ Voltar ao menu", pagar="💳 Pagar agora",
               entrar="🔐 Entrar na conta"),
    "en": dict(planos="💎 Plans", meuplano="👤 My plan", idioma="🌐 Language",
               ajuda="❓ Help", suporte="🆘 Support",
               voltar="⬅️ Back to menu", pagar="💳 Pay now",
               entrar="🔐 Connect account"),
    "es": dict(planos="💎 Planes", meuplano="👤 Mi plan", idioma="🌐 Idioma",
               ajuda="❓ Ayuda", suporte="🆘 Soporte",
               voltar="⬅️ Volver al menú", pagar="💳 Pagar ahora",
               entrar="🔐 Conectar cuenta"),
    "it": dict(planos="💎 Piani", meuplano="👤 Il mio piano", idioma="🌐 Lingua",
               ajuda="❓ Aiuto", suporte="🆘 Supporto",
               voltar="⬅️ Torna al menu", pagar="💳 Paga ora",
               entrar="🔐 Connetti account"),
    "fr": dict(planos="💎 Plans", meuplano="👤 Mon plan", idioma="🌐 Langue",
               ajuda="❓ Aide", suporte="🆘 Support",
               voltar="⬅️ Retour au menu", pagar="💳 Payer",
               entrar="🔐 Connecter le compte"),
    "de": dict(planos="💎 Pläne", meuplano="👤 Mein Plan", idioma="🌐 Sprache",
               ajuda="❓ Hilfe", suporte="🆘 Support",
               voltar="⬅️ Zurück zum Menü", pagar="💳 Jetzt zahlen",
               entrar="🔐 Konto verbinden"),
    "ru": dict(planos="💎 Планы", meuplano="👤 Мой план", idioma="🌐 Язык",
               ajuda="❓ Помощь", suporte="🆘 Поддержка",
               voltar="⬅️ Назад в меню", pagar="💳 Оплатить",
               entrar="🔐 Подключить аккаунт"),
    "ja": dict(planos="💎 プラン", meuplano="👤 マイプラン", idioma="🌐 言語",
               ajuda="❓ ヘルプ", suporte="🆘 サポート",
               voltar="⬅️ メニューに戻る", pagar="💳 今すぐ支払う",
               entrar="🔐 アカウントを接続"),
    "zh": dict(planos="💎 套餐", meuplano="👤 我的套餐", idioma="🌐 语言",
               ajuda="❓ 帮助", suporte="🆘 支持",
               voltar="⬅️ 返回菜单", pagar="💳 立即付款",
               entrar="🔐 连接账户"),
    "th": dict(planos="💎 แพ็กเกจ", meuplano="👤 แพ็กเกจของฉัน",
               idioma="🌐 ภาษา", ajuda="❓ ช่วยเหลือ",
               suporte="🆘 ฝ่ายสนับสนุน", voltar="⬅️ กลับไปเมนู",
               pagar="💳 ชำระเงินเลย", entrar="🔐 เชื่อมบัญชี"),
}
BANDEIRAS = {"pt": "🇧🇷", "en": "🇬🇧", "es": "🇪🇸", "it": "🇮🇹", "fr": "🇫🇷",
             "de": "🇩🇪", "ru": "🇷🇺", "ja": "🇯🇵", "zh": "🇨🇳", "th": "🇹🇭"}
EMOJI_PLANO = {"free": "🆓", "bronze": "🥉", "silver": "🥈", "gold": "👑"}


def rotulo(idioma: str, chave: str) -> str:
    return ROTULOS.get(idioma, {}).get(chave) or ROTULOS["pt"][chave]


def _btn(texto: str, callback: str) -> dict:
    return {"text": texto, "callback_data": callback}


def botoes_voltar(idioma: str):
    return [[_btn(rotulo(idioma, "voltar"), "menu:voltar")]]


def botoes_menu(idioma: str):
    return [
        [_btn(rotulo(idioma, "entrar"), "menu:login")],
        [_btn(rotulo(idioma, "planos"), "menu:planos"),
         _btn(rotulo(idioma, "meuplano"), "menu:meuplano")],
        [_btn(rotulo(idioma, "idioma"), "menu:idioma"),
         _btn(rotulo(idioma, "ajuda"), "menu:ajuda")],
        [_btn(rotulo(idioma, "suporte"), "menu:suporte")],
    ]


def botoes_planos(idioma: str = "pt"):
    return [
        [_btn("🥉 BRONZE · R$ 9,90", "buy:bronze")],
        [_btn("🥈 SILVER · R$ 19,90", "buy:silver")],
        [_btn("👑 GOLD · R$ 39,90", "buy:gold")],
        [_btn(rotulo(idioma, "voltar"), "menu:voltar")],
    ]


def botoes_idiomas(idioma_atual: str = "pt"):
    itens = []
    for codigo, nome in IDIOMAS.items():
        marca = " ✅" if codigo == idioma_atual else ""
        itens.append(_btn(f"{BANDEIRAS[codigo]} {nome}{marca}",
                          f"lang:{codigo}"))
    linhas = [itens[i:i + 2] for i in range(0, len(itens), 2)]
    linhas.append([_btn(rotulo(idioma_atual, "voltar"), "menu:voltar")])
    return linhas


def botoes_ajuda(idioma: str):
    return [
        [_btn(rotulo(idioma, "planos"), "menu:planos"),
         _btn(rotulo(idioma, "suporte"), "menu:suporte")],
        [_btn(rotulo(idioma, "voltar"), "menu:voltar")],
    ]


def editar(chat_id: int, message_id, text: str, botoes=None) -> None:
    if message_id:
        payload = {"chat_id": chat_id, "message_id": message_id,
                   "text": text, "parse_mode": "HTML",
                   "disable_web_page_preview": True}
        if botoes:
            payload["reply_markup"] = {"inline_keyboard": botoes}
        resp = api("editMessageText", payload, timeout=30)
        if resp.get("ok"):
            return
        if "not modified" in str(resp.get("description", "")):
            return
    send(chat_id, text, botoes)


# ---------------------------------------------------------------- dados
def agora_sp() -> datetime:
    return datetime.now(TZ_SP)


def hoje_str(agora: datetime | None = None) -> str:
    return (agora or agora_sp()).astimezone(TZ_SP).strftime("%Y-%m-%d")


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat(timespec="seconds")


def db(caminho=None) -> sqlite3.Connection:
    conn = sqlite3.connect(caminho or DB_PATH, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS estado (chave TEXT PRIMARY KEY, valor TEXT);
        CREATE TABLE IF NOT EXISTS usuarios (
            id INTEGER PRIMARY KEY, username TEXT, first_name TEXT,
            idioma TEXT NOT NULL DEFAULT 'pt',
            criado_em TEXT, atualizado_em TEXT);
        CREATE TABLE IF NOT EXISTS assinaturas (
            id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL,
            plano TEXT NOT NULL, inicio TEXT, fim TEXT, ativa INTEGER DEFAULT 1);
        CREATE TABLE IF NOT EXISTS uso (
            user_id INTEGER NOT NULL, dia TEXT NOT NULL,
            entregues INTEGER NOT NULL DEFAULT 0,
            reservados INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY (user_id, dia));
        CREATE TABLE IF NOT EXISTS solicitacoes (
            id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL,
            tipo TEXT, detalhe TEXT, status TEXT NOT NULL DEFAULT 'pendente',
            tentativas INTEGER NOT NULL DEFAULT 0,
            criado_em TEXT, atualizado_em TEXT);
        CREATE TABLE IF NOT EXISTS pagamentos (
            id INTEGER PRIMARY KEY AUTOINCREMENT, referencia TEXT UNIQUE NOT NULL,
            user_id INTEGER NOT NULL, plano TEXT NOT NULL, valor REAL,
            status TEXT NOT NULL DEFAULT 'pendente', provedor TEXT,
            criado_em TEXT, confirmado_em TEXT);
        CREATE TABLE IF NOT EXISTS suporte (
            id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL,
            texto TEXT, status TEXT NOT NULL DEFAULT 'aberto',
            criado_em TEXT, fechado_em TEXT);
        CREATE TABLE IF NOT EXISTS suporte_msgs (
            id INTEGER PRIMARY KEY AUTOINCREMENT, chamado_id INTEGER NOT NULL,
            autor_id INTEGER, texto TEXT, criado_em TEXT);
        CREATE TABLE IF NOT EXISTS logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT, nivel TEXT, evento TEXT,
            detalhe TEXT, criado_em TEXT);
        CREATE TABLE IF NOT EXISTS cache_entregas (
            chave TEXT PRIMARY KEY, tipo TEXT, valor TEXT, criado_em TEXT);
        CREATE TABLE IF NOT EXISTS sessoes (
            user_id INTEGER PRIMARY KEY, sessao TEXT NOT NULL, criado_em TEXT);
        """
    )
    conn.commit()
    return conn


def get_state(conn, chave, padrao=None):
    row = conn.execute("SELECT valor FROM estado WHERE chave=?", (chave,)).fetchone()
    return row[0] if row else padrao


def set_state(conn, chave, valor):
    conn.execute(
        "INSERT INTO estado(chave, valor) VALUES(?,?) "
        "ON CONFLICT(chave) DO UPDATE SET valor=excluded.valor",
        (chave, str(valor)),
    )
    conn.commit()


def apagar_state(conn, chave):
    conn.execute("DELETE FROM estado WHERE chave=?", (chave,))
    conn.commit()


def db_get_sessao(user_id: int) -> str | None:
    conn = db()
    try:
        row = conn.execute(
            "SELECT sessao FROM sessoes WHERE user_id=?", (user_id,)).fetchone()
        return row[0] if row else None
    finally:
        conn.close()


def db_set_sessao(user_id: int, sessao: str | None):
    conn = db()
    try:
        if sessao is None:
            conn.execute("DELETE FROM sessoes WHERE user_id=?", (user_id,))
        else:
            conn.execute(
                "INSERT INTO sessoes(user_id, sessao, criado_em) VALUES(?,?,?) "
                "ON CONFLICT(user_id) DO UPDATE SET sessao=excluded.sessao",
                (user_id, sessao, _iso(agora_sp())),
            )
        conn.commit()
    finally:
        conn.close()


def config() -> dict:
    try:
        dados = json.loads(CONFIG_PATH.read_text())
        return dados if isinstance(dados, dict) else {}
    except Exception:
        return {}


def claim_code_hash() -> str | None:
    return config().get("claim_code_hash")


def checkout_url(plano: str) -> str:
    return str(config().get(f"checkout_{plano}") or "").strip()


def log_evento(conn, evento: str, detalhe: str = "", nivel: str = "info"):
    try:
        conn.execute(
            "INSERT INTO logs(nivel, evento, detalhe, criado_em) VALUES(?,?,?,?)",
            (nivel, evento, str(detalhe)[:500], _iso(agora_sp())),
        )
        conn.commit()
    except Exception:
        pass


def dono_id(conn):
    valor = get_state(conn, "dono_id")
    return int(valor) if valor else None


def eh_dono(conn, user_id) -> bool:
    dono = dono_id(conn)
    return dono is not None and int(user_id) == dono


# ---------------------------------------------------------------- usuários
def registrar_usuario(conn, quem: dict) -> dict:
    user_id = int(quem["id"])
    agora = _iso(agora_sp())
    existente = conn.execute(
        "SELECT * FROM usuarios WHERE id=?", (user_id,)
    ).fetchone()
    if existente:
        conn.execute(
            "UPDATE usuarios SET username=?, first_name=?, atualizado_em=? "
            "WHERE id=?",
            (quem.get("username"), quem.get("first_name"), agora, user_id),
        )
        conn.commit()
        return dict(conn.execute(
            "SELECT * FROM usuarios WHERE id=?", (user_id,)).fetchone())
    idioma = detectar_idioma(quem.get("language_code"))
    conn.execute(
        "INSERT INTO usuarios(id, username, first_name, idioma, criado_em,"
        " atualizado_em) VALUES(?,?,?,?,?,?)",
        (user_id, quem.get("username"), quem.get("first_name"), idioma,
         agora, agora),
    )
    conn.commit()
    log_evento(conn, "cadastro", f"user={user_id} idioma={idioma}")
    return dict(conn.execute(
        "SELECT * FROM usuarios WHERE id=?", (user_id,)).fetchone())


def definir_idioma(conn, user_id: int, idioma: str) -> bool:
    if idioma not in IDIOMAS:
        return False
    conn.execute("UPDATE usuarios SET idioma=? WHERE id=?", (idioma, user_id))
    conn.commit()
    return True


def idioma_de(conn, user_id: int) -> str:
    row = conn.execute(
        "SELECT idioma FROM usuarios WHERE id=?", (user_id,)).fetchone()
    return row[0] if row and row[0] in IDIOMAS else "pt"


# ---------------------------------------------------------------- planos/cota
def plano_atual(conn, user_id: int, agora: datetime | None = None) -> dict:
    agora = agora or agora_sp()
    if eh_dono(conn, user_id):
        return {"plano": "gold", "limite": None, "fim": None, "dono": True}
    row = conn.execute(
        "SELECT * FROM assinaturas WHERE user_id=? AND ativa=1 "
        "ORDER BY fim DESC LIMIT 1", (user_id,),
    ).fetchone()
    if row and row["plano"] in PLANOS and row["fim"]:
        fim = datetime.fromisoformat(row["fim"])
        if fim > agora.astimezone(timezone.utc):
            plano = row["plano"]
            return {"plano": plano, "limite": PLANOS[plano]["limite"],
                    "fim": fim, "dono": False}
        conn.execute("UPDATE assinaturas SET ativa=0 WHERE id=?", (row["id"],))
        conn.commit()
        log_evento(conn, "plano_expirado", f"user={user_id} plano={row['plano']}")
    return {"plano": "free", "limite": PLANOS["free"]["limite"],
            "fim": None, "dono": False}


def ativar_plano(conn, user_id: int, plano: str, dias: int = 30,
                 agora: datetime | None = None) -> datetime:
    if plano not in PLANOS or plano == "free":
        raise ValueError(f"plano inválido: {plano}")
    agora = agora or agora_sp()
    fim = agora + timedelta(days=dias)
    conn.execute(
        "INSERT INTO assinaturas(user_id, plano, inicio, fim, ativa) "
        "VALUES(?,?,?,?,1)", (user_id, plano, _iso(agora), _iso(fim)),
    )
    conn.commit()
    log_evento(conn, "plano_ativado", f"user={user_id} plano={plano} dias={dias}")
    return fim


def uso_dia(conn, user_id: int, dia: str | None = None) -> dict:
    dia = dia or hoje_str()
    row = conn.execute(
        "SELECT entregues, reservados FROM uso WHERE user_id=? AND dia=?",
        (user_id, dia),
    ).fetchone()
    if not row:
        return {"entregues": 0, "reservados": 0}
    return {"entregues": row[0], "reservados": row[1]}


def _garantir_uso(conn, user_id: int, dia: str):
    conn.execute(
        "INSERT OR IGNORE INTO uso(user_id, dia) VALUES(?,?)", (user_id, dia))


def reservar_cota(conn, user_id: int, qtd: int = 1,
                  dia: str | None = None) -> bool:
    dia = dia or hoje_str()
    limite = plano_atual(conn, user_id)["limite"]
    uso = uso_dia(conn, user_id, dia)
    if limite is not None and uso["entregues"] + uso["reservados"] + qtd > limite:
        return False
    _garantir_uso(conn, user_id, dia)
    conn.execute(
        "UPDATE uso SET reservados=reservados+? WHERE user_id=? AND dia=?",
        (qtd, user_id, dia),
    )
    conn.commit()
    return True


def confirmar_entrega(conn, user_id: int, qtd: int = 1,
                      dia: str | None = None):
    dia = dia or hoje_str()
    _garantir_uso(conn, user_id, dia)
    conn.execute(
        "UPDATE uso SET entregues=entregues+?, "
        "reservados=MAX(reservados-?, 0) WHERE user_id=? AND dia=?",
        (qtd, qtd, user_id, dia),
    )
    conn.commit()


def liberar_reserva(conn, user_id: int, qtd: int = 1,
                    dia: str | None = None):
    dia = dia or hoje_str()
    _garantir_uso(conn, user_id, dia)
    conn.execute(
        "UPDATE uso SET reservados=MAX(reservados-?, 0) "
        "WHERE user_id=? AND dia=?", (qtd, user_id, dia),
    )
    conn.commit()


# ---------------------------------------------------------------- pagamentos
def criar_referencia_pagamento(conn, user_id: int, plano: str,
                               provedor: str = "cakto") -> str:
    referencia = f"saveai-{user_id}-{plano}-{secrets.token_hex(4)}"
    conn.execute(
        "INSERT INTO pagamentos(referencia, user_id, plano, valor, status,"
        " provedor, criado_em) VALUES(?,?,?,?, 'pendente', ?, ?)",
        (referencia, user_id, plano, PLANOS[plano]["preco"], provedor,
         _iso(agora_sp())),
    )
    conn.commit()
    return referencia


def url_checkout_com_referencia(plano: str, referencia: str) -> str:
    url = checkout_url(plano)
    if not url:
        return ""
    if "{referencia}" in url:
        return url.replace("{referencia}", referencia)
    separador = "&" if "?" in url else "?"
    return f"{url}{separador}ref={referencia}"


def processar_pagamento_aprovado(conn, referencia: str, user_id: int,
                                 plano: str, valor: float | None = None,
                                 provedor: str = "cakto") -> dict:
    if plano not in PLANOS or plano == "free":
        raise ValueError(f"plano inválido: {plano}")
    existente = conn.execute(
        "SELECT * FROM pagamentos WHERE referencia=?", (referencia,)
    ).fetchone()
    if existente and existente["status"] == "aprovado":
        return {"ativado": False, "duplicado": True,
                "user_id": existente["user_id"], "plano": existente["plano"]}
    if not conn.execute("SELECT 1 FROM usuarios WHERE id=?",
                        (user_id,)).fetchone():
        registrar_usuario(conn, {"id": user_id})
    agora = _iso(agora_sp())
    if existente:
        conn.execute(
            "UPDATE pagamentos SET status='aprovado', confirmado_em=?,"
            " user_id=?, plano=?, valor=COALESCE(?, valor) WHERE referencia=?",
            (agora, user_id, plano, valor, referencia),
        )
    else:
        conn.execute(
            "INSERT INTO pagamentos(referencia, user_id, plano, valor, status,"
            " provedor, criado_em, confirmado_em) VALUES(?,?,?,?, 'aprovado',"
            " ?, ?, ?)",
            (referencia, user_id, plano,
             valor if valor is not None else PLANOS[plano]["preco"],
             provedor, agora, agora),
        )
    conn.commit()
    fim = ativar_plano(conn, user_id, plano, dias=30)
    log_evento(conn, "pagamento_aprovado",
               f"ref={referencia} user={user_id} plano={plano}")
    return {"ativado": True, "duplicado": False, "user_id": user_id,
            "plano": plano, "fim": fim}


# ---------------------------------------------------------------- solicitações
def criar_solicitacao(conn, user_id: int, tipo: str, detalhe: str = "") -> int:
    agora = _iso(agora_sp())
    cur = conn.execute(
        "INSERT INTO solicitacoes(user_id, tipo, detalhe, status, criado_em,"
        " atualizado_em) VALUES(?,?,?, 'pendente', ?, ?)",
        (user_id, tipo, detalhe[:300], agora, agora),
    )
    conn.commit()
    return cur.lastrowid


def atualizar_solicitacao(conn, solicitacao_id: int, status: str):
    conn.execute(
        "UPDATE solicitacoes SET status=?, tentativas=tentativas+1,"
        " atualizado_em=? WHERE id=?",
        (status, _iso(agora_sp()), solicitacao_id),
    )
    conn.commit()


def cancelar_pendentes(conn, user_id: int | None = None,
                       antigas_minutos: int | None = None) -> int:
    condicoes = ["status IN ('pendente','processando')"]
    params: list = []
    if user_id is not None:
        condicoes.append("user_id=?")
        params.append(user_id)
    if antigas_minutos is not None:
        limite = _iso(agora_sp() - timedelta(minutes=antigas_minutos))
        condicoes.append("criado_em < ?")
        params.append(limite)
    cur = conn.execute(
        f"UPDATE solicitacoes SET status='cancelada', atualizado_em=? "
        f"WHERE {' AND '.join(condicoes)}",
        [_iso(agora_sp())] + params,
    )
    conn.commit()
    return cur.rowcount


# ---------------------------------------------------------------- suporte
def abrir_chamado(conn, user_id: int, texto: str) -> int:
    agora = _iso(agora_sp())
    cur = conn.execute(
        "INSERT INTO suporte(user_id, texto, status, criado_em) "
        "VALUES(?,?, 'aberto', ?)", (user_id, texto[:2000], agora),
    )
    chamado_id = cur.lastrowid
    conn.execute(
        "INSERT INTO suporte_msgs(chamado_id, autor_id, texto, criado_em) "
        "VALUES(?,?,?,?)", (chamado_id, user_id, texto[:2000], agora),
    )
    conn.commit()
    log_evento(conn, "suporte_aberto", f"chamado={chamado_id} user={user_id}")
    return chamado_id


def responder_chamado(conn, chamado_id: int, autor_id: int, texto: str):
    row = conn.execute("SELECT * FROM suporte WHERE id=?",
                       (chamado_id,)).fetchone()
    if not row or row["status"] != "aberto":
        return None
    conn.execute(
        "INSERT INTO suporte_msgs(chamado_id, autor_id, texto, criado_em) "
        "VALUES(?,?,?,?)",
        (chamado_id, autor_id, texto[:2000], _iso(agora_sp())),
    )
    conn.commit()
    return row["user_id"]


def fechar_chamado(conn, chamado_id: int) -> bool:
    cur = conn.execute(
        "UPDATE suporte SET status='fechado', fechado_em=? "
        "WHERE id=? AND status='aberto'", (_iso(agora_sp()), chamado_id),
    )
    conn.commit()
    return cur.rowcount > 0


# ---------------------------------------------------------------- cache
def cache_get(conn, chave: str):
    if conn is None:
        return None
    row = conn.execute(
        "SELECT tipo, valor FROM cache_entregas WHERE chave=?", (chave,)
    ).fetchone()
    return (row[0], row[1]) if row else None


def cache_set(conn, chave: str, tipo: str, valor: str):
    if conn is None:
        return
    conn.execute(
        "INSERT INTO cache_entregas(chave, tipo, valor, criado_em) "
        "VALUES(?,?,?,?) ON CONFLICT(chave) DO UPDATE SET tipo=excluded.tipo,"
        " valor=excluded.valor",
        (chave, tipo, valor, _iso(agora_sp())),
    )
    conn.commit()


# ---------------------------------------------------------------- entrada
LINK_PRIVADO = re.compile(
    r"(?:t\.me|telegram\.me)/c/(\d+)/(\d+)", re.IGNORECASE)
LINK_CONVITE = re.compile(
    r"(?:t\.me|telegram\.me)/(?:\+|joinchat/)([A-Za-z0-9_-]+)", re.IGNORECASE)
LINK_PUBLICO = re.compile(
    r"(?:https?://)?(?:t\.me|telegram\.me)/([A-Za-z][A-Za-z0-9_]{3,31})/(\d+)",
    re.IGNORECASE,
)
ARROBA_ID = re.compile(r"^@?([A-Za-z][A-Za-z0-9_]{3,31})[\s/]+(\d+)$")


def interpretar_texto(texto: str):
    """(tipo, alvo, message_id). tipo: privado|convite|publico|so_id|None."""
    texto = (texto or "").strip()
    m = LINK_PRIVADO.search(texto)
    if m:
        return ("privado", m.group(1), int(m.group(2)))
    m = LINK_CONVITE.search(texto)
    if m:
        return ("convite", m.group(1), None)
    m = LINK_PUBLICO.search(texto)
    if m:
        return ("publico", m.group(1), int(m.group(2)))
    m = ARROBA_ID.match(texto)
    if m:
        return ("publico", m.group(1), int(m.group(2)))
    if texto.isdigit():
        return ("so_id", None, int(texto))
    return (None, None, None)


# ---------------------------------------------------------------- mídia (Bot API)
def extrair_midia(msg: dict):
    if msg.get("photo"):
        maior = max(msg["photo"], key=lambda p: p.get("file_size") or 0)
        return (maior["file_id"], maior.get("file_unique_id"), "foto")
    for campo, tipo in [
        ("video", "vídeo"), ("animation", "GIF"), ("document", "arquivo"),
        ("audio", "áudio"), ("voice", "áudio de voz"),
        ("video_note", "vídeo redondo"), ("sticker", "figurinha"),
    ]:
        obj = msg.get(campo)
        if obj and obj.get("file_id"):
            return (obj["file_id"], obj.get("file_unique_id"), tipo)
    return None


def devolver_midia(chat_id: int, msg: dict, idioma: str = "pt",
                   conn=None) -> bool:
    """Reenvia a mídia recebida como arquivo. Sem trava de protected."""
    midia = extrair_midia(msg)
    if not midia:
        return False
    file_id, unique_id, tipo = midia
    if unique_id:
        cache_set(conn, f"arquivo:{unique_id}", tipo, file_id)
    legenda = t(idioma, "done")
    if unique_id:
        legenda += f"\nID único: <code>{html.escape(str(unique_id))}</code>"
    resp = api(
        "sendDocument",
        {"chat_id": chat_id, "document": file_id, "caption": legenda,
         "parse_mode": "HTML"},
        timeout=60,
    )
    if not resp.get("ok"):
        resp = api(
            "copyMessage",
            {"chat_id": chat_id, "from_chat_id": chat_id,
             "message_id": msg["message_id"]},
            timeout=60,
        )
    if not resp.get("ok"):
        send(chat_id, t(idioma, "error"))
        return False
    return True


def buscar_preview_publico(username: str, message_id: int):
    url = f"https://t.me/{username}/{message_id}?embed=1"
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            pagina = r.read().decode("utf-8", "ignore")
    except Exception:
        return None
    m = re.search(r'<video[^>]+src="([^"]+)"', pagina)
    if m:
        return ("video", html.unescape(m.group(1)))
    m = re.search(r'property="og:video"[^>]+content="([^"]+)"', pagina)
    if m:
        return ("video", html.unescape(m.group(1)))
    m = re.search(
        r"tgme_widget_message_photo_wrap[^>]+background-image:url\('([^']+)'\)",
        pagina,
    )
    if m:
        return ("photo", html.unescape(m.group(1)))
    m = re.search(r'property="og:image"[^>]+content="([^"]+)"', pagina)
    if m and "telegram.org" not in m.group(1):
        return ("photo", html.unescape(m.group(1)))
    return None


def trazer_do_link(chat_id: int, username: str, message_id: int,
                   idioma: str = "pt", conn=None, avisar: bool = True) -> bool:
    """Tenta cópia e prévia pública. Sem trava de protected."""
    for _ in range(2):
        resp = api(
            "copyMessage",
            {"chat_id": chat_id, "from_chat_id": f"@{username}",
             "message_id": message_id},
            timeout=60,
        )
        if resp.get("ok"):
            send(chat_id, t(idioma, "done"))
            return True

    chave_cache = f"preview:{username.lower()}/{message_id}"
    preview = cache_get(conn, chave_cache)
    if not preview:
        for _ in range(2):
            preview = buscar_preview_publico(username, message_id)
            if preview:
                break
        if preview:
            cache_set(conn, chave_cache, preview[0], preview[1])
    if preview:
        tipo, url = preview
        metodo = "sendVideo" if tipo == "video" else "sendPhoto"
        campo = "video" if tipo == "video" else "photo"
        resp = api(
            metodo,
            {"chat_id": chat_id, campo: url, "caption": t(idioma, "done")},
            timeout=60,
        )
        if resp.get("ok"):
            return True

    if avisar:
        send(chat_id, t(idioma, "error"))
    return False


# ---------------------------------------------------------------- MTProto
_mt_loop: asyncio.AbstractEventLoop | None = None
_mt_thread: threading.Thread | None = None
_mt_clientes: dict[int, TelegramClient] = {}
_mt_lock = threading.Lock()


def _loop_mt() -> asyncio.AbstractEventLoop:
    global _mt_loop, _mt_thread
    with _mt_lock:
        if _mt_loop is None:
            _mt_loop = asyncio.new_event_loop()
            _mt_thread = threading.Thread(
                target=_mt_loop.run_forever, daemon=True)
            _mt_thread.start()
    return _mt_loop


def _rodar(coro, timeout: int = 900):
    return asyncio.run_coroutine_threadsafe(coro, _loop_mt()).result(timeout)


def tem_sessao(user_id: int) -> bool:
    return MT_ATIVO and bool(db_get_sessao(user_id))


async def _cliente(user_id: int) -> TelegramClient | None:
    c = _mt_clientes.get(user_id)
    if c is None:
        sessao = db_get_sessao(user_id)
        if not sessao:
            return None
        c = TelegramClient(StringSession(sessao), API_ID, API_HASH)
        _mt_clientes[user_id] = c
    if not c.is_connected():
        await c.connect()
    try:
        if not await c.is_user_authorized():
            raise AuthKeyUnregisteredError(request=None)
    except AuthKeyUnregisteredError:
        _mt_clientes.pop(user_id, None)
        db_set_sessao(user_id, None)
        return None
    return c


async def _baixar(c, entidade, msg_id: int):
    """Rebusca sempre: a referência de arquivo expira."""
    for _ in range(4):
        try:
            msg = await c.get_messages(entidade, ids=msg_id)
        except FloodWaitError as e:
            await asyncio.sleep(e.seconds + 1)
            continue
        if not msg or not msg.media or isinstance(msg.media, MessageMediaWebPage):
            return None, None
        try:
            caminho = await c.download_media(msg, file=tempfile.mkdtemp() + "/")
        except FileReferenceExpiredError:
            await asyncio.sleep(1.5)
            continue
        except FloodWaitError as e:
            await asyncio.sleep(e.seconds + 1)
            continue
        except Exception:
            return None, msg
        if caminho:
            return caminho, msg
        await asyncio.sleep(1)
    return None, None


async def _mt_entregar(user_id: int, alvo: str, mid: int, convite: bool) -> bool:
    c = await _cliente(user_id)
    if not c:
        return False

    if convite:
        from telethon.tl.functions.messages import CheckChatInviteRequest
        try:
            r = await c(CheckChatInviteRequest(alvo))
        except Exception:
            return False
        entidade = getattr(r, "chat", None)
        if entidade is None:
            return False
        mid = mid or 1
    else:
        try:
            entidade = await c.get_entity(
                PeerChannel(int(alvo)) if str(alvo).isdigit() else alvo)
        except Exception:
            return False

    try:
        lote = await c.get_messages(
            entidade, ids=list(range(max(1, mid - 10), mid + 11)))
    except FloodWaitError as e:
        await asyncio.sleep(e.seconds + 1)
        lote = await c.get_messages(entidade, ids=[mid])

    lote = [x for x in lote
            if x and x.media and not isinstance(x.media, MessageMediaWebPage)]
    if not lote:
        return False

    ancora = next((x for x in lote if x.id == mid), lote[0])
    grupo = getattr(ancora, "grouped_id", None)
    lote = [x for x in lote
            if getattr(x, "grouped_id", None) == grupo] if grupo else [ancora]
    lote.sort(key=lambda x: x.id)

    destino = BOT_ID or "me"
    ok = False
    for msg in lote:
        try:
            caminho, real = await _baixar(c, entidade, msg.id)
            if not caminho:
                continue
            try:
                nome = type(real.media).__name__
                if nome == "MessageMediaPhoto":
                    await c.send_file(destino, caminho, caption=MARCA_ENTREGA,
                                      force_document=True)
                elif getattr(real, "video", None):
                    await c.send_file(destino, caminho, caption=MARCA_ENTREGA,
                                      supports_streaming=True)
                else:
                    await c.send_file(destino, caminho, caption=MARCA_ENTREGA,
                                      force_document=True)
                ok = True
            finally:
                shutil.rmtree(os.path.dirname(caminho), ignore_errors=True)
            await asyncio.sleep(1)
        except FloodWaitError as e:
            await asyncio.sleep(e.seconds + 1)
        except (AuthKeyUnregisteredError, AuthKeyDuplicatedError,
                UnauthorizedError):
            _mt_clientes.pop(user_id, None)
            db_set_sessao(user_id, None)
            return False
        except Exception:
            continue
    return ok


def mt_entregar(user_id: int, alvo: str, mid: int, convite: bool = False) -> bool:
    try:
        return _rodar(_mt_entregar(user_id, alvo, mid, convite))
    except Exception as e:
        print(f"mt_entregar falhou: {e}", flush=True)
        return False


def mt_pedir_codigo(user_id: int, telefone: str) -> None:
    async def _():
        c = TelegramClient(StringSession(), API_ID, API_HASH)
        await c.connect()
        enviado = await c.send_code_request(telefone)
        _mt_clientes[user_id] = c
        return enviado.phone_code_hash

    _rodar(_(), timeout=120)


def mt_confirmar_codigo(user_id: int, codigo: str) -> bool:
    """True = logado; False = precisa senha 2FA."""
    conn = db()
    try:
        telefone = get_state(conn, f"login_phone:{user_id}")
        hash_ = get_state(conn, f"login_hash:{user_id}")
    finally:
        conn.close()

    async def _():
        c = _mt_clientes.get(user_id)
        if not c:
            raise RuntimeError("sessão de login perdida")
        try:
            await c.sign_in(telefone, codigo.replace(" ", ""),
                            phone_code_hash=hash_)
            return True
        except SessionPasswordNeededError:
            return False

    return _rodar(_(), timeout=120)


def mt_confirmar_senha(user_id: int, senha: str) -> None:
    async def _():
        c = _mt_clientes.get(user_id)
        if not c:
            raise RuntimeError("sessão de login perdida")
        await c.sign_in(password=senha)
        db_set_sessao(user_id, c.session.save())

    _rodar(_(), timeout=120)


def mt_desconectar(user_id: int) -> None:
    async def _():
        c = _mt_clientes.pop(user_id, None)
        if c:
            try:
                await c.log_out()
            except Exception:
                pass

    try:
        _rodar(_(), timeout=60)
    except Exception:
        pass
    db_set_sessao(user_id, None)


def mt_usuario(user_id: int) -> str | None:
    async def _():
        c = await _cliente(user_id)
        if not c:
            return None
        eu = await c.get_me()
        return eu.username or str(eu.id)

    try:
        return _rodar(_(), timeout=60)
    except Exception:
        return None


# ---------------------------------------------------------------- fluxo c/ cota
def processar_pedido(conn, chat_id: int, user_id: int, idioma: str,
                     tipo: str, detalhe: str, entregar) -> bool:
    """Reserva cota antes, confirma na entrega e libera em falha."""
    solicitacao_id = criar_solicitacao(conn, user_id, tipo, detalhe)
    if not reservar_cota(conn, user_id, 1):
        atualizar_solicitacao(conn, solicitacao_id, "sem_cota")
        limite = plano_atual(conn, user_id)["limite"]
        send(chat_id, t(idioma, "quota", limite=limite), botoes_planos(idioma))
        return False
    atualizar_solicitacao(conn, solicitacao_id, "processando")
    try:
        entregue = bool(entregar())
    except Exception as e:
        entregue = False
        log_evento(conn, "erro_entrega", f"user={user_id} {e}", nivel="erro")
    if entregue:
        confirmar_entrega(conn, user_id, 1)
        atualizar_solicitacao(conn, solicitacao_id, "concluida")
    else:
        liberar_reserva(conn, user_id, 1)
        atualizar_solicitacao(conn, solicitacao_id, "falhou")
    return entregue


def texto_meu_plano(conn, user_id: int, idioma: str) -> str:
    atual = plano_atual(conn, user_id)
    uso = uso_dia(conn, user_id)
    limite = "∞" if atual["limite"] is None else str(atual["limite"])
    if atual["limite"] is None:
        barra = "♾️ ▰▰▰▰▰▰▰▰▰▰"
    else:
        cheios = min(10, round(10 * uso["entregues"] / atual["limite"]))
        barra = "▰" * cheios + "▱" * (10 - cheios)
    if atual["dono"]:
        validade = "∞ 👑"
    elif atual["fim"]:
        validade = atual["fim"].astimezone(TZ_SP).strftime("%d/%m/%Y")
    else:
        validade = "—"
    return t(idioma, "myplan", emoji=EMOJI_PLANO[atual["plano"]],
             plano=PLANOS[atual["plano"]]["nome"], barra=barra,
             usado=uso["entregues"], limite=limite, validade=validade)


def tratar_buy(conn, chat_id: int, user_id: int, idioma: str, plano: str,
               message_id=None):
    plano = (plano or "").strip().lower()
    if plano not in PLANOS or plano == "free":
        editar(chat_id, message_id, t(idioma, "plans"),
               botoes_planos(idioma))
        return
    referencia = criar_referencia_pagamento(conn, user_id, plano)
    url = url_checkout_com_referencia(plano, referencia)
    nome = f"{EMOJI_PLANO[plano]} {PLANOS[plano]['nome']}"
    if not url:
        editar(chat_id, message_id,
               t(idioma, "checkout_missing", plano=nome,
                 referencia=referencia),
               [[_btn(rotulo(idioma, "suporte"), "menu:suporte")],
                [_btn(rotulo(idioma, "voltar"), "menu:voltar")]])
        return
    preco = f"{PLANOS[plano]['preco']:.2f}".replace(".", ",")
    editar(chat_id, message_id,
           t(idioma, "buy_intro", plano=nome, preco=preco,
             referencia=referencia),
           [[{"text": rotulo(idioma, "pagar"), "url": url}],
            [_btn(rotulo(idioma, "planos"), "menu:planos")],
            [_btn(rotulo(idioma, "voltar"), "menu:voltar")]])


# ---------------------------------------------------------------- admin
def texto_processorstatus(conn) -> str:
    contagens = dict(conn.execute(
        "SELECT status, COUNT(*) FROM solicitacoes GROUP BY status").fetchall())
    usuarios = conn.execute("SELECT COUNT(*) FROM usuarios").fetchone()[0]
    assinantes = conn.execute(
        "SELECT COUNT(*) FROM assinaturas WHERE ativa=1").fetchone()[0]
    erros = conn.execute(
        "SELECT COUNT(*) FROM logs WHERE nivel='erro'").fetchone()[0]
    sessoes = conn.execute("SELECT COUNT(*) FROM sessoes").fetchone()[0]
    uptime_min = int((time.time() - INICIO_PROCESSO) // 60)
    return (
        "⚙️ <b>Processador</b>\n"
        f"Rodando há {uptime_min} min (fila sequencial, long polling)\n"
        f"Usuários cadastrados: {usuarios} · assinaturas ativas: {assinantes}\n"
        f"Contas conectadas: {sessoes}\n"
        f"Solicitações: {contagens or 'nenhuma'}\n"
        f"Erros registrados: {erros}"
    )


def texto_securitycheck(conn) -> str:
    cfg = config()
    checkouts = {p: bool(checkout_url(p)) for p in ("bronze", "silver", "gold")}
    return (
        "🛡️ <b>Segurança</b>\n"
        f"Dono vinculado: {'sim' if dono_id(conn) else 'não'}\n"
        f"Código de vínculo configurado: {'sim' if cfg.get('claim_code_hash') else 'não'}\n"
        f"Camada MTProto (API_ID/API_HASH): {'ativa' if MT_ATIVO else 'desligada'}\n"
        "Link privado (t.me/c/, convite): aceito com conta conectada\n"
        "Conteúdo protegido: aceito com conta conectada\n"
        f"Checkouts Cakto configurados: {checkouts}"
    )


_USUARIO_TESTE = -999000111


def _limpar_usuario_teste(conn):
    for tabela in ("uso", "assinaturas", "solicitacoes", "pagamentos"):
        conn.execute(f"DELETE FROM {tabela} WHERE user_id=?",
                     (_USUARIO_TESTE,))
    conn.execute("DELETE FROM usuarios WHERE id=?", (_USUARIO_TESTE,))
    conn.commit()


def testes_internos(conn, qual: str) -> str:
    _limpar_usuario_teste(conn)
    registrar_usuario(conn, {"id": _USUARIO_TESTE, "language_code": "pt"})
    try:
        if qual == "testquota":
            resultados = [reservar_cota(conn, _USUARIO_TESTE) for _ in range(3)]
            ok = resultados == [True, True, False]
            return f"🧪 testquota: reservas FREE 2/dia → {resultados} " \
                   f"{'✅' if ok else '❌'}"
        if qual == "testreservation":
            reservar_cota(conn, _USUARIO_TESTE)
            liberar_reserva(conn, _USUARIO_TESTE)
            uso = uso_dia(conn, _USUARIO_TESTE)
            ok = uso == {"entregues": 0, "reservados": 0}
            return f"🧪 testreservation: reservar+liberar → {uso} " \
                   f"{'✅' if ok else '❌'}"
        if qual == "testfailure":
            reservar_cota(conn, _USUARIO_TESTE)
            liberar_reserva(conn, _USUARIO_TESTE)
            de_novo = reservar_cota(conn, _USUARIO_TESTE)
            confirmar_entrega(conn, _USUARIO_TESTE)
            uso = uso_dia(conn, _USUARIO_TESTE)
            ok = de_novo and uso == {"entregues": 1, "reservados": 0}
            return f"🧪 testfailure: falha libera, entrega conta 1 → {uso} " \
                   f"{'✅' if ok else '❌'}"
        if qual == "testreset":
            ontem = hoje_str(agora_sp() - timedelta(days=1))
            reservar_cota(conn, _USUARIO_TESTE, dia=ontem)
            confirmar_entrega(conn, _USUARIO_TESTE, dia=ontem)
            hoje = uso_dia(conn, _USUARIO_TESTE)
            ok = hoje == {"entregues": 0, "reservados": 0}
            return f"🧪 testreset: uso de ontem não vaza pra hoje → {hoje} " \
                   f"{'✅' if ok else '❌'}"
        return "Teste desconhecido."
    finally:
        _limpar_usuario_teste(conn)


# ---------------------------------------------------------------- updates
COMANDOS_SEM_FUNCAO = {"loginqr"}
COMANDOS_ADMIN = {
    "processorstatus", "securitycheck", "testreset", "testquota",
    "testreservation", "testfailure", "canceloldprocess", "ativarplano",
    "responder", "fecharsuporte",
}


def tratar_callback(conn, callback: dict) -> None:
    quem = callback.get("from") or {}
    msg = callback.get("message") or {}
    chat = msg.get("chat") or {}
    if chat.get("type") != "private" or not quem.get("id"):
        return
    chat_id = chat["id"]
    usuario = registrar_usuario(conn, quem)
    idioma = usuario["idioma"]
    api("answerCallbackQuery", {"callback_query_id": callback["id"]},
        timeout=15)
    dados = callback.get("data") or ""
    message_id = msg.get("message_id")
    if dados.startswith("lang:"):
        novo = dados.split(":", 1)[1]
        if definir_idioma(conn, usuario["id"], novo):
            editar(chat_id, message_id, t(novo, "menu"), botoes_menu(novo))
    elif dados.startswith("buy:"):
        tratar_buy(conn, chat_id, usuario["id"], idioma,
                   dados.split(":", 1)[1], message_id=message_id)
    elif dados == "menu:login":
        if not MT_ATIVO:
            editar(chat_id, message_id, t(idioma, "mt_off"),
                   botoes_voltar(idioma))
            return
        set_state(conn, f"login:{usuario['id']}", "telefone")
        editar(chat_id, message_id, t(idioma, "login_phone"), None)
    elif dados == "menu:voltar":
        editar(chat_id, message_id, t(idioma, "menu"), botoes_menu(idioma))
    elif dados == "menu:planos":
        editar(chat_id, message_id, t(idioma, "plans"),
               botoes_planos(idioma))
    elif dados == "menu:meuplano":
        editar(chat_id, message_id,
               texto_meu_plano(conn, usuario["id"], idioma),
               [[_btn(rotulo(idioma, "planos"), "menu:planos")],
                [_btn(rotulo(idioma, "voltar"), "menu:voltar")]])
    elif dados == "menu:idioma":
        editar(chat_id, message_id, t(idioma, "choose_language"),
               botoes_idiomas(idioma))
    elif dados == "menu:ajuda":
        editar(chat_id, message_id, t(idioma, "help"), botoes_ajuda(idioma))
    elif dados == "menu:suporte":
        editar(chat_id, message_id, t(idioma, "support"),
               botoes_voltar(idioma))


def tratar_login(conn, chat_id: int, user_id: int, idioma: str,
                 texto: str) -> bool:
    """Consome o texto se houver login em andamento. True = consumiu."""
    etapa = get_state(conn, f"login:{user_id}")
    if not etapa:
        return False

    if etapa == "telefone":
        try:
            mt_pedir_codigo(user_id, texto)
        except Exception as e:
            apagar_state(conn, f"login:{user_id}")
            send(chat_id, t(idioma, "login_fail", erro=html.escape(str(e))))
            return True
        set_state(conn, f"login_phone:{user_id}", texto)
        set_state(conn, f"login:{user_id}", "codigo")
        send(chat_id, t(idioma, "login_code"))
        return True

    if etapa == "codigo":
        try:
            logado = mt_confirmar_codigo(user_id, texto)
        except Exception as e:
            apagar_state(conn, f"login:{user_id}")
            send(chat_id, t(idioma, "login_fail", erro=html.escape(str(e))))
            return True
        if logado:
            c = _mt_clientes.get(user_id)
            if c:
                db_set_sessao(user_id, c.session.save())
            apagar_state(conn, f"login:{user_id}")
            log_evento(conn, "conta_conectada", f"user={user_id}")
            send(chat_id, t(idioma, "login_ok"), botoes_menu(idioma))
        else:
            set_state(conn, f"login:{user_id}", "senha")
            send(chat_id, t(idioma, "login_2fa"))
        return True

    if etapa == "senha":
        try:
            mt_confirmar_senha(user_id, texto)
        except Exception as e:
            apagar_state(conn, f"login:{user_id}")
            send(chat_id, t(idioma, "login_fail", erro=html.escape(str(e))))
            return True
        apagar_state(conn, f"login:{user_id}")
        log_evento(conn, "conta_conectada", f"user={user_id}")
        send(chat_id, t(idioma, "login_ok"), botoes_menu(idioma))
        return True

    return False


def tratar_update(conn, update: dict) -> None:
    if update.get("callback_query"):
        tratar_callback(conn, update["callback_query"])
        return
    msg = update.get("message") or {}
    chat = msg.get("chat") or {}
    if chat.get("type") != "private":
        return
    chat_id = chat["id"]
    quem = msg.get("from") or {}
    if not quem.get("id"):
        return

    # mídia que a própria conta entregou volta como update: ignora o eco
    if (msg.get("caption") or "").startswith(MARCA_ENTREGA):
        return

    usuario = registrar_usuario(conn, quem)
    user_id = usuario["id"]
    idioma = usuario["idioma"]
    texto = (msg.get("text") or "").strip()

    partes = texto.split(maxsplit=1)
    comando = partes[0].lstrip("/").split("@")[0].lower() if partes else ""
    arg = partes[1].strip() if len(partes) > 1 else ""
    admin = eh_dono(conn, user_id)

    # vínculo do dono por código
    if comando == "start" and arg and not dono_id(conn):
        esperado = claim_code_hash()
        enviado = hashlib.sha256(arg.strip().upper().encode()).hexdigest()
        if esperado and enviado == esperado:
            set_state(conn, "dono_id", user_id)
            log_evento(conn, "dono_vinculado", f"user={user_id}")
            send(chat_id, "👑 <b>Pronto, você é o dono desse bot!</b> ✅\n\n"
                 + t(idioma, "menu"), botoes_menu(idioma))
            return

    # login em andamento tem prioridade sobre qualquer outra coisa
    if texto and not comando.startswith("/"):
        if tratar_login(conn, chat_id, user_id, idioma, texto):
            return

    if comando == "login":
        if not MT_ATIVO:
            send(chat_id, t(idioma, "mt_off"), botoes_voltar(idioma))
            return
        set_state(conn, f"login:{user_id}", "telefone")
        send(chat_id, t(idioma, "login_phone"))
        return
    if comando == "logout":
        mt_desconectar(user_id)
        log_evento(conn, "conta_desconectada", f"user={user_id}")
        send(chat_id, t(idioma, "logout_ok"), botoes_voltar(idioma))
        return
    if comando in ("sessao", "loginstatus"):
        nome = mt_usuario(user_id) if tem_sessao(user_id) else None
        send(chat_id, t(idioma, "session_on", username=nome) if nome
             else t(idioma, "session_off"), botoes_voltar(idioma))
        return

    if comando in COMANDOS_SEM_FUNCAO:
        send(chat_id, t(idioma, "unavailable"), botoes_voltar(idioma))
        return

    if comando in COMANDOS_ADMIN and not admin:
        send(chat_id, t(idioma, "unavailable"), botoes_voltar(idioma))
        return

    if comando in ("start", "menu"):
        send(chat_id, t(idioma, "menu"), botoes_menu(idioma))
    elif comando in ("help", "ajuda"):
        send(chat_id, t(idioma, "help"), botoes_ajuda(idioma))
    elif comando == "language":
        if arg and definir_idioma(conn, user_id, arg.lower()):
            send(chat_id, t(arg.lower(), "menu"), botoes_menu(arg.lower()))
        else:
            send(chat_id, t(idioma, "choose_language"), botoes_idiomas(idioma))
    elif comando == "mypremium":
        send(chat_id, texto_meu_plano(conn, user_id, idioma),
             [[_btn(rotulo(idioma, "planos"), "menu:planos")],
              [_btn(rotulo(idioma, "voltar"), "menu:voltar")]])
    elif comando == "upgrade":
        send(chat_id, t(idioma, "plans"), botoes_planos(idioma))
    elif comando == "buy":
        tratar_buy(conn, chat_id, user_id, idioma, arg)
    elif comando == "myid":
        send(chat_id, t(idioma, "myid", id=user_id), botoes_voltar(idioma))
    elif comando == "status":
        linhas = conn.execute(
            "SELECT id, tipo, detalhe, status FROM solicitacoes "
            "WHERE user_id=? ORDER BY id DESC LIMIT 10", (user_id,),
        ).fetchall()
        if not linhas:
            send(chat_id, t(idioma, "status_empty"), botoes_voltar(idioma))
        else:
            icones = {"concluida": "✅", "falhou": "❌", "sem_cota": "⏳",
                      "processando": "🔎", "pendente": "🕐",
                      "cancelada": "🧹"}
            send(chat_id, "📋 <b>SOLICITAÇÕES</b>\n━━━━━━━━━━━━━━\n"
                 + "\n".join(
                     f"{icones.get(r[3], '•')} <b>#{r[0]}</b> {r[1]} "
                     f"{html.escape(r[2] or '')} — <i>{r[3]}</i>"
                     for r in linhas), botoes_voltar(idioma))
    elif comando == "cancel":
        apagar_state(conn, f"login:{user_id}")
        n = cancelar_pendentes(conn, user_id=user_id)
        send(chat_id, t(idioma, "cancelled", n=n), botoes_voltar(idioma))
    elif comando == "suporte":
        if not arg:
            send(chat_id, t(idioma, "support"), botoes_voltar(idioma))
            return
        chamado_id = abrir_chamado(conn, user_id, arg)
        send(chat_id, t(idioma, "support_opened", id=chamado_id),
             botoes_voltar(idioma))
        dono = dono_id(conn)
        if dono and dono != user_id:
            send(dono, f"🆘 Novo chamado #{chamado_id} de "
                       f"<code>{user_id}</code>:\n{html.escape(arg)}\n\n"
                       f"Responder: /responder {chamado_id} texto · "
                       f"Fechar: /fecharsuporte {chamado_id}")
    elif comando == "processorstatus":
        send(chat_id, texto_processorstatus(conn))
    elif comando == "securitycheck":
        send(chat_id, texto_securitycheck(conn))
    elif comando in ("testreset", "testquota", "testreservation",
                     "testfailure"):
        send(chat_id, testes_internos(conn, comando))
    elif comando == "canceloldprocess":
        n = cancelar_pendentes(conn, antigas_minutos=15)
        send(chat_id, f"Processos antigos cancelados: {n}.")
    elif comando == "ativarplano":
        pedacos = arg.split()
        try:
            alvo = int(pedacos[0])
            plano = pedacos[1].lower()
            dias = int(pedacos[2]) if len(pedacos) > 2 else 30
            registrar_usuario(conn, {"id": alvo})
            fim = ativar_plano(conn, alvo, plano, dias=dias)
            send(chat_id, f"✅ Plano {PLANOS[plano]['nome']} ativado pra "
                          f"<code>{alvo}</code> até "
                          f"{fim.astimezone(TZ_SP).strftime('%d/%m/%Y')}.")
            idioma_alvo = idioma_de(conn, alvo)
            send(alvo, "🎉 <b>Plano ativado!</b>\n\n"
                 + texto_meu_plano(conn, alvo, idioma_alvo),
                 botoes_menu(idioma_alvo))
        except Exception:
            send(chat_id, "Uso: /ativarplano <user_id> <bronze|silver|gold> "
                          "[dias]")
    elif comando == "responder":
        pedacos = arg.split(maxsplit=1)
        if len(pedacos) < 2 or not pedacos[0].isdigit():
            send(chat_id, "Uso: /responder <id> <texto>")
            return
        alvo = responder_chamado(conn, int(pedacos[0]), user_id, pedacos[1])
        if alvo is None:
            send(chat_id, "Chamado não encontrado ou já fechado.")
        else:
            send(alvo, f"💬 Suporte (chamado #{pedacos[0]}):\n"
                       f"{html.escape(pedacos[1])}")
            send(chat_id, "Resposta enviada. ✅")
    elif comando == "fecharsuporte":
        if arg.isdigit() and fechar_chamado(conn, int(arg)):
            send(chat_id, f"Chamado #{arg} fechado. ✅")
        else:
            send(chat_id, "Uso: /fecharsuporte <id> (chamado aberto)")
    # --- mídia encaminhada (protegida também é devolvida)
    elif extrair_midia(msg):
        grupo = msg.get("media_group_id")
        detalhe = f"album:{grupo}" if grupo else "encaminhada"
        processar_pedido(
            conn, chat_id, user_id, idioma, "encaminhada", detalhe,
            lambda: devolver_midia(chat_id, msg, idioma, conn))
    # --- link / texto
    else:
        tipo, alvo, message_id = interpretar_texto(texto)
        if tipo == "privado":
            if not tem_sessao(user_id):
                log_evento(conn, "recusa_privado", f"user={user_id}")
                send(chat_id, t(idioma, "private"), botoes_voltar(idioma))
                return
            send(chat_id, t(idioma, "searching_conta"))
            processar_pedido(
                conn, chat_id, user_id, idioma, "link_privado",
                f"c/{alvo}/{message_id}",
                lambda: mt_entregar(user_id, alvo, message_id))
        elif tipo == "convite":
            if not tem_sessao(user_id):
                send(chat_id, t(idioma, "private"), botoes_voltar(idioma))
                return
            send(chat_id, t(idioma, "searching_conta"))
            processar_pedido(
                conn, chat_id, user_id, idioma, "convite", f"+{alvo}",
                lambda: mt_entregar(user_id, alvo, 0, convite=True))
        elif tipo == "so_id":
            send(chat_id, t(idioma, "only_id", id=message_id),
                 botoes_voltar(idioma))
        elif tipo == "publico":
            send(chat_id, t(idioma, "searching"))

            def entregar():
                if trazer_do_link(chat_id, alvo, message_id, idioma, conn,
                                  avisar=not tem_sessao(user_id)):
                    return True
                if tem_sessao(user_id):
                    if mt_entregar(user_id, alvo, message_id):
                        return True
                    send(chat_id, t(idioma, "error"))
                return False

            processar_pedido(conn, chat_id, user_id, idioma, "link",
                             f"@{alvo}/{message_id}", entregar)
        elif texto:
            send(chat_id, t(idioma, "menu"), botoes_menu(idioma))


def main() -> None:
    global BOT_ID
    if MT_ATIVO:
        _loop_mt()
        resp = api("getMe", timeout=30)
        if resp.get("ok"):
            BOT_ID = (resp.get("result") or {}).get("id")
    else:
        print("MTProto desligado: defina API_ID e API_HASH.", flush=True)

    conn = db()
    offset = int(get_state(conn, "offset", "0"))
    print("Save Aí rodando (long polling)…", flush=True)
    while True:
        try:
            resp = api(
                "getUpdates",
                {"offset": offset, "timeout": 50,
                 "allowed_updates": ["message", "callback_query"]},
                timeout=65,
            )
        except Exception as e:
            print(f"erro no getUpdates: {e}", flush=True)
            log_evento(conn, "erro_getupdates", str(e), nivel="erro")
            time.sleep(10)
            continue
        if not resp.get("ok"):
            print(f"Telegram recusou: {resp.get('description')}", flush=True)
            time.sleep(15)
            continue
        for update in resp.get("result", []):
            offset = update["update_id"] + 1
            try:
                tratar_update(conn, update)
            except Exception as e:
                print(f"erro tratando update {update.get('update_id')}: {e}",
                      flush=True)
                log_evento(conn, "erro_update", str(e), nivel="erro")
            set_state(conn, "offset", offset)


if __name__ == "__main__":
    main()