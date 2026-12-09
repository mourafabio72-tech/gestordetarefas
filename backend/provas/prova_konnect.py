"""Prova do envio de WhatsApp pelo Konnect (services/whatsapp.py, 2026-12-09).

Sem rede: o httpx do módulo recebe um transporte falso que grava o pedido e
devolve a resposta que o caso pede. Confere host validado (SSRF), chave só da
variável de ambiente, corpo e cabeçalho do contrato, palavra de erro virando
frase, tempo esgotado avisando que pode ter entrado na fila, e que nada segue
redirecionamento.

Rodar: venv/bin/python provas/prova_konnect.py
"""
import asyncio
import os
import sys

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, RAIZ)
os.environ.setdefault("DATABASE_URL", "sqlite:///:memory:")

import httpx  # noqa: E402
from app.services import whatsapp as wa  # noqa: E402

ok = True


def check(nome, cond, extra=""):
    global ok
    print(("  OK   " if cond else "  FALHA ") + nome + (f"  {extra}" if extra else ""))
    ok = ok and bool(cond)


PEDIDOS = []
RESPOSTA = {"fn": lambda req: httpx.Response(202, json={"ok": True, "id": 1, "situacao": "fila"})}
_Cliente = httpx.AsyncClient


def _transporte(req):
    PEDIDOS.append(req)
    return RESPOSTA["fn"](req)


class ClienteFalso(_Cliente):
    def __init__(self, *a, **kw):
        self.kw = kw
        super().__init__(*a, transport=httpx.MockTransport(_transporte), **kw)


wa.httpx.AsyncClient = ClienteFalso
CFG = {"whatsapp_ativo": "1"}


def enviar(numero="(21) 98888-0003", texto="oi", cfg=CFG, **kw):
    return asyncio.run(wa.send_whatsapp_message(numero, texto, cfg, **kw))


print("\n=== 1. host do Konnect: só https e só em zoaria.com.br ===")
for valor, esperado in [
    ("", wa.URL_PADRAO),
    ("https://app-konnect.zoaria.com.br/", "https://app-konnect.zoaria.com.br"),
    ("https://outro.zoaria.com.br", "https://outro.zoaria.com.br"),
    ("http://app-konnect.zoaria.com.br", wa.URL_PADRAO),
    ("https://zoaria.com.br.mal.com", wa.URL_PADRAO),
    ("https://malzoaria.com.br", wa.URL_PADRAO),
    ("https://user:x@app-konnect.zoaria.com.br", wa.URL_PADRAO),
    ("https://app-konnect.zoaria.com.br:8443", wa.URL_PADRAO),
    ("https://app-konnect.zoaria.com.br/api", wa.URL_PADRAO),
    ("https://169.254.169.254", wa.URL_PADRAO),
]:
    os.environ["KONNECT_URL"] = valor
    check(f"KONNECT_URL={valor!r}", wa.base_url() == esperado, wa.base_url())
os.environ.pop("KONNECT_URL", None)

print("\n=== 2. sem chave ou desligado: não chama a rede ===")
os.environ.pop("KONNECT_API_KEY", None)
PEDIDOS.clear()
r = enviar()
check("sem KONNECT_API_KEY: pulado", r["success"] is False and r.get("skipped") is True, str(r))
check("a frase diz qual variável falta", "KONNECT_API_KEY" in r["error"])
os.environ["KONNECT_API_KEY"] = "knk_teste_123"
r = enviar(cfg={"whatsapp_ativo": "0"})
check("canal desligado na tela: pulado", r.get("skipped") is True)
check("nenhum pedido saiu", PEDIDOS == [])
r = enviar(numero="4523")
check("número de lixo não sai", r["success"] is False and PEDIDOS == [], str(r))

print("\n=== 3. o pedido segue o contrato ===")
r = enviar(referencia="tareffas:envio:42")
check("202 é sucesso (na fila)", r["success"] is True and r.get("fila") is True, str(r))
req = PEDIDOS[-1]
check("POST em /api/v1/mensagens do host padrão",
      req.method == "POST" and str(req.url) == "https://app-konnect.zoaria.com.br/api/v1/mensagens", str(req.url))
check("Bearer com a chave da variável", req.headers.get("authorization") == "Bearer knk_teste_123")
import json  # noqa: E402
corpo = json.loads(req.content)
check("número normalizado com 55", corpo.get("numero") == "5521988880003", str(corpo))
check("texto e referência no corpo", corpo.get("texto") == "oi" and corpo.get("referencia") == "tareffas:envio:42")
enviar(referencia="tem espaço e acento é")
check("referência fora do formato não vai", "referencia" not in json.loads(PEDIDOS[-1].content))
RESPOSTA["fn"] = lambda req: httpx.Response(200, json={"ok": True, "id": 1})
check("200 (referência repetida) também é sucesso", enviar()["success"] is True)
r = enviar(user_id=7)
check("user_id do tempo do ZapContábil é aceito e ignorado",
      r["success"] is True and "userId" not in json.loads(PEDIDOS[-1].content))

print("\n=== 4. erro do Konnect vira frase, sem a resposta crua ===")
for palavra in ("numero_invalido", "chave_invalida", "limite_por_minuto", "limite_por_dia", "fila_cheia"):
    RESPOSTA["fn"] = lambda req, p=palavra: httpx.Response(429, json={"ok": False, "erro": p})
    r = enviar()
    check(f"{palavra} vira frase", r["success"] is False and r["error"] == wa.ERROS[palavra], str(r))
RESPOSTA["fn"] = lambda req: httpx.Response(500, text="<html>pane segredo</html>")
r = enviar()
check("resposta estranha vira frase com o HTTP", r["error"].endswith("(HTTP 500).") and "segredo" not in str(r), str(r))
RESPOSTA["fn"] = lambda req: httpx.Response(302, headers={"location": "https://mal.com/x"})
n = len(PEDIDOS)
r = enviar()
check("redirecionamento não é seguido", r["success"] is False and len(PEDIDOS) == n + 1, str(r))

print("\n=== 5. tempo esgotado e queda de rede ===")


def estoura(req):
    raise httpx.ReadTimeout("lento", request=req)


RESPOSTA["fn"] = estoura
r = enviar()
check("tempo esgotado avisa que pode ter entrado na fila", r["error"] == wa.MSG_SEM_RESPOSTA, str(r))


def cai(req):
    raise httpx.ConnectError("caiu", request=req)


RESPOSTA["fn"] = cai
r = enviar()
check("queda de conexão vira frase", r["error"] == wa.MSG_FALHA_CONEXAO, str(r))
check("a chave nunca aparece no resultado", all("knk_teste_123" not in str(enviar()) for _ in range(1)))

print("\n" + ("TUDO VERDE" if ok else "VERMELHO") + "\n")
sys.exit(0 if ok else 1)
