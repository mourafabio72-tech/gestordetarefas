"""Ponte Tareffas para o Hub: os arquivos que o cliente mandou pelo link vão para os
"Recebidos do cliente" do Hub (2026-11-28, Trabalho 11 do Hub, Fase 54).

No "Terminei de enviar" a tarefa ganha hub_envio='pendente' e cada arquivo dela
vai ao Hub num POST próprio:

  POST {HUB_URL}/fechamento/api/integracao/recebidos
  Authorization: Bearer {RECEBIDOS_INTEGRACAO_TOKEN}   (o mesmo valor nos dois serviços)
  multipart: cnpj, competencia (MM/AAAA), obrigacao, tarefa_id, arquivo

A baixa da tarefa NUNCA depende disto: o envio roda depois da conclusão gravada,
e falha (Hub fora do ar, CNPJ que o Hub ainda não tem, token errado) vira
hub_envio='erro' para o agendador tentar de novo a cada 15 minutos, até
MAX_TENTATIVAS. O Hub não duplica arquivo que já tem (tarefa_id + sha256), então
reenviar a tarefa inteira é seguro.

Sem as duas variáveis a ponte fica parada: as tarefas ficam 'pendente' e saem
quando ela for configurada.
"""
from __future__ import annotations

import logging
import os
from datetime import datetime

import httpx

from ..models import Obrigacao, Tarefa
from ..seguranca import log_event
from . import upload as up

logger = logging.getLogger(__name__)

HUB_URL_PADRAO = "https://zoaria.com.br"
ROTA = "/fechamento/api/integracao/recebidos"
# 15 min entre tentativas: 300 dá uns 3 dias, o bastante para o Hub voltar do ar ou a
# equipe importar o cliente que ele ainda não tem (404 de CNPJ).
MAX_TENTATIVAS = 300
PRAZO_S = 60


def _cfg() -> tuple[str, str]:
    base = (os.getenv("HUB_URL", "").strip() or HUB_URL_PADRAO).rstrip("/")
    return base, os.getenv("RECEBIDOS_INTEGRACAO_TOKEN", "").strip()


def configurado() -> bool:
    return bool(_cfg()[1])


def marcar(db, tarefa: Tarefa) -> None:
    """Põe a tarefa na fila do Hub. Quem chama já gravou a conclusão."""
    tarefa.hub_envio = "pendente"
    tarefa.hub_tentativas = 0
    db.commit()


def enviar(db, tarefa: Tarefa, cliente=None) -> bool:
    """Manda todos os arquivos da tarefa. True se o Hub ficou com todos. Nunca levanta:
    falha vira hub_envio='erro' com uma tentativa a mais."""
    base, token = _cfg()
    if not token or tarefa.hub_envio not in ("pendente", "erro"):
        return False
    motivo, recusados, enviados = "", 0, 0
    try:
        empresa = tarefa.empresa
        cnpj = (empresa.cnpj or "") if empresa else ""
        obrig = db.query(Obrigacao).filter(Obrigacao.id == tarefa.obrigacao_id).first() if tarefa.obrigacao_id else None
        nome = (obrig.nome if obrig else None) or tarefa.titulo or "Tarefa"
        arquivos = up.arquivos_recebidos(tarefa)
        if not cnpj or not tarefa.competencia or not arquivos:
            motivo = "dados"        # não melhora tentando de novo: sai da fila (sem_dados)
        else:
            http = cliente or httpx.Client(timeout=PRAZO_S, follow_redirects=False)
            try:
                for a in arquivos:
                    conteudo = up.ler_arquivo_salvo(a["arquivo"])
                    r = http.post(base + ROTA, headers={"Authorization": f"Bearer {token}"},
                                  data={"cnpj": cnpj, "competencia": tarefa.competencia, "obrigacao": nome,
                                        "tarefa_id": str(tarefa.id)},
                                  files={"arquivo": (a["nome"], conteudo, "application/octet-stream")})
                    if r.status_code == 400:
                        # O Hub recusou ESTE arquivo (tipo, tamanho): tentar de novo não muda
                        # nada. Segue com os outros e a tarefa fica 'parcial'.
                        recusados += 1
                        continue
                    if r.status_code != 200:
                        motivo = f"http_{r.status_code}"
                        break
                    enviados += 1
            finally:
                if cliente is None:
                    http.close()
    except (httpx.HTTPError, OSError) as e:
        motivo = type(e).__name__
    except Exception as e:      # nada aqui pode derrubar quem chamou (a baixa já foi)
        motivo = type(e).__name__
    tarefa.hub_tentativas = (tarefa.hub_tentativas or 0) + 1
    if motivo == "dados":
        tarefa.hub_envio = "sem_dados"
        log_event("HUB_RECEBIDOS_SEM_DADOS", level="WARNING", tarefa_id=tarefa.id)
    elif motivo:
        tarefa.hub_envio = "erro"
        log_event("HUB_RECEBIDOS_FALHA", level="WARNING", tarefa_id=tarefa.id, motivo=motivo,
                  tentativas=tarefa.hub_tentativas)
    else:
        tarefa.hub_envio = "parcial" if recusados else "enviado"
        tarefa.hub_enviado_em = datetime.utcnow()
        log_event("HUB_RECEBIDOS_OK", tarefa_id=tarefa.id, arquivos=enviados, recusados=recusados)
    db.commit()
    return not motivo


def enviar_por_id(tarefa_id: int) -> None:
    """Para o BackgroundTasks da rota: sessão própria, depois da resposta ao cliente."""
    from ..database import SessionLocal
    db = SessionLocal()
    try:
        t = db.query(Tarefa).filter(Tarefa.id == tarefa_id).first()
        if t is not None:
            enviar(db, t)
    finally:
        db.close()


def reenviar_pendentes(db, cliente=None) -> dict:
    """Tenta de novo o que ficou pendente ou deu erro, até MAX_TENTATIVAS."""
    if not configurado():
        return {"enviadas": 0, "falhas": 0}
    cont = {"enviadas": 0, "falhas": 0}
    fila = (db.query(Tarefa).filter(Tarefa.hub_envio.in_(("pendente", "erro")))
            .filter((Tarefa.hub_tentativas == None) | (Tarefa.hub_tentativas < MAX_TENTATIVAS))  # noqa: E711
            .order_by(Tarefa.id).limit(200).all())
    for t in fila:
        cont["enviadas" if enviar(db, t, cliente) else "falhas"] += 1
    if fila:
        log_event("HUB_RECEBIDOS_REENVIO", **cont)
    return cont
