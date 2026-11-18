"""seguranca.py: IP de quem chamou, log de evento e contagem de tentativas.

Três coisas que toda porta de entrada precisa e que este projeto não tinha:
saber de onde veio o pedido, deixar rastro em formato que uma ferramenta lê, e
contar quantas vezes o mesmo IP errou antes de deixar tentar de novo.

O que NUNCA entra em log aqui: o bilhete, o JWT, a senha. O que entra é quem
tentou, de onde, e o que aconteceu.
"""

from __future__ import annotations  # produção é 3.12, a máquina local é 3.9

import contextvars
import json
import sys
import uuid
from datetime import datetime, timedelta

from sqlalchemy.orm import Session

from .models import LoginTentativa, Usuario

# Mesmos parâmetros da nota de força bruta da vault. Ficam aqui, e não na tabela
# `configuracoes`, porque valor de segurança que só se muda com deploy é um
# problema menor do que valor de segurança que qualquer um afrouxa pela tela.
MAX_TENTATIVAS = 5
JANELA_MINUTOS = 15

# Rastro de tentativa é insumo de investigação, não arquivo permanente.
RETENCAO_TENTATIVAS_DIAS = 30

# Quantos saltos NOSSOS anexam o próprio IP em `X-Forwarded-For` depois que o
# cliente já foi identificado. Aqui é 1: o nginx do frontend faz proxy de /api
# com `$proxy_add_x_forwarded_for` e acrescenta o IP do Traefik do EasyPanel.
# Mudar a topologia (tirar o nginx, pôr um CDN na frente) muda este número, e
# errar aqui não quebra nada visível: só faz o limite por IP contar o alvo errado.
PROXIES_ANEXADOS = 1


def ip_cliente(request) -> str:
    """IP de quem chamou, atrás do nginx e do proxy do EasyPanel.

    Lê a lista de trás para frente, e não do começo. O começo é território do
    cliente: quem quiser escapar do limite por IP manda `X-Forwarded-For: 1.2.3.4`
    e ganha um IP novo a cada tentativa, porque o nginx ANEXA à lista em vez de
    substituir. O fim da lista é escrito pelos nossos proxies, um por salto, e é
    a única parte que o cliente não consegue forjar.
    """
    encaminhado = (request.headers.get("x-forwarded-for") or "").strip()
    if encaminhado:
        partes = [p.strip() for p in encaminhado.split(",") if p.strip()]
        if len(partes) > PROXIES_ANEXADOS:
            return partes[-(PROXIES_ANEXADOS + 1)][:45]
        if partes:
            return partes[0][:45]
    return (request.client.host if request.client else "")[:45]


# Contexto do request, carregado por `contextvars` da biblioteca padrão. É o que
# leva `request_id`, rota e usuário até o `log_event` sem passar o `request` como
# parâmetro por todos os chamadores dele: uma guarda na função compartilhada é um
# diff menor do que uma guarda em cada chamador. Fora de request (o scheduler,
# uma migração) os três valem `None`, e a linha sai com os campos em `null` em
# vez de sair sem eles.
_request_id: contextvars.ContextVar = contextvars.ContextVar(
    "request_id", default=None)
_rota: contextvars.ContextVar = contextvars.ContextVar("rota", default=None)
_usuario: contextvars.ContextVar = contextvars.ContextVar(
    "usuario", default=None)


def abrir_contexto(request) -> str:
    """Abre o contexto de um request e devolve o `request_id` gerado.

    Os 16 hexadecimais são os da nota de logging da vault. Não é identificador
    de segurança, é chave de correlação: serve para juntar as linhas de um mesmo
    pedido quando alguém reclama de um horário.
    """
    request_id = uuid.uuid4().hex[:16]
    _request_id.set(request_id)
    # O mesmo id tambem no `state`, que vive no `scope` e por isso atravessa a
    # fronteira de task: o tratador de erro global do app roda em contexto
    # ancestral, onde a contextvar acima ja nao existe. Os dois convivem, e o
    # `log_event` continua lendo do contexto, sem depender de quem chama.
    request.state.request_id = request_id
    _rota.set((request.url.path, request.method, ip_cliente(request)))
    _usuario.set(None)
    return request_id


def registrar_usuario(usuario_id, request=None) -> None:
    """Grava quem é o usuário do request em curso, no contexto e no `state`.

    Chamado da dependência de autenticação, que é o único ponto do app onde o
    usuário existe, e das três rotas de entrada, onde ele passa a existir antes
    de haver token.

    O `state` entra pelo mesmo motivo do `request_id`: o tratador de erro global
    roda em contexto ancestral ao da task do request, e lá a contextvar abaixo
    já não existe. Sem isso a linha `ERRO_NAO_TRATADO` sai com `user_id` nulo
    justamente quando alguém autenticado derruba a rota, que é a hora em que
    saber quem era importa mais.
    """
    _usuario.set(usuario_id)
    if request is not None:
        request.state.user_id = usuario_id


def log_event(event: str, level: str = "INFO", **campos) -> None:
    """Uma linha JSON por evento, no stdout que o EasyPanel captura.

    Os oito campos obrigatórios da `Padrao_Logging_Estruturado` saem em toda
    linha, na ordem da tabela dela. Os cinco que dependem do request entram por
    `setdefault`: chamador que manda o campo continua mandando o dele.
    """
    path, method, ip = _rota.get() or (None, None, None)
    campos.setdefault("user_id", _usuario.get())
    campos.setdefault("ip", ip)
    campos.setdefault("request_id", _request_id.get())
    campos.setdefault("path", path)
    campos.setdefault("method", method)

    linha = {
        "timestamp": datetime.now().astimezone().isoformat(),
        "level": level,
        "event": event,
    }
    for campo in ("user_id", "ip", "request_id", "path", "method"):
        linha[campo] = campos.pop(campo)
    linha.update(campos)
    # `default=str` porque o logger NAO pode derrubar quem ele registra. Sem
    # ele, um campo extra que o JSON nao serializa levanta TypeError dentro da
    # guarda que chamou, e a recusa vira 500. Nas rotas de IDOR isso e pior do
    # que um erro qualquer: id inexistente nao chama o logger e segue 404, id
    # de outro dono estoura e vira 500, e o STATUS passa a dizer se o recurso
    # existe, que e o oraculo que o `_nao_encontrada` existe para fechar.
    # Convertendo em texto, a linha sai inteira em vez de sumir.
    try:
        print(json.dumps(linha, ensure_ascii=False, default=str),
              file=sys.stdout, flush=True)
    except Exception as erro:
        # Rede final, e ela NAO engole: `except: pass` e anti-padrao nomeado na
        # propria nota de logging. Se nem a linha degradada sair, o servidor
        # ainda fica sabendo, pelo stderr, qual evento se perdeu e por que.
        print(f"FALHA_AO_LOGAR event={event} erro={erro!r}",
              file=sys.stderr, flush=True)


def registrar_tentativa(db: Session, email: str, ip: str, sucesso: bool,
                        origem: str = "sso") -> None:
    """Toda tentativa, sucesso ou falha, deixa linha. Sem exceção."""
    db.add(LoginTentativa(
        email=(email or "")[:200],
        ip=(ip or "")[:45],
        origem=origem,
        sucesso=bool(sucesso),
    ))
    db.commit()


def marcar_acesso(db: Session, usuario_id: int) -> None:
    """Grava a hora da entrada com sucesso em `usuarios.ultimo_acesso`.

    UPDATE direto, e `updated_at` reescrito com ele mesmo: entrar não é editar
    o cadastro, e o `onupdate` faria parecer que alguém mexeu na ficha."""
    db.query(Usuario).filter(Usuario.id == usuario_id).update(
        {Usuario.ultimo_acesso: datetime.utcnow(), Usuario.updated_at: Usuario.updated_at},
        synchronize_session=False)
    db.commit()


def falhas_recentes(db: Session, email: str, ip: str,
                    origem: str = "sso") -> int:
    """Conta falhas da janela por e-mail OU IP, como manda a nota da vault.

    O `origem` separa a conta do SSO da conta do login por senha: quem errou a
    senha cinco vezes não deveria ficar impedido de entrar pelo caminho do Hub,
    que é outra credencial.
    """
    corte = datetime.utcnow() - timedelta(minutes=JANELA_MINUTOS)
    q = db.query(LoginTentativa).filter(
        LoginTentativa.sucesso.is_(False),
        LoginTentativa.origem == origem,
        LoginTentativa.criado_em > corte,
    )
    alvo = []
    if email:
        alvo.append(LoginTentativa.email == email)
    if ip:
        alvo.append(LoginTentativa.ip == ip)
    if not alvo:
        return 0
    from sqlalchemy import or_
    return q.filter(or_(*alvo)).count()


# Cabeçalhos que toda resposta leva, na lista da nota de segurança da vault.
# A CSP é a da API, e não a do site: resposta de API é JSON e não carrega script,
# estilo nem imagem, então o certo aqui é `default-src 'none'`. A CSP do que o
# usuário vê no navegador é outra, e vive no nginx que serve o React.
HEADERS_SEGURANCA = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "SAMEORIGIN",
    "Referrer-Policy": "strict-origin-when-cross-origin",
    "Strict-Transport-Security": "max-age=31536000; includeSubDomains",
    "Permissions-Policy": "geolocation=(), microphone=(), camera=()",
    "Content-Security-Policy": "default-src 'none'; frame-ancestors 'none'; base-uri 'none'",
}

# A documentação interativa carrega script e estilo de CDN, então a CSP acima a
# quebraria. Estes caminhos ficam de fora dela e recebem os outros cabeçalhos
# normalmente. Se o /docs vier a ser desligado em produção, esta exceção some.
PATHS_SEM_CSP = ("/docs", "/redoc", "/openapi.json")


def aplicar_headers(response, path: str = ""):
    """Escreve os cabeçalhos de segurança na resposta, sem sobrescrever o que
    a própria rota já tenha definido de propósito."""
    for nome, valor in HEADERS_SEGURANCA.items():
        if nome == "Content-Security-Policy" and path.startswith(PATHS_SEM_CSP):
            continue
        response.headers.setdefault(nome, valor)
    return response


def limpar_tentativas_antigas(db: Session) -> int:
    """Apaga rastro que passou da retenção. Devolve quantas linhas saíram."""
    corte = datetime.utcnow() - timedelta(days=RETENCAO_TENTATIVAS_DIAS)
    n = db.query(LoginTentativa).filter(LoginTentativa.criado_em < corte).delete()
    db.commit()
    return n
