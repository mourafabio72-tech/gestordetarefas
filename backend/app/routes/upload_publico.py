"""Endpoints PÚBLICOS (sem login) de envio de comprovante por token.
O token é único por tarefa e não expõe dados sensíveis além do necessário
para o cliente entender o que enviar."""
import os
from datetime import datetime
from fastapi import APIRouter, BackgroundTasks, Depends, UploadFile, File, HTTPException, Request
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session
from ..database import get_db
from ..models import Tarefa, Empresa, Obrigacao, StatusTarefa, SaidaAcesso, TarefaEnvio
from ..services import upload as up
from ..services import hub_recebidos

router = APIRouter(prefix="/publico", tags=["publico"])


def _tarefa_por_token(db: Session, token: str) -> Tarefa:
    t = db.query(Tarefa).filter(Tarefa.upload_token == token).first()
    # Token de tarefa que não é "receber" (emitido antes de 2026-09-15) recebe
    # a MESMA resposta de token inexistente: dizer outra coisa contaria a quem
    # tem o link que a tarefa existe. O download da guia não passa por aqui.
    if not t or t.sentido != "receber":
        raise HTTPException(status_code=404, detail="Link inválido ou expirado.")
    if t.empresa and t.empresa.bloqueado:
        raise HTTPException(status_code=403, detail="Envio indisponível.")
    return t


@router.get("/tarefa/{token}")
def contexto(token: str, db: Session = Depends(get_db)):
    t = _tarefa_por_token(db, token)
    obrig = db.query(Obrigacao).filter(Obrigacao.id == t.obrigacao_id).first() if t.obrigacao_id else None
    return {
        "titulo": t.titulo,
        "empresa": t.empresa.razao_social if t.empresa else None,
        "obrigacao": obrig.nome if obrig else None,
        "competencia": t.competencia,
        "prazo": t.data_prazo.isoformat() if t.data_prazo else None,
        "ja_enviado": t.status == StatusTarefa.CONCLUIDA,
        # O nome no volume não sai mais daqui: só o que o cliente reconhece.
        "arquivos": [{"id": a["id"], "nome": a["nome"]} for a in up.arquivos_recebidos(t)],
        "max_arquivos": up.MAX_ARQUIVOS,
    }


@router.post("/tarefa/{token}")
async def enviar(token: str, arquivo: UploadFile = File(...), db: Session = Depends(get_db)):
    t = _tarefa_por_token(db, token)
    ext = os.path.splitext((arquivo.filename or "").lower())[1]
    if ext not in up.EXT_OK:
        raise HTTPException(status_code=422, detail="Formato não aceito. Envie PDF, Excel ou imagem.")
    conteudo = await arquivo.read()
    if not conteudo:
        raise HTTPException(status_code=422, detail="Arquivo vazio.")
    if len(conteudo) > up.MAX_BYTES:
        raise HTTPException(status_code=413, detail="Arquivo grande demais (máx. 15 MB).")
    # Cada envio guarda e NÃO conclui (2026-11-27): quem conclui é o
    # "Terminei de enviar". Antes o primeiro arquivo fechava a página.
    try:
        res = up.receber_arquivo(db, t, arquivo.filename, conteudo)
    except up.EnvioFechado:
        raise HTTPException(status_code=409, detail="Este envio já foi encerrado.")
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))
    return {"ok": True, **res}


@router.delete("/tarefa/{token}/arquivo/{arquivo_id}")
def tirar(token: str, arquivo_id: int, db: Session = Depends(get_db)):
    """O cliente tira um arquivo que mandou errado, antes de terminar. Só os
    arquivos DESTA tarefa: o id de outra cai no mesmo 404 de inexistente."""
    t = _tarefa_por_token(db, token)
    try:
        achou = up.tirar_arquivo(db, t, arquivo_id)
    except up.EnvioFechado:
        raise HTTPException(status_code=409, detail="Este envio já foi encerrado.")
    if not achou:
        raise HTTPException(status_code=404, detail="Arquivo não encontrado.")
    db.refresh(t)
    return {"ok": True, "arquivos": [{"id": a["id"], "nome": a["nome"]} for a in up.arquivos_recebidos(t)]}


@router.post("/tarefa/{token}/concluir")
def concluir(token: str, tarefas_fundo: BackgroundTasks, db: Session = Depends(get_db)):
    """"Terminei de enviar": conclui a tarefa com os arquivos que chegaram e põe os
    arquivos na fila do Hub (Recebidos do cliente). A baixa já está gravada antes da
    fila: o Hub fora do ar nunca impede a conclusão."""
    t = _tarefa_por_token(db, token)
    if t.status == StatusTarefa.CONCLUIDA:
        raise HTTPException(status_code=409, detail="Este envio já foi encerrado.")
    try:
        up.concluir_envio(db, t)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))
    try:
        hub_recebidos.marcar(db, t)
        if hub_recebidos.configurado():
            tarefas_fundo.add_task(hub_recebidos.enviar_por_id, t.id)
    except Exception as e:  # a fila do Hub não desfaz a baixa, mas avisa no log
        db.rollback()
        from ..seguranca import log_event
        log_event("HUB_RECEBIDOS_FILA_FALHOU", level="ERROR", tarefa_id=t.id, erro=type(e).__name__)
    return {"ok": True}


# Tipos que o navegador abre sem baixar. PDF é o caso de 90% das guias, e abrir
# na hora é o que o cliente espera de um link no WhatsApp.
_ABRE_NO_NAVEGADOR = {".pdf": "application/pdf", ".png": "image/png",
                      ".jpg": "image/jpeg", ".jpeg": "image/jpeg"}


def _saida_por_token(db: Session, token: str):
    """(envio, tarefa) do link de entrega, ou 404.

    O token pode ser de um DESTINATÁRIO (o normal, desde que cada um passou a
    receber o seu) ou da tarefa (links emitidos antes disso). Procurar nos
    dois mantém de pé a guia que já está na mão do cliente.
    """
    envio = db.query(TarefaEnvio).filter(TarefaEnvio.token == token).first()
    tarefa = (db.query(Tarefa).filter(Tarefa.id == envio.tarefa_id).first() if envio
              else db.query(Tarefa).filter(Tarefa.saida_token == token).first())
    if not tarefa or not tarefa.saida_nome:
        raise HTTPException(status_code=404, detail="Documento não encontrado ou link expirado.")
    return envio, tarefa


def _registrar_acesso(db: Session, request: Request, tarefa, envio, complementar_id=None) -> None:
    """Registra a batida no link ANTES de servir: se o download falhar no meio,
    o acesso aconteceu do mesmo jeito, e é o acesso que se quer saber."""
    ip = (request.headers.get("x-forwarded-for") or "").split(",")[0].strip() \
        or (request.client.host if request.client else "")
    ua = (request.headers.get("user-agent") or "")[:300]

    # Quanto faz desde a última vez que ESTE ip pegou ESTE documento. O
    # WhatsApp busca o link para montar a prévia antes de alguém clicar, e o
    # visualizador de PDF pede o arquivo em partes: as duas coisas inflavam o
    # contador e faziam "abriu 2×" onde houve uma abertura só.
    # Só acessos que CONTARAM entram na janela. Sem este filtro, a prévia do
    # WhatsApp (que chega segundos antes) engoliria a primeira abertura de
    # verdade sempre que as duas saíssem do mesmo IP, como acontece numa rede
    # corporativa. A janela é por ARQUIVO: baixar o complementar logo depois
    # da guia não engole nenhum dos dois.
    ultimo = (db.query(SaidaAcesso)
              .filter(SaidaAcesso.tarefa_id == tarefa.id, SaidaAcesso.ip == ip[:60],
                      SaidaAcesso.contado == True,
                      SaidaAcesso.complementar_id == complementar_id
                      if complementar_id is not None else SaidaAcesso.complementar_id.is_(None))
              .order_by(SaidaAcesso.id.desc()).first())
    segundos = None
    if ultimo is not None and ultimo.quando is not None:
        agora = datetime.now(ultimo.quando.tzinfo) if ultimo.quando.tzinfo else datetime.utcnow()
        segundos = (agora - ultimo.quando).total_seconds()

    conta = up.conta_como_abertura(ua, segundos)
    db.add(SaidaAcesso(tarefa_id=tarefa.id, envio_id=envio.id if envio else None,
                       ip=ip[:60], user_agent=ua, contado=conta,
                       complementar_id=complementar_id))
    # O contador da tarefa é da GUIA: é ele que responde "o cliente pegou?".
    if conta and complementar_id is None:
        tarefa.saida_downloads = (tarefa.saida_downloads or 0) + 1
        tarefa.saida_baixada_em = datetime.utcnow()
    db.commit()


def _servir(caminho: str, nome: str):
    ext = os.path.splitext(nome)[1].lower()
    tipo = _ABRE_NO_NAVEGADOR.get(ext, "application/octet-stream")
    return FileResponse(caminho, media_type=tipo, filename=nome,
                        content_disposition_type="inline" if ext in _ABRE_NO_NAVEGADOR else "attachment")


@router.get("/baixar/{token}")
def baixar_documento(
    token: str,
    request: Request,
    db: Session = Depends(get_db),
):
    """Entrega ao CLIENTE o documento da tarefa, pelo link que ele recebeu.

    Sem login: quem tem o link entra, como no envio de comprovante. O token é
    de 24 bytes e vale por tarefa, e trocar o documento gera token novo, o que
    invalida o link anterior. É assim que uma guia retificada tira a errada de
    circulação em vez de deixar as duas valendo.

    Cada acesso é registrado, e é isto que responde a pergunta do fim do mês:
    quais clientes ainda não pegaram a guia. Um anexo de e-mail sai do nosso
    alcance no instante do envio; um link é uma requisição aqui.
    """
    envio, tarefa = _saida_por_token(db, token)
    caminho = up.caminho_do_anexo(tarefa.saida_nome)
    if not caminho:
        raise HTTPException(status_code=410, detail="O arquivo não está mais disponível.")
    _registrar_acesso(db, request, tarefa, envio)
    return _servir(caminho, up.nome_de_exibicao(tarefa.saida_nome))


@router.get("/baixar/{token}/complementar/{complementar_id}")
def baixar_complementar(
    token: str,
    complementar_id: int,
    request: Request,
    db: Session = Depends(get_db),
):
    """Um documento complementar, pelo mesmo link da guia (2026-10-28).

    O id só vale DENTRO da tarefa do token: com o link de um cliente não se
    alcança o complementar de outro trocando o número.
    """
    envio, tarefa = _saida_por_token(db, token)
    c = next((c for c in tarefa.complementares if c.id == complementar_id), None)
    if not c:
        raise HTTPException(status_code=404, detail="Documento não encontrado ou link expirado.")
    caminho = up.caminho_do_anexo(c.arquivo)
    if not caminho:
        raise HTTPException(status_code=410, detail="O arquivo não está mais disponível.")
    _registrar_acesso(db, request, tarefa, envio, complementar_id=c.id)
    return _servir(caminho, up.nome_de_exibicao(c.arquivo))


@router.get("/documentos/{token}")
def documentos_do_link(token: str, db: Session = Depends(get_db)):
    """O que a página do cliente lista: a guia e os complementares.

    Só o necessário para o cliente reconhecer o que baixa. Abrir a página não
    conta como acesso: quem conta é cada download.
    """
    from ..services.entrega_cliente import _competencia_por_extenso
    from ..services.razao_social import formatar as formatar_razao
    _envio, tarefa = _saida_por_token(db, token)
    obr = tarefa.obrigacao
    nome = ((obr.mininome or "").strip() or obr.nome) if obr else tarefa.titulo
    base = f"/api/publico/baixar/{token}"
    arquivos = [{"nome": up.nome_de_exibicao(tarefa.saida_nome), "tipo": "guia", "url": base}]
    arquivos += [{"nome": up.nome_de_exibicao(c.arquivo), "tipo": "complementar",
                  "url": f"{base}/complementar/{c.id}"} for c in tarefa.complementares]
    return {
        "empresa": formatar_razao(tarefa.empresa.razao_social) if tarefa.empresa else None,
        "guia": nome,
        "competencia": _competencia_por_extenso(tarefa.competencia),
        "vencimento": tarefa.data_vencimento.strftime("%d/%m/%Y") if tarefa.data_vencimento else None,
        "arquivos": arquivos,
    }
