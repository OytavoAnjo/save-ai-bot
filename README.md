# Save Aí Oficial — versão permitida (canal/grupo público)

Bot aberto pra todo mundo, hospedado aqui (Python puro + SQLite, sem
dependências novas), com o código em `main.py` editável pelo dono via
GitHub privado. Traz mídia de canal/grupo **público** pra salvar:

- Link da mensagem: `https://t.me/<canal>/<id>`
- `@<canal> <id>`
- Mídia encaminhada pro bot: ele devolve como arquivo, pra salvar.
  Álbum (`media_group_id`): cada arquivo conta 1 na cota.

Como busca: confere o canal com `getChat`, tenta `copyMessage` (com
retentativa) e, se o Telegram recusar, usa a prévia pública da página da
mensagem (foto/vídeo, com cache). Fila sequencial com registro de
solicitações (`/status`, `/cancel`; admin: `/canceloldprocess`).

## O que entrou

- **Cadastro automático** pelo ID do Telegram em qualquer interação
  privada; menu inicial com botões inline (callback_query).
- **Multilíngue**: detecção por `language_code` e `/language` com botões;
  pt, en, it, fr, ja, zh, th, es, de, ru nas mensagens principais
  (fallback pt).
- **Planos e cota diária** (data America/Sao_Paulo, renova à meia-noite):
  FREE 2/dia · BRONZE R$ 9,90/mês 20/dia · SILVER R$ 19,90/mês 100/dia ·
  GOLD R$ 39,90/mês ilimitado. Reserva de cota antes de processar,
  liberação em falha, contagem só por arquivo entregue, validade de
  30 dias, expiração volta pra FREE, dono ilimitado.
  Comandos: `/mypremium`, `/upgrade`, `/buy bronze|silver|gold`, `/myid`,
  `/help`, `/start`.
- **Suporte**: `/suporte <texto>` abre chamado e notifica o dono;
  `/responder <id> <texto>` e `/fecharsuporte <id>` só admin; histórico
  em tabela.
- **Admin/dono**: `/processorstatus`, `/securitycheck`, `/testreset`,
  `/testquota`, `/testreservation`, `/testfailure` (usuário descartável,
  não afeta cota real), `/ativarplano <user_id> <plano> [dias]`, registro
  de atividades/erros em tabela de logs. Dono vinculado por
  `/start <código>` como antes; usuário comum se cadastra sem código.

## O que ficou de fora, e por quê

- **Login por telefone/QR, sessão de conta, Telethon/MTProto e acesso a
  publicação privada**: não implementado e não hospedado aqui. Isso
  burlaria a proteção que o dono do canal/grupo ligou.
  `/login`, `/loginqr`, `/loginstatus` e `/securewebhook` só respondem
  que a função não faz parte desta versão — sem coletar telefone, código
  ou sessão.
- **Conteúdo protegido/restrito**: link privado (`t.me/c/...`, convite
  `t.me/+...`, `joinchat`) e canal/grupo com `has_protected_content` são
  recusados, inclusive mídia encaminhada protegida.
- **Cloudflare Workers/D1/Queues e FastAPI**: não usados; esta versão roda
  aqui como serviço Python + SQLite.

## Pagamentos (ainda não é integração pronta)

Estrutura pronta, sem fingir que está ligada:

- Tabelas de pagamentos/assinaturas, referência por compra
  (`saveai-<user_id>-<plano>-<aleatório>`) e função pura
  `processar_pagamento_aprovado(...)`, idempotente por referência, que
  ativa o plano por 30 dias — pronta pra ser chamada por um webhook.
- `/buy <plano>` lê a URL de checkout de `config.json`, nas chaves
  `checkout_bronze`, `checkout_silver`, `checkout_gold` (vazias por
  padrão). Se vazia, o bot avisa que o checkout não foi configurado,
  mostra a referência e oferece suporte. A referência vai na URL como
  `?ref=<referência>` (ou onde estiver `{referencia}` no template) —
  confirmar o parâmetro certo na Cakto antes de usar.
- Ativação manual pelo dono: `/ativarplano <user_id> <plano> [dias]`.

O que falta pra Cakto/PagBank Pix de verdade:

1. Conta aprovada na Cakto (pessoa física) e um produto/oferta por plano,
   com os links de checkout colados em `checkout_*` no `config.json`.
2. Um endereço público de webhook pra Cakto notificar compra aprovada e
   chamar `processar_pagamento_aprovado` (hoje não há endpoint público
   nem credenciais — nada foi inventado).
3. PagBank Pix: conta/credenciais e geração de cobrança ainda não
   implementados; por enquanto o caminho é Cakto ou ativação manual.

## Para ativar

1. Criar o bot no @BotFather (`/newbot`, nome **Save Aí**) e guardar o
   token no cofre do Muse (conexão `custom.telegram-salvar-midia`,
   nunca no chat/arquivo).
2. Mandar `/start <código>` no privado do bot para vincular o dono
   (o `claim_code_hash` já está no `config.json`; não apagar).
3. Rodar `main.py` como serviço `telegram-salvar-midia-bot.service`
   (cópia canônica nesta pasta), com conferência automática.
4. Colar os links de checkout da Cakto em `config.json`
   (`checkout_bronze/silver/gold`) quando existirem.

Testes: `python3 test_bot.py` (Telegram simulado, sem rede).
