#!/usr/bin/env python3
"""Testes com Telegram simulado (sem rede)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import main as bot

falhas = []


def check(nome, cond):
    print(("OK  " if cond else "FALHOU ") + nome)
    if not cond:
        falhas.append(nome)


# --- interpretação de entrada
check("link público", bot.interpretar_texto("https://t.me/canalexemplo/123")
      == ("publico", "canalexemplo", 123))
check("@canal id", bot.interpretar_texto("@canalexemplo 45")
      == ("publico", "canalexemplo", 45))
check("link privado recusado",
      bot.interpretar_texto("https://t.me/c/1234567890/77")[0] == "privado")
check("convite recusado",
      bot.interpretar_texto("https://t.me/+AbCdEfGh")[0] == "privado")
check("joinchat recusado",
      bot.interpretar_texto("https://t.me/joinchat/AbCd")[0] == "privado")
check("só id", bot.interpretar_texto("123") == ("so_id", None, 123))
check("lixo", bot.interpretar_texto("oi tudo bem")[0] is None)

# --- extração de mídia
check("foto maior", bot.extrair_midia({"photo": [
    {"file_id": "p", "file_size": 10}, {"file_id": "g", "file_size": 99}]})[0] == "g")
check("vídeo", bot.extrair_midia({"video": {"file_id": "v"}})[2] == "vídeo")
check("sem mídia", bot.extrair_midia({"text": "oi"}) is None)

# --- fluxo com API simulada
chamadas = []
respostas = {}


def api_fake(method, payload=None, timeout=65):
    chamadas.append((method, payload))
    return respostas.get(method, {"ok": True, "result": {}})


bot.api = api_fake
enviadas = []
bot.send = lambda chat_id, text, botoes=None: enviadas.append((chat_id, text, botoes))

# canal protegido: recusa e não copia
respostas["getChat"] = {"ok": True, "result": {"has_protected_content": True}}
chamadas.clear(); enviadas.clear()
ok = bot.trazer_do_link(1, "canalprotegido", 10)
check("protegido recusado", not ok and any("protegido" in t.lower() for _, t, _ in enviadas))
check("protegido não copia", not any(m == "copyMessage" for m, _ in chamadas))

# canal público: copia
respostas["getChat"] = {"ok": True, "result": {"type": "channel"}}
respostas["copyMessage"] = {"ok": True, "result": {"message_id": 5}}
chamadas.clear(); enviadas.clear()
ok = bot.trazer_do_link(1, "canalpublico", 10)
check("público copia", ok and any(m == "copyMessage" for m, _ in chamadas))

# copyMessage falha -> preview público de vídeo
respostas["copyMessage"] = {"ok": False, "description": "not found"}
bot.buscar_preview_publico = lambda u, i: ("video", "https://cdn.exemplo/v.mp4")
respostas["sendVideo"] = {"ok": True, "result": {}}
chamadas.clear()
ok = bot.trazer_do_link(1, "canalpublico", 10)
check("preview vídeo", ok and any(m == "sendVideo" for m, _ in chamadas))

# mídia encaminhada devolve como documento; protegida não devolve
respostas["sendDocument"] = {"ok": True, "result": {}}
chamadas.clear()
ok = bot.devolver_midia(1, {"message_id": 9,
                            "video": {"file_id": "v1", "file_unique_id": "u1"}})
check("devolve documento", ok and chamadas[0][0] == "sendDocument")
ok = bot.devolver_midia(1, {"message_id": 9, "has_protected_content": True,
                            "video": {"file_id": "v1"}})
check("encaminhada protegida recusada", not ok)

# --- banco em memória: cadastro, idioma, cota, planos, pagamento, suporte
conn = bot.db(":memory:")

u = bot.registrar_usuario(conn, {"id": 43, "language_code": "en-US"})
check("cadastro detecta idioma en", u["idioma"] == "en")
u = bot.registrar_usuario(conn, {"id": 44, "language_code": "xx"})
check("idioma desconhecido cai pra pt", u["idioma"] == "pt")
check("10 idiomas têm menu",
      all(bot.t(c, "menu") for c in bot.IDIOMAS) and len(bot.IDIOMAS) == 10)
check("definir idioma", bot.definir_idioma(conn, 44, "ja")
      and bot.idioma_de(conn, 44) == "ja")
check("idioma inválido recusado", not bot.definir_idioma(conn, 44, "xx"))

# cota FREE: reserva, libera em falha, conta só entregue
bot.registrar_usuario(conn, {"id": 100})
check("reserva 1", bot.reservar_cota(conn, 100))
bot.liberar_reserva(conn, 100)
check("falha libera cota", bot.uso_dia(conn, 100) == {"entregues": 0, "reservados": 0})
check("reserva+entrega x2",
      bot.reservar_cota(conn, 100) and bot.reservar_cota(conn, 100))
bot.confirmar_entrega(conn, 100); bot.confirmar_entrega(conn, 100)
check("cota FREE esgotada (2/dia)", not bot.reservar_cota(conn, 100))
check("uso conta entregues", bot.uso_dia(conn, 100)["entregues"] == 2)

# plano: ativação, limite maior, expiração volta pra FREE
bot.ativar_plano(conn, 100, "bronze", dias=30)
atual = bot.plano_atual(conn, 100)
check("bronze ativo 20/dia", atual["plano"] == "bronze" and atual["limite"] == 20)
check("bronze reserva além do free", bot.reservar_cota(conn, 100))
bot.liberar_reserva(conn, 100)
bot.registrar_usuario(conn, {"id": 101})
bot.ativar_plano(conn, 101, "silver", dias=-1)  # já vencido
check("plano vencido volta pra FREE",
      bot.plano_atual(conn, 101)["plano"] == "free")

# dono ilimitado
bot.set_state(conn, "dono_id", 777)
bot.registrar_usuario(conn, {"id": 777})
check("dono ilimitado", bot.plano_atual(conn, 777)["limite"] is None
      and all(bot.reservar_cota(conn, 777) for _ in range(5)))

# pagamento: referência pendente -> aprovado -> duplicado não reativa
bot.registrar_usuario(conn, {"id": 200})
ref = bot.criar_referencia_pagamento(conn, 200, "gold")
check("referência tem user_id", ref.startswith("saveai-200-gold-"))
r1 = bot.processar_pagamento_aprovado(conn, ref, 200, "gold", valor=39.90)
r2 = bot.processar_pagamento_aprovado(conn, ref, 200, "gold", valor=39.90)
n_assin = conn.execute(
    "SELECT COUNT(*) FROM assinaturas WHERE user_id=200").fetchone()[0]
check("pagamento ativa plano", r1["ativado"] and bot.plano_atual(conn, 200)["plano"] == "gold")
check("pagamento idempotente", r2["duplicado"] and n_assin == 1)

# suporte: abrir, responder, fechar
chamado = bot.abrir_chamado(conn, 200, "não consigo baixar")
check("chamado aberto", chamado > 0)
check("responder chamado", bot.responder_chamado(conn, chamado, 777, "oi") == 200)
check("fechar chamado", bot.fechar_chamado(conn, chamado))
check("responder fechado recusado",
      bot.responder_chamado(conn, chamado, 777, "oi") is None)

# testes internos do admin não afetam usuários reais
for qual in ("testquota", "testreservation", "testfailure", "testreset"):
    check(f"admin {qual}", "✅" in bot.testes_internos(conn, qual))
check("teste interno não mexe na cota real",
      bot.uso_dia(conn, 100)["entregues"] == 2)

# --- updates simulados
def update_texto(user_id, texto, lang="pt-BR"):
    return {"message": {"message_id": 1, "text": texto,
                        "chat": {"id": user_id, "type": "private"},
                        "from": {"id": user_id, "language_code": lang}}}


enviadas.clear()
bot.tratar_update(conn, update_texto(300, "/start"))
check("usuário comum se cadastra e vê menu com botões",
      enviadas and enviadas[-1][2] and "SAVE AÍ" in enviadas[-1][1])

enviadas.clear()
bot.tratar_update(conn, update_texto(300, "/login"))
check("/login não faz parte desta versão",
      "não faz parte" in enviadas[-1][1])
enviadas.clear()
bot.tratar_update(conn, update_texto(300, "/loginqr"))
check("/loginqr não faz parte desta versão",
      "não faz parte" in enviadas[-1][1])

enviadas.clear()
bot.tratar_update(conn, update_texto(300, "https://t.me/c/123/45"))
check("link privado recusado no update", "privado" in enviadas[-1][1])
check("recusa não gasta cota", bot.uso_dia(conn, 300)["entregues"] == 0)

enviadas.clear()
bot.tratar_update(conn, update_texto(300, "/buy bronze"))
check("/buy sem checkout configurado avisa e dá referência",
      "ainda não foi configurado" in enviadas[-1][1]
      and "saveai-300-bronze-" in enviadas[-1][1])

# mídia encaminhada consome cota; terceira estoura o FREE
respostas["sendDocument"] = {"ok": True, "result": {}}
for i in range(3):
    bot.tratar_update(conn, {"message": {
        "message_id": 10 + i, "chat": {"id": 300, "type": "private"},
        "from": {"id": 300, "language_code": "pt"},
        "video": {"file_id": f"v{i}", "file_unique_id": f"u{i}"}}})
check("2 entregas contam, 3ª sem cota",
      bot.uso_dia(conn, 300)["entregues"] == 2
      and "cota" in enviadas[-1][1].lower())

# álbum: cada arquivo conta 1
bot.registrar_usuario(conn, {"id": 301})
for i in range(2):
    bot.tratar_update(conn, {"message": {
        "message_id": 20 + i, "media_group_id": "album1",
        "chat": {"id": 301, "type": "private"},
        "from": {"id": 301, "language_code": "pt"},
        "photo": [{"file_id": f"p{i}", "file_size": 10,
                   "file_unique_id": f"pu{i}"}]}})
check("álbum conta cada arquivo", bot.uso_dia(conn, 301)["entregues"] == 2)

# callback de idioma
bot.tratar_update(conn, {"callback_query": {
    "id": "cb1", "data": "lang:es",
    "from": {"id": 301, "language_code": "pt"},
    "message": {"chat": {"id": 301, "type": "private"}}}})
check("callback troca idioma", bot.idioma_de(conn, 301) == "es")

# suporte pelo update notifica o dono
enviadas.clear()
bot.tratar_update(conn, update_texto(301, "/suporte preciso de ajuda"))
check("suporte abre e notifica dono",
      any("CHAMADO" in t or "TICKET" in t for _, t, _ in enviadas)
      and any(chat == 777 for chat, _, _ in enviadas))

# --- layout novo: botões curtos, voltar, edição da mesma mensagem
bp = bot.botoes_planos("pt")
check("planos um por linha + voltar",
      len(bp) == 4 and all(len(linha) == 1 for linha in bp)
      and "BRONZE" in bp[0][0]["text"] and "R$ 9,90" in bp[0][0]["text"]
      and bp[-1][0]["callback_data"] == "menu:voltar")
check("menu tem ajuda e suporte",
      any(b["callback_data"] == "menu:ajuda"
          for linha in bot.botoes_menu("pt") for b in linha))
check("10 idiomas com as mesmas chaves e rótulos",
      all(set(bot.TEXTOS[c]) == set(bot.TEXTOS["pt"]) for c in bot.IDIOMAS)
      and all(c in bot.ROTULOS for c in bot.IDIOMAS))
check("meu plano tem barra de uso",
      "▰" in bot.texto_meu_plano(conn, 100, "pt")
      or "▱" in bot.texto_meu_plano(conn, 100, "pt"))
chamadas.clear()
bot.tratar_update(conn, {"callback_query": {
    "id": "cb2", "data": "menu:planos",
    "from": {"id": 300, "language_code": "pt"},
    "message": {"message_id": 99,
                "chat": {"id": 300, "type": "private"}}}})
check("navegação edita a mesma mensagem",
      any(m == "editMessageText" and "PLANOS" in (pl or {}).get("text", "")
          for m, pl in chamadas))


print()
if falhas:
    print(f"{len(falhas)} teste(s) falharam: {falhas}")
    sys.exit(1)
print("Todos os testes passaram.")
