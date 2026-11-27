"""Upload público de comprovante por tarefa.

O cliente recebe no alerta um link único (com token) por tarefa. Ao subir o
arquivo, a tarefa é baixada, como o token identifica exatamente a tarefa, não
depende do matcher do e-validador.
"""
import os
import re
import secrets
from datetime import datetime
from ..models import Tarefa, StatusTarefa
from . import validador

# Volume em produção (EasyPanel): defina UPLOAD_DIR=/app/data/uploads
UPLOAD_DIR = os.getenv("UPLOAD_DIR") or os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(__file__))), "data", "uploads")

EXT_OK = {".pdf", ".xlsx", ".xls", ".png", ".jpg", ".jpeg"}
MAX_BYTES = 15 * 1024 * 1024  # 15 MB


def get_or_create_token(db, tarefa: Tarefa) -> str:
    if not tarefa.upload_token:
        tarefa.upload_token = secrets.token_urlsafe(24)
        db.commit()
    return tarefa.upload_token


def link_publico(cfg: dict, tarefa: Tarefa, db) -> str:
    base = (cfg.get("public_url") or "").rstrip("/")
    return f"{base}/enviar/{get_or_create_token(db, tarefa)}"


def _seguro(nome: str) -> str:
    nome = os.path.basename(nome or "arquivo")
    return re.sub(r"[^A-Za-z0-9._-]", "_", nome)[:120] or "arquivo"


def remover_arquivo(nome: str) -> bool:
    """Apaga um comprovante do volume. Devolve se havia algo para apagar.

    Chamado quando a tarefa é excluída DE VEZ. Sem isso o arquivo fica no
    volume para sempre, sem nada no banco apontando para ele -- lixo que não dá
    nem para achar depois. `basename` impede que um nome guardado com ".." saia
    apagando fora da pasta.
    """
    if not nome:
        return False
    caminho = os.path.join(UPLOAD_DIR, os.path.basename(nome))
    try:
        if os.path.isfile(caminho):
            os.remove(caminho)
            return True
    except OSError:
        pass          # arquivo em uso ou permissão: a tarefa some do mesmo jeito
    return False


def remover_arquivos(nomes) -> int:
    """Tira do volume vários arquivos de uma vez. Devolve quantos saíram.

    Existe porque uma tarefa pode ter DOIS arquivos, em campos separados de
    propósito: `anexo_nome`, o comprovante que o cliente subiu, e `saida_nome`,
    o documento que o escritório entregou. A exclusão apagava só o primeiro, e
    toda guia já enviada virava arquivo órfão no volume. A exclusão por
    competência não apagava nenhum dos dois: um mês inteiro deixava centenas.

    Nome repetido ou vazio não conta duas vezes.
    """
    vistos, saidos = set(), 0
    for nome in nomes:
        if not nome or nome in vistos:
            continue
        vistos.add(nome)
        if remover_arquivo(nome):
            saidos += 1
    return saidos


def caminho_do_anexo(nome: str):
    """Caminho absoluto do comprovante no volume, ou None se não houver arquivo.

    `basename` antes de juntar: o nome vem do banco, mas um registro antigo ou
    adulterado com ".." leria arquivo fora da pasta de uploads. A checagem é
    barata e a consequência de não fazer é servir qualquer arquivo do container.
    """
    if not nome:
        return None
    caminho = os.path.join(UPLOAD_DIR, os.path.basename(nome))
    return caminho if os.path.isfile(caminho) else None


def nome_de_exibicao(nome: str) -> str:
    """O nome que o arquivo tinha quando foi enviado.

    No volume ele é guardado como "{token}_{arquivo}", e o token é a credencial
    do link público de envio. Devolvê-lo no cabeçalho do download vazaria por
    histórico do navegador e pasta de downloads, e aquele link, enquanto a
    tarefa existir, deixa qualquer um substituir o comprovante.
    """
    base = os.path.basename(nome or "")
    # Complementar é "compl_{id}_{sorteio}_{arquivo}", e o que o cliente manda
    # pelo link, desde 2026-11-27, "rec_{id}_{sorteio}_{arquivo}": três partes a descartar.
    if base.startswith(("compl_", "rec_")):
        partes = base.split("_", 3)
        return partes[3] if len(partes) == 4 else base
    # Documento de saída é "saida_{id}_{arquivo}": duas partes a descartar, não
    # uma. Cortar só a primeira deixaria o id da tarefa colado no nome.
    if base.startswith("saida_"):
        partes = base.split("_", 2)
        return partes[2] if len(partes) == 3 else base
    return base.split("_", 1)[1] if "_" in base else (base or "comprovante")


def salvar_recebido(tarefa_id: int, filename: str, conteudo: bytes) -> str:
    """Grava um arquivo que o cliente mandou pelo link (2026-11-27).

    O sorteio no nome deixa o cliente mandar dois "extrato.pdf" sem o segundo
    apagar o primeiro, e o token do link sai do nome do arquivo: ele é a
    credencial do envio, e o "_" que ele pode conter cortava errado o nome de
    exibição."""
    os.makedirs(UPLOAD_DIR, exist_ok=True)
    nome = f"rec_{tarefa_id}_{secrets.token_hex(4)}_{_seguro(filename)}"
    with open(os.path.join(UPLOAD_DIR, nome), "wb") as f:
        f.write(conteudo)
    return nome


def salvar_arquivo(token: str, filename: str, conteudo: bytes) -> str:
    os.makedirs(UPLOAD_DIR, exist_ok=True)
    nome = f"{token}_{_seguro(filename)}"
    with open(os.path.join(UPLOAD_DIR, nome), "wb") as f:
        f.write(conteudo)
    return nome


# Quem busca o link sem ser o cliente. O WhatsApp puxa a URL para montar a
# prévia da mensagem assim que ela é enviada -- antes de qualquer pessoa tocar
# nela --, e o mesmo vale para Telegram, Slack e afins.
ROBOS = ("whatsapp", "facebookexternalhit", "facebot", "telegrambot", "slackbot",
         "discordbot", "twitterbot", "linkedinbot", "skypeuripreview", "bingbot",
         "googlebot", "bot/", "crawler", "spider", "preview", "curl", "wget",
         "python-requests", "httpx", "axios")

# Duas requisições do mesmo lugar em segundos são a mesma abertura: visualizador
# de PDF pede o arquivo em partes, e recarregar a página é reflexo, não segunda
# consulta.
JANELA_MESMA_ABERTURA = 120   # segundos


def eh_robo(user_agent: str) -> bool:
    ua = (user_agent or "").lower()
    return any(marca in ua for marca in ROBOS)


def conta_como_abertura(user_agent: str, segundos_desde_o_ultimo) -> bool:
    """Esta requisição é uma abertura nova do cliente?

    Não conta robô, e não conta repetição do mesmo IP dentro da janela. O
    registro de auditoria guarda as duas assim mesmo -- o que se descarta é a
    CONTAGEM, porque "o cliente abriu 2 vezes" quando ele abriu uma faz duvidar
    do número inteiro.
    """
    if eh_robo(user_agent):
        return False
    if segundos_desde_o_ultimo is not None and segundos_desde_o_ultimo < JANELA_MESMA_ABERTURA:
        return False
    return True


def token_saida(db, tarefa) -> str:
    """Token do link público do documento de saída, criando se não houver."""
    if not tarefa.saida_token:
        tarefa.saida_token = secrets.token_urlsafe(24)
        db.commit()
    return tarefa.saida_token


def link_saida(cfg: dict, tarefa, db) -> str:
    base = (cfg.get("public_url") or "").rstrip("/")
    return f"{base}/api/publico/baixar/{token_saida(db, tarefa)}"


def salvar_saida(tarefa_id: int, filename: str, conteudo: bytes) -> str:
    """Guarda o documento que o escritório vai ENTREGAR ao cliente.

    Prefixo "saida_" no nome para o arquivo se distinguir do comprovante que o
    cliente sobe, que fica na mesma pasta. Olhar o volume e não saber o que
    entra e o que sai é o tipo de coisa que só atrapalha no dia da urgência.
    """
    os.makedirs(UPLOAD_DIR, exist_ok=True)
    nome = f"saida_{tarefa_id}_{_seguro(filename)}"
    with open(os.path.join(UPLOAD_DIR, nome), "wb") as f:
        f.write(conteudo)
    return nome


def salvar_complementar(db, tarefa, filename: str, conteudo: bytes):
    """Guarda um documento que vai ao cliente junto da guia da tarefa.

    O sorteio no nome deixa dois complementares de mesmo nome (dois
    "relatorio.pdf") existirem lado a lado, em vez de um apagar o outro.
    """
    from ..models import TarefaComplementar
    os.makedirs(UPLOAD_DIR, exist_ok=True)
    nome = f"compl_{tarefa.id}_{secrets.token_hex(4)}_{_seguro(filename)}"
    with open(os.path.join(UPLOAD_DIR, nome), "wb") as f:
        f.write(conteudo)
    c = TarefaComplementar(tarefa_id=tarefa.id, arquivo=nome)
    db.add(c)
    db.flush()
    return c


def limpar_complementares(db, tarefa) -> int:
    """Tira os complementares da tarefa, do banco e do volume."""
    from ..models import TarefaComplementar
    antigos = db.query(TarefaComplementar).filter(TarefaComplementar.tarefa_id == tarefa.id).all()
    nomes = [c.arquivo for c in antigos]
    for c in antigos:
        db.delete(c)
    db.flush()
    db.expire(tarefa, ["complementares"])
    return remover_arquivos(nomes)


def trocar_saida(db, tarefa, filename: str, conteudo: bytes) -> str:
    """Grava o documento de SAÍDA da tarefa, trocando o anterior se houver.

    Usada pela rota de anexar e pelo e-validador (2026-09-19): uma regra só
    para "guia nova no lugar da velha".
    """
    # Trocar o documento apaga o anterior: guia retificada substitui a errada, e
    # deixar as duas no volume só cria dúvida sobre qual é a boa.
    trocou = bool(tarefa.saida_nome)
    if tarefa.saida_nome:
        remover_arquivo(tarefa.saida_nome)
    # Guia nova leva os complementares da antiga junto: eles acompanhavam a
    # guia que saiu de cena. Os da guia nova entram depois desta chamada.
    limpar_complementares(db, tarefa)
    tarefa.saida_nome = salvar_saida(tarefa.id, filename, conteudo)
    if trocou:
        # Token novo REVOGA o link já enviado. Sem isso, a guia retificada
        # entraria no lugar da errada e o link antigo passaria a servir o
        # arquivo novo sem ninguém saber que mudou -- ou pior, se o nome fosse
        # outro, continuaria apontando para o que foi apagado.
        # O contador zera junto: baixaram o documento ANTERIOR, e somar os dois
        # faria a tela dizer que o cliente já pegou a guia certa.
        tarefa.saida_token = None
        tarefa.saida_downloads = 0
        tarefa.saida_baixada_em = None
        # Os links já enviados morrem junto. Sem isso, quem tem o link antigo
        # continuaria baixando, e agora baixaria a guia NOVA sem saber que
        # mudou, que é pior do que receber um link quebrado.
        from ..models import TarefaEnvio
        for e in db.query(TarefaEnvio).filter(TarefaEnvio.tarefa_id == tarefa.id).all():
            e.token = None
    return tarefa.saida_nome


def ler_arquivo_salvo(nome: str) -> bytes:
    """Conteúdo de um arquivo do volume. Levanta se não existir."""
    caminho = caminho_do_anexo(nome)
    if not caminho:
        raise FileNotFoundError(nome)
    with open(caminho, "rb") as f:
        return f.read()


MAX_ARQUIVOS = 20   # por tarefa, somando o comprovante e os extras


class EnvioFechado(Exception):
    """O cliente já disse que terminou: a página não aceita mais nada."""


def arquivos_recebidos(tarefa: Tarefa) -> list:
    """O comprovante (id 0) e os extras, na ordem em que chegaram."""
    lista = []
    if tarefa.anexo_nome:
        lista.append({"id": 0, "arquivo": tarefa.anexo_nome,
                      "nome": nome_de_exibicao(tarefa.anexo_nome)})
    for r in tarefa.recebidos:
        lista.append({"id": r.id, "arquivo": r.arquivo, "nome": nome_de_exibicao(r.arquivo)})
    return lista


def receber_arquivo(db, tarefa: Tarefa, filename: str, conteudo: bytes) -> dict:
    """Guarda um arquivo do cliente SEM concluir a tarefa (2026-11-27).

    O primeiro vira o comprovante, e é dele que se tenta ler protocolo e data
    de entrega. Os outros vão para `tarefa_recebidos`. Quem conclui é o
    "Terminei de enviar" (`concluir_envio`) ou a equipe."""
    from ..models import TarefaRecebido
    if tarefa.status == StatusTarefa.CONCLUIDA:
        raise EnvioFechado()
    if len(arquivos_recebidos(tarefa)) >= MAX_ARQUIVOS:
        raise ValueError(f"Limite de {MAX_ARQUIVOS} arquivos por envio.")
    guardado = salvar_recebido(tarefa.id, filename, conteudo)
    if not tarefa.anexo_nome:
        tarefa.anexo_nome = guardado
        try:
            dados = validador.extrair_dados(validador.ler_arquivo(filename, conteudo))
            tarefa.protocolo_entrega = dados.get("protocolo")
            tarefa.data_entrega = dados.get("data_entrega")
        except Exception:
            pass  # imagem/planilha sem texto, segue só com o arquivo
    else:
        db.add(TarefaRecebido(tarefa_id=tarefa.id, arquivo=guardado))
    db.commit()
    db.refresh(tarefa)
    return {"arquivos": [{"id": a["id"], "nome": a["nome"]} for a in arquivos_recebidos(tarefa)]}


def tirar_arquivo(db, tarefa: Tarefa, arquivo_id: int) -> bool:
    """Tira um arquivo que o cliente mandou, enquanto ele não terminou.

    Tirar o comprovante (id 0) promove o primeiro extra, para a tarefa não
    ficar com extras e sem comprovante. Devolve se achou o arquivo."""
    if tarefa.status == StatusTarefa.CONCLUIDA:
        raise EnvioFechado()
    if arquivo_id == 0:
        if not tarefa.anexo_nome:
            return False
        remover_arquivo(tarefa.anexo_nome)
        proximo = tarefa.recebidos[0] if tarefa.recebidos else None
        tarefa.anexo_nome = proximo.arquivo if proximo else None
        tarefa.protocolo_entrega = None
        tarefa.data_entrega = None
        if proximo:
            db.delete(proximo)
    else:
        alvo = next((r for r in tarefa.recebidos if r.id == arquivo_id), None)
        if not alvo:
            return False
        remover_arquivo(alvo.arquivo)
        db.delete(alvo)
    db.commit()
    return True


def concluir_envio(db, tarefa: Tarefa) -> None:
    """O "Terminei de enviar": conclui a tarefa com o que chegou."""
    if not tarefa.anexo_nome:
        raise ValueError("Envie pelo menos um arquivo antes de terminar.")
    tarefa.data_entrega = tarefa.data_entrega or datetime.utcnow()
    tarefa.status = StatusTarefa.CONCLUIDA
    tarefa.data_conclusao = datetime.utcnow()
    db.commit()


def limpar_recebidos(db, tarefa: Tarefa) -> int:
    """Tira do volume e do banco os arquivos extras do cliente."""
    nomes = [r.arquivo for r in tarefa.recebidos]
    for r in list(tarefa.recebidos):
        db.delete(r)
    return remover_arquivos(nomes)
