"""prova_console_acertos_cliente.py: responsável do setor Cliente em lote e
'aplicar a todas'. Rodar: python provas/prova_console_acertos_cliente.py"""
import os, sys, tempfile
from pathlib import Path
RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ)); sys.path.insert(0, str(RAIZ / "console"))
os.environ.setdefault("DATABASE_URL", "sqlite:///" + tempfile.mktemp(suffix=".db"))
from app.database import SessionLocal, Base, engine                      # noqa: E402
from app.models import (Empresa, EmpresaSetorResponsavel, Obrigacao, Setor, Tarefa,  # noqa: E402
                        Usuario, StatusTarefa)
import acertos_setor_cliente as ac                                       # noqa: E402

ok = True
def check(nome, cond, extra=""):
    global ok
    print(("  OK   " if cond else "  FALHA ") + nome + (f"  {extra}" if extra else ""))
    ok = ok and bool(cond)

Base.metadata.create_all(bind=engine)
db = SessionLocal()
cli = Setor(nome="Cliente"); fis = Setor(nome="Fiscal"); db.add_all([cli, fis]); db.commit()
ana = Usuario(nome="Ana Souza", email="ana@x.com", senha_hash="x", ativo=True)
bia = Usuario(nome="Bia Lima", email="bia@x.com", senha_hash="x", ativo=True)
anb = Usuario(nome="Ana Beatriz", email="anab@x.com", senha_hash="x", ativo=True)
db.add_all([ana, bia, anb]); db.commit()
a = Empresa(razao_social="ALFA LTDA", cnpj="00000000000001", ativo=True, bloqueado=False)
b = Empresa(razao_social="BETA LTDA", cnpj="00000000000002", ativo=True, bloqueado=False)
db.add_all([a, b]); db.commit()
va = EmpresaSetorResponsavel(empresa_id=a.id, setor_id=cli.id)
vb = EmpresaSetorResponsavel(empresa_id=b.id, setor_id=cli.id, responsavel_id=bia.id)
db.add_all([va, vb]); db.commit()
o = Obrigacao(nome="extrato_banc", ativa=True, sentido="receber", setor_id=cli.id, alvo_modo="vinculadas")
ap = Obrigacao(nome="extrato_aplic", ativa=True, sentido="receber", setor_id=cli.id, alvo_modo="vinculadas")
db.add_all([o, ap]); db.commit()
t = Tarefa(titulo="Extrato", empresa_id=a.id, obrigacao_id=o.id, setor_id=cli.id,
           competencia="11/2026", status=StatusTarefa.PENDENTE)
db.add(t); db.commit()

l = []
ac.responsaveis(db, None, saida=l.append)
check("lista a Alfa sem responsável", any("Alfa" in x for x in l) and not any("Beta" in x for x in l), str(l))
l = []
check("trecho ambíguo não grava", ac.responsaveis(db, ["ana"], valendo=True, saida=l.append) == 0
      and va.responsavel_id is None, str(l))
ac.responsaveis(db, ["ana@", "bia"], valendo=True, saida=l.append)
db.refresh(va); db.refresh(t)
check("Alfa ganha Ana principal", va.responsavel_id == ana.id and [u.id for u in va.responsaveis] == [ana.id, bia.id])
check("tarefa sem dono ganha a Ana", t.responsavel_id == ana.id)
check("Beta intocada", vb.responsavel_id == bia.id)

l = []
ac.aplicar_todas(db, ["banc"], saida=l.append)
check("ensaio não muda", o.alvo_modo == "vinculadas")
ac.aplicar_todas(db, ["banc"], valendo=True, saida=l.append)
db.refresh(o); db.refresh(ap)
check("extrato passa a valer para todas", o.alvo_modo == "regra")
check("aplicação fica vinculadas", ap.alvo_modo == "vinculadas")
print("\nRESULTADO:", "TUDO OK" if ok else "HÁ FALHAS")
sys.exit(0 if ok else 1)
