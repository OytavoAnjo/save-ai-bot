#!/usr/bin/env python3
"""Save Aí Oficial — mídia de canal/grupo público E privado/protegido.

Aberto pra todo mundo, com planos FREE/BRONZE/SILVER/GOLD, cota diária,
suporte e multilíngue. Como usar, no privado do bot:
- Link de mensagem: https://t.me/<canal>/<id>
- Link privado: https://t.me/c/<canal_id>/<id>
- Convite de canal: https://t.me/+<hash>
- Ou: @<canal> <id>
- Ou encaminhar a mídia: o bot devolve como arquivo, pra salvar.

Duas camadas:
1. Bot API (padrão) — canal/grupo público sem proteção.
2. MTProto com sessão de conta (/login) — canal/grupo privado, convite e
   conteúdo com has_protected_content. A conta logada baixa, o bot entrega.
"""
from __future__ import annotations

import asyncio
import hashlib
import html
import json
import os
import re
import secrets
import sqlite3
import subprocess
import sys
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
🔐 <i>Canal privado ou protegido só sai com a sua conta conectada — usa /login.</i>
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
Pode ser que o número da mensagem não exista, que ela não tenha mídia, ou que o arquivo seja grande demais.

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
}

# Preenchimento dos demais idiomas: o que faltar cai no pt.
for _codigo in IDIOMAS:
    if _codigo not in TEXTOS:
        TEXTOS[_codigo] = {}
    for _chave, _valor in TEXTOS["pt"].items():
        TEXTOS[_codigo].setdefault(_chave, _valor)

TEXTOS["en"].update({
    "private": """🔒 <b>THAT LINK IS PRIVATE</b>
━━━━━━━━━━━━━━
To fetch from a private channel/group, connect your account first: /login

Then send the link again. ✅""",
    "protected": """🛡️ <b>PROTECTED CONTENT</b>
━━━━━━━━━━━━━━
That channel/group blocked saving. To fetch it anyway, connect your account: /login

Then send the link again. ✅""",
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
    "logout_ok": """👋 <b>ACCOUNT DISCONNECTED</b>
━━━━━━━━━━━━━━
Session revoked. To connect again: /login""",
})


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
               voltar="⬅️ Voltar ao menu", pagar="💳 Pagar agora"),
    "en": dict(planos="💎 Plans", meuplano="👤 My plan", idioma="🌐 Language",
               ajuda="❓ Help", suporte="🆘 Support",
               voltar="⬅️ Back to menu", pagar="💳 Pay now"),
    "es": dict(planos="💎 Planes", meuplano="👤 Mi plan", idioma="🌐 Idioma",
               ajuda="❓ Ayuda", suporte="🆘 Soporte",
               voltar="⬅️ Volver al menú", pagar="💳 Pagar ahora"),
    "it": dict(planos="💎 Piani", meuplano="👤 Il mio piano", idioma="🌐 Lingua",
               ajuda="❓ Aiuto", suporte="🆘 Supporto",
               voltar="⬅️ Torna al menu", pagar="💳 Paga ora"),
    "fr": dict(planos="💎 Plans", meuplano="👤 Mon plan", idioma="🌐 Langue",
               ajuda="❓ Aide", suporte="🆘 Support",
               voltar="⬅️ Retour au menu", pagar="💳 Payer"),
    "de": dict(planos="💎 Pläne", meuplano="👤 Mein Plan", idioma="🌐 Sprache",
               ajuda="❓ Hilfe", suporte="🆘 Support",
               voltar="⬅️ Zurück zum Menü", pagar="💳 Jetzt zahlen"),
    "ru": dict(planos="💎 Планы", meuplano="👤 Мой план", idioma="🌐 Язык",
               ajuda="❓ Помощь", suporte="🆘 Поддержка",
               voltar="⬅️ Назад в меню", pagar="💳 Оплатить"),
    "ja": dict(planos="💎 プラン", meuplano="👤 マイプラン", idioma="🌐 言語",
               ajuda="❓ ヘルプ", suporte="🆘 サポート",
               voltar="⬅️ メニューに戻る", pagar="💳 今すぐ支払う"),
    "zh": dict(planos="💎 套餐", meuplano="👤 我的套餐", idioma="🌐 语言",
               ajuda="❓ 帮助", suporte="🆘 支持",
               voltar="⬅️ 返回菜单", pagar="💳 立即付款"),
    "th": dict(planos="💎 แพ็กเกจ", meuplano="👤 แพ็กเกจของฉัน",
               idioma="🌐 ภาษา", ajuda="❓ ช่วยเหลือ",
               suporte="🆘 ฝ่ายสนับสนุน", voltar="⬅️ กลับไปเมนู",
               pagar="💳 ชำระเงินเลย"),
}
BANDEIRAS = {"pt": "🇧🇷", "en": "🇬🇧", "es": "🇪🇸", "it": "🇮🇹", "fr": "🇫🇷",
             "de": "🇩🇪", "ru": "🇷🇺", "ja": "🇯🇵", "zh": "🇨🇳", "th": "🇹🇭"}
EMOJI_PLANO = {"free": "🆓", "bronze": "🥉", "silver": "🥈", "gold": "👑"}


def rotulo(idioma: str, chave: str) -> str:
    return ROTULOS.get(idioma, ROTULOS["en"])[chave]


def _btn(texto: str, callback: str) -> dict:
    return {"text": texto, "callback_data": callback}


def botoes_voltar(idioma: str):
    return [[_btn(rotulo(idioma, "voltar"), "menu:voltar")]]


def botoes_menu(idioma: str):
    return [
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
    if msg.get("has_protected_content"):
        send(chat_id, t(idioma, "protected"))
        return False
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
    resp = api("getChat", {"chat_id": f"@{username}"}, timeout=30)
    if not resp.get("ok"):
        if avisar:
            send(chat_id, t(idioma, "not_found"))
        return False
    chat = resp.get("result") or {}
    if chat.get("has_protected_content"):
        if avisar:
            send(chat_id, t(idioma, "protected"))
        if conn is not None:
            log_evento(conn, "recusa_protegido", f"@{username}/{message_id}")
        return False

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
            caminho = await c.download_media(msg, file=tempfile_dir())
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


def tempfile_dir() -> str:
    import tempfile
    return tempfile.mkdtemp() + "/"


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
                import shutil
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

    # mídia que o próprio bot entregou pela conta volta como update: ignora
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

    if comando == "start" and arg and not dono_id(conn):
        esperado = claim_code_hash()
        enviado = hashlib.sha256(arg.strip().upper().encode()).hexdigest()
        if esperado and enviado == esperado:
            set_state(conn, "dono_id", user_id)
            log_evento(conn, "dono_vinculado", f"user={user_id}")
            send(chat_id, "👑 <b>Pronto, você é o dono desse bot!</b> ✅\n\n"
                 + t(idioma, "menu"), botoes_menu(idioma))
            return

    # login em andamento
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
        if not tem_sessao(user_id):
            send(chat_id, t(idioma, "session_off"), botoes_voltar(idioma))
            return
        nome = mt_usuario(user_id)
        if not nome:
            send(chat_id, t(idioma, "session_off"), botoes_voltar(idioma))
            return
        send(chat_id, t(idioma, "session_on", username=nome),
             botoes_voltar(idioma))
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
    # --- mídia encaminhada
    elif extrair_midia(msg):
        grupo = msg.get("media_group_id")
        detalhe = f"album:{grupo}" if grupo else "encaminhada"

        def entregar():
            if devolver_midia(chat_id, msg, idioma, conn):
                return True
            if tem_sessao(user_id):
                return False  # mídia já recebida, sem re-download
            return False

        processar_pedido(conn, chat_id, user_id, idioma, "encaminhada",
                         detalhe, entregar)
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