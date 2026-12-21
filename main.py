#!/usr/bin/env python3
"""Save Aí Oficial (versão permitida): mídia de canal/grupo PÚBLICO.

Aberto pra todo mundo, com planos FREE/BRONZE/SILVER/GOLD, cota diária,
suporte e multilíngue. Como usar, no privado do bot:
- Link público da mensagem: https://t.me/<canal>/<id>
- Ou: @<canal> <id>
- Ou encaminhar a mídia: o bot devolve como arquivo, pra salvar.

Limites de propósito (inegociáveis nesta versão):
- Link privado (t.me/c/... ou convite t.me/+...) é recusado.
- Canal/grupo com conteúdo protegido (has_protected_content) é recusado.
- NÃO há login por telefone/QR, sessão de conta nem acesso a publicação
  privada. /login, /loginqr e /loginstatus só explicam isso.
"""
from __future__ import annotations

import hashlib
import html
import json
import os
import re
import secrets
import sqlite3
import sys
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

BASE = Path(__file__).resolve().parent
DB_PATH = Path(os.environ.get("SAVEAI_DB", BASE / "dados.db"))
CONFIG_PATH = BASE / "config.json"
CREDENTIAL_NAME = "custom.telegram-salvar-midia"
API_HOST = "api.telegram.org"
INICIO_PROCESSO = time.time()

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
TEXTOS = {
    "pt": {
        "menu": "Oi! Eu sou o <b>Save Aí</b> 📥\nManda o link de uma mensagem de canal/grupo <b>público</b> (<code>https://t.me/canal/123</code>), ou <code>@canal 123</code>, ou encaminha a mídia aqui que eu devolvo como arquivo pra salvar.",
        "help": "Como usar:\n• Link público: <code>https://t.me/canal/123</code>\n• <code>@canal 123</code>\n• Encaminha a mídia aqui, que eu devolvo como arquivo\n\nComandos: /mypremium (seu plano), /upgrade (planos), /language (idioma), /status (suas solicitações), /suporte (ajuda), /myid.\nCanal/grupo privado ou com salvamento bloqueado pelo dono eu não consigo trazer.",
        "plans": "Planos do Save Aí:\n• <b>FREE</b> — grátis, 2 arquivos/dia\n• <b>BRONZE</b> — R$ 9,90/mês, 20 arquivos/dia\n• <b>SILVER</b> — R$ 19,90/mês, 100 arquivos/dia\n• <b>GOLD</b> — R$ 39,90/mês, arquivos ilimitados\n\nPra assinar: /buy bronze, /buy silver ou /buy gold.",
        "quota": "Sua cota de hoje acabou ({limite} arquivos/dia no seu plano). 😕\nEla renova à meia-noite (horário de Brasília), ou faz upgrade com /upgrade pra baixar mais hoje.",
        "error": "Não consegui trazer essa mensagem. 😕\nPode ser ID inexistente, mensagem sem mídia, ou arquivo/áudio (a prévia pública só mostra foto e vídeo). Nesse caso, encaminha a mídia aqui que eu devolvo como arquivo.",
        "support": "Pra falar com o suporte, manda: <code>/suporte sua mensagem</code>",
        "support_opened": "Chamado #{id} aberto ✅ A administração foi avisada e responde por aqui.",
        "private": "Esse link é de canal/grupo <b>privado</b> (t.me/c/... ou convite), e esse eu não consigo trazer.\nSó funciona com canal/grupo público: <code>https://t.me/canal/123</code>",
        "protected": "Esse canal/grupo tem o conteúdo protegido pelo dono (salvamento bloqueado), então não consigo trazer mídia dele.",
        "unavailable": "Essa função não faz parte desta versão do Save Aí. Aqui não há login de conta do Telegram nem acesso a conteúdo privado/protegido — só mídia de canal/grupo público.",
        "checkout_missing": "O checkout do plano {plano} ainda não foi configurado. 😕\nSua referência é <code>{referencia}</code>. Fala com o suporte (/suporte) pra concluir a assinatura.",
        "buy_intro": "Plano <b>{plano}</b> — R$ {preco}/mês.\nReferência: <code>{referencia}</code>\nPaga aqui: {url}\nAssim que o pagamento for confirmado, seu plano é ativado por 30 dias.",
        "searching": "Buscando… 🔎",
        "done": "📥 Pronto — toca e segura na mídia pra salvar.",
        "only_id": "Só o número do ID não diz de qual canal é a mídia. 😅 Manda o link completo ou <code>@canal {id}</code>.",
        "not_found": "Não achei esse canal/grupo público. Confere se o nome está certo e se ele é público mesmo.",
        "choose_language": "Escolhe seu idioma:",
        "myplan": "Seu plano: <b>{plano}</b>\nUsado hoje: {usado} de {limite} arquivos\nValidade: {validade}",
        "cancelled": "Operações pendentes canceladas: {n}.",
        "status_empty": "Você ainda não tem solicitações.",
    },
    "en": {
        "menu": "Hi! I'm <b>Save Aí</b> 📥\nSend a link from a <b>public</b> channel/group (<code>https://t.me/channel/123</code>), or <code>@channel 123</code>, or forward the media here and I'll send it back as a file to save.",
        "help": "How to use:\n• Public link: <code>https://t.me/channel/123</code>\n• <code>@channel 123</code>\n• Forward media here and I'll return it as a file\n\nCommands: /mypremium (your plan), /upgrade (plans), /language, /status (your requests), /suporte (support), /myid.\nI can't fetch from private channels/groups or ones with saving blocked by the owner.",
        "plans": "Save Aí plans:\n• <b>FREE</b> — free, 2 files/day\n• <b>BRONZE</b> — R$ 9.90/month, 20 files/day\n• <b>SILVER</b> — R$ 19.90/month, 100 files/day\n• <b>GOLD</b> — R$ 39.90/month, unlimited files\n\nTo subscribe: /buy bronze, /buy silver or /buy gold.",
        "quota": "Your quota for today is over ({limite} files/day on your plan). 😕\nIt renews at midnight (Brasília time), or upgrade with /upgrade to download more today.",
        "error": "I couldn't fetch that message. 😕\nThe ID may not exist, the message may have no media, or it's a file/audio (the public preview only shows photos and videos). In that case, forward the media here and I'll return it as a file.",
        "support": "To contact support, send: <code>/suporte your message</code>",
        "support_opened": "Ticket #{id} opened ✅ The admin team was notified and will reply here.",
        "private": "That link is from a <b>private</b> channel/group (t.me/c/... or invite), and I can't fetch those.\nOnly public channels/groups work: <code>https://t.me/channel/123</code>",
        "protected": "That channel/group has protected content (saving blocked by the owner), so I can't fetch media from it.",
        "unavailable": "That feature is not part of this version of Save Aí. There is no Telegram account login or access to private/protected content here — only media from public channels/groups.",
        "checkout_missing": "Checkout for the {plano} plan is not configured yet. 😕\nYour reference is <code>{referencia}</code>. Contact support (/suporte) to finish subscribing.",
        "buy_intro": "Plan <b>{plano}</b> — R$ {preco}/month.\nReference: <code>{referencia}</code>\nPay here: {url}\nOnce payment is confirmed, your plan is active for 30 days.",
        "searching": "Searching… 🔎",
        "done": "📥 Done — press and hold the media to save it.",
        "only_id": "The ID number alone doesn't say which channel it is. 😅 Send the full link or <code>@channel {id}</code>.",
        "not_found": "I couldn't find that public channel/group. Check the name and that it's really public.",
        "choose_language": "Choose your language:",
        "myplan": "Your plan: <b>{plano}</b>\nUsed today: {usado} of {limite} files\nValid until: {validade}",
        "cancelled": "Pending operations cancelled: {n}.",
        "status_empty": "You have no requests yet.",
    },
    "es": {
        "menu": "¡Hola! Soy <b>Save Aí</b> 📥\nEnvía el enlace de un canal/grupo <b>público</b> (<code>https://t.me/canal/123</code>), o <code>@canal 123</code>, o reenvía el medio aquí y te lo devuelvo como archivo para guardar.",
        "help": "Cómo usar:\n• Enlace público: <code>https://t.me/canal/123</code>\n• <code>@canal 123</code>\n• Reenvía el medio aquí y lo devuelvo como archivo\n\nComandos: /mypremium (tu plan), /upgrade (planes), /language (idioma), /status (tus solicitudes), /suporte (soporte), /myid.\nNo puedo traer de canales/grupos privados ni con guardado bloqueado por el dueño.",
        "plans": "Planes de Save Aí:\n• <b>FREE</b> — gratis, 2 archivos/día\n• <b>BRONZE</b> — R$ 9,90/mes, 20 archivos/día\n• <b>SILVER</b> — R$ 19,90/mes, 100 archivos/día\n• <b>GOLD</b> — R$ 39,90/mes, archivos ilimitados\n\nPara suscribirte: /buy bronze, /buy silver o /buy gold.",
        "quota": "Tu cuota de hoy se acabó ({limite} archivos/día en tu plan). 😕\nSe renueva a medianoche (hora de Brasilia), o mejora con /upgrade para bajar más hoy.",
        "error": "No pude traer ese mensaje. 😕\nPuede que el ID no exista, que no tenga medio, o que sea archivo/audio (la vista previa pública solo muestra foto y video). En ese caso, reenvía el medio aquí y lo devuelvo como archivo.",
        "support": "Para hablar con soporte, envía: <code>/suporte tu mensaje</code>",
        "support_opened": "Ticket #{id} abierto ✅ La administración fue avisada y responde por aquí.",
        "private": "Ese enlace es de un canal/grupo <b>privado</b> (t.me/c/... o invitación), y no puedo traerlo.\nSolo funciona con canal/grupo público: <code>https://t.me/canal/123</code>",
        "protected": "Ese canal/grupo tiene el contenido protegido por el dueño (guardado bloqueado), así que no puedo traer medios de ahí.",
        "unavailable": "Esa función no forma parte de esta versión de Save Aí. Aquí no hay inicio de sesión de cuenta de Telegram ni acceso a contenido privado/protegido — solo medios de canal/grupo público.",
        "checkout_missing": "El pago del plan {plano} aún no está configurado. 😕\nTu referencia es <code>{referencia}</code>. Habla con soporte (/suporte) para completar la suscripción.",
        "buy_intro": "Plan <b>{plano}</b> — R$ {preco}/mes.\nReferencia: <code>{referencia}</code>\nPaga aquí: {url}\nCuando se confirme el pago, tu plan se activa por 30 días.",
        "searching": "Buscando… 🔎",
        "done": "📥 Listo — mantén presionado el medio para guardarlo.",
        "only_id": "Solo el número de ID no dice de qué canal es. 😅 Envía el enlace completo o <code>@canal {id}</code>.",
        "not_found": "No encontré ese canal/grupo público. Revisa el nombre y que sea público de verdad.",
        "choose_language": "Elige tu idioma:",
        "myplan": "Tu plan: <b>{plano}</b>\nUsado hoy: {usado} de {limite} archivos\nValidez: {validade}",
        "cancelled": "Operaciones pendientes canceladas: {n}.",
        "status_empty": "Aún no tienes solicitudes.",
    },
    "it": {
        "menu": "Ciao! Sono <b>Save Aí</b> 📥\nInvia il link di un canale/gruppo <b>pubblico</b> (<code>https://t.me/canale/123</code>), oppure <code>@canale 123</code>, o inoltra il media qui e te lo rimando come file da salvare.",
        "help": "Come usarlo:\n• Link pubblico: <code>https://t.me/canale/123</code>\n• <code>@canale 123</code>\n• Inoltra il media qui e lo rimando come file\n\nComandi: /mypremium (il tuo piano), /upgrade (piani), /language (lingua), /status (le tue richieste), /suporte (supporto), /myid.\nNon posso prendere da canali/gruppi privati o con salvataggio bloccato dal proprietario.",
        "plans": "Piani Save Aí:\n• <b>FREE</b> — gratis, 2 file/giorno\n• <b>BRONZE</b> — R$ 9,90/mese, 20 file/giorno\n• <b>SILVER</b> — R$ 19,90/mese, 100 file/giorno\n• <b>GOLD</b> — R$ 39,90/mese, file illimitati\n\nPer abbonarti: /buy bronze, /buy silver o /buy gold.",
        "quota": "La tua quota di oggi è finita ({limite} file/giorno nel tuo piano). 😕\nSi rinnova a mezzanotte (ora di Brasilia), oppure fai upgrade con /upgrade.",
        "error": "Non sono riuscito a prendere quel messaggio. 😕\nForse l'ID non esiste, non c'è media, o è un file/audio (l'anteprima pubblica mostra solo foto e video). In quel caso inoltra il media qui e lo rimando come file.",
        "support": "Per il supporto, invia: <code>/suporte il tuo messaggio</code>",
        "support_opened": "Ticket #{id} aperto ✅ L'amministrazione è stata avvisata e risponde qui.",
        "private": "Quel link è di un canale/gruppo <b>privato</b> (t.me/c/... o invito) e non posso prenderlo.\nFunziona solo con canale/gruppo pubblico: <code>https://t.me/canale/123</code>",
        "protected": "Quel canale/gruppo ha contenuti protetti dal proprietario (salvataggio bloccato), quindi non posso prendere media da lì.",
        "unavailable": "Questa funzione non fa parte di questa versione di Save Aí. Qui non c'è login dell'account Telegram né accesso a contenuti privati/protetti — solo media da canale/gruppo pubblico.",
        "checkout_missing": "Il checkout del piano {plano} non è ancora configurato. 😕\nIl tuo riferimento è <code>{referencia}</code>. Contatta il supporto (/suporte) per completare l'abbonamento.",
        "buy_intro": "Piano <b>{plano}</b> — R$ {preco}/mese.\nRiferimento: <code>{referencia}</code>\nPaga qui: {url}\nAppena il pagamento è confermato, il piano è attivo per 30 giorni.",
        "searching": "Cerco… 🔎",
        "done": "📥 Fatto — tieni premuto il media per salvarlo.",
        "only_id": "Il solo numero ID non dice di quale canale è. 😅 Invia il link completo o <code>@canale {id}</code>.",
        "not_found": "Non ho trovato quel canale/gruppo pubblico. Controlla il nome e che sia davvero pubblico.",
        "choose_language": "Scegli la tua lingua:",
        "myplan": "Il tuo piano: <b>{plano}</b>\nUsati oggi: {usado} di {limite} file\nValido fino a: {validade}",
        "cancelled": "Operazioni in attesa annullate: {n}.",
        "status_empty": "Non hai ancora richieste.",
    },
    "fr": {
        "menu": "Salut ! Je suis <b>Save Aí</b> 📥\nEnvoie le lien d'un canal/groupe <b>public</b> (<code>https://t.me/canal/123</code>), ou <code>@canal 123</code>, ou transfère le média ici et je te le renvoie en fichier à enregistrer.",
        "help": "Comment l'utiliser :\n• Lien public : <code>https://t.me/canal/123</code>\n• <code>@canal 123</code>\n• Transfère le média ici, je le renvoie en fichier\n\nCommandes : /mypremium (ton plan), /upgrade (plans), /language (langue), /status (tes demandes), /suporte (support), /myid.\nJe ne peux pas prendre dans les canaux/groupes privés ou avec sauvegarde bloquée par le propriétaire.",
        "plans": "Plans Save Aí :\n• <b>FREE</b> — gratuit, 2 fichiers/jour\n• <b>BRONZE</b> — R$ 9,90/mois, 20 fichiers/jour\n• <b>SILVER</b> — R$ 19,90/mois, 100 fichiers/jour\n• <b>GOLD</b> — R$ 39,90/mois, fichiers illimités\n\nPour t'abonner : /buy bronze, /buy silver ou /buy gold.",
        "quota": "Ton quota du jour est épuisé ({limite} fichiers/jour dans ton plan). 😕\nIl se renouvelle à minuit (heure de Brasília), ou passe à un plan supérieur avec /upgrade.",
        "error": "Je n'ai pas pu récupérer ce message. 😕\nL'ID n'existe peut-être pas, il n'y a pas de média, ou c'est un fichier/audio (l'aperçu public ne montre que photo et vidéo). Dans ce cas, transfère le média ici et je le renvoie en fichier.",
        "support": "Pour le support, envoie : <code>/suporte ton message</code>",
        "support_opened": "Ticket #{id} ouvert ✅ L'administration a été prévenue et répond ici.",
        "private": "Ce lien vient d'un canal/groupe <b>privé</b> (t.me/c/... ou invitation), je ne peux pas le récupérer.\nSeuls les canaux/groupes publics marchent : <code>https://t.me/canal/123</code>",
        "protected": "Ce canal/groupe a un contenu protégé par le propriétaire (sauvegarde bloquée), je ne peux donc pas en prendre de média.",
        "unavailable": "Cette fonction ne fait pas partie de cette version de Save Aí. Ici, pas de connexion de compte Telegram ni d'accès au contenu privé/protégé — seulement les médias de canal/groupe public.",
        "checkout_missing": "Le paiement du plan {plano} n'est pas encore configuré. 😕\nTa référence : <code>{referencia}</code>. Contacte le support (/suporte) pour terminer l'abonnement.",
        "buy_intro": "Plan <b>{plano}</b> — R$ {preco}/mois.\nRéférence : <code>{referencia}</code>\nPaie ici : {url}\nDès le paiement confirmé, ton plan est actif 30 jours.",
        "searching": "Recherche… 🔎",
        "done": "📥 Prêt — appuie longuement sur le média pour l'enregistrer.",
        "only_id": "Le numéro d'ID seul ne dit pas de quel canal il s'agit. 😅 Envoie le lien complet ou <code>@canal {id}</code>.",
        "not_found": "Je n'ai pas trouvé ce canal/groupe public. Vérifie le nom et qu'il est bien public.",
        "choose_language": "Choisis ta langue :",
        "myplan": "Ton plan : <b>{plano}</b>\nUtilisés aujourd'hui : {usado} sur {limite} fichiers\nValide jusqu'au : {validade}",
        "cancelled": "Opérations en attente annulées : {n}.",
        "status_empty": "Tu n'as pas encore de demandes.",
    },
    "de": {
        "menu": "Hi! Ich bin <b>Save Aí</b> 📥\nSchick den Link aus einem <b>öffentlichen</b> Kanal/einer Gruppe (<code>https://t.me/kanal/123</code>) oder <code>@kanal 123</code>, oder leite die Medien hier weiter und ich schicke sie als Datei zum Speichern zurück.",
        "help": "So geht's:\n• Öffentlicher Link: <code>https://t.me/kanal/123</code>\n• <code>@kanal 123</code>\n• Medien hier weiterleiten, ich schicke sie als Datei zurück\n\nBefehle: /mypremium (dein Plan), /upgrade (Pläne), /language (Sprache), /status (deine Anfragen), /suporte (Support), /myid.\nAus privaten Kanälen/Gruppen oder mit vom Inhaber blockiertem Speichern kann ich nichts holen.",
        "plans": "Save-Aí-Pläne:\n• <b>FREE</b> — kostenlos, 2 Dateien/Tag\n• <b>BRONZE</b> — R$ 9,90/Monat, 20 Dateien/Tag\n• <b>SILVER</b> — R$ 19,90/Monat, 100 Dateien/Tag\n• <b>GOLD</b> — R$ 39,90/Monat, unbegrenzte Dateien\n\nAbonnieren: /buy bronze, /buy silver oder /buy gold.",
        "quota": "Dein Tageslimit ist erreicht ({limite} Dateien/Tag in deinem Plan). 😕\nEs erneuert sich um Mitternacht (Brasília-Zeit), oder upgrade mit /upgrade.",
        "error": "Ich konnte diese Nachricht nicht holen. 😕\nVielleicht gibt es die ID nicht, es gibt keine Medien, oder es ist eine Datei/ein Audio (die öffentliche Vorschau zeigt nur Foto und Video). Leite die Medien dann hier weiter, ich schicke sie als Datei zurück.",
        "support": "Für Support schick: <code>/suporte deine Nachricht</code>",
        "support_opened": "Ticket #{id} geöffnet ✅ Die Verwaltung wurde benachrichtigt und antwortet hier.",
        "private": "Dieser Link ist aus einem <b>privaten</b> Kanal/einer Gruppe (t.me/c/... oder Einladung), den kann ich nicht holen.\nNur öffentliche Kanäle/Gruppen gehen: <code>https://t.me/kanal/123</code>",
        "protected": "Dieser Kanal/diese Gruppe hat geschützte Inhalte (Speichern vom Inhaber blockiert), also kann ich daraus keine Medien holen.",
        "unavailable": "Diese Funktion ist nicht Teil dieser Save-Aí-Version. Hier gibt es keinen Telegram-Konto-Login und keinen Zugriff auf private/geschützte Inhalte — nur Medien aus öffentlichen Kanälen/Gruppen.",
        "checkout_missing": "Der Checkout für den Plan {plano} ist noch nicht eingerichtet. 😕\nDeine Referenz: <code>{referencia}</code>. Schreib dem Support (/suporte), um das Abo abzuschließen.",
        "buy_intro": "Plan <b>{plano}</b> — R$ {preco}/Monat.\nReferenz: <code>{referencia}</code>\nHier zahlen: {url}\nNach bestätigter Zahlung ist dein Plan 30 Tage aktiv.",
        "searching": "Suche… 🔎",
        "done": "📥 Fertig — Medien gedrückt halten, um zu speichern.",
        "only_id": "Die ID-Nummer allein sagt nicht, welcher Kanal es ist. 😅 Schick den ganzen Link oder <code>@kanal {id}</code>.",
        "not_found": "Diesen öffentlichen Kanal/diese Gruppe habe ich nicht gefunden. Prüfe den Namen und ob er wirklich öffentlich ist.",
        "choose_language": "Wähle deine Sprache:",
        "myplan": "Dein Plan: <b>{plano}</b>\nHeute genutzt: {usado} von {limite} Dateien\nGültig bis: {validade}",
        "cancelled": "Ausstehende Vorgänge abgebrochen: {n}.",
        "status_empty": "Du hast noch keine Anfragen.",
    },
    "ru": {
        "menu": "Привет! Я <b>Save Aí</b> 📥\nПришли ссылку из <b>публичного</b> канала/группы (<code>https://t.me/canal/123</code>), или <code>@canal 123</code>, или перешли медиа сюда — верну его файлом для сохранения.",
        "help": "Как пользоваться:\n• Публичная ссылка: <code>https://t.me/canal/123</code>\n• <code>@canal 123</code>\n• Перешли медиа сюда — верну файлом\n\nКоманды: /mypremium (твой план), /upgrade (планы), /language (язык), /status (твои запросы), /suporte (поддержка), /myid.\nИз частных каналов/групп и там, где владелец заблокировал сохранение, я взять не могу.",
        "plans": "Планы Save Aí:\n• <b>FREE</b> — бесплатно, 2 файла/день\n• <b>BRONZE</b> — R$ 9,90/месяц, 20 файлов/день\n• <b>SILVER</b> — R$ 19,90/месяц, 100 файлов/день\n• <b>GOLD</b> — R$ 39,90/месяц, безлимитно\n\nПодписка: /buy bronze, /buy silver или /buy gold.",
        "quota": "Дневной лимит исчерпан ({limite} файлов/день в твоём плане). 😕\nОбновится в полночь (время Бразилиа), или улучши план через /upgrade.",
        "error": "Не удалось получить это сообщение. 😕\nВозможно, ID не существует, медиа нет, или это файл/аудио (публичный предпросмотр показывает только фото и видео). Тогда перешли медиа сюда — верну файлом.",
        "support": "В поддержку отправь: <code>/suporte твоё сообщение</code>",
        "support_opened": "Обращение #{id} открыто ✅ Администрация уведомлена и ответит здесь.",
        "private": "Эта ссылка из <b>частного</b> канала/группы (t.me/c/... или приглашение), её я получить не могу.\nРаботают только публичные каналы/группы: <code>https://t.me/canal/123</code>",
        "protected": "В этом канале/группе контент защищён владельцем (сохранение заблокировано), поэтому медиа оттуда я взять не могу.",
        "unavailable": "Эта функция не входит в эту версию Save Aí. Здесь нет входа в аккаунт Telegram и доступа к частному/защищённому контенту — только медиа из публичных каналов/групп.",
        "checkout_missing": "Оплата плана {plano} ещё не настроена. 😕\nТвой код: <code>{referencia}</code>. Напиши в поддержку (/suporte), чтобы завершить подписку.",
        "buy_intro": "План <b>{plano}</b> — R$ {preco}/месяц.\nКод: <code>{referencia}</code>\nОплата здесь: {url}\nПосле подтверждения оплаты план активен 30 дней.",
        "searching": "Ищу… 🔎",
        "done": "📥 Готово — нажми и держи медиа, чтобы сохранить.",
        "only_id": "Один номер ID не говорит, какой это канал. 😅 Пришли полную ссылку или <code>@canal {id}</code>.",
        "not_found": "Не нашёл этот публичный канал/группу. Проверь название и что он действительно публичный.",
        "choose_language": "Выбери язык:",
        "myplan": "Твой план: <b>{plano}</b>\nИспользовано сегодня: {usado} из {limite} файлов\nДействует до: {validade}",
        "cancelled": "Отменено ожидающих операций: {n}.",
        "status_empty": "У тебя пока нет запросов.",
    },
    "ja": {
        "menu": "こんにちは！<b>Save Aí</b> です 📥\n<b>公開</b>チャンネル/グループのリンク（<code>https://t.me/canal/123</code>）か <code>@canal 123</code> を送るか、メディアをここに転送してください。保存できるファイルで返します。",
        "help": "使い方:\n• 公開リンク: <code>https://t.me/canal/123</code>\n• <code>@canal 123</code>\n• メディアを転送すればファイルで返します\n\nコマンド: /mypremium（プラン）、/upgrade（プラン一覧）、/language（言語）、/status（リクエスト）、/suporte（サポート）、/myid。\n非公開チャンネル/グループや、所有者が保存をブロックしている場所からは取得できません。",
        "plans": "Save Aí プラン:\n• <b>FREE</b> — 無料、1日2ファイル\n• <b>BRONZE</b> — R$ 9.90/月、1日20ファイル\n• <b>SILVER</b> — R$ 19.90/月、1日100ファイル\n• <b>GOLD</b> — R$ 39.90/月、無制限\n\n登録: /buy bronze、/buy silver、/buy gold",
        "quota": "今日の上限に達しました（プラン上限 {limite} ファイル/日）。😕\n深夜0時（ブラジリア時間）に更新されます。/upgrade で増やせます。",
        "error": "そのメッセージを取得できませんでした。😕\nIDが存在しない、メディアがない、またはファイル/音声の可能性があります（公開プレビューは写真と動画のみ）。その場合はメディアをここに転送してください。",
        "support": "サポートへは: <code>/suporte メッセージ</code>",
        "support_opened": "チケット #{id} を開きました ✅ 管理者に通知済みです。ここで返信します。",
        "private": "そのリンクは<b>非公開</b>チャンネル/グループ（t.me/c/... や招待）のもので、取得できません。\n公開チャンネル/グループのみ対応: <code>https://t.me/canal/123</code>",
        "protected": "そのチャンネル/グループは所有者がコンテンツを保護しています（保存ブロック）。メディアを取得できません。",
        "unavailable": "この機能はこのバージョンの Save Aí にはありません。Telegramアカウントのログインや非公開/保護コンテンツへのアクセスはなく、公開チャンネル/グループのメディアのみです。",
        "checkout_missing": "{plano} プランの決済はまだ設定されていません。😕\n参照コード: <code>{referencia}</code>。登録完了のためサポート（/suporte）に連絡してください。",
        "buy_intro": "プラン <b>{plano}</b> — R$ {preco}/月。\n参照コード: <code>{referencia}</code>\n支払い: {url}\n支払い確認後、30日間有効になります。",
        "searching": "検索中… 🔎",
        "done": "📥 完了 — メディアを長押しして保存してください。",
        "only_id": "ID番号だけではチャンネルが分かりません。😅 完全なリンクか <code>@canal {id}</code> を送ってください。",
        "not_found": "その公開チャンネル/グループが見つかりません。名前と公開設定を確認してください。",
        "choose_language": "言語を選んでください:",
        "myplan": "あなたのプラン: <b>{plano}</b>\n今日の使用: {usado} / {limite} ファイル\n有効期限: {validade}",
        "cancelled": "保留中の操作をキャンセルしました: {n}。",
        "status_empty": "まだリクエストがありません。",
    },
    "zh": {
        "menu": "你好！我是 <b>Save Aí</b> 📥\n发送<b>公开</b>频道/群组的链接（<code>https://t.me/canal/123</code>），或 <code>@canal 123</code>，或把媒体转发到这里，我会以文件形式返回供你保存。",
        "help": "使用方法:\n• 公开链接: <code>https://t.me/canal/123</code>\n• <code>@canal 123</code>\n• 把媒体转发到这里，我以文件返回\n\n命令: /mypremium（你的套餐）、/upgrade（套餐）、/language（语言）、/status（你的请求）、/suporte（支持）、/myid。\n我无法从私人频道/群组或所有者禁止保存的地方获取。",
        "plans": "Save Aí 套餐:\n• <b>FREE</b> — 免费，每天2个文件\n• <b>BRONZE</b> — R$ 9.90/月，每天20个文件\n• <b>SILVER</b> — R$ 19.90/月，每天100个文件\n• <b>GOLD</b> — R$ 39.90/月，无限文件\n\n订阅: /buy bronze、/buy silver 或 /buy gold。",
        "quota": "你今天的额度已用完（套餐每天 {limite} 个文件）。😕\n午夜（巴西利亚时间）刷新，或用 /upgrade 升级。",
        "error": "无法获取该消息。😕\n可能是ID不存在、没有媒体，或是文件/音频（公开预览只显示照片和视频）。那种情况请把媒体转发到这里。",
        "support": "联系支持请发送: <code>/suporte 你的消息</code>",
        "support_opened": "工单 #{id} 已创建 ✅ 管理员已收到通知，会在这里回复。",
        "private": "该链接来自<b>私人</b>频道/群组（t.me/c/... 或邀请），我无法获取。\n只支持公开频道/群组: <code>https://t.me/canal/123</code>",
        "protected": "该频道/群组的内容受所有者保护（禁止保存），我无法从那里获取媒体。",
        "unavailable": "此功能不属于此版本的 Save Aí。这里没有 Telegram 账户登录，也无法访问私人/受保护内容——只有公开频道/群组的媒体。",
        "checkout_missing": "{plano} 套餐的付款尚未配置。😕\n你的参考码: <code>{referencia}</code>。请联系支持（/suporte）完成订阅。",
        "buy_intro": "套餐 <b>{plano}</b> — R$ {preco}/月。\n参考码: <code>{referencia}</code>\n在此付款: {url}\n付款确认后，套餐有效30天。",
        "searching": "搜索中… 🔎",
        "done": "📥 完成 — 长按媒体即可保存。",
        "only_id": "只有ID号码无法知道是哪个频道。😅 请发送完整链接或 <code>@canal {id}</code>。",
        "not_found": "找不到该公开频道/群组。请检查名称以及它是否真的公开。",
        "choose_language": "选择你的语言:",
        "myplan": "你的套餐: <b>{plano}</b>\n今日已用: {usado} / {limite} 个文件\n有效期至: {validade}",
        "cancelled": "已取消待处理操作: {n}。",
        "status_empty": "你还没有任何请求。",
    },
    "th": {
        "menu": "สวัสดี! ฉันคือ <b>Save Aí</b> 📥\nส่งลิงก์จากช่อง/กลุ่ม<b>สาธารณะ</b> (<code>https://t.me/canal/123</code>) หรือ <code>@canal 123</code> หรือส่งต่อสื่อมาที่นี่ แล้วฉันจะส่งกลับเป็นไฟล์ให้บันทึก",
        "help": "วิธีใช้:\n• ลิงก์สาธารณะ: <code>https://t.me/canal/123</code>\n• <code>@canal 123</code>\n• ส่งต่อสื่อมาที่นี่ ฉันจะส่งกลับเป็นไฟล์\n\nคำสั่ง: /mypremium (แพ็กเกจของคุณ), /upgrade (แพ็กเกจ), /language (ภาษา), /status (คำขอของคุณ), /suporte (ฝ่ายสนับสนุน), /myid\nฉันดึงจากช่อง/กลุ่มส่วนตัวหรือที่เจ้าของบล็อกการบันทึกไม่ได้",
        "plans": "แพ็กเกจ Save Aí:\n• <b>FREE</b> — ฟรี 2 ไฟล์/วัน\n• <b>BRONZE</b> — R$ 9.90/เดือน 20 ไฟล์/วัน\n• <b>SILVER</b> — R$ 19.90/เดือน 100 ไฟล์/วัน\n• <b>GOLD</b> — R$ 39.90/เดือน ไม่จำกัดไฟล์\n\nสมัคร: /buy bronze, /buy silver หรือ /buy gold",
        "quota": "โควตาวันนี้ของคุณหมดแล้ว ({limite} ไฟล์/วันในแพ็กเกจของคุณ) 😕\nจะรีเซ็ตตอนเที่ยงคืน (เวลาบราซิเลีย) หรืออัปเกรดด้วย /upgrade",
        "error": "ดึงข้อความนั้นไม่ได้ 😕\nID อาจไม่มีอยู่ ไม่มีสื่อ หรือเป็นไฟล์/เสียง (ตัวอย่างสาธารณะแสดงเฉพาะรูปและวิดีโอ) กรณีนั้นให้ส่งต่อสื่อมาที่นี่",
        "support": "ติดต่อฝ่ายสนับสนุน ส่ง: <code>/suporte ข้อความของคุณ</code>",
        "support_opened": "เปิดเคส #{id} แล้ว ✅ แจ้งผู้ดูแลแล้ว จะตอบที่นี่",
        "private": "ลิงก์นั้นมาจากช่อง/กลุ่ม<b>ส่วนตัว</b> (t.me/c/... หรือคำเชิญ) ฉันดึงไม่ได้\nใช้ได้เฉพาะช่อง/กลุ่มสาธารณะ: <code>https://t.me/canal/123</code>",
        "protected": "ช่อง/กลุ่มนั้นมีเนื้อหาที่เจ้าของป้องกันไว้ (บล็อกการบันทึก) ฉันจึงดึงสื่อจากที่นั่นไม่ได้",
        "unavailable": "ฟีเจอร์นี้ไม่มีใน Save Aí เวอร์ชันนี้ ที่นี่ไม่มีการเข้าสู่ระบบบัญชี Telegram และเข้าถึงเนื้อหาส่วนตัว/ที่ป้องกันไว้ไม่ได้ — เฉพาะสื่อจากช่อง/กลุ่มสาธารณะเท่านั้น",
        "checkout_missing": "การชำระเงินแพ็กเกจ {plano} ยังไม่ได้ตั้งค่า 😕\nรหัสอ้างอิงของคุณ: <code>{referencia}</code> ติดต่อฝ่ายสนับสนุน (/suporte) เพื่อสมัครให้เสร็จ",
        "buy_intro": "แพ็กเกจ <b>{plano}</b> — R$ {preco}/เดือน\nรหัสอ้างอิง: <code>{referencia}</code>\nชำระที่นี่: {url}\nเมื่อยืนยันการชำระเงิน แพ็กเกจจะใช้ได้ 30 วัน",
        "searching": "กำลังค้นหา… 🔎",
        "done": "📥 เสร็จแล้ว — กดสื่อค้างไว้เพื่อบันทึก",
        "only_id": "เลข ID อย่างเดียวไม่บอกว่าเป็นช่องไหน 😅 ส่งลิงก์เต็มหรือ <code>@canal {id}</code>",
        "not_found": "ไม่พบช่อง/กลุ่มสาธารณะนั้น ตรวจสอบชื่อและว่าเป็นสาธารณะจริง",
        "choose_language": "เลือกภาษาของคุณ:",
        "myplan": "แพ็กเกจของคุณ: <b>{plano}</b>\nใช้วันนี้: {usado} จาก {limite} ไฟล์\nใช้ได้ถึง: {validade}",
        "cancelled": "ยกเลิกการดำเนินการที่รออยู่: {n}",
        "status_empty": "คุณยังไม่มีคำขอ",
    },
}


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


def botoes_menu(idioma: str):
    rotulos = {
        "pt": ("📋 Planos", "👤 Meu plano", "🌐 Idioma", "🆘 Suporte"),
        "en": ("📋 Plans", "👤 My plan", "🌐 Language", "🆘 Support"),
    }.get(idioma, ("📋 Plans", "👤 My plan", "🌐 Language", "🆘 Support"))
    return [
        [{"text": rotulos[0], "callback_data": "menu:planos"},
         {"text": rotulos[1], "callback_data": "menu:meuplano"}],
        [{"text": rotulos[2], "callback_data": "menu:idioma"},
         {"text": rotulos[3], "callback_data": "menu:suporte"}],
    ]


def botoes_planos():
    return [[
        {"text": "BRONZE R$ 9,90", "callback_data": "buy:bronze"},
        {"text": "SILVER R$ 19,90", "callback_data": "buy:silver"},
        {"text": "GOLD R$ 39,90", "callback_data": "buy:gold"},
    ]]


def botoes_idiomas():
    itens = [{"text": nome, "callback_data": f"lang:{codigo}"}
             for codigo, nome in IDIOMAS.items()]
    return [itens[i:i + 2] for i in range(0, len(itens), 2)]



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


def config() -> dict:
    try:
        dados = json.loads(CONFIG_PATH.read_text())
        return dados if isinstance(dados, dict) else {}
    except Exception:
        return {}


def claim_code_hash() -> str | None:
    return config().get("claim_code_hash")


def checkout_url(plano: str) -> str:
    """URL de checkout Cakto do plano, de config.json (vazia = não configurado)."""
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
    """Cadastro automático pelo ID do Telegram; devolve o usuário."""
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
    """Plano vigente; assinatura vencida volta pra FREE. Dono é ilimitado."""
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
    """Reserva cota antes de processar. False = cota do dia esgotada."""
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
    """Arquivo entregue: sai da reserva e entra na contagem do dia."""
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
    """Falha no processamento: a reserva volta pra cota."""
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
    """Notificação de compra aprovada (webhook futuro). Idempotente:
    a mesma referência aprovada duas vezes ativa o plano uma vez só."""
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
    """Devolve o user_id dono do chamado, ou None se não existir/fechado."""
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
LINK_PUBLICO = re.compile(
    r"(?:https?://)?(?:t\.me|telegram\.me)/([A-Za-z][A-Za-z0-9_]{3,31})/(\d+)",
    re.IGNORECASE,
)
LINK_PRIVADO = re.compile(
    r"(?:t\.me|telegram\.me)/(?:c/\d+|\+|joinchat/)", re.IGNORECASE
)
ARROBA_ID = re.compile(r"^@?([A-Za-z][A-Za-z0-9_]{3,31})[\s/]+(\d+)$")


def interpretar_texto(texto: str):
    """(tipo, username, message_id); tipo: 'publico'|'privado'|'so_id'|None."""
    texto = (texto or "").strip()
    if LINK_PRIVADO.search(texto):
        return ("privado", None, None)
    m = LINK_PUBLICO.search(texto)
    if m:
        return ("publico", m.group(1), int(m.group(2)))
    m = ARROBA_ID.match(texto)
    if m:
        return ("publico", m.group(1), int(m.group(2)))
    if texto.isdigit():
        return ("so_id", None, int(texto))
    return (None, None, None)


# ---------------------------------------------------------------- mídia
def extrair_midia(msg: dict):
    """(file_id, file_unique_id, tipo) da mídia de uma mensagem, ou None."""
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
    """Reenvia a mídia recebida como arquivo. True só se entregou."""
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
    """Plano B: prévia pública da página t.me/<canal>/<id> (foto/vídeo)."""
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
                   idioma: str = "pt", conn=None) -> bool:
    """Traz mídia de canal/grupo público. True só se entregou o arquivo."""
    resp = api("getChat", {"chat_id": f"@{username}"}, timeout=30)
    if not resp.get("ok"):
        send(chat_id, t(idioma, "not_found"))
        return False
    chat = resp.get("result") or {}
    if chat.get("has_protected_content"):
        send(chat_id, t(idioma, "protected"))
        if conn is not None:
            log_evento(conn, "recusa_protegido", f"@{username}/{message_id}")
        return False

    # Cópia direta, com uma retentativa.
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

    # Plano B: prévia pública (com cache e uma retentativa).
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

    send(chat_id, t(idioma, "error"))
    return False


# ---------------------------------------------------------------- fluxo c/ cota
def processar_pedido(conn, chat_id: int, user_id: int, idioma: str,
                     tipo: str, detalhe: str, entregar) -> bool:
    """Fila sequencial (o long polling processa um por vez) com reserva
    de cota antes, confirmação na entrega e liberação em falha."""
    solicitacao_id = criar_solicitacao(conn, user_id, tipo, detalhe)
    if not reservar_cota(conn, user_id, 1):
        atualizar_solicitacao(conn, solicitacao_id, "sem_cota")
        limite = plano_atual(conn, user_id)["limite"]
        send(chat_id, t(idioma, "quota", limite=limite), botoes_planos())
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
    if atual["dono"]:
        validade = "dono (ilimitado)"
    elif atual["fim"]:
        validade = atual["fim"].astimezone(TZ_SP).strftime("%d/%m/%Y")
    else:
        validade = "—"
    return t(idioma, "myplan", plano=PLANOS[atual["plano"]]["nome"],
             usado=uso["entregues"], limite=limite, validade=validade)


def tratar_buy(conn, chat_id: int, user_id: int, idioma: str, plano: str):
    plano = (plano or "").strip().lower()
    if plano not in PLANOS or plano == "free":
        send(chat_id, t(idioma, "plans"), botoes_planos())
        return
    referencia = criar_referencia_pagamento(conn, user_id, plano)
    url = url_checkout_com_referencia(plano, referencia)
    nome = PLANOS[plano]["nome"]
    if not url:
        send(chat_id, t(idioma, "checkout_missing", plano=nome,
                        referencia=referencia),
             [[{"text": "🆘 Suporte", "callback_data": "menu:suporte"}]])
        return
    preco = f"{PLANOS[plano]['preco']:.2f}".replace(".", ",")
    send(chat_id, t(idioma, "buy_intro", plano=nome, preco=preco,
                    referencia=referencia, url=url))


# ---------------------------------------------------------------- admin
def texto_processorstatus(conn) -> str:
    contagens = dict(conn.execute(
        "SELECT status, COUNT(*) FROM solicitacoes GROUP BY status").fetchall())
    usuarios = conn.execute("SELECT COUNT(*) FROM usuarios").fetchone()[0]
    assinantes = conn.execute(
        "SELECT COUNT(*) FROM assinaturas WHERE ativa=1").fetchone()[0]
    erros = conn.execute(
        "SELECT COUNT(*) FROM logs WHERE nivel='erro'").fetchone()[0]
    uptime_min = int((time.time() - INICIO_PROCESSO) // 60)
    return (
        "⚙️ <b>Processador</b>\n"
        f"Rodando há {uptime_min} min (fila sequencial, long polling)\n"
        f"Usuários cadastrados: {usuarios} · assinaturas ativas: {assinantes}\n"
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
        "Login de conta/QR/sessão: desativado (não existe nesta versão)\n"
        "Link privado (t.me/c/, convite): recusado\n"
        "Conteúdo protegido (has_protected_content): recusado\n"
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
    """Testes do admin com usuário descartável; não afeta cota de ninguém."""
    _limpar_usuario_teste(conn)
    registrar_usuario(conn, {"id": _USUARIO_TESTE, "language_code": "pt"})
    try:
        if qual == "testquota":
            resultados = [reservar_cota(conn, _USUARIO_TESTE) for _ in range(3)]
            ok = resultados == [True, True, False]  # FREE = 2/dia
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
            liberar_reserva(conn, _USUARIO_TESTE)  # simula falha na entrega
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
COMANDOS_SEM_FUNCAO = {"login", "loginqr", "loginstatus", "securewebhook"}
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
    if dados.startswith("lang:"):
        novo = dados.split(":", 1)[1]
        if definir_idioma(conn, usuario["id"], novo):
            send(chat_id, t(novo, "menu"), botoes_menu(novo))
    elif dados.startswith("buy:"):
        tratar_buy(conn, chat_id, usuario["id"], idioma,
                   dados.split(":", 1)[1])
    elif dados == "menu:planos":
        send(chat_id, t(idioma, "plans"), botoes_planos())
    elif dados == "menu:meuplano":
        send(chat_id, texto_meu_plano(conn, usuario["id"], idioma))
    elif dados == "menu:idioma":
        send(chat_id, t(idioma, "choose_language"), botoes_idiomas())
    elif dados == "menu:suporte":
        send(chat_id, t(idioma, "support"))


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
    usuario = registrar_usuario(conn, quem)
    user_id = usuario["id"]
    idioma = usuario["idioma"]
    texto = (msg.get("text") or "").strip()

    partes = texto.split(maxsplit=1)
    comando = partes[0].lstrip("/").split("@")[0].lower() if partes else ""
    arg = partes[1].strip() if len(partes) > 1 else ""
    admin = eh_dono(conn, user_id)

    # Vínculo do dono por código (usuário comum se cadastra sem código).
    if comando == "start" and arg and not dono_id(conn):
        esperado = claim_code_hash()
        enviado = hashlib.sha256(arg.strip().upper().encode()).hexdigest()
        if esperado and enviado == esperado:
            set_state(conn, "dono_id", user_id)
            log_evento(conn, "dono_vinculado", f"user={user_id}")
            send(chat_id, "Pronto, você é o dono desse bot. ✅\n\n"
                 + t(idioma, "menu"), botoes_menu(idioma))
            return

    if comando in COMANDOS_SEM_FUNCAO:
        send(chat_id, t(idioma, "unavailable"))
        return

    if comando in COMANDOS_ADMIN and not admin:
        send(chat_id, t(idioma, "unavailable"))
        return

    if comando in ("start", "menu"):
        send(chat_id, t(idioma, "menu"), botoes_menu(idioma))
    elif comando in ("help", "ajuda"):
        send(chat_id, t(idioma, "help"), botoes_menu(idioma))
    elif comando == "language":
        if arg and definir_idioma(conn, user_id, arg.lower()):
            send(chat_id, t(arg.lower(), "menu"), botoes_menu(arg.lower()))
        else:
            send(chat_id, t(idioma, "choose_language"), botoes_idiomas())
    elif comando == "mypremium":
        send(chat_id, texto_meu_plano(conn, user_id, idioma), botoes_planos())
    elif comando == "upgrade":
        send(chat_id, t(idioma, "plans"), botoes_planos())
    elif comando == "buy":
        tratar_buy(conn, chat_id, user_id, idioma, arg)
    elif comando == "myid":
        send(chat_id, f"Seu ID do Telegram: <code>{user_id}</code>")
    elif comando == "status":
        linhas = conn.execute(
            "SELECT id, tipo, detalhe, status FROM solicitacoes "
            "WHERE user_id=? ORDER BY id DESC LIMIT 10", (user_id,),
        ).fetchall()
        if not linhas:
            send(chat_id, t(idioma, "status_empty"))
        else:
            send(chat_id, "\n".join(
                f"#{r[0]} {r[1]} {html.escape(r[2] or '')} — {r[3]}"
                for r in linhas))
    elif comando == "cancel":
        n = cancelar_pendentes(conn, user_id=user_id)
        send(chat_id, t(idioma, "cancelled", n=n))
    elif comando == "suporte":
        if not arg:
            send(chat_id, t(idioma, "support"))
            return
        chamado_id = abrir_chamado(conn, user_id, arg)
        send(chat_id, t(idioma, "support_opened", id=chamado_id))
        dono = dono_id(conn)
        if dono and dono != user_id:
            send(dono, f"🆘 Novo chamado #{chamado_id} de "
                       f"<code>{user_id}</code>:\n{html.escape(arg)}\n\n"
                       f"Responder: /responder {chamado_id} texto · "
                       f"Fechar: /fecharsuporte {chamado_id}")
    # --- admin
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
            send(alvo, t(idioma_de(conn, alvo), "myplan",
                         plano=PLANOS[plano]["nome"],
                         usado=uso_dia(conn, alvo)["entregues"],
                         limite="∞" if PLANOS[plano]["limite"] is None
                         else PLANOS[plano]["limite"],
                         validade=fim.astimezone(TZ_SP).strftime("%d/%m/%Y")))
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
    # --- mídia encaminhada (álbum: cada arquivo conta 1 na cota)
    elif extrair_midia(msg):
        grupo = msg.get("media_group_id")
        detalhe = f"album:{grupo}" if grupo else "encaminhada"
        processar_pedido(
            conn, chat_id, user_id, idioma, "encaminhada", detalhe,
            lambda: devolver_midia(chat_id, msg, idioma, conn))
    # --- link / texto
    else:
        tipo, username, message_id = interpretar_texto(texto)
        if tipo == "privado":
            log_evento(conn, "recusa_privado", f"user={user_id}")
            send(chat_id, t(idioma, "private"))
        elif tipo == "so_id":
            send(chat_id, t(idioma, "only_id", id=message_id))
        elif tipo == "publico":
            send(chat_id, t(idioma, "searching"))
            processar_pedido(
                conn, chat_id, user_id, idioma, "link",
                f"@{username}/{message_id}",
                lambda: trazer_do_link(chat_id, username, message_id,
                                       idioma, conn))
        elif texto:
            send(chat_id, t(idioma, "menu"), botoes_menu(idioma))


AJUDA = TEXTOS["pt"]["help"]


def main() -> None:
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
