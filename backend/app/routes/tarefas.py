from fastapi import APIRouter, Depends, HTTPException, UploadFile, File, Request
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session, joinedload, selectinload
from sqlalchemy import and_, or_, func, case, select
from typing import List
from datetime import datetime, timedelta
from pydantic import BaseModel, ConfigDict, Field
from ..database import get_db
from ..visibilidade import responsavel_visivel
from ..seguranca import log_event, ip_cliente
from ..models import Tarefa, Empresa, Setor, Usuario, StatusTarefa
from ..schemas import TarefaCreate, TarefaUpdate, TarefaResponse
from ..auth import (get_current_user, require_perm, require_flag,
                    require_admin, permissao_efetiva)
from ..permissoes import eh_cliente, tem_flag

router = APIRouter(prefix="/tarefas", tags=["tarefas"])


def _escopo_ids(db: Session, user: Usuario):
    """Ids de responsáveis visíveis ao usuário conforme escopo_tarefas.
    Retorna None quando o escopo é 'todas' (sem filtro)."""
    from ..services.substituicao import originais_cobertos
    escopo = permissao_efetiva(user).get("escopo_tarefas", "todas")
    if escopo == "todas":
        return None
    ids = {user.id}
    if escopo == "setor":
        # 'setor' = própria equipe (subordinados diretos via gestor_id)
        for (sid,) in db.query(Usuario.id).filter(Usuario.gestor_id == user.id).all():
            ids.add(sid)
    # quem este usuário está cobrindo agora (substituição temporária) também entra no escopo
    ids |= originais_cobertos(db, user.id)
    return ids


def _empresas_atendidas(db: Session, ids) -> set:
    """Empresas em que alguém de `ids` responde por algum setor (matriz empresa x
    setor) ou é o responsável/supervisor padrão do cadastro."""
    from ..models import EmpresaSetorResponsavel as ESR
    emp = {e for (e,) in db.query(ESR.empresa_id).filter(or_(
        ESR.responsavel_id.in_(ids), ESR.responsaveis.any(Usuario.id.in_(ids)))).all()}
    emp |= {e for (e,) in db.query(Empresa.id).filter(or_(
        Empresa.responsavel_id.in_(ids), Empresa.supervisor_id.in_(ids))).all()}
    return emp


def _empresas_atendidas_sql(ids):
    """O mesmo que `_empresas_atendidas`, como subconsulta: a listagem não ganha
    ida ao banco (a prova_consultas_rapidas conta)."""
    from ..models import EmpresaSetorResponsavel as ESR
    return or_(
        Tarefa.empresa_id.in_(select(ESR.empresa_id).where(or_(
            ESR.responsavel_id.in_(ids), ESR.responsaveis.any(Usuario.id.in_(ids))))),
        Tarefa.empresa.has(or_(Empresa.responsavel_id.in_(ids), Empresa.supervisor_id.in_(ids))),
    )


def _sem_dono():
    """Tarefa sem ninguém: o setor Cliente fica assim por decisão (2026-12-09)."""
    return and_(Tarefa.responsavel_id.is_(None), Tarefa.supervisor_id.is_(None),
                ~Tarefa.responsaveis.any())


def _aplicar_escopo(query, db: Session, user: Usuario):
    # Bloqueados somem: tarefa de empresa bloqueada não aparece, e tarefa cujos
    # responsáveis estão TODOS bloqueados também não. Antes bastava o PRINCIPAL
    # estar bloqueado para a tarefa sumir, e com vários responsáveis isso fazia
    # o trabalho desaparecer da tela de quem continuava tocando ele.
    query = query.filter(~Tarefa.empresa.has(Empresa.bloqueado == True))
    query = query.filter(responsavel_visivel())
    # Cliente vê a empresa dele, e não responsáveis: sem empresa, não vê nada.
    if eh_cliente(user):
        return query.filter(Tarefa.empresa_id == user.empresa_id) if user.empresa_id \
            else query.filter(Tarefa.id.is_(None))
    ids = _escopo_ids(db, user)
    if ids is not None:
        query = query.filter(or_(
            Tarefa.responsavel_id.in_(ids),
            Tarefa.supervisor_id.in_(ids),
            Tarefa.responsaveis.any(Usuario.id.in_(ids)),
            # 2026-12-17: tarefa sem dono (a do setor Cliente) aparece a quem atende
            # a empresa. Sem isto, o estagiário que cuida do cliente não via o que
            # o próprio cliente mandou.
            and_(_sem_dono(), _empresas_atendidas_sql(ids)),
        ))
    return query


def _nao_encontrada(db, tarefa_id: int, detalhe: str = "Tarefa não encontrada",
                    existe: bool = None):
    """Levanta o 404 de sempre, e antes disso decide se aquilo foi tentativa.

    A `Padrao_IDOR` manda registrar quando "o usuário recebe 404 por IDOR
    (recurso existe mas não é dele)". A condição é o ponto todo: id que não
    existe é digitação errada, e logar os dois juntos encheria a trilha de
    ruído até ninguém mais olhar.

    `existe` é para quem já buscou a tarefa e portanto já sabe a resposta. Sem
    ele, uma consulta responde, e ela roda só no caminho da recusa: quem tem
    direito ao recurso não paga nada por isto.

    TODA recusa de escopo de tarefa passa por aqui, e não só as que usam o
    `_tarefa_no_escopo`. Quatro rotas fazem a mesma pergunta pelo caminho do
    predicado `_no_escopo`, e deixá-las de fora seria a guarda aplicada pela
    metade: entre elas está o `GET /api/tarefas/{id}`, que é onde trocar o id
    na URL é mais fácil.

    A resposta ao cliente é a mesma nos dois casos, de propósito. Um 403 aqui
    confirmaria a quem tenta adivinhar que aquela tarefa existe, que é o
    anti-padrão nomeado na mesma nota.
    """
    if existe is None:
        existe = bool(db.query(Tarefa.id).filter(Tarefa.id == tarefa_id).first())
    if existe:
        log_event("ACESSO_NEGADO_IDOR", level="WARN",
                  recurso="tarefa", recurso_id=tarefa_id)
    raise HTTPException(status_code=404, detail=detalhe)


def _no_escopo(tarefa: Tarefa, db: Session, user: Usuario) -> bool:
    if eh_cliente(user):
        return bool(user.empresa_id) and tarefa.empresa_id == user.empresa_id
    ids = _escopo_ids(db, user)
    if ids is None:
        return True
    if (tarefa.responsavel_id in ids or tarefa.supervisor_id in ids
            or any(u.id in ids for u in tarefa.responsaveis)):
        return True
    return (tarefa.responsavel_id is None and tarefa.supervisor_id is None
            and not tarefa.responsaveis
            and tarefa.empresa_id in _empresas_atendidas(db, ids))


def _aplicar_responsaveis(db: Session, db_tarefa: Tarefa, responsavel_ids):
    """Define os responsáveis (M2M) e sincroniza o principal (responsavel_id)."""
    users = (db.query(Usuario).filter(Usuario.id.in_(responsavel_ids)).all()
             if responsavel_ids else [])
    db_tarefa.responsaveis = users
    db_tarefa.responsavel_id = users[0].id if users else None


def _recusar_cliente_de_outra_empresa(db: Session, empresa_id: int, ids) -> None:
    """Usuário cliente só responde por tarefa da PRÓPRIA empresa: a tarefa, com o
    documento dela, não pode cair na tela do cliente de outra (2026-11-05)."""
    if not ids:
        return
    fora = db.query(Usuario.id).filter(Usuario.id.in_(ids), Usuario.tipo == "cliente",
                                       or_(Usuario.empresa_id != empresa_id,
                                           Usuario.empresa_id.is_(None))).first()
    if fora:
        raise HTTPException(status_code=400,
                            detail="Usuário cliente só pode responder por tarefa da própria empresa.")


class TransferirRequest(BaseModel):
    responsavel_id: int


class CopiarTarefasRequest(BaseModel):
    origem_empresa_id: int
    destino_empresa_id: int

@router.get("/dashboard/stats")
def get_dashboard_stats(
    empresa_id: int = None,
    db: Session = Depends(get_db),
    current_user: Usuario = Depends(get_current_user)
):
    now = datetime.utcnow()
    today_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    week_end = today_start + timedelta(days=7)

    query = _aplicar_escopo(db.query(Tarefa), db, current_user)
    if empresa_id:
        query = query.filter(Tarefa.empresa_id == empresa_id)

    total = query.count()
    pendentes = query.filter(Tarefa.status == StatusTarefa.PENDENTE).count()
    em_andamento = query.filter(Tarefa.status == StatusTarefa.EM_ANDAMENTO).count()
    concluidas = query.filter(Tarefa.status == StatusTarefa.CONCLUIDA).count()
    atrasadas = query.filter(
        and_(
            Tarefa.data_prazo < now,
            Tarefa.status.in_([StatusTarefa.PENDENTE, StatusTarefa.EM_ANDAMENTO])
        )
    ).count()
    vencendo_hoje = query.filter(
        and_(
            Tarefa.data_prazo >= today_start,
            Tarefa.data_prazo <= today_start + timedelta(days=1),
            Tarefa.status.in_([StatusTarefa.PENDENTE, StatusTarefa.EM_ANDAMENTO])
        )
    ).count()
    vencendo_semana = query.filter(
        and_(
            Tarefa.data_prazo >= today_start,
            Tarefa.data_prazo <= week_end,
            Tarefa.status.in_([StatusTarefa.PENDENTE, StatusTarefa.EM_ANDAMENTO])
        )
    ).count()

    return {
        "total_tarefas": total,
        "pendentes": pendentes,
        "em_andamento": em_andamento,
        "concluidas": concluidas,
        "atrasadas": atrasadas,
        "vencendo_hoje": vencendo_hoje,
        "vencendo_semana": vencendo_semana
    }


@router.get("/dashboard/stats-por-setor")
def get_dashboard_stats_por_setor(
    db: Session = Depends(get_db),
    current_user: Usuario = Depends(get_current_user)
):
    """Distribuição de status por setor: um bloco por setor para os donuts.

    Uma consulta só, agrupada por setor. Antes era um laço: para cada setor,
    cinco `count()` mais a montagem do escopo -- num escritório com dez setores,
    sessenta idas ao banco para desenhar uns gráficos de rosca. O trabalho é
    todo de contagem condicional, e SQL faz isso num `GROUP BY`.
    """
    now = datetime.utcnow()

    def _quando(condicao):
        """1 quando a linha satisfaz, 0 quando não -- somado vira contagem."""
        return func.sum(case((condicao, 1), else_=0))

    atrasada = and_(
        Tarefa.data_prazo < now,
        Tarefa.status.in_([StatusTarefa.PENDENTE, StatusTarefa.EM_ANDAMENTO]),
    )

    linhas = (_aplicar_escopo(
        db.query(
            Setor.id.label("setor_id"),
            Setor.nome.label("setor_nome"),
            func.count(Tarefa.id).label("total"),
            _quando(Tarefa.status == StatusTarefa.PENDENTE).label("pendentes"),
            _quando(Tarefa.status == StatusTarefa.EM_ANDAMENTO).label("em_andamento"),
            _quando(Tarefa.status == StatusTarefa.CONCLUIDA).label("concluidas"),
            _quando(atrasada).label("atrasadas"),
        ).join(Setor, Tarefa.setor_id == Setor.id), db, current_user)
        .group_by(Setor.id, Setor.nome)
        .order_by(Setor.nome)
        .all())

    # Setor sem tarefa não vira donut -- com o join, ele nem chega aqui.
    return [{
        "setor_id": l.setor_id,
        "setor_nome": l.setor_nome,
        "total_tarefas": int(l.total or 0),
        "pendentes": int(l.pendentes or 0),
        "em_andamento": int(l.em_andamento or 0),
        "concluidas": int(l.concluidas or 0),
        "atrasadas": int(l.atrasadas or 0),
    } for l in linhas]

@router.get("/{tarefa_id}/link-envio")
def link_envio(
    tarefa_id: int,
    db: Session = Depends(get_db),
    # Gerar o link abre a porta sem senha por onde o comprovante chega e dá
    # baixa: mesma regra de anexar e enviar a guia (editar em tarefas).
    current_user: Usuario = Depends(require_perm("tarefas", "editar")),
):
    """Link público (com token) para o cliente enviar o comprovante desta tarefa.

    O escopo é o MESMO da listagem: quem não enxerga a tarefa não pede o link
    dela. Antes esta rota só exigia estar logado, e o buraco era maior do que
    uma leitura indevida: o `link_publico` chama `get_or_create_token`, então
    este GET CRIA o token quando ainda não existe. Quem passasse por aqui
    abria uma porta de upload sem senha numa tarefa de empresa que não
    atende.
    """
    t = _tarefa_no_escopo(db, current_user, tarefa_id)
    # Só "receber" tem comprovante para o cliente mandar. A recusa vem ANTES do
    # `link_publico`, senão o token nasceria mesmo com a resposta sendo 404.
    if t.sentido != "receber":
        raise HTTPException(status_code=404, detail="Esta tarefa não recebe comprovante do cliente.")
    from ..services import upload as up, config as cfgmod
    return {"link": up.link_publico(cfgmod.carregar(db), t, db)}


@router.get("", response_model=List[TarefaResponse])
def list_tarefas(
    empresa_id: int = None,
    setor_id: int = None,
    responsavel_id: int = None,
    status: StatusTarefa = None,
    db: Session = Depends(get_db),
    current_user: Usuario = Depends(get_current_user)
):
    query = _aplicar_escopo(db.query(Tarefa), db, current_user)

    if empresa_id:
        query = query.filter(Tarefa.empresa_id == empresa_id)
    if setor_id:
        query = query.filter(Tarefa.setor_id == setor_id)
    if responsavel_id:
        query = query.filter(Tarefa.responsavel_id == responsavel_id)
    if status:
        query = query.filter(Tarefa.status == status)

    # Sem estes carregamentos a listagem vira N+1: `TarefaResponse` expõe
    # `responsaveis` e `supervisor`, e o Pydantic ia buscar cada um no banco na
    # hora de serializar -- uma query POR TAREFA. Medido antes de corrigir: 500
    # tarefas = 503 queries. Em SQLite local isso custava 78 ms e passava
    # despercebido; contra o Postgres do servidor, cada uma é um ida-e-volta de
    # rede, e a tela levava segundos.
    #
    # `selectinload` (não joinedload) para os responsáveis, porque é uma coleção:
    # o join multiplicaria as linhas da tarefa pelo número de responsáveis.
    return (query
            .options(
                joinedload(Tarefa.obrigacao),      # exige_documento lê a obrigação
                joinedload(Tarefa.setor),          # setor_nome, idem
                joinedload(Tarefa.supervisor),
                selectinload(Tarefa.responsaveis),
            )
            .order_by(Tarefa.data_prazo.asc())
            .all())

@router.get("/{tarefa_id}", response_model=TarefaResponse)
def get_tarefa(
    tarefa_id: int,
    db: Session = Depends(get_db),
    current_user: Usuario = Depends(get_current_user)
):
    tarefa = db.query(Tarefa).filter(Tarefa.id == tarefa_id).first()
    if not tarefa or not _no_escopo(tarefa, db, current_user):
        _nao_encontrada(db, tarefa_id, existe=tarefa is not None)
    return tarefa

@router.post("", response_model=TarefaResponse, status_code=201)
def create_tarefa(
    tarefa: TarefaCreate,
    db: Session = Depends(get_db),
    current_user: Usuario = Depends(require_perm("tarefas", "editar"))
):
    empresa = db.query(Empresa).filter(Empresa.id == tarefa.empresa_id).first()
    if not empresa:
        raise HTTPException(status_code=404, detail="Empresa não encontrada")

    if tarefa.setor_id:
        setor = db.query(Setor).filter(Setor.id == tarefa.setor_id).first()
        if not setor:
            raise HTTPException(status_code=404, detail="Setor não encontrado")

    # Escopo reduzido cria só para quem ele alcança, senão cria trabalho que
    # nem ele enxerga depois. Sem responsável, a tarefa fica com quem criou.
    responsavel_ids = tarefa.responsavel_ids
    alcance = _escopo_ids(db, current_user)
    if alcance is not None:
        if not responsavel_ids:
            responsavel_ids = [current_user.id]
        elif set(responsavel_ids) - alcance:
            log_event("ACESSO_NEGADO_403", level="WARN", recurso="tarefas",
                      motivo="responsavel_fora_do_escopo")
            raise HTTPException(
                status_code=403,
                detail="Você só pode criar tarefa para quem está no seu alcance.")

    _recusar_cliente_de_outra_empresa(db, tarefa.empresa_id, responsavel_ids)
    dados = tarefa.model_dump(exclude={"responsavel_ids"})
    db_tarefa = Tarefa(**dados)
    _aplicar_responsaveis(db, db_tarefa, responsavel_ids)
    db.add(db_tarefa)
    db.commit()
    db.refresh(db_tarefa)
    return db_tarefa

@router.put("/{tarefa_id}", response_model=TarefaResponse)
def update_tarefa(
    tarefa_id: int,
    tarefa: TarefaUpdate,
    db: Session = Depends(get_db),
    current_user: Usuario = Depends(require_perm("tarefas", "editar"))
):
    db_tarefa = db.query(Tarefa).filter(Tarefa.id == tarefa_id).first()
    # Fora do escopo → 404 (não vaza existência de tarefa de outro), e a
    # recusa vira linha de log quando a tarefa existe: e o IDOR da nota.
    if not db_tarefa or not _no_escopo(db_tarefa, db, current_user):
        _nao_encontrada(db, tarefa_id, existe=db_tarefa is not None)

    perm = permissao_efetiva(current_user)
    update_data = tarefa.model_dump(exclude_unset=True)
    eh_admin = current_user.grupo == "admin"

    # Vencimento: quem edita a tarefa altera (pedido do Fábio, 2026-12-09).
    # Prazo interno: segue só admin.
    if ("data_prazo" in update_data
            and update_data["data_prazo"] != db_tarefa.data_prazo
            and not eh_admin):
        raise HTTPException(status_code=403, detail="Apenas administrador pode alterar o prazo interno.")
    if (update_data.get("status") == StatusTarefa.CANCELADA
            and db_tarefa.status != StatusTarefa.CANCELADA
            and not perm.get("dispensar_demanda")):
        raise HTTPException(status_code=403, detail="Sem permissão para dispensar/cancelar a demanda")

    # Baixa: tarefa que exige documento só conclui pelo e-validador (com anexo).
    if (update_data.get("status") == StatusTarefa.CONCLUIDA
            and db_tarefa.status != StatusTarefa.CONCLUIDA
            and not db_tarefa.anexo_nome
            and db_tarefa.exige_documento):
        raise HTTPException(
            status_code=403,
            detail="Esta tarefa exige validação de documento: baixe pelo e-validador. Baixa manual não é permitida.")

    if tarefa.status == StatusTarefa.CONCLUIDA and not db_tarefa.data_conclusao:
        update_data["data_conclusao"] = datetime.utcnow()

    # responsaveis (M2M) tratado à parte: trocar o dono é só gestor/admin.
    if "responsavel_ids" in update_data:
        novos = set(update_data.get("responsavel_ids") or [])
        atuais = {u.id for u in db_tarefa.responsaveis}
        if novos != atuais and not tem_flag(perm, "transferir_tarefa"):
            raise HTTPException(status_code=403, detail="Sem permissão para trocar o responsável.")
        _recusar_cliente_de_outra_empresa(db, db_tarefa.empresa_id, novos - atuais)
        _aplicar_responsaveis(db, db_tarefa, update_data.pop("responsavel_ids"))

    for key, value in update_data.items():
        setattr(db_tarefa, key, value)

    db.commit()
    db.refresh(db_tarefa)
    return db_tarefa

# Aberto no navegador x salvo em disco. PDF e imagem são para conferir na hora;
# planilha o navegador não renderiza, então baixar é o único desfecho útil.
_INLINE = {".pdf": "application/pdf", ".png": "image/png",
           ".jpg": "image/jpeg", ".jpeg": "image/jpeg"}


@router.get("/{tarefa_id}/anexo")
def baixar_anexo(
    tarefa_id: int,
    baixar: bool = False,
    db: Session = Depends(get_db),
    current_user: Usuario = Depends(get_current_user),
):
    """Devolve o comprovante que baixou a tarefa.

    Até aqui o arquivo entrava e não saía: ficava no volume, com o nome no
    banco, e nenhuma rota o servia. Era a prova da entrega guardada num lugar de
    onde ninguém tirava, e prova de entrega é justamente o que se pede numa
    fiscalização.

    O escopo é o MESMO da listagem de tarefas: quem enxerga a tarefa enxerga o
    comprovante dela. Não há permissão nova a administrar, e ninguém passa a ver
    documento de tarefa que já não podia ver.

    Tarefa fora do escopo e tarefa inexistente saem pela mesma porta (404). Um
    403 aqui contaria a quem não deveria que aquela tarefa existe.
    """
    import os
    from ..services import upload as up

    tarefa = (_aplicar_escopo(db.query(Tarefa), db, current_user)
              .filter(Tarefa.id == tarefa_id).first())
    if not tarefa:
        # Os dois casos continuam saindo pelo mesmo 404, e o que muda é só o
        # log. Separado do `if` de baixo de propósito: tarefa que a pessoa PODE
        # ver e que não tem comprovante não é tentativa de nada.
        _nao_encontrada(db, tarefa_id, detalhe="Comprovante não encontrado")
    if not tarefa.anexo_nome:
        raise HTTPException(status_code=404, detail="Comprovante não encontrado")

    caminho = up.caminho_do_anexo(tarefa.anexo_nome)
    if not caminho:
        # O banco aponta para um arquivo que não está mais no volume. Dizer isso
        # em vez de um 404 seco: some depois de restaurar backup sem o volume, e
        # o time precisa saber que é o arquivo que sumiu, não a tarefa.
        raise HTTPException(status_code=410,
                            detail="O arquivo não está mais no armazenamento.")

    nome = up.nome_de_exibicao(tarefa.anexo_nome)
    ext = os.path.splitext(nome)[1].lower()
    tipo = _INLINE.get(ext, "application/octet-stream")
    disposicao = "attachment" if (baixar or ext not in _INLINE) else "inline"
    return FileResponse(caminho, media_type=tipo, filename=nome,
                        content_disposition_type=disposicao)


@router.get("/{tarefa_id}/recebidos")
def listar_recebidos(
    tarefa_id: int,
    db: Session = Depends(get_db),
    current_user: Usuario = Depends(get_current_user),
):
    """Todos os arquivos que o cliente mandou: o comprovante (id 0) e os
    extras (2026-11-27). Mesmo escopo do comprovante: quem vê a tarefa vê."""
    from ..services import upload as up
    t = _tarefa_no_escopo(db, current_user, tarefa_id)
    return [{"id": a["id"], "nome": a["nome"]} for a in up.arquivos_recebidos(t)]


@router.get("/{tarefa_id}/recebidos/{arquivo_id}")
def baixar_recebido(
    tarefa_id: int,
    arquivo_id: int,
    baixar: bool = False,
    db: Session = Depends(get_db),
    current_user: Usuario = Depends(get_current_user),
):
    """Um arquivo do cliente pelo id da lista acima. Abre no navegador o que
    ele abre (PDF, imagem), igual ao comprovante."""
    import os
    from ..services import upload as up
    t = _tarefa_no_escopo(db, current_user, tarefa_id)
    alvo = next((a for a in up.arquivos_recebidos(t) if a["id"] == arquivo_id), None)
    if not alvo:
        raise HTTPException(status_code=404, detail="Arquivo não encontrado")
    caminho = up.caminho_do_anexo(alvo["arquivo"])
    if not caminho:
        raise HTTPException(status_code=410, detail="O arquivo não está mais no armazenamento.")
    ext = os.path.splitext(alvo["nome"])[1].lower()
    tipo = _INLINE.get(ext, "application/octet-stream")
    disposicao = "attachment" if (baixar or ext not in _INLINE) else "inline"
    return FileResponse(caminho, media_type=tipo, filename=alvo["nome"],
                        content_disposition_type=disposicao)


def _tarefa_no_escopo(db, user, tarefa_id):
    t = (_aplicar_escopo(db.query(Tarefa), db, user)
         .filter(Tarefa.id == tarefa_id).first())
    if not t:
        _nao_encontrada(db, tarefa_id)
    return t


@router.delete("/{tarefa_id}/documento")
def excluir_documento(
    tarefa_id: int,
    tipo: str = "recebido",     # recebido (comprovante) | entregue (guia)
    db: Session = Depends(get_db),
    current_user: Usuario = Depends(require_flag("apagar_anexo")),
):
    """Apaga um documento do acervo: o arquivo e o vínculo com a tarefa.

    Exige a flag `apagar_anexo`, que já existia e só o admin tem por padrão.
    Quem pode apagar é decidido no cadastro de Grupos, não aqui.

    REABRE a tarefa que o documento tinha concluído. Foi o documento que a
    baixou; sem ele ela não está comprovada, e deixá-la concluída manteria no
    sistema uma entrega que não se prova mais: some da fila e ninguém refaz.
    Volta para PENDENTE e limpa o que veio do documento: data de conclusão,
    protocolo e data de entrega.

    Tarefa CANCELADA não é tocada: ela não foi concluída por documento nenhum,
    e reabri-la ressuscitaria trabalho que alguém decidiu não fazer.

    No documento de ENTREGA, o token morre junto: o link que o cliente tem para
    de funcionar em vez de servir um arquivo que já não existe.
    """
    from ..services import upload as up
    from ..seguranca import log_event

    tarefa = _tarefa_no_escopo(db, current_user, tarefa_id)
    entregue = (tipo or "recebido").lower() == "entregue"
    nome = tarefa.saida_nome if entregue else tarefa.anexo_nome
    if not nome:
        raise HTTPException(status_code=404, detail="Nenhum documento para excluir")

    removido = up.remover_arquivo(nome)
    if entregue:
        tarefa.saida_nome = None
        up.limpar_complementares(db, tarefa)   # acompanhavam a guia que saiu
        tarefa.saida_token = None
        tarefa.saida_downloads = 0
        tarefa.saida_baixada_em = None
    else:
        tarefa.anexo_nome = None
        tarefa.protocolo_entrega = None
        up.limpar_recebidos(db, tarefa)       # os extras do mesmo envio saem junto

    # Sem o documento, a conclusão perde o que a sustentava.
    reaberta = tarefa.status == StatusTarefa.CONCLUIDA
    if reaberta:
        tarefa.status = StatusTarefa.PENDENTE
        tarefa.data_conclusao = None
        tarefa.data_entrega = None
    db.commit()

    # Quem apagou, o quê e quando. Documento apagado sem rastro é o tipo de
    # coisa que só se descobre quando alguém pede a prova da entrega.
    # O nome era `DOCUMENTO_EXCLUIDO`, fora da tabela da nota, e por isso não
    # aparecia em nenhum filtro de exclusão. O nome antigo virou campo, então
    # nada se perde: o que muda é que agora dá para filtrar.
    log_event("EXCLUSAO_REGISTRO_CRITICO", level="WARN", tabela="tarefa_anexo",
              email=current_user.email, tarefa_id=tarefa.id,
              arquivo=nome, tipo="entregue" if entregue else "recebido",
              arquivo_existia=removido, tarefa_reaberta=reaberta)
    return {"excluido": True, "arquivo": up.nome_de_exibicao(nome),
            "arquivo_existia": removido, "tarefa_reaberta": reaberta,
            "message": ("Documento excluído e tarefa reaberta como pendente."
                        if reaberta else "Documento excluído.")}


# ── Documento que o escritório ENTREGA ao cliente ────────────────────────────
#
# O caminho contrário do e-validador: em vez de esperar o comprovante do
# cliente, a tarefa carrega uma guia, um boleto ou um relatório e o envia.
# Guia do Simples é o caso típico, e é recorrente como qualquer outra obrigação.

EXT_SAIDA_OK = {".pdf", ".xlsx", ".xls", ".png", ".jpg", ".jpeg", ".xml", ".zip", ".csv", ".txt"}
MAX_SAIDA = 15 * 1024 * 1024


@router.post("/{tarefa_id}/saida")
async def anexar_saida(
    tarefa_id: int,
    arquivo: UploadFile = File(...),
    db: Session = Depends(get_db),
    current_user: Usuario = Depends(require_perm("tarefas", "editar")),
):
    """Anexa à tarefa o documento que será entregue ao cliente.

    Anexar NÃO envia. São dois passos porque mandar documento para cliente é
    irreversível: uma guia errada que sai não volta, e o intervalo entre anexar
    e enviar é onde se confere o arquivo.
    """
    import os
    from ..services import upload as up

    tarefa = _tarefa_no_escopo(db, current_user, tarefa_id)
    nome = arquivo.filename or "documento"
    ext = os.path.splitext(nome)[1].lower()
    if ext not in EXT_SAIDA_OK:
        raise HTTPException(status_code=400,
                            detail=f"Tipo não aceito ({ext or 'sem extensão'}). "
                                   f"Aceitos: {', '.join(sorted(EXT_SAIDA_OK))}")
    conteudo = await arquivo.read()
    if not conteudo:
        raise HTTPException(status_code=400, detail="Arquivo vazio.")
    if len(conteudo) > MAX_SAIDA:
        raise HTTPException(status_code=400,
                            detail=f"Arquivo acima de {MAX_SAIDA // (1024 * 1024)} MB.")

    # A troca (apagar a guia velha e revogar os links enviados) mora em
    # `up.trocar_saida`, que o e-validador também usa.
    up.trocar_saida(db, tarefa, nome, conteudo)
    db.commit()

    # Confere o documento contra a tarefa. Best-effort: guia escaneada não tem
    # texto, e falhar a leitura não pode impedir o anexo.
    conferencia = {"ok": True, "alertas": [], "leu_algo": False}
    try:
        from ..services import validador
        texto = validador.ler_arquivo(nome, conteudo)
        conferencia = validador.conferir_saida(
            texto,
            tarefa.empresa.cnpj if tarefa.empresa else None,
            tarefa.competencia)
    except Exception:
        pass

    return {"arquivo": up.nome_de_exibicao(tarefa.saida_nome), "bytes": len(conteudo),
            "conferencia": conferencia}


@router.get("/{tarefa_id}/saida")
def baixar_saida(
    tarefa_id: int,
    baixar: bool = False,
    db: Session = Depends(get_db),
    current_user: Usuario = Depends(get_current_user),
):
    """Devolve o documento anexado para entrega, para conferir antes de enviar."""
    import os
    from ..services import upload as up

    tarefa = _tarefa_no_escopo(db, current_user, tarefa_id)
    if not tarefa.saida_nome:
        raise HTTPException(status_code=404, detail="Nenhum documento anexado")
    caminho = up.caminho_do_anexo(tarefa.saida_nome)
    if not caminho:
        raise HTTPException(status_code=410, detail="O arquivo não está mais no armazenamento.")
    nome = up.nome_de_exibicao(tarefa.saida_nome)
    ext = os.path.splitext(nome)[1].lower()
    tipo = _INLINE.get(ext, "application/octet-stream")
    return FileResponse(caminho, media_type=tipo, filename=nome,
                        content_disposition_type="attachment" if (baixar or ext not in _INLINE) else "inline")


@router.get("/{tarefa_id}/envios")
def historico_envios(
    tarefa_id: int,
    db: Session = Depends(get_db),
    current_user: Usuario = Depends(get_current_user),
):
    """Toda vez que o documento saiu, com data, canal e destinatário."""
    from ..models import TarefaEnvio
    _tarefa_no_escopo(db, current_user, tarefa_id)
    envios = (db.query(TarefaEnvio).filter(TarefaEnvio.tarefa_id == tarefa_id)
              .order_by(TarefaEnvio.enviado_em.desc()).all())
    return [{"id": e.id, "arquivo": e.arquivo, "canal": e.canal, "endereco": e.endereco,
             "destinatario": e.destinatario, "sucesso": e.sucesso, "detalhe": e.detalhe,
             "enviado_em": e.enviado_em} for e in envios]


@router.get("/{tarefa_id}/acessos")
def historico_acessos(
    tarefa_id: int,
    db: Session = Depends(get_db),
    current_user: Usuario = Depends(get_current_user),
):
    """Cada batida no link do documento: quando, de onde, e se contou.

    O contador diz quantas vezes o cliente abriu; isto diz POR QUE ele diz
    isso. Sem esta lista, um número que parece errado vira adivinhação: foi o
    que aconteceu com o "2×" que era a prévia do WhatsApp somada ao clique.
    """
    from ..models import SaidaAcesso
    from ..services import upload as up

    _tarefa_no_escopo(db, current_user, tarefa_id)
    from ..models import TarefaEnvio
    linhas = (db.query(SaidaAcesso).filter(SaidaAcesso.tarefa_id == tarefa_id)
              .order_by(SaidaAcesso.id.desc()).limit(50).all())
    envios = {e.id: e for e in db.query(TarefaEnvio)
              .filter(TarefaEnvio.tarefa_id == tarefa_id).all()}
    saida = []
    for a in linhas:
        e = envios.get(a.envio_id)
        saida.append({"quando": a.quando, "ip": a.ip, "contado": bool(a.contado),
                      "robo": up.eh_robo(a.user_agent), "user_agent": a.user_agent,
                      # Quem abriu: vem do link exclusivo daquele destinatário.
                      # Link antigo, de antes do token por pessoa, não tem dono.
                      "quem": e.destinatario if e else None,
                      "endereco": e.endereco if e else None,
                      "canal": e.canal if e else None})
    return saida


@router.post("/{tarefa_id}/enviar-cliente")
async def enviar_ao_cliente(
    tarefa_id: int,
    ensaio: bool = False,
    db: Session = Depends(get_db),
    current_user: Usuario = Depends(require_perm("tarefas", "editar")),
):
    """Entrega o documento anexado ao cliente e conclui a tarefa.

    Vai para os contatos da EMPRESA e para os USUÁRIOS do tipo cliente ligados
    a ela, sem repetir endereço.

    A tarefa só é concluída se ALGUÉM recebeu. Concluir com todos os envios
    falhando registraria como entregue um documento que não chegou a ninguém,
    e o erro só apareceria quando o cliente reclamasse da multa.

    `ensaio=true` mostra a lista de destinatários sem enviar nada.
    """
    from ..services import entrega_cliente as ec

    tarefa = _tarefa_no_escopo(db, current_user, tarefa_id)
    # A regra de entrega mora em services/entrega_cliente.py desde 2026-09-19:
    # o e-validador envia a guia pelo mesmo caminho, e "só conclui se alguém
    # recebeu" fica escrita uma vez.
    try:
        return await ec.entregar_saida(db, tarefa, enviado_por=current_user.id,
                                       ensaio=ensaio, origem="tela")
    except ec.SemDocumento as e:
        raise HTTPException(status_code=400, detail=str(e))
    except ec.ArquivoSumiu as e:
        raise HTTPException(status_code=410, detail=str(e))
    except ec.SemDestinatario as e:
        raise HTTPException(status_code=400, detail=str(e))


class EntregaForaRequest(BaseModel):
    como: str = Field(min_length=1, max_length=500)


@router.post("/{tarefa_id}/entregue-fora")
def entregue_fora(
    tarefa_id: int,
    body: EntregaForaRequest,
    db: Session = Depends(get_db),
    current_user: Usuario = Depends(require_perm("tarefas", "editar")),
):
    """A guia foi ao cliente por fora do Tareffas: registra e conclui."""
    from ..services import entrega_cliente as ec
    tarefa = _tarefa_no_escopo(db, current_user, tarefa_id)
    try:
        return ec.registrar_entrega_fora(db, tarefa, current_user.id, body.como)
    except ec.EstadoInvalido as e:
        raise HTTPException(status_code=409, detail=str(e))
    except (ec.SemDocumento, ValueError) as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/copiar")
def copiar_tarefas(
    body: CopiarTarefasRequest,
    db: Session = Depends(get_db),
    current_user: Usuario = Depends(require_flag("copiar_tarefas"))
):
    if body.origem_empresa_id == body.destino_empresa_id:
        raise HTTPException(status_code=400, detail="Origem e destino devem ser empresas diferentes")

    destino = db.query(Empresa).filter(Empresa.id == body.destino_empresa_id).first()
    if not destino:
        raise HTTPException(status_code=404, detail="Empresa de destino não encontrada")

    if not destino.ativo or destino.bloqueado:
        raise HTTPException(status_code=400, detail="A empresa de destino está inativa ou bloqueada.")

    # Só o que quem copia alcança: sem o escopo, a flag abria a tarefa de
    # qualquer empresa para quem nem a enxerga na tela (2026-11-05).
    origem_tarefas = _aplicar_escopo(db.query(Tarefa), db, current_user).filter(
        Tarefa.empresa_id == body.origem_empresa_id,
        Tarefa.status.in_([StatusTarefa.PENDENTE, StatusTarefa.EM_ANDAMENTO])
    ).all()

    from ..services.gerador import copiar_para_empresa
    r = copiar_para_empresa(db, origem_tarefas, destino)
    return {"message": f"{r['copiadas']} tarefa(s) copiada(s), {r['puladas']} pulada(s).", **r}


class NaoSeAplicaRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    # O strip vem ANTES do min_length: sem ele, três espaços passavam e a
    # trilha ficava sem motivo (achado do verificador da fase 36).

    motivo: str = Field(min_length=3, max_length=500)


@router.post("/{tarefa_id}/nao-se-aplica", response_model=TarefaResponse)
def marcar_nao_se_aplica(
    tarefa_id: int,
    body: NaoSeAplicaRequest,
    request: Request,
    db: Session = Depends(get_db),
    current_user: Usuario = Depends(require_flag("alocar_obrigacao"))
):
    """A obrigação não se aplica a esta empresa: marca a tarefa e cria a exceção.

    Duas coisas de uma vez, e é por isso que a ação existe: a tarefa de HOJE sai
    das pendências, e a obrigação para de gerar essa tarefa para essa empresa
    nos meses seguintes. Fazer só a primeira deixaria o mesmo trabalho voltando
    todo mês; só a segunda deixaria a tarefa deste mês pendurada.

    A tarefa NÃO é apagada: vai para CANCELADA com motivo, autor e data, e fica
    no histórico. Quem decidiu tem nome, e a decisão tem volta pela lista de
    exceções no cadastro da obrigação."""
    db_tarefa = db.query(Tarefa).filter(Tarefa.id == tarefa_id).first()
    if not db_tarefa:
        _nao_encontrada(db, tarefa_id, existe=False)
    if not _no_escopo(db_tarefa, db, current_user):
        _nao_encontrada(db, tarefa_id, existe=True)
    if not db_tarefa.obrigacao_id:
        # Tarefa avulsa não veio de obrigação nenhuma, então não há regra para
        # ajustar. Recusar é mais honesto do que cancelar e não impedir nada.
        raise HTTPException(status_code=422,
                            detail="Esta tarefa não veio de uma obrigação, então não há "
                                   "regra para ajustar. Use a lixeira.")

    # A clicada é marcada mesmo que não esteja em aberto, como sempre foi; as
    # irmãs em aberto (outras competências da mesma obrigação e empresa) saem
    # por `aplicar_excecao`, a mesma que o Desvincular vai usar. Decisão do
    # usuário em 2026-09-18: a exceção vale para a obrigação inteira, e deixar
    # os outros meses pendurados era o "não acata" do print da Trops.
    from ..services.gerador import aplicar_excecao
    motivo = body.motivo.strip()
    clicada_mudou = db_tarefa.status != StatusTarefa.CANCELADA
    db_tarefa.status = StatusTarefa.CANCELADA
    db_tarefa.nao_se_aplica = True
    db_tarefa.nao_se_aplica_motivo = motivo
    db_tarefa.nao_se_aplica_por_id = current_user.id
    db_tarefa.nao_se_aplica_em = datetime.utcnow()
    db.flush()
    criada, irmas = aplicar_excecao(db, db_tarefa.obrigacao_id, db_tarefa.empresa_id,
                                    motivo, current_user.id)
    canceladas = int(clicada_mudou) + irmas
    db.commit()
    db.refresh(db_tarefa)
    # Aqui NASCE uma exceção, então o evento é o de criação. Saía como
    # `EXCLUSAO_REGISTRO_CRITICO`, e o nome errado não muda comportamento
    # nenhum: quebra o filtro, que é a única razão de o nome ser padronizado.
    # Quem procurasse exclusão achava esta criação, e a exclusão de verdade
    # (em `routes/obrigacoes.py`) não aparecia em busca nenhuma.
    # Só quando nasceu de fato: repetir a ação não cria exceção nenhuma.
    if criada:
        log_event("CRIACAO_REGISTRO_CRITICO", tabela="obrigacao_excecao", acao="criada",
                  obrigacao_id=db_tarefa.obrigacao_id, empresa_id=db_tarefa.empresa_id,
                  tarefa_id=db_tarefa.id, user_id=current_user.id, ip=ip_cliente(request))
    # E as tarefas mudaram de status em lote: uma linha, com a contagem.
    log_event("EDICAO_REGISTRO_CRITICO", tabela="tarefa", lote=True,
              acao="nao_se_aplica", canceladas=canceladas,
              obrigacao_id=db_tarefa.obrigacao_id, empresa_id=db_tarefa.empresa_id,
              tarefa_id=db_tarefa.id, user_id=current_user.id, ip=ip_cliente(request))
    return db_tarefa


@router.post("/{tarefa_id}/transferir", response_model=TarefaResponse)
def transferir_tarefa(
    tarefa_id: int,
    body: TransferirRequest,
    db: Session = Depends(get_db),
    current_user: Usuario = Depends(require_flag("transferir_tarefa"))
):
    """Troca o responsável, entre colaboradores. A empresa da tarefa não muda:
    decisão do usuário de 2026-11-05, e mover guia e histórico de cliente não existe."""
    # A flag sozinha não basta: o preset de gestor tem escopo `todas`, mas
    # o app permite reduzir isso por override, e aí um gestor de setor
    # transferia tarefa que nem enxerga na própria tela.
    db_tarefa = _tarefa_no_escopo(db, current_user, tarefa_id)

    novo_resp = db.query(Usuario).filter(Usuario.id == body.responsavel_id).first()
    if not novo_resp:
        raise HTTPException(status_code=404, detail="Novo responsável não encontrado")
    if eh_cliente(novo_resp) or not novo_resp.ativo or novo_resp.bloqueado:
        raise HTTPException(status_code=400,
                            detail="A transferência é só para colaborador ativo e sem bloqueio.")

    db_tarefa.responsaveis = [novo_resp]
    db_tarefa.responsavel_id = novo_resp.id
    db.commit()
    db.refresh(db_tarefa)
    return db_tarefa


@router.delete("/{tarefa_id}")
def delete_tarefa(
    tarefa_id: int,
    db: Session = Depends(get_db),
    current_user: Usuario = Depends(require_flag("dispensar_demanda"))
):
    db_tarefa = db.query(Tarefa).filter(Tarefa.id == tarefa_id).first()
    if not db_tarefa or not _no_escopo(db_tarefa, db, current_user):
        _nao_encontrada(db, tarefa_id, existe=db_tarefa is not None)

    # Dois passos, de propósito: a primeira vez CANCELA (reversível, e o
    # histórico fica); a segunda, numa tarefa já cancelada, EXCLUI de vez.
    # Antes só existia o primeiro passo, e tarefa cancelada não tinha saída --
    # a lixeira prometia excluir e cancelava de novo, para sempre.
    if db_tarefa.status == StatusTarefa.CANCELADA:
        from ..services import upload as up
        # Os nomes se leem ANTES do delete, e os arquivos saem DEPOIS do
        # commit: apagar primeiro deixaria a tarefa sem arquivo se o banco
        # recusasse a exclusão.
        arquivo, saida = db_tarefa.anexo_nome, db_tarefa.saida_nome
        compl = [c.arquivo for c in db_tarefa.complementares]
        compl += [r.arquivo for r in db_tarefa.recebidos]
        db_tarefa.responsaveis = []          # solta a associação antes
        db.delete(db_tarefa)
        db.commit()
        # Os dois arquivos saem do volume junto: sem a tarefa, ninguém mais os
        # acha. O documento de saída ficava para trás, e toda guia entregue ao
        # cliente virava órfã.
        removido = up.remover_arquivo(arquivo)
        removidos = int(removido) + up.remover_arquivos([saida] + compl)
        return {"message": "Tarefa excluída definitivamente.",
                "excluida": True, "anexo_removido": removido,
                "arquivos_removidos": removidos}

    db_tarefa.status = StatusTarefa.CANCELADA
    db.commit()
    return {"message": "Tarefa cancelada. Para excluir de vez, use a lixeira de novo.",
            "excluida": False}


class ExcluirCompetenciaBody(BaseModel):
    competencia: str  # "MM/AAAA"


@router.post("/excluir-competencia")
def excluir_tarefas_competencia(
    body: ExcluirCompetenciaBody,
    db: Session = Depends(get_db),
    current_user: Usuario = Depends(require_admin),
):
    """Apaga DE VEZ as tarefas geradas por obrigação (com obrigacao_id) da
    competência informada (MM/AAAA). É o desfazer do 'Gerar tarefas do mês', e
    depois dá para regerar limpo. Não toca em tarefas avulsas (criadas à mão)."""
    from ..services import upload as up
    comp = (body.competencia or "").strip()
    p = comp.split("/")
    valido = (len(p) == 2 and p[0].isdigit() and p[1].isdigit()
              and len(p[0]) == 2 and len(p[1]) == 4 and 1 <= int(p[0]) <= 12)
    if not valido:
        raise HTTPException(status_code=400, detail="Competência inválida (use MM/AAAA)")
    tarefas = (db.query(Tarefa)
               .filter(Tarefa.competencia == comp, Tarefa.obrigacao_id.isnot(None))
               .all())
    # A lista de arquivos se monta antes do delete, pelo mesmo motivo da
    # exclusão de uma tarefa só: depois do commit não há mais linha para
    # perguntar qual era o arquivo, e antes do commit ainda pode dar errado.
    arquivos = []
    n = 0
    for t in tarefas:
        arquivos.extend([t.anexo_nome, t.saida_nome] + [c.arquivo for c in t.complementares]
                        + [r.arquivo for r in t.recebidos])
        t.responsaveis = []
        db.delete(t)
        n += 1
    db.commit()
    # Isto aqui não existia: apagar um mês inteiro tirava as tarefas do banco e
    # deixava todo comprovante e toda guia no volume, sem nada apontando para
    # eles. Num volume que é crítico, e sem forma de achar depois.
    removidos = up.remover_arquivos(arquivos)
    return {"excluidas": n, "competencia": comp, "arquivos_removidos": removidos}
