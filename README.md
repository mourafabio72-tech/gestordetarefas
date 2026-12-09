# Gestor de Tarefas

Sistema de gestão de tarefas para empresas de contabilidade.

## Funcionalidades

- Dashboard com visão geral de tarefas
- Cadastro de empresas/clientes
- Cadastro de setores
- Gestão de usuários
- Controle de tarefas com prazos
- Alertas de vencimento por e-mail e WhatsApp (pelo Konnect)
- Filtros por empresa e status

## Stack

- **Backend**: FastAPI + PostgreSQL
- **Frontend**: React + Tailwind CSS
- **Deploy**: Docker + EasyPanel

## Pré-requisitos

- Docker e Docker Compose
- Node.js 18+ (para desenvolvimento local)
- Python 3.11+ (para desenvolvimento local)

## Instalação

1. Clone o repositório:
```bash
git clone https://github.com/seu-usuario/gestor-de-tarefas.git
cd gestor-de-tarefas
```

2. Copie o arquivo de exemplo de variáveis de ambiente:
```bash
cp .env.example .env
```

3. Edite o arquivo `.env` com suas configurações:
```env
DB_USER=postgres
DB_PASSWORD=sua_senha_segura
SECRET_KEY=sua_chave_secreta_muito_segura
```

4. Execute com Docker Compose:
```bash
docker-compose up -d
```

5. Acesse:
- Frontend: http://localhost:3000
- Backend API: http://localhost:8000
- Documentação API: http://localhost:8000/docs

## Desenvolvimento Local

### Backend

```bash
cd backend
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000
```

### Frontend

```bash
cd frontend
npm install
npm run dev
```

## Estrutura do Projeto

```
gestor-de-tarefas/
├── backend/
│   ├── app/
│   │   ├── main.py
│   │   ├── models.py
│   │   ├── schemas.py
│   │   ├── database.py
│   │   ├── auth.py
│   │   └── routes/
│   ├── requirements.txt
│   └── Dockerfile
├── frontend/
│   ├── src/
│   │   ├── components/
│   │   ├── pages/
│   │   ├── services/
│   │   └── contexts/
│   ├── package.json
│   └── Dockerfile
├── docker-compose.yml
└── .env.example
```

## Deploy no EasyPanel

1. Suba o código no GitHub
2. No EasyPanel, crie um novo projeto
3. Conecte o repositório GitHub
4. Configure as variáveis de ambiente (ver `DEPLOY.md`)
5. Faça o deploy

## WhatsApp (Konnect)

Desde 2026-12-09 o WhatsApp sai pelo **Konnect** (`app-konnect.zoaria.com.br`), o
app de atendimento da BPS4; o ZapContábil (Zappy) foi desligado.

- Cliente único: `backend/app/services/whatsapp.py` (`send_whatsapp_message`),
  `POST /api/v1/mensagens` com `Authorization: Bearer`.
- Chave **só** na variável `KONNECT_API_KEY` do servidor (nunca no código, no
  banco nem na tela). `KONNECT_URL` é opcional e só vale em https dentro de
  `zoaria.com.br`; fora disso, o endereço padrão. Sem seguir redirecionamento.
- O Konnect põe a mensagem na **fila** e manda no **horário de atendimento**.
  Só celular do Brasil.
- O número é sempre o do **cadastro** do Tareffas (usuário ou empresa). Não há
  mais linha única do escritório nem login de atendente.
- Prova: `backend/provas/prova_konnect.py`.

## Licença

MIT