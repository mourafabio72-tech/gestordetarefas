"""
prova_cobranca_cliente.py: cobrança por e-mail ao cliente do documento que falta.

  · cobra só o que o Painel chama de "Aguardando cliente";
  · um e-mail por empresa, com todas as pendências e o link de cada uma;
  · destino = e-mails da ficha da empresa + usuários-cliente;
  · a régua dispara N dias antes, no dia, e atrasada a cada M dias,
    no máximo uma vez por empresa por dia, e não roda desligada.

O envio de e-mail é trocado por uma função falsa: nada sai da máquina.
Rodar:  python provas/prova_cobranca_cliente.py
"""
import os, sys, tempfile
from datetime import datetime, timedelta
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
os.environ.setdefault("DATABASE_URL", "sqlite:///" + tempfile.mktemp(suffix=".db"))

from app.database import SessionLocal, Base, engine                       # noqa: E402
from app.models import Empresa, Obrigacao, Tarefa, StatusTarefa, Usuario, Setor  # noqa: E402
from app.services import cobranca_cliente as cob                         # noqa: E402
from app.services import config as cfgmod                                 # noqa: E402

ok = True
def check(nome, cond, extra=""):
    global ok
    print(("  OK   " if cond else "  FALHA ") + nome + (f"  {extra}" if extra else ""))
    ok = ok and bool(cond)

enviados = []
def falso(to, subject, body, cfg, anexos=None, html=None, imagens=None):
    enviados.append({"to": to, "assunto": subject, "texto": body, "html": html})
    return {"success": True}
cob.send_email = falso

Base.metadata.create_all(bind=engine)
db = SessionLocal()
cfgmod.salvar(db, {"public_url": "https://tareffas.exemplo"})

hoje = cob.hoje_local()
def dia(n):
    return datetime.combine(hoje + timedelta(days=n), datetime.min.time())

cliente = Setor(nome="Cliente"); fiscal = Setor(nome="Fiscal")
db.add_all([cliente, fiscal]); db.commit()
receber = Obrigacao(nome="Extrato bancário", mininome="Extrato", ativa=True, sentido="receber",
                    setor_id=cliente.id)
calc = Obrigacao(nome="calc_irrf_ret", ativa=True, sentido="receber", exige_documento=True,
                 setor_id=fiscal.id)
entregar = Obrigacao(nome="DAS", ativa=True, sentido="entregar", exige_documento=True)
interna = Obrigacao(nome="Conciliar", ativa=True, sentido="interna")
a = Empresa(razao_social="Cliente Alfa Ficticio", email="alfa@exemplo.com; socio@exemplo.com", ativo=True)
b = Empresa(razao_social="Cliente Beta Ficticio", email="", ativo=True)
c = Empresa(razao_social="Cliente Bloqueado Ficticio", email="c@exemplo.com", ativo=True, bloqueado=True)
db.add_all([receber, calc, entregar, interna, a, b, c]); db.commit()
db.add(Usuario(nome="Usuária Cliente", email="contato@exemplo.com", senha_hash="x",
               tipo="cliente", empresa_id=a.id, ativo=True))

def T(emp, o, prazo, **kw):
    t = Tarefa(titulo=o.nome, empresa_id=emp.id, obrigacao_id=o.id, competencia="11/2026",
               data_prazo=dia(prazo), status=kw.pop("status", StatusTarefa.PENDENTE), **kw)
    db.add(t); return t

a1 = T(a, receber, 3)                                  # entra
a2 = T(a, receber, -1, status=StatusTarefa.ATRASADA)   # entra
T(a, receber, 5, anexo_nome="x.pdf")                   # já mandou: fora
T(a, receber, 3, status=StatusTarefa.CONCLUIDA)        # concluída: fora
T(a, entregar, 3)                                      # entregar: fora
T(a, interna, 3)                                       # interna: fora
T(a, calc, 3)                                          # Fiscal: fora por padrão
b1 = T(b, receber, 0)                                  # sem e-mail
T(c, receber, 0)                                       # bloqueada: fora
db.commit()

print("\n=== 1. só o que aguarda o cliente ===")
p = cob.pendencias(db)
check("Alfa com 2 pendências", len(p.get(a.id, [])) == 2, str([t.id for t in p.get(a.id, [])]))
check("bloqueada fora", c.id not in p)
check("atrasada primeiro", p[a.id][0].id == a2.id)

check("cálculo do Fiscal fora por padrão", all(t.obrigacao_id != calc.id for t in p[a.id]))
check("nem aparece na prévia", all(x["obrigacao_id"] != calc.id for l in cob.previa(db) for x in l["tarefas"]))
check("nem se a janela pedir", a.id not in cob.pendencias(db, [a.id], obrigacao_ids={calc.id}))
check("marcar não faz entrar", cob.gravar_cobraveis(db, [calc.id], [calc.id]) >= 0
      and all(t.obrigacao_id != calc.id for t in cob.pendencias(db)[a.id]))
cob.gravar_cobraveis(db, [receber.id], [])
check("desmarcar tira a do Cliente", a.id not in cob.pendencias(db))
check("e ela segue na prévia, desmarcada", any(not x["cobrar"] for l in cob.previa(db) for x in l["tarefas"]))
cob.gravar_cobraveis(db, [receber.id], [receber.id])
check("e volta", len(cob.pendencias(db)[a.id]) == 2)

print("\n=== 2. destinatários: ficha da empresa + usuário-cliente ===")
em = cob.emails_da_empresa(db, a)
check("três e-mails", sorted(em) == ["alfa@exemplo.com", "contato@exemplo.com", "socio@exemplo.com"], str(em))

print("\n=== 3. botão: um e-mail por empresa, com link de cada pendência ===")
res = cob.cobrar(db, [a.id, b.id], usuario_id=None)
check("um e-mail só (Beta sem e-mail)", len(enviados) == 1, str(len(enviados)))
check("Beta volta com o motivo", any(r["empresa_id"] == b.id and not r["enviado"]
                                     and "sem e-mail" in r["motivo"] for r in res))
txt = enviados[0]["texto"]
check("usa o mininome", "Extrato" in txt)
check("dois links de envio", txt.count("https://tareffas.exemplo/enviar/") == 2)
check("marca o atrasado", "atrasado" in txt)
check("assunto conta 2", "2 documentos pendentes" in enviados[0]["assunto"], enviados[0]["assunto"])
db.refresh(a1)
check("registrou na tarefa", a1.cobrancas == 1 and a1.cobrado_em is not None)

print("\n=== 4. régua desligada não manda nada ===")
enviados.clear()
check("vazia", cob.regua(db) == [] and not enviados)

print("\n=== 5. régua ligada: no máximo uma vez por dia ===")
cfgmod.salvar(db, {"cobranca_cliente_ativo": "1"})
r = cob.regua(db)
check("Alfa já cobrada hoje (manual conta)", all(x["empresa_id"] != a.id for x in r), str(r))
for t in p[a.id]:
    t.cobrado_em = dia(-1)
db.commit()
r = cob.regua(db)
check("cobra a Alfa", any(x["empresa_id"] == a.id and x["enviado"] for x in r), str(r))
r = cob.regua(db)
check("de novo no mesmo dia, não", all(x["empresa_id"] != a.id for x in r))

print("\n=== 6. recorte por competência ===")
t10 = Tarefa(titulo="Extrato", empresa_id=a.id, obrigacao_id=receber.id, competencia="10/2026",
             data_prazo=dia(-20), status=StatusTarefa.ATRASADA)
db.add(t10); db.commit()
check("sem recorte entra outubro", len(cob.pendencias(db)[a.id]) == 3)
check("com 11/2026 só novembro", len(cob.pendencias(db, competencia="11/2026")[a.id]) == 2)
check("10/2026 nada da Beta", b.id not in cob.pendencias(db, competencia="10/2026"))
enviados.clear()
cob.cobrar(db, [a.id], competencia="11/2026")
check("e-mail de novembro sem outubro", "outubro" not in enviados[0]["texto"] and "novembro" in enviados[0]["texto"])

print("\n=== 7. quando dispara ===")
d = cob.dispara_hoje
h = hoje
check("3 dias antes", d(h + timedelta(days=3), h, 3, 3))
check("2 dias antes não", not d(h + timedelta(days=2), h, 3, 3))
check("no dia", d(h, h, 3, 3))
check("3 dias atrasada", d(h - timedelta(days=3), h, 3, 3))
check("1 dia atrasada não", not d(h - timedelta(days=1), h, 3, 3))
check("intervalo 0 não insiste", not d(h - timedelta(days=3), h, 3, 0))

print("\n=== 7b. a prévia diz quando foi cobrada ===")
pv = {l["empresa_id"]: l for l in cob.previa(db, competencia="11/2026")}
check("última cobrança com fuso", (pv[a.id]["ultima_cobranca"] or "").endswith("+00:00"), str(pv[a.id]["ultima_cobranca"]))
check("contagem de cobranças", pv[a.id]["cobrancas"] >= 1)
check("carimbo por tarefa", all(t["cobrado_em"] for t in pv[a.id]["tarefas"]))

print("\n=== 7c. disparo mensal ===")
import app.services.cobranca_cliente as _cc
real_hoje = _cc.hoje_local
cfgmod.salvar(db, {"cobranca_cliente_ativo": "1", "cobranca_dia_mes": str(hoje.day),
                   "cobranca_regua_prazo": "0"})
for tt in db.query(Tarefa).all():
    tt.cobrado_em = None
db.commit()
r = cob.regua(db, ensaio=True)
check("no dia do mês cobra toda empresa com pendência", len(r) == len(cob.pendencias(db)), str(r))
cfgmod.salvar(db, {"cobranca_dia_mes": str(hoje.day % 28 + 1)})
check("fora do dia, sem régua pelo prazo, ninguém", cob.regua(db, ensaio=True) == [])
cfgmod.salvar(db, {"cobranca_dia_mes": "0", "cobranca_regua_prazo": "1"})

print("\n=== 8. catálogo do setor Cliente, com motivo ===")
vazia = Obrigacao(nome="Comprovantes de pagamento", ativa=True, sentido="receber",
                  setor_id=cliente.id, alvo_modo="vinculadas")
semtarefa = Obrigacao(nome="Cálculo CMV", ativa=True, sentido="receber", setor_id=cliente.id)
enviar_cli = Obrigacao(nome="Aviso ao cliente", ativa=True, sentido="entregar", setor_id=cliente.id)
db.add_all([vazia, semtarefa, enviar_cli]); db.commit()
cat = {c["id"]: c for c in cob.obrigacoes_do_cliente(db, competencia="11/2026")}
check("só do setor Cliente", calc.id not in cat and receber.id in cat)
check("com pendência, sem motivo", cat[receber.id]["motivo"] is None and cat[receber.id]["aguardando"] >= 1)
check("sem vínculo diz isso", cat[vazia.id]["motivo"] == "nenhuma empresa vinculada")
check("sem tarefa diz o mês", cat[semtarefa.id]["motivo"] == "nenhuma tarefa gerada em 11/2026")
check("sentido errado aparece", "não é documento pedido" in cat[enviar_cli.id]["motivo"])
check("escopo: empresa fora do alcance não conta",
      cob.obrigacoes_do_cliente(db, [], "11/2026")[0]["tarefas"] == 0)

print("\nRESULTADO:", "TUDO OK" if ok else "HÁ FALHAS")
sys.exit(0 if ok else 1)
