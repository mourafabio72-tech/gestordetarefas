"""prova_console_setor_cliente.py: o script de console que vincula as
obrigações do setor Cliente às empresas do modelo e gera as tarefas.
Rodar:  python provas/prova_console_setor_cliente.py"""
import os, sys, tempfile
from pathlib import Path
RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ)); sys.path.insert(0, str(RAIZ / "console"))
os.environ.setdefault("DATABASE_URL", "sqlite:///" + tempfile.mktemp(suffix=".db"))

from app.database import SessionLocal, Base, engine                      # noqa: E402
from app.models import Empresa, Obrigacao, Tarefa, Setor, ObrigacaoExcecao  # noqa: E402
import vincular_setor_cliente as v                                       # noqa: E402
from app.services import gerador as _g                                   # noqa: E402

ok = True
def check(nome, cond, extra=""):
    global ok
    print(("  OK   " if cond else "  FALHA ") + nome + (f"  {extra}" if extra else ""))
    ok = ok and bool(cond)

Base.metadata.create_all(bind=engine)
def g_atende(eid, sid=None):
    return _g._empresa_atende(db, eid, sid or cli.id)
db = SessionLocal()
cli = Setor(nome="Cliente"); fis = Setor(nome="Fiscal"); db.add_all([cli, fis]); db.commit()
a, b, c = (Empresa(razao_social=n, cnpj=f"0000000000000{i}", ativo=True, bloqueado=False)
           for i, n in enumerate(["ALFA LTDA", "BETA LTDA", "GAMA LTDA"], 1))
db.add_all([a, b, c]); db.commit()
mod = Obrigacao(nome="extrato_banc", ativa=True, sentido="receber", setor_id=cli.id,
                alvo_modo="vinculadas", competencia_ref="mes_anterior")
mod.empresas = [a, b]
comp = Obrigacao(nome="comprovantes", ativa=True, sentido="receber", setor_id=cli.id,
                 alvo_modo="vinculadas", competencia_ref="mes_anterior")
outra = Obrigacao(nome="DAS", ativa=True, sentido="entregar", setor_id=fis.id, alvo_modo="vinculadas")
db.add_all([mod, comp, outra]); db.commit()
db.add(ObrigacaoExcecao(obrigacao_id=comp.id, empresa_id=b.id)); db.commit()

linhas = []
r = v.executar(db, "11/2026", saida=linhas.append)
check("ensaio não vincula", len(comp.empresas) == 0 and r["vinculos"] == 1)
check("ensaio não cria tarefa", db.query(Tarefa).count() == 0)
check("mostra a exceção", any("exceção" in l and "Beta" in l for l in linhas), str(linhas))
r = v.executar(db, "11/2026", valendo=True, saida=linhas.append)
db.refresh(comp)
check("vincula só a Alfa", [e.id for e in comp.empresas] == [a.id])
ts = db.query(Tarefa).filter(Tarefa.obrigacao_id == comp.id).all()
check("gera a tarefa de 11/2026", len(ts) == 1 and ts[0].competencia == "11/2026", str([t.competencia for t in ts]))
check("não toca outro setor", len(outra.empresas) == 0)
check("não gera do modelo", db.query(Tarefa).filter(Tarefa.obrigacao_id == mod.id).count() == 0)
r = v.executar(db, "11/2026", valendo=True, saida=linhas.append)
check("rodar de novo não duplica", r["vinculos"] == 0 and r["criadas"] == 0)
l2 = []
v.executar(db, "11/2026", saida=l2.append, so=["nada-casa"])
check("--so filtra obrigação", not any(l.startswith("== ") for l in l2))
l3 = []
v.executar(db, "11/2026", saida=l3.append, excluir=["alfa"])
check("--excluir tira a empresa", any("Excluída: Alfa" in l for l in l3) and not any("+ Alfa" in l for l in l3))
from app.models import EmpresaSetorResponsavel
db.add(EmpresaSetorResponsavel(empresa_id=c.id, setor_id=fis.id)); db.commit()   # Gama: só Fiscal
d = Empresa(razao_social="DELTA LTDA", cnpj="00000000000004", ativo=True, bloqueado=False)
db.add(d); db.commit()                                                        # Delta: sem matriz
l4 = []
r = v.executar(db, "11/2026", saida=l4.append, base_modo="matriz", valendo=True)
db.refresh(mod)
check("matriz: Delta sem matriz entra", d in mod.empresas, str(l4))
check("matriz: Gama só Fiscal fica fora", c not in mod.empresas)
check("matriz: o modelo também recebe", any(l.startswith("== extrato_banc") for l in l4))
check("matriz: exceção respeitada", b not in comp.empresas)
# --base email: Gama tem e-mail e matriz só Fiscal; Delta sem e-mail.
c.email = "gama@exemplo.com"; db.commit()
l5 = []
r = v.executar(db, "11/2026", saida=l5.append, base_modo="email")
check("email ensaio: aponta Gama na matriz", any("Marca Cliente na matriz: Gama" in l for l in l5), str(l5))
check("email ensaio: não grava", not g_atende(c.id))
r = v.executar(db, "11/2026", saida=l5.append, base_modo="email", valendo=True)
check("email: Gama passa a atender Cliente", g_atende(c.id))
check("email: Gama continua no Fiscal", g_atende(c.id, fis.id))
check("email: Gama ganha tarefa de 11/2026",
      db.query(Tarefa).filter(Tarefa.empresa_id == c.id, Tarefa.obrigacao_id == mod.id,
                              Tarefa.competencia == "11/2026").count() == 1)
check("email: Delta sem e-mail não ganha nada novo", r["marcadas"] == 1)
cmv = Obrigacao(nome="calculo_cmv", ativa=True, sentido="receber", setor_id=cli.id,
                competencia_ref="mes_anterior")                    # regra vazia: todas
db.add(cmv); db.commit()
c.segmento = "servico"; db.commit()
l6 = []
v.executar(db, "11/2026", saida=l6.append, base_modo="email", so=["banc"], sem_cmv_servico=True)
check("cmv ensaio: aponta Gama (serviço)", any("Sem CMV (serviço): Gama" in l for l in l6), str(l6))
check("cmv ensaio: não cria exceção", c.id not in _g.excecoes_da(db, cmv))
v.executar(db, "11/2026", saida=l6.append, base_modo="email", so=["banc"], sem_cmv_servico=True, valendo=True)
check("cmv: Gama com exceção", c.id in _g.excecoes_da(db, cmv))
check("cmv: Gama fora do alvo", c.id not in {e.id for e in _g.empresas_alvo(db, cmv)})
print("\nRESULTADO:", "TUDO OK" if ok else "HÁ FALHAS")
sys.exit(0 if ok else 1)
