"""
prova_integracao_hub.py: o Hub pede o contato e o WhatsApp da cobrança (Fase 55 do
Trabalho 11 do Hub, 2026-11-28). Sem rede: o envio ao ZapContábil é simulado.

  1. sem a variável, ou com menos de 32 caracteres: 404; token errado: 401;
  2. contato devolve os e-mails da ficha e dos usuários-cliente, e quantos WhatsApp;
  3. empresa bloqueada, inativa ou desconhecida: 404 igual;
  4. WhatsApp vai para o número do CADASTRO, nunca para um número do pedido;
  5. texto vazio ou grande demais: 400; empresa sem número: ok falso, sem envio;
  6. log sem token, e-mail nem telefone;
  7. empresa do onboarding: cria uma vez só, com as tarefas do mês a partir do início do contrato;
  8. escopo: só o setor do serviço contratado e os que não são serviço (Cliente) ficam marcados.

    python provas/prova_integracao_hub.py
"""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
_tmp = tempfile.mkdtemp(prefix="prova-int-hub-")
os.environ["DATABASE_URL"] = f"sqlite:///{_tmp}/prova.db"
os.environ["UPLOAD_DIR"] = f"{_tmp}/uploads"
os.environ.setdefault("SECRET_KEY", "chave-de-prova")
os.environ.pop("RECEBIDOS_INTEGRACAO_TOKEN", None)

from fastapi.testclient import TestClient                 # noqa: E402
from app.database import Base, engine, SessionLocal       # noqa: E402
from app.models import Empresa, Usuario                   # noqa: E402
from app.services import whatsapp as wa                   # noqa: E402
from app.main import app                                  # noqa: E402

Base.metadata.create_all(bind=engine)
client = TestClient(app, raise_server_exceptions=False)
falhou = []
saida = []


class Tee:
    def __init__(self, real):
        self.real = real

    def write(self, s):
        saida.append(s)
        return self.real.write(s)

    def flush(self):
        self.real.flush()


sys.stdout = Tee(sys.stdout)


def checa(n, descricao, condicao, extra=""):
    print(("  ok  " if condicao else "FALHA ") + f"{n:>4}. {descricao}" + (f"  ({extra})" if extra and not condicao else ""))
    if not condicao:
        falhou.append(n)


enviados = []


async def zap_falso(phone, message, cfg, user_id=None, **kw):
    enviados.append((phone, message))
    return {"success": True}


wa.send_whatsapp_message = zap_falso

db = SessionLocal()
a = Empresa(razao_social="Alfa Comércio Ltda", cnpj="11.222.333/0001-81", email="fin@alfa.com.br; socio@alfa.com.br",
            telefone="(11) 98888-7777")
b = Empresa(razao_social="Beta Ltda", cnpj="22.333.444/0001-90", bloqueado=True, email="b@beta.com.br")
c = Empresa(razao_social="Gama Ltda", cnpj="33.444.555/0001-00", email="g@gama.com.br")
db.add_all([a, b, c])
db.commit()
db.add(Usuario(nome="Sócia Alfa", email="socia@alfa.com.br", tipo="cliente", empresa_id=a.id, telefone="11977776666",
               ativo=True, senha_hash="x", grupo="usuario"))
db.commit()

TOKEN = "t" * 40
H = {"Authorization": f"Bearer {TOKEN}"}


def contato(cnpj, h=None):
    return client.get("/api/integracao/hub/contato", params={"cnpj": cnpj}, headers=H if h is None else h)


def zap(corpo, h=None):
    return client.post("/api/integracao/hub/whatsapp", json=corpo, headers=H if h is None else h)


checa(1, "sem a variável: 404", contato("11222333000181").status_code == 404)
os.environ["RECEBIDOS_INTEGRACAO_TOKEN"] = "curto"
checa(2, "token configurado curto: 404", contato("11222333000181", {"Authorization": "Bearer curto"}).status_code == 404)
os.environ["RECEBIDOS_INTEGRACAO_TOKEN"] = TOKEN
checa(3, "token errado: 401", contato("11222333000181", {"Authorization": "Bearer " + "x" * 40}).status_code == 401)
checa(4, "sem token: 401", contato("11222333000181", {}).status_code == 401)

r = contato("11222333000181")
j = r.json()
checa(5, "contato: e-mails da ficha e da usuária-cliente, 2 WhatsApp", r.status_code == 200
      and sorted(j["emails"]) == ["fin@alfa.com.br", "socia@alfa.com.br", "socio@alfa.com.br"] and j["whatsapp"] == 2, str(j))
checa(6, "CNPJ formatado de outro jeito acha igual", contato("11.222.333/0001-81").status_code == 200)
r_bloq, r_desc, r_mal = contato("22333444000190"), contato("99888777000166"), contato("123")
checa(7, "bloqueada, desconhecida e malformada: o mesmo 404",
      r_bloq.status_code == r_desc.status_code == r_mal.status_code == 404 and r_bloq.json() == r_desc.json())
s = SessionLocal()
s.query(Empresa).filter(Empresa.id == c.id).update({"ativo": False})
s.commit()
s.close()
checa(8, "inativa: 404", contato("33444555000100").status_code == 404)

r = zap({"cnpj": "11222333000181", "texto": "Faltam documentos de outubro.", "numero": "5511900000000"})
j = r.json()
numeros = sorted(n for n, _ in enviados)
checa(9, "WhatsApp para os 2 números do cadastro", r.status_code == 200 and j == {"ok": True, "enviados": 2, "falhas": 0}
      and numeros == sorted([wa.normalizar_telefone("(11) 98888-7777"), wa.normalizar_telefone("11977776666")]), f"{j} {numeros}")
checa(10, "o número do pedido é ignorado", not any("900000000" in n for n in numeros))
checa(11, "texto vazio: 400", zap({"cnpj": "11222333000181", "texto": "  "}).status_code == 400)
checa(12, "texto grande demais: 400", zap({"cnpj": "11222333000181", "texto": "x" * 1501}).status_code == 400)
checa(13, "corpo que não é objeto: 400", client.post("/api/integracao/hub/whatsapp", content=b"[1]", headers={**H, "Content-Type": "application/json"}).status_code == 400)
checa(14, "empresa bloqueada no WhatsApp: 404", zap({"cnpj": "22333444000190", "texto": "oi"}).status_code == 404)
s = SessionLocal()
s.add(Empresa(razao_social="Delta Ltda", cnpj="44.555.666/0001-10", email="d@delta.com.br"))
s.commit()
s.close()
antes = len(enviados)
j = zap({"cnpj": "44555666000110", "texto": "oi"}).json()
checa(15, "empresa sem número: ok falso, nenhum envio", j["ok"] is False and len(enviados) == antes)
checa(16, "WhatsApp sem token: 401", zap({"cnpj": "11222333000181", "texto": "oi"}, {}).status_code == 401)

import app.routes.integracao_hub as ih  # noqa: E402
ih._contagem.clear()
codigos = [zap({"cnpj": "11222333000181", "texto": "oi"}).status_code for _ in range(4)]
checa(19, "teto de 3 WhatsApp por empresa por dia: o 4º leva 429", codigos == [200, 200, 200, 429], str(codigos))
grande = client.post("/api/integracao/hub/whatsapp", content=b"{" + b" " * 20000 + b"}",
                     headers={**H, "Content-Type": "application/json"})
checa(20, "pedido grande demais: 413", grande.status_code == 413)

# ---- empresa do onboarding (2026-12-15) ----
from datetime import date  # noqa: E402
from app.models import Obrigacao, Tarefa  # noqa: E402
hoje = date.today()
antes_mes = (hoje.year - 1, 12) if hoje.month == 1 else (hoje.year, hoje.month - 1)
s = SessionLocal()
s.add(Obrigacao(nome="Extrato", ativa=True, meses_ativos="1,2,3,4,5,6,7,8,9,10,11,12"))
s.commit()
s.close()


def empresa(corpo, h=None):
    return client.post("/api/integracao/hub/empresa", json=corpo, headers=H if h is None else h)


def total():
    s = SessionLocal()
    try:
        return s.query(Empresa).count()
    finally:
        s.close()


nova = {"razao_social": "PADARIA NOVA LTDA", "cnpj": "45723174000110", "email": "a@padaria.com.br; b@padaria.com.br",
        "telefone": "5511955554444", "grupo": "Grupo Pão", "regime_tributario": "simples_nacional",
        "inicio_competencia": f"{antes_mes[0]}-{antes_mes[1]:02d}"}
checa(21, "empresa sem token: 401", empresa(nova, {}).status_code == 401)
antes = total()
r = empresa(nova)
j = r.json()
checa(22, "empresa nova: criada, ativa, com as tarefas do mês", r.status_code == 200 and j["criada"] and j["situacao"] == "ativa"
      and j["tarefas"] >= 1 and total() == antes + 1, str(j))
s = SessionLocal()
e = s.query(Empresa).filter(Empresa.id == j["id"]).first()
checa(23, "gravou o que veio, com a máscara no CNPJ", e.cnpj == "45.723.174/0001-10" and e.regime_tributario == "simples_nacional"
      and e.inicio_competencia == f"{antes_mes[1]:02d}/{antes_mes[0]}" and e.grupo == "Grupo Pão" and not e.bloqueado)
s.close()
r2 = empresa({**nova, "cnpj": "45.723.174/0001-10", "razao_social": "Outro nome"}).json()
checa(24, "repetir não duplica nem muda o cadastro", r2["id"] == j["id"] and r2["criada"] is False and total() == antes + 1)
s = SessionLocal()
checa(25, "o nome ficou o de antes", "Outro" not in s.query(Empresa).filter(Empresa.id == j["id"]).first().razao_social)
checa(26, "bloqueada e inativa: devolve a que existe", empresa({**nova, "cnpj": "11222333000181"}).json()["criada"] is False)
s.query(Empresa).filter(Empresa.id == j["id"]).update({"ativo": False})
s.commit()
r3 = empresa(nova).json()
checa(27, "inativa no Tareffas: diz inativa e não religa", r3["situacao"] == "inativa" and r3["criada"] is False and total() == antes + 1)
futura = empresa({**nova, "cnpj": "11444777000161", "inicio_competencia": f"{hoje.year}-{hoje.month:02d}"}).json()
checa(28, "contrato começa este mês: a competência do mês passado não vira tarefa", futura["criada"] and futura["tarefas"] == 0
      and s.query(Tarefa).filter(Tarefa.empresa_id == futura["id"]).count() == 0, str(futura))
s.close()
ruins = [{**nova, "cnpj": "11222333000182"}, {**nova, "bloqueado": False}, {**nova, "cnpj": "19131243000197", "razao_social": ""},
         {**nova, "cnpj": "19131243000197", "regime_tributario": "xis"}, {**nova, "cnpj": "19131243000197", "grupo": "x" * 81},
         {**nova, "cnpj": "19131243000197", "inicio_competencia": "agora"}, {**nova, "cnpj": 5}]
codigos = [empresa(x).status_code for x in ruins]
checa(29, "CNPJ errado, campo a mais, vazio, regime, tamanho, competência e tipo: 400", codigos == [400] * 7 and total() == antes + 2, str(codigos))

# ---- escopo contratado (2026-12-15) ----
from app.models import EmpresaSetorResponsavel, Setor  # noqa: E402
s = SessionLocal()
for n in ("Contabilidade", "Fiscal", "DP", "Financeiro", "Cliente"):
    s.add(Setor(nome=n, ativo=True))
s.add(Setor(nome="Fiscal antigo", ativo=False))
s.commit()
for st in s.query(Setor).filter(Setor.ativo == True).all():  # noqa: E712
    s.add(Obrigacao(nome="Obrigação " + st.nome, ativa=True, setor_id=st.id, meses_ativos="1,2,3,4,5,6,7,8,9,10,11,12"))
s.commit()


def marcados(eid):
    return sorted(n for (n,) in s.query(Setor.nome).join(EmpresaSetorResponsavel, EmpresaSetorResponsavel.setor_id == Setor.id)
                  .filter(EmpresaSetorResponsavel.empresa_id == eid))


def setores_das_tarefas(eid):
    return sorted(n for (n,) in s.query(Setor.nome).join(Tarefa, Tarefa.setor_id == Setor.id).filter(Tarefa.empresa_id == eid))


f = empresa({**nova, "cnpj": "19131243000197", "escopo": ["fiscal", "contabil"]}).json()
certo = ["Cliente", "Contabilidade", "Fiscal"]
checa(30, "escopo: marca os contratados e o Cliente, sem responsável", marcados(f["id"]) == certo and f["setores"] == certo, str(f))
checa(31, "as tarefas já nascem só desses setores", setores_das_tarefas(f["id"]) == certo, str(setores_das_tarefas(f["id"])))
b = empresa({**nova, "cnpj": "00000000000191", "escopo": ["beneficios"]}).json()
checa(32, "Gestão de Benefícios fica no DP", marcados(b["id"]) == ["Cliente", "DP"], str(b))
t = empresa({**nova, "cnpj": "60746948000112"}).json()
checa(33, "sem escopo: sem matriz, atende todos", t["criada"] and marcados(t["id"]) == [] and len(setores_das_tarefas(t["id"])) == 5, str(t))
empresa({**nova, "cnpj": "19131243000197", "escopo": ["dp"]})
checa(34, "repetir não muda os setores da que já existe", marcados(f["id"]) == certo)
checa(35, "escopo inventado ou em texto: 400", [empresa({**nova, "cnpj": "33000167000101", "escopo": x}).status_code
                                              for x in (["xis"], "fiscal", [1], [["dp"]])] == [400] * 4)
s.close()

tudo = "".join(saida)
checa(17, "log com os eventos", "INTEGRACAO_HUB_CONTATO" in tudo and "INTEGRACAO_HUB_WHATSAPP" in tudo
      and "INTEGRACAO_HUB_NEGADA" in tudo)
checa(18, "log sem token, e-mail nem telefone", TOKEN not in tudo and "@alfa" not in tudo and "98888" not in tudo
      and "97777" not in tudo)

db.close()
print()
print("PROVA OK" if not falhou else f"FALHAS: {falhou}")
sys.exit(1 if falhou else 0)
