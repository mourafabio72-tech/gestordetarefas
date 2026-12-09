from fastapi import APIRouter, Depends, Body
from sqlalchemy.orm import Session
from typing import Dict, Any, Literal
from pydantic import BaseModel
from ..database import get_db
from ..models import Usuario
from ..auth import require_admin
from ..services import config as cfgmod
from ..services.email import send_email

router = APIRouter(prefix="/configuracao", tags=["configuracao"])


@router.get("/notificacoes")
def get_notificacoes(
    db: Session = Depends(get_db),
    current_user: Usuario = Depends(require_admin),
):
    return _com_konnect(cfgmod.para_api(cfgmod.carregar(db)))


def _com_konnect(out: dict) -> dict:
    """O que a tela mostra do Konnect: se a chave existe no servidor e para onde
    vai. A chave mesma nunca sai daqui (ela só existe na variável de ambiente)."""
    from ..services import whatsapp as wa
    out["konnect_configurado"] = wa.configurado()
    out["konnect_url"] = wa.base_url()
    return out


@router.put("/notificacoes")
def put_notificacoes(
    body: Dict[str, Any] = Body(...),
    db: Session = Depends(get_db),
    current_user: Usuario = Depends(require_admin),
):
    cfgmod.salvar(db, body)
    try:
        from ..services.scheduler import reconfigurar_alertas
        reconfigurar_alertas(db)
    except Exception:
        pass
    return _com_konnect(cfgmod.para_api(cfgmod.carregar(db)))


class TesteEmail(BaseModel):
    para: str


@router.post("/notificacoes/testar-email")
def testar_email(
    body: TesteEmail,
    db: Session = Depends(get_db),
    current_user: Usuario = Depends(require_admin),
):
    cfg = cfgmod.carregar(db)
    return send_email(
        body.para,
        "[Tareffas] E-mail de teste",
        "Este é um e-mail de teste do Tareffas.\n\n"
        "Se você recebeu esta mensagem, o envio de e-mail está funcionando.",
        cfg,
    )


class TesteWhatsapp(BaseModel):
    para: str  # número no formato 55DDDNUMERO


@router.post("/notificacoes/testar-whatsapp")
async def testar_whatsapp(
    body: TesteWhatsapp,
    db: Session = Depends(get_db),
    current_user: Usuario = Depends(require_admin),
):
    from ..services.whatsapp import send_whatsapp_message
    cfg = cfgmod.carregar(db)
    # O Konnect põe na fila e manda no horário de atendimento: fora dele, o
    # teste "dá certo" aqui e chega só quando o atendimento abrir.
    return await send_whatsapp_message(
        body.para,
        "🔔 *Teste do Tareffas*\n\nSe você recebeu esta mensagem, o envio por WhatsApp (Konnect) está funcionando.",
        cfg,
    )


@router.post("/notificacoes/testar-ia")
def testar_ia(
    db: Session = Depends(get_db),
    current_user: Usuario = Depends(require_admin),
):
    from ..services import ia as ia_mod
    return ia_mod.testar(cfgmod.carregar(db))


class TesteIA(BaseModel):
    provedor: Literal["openai", "nvidia"]


@router.post("/ia/testar")
def testar_ia_provedor(
    body: TesteIA,
    db: Session = Depends(get_db),
    current_user: Usuario = Depends(require_admin),
):
    """Testa a chave GUARDADA do provedor escolhido. A tela salva antes de
    testar, então o que se testa é o que vai rodar."""
    from ..services import ia as ia_mod
    return ia_mod.testar(cfgmod.carregar(db), body.provedor)
