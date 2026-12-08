"""Cobrança por e-mail ao cliente do documento que falta (2026-12-08).

  GET  /api/cobranca-cliente/previa[?empresa_id=]   o que sairia, por empresa
  POST /api/cobranca-cliente/enviar {empresa_ids}   envia, um e-mail por empresa
  GET  /api/cobranca-cliente/obrigacoes[?competencia=]  todas do setor Cliente
  GET  /api/cobranca-cliente/regua/ensaio           o que a régua mandaria hoje

Quem cobra precisa editar tarefas, e só alcança empresa onde ENXERGA tarefa
(o mesmo escopo da listagem): o analista de um setor não dispara cobrança em
cliente que não é dele. O usuário-cliente não entra.
"""
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..auth import require_perm, require_admin, permissao_efetiva
from ..permissoes import pode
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
    # A escolha de obrigações da janela: as marcadas e todas as que apareceram.
    obrigacao_ids: Optional[List[int]] = Field(None, max_length=500)
    obrigacoes_vistas: Optional[List[int]] = Field(None, max_length=500)


@router.get("/previa")
def previa(empresa_id: int = None, competencia: str = None, db: Session = Depends(get_db),
           current_user: Usuario = Depends(require_perm("tarefas", "editar"))):
    vis = _empresas_visiveis(db, current_user)
    alvo = [empresa_id] if empresa_id else list(vis)
    alvo = [e for e in alvo if e in vis]
    return cob.previa(db, alvo, (competencia or '').strip() or None) if alvo else []


@router.get("/obrigacoes")
def obrigacoes(competencia: str = None, db: Session = Depends(get_db),
               current_user: Usuario = Depends(require_perm("tarefas", "editar"))):
    """As obrigações do setor Cliente, com o motivo de quem não tem pendência."""
    vis = _empresas_visiveis(db, current_user)
    return cob.obrigacoes_do_cliente(db, vis, (competencia or '').strip() or None)


@router.post("/enviar")
def enviar(body: Envio, db: Session = Depends(get_db),
           current_user: Usuario = Depends(require_perm("tarefas", "editar"))):
    vis = _empresas_visiveis(db, current_user)
    alvo = [e for e in set(body.empresa_ids) if e in vis]
    if not alvo:
        raise HTTPException(status_code=404, detail="Nada a cobrar nas empresas escolhidas.")
    # A marcação vira padrão da obrigação só para quem edita obrigação: o
    # analista escolhe para este envio, e não muda o cadastro de todos.
    gravadas = None
    if body.obrigacao_ids is not None and body.obrigacoes_vistas \
            and pode(permissao_efetiva(current_user), "obrigacoes", "editar"):
        gravadas = cob.gravar_cobraveis(db, body.obrigacoes_vistas, body.obrigacao_ids)
    res = cob.cobrar(db, alvo, current_user.id, body.competencia,
                     set(body.obrigacao_ids) if body.obrigacao_ids is not None else None)
    return {"enviados": sum(1 for r in res if r.get("enviado")), "obrigacoes_gravadas": gravadas,
            "falhas": [r for r in res if not r.get("enviado")], "resultados": res}


@router.get("/regua/ensaio")
def ensaio(db: Session = Depends(get_db), current_user: Usuario = Depends(require_admin)):
    return cob.regua(db, ensaio=True)
