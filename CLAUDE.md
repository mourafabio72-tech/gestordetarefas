# Tareffas (Gestor de Tarefas)

> Antes de TUDO: existe uma vault Obsidian em `/Users/fabiomoura/ObsidianJovi/`
> que é a **fonte da verdade** para regras técnicas, padrões visuais, segurança,
> auth, layout, identidade e copy. Este arquivo não repete essas regras: aponta
> para elas.

## ANTES de qualquer tarefa, OBRIGATÓRIO LER (vault Obsidian)

1. `/Users/fabiomoura/ObsidianJovi/CLAUDE.md` : manual mestre (regras operacionais e BOOT DA VAULT)
2. `/Users/fabiomoura/ObsidianJovi/00A_MAPAS/_MAPA_CHAVES.md` : índice de TODOS os padrões técnicos
3. `/Users/fabiomoura/ObsidianJovi/01_SISTEMAS/07_Regras_de_Ouro/Padroes_do_Vault_na_Integra.md` : cláusula pétrea, padrão do vault se cumpre INTEIRO (citação + checklist + gate + auto-revisão)
4. `/Users/fabiomoura/ObsidianJovi/01_SISTEMAS/07_Regras_de_Ouro/Economia_de_Tokens.md` : cláusula pétrea de tokens
5. `/Users/fabiomoura/ObsidianJovi/01_SISTEMAS/07_Regras_de_Ouro/Cross_Pasta_via_Mapa.md` : organização de links

As duas doutrinas de `00B_DOUTRINAS/` (`Anti_Puxa_Saco`, `Leitura_e_Retencao_de_Notas`)
carregam sempre, não entram por rota.

## Antes de ESCREVER UI / HTML / CSS / JSX, OBRIGATÓRIO LER os padrões aplicáveis

Pelo `_MAPA_CHAVES.md`, identifique e leia ANTES de escrever 1 linha:

| Se envolver... | Leia |
|---|---|
| Menu (sidebar) | `Padrao_Menu_Sidebar` |
| Listagem 4+ linhas | `Padrao_Tabela` + `Padrao_Barra_de_Filtros` |
| Indicadores topo | `Padrao_KPI_Dashboard` |
| Formulário (input + select + botão) | `Padrao_Formulario` |
| Caixa/card | `Padrao_Box_Card` |
| Modal/popup | `Padrao_Modal` + `Sem_Popup_Nativo` |
| Upload | `Padrao_Upload_Arquivo` |
| Toggle | `Padrao_Toggle_OnOff` |
| Importação Excel | `Padrao_Excel_Template_Importacao` |
| Loading | `Sempre_Mostrar_Loading` |
| IA | `Padrao_Marca_IA` + `Sempre_Marcar_IA` |

Se não leu, NÃO escreva HTML. Pergunte qual padrão usar.

**Cumpra o padrão NA ÍNTEGRA, não um resumo dele.** Antes de codar: cite o trecho
da nota (`arquivo:linha`, texto cru), vire cada regra num item de checklist, mostre
e espere o ok (gate), e no fim releia a nota marcando item a item. Cortar um item
em silêncio é BUG, não economia. Vale igual para **segurança e auth** (CSRF,
validação em trust boundary, permissões): nunca opcional.

## Como a vault é carregada nesta máquina

Não existe skill `obsidian-keys` aqui (foi descartada). O carregamento acontece por:

- **`joviano-obsidian`** (plugin instalado em `~/.claude/skills`), config em
  `~/ClaudeCode/ClaudePluginConfig/obsidian-jovi.json`, que aponta o `vault_path`.
- **`genesis-iniciar` / `genesis-continuar`**, que leem o `00_GENESIS/` deste projeto
  e recarregam o LASTRO a cada invocação.

Se nenhuma disparar, leia os 5 arquivos da lista acima na mão.

## 00_GENESIS: o estado do trabalho em curso

`00_GENESIS/` na raiz é o checkpoint deste projeto. Ao retomar qualquer trabalho:
ler `00_GENESIS/LOG.md` **integral** antes de agir, e seguir o `PLANO_FASEADO.md`.
Marcar `CHECKLIST_APLICACAO.md` só com evidência apontável. Regra completa no
`CLAUDE.md` da vault, seção 12.

## Hierarquia de precedência (em conflito, vence quem está mais abaixo)

```
Convenções gerais da vault (01_SISTEMAS/)
        >>>
Quirks deste projeto (descritos NESTE arquivo abaixo)
        >>>
Pedido específico desta sessão
```

## Contexto de negócio

O dono é Fábio Moura, sócio de BPO contábil na BPS4. O workspace com o mapa dos
outros apps do ecossistema Zoaria fica em `/Users/fabiomoura/CLAUDE_FABIO/CLAUDE.md`.
Consulte-o quando o trabalho tocar outro app (Hub, DRE, XmlHub, FinControl).
Ele traz o negócio e o inventário, não os padrões técnicos: estes vivem na vault.

---

# CONVENÇÕES ESPECÍFICAS DESTE PROJETO

## O que é

Gestor de obrigações e tarefas contábeis da BPS4. Uma obrigação é um modelo
recorrente que gera tarefas por competência; o e-validador dá baixa a partir do
documento enviado. Tipo de app: **App Online Auth (single-tenant)**, regime WEB.

- Produção: `https://gestordetarefas.zoaria.com.br`
- Login próprio (JWT de 8 horas), não o SSO do Hub. Decisão firmada.
- Card no Hub Zoaria, módulo operacional.

## Stack

| Camada | O que |
|---|---|
| Backend | FastAPI + SQLAlchemy + Postgres 15, JWT com `python-jose`, senha em `bcrypt` |
| Frontend | React + Vite + Tailwind, servido por nginx que faz proxy de `/api` |
| Agendamento | APScheduler em `services/scheduler.py`, sobe no evento de startup |
| Deploy | EasyPanel via `docker-compose.yml`, auto-deploy por webhook do GitHub |

Rodar local: `cd backend && source venv/bin/activate && uvicorn app.main:app --reload --port 8000`
e `cd frontend && npm run dev`. O `.bat` não existe aqui: a máquina é macOS.

## Mapa de pastas

```
backend/app/
  main.py          sobe o FastAPI, registra os 15 routers, roda migrate/seed no import
  models.py        13 tabelas (usuarios, empresas, setores, grupos, tarefas,
                   obrigacoes, substituicoes, configuracoes, modelos,
                   empresa_setor_responsavel, empresa_obrigacao_detalhe,
                   empresa_setor_resp_usuarios, obrigacao_excecao)
  visibilidade.py  quando a tarefa some por causa de quem responde por ela.
                   Mora sozinha porque a listagem e os alertas fazem a MESMA
                   pergunta, e escrita duas vezes ela divergiria
  schemas.py       Pydantic de entrada e saída
  auth.py          JWT, hash de senha e as dependências de permissão
  permissoes.py    a matriz (ver abaixo)
  init_db.py       migrate() idempotente + seed do admin e dos grupos
  database.py      engine e get_db
  routes/          um arquivo por recurso, todos com prefixo /api
  services/        gerador de tarefas, e-validador, importadores, e-mail,
                   whatsapp, scheduler, IA (OpenAI, opcional)
frontend/src/
  pages/           uma página por tela (17)
  components/      Layout.jsx (menu e casca)
  contexts/        AuthContext.jsx (token, usuário logado, permissão efetiva)
  services/api.js  axios com o interceptor do token
  permissoes.js    espelho da matriz do backend, para esconder o que não pode
00_GENESIS/        checkpoint do trabalho em curso
*.md na raiz       specs vivas: PERMISSOES_SPEC, OBRIGACOES_SPEC,
                   NOTIFICACOES_WHATSAPP_EMAIL, DEPLOY
```

O backend valida permissão de verdade. O `permissoes.js` do frontend é só conforto
visual: **nunca** trate a checagem do frontend como controle de acesso.

## Modelo de grupo e overrides

Em `backend/app/permissoes.py`. Duas camadas:

```
permissão efetiva = preset do grupo (tabela `grupos`, com fallback nos PRESETS do código)
                    + overrides do JSON em usuarios.permissoes
```

- **Grupo** é cadastro editável no banco (tabela `grupos`, slug + JSON de permissões
  + ativo). Os `PRESETS` do código são semente e rede de segurança, não a fonte em
  runtime: `carregar_do_banco()` popula o cache no startup e após cada alteração.
- **Grupo não é cargo.** `usuarios.cargo` é texto livre e não interfere em permissão.
- **Overrides** ficam em `usuarios.permissoes` (Text com JSON). `NULL` herda 100% do
  preset. Chave fora de `CHAVES` é ignorada no merge.
- Três tipos de chave: **recursos** com nível graduado (`nenhum` < `ver` < `editar`),
  o **escopo** de tarefas (`proprias` | `setor` | `todas`) e **flags** booleanas de
  ação sensível (`alterar_prazo_legal`, `apagar_anexo`, `alocar_obrigacao`, ...).
- Papel `usuario` é legado (só leitura, vê tudo). Existe para não quebrar contas
  antigas. Não usar em cadastro novo.
- Nas rotas, usar as dependências de `auth.py`: `require_perm(recurso, nivel)`,
  `require_flag(flag)`, `require_admin`. Evitar `require_grupos` em código novo:
  ele checa o nome do papel, não a matriz, e fura o cadastro editável de grupos.
- `bloqueado=True` e `ativo=False` barram o acesso. `ativado=False` é convite de
  primeiro acesso pendente; `NULL` é conta legada, considerada ativa.
- Admin de resgate: o e-mail em `ADMIN_EMAIL` é promovido a admin no startup.

Detalhe da matriz e histórico das ondas: `PERMISSOES_SPEC.md`.

## Variáveis de ambiente

Nenhum segredo no código nem no git. O `.env.example` fica sem valor real.
Atenção: **o EasyPanel descarta variável cujo valor começa com ponto.**

| Grupo | Variáveis |
|---|---|
| Banco | `DB_USER`, `DB_PASSWORD`, `DB_HOST`, `DB_PORT`, `DB_NAME`, ou `DATABASE_URL` inteira |
| Sessão | `SECRET_KEY` (assina o JWT de 8 horas) |
| Admin inicial | `ADMIN_EMAIL`, `ADMIN_PASSWORD`, `ADMIN_NOME` |
| WhatsApp (Konnect, desde 2026-12-09) | `KONNECT_API_KEY` (só na variável: nunca no banco nem na tela, que só diz se existe) e `KONNECT_URL` (opcional, só https em `zoaria.com.br`). O ZapContábil foi desligado e as variáveis `ZAP_*` saíram |
| E-mail | `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASS`, `SMTP_FROM`, `SMTP_TLS` |
| Alertas | `ALERT_DAYS_BEFORE`, `ALERT_GESTOR_NIVEIS`, `TEAMS_WEBHOOK_URL` |
| Links públicos | `PUBLIC_URL`, `UPLOAD_DIR` |
| IA (opcional) | `OPENAI_API_KEY`, `OPENAI_MODEL`, `OPENAI_URL`. A janela do mascote conversa em texto pelo `/api/ia/conversar` (`services/ia_conversa.py`, 2026-10-14): manda as contagens e listas de tarefas do escopo de quem pergunta, com empresa em código X01 e pessoa em P01 (nunca o nome nem o CNPJ), modelo `gpt-4.1-mini` na OpenAI (ou `OPENAI_MODEL`), temperatura 0. O `/api/ia/perguntar` segue. Prova: `provas/prova_ia_conversa.py` |
| Integração (opcional) | `INTEGRACAO_EMPRESAS_TOKEN`: o Workforce lê a lista de empresas por `GET /api/integracao/empresas`, com este token em `Authorization: Bearer` (o mesmo valor do `TAREFFAS_TOKEN` de lá). Só leitura; sai id, razão social, fantasia, CNPJ, grupo, ativo e bloqueado. Com o mesmo token, `GET /api/integracao/usuarios` (2026-10-27) dá a EQUIPE para o Workforce cadastrar os colaboradores: id, nome, e-mail, nome do setor, ativo e bloqueado, nunca o usuário-cliente nem senha, grupo ou permissões. Vazio deixa as rotas em 404. Provas: `provas/prova_integracao_empresas.py` e `provas/prova_integracao_usuarios.py` |
| Hub: Recebidos do cliente (2026-11-28) | `RECEBIDOS_INTEGRACAO_TOKEN` (32+ caracteres, **o mesmo valor** no Hub) e `HUB_URL` (padrão `https://zoaria.com.br`). No "Terminei de enviar" do link, depois da baixa gravada, a tarefa fica `hub_envio=pendente` e os arquivos vão ao Hub (`POST /fechamento/api/integracao/recebidos`) em segundo plano; falha não desfaz a baixa, o job de 15 min reenvia (até 300 tentativas, ~3 dias). `services/hub_recebidos.py`. O Hub pede contato e WhatsApp da cobrança por `GET /api/integracao/hub/contato` e `POST /api/integracao/hub/whatsapp` (`routes/integracao_hub.py`, mesmo token, 3 WhatsApp por empresa por dia). **Empresa nova do onboarding (2026-12-15):** `POST /api/integracao/hub/empresa` cria a empresa e as tarefas do mês a partir do início do contrato; casa pelos dígitos do CNPJ, e a que já existe volta como está (inativa e bloqueada também). A criação é a mesma da tela (`gravar_empresa_nova`). `escopo` (opcional) desmarca na matriz só o setor de serviço não contratado, pelo começo do nome (`SERVICOS`); setor que não é serviço, como o Cliente, fica marcado. Sem o token, nada vai ao Hub e as três rotas dão 404. **Documento da equipe (2026-12-16):** o recibo do e-validador e a guia entregue também vão, por `.../recebidos/equipe`; o Hub copia ao SharePoint e não mostra no portal do cliente. A guia só entra na fila depois de entregue (`por_na_fila`). O selo da tela Documentos (`POST /documentos/sharepoint`) pergunta ao Hub em `.../recebidos/estado`: `enviado` aqui quer dizer que chegou ao Hub, não ao SharePoint. Publicar o Hub antes do Tareffas. Os anexados antes de 17/12 vão pelo `console/levar_antigos_sharepoint.py` (ensaio, `--empresa`, `--desde MM/AAAA`, `--valendo`). Arquivo que sumiu do volume é pulado e a tarefa fica `parcial`. Provas: `provas/prova_hub_recebidos.py` e `provas/prova_integracao_hub.py` |
| Entrada pelo Hub | `ZOARIA_SSO_SECRET` (mesmo valor aqui e no Hub; vazio desliga o SSO) |
| CORS | `CORS_ORIGINS` (lista por vírgula; vazio usa o padrão do código) |
| Frontend (build) | `VITE_HUB_URL` (volta para o Hub; padrão `https://zoaria.com.br`) |

A configuração de notificações também vive no banco (tabela `configuracoes`), com
os segredos mascarados na API. O `.env` é o piso; o banco tem a última palavra
quando a chave existe nos dois lugares.

## Quem responde por uma tarefa (mudou em 09/2026)

O par (empresa, setor) tem VÁRIOS responsáveis, e a obrigação não tem nenhum.

```
quem atende = matriz (empresa, setor), e só ela
principal   = o PRIMEIRO da lista, gravado num ponto só (services/resp_setor.py)
supervisor  = gestor do principal > gestor do setor > supervisor da obrigação
```

- `obrigacoes.responsavel_id` é **legado**: a coluna existe, ninguém lê. A
  obrigação serve várias empresas, então dono de tarefa não mora nela.
- Empresa sem responsável no setor gera tarefa **sem dono**, e a resposta da
  geração diz quantas e de quais empresas. Antes ela herdava o da obrigação, e o
  buraco de cadastro ficava invisível.
- A tarefa só some da tela quando **todos** os responsáveis estão bloqueados
  (`app/visibilidade.py`). Tarefa sem dono nenhum continua aparecendo.
- Detalhe completo em `OBRIGACOES_SPEC.md`, seção 7.2.

## Cobrança ao cliente por e-mail (2026-12-08 e 09)

`services/cobranca_cliente.py` + `routes/cobranca_cliente.py`; na tela, o card
"a receber clientes" do Painel abre `components/CobrarClientes.jsx`.

- **Só obrigação do setor chamado "Cliente"** (comparado pela `chave()`), sentido
  `receber`, tarefa aberta e sem anexo. `obrigacoes.cobrar_cliente=False` tira a
  obrigação; é a marcação da janela. O card do Painel usa a mesma regra
  (`routes/painel.py`): mudou uma, mude a outra.
- Um e-mail por empresa, para os e-mails da ficha e dos usuários-cliente. O
  cliente **não precisa ser usuário**: o link de envio dispensa senha.
- **Régua automática** (desligada por padrão, `cobranca_cliente_ativo`), às
  `cobranca_cliente_horario`: pelo prazo (`cobranca_regua_prazo`) e/ou no dia
  `cobranca_dia_mes` (padrão 1, cobra toda pendência). No dia 1 o gerador roda
  às 6h; horário de cobrança antes disso sai sem o mês novo. No máximo um e-mail
  automático por empresa por dia, e o envio pelo botão conta.
- **A tarefa só nasce se a matriz da empresa atende o setor Cliente**, mesmo com
  a obrigação valendo para todas. Foi a causa de "faltam empresas".
- **Vincular a primeira empresa na tela muda a obrigação para "só vinculadas"**,
  e cliente novo deixa de entrar sozinho.
- `empresas.inicio_competencia`: antes dela o gerador não cria tarefa, e gravá-la
  cancela as abertas anteriores.
- Consertos em lote no console do backend (`/app`), ensaio por padrão e
  `--valendo` para gravar: `console/vincular_setor_cliente.py` e
  `console/acertos_setor_cliente.py`. O deploy troca o container: reconectar.
- O carimbo do `/api/health` só olha `app/`: mudança só em `console/` não o move.
- Provas: `prova_cobranca_cliente`, `prova_inicio_obrigacoes`,
  `prova_console_setor_cliente`, `prova_console_acertos_cliente`.

## Quirks que já custaram tempo

- **WhatsApp é o Konnect desde 2026-12-09** (`services/whatsapp.py`, único lugar
  que fala com a API: `POST /api/v1/mensagens`, Bearer). O Konnect só ENVIA, põe
  na fila e manda no horário de atendimento, só para celular do Brasil. Não há
  mais linha única do escritório nem `userId` de atendente: cada pessoa recebe no
  telefone do PRÓPRIO cadastro, e sem telefone cai no e-mail. `success` no
  retorno quer dizer "na fila"; tempo esgotado avisa que pode ter entrado. A
  entrega ao cliente manda `referencia=tareffas:envio:<id>` para o Konnect não
  repetir. Chave só em `KONNECT_API_KEY`; as chaves `zap_*` antigas no banco são
  ignoradas. Prova: `provas/prova_konnect.py`.
- **A razão social é GRAVADA formatada** (só a inicial maiúscula, desde
  2026-10-26, pedido do Fábio): eventos `before_insert`/`before_update` da
  `Empresa` em `models.py`, e `init_db.formatar_razoes_gravadas` no boot para as
  antigas. Quem procura empresa por NOME compara pela `chave()` de
  `services/razao_social.py` (sem maiúscula, acento nem pontuação), nunca pelo
  texto exato: o importador de cronograma comparava exato e criaria empresa
  repetida. Prova: `provas/prova_razao_social_gravada.py`
- **Um push por vez no `main`** (2026-10-27): push no `main` e no branch de
  trabalho no mesmo segundo gerou duas entregas do webhook, as duas aceitas, e o
  EasyPanel não publicou nenhuma. O branch de trabalho vai só depois que o
  `/api/health` mostrar o build novo.
- `redirect_slashes=False` no FastAPI. A rota tem que bater exatamente, com ou sem
  barra final. Chamada com a barra errada devolve 404, não redireciona.
- `Base.metadata.create_all`, `migrate()` e os seeds rodam **no import** de
  `main.py`, antes do app existir. Importar `app.main` em script solto mexe no banco.
- `migrate()` é DDL na mão, idempotente, em `init_db.py`. O `alembic` está no
  `requirements.txt` mas não há migrations no repositório: coluna nova entra no
  `migrate()`, não em revisão do Alembic.
- CORS é lista explícita em `main.py`, não `"*"`, e `allow_credentials` é `False`
  porque a sessão vai em `Authorization: Bearer` do `localStorage`, sem cookie.
  Origem nova entra por `CORS_ORIGINS`, não editando o código.
- Cabeçalho de segurança sai de **dois lugares**, com CSP diferente em cada um:
  o nginx do frontend cuida do que o navegador abre (`frontend/nginx.conf`), e o
  middleware de `main.py` cuida das respostas de API (`default-src 'none'`).
  Mexer só num deixa metade das respostas descoberta.
- `backend/gestor_local.db` é SQLite de teste local. Produção é Postgres.
- **SQLite só checa chave estrangeira se mandarem** (`PRAGMA foreign_keys=ON`), e
  o Postgres checa sempre. Prova que mexe em exclusão sem ligar o PRAGMA roda num
  banco mais permissivo que o real e deixa passar linha órfã. As provas de
  exclusão, de responsáveis múltiplos e de exceção ligam.
- **`query().delete()` é DELETE em massa e não passa pelo ORM**: não dispara
  cascade nem limpa tabela associativa. Ou se limpa a associativa antes, na mão,
  ou a FK leva `ondelete="CASCADE"` e o banco resolve.
- Os volumes `uploads` e `pgdata` são persistentes. `UPLOAD_DIR=/app/data/uploads`
  guarda comprovante enviado por cliente: apagar volume perde documento.

## Mapa do projeto (graphify)

Este projeto tem um mapa de dependências em `graphify-out/`, com os nós centrais,
as comunidades de arquivos e as relações entre eles. O mapa é gerado na máquina,
lendo a árvore do código, e não custa token. A pasta está no `.gitignore`: quem
clonar o repositório gera a dela com `graphify . --code-only`.

Regras:

- Para pergunta sobre o código, rode `graphify query "<pergunta>"` antes de sair
  abrindo arquivo, desde que `graphify-out/graph.json` exista. Use
  `graphify path "<A>" "<B>"` para relação entre duas coisas e
  `graphify explain "<conceito>"` para um ponto específico. Os três devolvem um
  recorte do grafo, quase sempre menor do que o `GRAPH_REPORT.md` ou a saída
  crua de um grep.
- Se `graphify-out/wiki/index.md` existir, navegue por ele em vez de vasculhar o
  fonte.
- Leia o `graphify-out/GRAPH_REPORT.md` só para revisão ampla de arquitetura, ou
  quando `query`, `path` e `explain` não trouxerem contexto suficiente.
- Depois de mexer no código, rode `graphify update .` para o mapa não envelhecer.
