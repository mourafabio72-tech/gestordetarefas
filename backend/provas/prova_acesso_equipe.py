"""
prova_acesso_equipe.py: a tela "Acesso da equipe" (Relatórios).

Pedido do Fábio em 2026-11-18: saber quem da equipe não entra no Tareffas e
está com tarefa pendente. O rastro de entrada (`login_tentativas`) se apaga em
30 dias, então "nunca entrou" não cabia nele. Agora a entrada com sucesso, pela
senha ou pelo card do Hub, grava `usuarios.ultimo_acesso`, que não se apaga. No
boot, quem ainda não tem a data herda a última entrada do rastro.

    python provas/prova_acesso_equipe.py
"""
from __future__ import annotations

import os
import sys
import tempfile
import time
from datetime import datetime, timedelta
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
_tmp = tempfile.mkdtemp(prefix="prova-acesso-")
CHAVE = "chave-sso-de-prova"
os.environ["DATABASE_URL"] = f"sqlite:///{_tmp}/prova.db"
os.environ["UPLOAD_DIR"] = os.path.join(_tmp, "uploads")
os.environ["ZOARIA_SSO_SECRET"] = CHAVE
os.environ.setdefault("SECRET_KEY", "chave-de-prova")

from fastapi.testclient import TestClient                              # noqa: E402
from itsdangerous import URLSafeTimedSerializer                        # noqa: E402
from app.database import Base, engine, SessionLocal                    # noqa: E402
from app.models import (Usuario, Empresa, Tarefa, StatusTarefa,       # noqa: E402
                        LoginTentativa, Configuracao)
from app.auth import get_password_hash, create_access_token            # noqa: E402
from app.main import app                                               # noqa: E402
from app import init_db                                                # noqa: E402

Base.metadata.create_all(bind=engine)
client = TestClient(app, raise_server_exceptions=False)
TOTAL = 11
falhou = []


def checa(n, descricao, condicao):
    if condicao:
        print(f"  ok  {n:>3}. {descricao}")
    else:
        print(f"FALHA  {n:>3}. {descricao}")
        falhou.append(n)


def cab(email):
    return {"Authorization": "Bearer " + create_access_token(data={"sub": email})}


agora = datetime.utcnow()
db = SessionLocal()
emp = Empresa(razao_social="Cliente Fictício", cnpj="11.222.333/0001-81")
db.add(emp)
db.flush()


def pessoa(nome, email, **kw):
    u = Usuario(nome=nome, email=email, senha_hash=get_password_hash("senha-boa"),
                ativo=True, **kw)
    db.add(u)
    db.flush()
    return u


admin = pessoa("Admin", "admin@x.com", grupo="admin")
ana = pessoa("Ana Senha", "ana@x.com", grupo="analista")
bia = pessoa("Bia Hub", "bia@x.com", grupo="analista")
caio = pessoa("Caio Rastro", "Caio@X.com", grupo="analista")
duda = pessoa("Duda Nunca", "duda@x.com", grupo="analista", ativado=False)
pessoa("Edu Bloqueado", "edu@x.com", grupo="analista", bloqueado=True)
pessoa("Fábio Cliente", "cli@x.com", grupo="analista", tipo="cliente", empresa_id=emp.id)


def tarefa(resp, status, prazo_dias):
    t = Tarefa(titulo="das", empresa_id=emp.id, status=status,
               data_prazo=agora + timedelta(days=prazo_dias), responsavel_id=resp.id)
    t.responsaveis = [resp]
    db.add(t)


tarefa(duda, StatusTarefa.PENDENTE, -5)
tarefa(duda, StatusTarefa.EM_ANDAMENTO, -2)
tarefa(duda, StatusTarefa.PENDENTE, 3)
tarefa(duda, StatusTarefa.CONCLUIDA, -9)      # concluída não conta
tarefa(caio, StatusTarefa.PENDENTE, 1)

# Rastro antigo do Caio: duas entradas boas e uma recusada mais nova.
db.add_all([
    LoginTentativa(email="caio@x.com", ip="1", origem="senha", sucesso=True,
                   criado_em=agora - timedelta(days=12)),
    LoginTentativa(email="caio@x.com", ip="1", origem="senha", sucesso=True,
                   criado_em=agora - timedelta(days=4)),
    LoginTentativa(email="caio@x.com", ip="1", origem="senha", sucesso=False,
                   criado_em=agora - timedelta(days=1)),
])
db.commit()


def ultimo(email):
    s = SessionLocal()
    try:
        return s.query(Usuario).filter(Usuario.email == email).first().ultimo_acesso
    finally:
        s.close()


# 1 e 2. Senha errada não marca; senha certa marca.
client.post("/api/auth/login", json={"email": "ana@x.com", "senha": "errada"})
checa(1, f"senha errada não grava acesso: {ultimo('ana@x.com')}", ultimo("ana@x.com") is None)
r = client.post("/api/auth/login", json={"email": "ana@x.com", "senha": "senha-boa"})
v = ultimo("ana@x.com")
checa(2, f"entrada pela senha grava acesso: {r.status_code}, {v}",
      r.status_code == 200 and v is not None and abs((v - datetime.utcnow()).total_seconds()) < 60)

# 3. Entrada pelo card do Hub também marca.
bilhete = URLSafeTimedSerializer(CHAVE, salt="zoaria-sso-bilhete").dumps(
    {"email": "bia@x.com", "nome": "Bia", "jti": "jti-1", "exp": int(time.time()) + 60})
r = client.post("/api/auth/sso", json={"bilhete": bilhete})
checa(3, f"entrada pelo Hub grava acesso: {r.status_code}, {ultimo('bia@x.com')}",
      r.status_code == 200 and ultimo("bia@x.com") is not None)

# 4 e 5. Boot: quem não tem data herda a última entrada BOA do rastro, e quem
# já tem não é sobrescrito.
antes_ana = ultimo("ana@x.com")
# O boot do import rodou com o banco vazio; em produção ele roda com o rastro
# já gravado. Apagar a data congelada reproduz o primeiro boot de verdade.
s = SessionLocal()
s.query(Configuracao).filter(Configuracao.chave == "acesso_registro_desde").delete()
s.commit()
s.close()
init_db.preencher_ultimo_acesso()
v = ultimo("Caio@X.com")
checa(4, f"boot herda a última entrada boa do rastro: {v}",
      v is not None and abs((v - (agora - timedelta(days=4))).total_seconds()) < 5)
checa(5, "boot não mexe em quem já tem data", ultimo("ana@x.com") == antes_ana)

# 6. A tela: equipe ativa, sem cliente nem bloqueado.
r = client.get("/api/usuarios/acesso", headers=cab("admin@x.com"))
corpo = r.json() if r.status_code == 200 else {}
linhas = corpo.get("usuarios") or []
nomes = [l["nome"] for l in linhas]
checa(6, f"lista a equipe, sem cliente nem bloqueado: {r.status_code}, {nomes}",
      r.status_code == 200 and "Fábio Cliente" not in nomes and "Edu Bloqueado" not in nomes
      and {"Ana Senha", "Bia Hub", "Caio Rastro", "Duda Nunca", "Admin"} <= set(nomes))

# 7. Contagem de pendências: abertas e atrasadas, sem a concluída.
d = next((l for l in linhas if l["nome"] == "Duda Nunca"), {})
checa(7, f"Duda: abertas {d.get('abertas')}, atrasadas {d.get('atrasadas')}",
      d.get("abertas") == 3 and d.get("atrasadas") == 2 and d.get("prazo_mais_antigo"))

# 8. Quem nunca entrou vem primeiro, e o convite pendente aparece.
checa(8, f"nunca entrou vem no topo, com convite pendente: {linhas[:1]}",
      bool(linhas) and linhas[0]["nome"] == "Duda Nunca"
      and linhas[0]["ultimo_acesso"] is None and linhas[0]["convite_pendente"] is True)

# 9. A tela diz desde quando conta, e a data não anda quando o rastro é limpo.
inicio = (agora - timedelta(days=12)).date().isoformat()
s = SessionLocal()
s.query(LoginTentativa).delete()
s.commit()
s.close()
init_db.preencher_ultimo_acesso()
r = client.get("/api/usuarios/acesso", headers=cab("admin@x.com"))
checa(9, f"registro_desde congelado no rastro mais antigo: {corpo.get('registro_desde')} -> "
         f"{r.json().get('registro_desde')} (esperado {inicio})",
      corpo.get("registro_desde") == inicio and r.json().get("registro_desde") == inicio)

# 10. Quem não tem Usuários na matriz não lê a entrada dos colegas.
r = client.get("/api/usuarios/acesso", headers=cab("ana@x.com"))
checa(10, f"analista sem permissão de usuários: {r.status_code}", r.status_code == 403)

# 11. A rota /acesso não foi engolida pela /{usuario_id}.
r = client.get(f"/api/usuarios/{ana.id}", headers=cab("admin@x.com"))
checa(11, f"GET /usuarios/<id> segue funcionando: {r.status_code}", r.status_code == 200)

db.close()
print()
if falhou:
    print(f"PROVA FALHOU nos itens: {falhou}")
    sys.exit(1)
print(f"PROVA OK: {TOTAL} checagens verdes")
