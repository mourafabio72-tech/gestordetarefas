"""prova_console_levar_antigos.py: documentos de antes de 17/12 vão ao SharePoint.
Hub simulado, sem rede. Rodar: python provas/prova_console_levar_antigos.py"""
import os, sys, tempfile
from pathlib import Path
RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ)); sys.path.insert(0, str(RAIZ / "console"))
_tmp = tempfile.mkdtemp()
os.environ["DATABASE_URL"] = f"sqlite:///{_tmp}/p.db"
os.environ["UPLOAD_DIR"] = f"{_tmp}/u"
os.environ.setdefault("SECRET_KEY", "chave-de-prova")
os.environ["RECEBIDOS_INTEGRACAO_TOKEN"] = "segredo-de-prova-123"
os.environ["HUB_URL"] = "https://hub.exemplo.test"
import httpx                                                           # noqa: E402
from app.database import SessionLocal, Base, engine                    # noqa: E402
from app.models import Empresa, Tarefa, StatusTarefa                   # noqa: E402
from app.services import upload as up, hub_recebidos as hr             # noqa: E402
import levar_antigos_sharepoint as la                                  # noqa: E402

ok = True
def check(nome, cond, extra=""):
    global ok
    print(("  OK   " if cond else "  FALHA ") + nome + (f"  {extra}" if extra and not cond else ""))
    ok = ok and bool(cond)


class Hub:
    def __init__(self):
        self.chamadas, self.recusar = [], set()
    def post(self, url, headers=None, data=None, files=None):
        self.chamadas.append((data["tarefa_id"], files["arquivo"][0], url.rsplit("/", 1)[-1]))
        return httpx.Response(404 if data["cnpj"] in self.recusar else 200, json={})
    def close(self):
        pass


Base.metadata.create_all(bind=engine)
db = SessionLocal()
alfa = Empresa(razao_social="ALFA LTDA", cnpj="11.222.333/0001-81")
beta = Empresa(razao_social="BETA LTDA", cnpj="11.444.777/0001-61")
sem = Empresa(razao_social="SEM CNPJ LTDA")
db.add_all([alfa, beta, sem]); db.commit()


def tarefa(emp, comp="11/2026", status=StatusTarefa.CONCLUIDA, **kw):
    t = Tarefa(titulo="t", empresa_id=emp.id, competencia=comp, status=status, **kw)
    db.add(t); db.commit()
    return t


recibo = tarefa(alfa); recibo.anexo_nome = up.salvar_arquivo(f"ev{recibo.id}", "recibo.pdf", b"%PDF r")
link = tarefa(alfa); link.anexo_nome = up.salvar_arquivo("tokenantigo", "extrato.pdf", b"%PDF e")
guia = tarefa(beta, "10/2025"); up.trocar_saida(db, guia, "guia.pdf", b"%PDF g")
aberta = tarefa(alfa, status=StatusTarefa.PENDENTE); up.trocar_saida(db, aberta, "nao_entregue.pdf", b"%PDF n")
ja = tarefa(alfa, hub_envio="enviado"); ja.anexo_nome = up.salvar_arquivo(f"ev{ja.id}", "ja.pdf", b"%PDF j")
sumiu = tarefa(alfa); sumiu.anexo_nome = f"ev{sumiu.id}_sumiu.pdf"
s_cnpj = tarefa(sem); s_cnpj.anexo_nome = up.salvar_arquivo(f"ev{s_cnpj.id}", "x.pdf", b"%PDF x")
db.commit()

l = []
n = la.rodar(db, saida=l.append)
texto = "\n".join(l)
check("ensaio conta só as três que valem", n == 3 and "3 tarefa(s), 3 arquivo(s): 1 do cliente e 2 da equipe" in texto, texto)
check("ensaio diz quem fica de fora e por quê", "arquivo não está mais no volume" in texto and "sem CNPJ" in texto, texto)
check("ensaio não muda nada", all(t.hub_envio is None for t in (recibo, link, guia)))
check("filtro por empresa", la.rodar(db, ["beta"], saida=[].append) == 1)
check("filtro desde a competência", la.rodar(db, desde="01/2026", saida=[].append) == 2)

hub = Hub(); hub.recusar.add(beta.cnpj)
l = []
la.rodar(db, valendo=True, saida=l.append, cliente=hub)
rotas = {(tid, rota) for tid, _, rota in hub.chamadas}
check("recibo e guia pela rota da equipe, o do link pela rota do cliente",
      rotas == {(str(recibo.id), "equipe"), (str(link.id), "recebidos"), (str(guia.id), "equipe")}, str(rotas))
check("guia não entregue e tarefa já enviada não vão",
      not any(t in (str(aberta.id), str(ja.id)) for t, _, _ in hub.chamadas))
check("as aceitas ficam 'enviado'", recibo.hub_envio == "enviado" and link.hub_envio == "enviado")
check("a recusada fica na fila e aparece por empresa", guia.hub_envio == "erro" and any("Beta" in x for x in l), str(l))
check("rodar de novo não manda de novo", la.rodar(db, saida=[].append) == 0)

# Arquivo que sumiu do volume não segura a tarefa em 'erro'
t2 = tarefa(alfa); t2.anexo_nome = f"ev{t2.id}_sumiu.pdf"; hr.marcar(db, t2)
hr.enviar(db, t2, Hub())
check("arquivo fora do volume: 'parcial', sai da fila", t2.hub_envio == "parcial")
db.close()
print("\nPROVA OK" if ok else "\nFALHOU"); sys.exit(0 if ok else 1)
