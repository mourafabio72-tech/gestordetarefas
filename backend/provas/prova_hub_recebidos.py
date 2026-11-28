"""
prova_hub_recebidos.py: os arquivos do "Terminei de enviar" vão para o Hub.

Trabalho 11 do Hub (Recebidos do cliente), Fase 54, 2026-11-28. Hub simulado, sem rede.

  1. sem a variável RECEBIDOS_INTEGRACAO_TOKEN: a baixa sai e a tarefa fica na fila
     ('pendente'), sem nenhuma chamada ao Hub;
  2. com a variável: o "Terminei de enviar" manda cada arquivo, com cnpj, competência,
     nome da obrigação e id da tarefa, e Bearer; tarefa fica 'enviado';
  3. Hub fora do ar: a baixa continua feita; a tarefa fica 'erro' com uma tentativa;
  4. o agendador tenta de novo e, com o Hub de volta, fica 'enviado'; tarefa já
     enviada não sai de novo;
  5. token errado (401) e CNPJ que o Hub não tem (404): 'erro', nova tentativa depois;
  6. teto de tentativas;
  7. tarefa concluída pela equipe (não pelo link) não vai ao Hub;
  8. log sem token nem CNPJ.

    python provas/prova_hub_recebidos.py
"""
from __future__ import annotations

import io
import json
import os
import sys
import tempfile
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
_tmp = tempfile.mkdtemp(prefix="prova-hub-")
os.environ["DATABASE_URL"] = f"sqlite:///{_tmp}/prova.db"
os.environ["UPLOAD_DIR"] = f"{_tmp}/uploads"
os.environ.setdefault("SECRET_KEY", "chave-de-prova")
os.environ.pop("RECEBIDOS_INTEGRACAO_TOKEN", None)
os.environ["HUB_URL"] = "https://hub.exemplo.test"

import httpx                                                             # noqa: E402
from fastapi.testclient import TestClient                                # noqa: E402
from app.database import Base, engine, SessionLocal                      # noqa: E402
from app.models import Empresa, Tarefa, Obrigacao, StatusTarefa           # noqa: E402
from app.services import upload as up                                    # noqa: E402
from app.services import hub_recebidos as hr                             # noqa: E402
from app.main import app                                                 # noqa: E402

Base.metadata.create_all(bind=engine)
client = TestClient(app, raise_server_exceptions=False)
falhou = []


def checa(n, descricao, condicao, extra=""):
    print(("  ok  " if condicao else "FALHA ") + f"{n:>4}. {descricao}" + (f"  ({extra})" if extra and not condicao else ""))
    if not condicao:
        falhou.append(n)


linhas_log = []


class Tee:
    """O log_event do Tareffas escreve no stdout (o EasyPanel captura dali): a prova lê o mesmo."""
    def __init__(self, real):
        self.real = real

    def write(self, s):
        linhas_log.append(s)
        return self.real.write(s)

    def flush(self):
        self.real.flush()


sys.stdout = Tee(sys.stdout)


class HubFalso:
    """Faz as vezes do httpx.Client: guarda cada POST e responde o status pedido."""
    def __init__(self):
        self.chamadas, self.status, self.cair = [], 200, False

    def post(self, url, headers=None, data=None, files=None):
        if self.cair:
            raise httpx.ConnectError("hub fora do ar")
        nome, conteudo, _ = files["arquivo"]
        self.chamadas.append({"url": url, "auth": headers.get("Authorization"), "dados": dict(data),
                              "nome": nome, "bytes": len(conteudo)})
        return httpx.Response(self.status, json={"ok": self.status == 200})

    def close(self):
        pass


hub = HubFalso()
hr.httpx.Client = lambda **kw: hub      # o módulo cria o cliente pelo atributo; aqui ele recebe o falso

db = SessionLocal()
emp = Empresa(razao_social="Cliente Fictício", cnpj="11.222.333/0001-81")
o = Obrigacao(nome="Extratos bancários", sentido="receber")
db.add_all([emp, o])
db.commit()


def nova():
    t = Tarefa(titulo="extratos", empresa_id=emp.id, obrigacao_id=o.id, competencia="10/2026",
               status=StatusTarefa.PENDENTE)
    db.add(t)
    db.commit()
    return t.id, up.get_or_create_token(db, t)


def mandar_e_terminar(tok, n=2):
    for i in range(n):
        client.post(f"/api/publico/tarefa/{tok}", files={"arquivo": (f"extrato{i}.pdf", b"%PDF-1.4 " + bytes([65 + i]) * 50,
                                                                     "application/pdf")})
    return client.post(f"/api/publico/tarefa/{tok}/concluir")


def estado(tid):
    s = SessionLocal()
    t = s.get(Tarefa, tid)
    r = {"status": t.status, "hub": t.hub_envio, "tent": t.hub_tentativas, "em": t.hub_enviado_em}
    s.close()
    return r


# 1. Sem a variável: baixa sai, tarefa na fila, nenhuma chamada
T1, tok1 = nova()
r = mandar_e_terminar(tok1)
e = estado(T1)
checa(1, "sem a variável: Terminei de enviar conclui", r.status_code == 200 and e["status"] == StatusTarefa.CONCLUIDA)
checa(2, "e a tarefa fica na fila do Hub ('pendente'), sem chamada", e["hub"] == "pendente" and not hub.chamadas, str(e))

# 2. Com a variável: manda cada arquivo
os.environ["RECEBIDOS_INTEGRACAO_TOKEN"] = "segredo-de-prova-123"
T2, tok2 = nova()
r = mandar_e_terminar(tok2, n=3)
e = estado(T2)
chamadas_t2 = [c for c in hub.chamadas if c["dados"]["tarefa_id"] == str(T2)]
checa(3, "com a variável: três POST, um por arquivo", len(chamadas_t2) == 3, str(len(chamadas_t2)))
c0 = chamadas_t2[0] if chamadas_t2 else {"dados": {}, "url": "", "auth": ""}
checa(4, "rota, Bearer e campos certos", c0["url"] == "https://hub.exemplo.test/fechamento/api/integracao/recebidos"
      and c0["auth"] == "Bearer segredo-de-prova-123"
      and c0["dados"] == {"cnpj": "11.222.333/0001-81", "competencia": "10/2026", "obrigacao": "Extratos bancários",
                          "tarefa_id": str(T2)}, json.dumps(c0, default=str))
checa(5, "tarefa 'enviado', com data e uma tentativa", e["hub"] == "enviado" and e["em"] and e["tent"] == 1, str(e))

# 3. Hub fora do ar: a baixa não depende dele
hub.cair = True
T3, tok3 = nova()
r = mandar_e_terminar(tok3)
e = estado(T3)
checa(6, "Hub fora do ar: o cliente recebe ok e a baixa está feita", r.status_code == 200
      and e["status"] == StatusTarefa.CONCLUIDA)
checa(7, "e a tarefa fica 'erro' com uma tentativa", e["hub"] == "erro" and e["tent"] == 1, str(e))

# 4. Reenvio
hub.cair = False
antes = len(hub.chamadas)
s = SessionLocal()
cont = hr.reenviar_pendentes(s)
s.close()
checa(8, "agendador: a pendente (T1) e a de erro (T3) vão, as duas", cont == {"enviadas": 2, "falhas": 0}, str(cont))
checa(9, "T2, já enviada, não sai de novo", not [c for c in hub.chamadas[antes:] if c["dados"]["tarefa_id"] == str(T2)])
checa(10, "T1 e T3 ficam 'enviado'", estado(T1)["hub"] == "enviado" and estado(T3)["hub"] == "enviado")

# 5. Token errado e CNPJ desconhecido no Hub
for status, n in ((401, 11), (404, 12)):
    hub.status = status
    Tn, tokn = nova()
    mandar_e_terminar(tokn, n=1)
    checa(n, f"Hub responde {status}: tarefa 'erro', baixa feita", estado(Tn)["hub"] == "erro"
          and estado(Tn)["status"] == StatusTarefa.CONCLUIDA)
hub.status = 200

# 5b. Arquivo recusado pelo Hub no meio da lista: os outros vão, tarefa 'parcial'
class HubRecusaUm(HubFalso):
    def post(self, url, headers=None, data=None, files=None):
        if files["arquivo"][0] == "extrato1.pdf":
            return httpx.Response(400, json={"ok": False})
        return super().post(url, headers=headers, data=data, files=files)


hub_antigo = hub
hub = HubRecusaUm()
hr.httpx.Client = lambda **kw: hub
Tp, tokp = nova()
mandar_e_terminar(tokp, n=3)
nomes = [c["nome"] for c in hub.chamadas if c["dados"]["tarefa_id"] == str(Tp)]
checa(17, "Hub recusa o 2º arquivo: o 1º e o 3º vão mesmo assim", nomes == ["extrato0.pdf", "extrato2.pdf"], str(nomes))
checa(18, "tarefa 'parcial', fora da fila de reenvio", estado(Tp)["hub"] == "parcial")
hub = hub_antigo
hr.httpx.Client = lambda **kw: hub

# 5c. Sem CNPJ: não adianta tentar de novo
s = SessionLocal()
sem = Empresa(razao_social="Sem Documento")
s.add(sem)
s.commit()
ts = Tarefa(titulo="x", empresa_id=sem.id, obrigacao_id=o.id, competencia="10/2026", status=StatusTarefa.PENDENTE)
s.add(ts)
s.commit()
tok_s = up.get_or_create_token(s, ts)
sid = ts.id
s.close()
mandar_e_terminar(tok_s, n=1)
checa(19, "empresa sem CNPJ: 'sem_dados', sai da fila", estado(sid)["hub"] == "sem_dados")

# 5d. O job roda fora do event loop da API (função comum, não async)
import inspect  # noqa: E402
from app.services import scheduler as sch  # noqa: E402
checa(20, "job de reenvio é função comum (o AsyncIOScheduler a roda numa thread)",
      not inspect.iscoroutinefunction(sch.scheduled_hub_recebidos))

# 6. Teto de tentativas
s = SessionLocal()
for t in s.query(Tarefa).filter(Tarefa.hub_envio == "erro").all():
    t.hub_tentativas = hr.MAX_TENTATIVAS
s.commit()
antes = len(hub.chamadas)
cont = hr.reenviar_pendentes(s)
s.close()
checa(13, "no teto de tentativas não tenta mais", cont == {"enviadas": 0, "falhas": 0} and len(hub.chamadas) == antes)

# 7. Concluída pela equipe não vai
s = SessionLocal()
t = Tarefa(titulo="extratos", empresa_id=emp.id, obrigacao_id=o.id, competencia="10/2026", status=StatusTarefa.CONCLUIDA)
s.add(t)
s.commit()
checa(14, "tarefa concluída pela equipe fica fora da fila", t.hub_envio is None)
s.close()

# 8. Log
tudo = "\n".join(linhas_log)
checa(15, "log com os eventos da ponte", "HUB_RECEBIDOS_OK" in tudo and "HUB_RECEBIDOS_FALHA" in tudo)
checa(16, "log sem token nem CNPJ", "segredo-de-prova-123" not in tudo and "11.222.333" not in tudo
      and "11222333000181" not in tudo)

db.close()
print()
print("PROVA OK" if not falhou else f"FALHAS: {falhou}")
sys.exit(1 if falhou else 0)
