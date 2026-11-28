"""Integração com o Hub Zoaria: cobrança dos Recebidos do cliente (2026-11-28,
Trabalho 11 do Hub, Fase 55).

O Hub cobra do cliente os documentos do mês que ele ainda não mandou. O e-mail
sai pelo Hub; o WhatsApp sai daqui, pelo canal do Tareffas (decisão do Fábio), e o
número do cliente nunca sai do Tareffas.

  GET  /api/integracao/hub/contato?cnpj=...     -> {"emails": [...], "whatsapp": n}
  POST /api/integracao/hub/whatsapp  {"cnpj", "texto"} -> {"ok", "enviados", "falhas"}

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
from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import Empresa
from ..seguranca import log_event
from ..services import config as cfgmod
from ..services import whatsapp as wa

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


def _empresa(db: Session, cnpj: str) -> Empresa:
    alvo = re.sub(r"\D", "", cnpj or "")
    if len(alvo) not in (11, 14):
        raise HTTPException(status_code=404, detail="Empresa não encontrada.")
    for e in db.query(Empresa).filter(Empresa.cnpj.isnot(None)).all():
        if re.sub(r"\D", "", e.cnpj) == alvo:
            if e.ativo is False or e.bloqueado:
                break
            return e
    raise HTTPException(status_code=404, detail="Empresa não encontrada.")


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
async def whatsapp(request: Request, db: Session = Depends(get_db)):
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
