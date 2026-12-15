"""Integração com o Hub Zoaria: cobrança dos Recebidos do cliente (2026-11-28,
Trabalho 11 do Hub, Fase 55).

O Hub cobra do cliente os documentos do mês que ele ainda não mandou. O e-mail
sai pelo Hub; o WhatsApp sai daqui, pelo canal do Tareffas (decisão do Fábio), e o
número do cliente nunca sai do Tareffas.

  GET  /api/integracao/hub/contato?cnpj=...     -> {"emails": [...], "whatsapp": n}
  POST /api/integracao/hub/whatsapp  {"cnpj", "texto"} -> {"ok", "enviados", "falhas"}
  POST /api/integracao/hub/empresa   {"razao_social", "cnpj", ...} -> {"ok", "id", "criada", ...}

Empresa (2026-12-15, Fase 68 do Hub): o cliente novo do onboarding nasce aqui. Casa pelos
dígitos do CNPJ, inativa e bloqueada também: repetir o pedido devolve a que já existe, sem
mudar nada nela. A nova gera as tarefas do mês, como na tela, a partir do início do contrato.
`escopo` (opcional, lista de SERVICOS): desmarca na empresa nova só o setor de serviço NÃO
contratado. Setor que não é serviço, como o Cliente, que cobra documento, fica marcado.

QUEM ENTRA: `Authorization: Bearer <RECEBIDOS_INTEGRACAO_TOKEN>`, o mesmo token da
ponte dos arquivos (Fase 54), comparado em tempo constante. Sem a variável, ou com
menos de 32 caracteres, as rotas respondem 404 (porta fechada). Empresa inativa,
bloqueada ou desconhecida: 404, sem dizer qual dos três.

O texto do WhatsApp vem do Hub e tem teto de tamanho; o destino é sempre o da
ficha da empresa (e os usuários-cliente dela), nunca um número vindo do pedido.
"""
import hmac
import os
import re
import threading
import unicodedata
from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import ValidationError
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import Empresa, Setor
from ..schemas import EmpresaCreate
from ..seguranca import log_event
from ..services import config as cfgmod
from ..services import whatsapp as wa
from ..services.validacao import cnpj_valido
from .empresas import gravar_empresa_nova

router = APIRouter(prefix="/integracao/hub", tags=["integracao"])

MIN_TOKEN = 32
MAX_TEXTO = 1500
MAX_CORPO = 16 * 1024
# Teto de cobranças por empresa por dia: a régua do Hub manda uma por dia; com o token
# vazado, quem o tiver não vira disparo em massa com a marca da BPS4.
# escada: contador na memória, zera se o Tareffas reiniciar; virar tabela se precisar valer entre reinícios.
MAX_POR_DIA = 3
_trava = threading.Lock()
_contagem: dict = {}


def _dentro_do_teto(empresa_id: int) -> bool:
    hoje = date.today().isoformat()
    with _trava:
        for chave in [k for k in _contagem if k[1] != hoje]:
            del _contagem[chave]
        n = _contagem.get((empresa_id, hoje), 0)
        if n >= MAX_POR_DIA:
            return False
        _contagem[(empresa_id, hoje)] = n + 1
        return True


def _confere_token(request: Request) -> None:
    esperado = os.getenv("RECEBIDOS_INTEGRACAO_TOKEN", "").strip()
    if len(esperado) < MIN_TOKEN:
        raise HTTPException(status_code=404, detail="Not Found")
    cab = request.headers.get("Authorization", "")
    enviado = cab[7:].strip() if cab.startswith("Bearer ") else ""
    if not (enviado and hmac.compare_digest(enviado.encode(), esperado.encode())):
        log_event("INTEGRACAO_HUB_NEGADA", level="WARNING")
        raise HTTPException(status_code=401, detail="Token de integração inválido.")


def _pelo_documento(db: Session, digitos: str):
    """A empresa com estes dígitos, em qualquer situação, ou None: há cadastro com e sem máscara."""
    for e in db.query(Empresa).filter(Empresa.cnpj.isnot(None)).all():
        if re.sub(r"\D", "", e.cnpj) == digitos:
            return e
    return None


def _empresa(db: Session, cnpj: str) -> Empresa:
    alvo = re.sub(r"\D", "", cnpj or "")
    e = _pelo_documento(db, alvo) if len(alvo) in (11, 14) else None
    if e is None or e.ativo is False or e.bloqueado:
        raise HTTPException(status_code=404, detail="Empresa não encontrada.")
    return e


async def _corpo(request: Request) -> dict:
    """Token antes de ler o corpo; corpo com teto, e só objeto JSON."""
    _confere_token(request)
    try:
        tamanho = int(request.headers.get("content-length") or 0)
    except ValueError:
        tamanho = MAX_CORPO + 1
    if tamanho > MAX_CORPO:
        raise HTTPException(status_code=413, detail="Pedido grande demais.")
    try:
        corpo = await request.json()
    except Exception:
        corpo = None
    if not isinstance(corpo, dict):
        raise HTTPException(status_code=400, detail="Pedido inválido.")
    return corpo


def _destinos(db, empresa, canal: str) -> list:
    return [d["endereco"] for d in wa.destinatarios_da_empresa(db, empresa) if d["canal"] == canal]


@router.get("/contato")
def contato(cnpj: str, request: Request, db: Session = Depends(get_db)):
    _confere_token(request)
    e = _empresa(db, cnpj)
    emails = _destinos(db, e, "email")
    log_event("INTEGRACAO_HUB_CONTATO", empresa_id=e.id, emails=len(emails))
    return {"emails": emails, "whatsapp": len(_destinos(db, e, "whatsapp"))}


@router.post("/whatsapp")
async def whatsapp(corpo: dict = Depends(_corpo), db: Session = Depends(get_db)):
    texto = str(corpo.get("texto") or "").strip()
    if not texto or len(texto) > MAX_TEXTO:
        raise HTTPException(status_code=400, detail=f"Texto vazio ou maior que {MAX_TEXTO} caracteres.")
    e = _empresa(db, str(corpo.get("cnpj") or ""))
    numeros = _destinos(db, e, "whatsapp")
    if not numeros:
        log_event("INTEGRACAO_HUB_WHATSAPP", empresa_id=e.id, enviados=0, falhas=0, motivo="sem_numero")
        return {"ok": False, "enviados": 0, "falhas": 0, "erro": "Empresa sem WhatsApp no cadastro."}
    if not _dentro_do_teto(e.id):
        log_event("INTEGRACAO_HUB_WHATSAPP_TETO", level="WARNING", empresa_id=e.id)
        raise HTTPException(status_code=429, detail="Limite de mensagens do dia para esta empresa.")
    cfg = cfgmod.carregar(db)
    enviados = falhas = 0
    for n in numeros:
        try:
            r = await wa.send_whatsapp_message(n, texto, cfg)
            ok = bool(r.get("success"))
        except Exception:
            ok = False
        enviados += ok
        falhas += not ok
    log_event("INTEGRACAO_HUB_WHATSAPP", empresa_id=e.id, enviados=enviados, falhas=falhas)
    return {"ok": enviados > 0, "enviados": enviados, "falhas": falhas}


# Campo e tamanho da coluna. Só estes entram (Padrao_Mass_Assignment).
CAMPOS_EMPRESA = {"razao_social": 200, "cnpj": 20, "email": 300, "telefone": 20, "grupo": 80,
                  "regime_tributario": 30, "inicio_competencia": 7}
REGIMES = {"indefinido", "lucro_real", "lucro_presumido", "mei", "simples_nacional",
           "terceiro_setor", "imune", "isento"}


# Serviço do onboarding -> como o setor começa aqui (sem acento, minúsculo). O setor é cadastro
# editável: casa pelo começo do nome, e nome que não casa com nenhum serviço fica marcado.
SERVICOS = {"contabil": ("contab",), "fiscal": ("fiscal",), "societario": ("societ", "legaliz"),
            "dp": ("dp", "pessoal", "departamento pessoal", "folha", "rh"),
            "beneficios": ("benef", "dp", "pessoal", "departamento pessoal"),
            "financeiro": ("financ", "bpo")}


def _setores_do_escopo(db: Session, escopo: list) -> list:
    """Os setores ativos que a empresa atende com este escopo."""
    saida = []
    for s in db.query(Setor).filter(Setor.ativo == True).order_by(Setor.nome).all():  # noqa: E712
        nome = unicodedata.normalize("NFKD", s.nome).encode("ascii", "ignore").decode().lower().strip()
        servicos = {k for k, comecos in SERVICOS.items() if nome.startswith(comecos)}
        if not servicos or servicos & set(escopo):
            saida.append(s)
    return saida


def _resposta_empresa(e: Empresa, criada: bool, tarefas: int = 0) -> dict:
    situacao = "bloqueada" if e.bloqueado else ("inativa" if e.ativo is False else "ativa")
    log_event("INTEGRACAO_HUB_EMPRESA", empresa_id=e.id, criada=criada, situacao=situacao, tarefas=tarefas)
    return {"ok": True, "id": e.id, "criada": criada, "situacao": situacao, "tarefas": tarefas}


@router.post("/empresa")
def empresa(corpo: dict = Depends(_corpo), db: Session = Depends(get_db)):
    if set(corpo) - set(CAMPOS_EMPRESA) - {"escopo"}:
        raise HTTPException(status_code=400, detail="Campo desconhecido.")
    escopo = corpo.get("escopo") or []
    if not isinstance(escopo, list) or not all(isinstance(x, str) and x in SERVICOS for x in escopo):
        raise HTTPException(status_code=400, detail="Campo inválido: escopo.")
    d = {}
    for campo, maximo in CAMPOS_EMPRESA.items():
        valor = corpo.get(campo)
        if valor is None or valor == "":
            continue
        if not isinstance(valor, str) or len(valor) > maximo or "\x00" in valor:
            raise HTTPException(status_code=400, detail=f"Campo inválido: {campo}.")
        d[campo] = valor.strip()
    digitos = re.sub(r"\D", "", d.get("cnpj") or "")
    if not cnpj_valido(digitos):
        raise HTTPException(status_code=400, detail="CNPJ inválido.")
    if len(d.get("razao_social") or "") < 2:
        raise HTTPException(status_code=400, detail="Campo inválido: razao_social.")
    if d.get("regime_tributario", "indefinido") not in REGIMES:
        raise HTTPException(status_code=400, detail="Campo inválido: regime_tributario.")
    ja = _pelo_documento(db, digitos)
    if ja is not None:
        return _resposta_empresa(ja, False)
    d["cnpj"] = f"{digitos[:2]}.{digitos[2:5]}.{digitos[5:8]}/{digitos[8:12]}-{digitos[12:]}"
    try:
        nova = EmpresaCreate(**d)
    except ValidationError:
        raise HTTPException(status_code=400, detail="Campo inválido: inicio_competencia.")
    setores = _setores_do_escopo(db, escopo) if escopo else []
    ids, nomes = [s.id for s in setores], [s.nome for s in setores]
    try:
        e, tarefas = gravar_empresa_nova(db, nova, origem="onboarding_hub", setores_ids=ids)
    except IntegrityError:                  # dois pedidos juntos: o outro gravou primeiro
        db.rollback()
        ja = _pelo_documento(db, digitos)
        if ja is None:
            raise HTTPException(status_code=409, detail="A empresa não foi gravada.")
        return _resposta_empresa(ja, False)
    return {**_resposta_empresa(e, True, tarefas), "setores": nomes}
