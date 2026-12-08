"""Cobrança por e-mail ao cliente do documento que falta (2026-12-08).

  GET  /api/cobranca-cliente/previa[?empresa_id=]   o que sairia, por empresa
  POST /api/cobranca-cliente/enviar {empresa_ids}   envia, um e-mail por empresa
  GET  /api/cobranca-cliente/regua/ensaio           o que a régua mandaria hoje

Quem cobra precisa editar tarefas, e só alcança empresa onde ENXERGA tarefa
(o mesmo escopo da listagem): o analista de um setor não dispara cobrança em
cliente que não é dele. O usuário-cliente não entra.
"""
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..auth import require_perm, require_admin
from ..database import get_db
from ..models import Tarefa, Usuario
from ..permissoes import eh_cliente
from ..services import cobranca_cliente as cob
from .tarefas import _aplicar_escopo

router = APIRouter(prefix="/cobranca-cliente", tags=["cobranca"])


def _empresas_visiveis(db: Session, user: Usuario) -> set:
    if eh_cliente(user):
        raise HTTPException(status_code=403, detail="Sem permissão.")
    q = _aplicar_escopo(db.query(Tarefa), db, user)
    return {eid for (eid,) in q.with_entities(Tarefa.empresa_id).distinct().all() if eid}


class Envio(BaseModel):
    empresa_ids: List[int] = Field(..., min_length=1, max_length=200)
    competencia: Optional[str] = Field(None, pattern=r"^\d{2}/\d{4}$")


@router.get("/previa")
def previa(empresa_id: int = None, competencia: str = None, db: Session = Depends(get_db),
           current_user: Usuario = Depends(require_perm("tarefas", "editar"))):
    vis = _empresas_visiveis(db, current_user)
    alvo = [empresa_id] if empresa_id else list(vis)
    alvo = [e for e in alvo if e in vis]
    return cob.previa(db, alvo, (competencia or '').strip() or None) if alvo else []


@router.post("/enviar")
def enviar(body: Envio, db: Session = Depends(get_db),
           current_user: Usuario = Depends(require_perm("tarefas", "editar"))):
    vis = _empresas_visiveis(db, current_user)
    alvo = [e for e in set(body.empresa_ids) if e in vis]
    if not alvo:
        raise HTTPException(status_code=404, detail="Nada a cobrar nas empresas escolhidas.")
    res = cob.cobrar(db, alvo, current_user.id, body.competencia)
    return {"enviados": sum(1 for r in res if r.get("enviado")),
            "falhas": [r for r in res if not r.get("enviado")], "resultados": res}


@router.get("/regua/ensaio")
def ensaio(db: Session = Depends(get_db), current_user: Usuario = Depends(require_admin)):
    return cob.regua(db, ensaio=True)
