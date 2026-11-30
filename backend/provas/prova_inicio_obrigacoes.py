"""
prova_inicio_obrigacoes.py: início das obrigações por empresa.

Cliente cadastrado em novembro para assumir a partir da competência 01/2027
ganhava na hora as tarefas do mês corrente. Agora a empresa tem
`inicio_competencia` e:
  · o gerador não cria tarefa de competência anterior (em todo caminho);
  · salvar o início cancela, como "não se aplica", o que já estava em aberto
    antes dele, sem tocar concluída nem tarefa avulsa.

Rodar:  python provas/prova_inicio_obrigacoes.py
"""
import os, sys, tempfile
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
os.environ.setdefault("DATABASE_URL", "sqlite:///" + tempfile.mktemp(suffix=".db"))

from app.database import SessionLocal, Base, engine                       # noqa: E402
from app.models import Empresa, Obrigacao, Tarefa, StatusTarefa           # noqa: E402
from app.schemas import EmpresaCreate                                     # noqa: E402
from app.services.gerador import (gerar_para_empresa, gerar_tarefas,      # noqa: E402
                                  antes_do_inicio, cancelar_antes_do_inicio)

ok = True
def check(nome, cond, extra=""):
    global ok
    print(("  OK   " if cond else "  FALHA ") + nome + (f"  {extra}" if extra else ""))
    ok = ok and bool(cond)

Base.metadata.create_all(bind=engine)
db = SessionLocal()

print("\n=== 1. o campo aceita os dois formatos e grava MM/AAAA ===")
check("AAAA-MM do navegador", EmpresaCreate(razao_social="x", inicio_competencia="2027-01").inicio_competencia == "01/2027")
check("MM/AAAA", EmpresaCreate(razao_social="x", inicio_competencia="1/2027").inicio_competencia == "01/2027")
check("vazio vira nada", EmpresaCreate(razao_social="x", inicio_competencia="").inicio_competencia is None)
try:
    EmpresaCreate(razao_social="x", inicio_competencia="13/2027"); check("mês 13 recusado", False)
except Exception:
    check("mês 13 recusado", True)

print("\n=== 2. comparação atravessa a virada do ano ===")
e = Empresa(razao_social="Cliente Novo Ficticio", inicio_competencia="01/2027")
check("10/2026 é antes", antes_do_inicio(e, "10/2026"))
check("12/2026 é antes", antes_do_inicio(e, "12/2026"))
check("01/2027 não é antes", not antes_do_inicio(e, "01/2027"))
check("03/2027 não é antes", not antes_do_inicio(e, "03/2027"))
check("sem início não corta", not antes_do_inicio(Empresa(razao_social="y"), "01/2000"))

print("\n=== 3. gerador respeita o início (cadastro e mês) ===")
o = Obrigacao(nome="Obrigação mensal fictícia", ativa=True, competencia_ref="mes_anterior",
              meses_ativos=",".join(str(m) for m in range(1, 13)))
novo = Empresa(razao_social="Cliente Novo Ficticio", ativo=True, inicio_competencia="01/2027")
antigo = Empresa(razao_social="Cliente Antigo Ficticio", ativo=True)
db.add_all([o, novo, antigo]); db.commit()
r = gerar_para_empresa(db, novo, 11, 2026)           # competência 10/2026
check("cadastro em nov/2026 não gera nada", r["criadas"] == 0, str(r))
gerar_tarefas(db, 12, 2026)                          # competência 11/2026
check("geração de dez/2026 pula o novo",
      db.query(Tarefa).filter_by(empresa_id=novo.id).count() == 0)
check("e gera para o antigo", db.query(Tarefa).filter_by(empresa_id=antigo.id).count() == 1)
gerar_tarefas(db, 2, 2027)                           # competência 01/2027
check("fev/2027 gera a competência 01/2027 do novo",
      db.query(Tarefa).filter_by(empresa_id=novo.id, competencia="01/2027").count() == 1)

print("\n=== 4. salvar o início cancela o que já estava em aberto antes ===")
dez = Empresa(razao_social="Cliente Cadastrado Sem Inicio", ativo=True)
db.add(dez); db.commit()
gerar_para_empresa(db, dez, 11, 2026)                # 10/2026 aberta
gerar_tarefas(db, 12, 2026)                          # 11/2026 aberta
concluida = db.query(Tarefa).filter_by(empresa_id=dez.id, competencia="10/2026").first()
concluida.status = StatusTarefa.CONCLUIDA
avulsa = Tarefa(titulo="Avulsa", empresa_id=dez.id, competencia="11/2026", status=StatusTarefa.PENDENTE)
db.add(avulsa); db.commit()
dez.inicio_competencia = "01/2027"
n = cancelar_antes_do_inicio(db, dez, None); db.commit()
check("uma cancelada (a 11/2026 aberta)", n == 1, f"({n})")
t11 = db.query(Tarefa).filter_by(empresa_id=dez.id, competencia="11/2026", obrigacao_id=o.id).first()
check("ficou CANCELADA e não se aplica", t11.status == StatusTarefa.CANCELADA and t11.nao_se_aplica)
check("motivo diz o início", "01/2027" in (t11.nao_se_aplica_motivo or ""))
db.refresh(concluida); db.refresh(avulsa)
check("concluída intocada", concluida.status == StatusTarefa.CONCLUIDA)
check("avulsa intocada", avulsa.status == StatusTarefa.PENDENTE)
check("nada apagado", db.query(Tarefa).filter_by(empresa_id=dez.id).count() == 3)
gerar_tarefas(db, 12, 2026)
check("regerar não ressuscita", db.query(Tarefa).filter_by(
    empresa_id=dez.id, competencia="11/2026", obrigacao_id=o.id).count() == 1)

print("\nRESULTADO:", "TUDO OK" if ok else "HÁ FALHAS")
sys.exit(0 if ok else 1)
