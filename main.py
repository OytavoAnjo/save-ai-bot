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

# Mensagens principais nos 10 idiomas. Fallback: pt.
# Identidade visual: 📥 Save Aí, divisória ━, cards com emoji por plano.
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
        "login_ok": """✅ <b>CONTA LOGADA COM SUCESSO</b>
━━━━━━━━━━━━━━
Tudo certo. Agora manda o link do canal privado ou protegido que eu trago a mídia. 📥""",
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
        "login_ok": """✅ <b>ACCOUNT LOGGED IN</b>
━━━━━━━━━━━━━━
All set. Now send the private/protected link and I'll fetch the media. 📥""",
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
<i