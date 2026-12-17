"""prova_escopo_sem_dono.py: tarefa sem dono (setor Cliente) aparece a quem atende
a empresa, e só a ele (2026-12-17, caso do estagiário que não via os documentos
da Mariella). Rodar: python provas/prova_escopo_sem_dono.py"""
import os, sys, tempfile
from pathlib import Path
_tmp = tempfile.mkdtemp()
os.environ["DATABASE_URL"] = f"sqlite:///{_tmp}/p.db"
os.environ["UPLOAD_DIR"] = f"{_tmp}/u"
os.environ.setdefault("SECRET_KEY", "chave-de-prova")
os.environ["ZOARIA_SSO_SECRET"] = ""
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from fastapi.testclient import TestClient                              # noqa: E402
from app.main import app                                               # noqa: E402
from app.database import SessionLocal, Base, engine                    # noqa: E402
from app.models import Empresa, EmpresaSetorResponsavel, Setor, Tarefa, Usuario, StatusTarefa  # noqa: E402
from app.auth import create_access_token, get_password_hash            # noqa: E402
from app.services import upload as up                                  # noqa: E402

ok = True
def check(nome, cond, extra=""):
    global ok
    print(("  OK   " if cond else "  FALHA ") + nome + (f"  {extra}" if extra and not cond else ""))
    ok = ok and bool(cond)

Base.metadata.create_all(bind=engine)
db = SessionLocal()
cli, cont = Setor(nome="Cliente"), Setor(nome="Contábil")
db.add_all([cli, cont]); db.commit()
def pessoa(nome, grupo="estagiario"):
    u = Usuario(nome=nome, email=f"{nome.lower()}@exemplo.test", senha_hash=get_password_hash("x"), grupo=grupo, ativo=True)
    db.add(u); db.commit(); return u
est, outro, chefe = pessoa("Estagiario"), pessoa("Outro"), pessoa("Chefe", "analista")
est.gestor_id = chefe.id
chefe.permissoes = '{"escopo_tarefas": "setor"}'
db.commit()
alfa, beta = Empresa(razao_social="ALFA", cnpj="11.222.333/0001-81"), Empresa(razao_social="BETA", cnpj="11.444.777/0001-61")
db.add_all([alfa, beta]); db.commit()
v = EmpresaSetorResponsavel(empresa_id=alfa.id, setor_id=cont.id, responsavel_id=est.id); v.responsaveis = [est]
db.add(v); db.commit()
def tarefa(emp, setor, dono=None):
    t = Tarefa(titulo="t", empresa_id=emp.id, setor_id=setor.id, competencia="11/2026",
               status=StatusTarefa.CONCLUIDA, responsavel_id=dono.id if dono else None)
    db.add(t); db.commit()
    t.anexo_nome = up.salvar_arquivo(f"x{t.id}", "comprovante.pdf", b"%PDF c"); db.commit()
    return t.id
t_alfa = tarefa(alfa, cli)                # sem dono, empresa que ele atende
t_beta = tarefa(beta, cli)                # sem dono, empresa que ele NÃO atende
t_colega = tarefa(alfa, cont, outro)      # com dono, de outra pessoa
for u in (est, outro, chefe):
    db.refresh(u)
db.expunge_all(); db.close()

c = TestClient(app)
def ids(u, rota="/api/documentos"):
    r = c.get(rota, headers={"Authorization": f"Bearer {create_access_token({'sub': u.email})}"})
    corpo = r.json(); lista = corpo if isinstance(corpo, list) else corpo.get("itens", corpo.get("documentos", []))
    return {d.get("tarefa_id", d.get("id")) for d in lista}, r
vistos, r = ids(est)
check("vê o documento da tarefa sem dono da empresa que atende", t_alfa in vistos, r.text[:300])
check("não vê a de empresa que não atende", t_beta not in vistos)
check("não vê a tarefa que tem dono e não é dele", t_colega not in vistos)
h = {"Authorization": f"Bearer {create_access_token({'sub': est.email})}"}
check("baixa o comprovante da tarefa sem dono", c.get(f"/api/tarefas/{t_alfa}/anexo", headers=h).status_code == 200)
check("não baixa o da outra empresa", c.get(f"/api/tarefas/{t_beta}/anexo", headers=h).status_code == 404)
vistos, _ = ids(chefe)
check("o gestor dele (escopo da equipe) também vê", t_alfa in vistos and t_beta not in vistos)
vistos, _ = ids(outro)
check("quem não atende a Alfa não vê a sem dono", t_alfa not in vistos and t_colega in vistos)
print("\nPROVA OK" if ok else "\nFALHOU"); sys.exit(0 if ok else 1)
