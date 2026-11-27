"""
prova_varios_arquivos.py: o cliente manda VÁRIOS arquivos pelo link de envio.

Pedido do Fábio em 2026-11-27. Até aqui o link `/enviar/<token>` aceitava um
arquivo só: o primeiro envio concluía a tarefa e fechava a página, e a tarefa
que pedia três extratos ficava com um.

Agora:
  - cada envio guarda o arquivo e NÃO conclui; o primeiro vira o comprovante
    principal (`anexo_nome`), os outros vão para `tarefa_recebidos`;
  - o cliente pode tirar um arquivo que mandou errado, enquanto não terminou;
  - "Terminei de enviar" conclui, e depois disso a página não aceita mais nada;
  - a equipe lista e baixa todos pela tarefa;
  - apagar o comprovante ou a tarefa leva todos os arquivos do volume.

    python provas/prova_varios_arquivos.py
"""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
_tmp = tempfile.mkdtemp(prefix="prova-varios-")
os.environ["DATABASE_URL"] = f"sqlite:///{_tmp}/prova.db"
os.environ["UPLOAD_DIR"] = f"{_tmp}/uploads"
os.environ.setdefault("SECRET_KEY", "chave-de-prova")

from fastapi.testclient import TestClient                                # noqa: E402
from app.database import Base, engine, SessionLocal                      # noqa: E402
from app.models import Usuario, Empresa, Tarefa, Obrigacao, StatusTarefa  # noqa: E402
from app.auth import get_password_hash, create_access_token              # noqa: E402
from app.services import upload as up                                    # noqa: E402
from app.main import app                                                 # noqa: E402

Base.metadata.create_all(bind=engine)
client = TestClient(app, raise_server_exceptions=False)
TOTAL = 15
falhou = []


def checa(n, descricao, condicao):
    if condicao:
        print(f"  ok  {n:>3}. {descricao}")
    else:
        print(f"FALHA  {n:>3}. {descricao}")
        falhou.append(n)


cab = {"Authorization": "Bearer " + create_access_token(data={"sub": "admin@x.com"})}
db = SessionLocal()
db.add(Usuario(nome="Admin", email="admin@x.com", grupo="admin", ativo=True,
               senha_hash=get_password_hash("x")))
emp = Empresa(razao_social="Cliente Fictício", cnpj="11.222.333/0001-81")
o = Obrigacao(nome="extratos", sentido="receber")
db.add_all([emp, o])
db.commit()


def nova():
    t = Tarefa(titulo="extratos", empresa_id=emp.id, obrigacao_id=o.id,
               competencia="10/2026", status=StatusTarefa.PENDENTE)
    db.add(t)
    db.commit()
    return t.id, up.get_or_create_token(db, t)


def tarefa(tid):
    s = SessionLocal()
    t = s.get(Tarefa, tid)
    dados = {"status": t.status, "anexo": t.anexo_nome, "entrega": t.data_entrega,
             "recebidos": [r.arquivo for r in t.recebidos]}
    s.close()
    return dados


def enviar(tok, nome, corpo=b"%PDF-1.4 extrato"):
    return client.post(f"/api/publico/tarefa/{tok}",
                       files={"arquivo": (nome, corpo, "application/pdf")})


def contexto(tok):
    return client.get(f"/api/publico/tarefa/{tok}").json()


def no_volume():
    return sorted(os.listdir(up.UPLOAD_DIR)) if os.path.isdir(up.UPLOAD_DIR) else []


T1, tok1 = nova()

# 1. O primeiro envio guarda e NÃO conclui.
r = enviar(tok1, "itau.pdf")
d = tarefa(T1)
checa(1, f"1º arquivo guardado, tarefa segue aberta: {r.status_code}, {d['status']}",
      r.status_code == 200 and d["status"] == StatusTarefa.PENDENTE and d["anexo"])

# 2. Mais dois arquivos: a página lista os três, na ordem.
enviar(tok1, "bradesco.pdf")
enviar(tok1, "caixa.pdf")
c = contexto(tok1)
nomes = [a["nome"] for a in c.get("arquivos", [])]
checa(2, f"contexto lista os três: {nomes}", nomes == ["itau.pdf", "bradesco.pdf", "caixa.pdf"]
      and c.get("ja_enviado") is False)

# 3. Tirar um arquivo antes de terminar: some da lista e do volume.
alvo = next(a for a in c["arquivos"] if a["nome"] == "bradesco.pdf")
antes = len(no_volume())
r = client.delete(f"/api/publico/tarefa/{tok1}/arquivo/{alvo['id']}")
nomes = [a["nome"] for a in contexto(tok1)["arquivos"]]
checa(3, f"tirou o bradesco: {r.status_code}, {nomes}, volume {antes} -> {len(no_volume())}",
      r.status_code == 200 and nomes == ["itau.pdf", "caixa.pdf"] and len(no_volume()) == antes - 1)

# 4. Um token não apaga arquivo de outra tarefa.
T2, tok2 = nova()
enviar(tok2, "outro.pdf")
id_t1 = contexto(tok1)["arquivos"][1]["id"]
r = client.delete(f"/api/publico/tarefa/{tok2}/arquivo/{id_t1}")
checa(4, f"token da T2 não apaga arquivo da T1: {r.status_code}",
      r.status_code == 404 and len(contexto(tok1)["arquivos"]) == 2)

# 5. Terminar sem arquivo nenhum é recusado.
T3, tok3 = nova()
r = client.post(f"/api/publico/tarefa/{tok3}/concluir")
checa(5, f"terminar sem arquivo: {r.status_code}", r.status_code == 422
      and tarefa(T3)["status"] == StatusTarefa.PENDENTE)

# 6. Terminei de enviar: conclui.
r = client.post(f"/api/publico/tarefa/{tok1}/concluir")
d = tarefa(T1)
checa(6, f"terminei de enviar conclui: {r.status_code}, {d['status']}",
      r.status_code == 200 and d["status"] == StatusTarefa.CONCLUIDA and d["entrega"]
      and contexto(tok1)["ja_enviado"] is True)

# 7. Depois de terminar, a página não aceita mais nada.
r1 = enviar(tok1, "tarde.pdf")
r2 = client.delete(f"/api/publico/tarefa/{tok1}/arquivo/{id_t1}")
checa(7, f"depois de terminar: envio {r1.status_code}, remoção {r2.status_code}",
      r1.status_code == 409 and r2.status_code == 409 and len(tarefa(T1)["recebidos"]) == 1)

# 8. Tirar o PRINCIPAL promove o próximo, e o comprovante não fica vazio.
T4, tok4 = nova()
enviar(tok4, "primeiro.pdf")
enviar(tok4, "segundo.pdf")
principal = contexto(tok4)["arquivos"][0]["id"]
client.delete(f"/api/publico/tarefa/{tok4}/arquivo/{principal}")
d = tarefa(T4)
checa(8, f"tirar o principal promove o segundo: {d['anexo']}, extras {d['recebidos']}",
      (d["anexo"] or "").endswith("segundo.pdf") and d["recebidos"] == [])

# 9. Limite de 20 arquivos por tarefa.
T5, tok5 = nova()
codigos = [enviar(tok5, f"a{i:02d}.pdf").status_code for i in range(21)]
checa(9, f"20 entram, o 21º não: {codigos[19]}, {codigos[20]}",
      all(c == 200 for c in codigos[:20]) and codigos[20] == 422)

# 10. A equipe lista os arquivos da tarefa.
r = client.get(f"/api/tarefas/{T1}/recebidos", headers=cab)
lista = r.json() if r.status_code == 200 else []
checa(10, f"equipe lista: {r.status_code}, {[a['nome'] for a in lista]}",
      [a["nome"] for a in lista] == ["itau.pdf", "caixa.pdf"])

# 11. A equipe baixa um arquivo extra pelo id.
extra = lista[1]["id"] if len(lista) > 1 else 0
r = client.get(f"/api/tarefas/{T1}/recebidos/{extra}", headers=cab)
checa(11, f"equipe baixa o extra: {r.status_code}, {len(r.content)} bytes",
      r.status_code == 200 and r.content == b"%PDF-1.4 extrato")

# 12. Sem login não lista nem baixa.
r1 = client.get(f"/api/tarefas/{T1}/recebidos")
r2 = client.get(f"/api/tarefas/{T1}/recebidos/{extra}")
checa(12, f"sem login: {r1.status_code}, {r2.status_code}", r1.status_code == 401 and r2.status_code == 401)

# 13. Apagar o comprovante (tipo recebido) leva todos os arquivos do volume.
antes = len(no_volume())
r = client.delete(f"/api/tarefas/{T1}/documento", params={"tipo": "recebido"}, headers=cab)
d = tarefa(T1)
checa(13, f"apagar o comprovante leva os dois: {r.status_code}, volume {antes} -> {len(no_volume())}",
      r.status_code == 200 and d["anexo"] is None and d["recebidos"] == []
      and len(no_volume()) == antes - 2 and d["status"] == StatusTarefa.PENDENTE)

# 14. Excluir a tarefa de vez leva todos os arquivos dela.
antes = len(no_volume())
client.delete(f"/api/tarefas/{T5}", headers=cab)          # 1ª vez cancela
r = client.delete(f"/api/tarefas/{T5}", headers=cab)      # 2ª exclui
checa(14, f"excluir a tarefa leva os 20: {r.status_code}, volume {antes} -> {len(no_volume())}",
      r.status_code == 200 and len(no_volume()) == antes - 20)

# 15. Excluir a competência inteira também.
antes = len(no_volume())
r = client.post("/api/tarefas/excluir-competencia", json={"competencia": "10/2026"}, headers=cab)
checa(15, f"excluir a competência esvazia o volume: {r.status_code}, {antes} -> {len(no_volume())}",
      r.status_code == 200 and len(no_volume()) == 0)

db.close()
print()
if falhou:
    print(f"PROVA FALHOU nos itens: {falhou}")
    sys.exit(1)
print(f"PROVA OK: {TOTAL} checagens verdes")
