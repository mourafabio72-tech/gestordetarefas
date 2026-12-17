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

DOCUMENTO DA EQUIPE (2026-12-16): o recibo baixado pelo e-validador e a guia que chegou
ao cliente também vão, pela rota .../recebidos/equipe. O Hub copia para a mesma pasta do
SharePoint e não mostra ao cliente no portal. A guia só vai depois de ENTREGUE: antes
disso ainda pode ser trocada. `estado_no_sharepoint` pergunta ao Hub o que já foi copiado.

Sem as duas variáveis a ponte fica parada: as tarefas ficam 'pendente' e saem
quando ela for configurada.
"""
from __future__ import annotations

import logging
import os
from datetime import datetime

import httpx

from sqlalchemy import func

from ..models import Obrigacao, StatusTarefa, Tarefa
from ..seguranca import log_event
from . import upload as up

logger = logging.getLogger(__name__)

HUB_URL_PADRAO = "https://zoaria.com.br"
ROTA = "/fechamento/api/integracao/recebidos"
ROTA_EQUIPE = ROTA + "/equipe"      # rota própria: Hub antigo responde 404 e nada vaza no portal
ROTA_ESTADO = ROTA + "/estado"
LOTE_ESTADO = 500                   # o teto do Hub (MAX_ESTADO)
# 15 min entre tentativas: 300 dá uns 3 dias, o bastante para o Hub voltar do ar ou a
# equipe importar o cliente que ele ainda não tem (404 de CNPJ).
MAX_TENTATIVAS = 300
PRAZO_S = 60
PRAZO_ESTADO_S = 8                  # a tela está esperando


def _cfg() -> tuple[str, str]:
    base = (os.getenv("HUB_URL", "").strip() or HUB_URL_PADRAO).rstrip("/")
    return base, os.getenv("RECEBIDOS_INTEGRACAO_TOKEN", "").strip()


def configurado() -> bool:
    return bool(_cfg()[1])


def por_na_fila(tarefa: Tarefa) -> None:
    """Marca sem gravar: entra no mesmo commit da baixa. O job de 15 min leva."""
    tarefa.hub_envio = "pendente"
    tarefa.hub_tentativas = 0


def marcar(db, tarefa: Tarefa) -> None:
    """Põe a tarefa na fila do Hub. Quem chama já gravou a conclusão."""
    por_na_fila(tarefa)
    db.commit()


def arquivos_para_o_hub(tarefa: Tarefa) -> list:
    """Tudo o que a tarefa manda, cada um com a rota de quem o pôs ali."""
    do_evalidador = (tarefa.anexo_nome or "").startswith(f"ev{tarefa.id}_")
    lista = [{"nome": a["nome"], "arquivo": a["arquivo"],
              "rota": ROTA_EQUIPE if a["id"] == 0 and do_evalidador else ROTA}
             for a in up.arquivos_recebidos(tarefa)]
    if tarefa.saida_nome and tarefa.status == StatusTarefa.CONCLUIDA:
        lista += [{"nome": up.nome_de_exibicao(n), "arquivo": n, "rota": ROTA_EQUIPE}
                  for n in [tarefa.saida_nome, *(c.arquivo for c in tarefa.complementares)]]
    return lista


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
        arquivos = arquivos_para_o_hub(tarefa)
        if not cnpj or not tarefa.competencia or not arquivos:
            motivo = "dados"        # não melhora tentando de novo: sai da fila (sem_dados)
        else:
            http = cliente or httpx.Client(timeout=PRAZO_S, follow_redirects=False)
            try:
                for a in arquivos:
                    try:
                        conteudo = up.ler_arquivo_salvo(a["arquivo"])
                    except FileNotFoundError:
                        # Sumiu do volume: tentar de novo não o traz de volta. Conta como
                        # recusado e a tarefa fica 'parcial', em vez de 3 dias de 'erro'.
                        recusados += 1
                        continue
                    r = http.post(base + a["rota"], headers={"Authorization": f"Bearer {token}"},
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
            # Quem tentou menos vai primeiro: 200 tarefas de cliente que o Hub não tem
            # não podem segurar a fila das outras.
            .order_by(func.coalesce(Tarefa.hub_tentativas, 0), Tarefa.id).limit(200).all())
    for t in fila:
        cont["enviadas" if enviar(db, t, cliente) else "falhas"] += 1
    if fila:
        log_event("HUB_RECEBIDOS_REENVIO", **cont)
    return cont


def estado_no_sharepoint(tarefas: list, cliente=None) -> dict:
    """{tarefa_id: {"situacao", "pasta"}} para o selo da tela Documentos.

      sim      todos os arquivos que foram ao Hub já estão no SharePoint
      caminho  na fila, ou no Hub esperando a cópia
      parte    o Hub recusou algum arquivo (tipo ou tamanho)
      falhou   tentativas esgotadas: ninguém tenta mais
      nao      só no Tareffas
      excluido foi ao Hub e alguém o excluiu lá
      sem_resposta  o Hub não respondeu: não se afirma nada
    """
    saida, perguntar = {}, []
    for t in tarefas:
        if t.hub_envio in ("enviado", "parcial"):
            perguntar.append(t)
        elif t.hub_envio in ("pendente", "erro"):
            saida[t.id] = {"situacao": "falhou" if (t.hub_tentativas or 0) >= MAX_TENTATIVAS else "caminho", "pasta": ""}
        else:
            saida[t.id] = {"situacao": "nao", "pasta": ""}
    if not perguntar:
        return saida
    base, token = _cfg()
    achadas, respondeu = {}, False
    if token:
        http = cliente or httpx.Client(timeout=PRAZO_ESTADO_S, follow_redirects=False)
        try:
            for i in range(0, len(perguntar), LOTE_ESTADO):
                r = http.post(base + ROTA_ESTADO, headers={"Authorization": f"Bearer {token}"},
                              json={"tarefas": [str(t.id) for t in perguntar[i:i + LOTE_ESTADO]]})
                r.raise_for_status()
                achadas.update(r.json()["tarefas"])
            respondeu = True
        except Exception as e:      # o selo é informação a mais: nunca derruba a tela
            log_event("HUB_RECEBIDOS_ESTADO_FALHA", level="WARNING", motivo=type(e).__name__)
        finally:
            if cliente is None:
                http.close()
    for t in perguntar:
        e = achadas.get(str(t.id))
        if not respondeu:
            situacao = "sem_resposta"
        elif not e:
            situacao = "excluido"
        elif e["copiados"] < e["total"]:
            situacao = "caminho"
        else:
            situacao = "parte" if t.hub_envio == "parcial" else "sim"
        pasta = str((e or {}).get("pasta") or "")
        saida[t.id] = {"situacao": situacao, "pasta": pasta if pasta.startswith("https://") else ""}
    return saida
