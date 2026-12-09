"""Cobrança por e-mail ao CLIENTE do documento que ele ainda não mandou (2026-12-08).

O que se cobra é o mesmo que o Painel chama de "Aguardando cliente": tarefa em
aberto, de obrigação que RECEBE documento e exige documento, ainda sem anexo.
Nada além disso: tarefa que depende só da equipe não é assunto do cliente.

UM e-mail por empresa, com todas as pendências dela e o link de envio de cada
uma, e nunca um por tarefa: dez e-mails no mesmo dia fazem o cliente parar de
ler. Destino: os e-mails da ficha da empresa e os dos usuários-cliente dela,
nunca um endereço vindo do pedido.

Duas portas, a mesma função:
  · o botão "Cobrar por e-mail" (manual, com prévia de quem recebe);
  · a régua diária, DESLIGADA por padrão porque ligada sem querer manda e-mail
    para cliente real. Ela cobra a empresa quando alguma pendência está a N dias
    do prazo, vence hoje, ou está atrasada (a cada M dias), e no máximo uma vez
    por empresa por dia, contando também a cobrança manual do mesmo dia.

O registro fica na tarefa (`cobrado_em`, `cobrancas`), e não na memória: o
teto de um por dia tem que sobreviver ao reinício do container.
"""
import html as html_mod
from datetime import datetime, date

from sqlalchemy.orm import Session

from ..models import Tarefa, Empresa, StatusTarefa
from ..seguranca import log_event
from . import config as cfgmod
from .email import send_email
from .entrega_cliente import _competencia_por_extenso, _logo, _COR
from .razao_social import formatar as formatar_razao

ABERTAS = (StatusTarefa.PENDENTE, StatusTarefa.EM_ANDAMENTO, StatusTarefa.ATRASADA)

try:
    from zoneinfo import ZoneInfo
    _TZ = ZoneInfo("America/Sao_Paulo")
except Exception:  # pragma: no cover
    _TZ = None


def hoje_local() -> date:
    return datetime.now(_TZ).date() if _TZ else date.today()


def _dia(dt):
    """Data (sem hora) de um campo que pode vir aware (Postgres) ou naive (SQLite)."""
    if dt is None:
        return None
    if _TZ and getattr(dt, "tzinfo", None) is not None:
        dt = dt.astimezone(_TZ)
    return dt.date() if isinstance(dt, datetime) else dt


def prazo_do_cliente(t):
    """Até quando o documento precisa chegar: o prazo interno, senão o vencimento."""
    return _dia(t.data_prazo) or _dia(t.data_vencimento)


def do_setor_cliente(t) -> bool:
    """A obrigação (ou, sem ela, a tarefa) é do setor Cliente: o que o cliente
    entrega ao escritório (extratos, comprovantes). Comparado sem acento e sem
    maiúscula, pelo nome, porque o setor é cadastro editável."""
    from .razao_social import chave
    setor = getattr(t.obrigacao, "setor", None) or t.setor
    return bool(setor) and chave(setor.nome) == "cliente"


def aguardando_cliente(t) -> bool:
    """Tarefa em aberto, de receber, sem anexo, de obrigação do setor Cliente.

    Só o setor Cliente (pedido do Fábio, 2026-12-08): "receber + exige
    documento" pegava também o cálculo que a equipe produz (calc_irrf_ret,
    calc_irpj_csll), e cobrar isso do cliente é pedir o que ele não tem. Só
    `receber` porque o link de envio sem senha só abre para esse sentido."""
    return (t.status in ABERTAS and (t.sentido or "receber") == "receber"
            and not t.anexo_nome and do_setor_cliente(t))


def cobravel(t) -> bool:
    """A obrigação do setor Cliente entra na cobrança, a não ser que tenha sido
    desmarcada na janela (`cobrar_cliente` = False). A marcação só tira:
    obrigação de outro setor não entra nem marcada."""
    return do_setor_cliente(t) and getattr(t.obrigacao, "cobrar_cliente", None) is not False


def pendencias(db: Session, empresa_ids=None, competencia: str = None,
               obrigacao_ids=None, todas: bool = False) -> dict:
    """{empresa_id: [tarefas aguardando o cliente]}, só de empresa ativa e não bloqueada.

    `obrigacao_ids` (a escolha da janela) vence a marcação gravada; sem ela,
    fica de fora a obrigação marcada como não cobrável. `todas` traz também
    essas, para a janela poder mostrá-las desmarcadas."""
    q = (db.query(Tarefa).join(Empresa, Empresa.id == Tarefa.empresa_id)
         .filter(Tarefa.status.in_(ABERTAS), Tarefa.obrigacao_id.isnot(None),
                 Tarefa.anexo_nome.is_(None),
                 Empresa.ativo == True, Empresa.bloqueado != True))
    if empresa_ids:
        q = q.filter(Tarefa.empresa_id.in_(list(empresa_ids)))
    # Recorte por competência ("cobrar só novembro"): o e-mail leva só ela.
    if competencia:
        q = q.filter(Tarefa.competencia == competencia.strip())
    saida = {}
    for t in q.all():
        if not aguardando_cliente(t):
            continue
        if obrigacao_ids is not None:
            if t.obrigacao_id not in obrigacao_ids:
                continue
        elif not todas and not cobravel(t):
            continue
        saida.setdefault(t.empresa_id, []).append(t)
    for lista in saida.values():
        lista.sort(key=lambda t: (prazo_do_cliente(t) is None, prazo_do_cliente(t) or date.max, t.id))
    return saida


def obrigacoes_do_cliente(db: Session, empresa_ids=None, competencia: str = None) -> list:
    """Todas as obrigações ativas do setor Cliente, com quantas tarefas cada uma
    tem no recorte e, quando nada aguarda o cliente, o MOTIVO. Existe porque a
    janela só mostrava obrigação com pendência, e a que não gerou tarefa sumia
    sem explicação (2026-12-08)."""
    from ..models import Obrigacao
    from .razao_social import chave
    saida = []
    for o in db.query(Obrigacao).filter(Obrigacao.ativa != False).all():
        if not (o.setor and chave(o.setor.nome) == "cliente"):
            continue
        q = db.query(Tarefa).filter(Tarefa.obrigacao_id == o.id)
        if empresa_ids is not None:
            q = q.filter(Tarefa.empresa_id.in_(list(empresa_ids)))
        if competencia:
            q = q.filter(Tarefa.competencia == competencia.strip())
        tarefas = q.all()
        aguardam = sum(1 for t in tarefas if t.status in ABERTAS and not t.anexo_nome)
        quando = f" em {competencia}" if competencia else ""
        sentido = o.sentido or "receber"
        if sentido != "receber":
            motivo = f"sentido \"{sentido}\": não é documento pedido ao cliente"
        elif not tarefas:
            if (o.alvo_modo or "regra") == "vinculadas" and not o.empresas:
                motivo = "nenhuma empresa vinculada"
            else:
                motivo = f"nenhuma tarefa gerada{quando}"
        elif not aguardam:
            motivo = f"tudo recebido{quando}"
        else:
            motivo = None
        saida.append({"id": o.id, "nome": (o.mininome or "").strip() or o.nome,
                      "tarefas": len(tarefas), "aguardando": aguardam, "motivo": motivo,
                      "cobrar": o.cobrar_cliente is not False})
    saida.sort(key=lambda x: x["nome"].lower())
    return saida


def emails_da_empresa(db: Session, empresa) -> list:
    from .whatsapp import destinatarios_da_empresa
    return [d["endereco"] for d in destinatarios_da_empresa(db, empresa) if d["canal"] == "email"]


def cobrada_hoje(tarefas: list, hoje: date = None) -> bool:
    hoje = hoje or hoje_local()
    return any(_dia(t.cobrado_em) == hoje for t in tarefas)


def _nome_da(t) -> str:
    o = t.obrigacao
    return ((o.mininome or "").strip() or o.nome) if o else t.titulo


def montar_mensagem(empresa_nome: str, itens: list) -> dict:
    """Assunto, texto e HTML. `itens`: dicts com nome, competencia, prazo (date), link."""
    hoje = hoje_local()
    n = len(itens)
    assunto = f"BPS4 | {n} documento{'s' if n > 1 else ''} pendente{'s' if n > 1 else ''}, {empresa_nome}"

    def situacao(p):
        if not p:
            return ""
        if p < hoje:
            return "atrasado"
        if p == hoje:
            return "vence hoje"
        return f"envie até {p.strftime('%d/%m')}"

    linhas = [f"Olá, {empresa_nome}.", "",
              "Ainda não recebemos os documentos abaixo. Cada um tem o seu link de envio, "
              "sem precisar de senha:", ""]
    for i in itens:
        comp = _competencia_por_extenso(i["competencia"])
        s = situacao(i["prazo"])
        linhas.append(f"- {i['nome']}" + (f" ({comp})" if comp else "") + (f", {s}" if s else ""))
        linhas.append(f"  {i['link']}")
    linhas += ["", "Se já enviou por outro caminho, é só responder este e-mail.", "",
               "BPS4 Contabilidade"]
    texto = "\n".join(linhas)

    e = html_mod.escape
    linhas_html = []
    for i in itens:
        comp = _competencia_por_extenso(i["competencia"])
        s = situacao(i["prazo"])
        cor_s = "#b3261e" if s == "atrasado" else "#6b7266"
        linhas_html.append(
            '<tr><td style="padding:12px 0;border-top:1px solid #ece7dc">'
            f'<div style="font-weight:bold">{e(i["nome"])}</div>'
            f'<div style="font-size:13px;color:#6b7266">{e(comp)}'
            + (f' &middot; <span style="color:{cor_s}">{e(s)}</span>' if s else "") + "</div></td>"
            '<td align="right" style="padding:12px 0;border-top:1px solid #ece7dc">'
            f'<a href="{e(i["link"])}" style="display:inline-block;background:{_COR};color:#ffffff;'
            'text-decoration:none;font-weight:bold;font-size:13px;padding:8px 14px;border-radius:6px">'
            'Enviar</a></td></tr>')
    html = f"""<!doctype html><html><body style="margin:0;background:#f6f3ec">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background:#f6f3ec;padding:24px 0">
<tr><td align="center">
<table role="presentation" width="560" cellpadding="0" cellspacing="0" style="max-width:560px;background:#ffffff;border-radius:10px;font-family:Arial,Helvetica,sans-serif;color:#2f3a2f">
<tr><td style="padding:28px 32px 8px"><img src="cid:logo-bps4" width="120" alt="BPS4" style="display:block;border:0"></td></tr>
<tr><td style="padding:8px 32px 28px;font-size:15px;line-height:1.55">
<p style="margin:0 0 16px">Olá, {e(empresa_nome)}.</p>
<p style="margin:0 0 16px">Ainda não recebemos os documentos abaixo. Cada um tem o seu link de envio, sem precisar de senha.</p>
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="font-size:15px">{''.join(linhas_html)}</table>
<p style="margin:20px 0 4px;font-size:13px;color:#6b7266">Se já enviou por outro caminho, é só responder este e-mail.</p>
<p style="margin:16px 0 0;font-size:13px;color:#6b7266">BPS4 Contabilidade</p>
</td></tr></table></td></tr></table></body></html>"""
    return {"assunto": assunto, "texto": texto, "html": html}


def _itens(db: Session, cfg: dict, tarefas: list) -> list:
    from .upload import link_publico
    return [{"tarefa_id": t.id, "nome": _nome_da(t), "competencia": t.competencia,
             "prazo": prazo_do_cliente(t), "link": link_publico(cfg, t, db)} for t in tarefas]


def _iso_utc(dt):
    """Carimbo para a tela, sempre com fuso. `cobrado_em` é gravado com
    utcnow() (ingênuo no SQLite); sem o fuso o navegador leria como hora local
    e o "enviado às" sairia três horas adiantado."""
    if not dt:
        return None
    from datetime import timezone
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.isoformat()


def previa(db: Session, empresa_ids=None, competencia: str = None) -> list:
    """O que sairia, por empresa, sem enviar nem criar link. Para a tela conferir."""
    pend = pendencias(db, empresa_ids, competencia, todas=True)
    hoje = hoje_local()
    saida = []
    for eid, tarefas in pend.items():
        emp = tarefas[0].empresa
        ult = max((t.cobrado_em for t in tarefas if t.cobrado_em), default=None)
        saida.append({
            "empresa_id": eid, "empresa": formatar_razao(emp.razao_social),
            "emails": emails_da_empresa(db, emp),
            "cobrada_hoje": cobrada_hoje(tarefas, hoje),
            "ultima_cobranca": _iso_utc(ult),
            "cobrancas": max((t.cobrancas or 0 for t in tarefas), default=0),
            "tarefas": [{"id": t.id, "nome": _nome_da(t), "competencia": t.competencia,
                         "prazo": prazo_do_cliente(t), "cobrancas": t.cobrancas or 0,
                         "cobrado_em": _iso_utc(t.cobrado_em),
                         "obrigacao_id": t.obrigacao_id, "cobrar": cobravel(t)}
                        for t in tarefas],
        })
    saida.sort(key=lambda x: x["empresa"])
    return saida


def cobrar_empresa(db: Session, empresa, tarefas: list, cfg: dict, origem: str,
                   usuario_id=None) -> dict:
    """Envia UM e-mail com as pendências da empresa e registra nas tarefas. Commita."""
    nome = formatar_razao(empresa.razao_social)
    para = emails_da_empresa(db, empresa)
    base = {"empresa_id": empresa.id, "empresa": nome, "tarefas": len(tarefas)}
    if not para:
        return {**base, "enviado": False, "motivo": "sem e-mail no cadastro"}
    msg = montar_mensagem(nome, _itens(db, cfg, tarefas))
    logo = _logo()
    r = send_email(", ".join(para), msg["assunto"], msg["texto"], cfg, html=msg["html"],
                   imagens=[("logo-bps4", logo)] if logo else None)
    if not r.get("success"):
        db.commit()          # o token do link, criado ao montar, não se perde
        return {**base, "enviado": False, "motivo": r.get("error") or "falha no envio",
                "emails": para}
    agora = datetime.utcnow()
    for t in tarefas:
        t.cobrado_em = agora
        t.cobrancas = (t.cobrancas or 0) + 1
    db.commit()
    log_event("ENVIO_EXTERNO", tabela="empresa", alvo_id=empresa.id, acao="cobranca_cliente",
              origem=origem, tarefas=len(tarefas), destinatarios=len(para),
              user_id=usuario_id)
    return {**base, "enviado": True, "emails": para}


def cobrar(db: Session, empresa_ids: list, usuario_id=None, competencia: str = None,
          obrigacao_ids=None) -> list:
    """Porta do botão: cobra as empresas escolhidas, com tudo o que está pendente."""
    cfg = cfgmod.carregar(db)
    return [cobrar_empresa(db, tarefas[0].empresa, tarefas, cfg, "manual", usuario_id)
            for tarefas in pendencias(db, empresa_ids, competencia, obrigacao_ids).values()]


def gravar_cobraveis(db: Session, vistas, escolhidas) -> int:
    """Grava na obrigação a escolha feita na janela: das obrigações que apareceram
    (`vistas`), as `escolhidas` passam a ser cobradas e as outras não. Vale para
    a próxima janela e para a régua. Devolve quantas mudaram. Commita."""
    from ..models import Obrigacao
    escolhidas = set(escolhidas or [])
    n = 0
    for o in db.query(Obrigacao).filter(Obrigacao.id.in_(list(set(vistas or [])))).all():
        novo = o.id in escolhidas
        from types import SimpleNamespace
        atual = cobravel(SimpleNamespace(obrigacao=o, setor=None))
        if atual != novo or o.cobrar_cliente is None:
            o.cobrar_cliente = novo
            n += 1
    db.commit()
    return n


def _int(cfg, chave, padrao):
    try:
        return int(cfg.get(chave) if cfg.get(chave) not in (None, "") else padrao)
    except (TypeError, ValueError):
        return padrao


def dispara_hoje(prazo, hoje: date, dias_antes: int, intervalo: int) -> bool:
    """A pendência pede cobrança hoje? N dias antes, no dia, e atrasada a cada M dias."""
    if not prazo:
        return False
    dias = (prazo - hoje).days
    if dias == 0 or (dias_antes > 0 and dias == dias_antes):
        return True
    return dias < 0 and intervalo > 0 and (-dias) % intervalo == 0


def regua(db: Session, ensaio: bool = False) -> list:
    """A régua diária. Sem `cobranca_cliente_ativo`, não faz nada."""
    cfg = cfgmod.carregar(db)
    if not ensaio and not cfgmod.ativo(cfg, "cobranca_cliente_ativo"):
        return []
    hoje = hoje_local()
    dias_antes = _int(cfg, "cobranca_dias_antes", 3)
    intervalo = _int(cfg, "cobranca_intervalo_atraso", 3)
    dia_mes = _int(cfg, "cobranca_dia_mes", 0)
    mensal = dia_mes > 0 and hoje.day == dia_mes
    pelo_prazo = cfgmod.ativo(cfg, "cobranca_regua_prazo")
    saida = []
    for tarefas in pendencias(db).values():
        if not mensal and not (pelo_prazo and any(
                dispara_hoje(prazo_do_cliente(t), hoje, dias_antes, intervalo) for t in tarefas)):
            continue
        if cobrada_hoje(tarefas, hoje):
            continue
        emp = tarefas[0].empresa
        if ensaio:
            saida.append({"empresa_id": emp.id, "empresa": formatar_razao(emp.razao_social),
                          "tarefas": len(tarefas), "emails": emails_da_empresa(db, emp),
                          "ensaio": True})
        else:
            saida.append(cobrar_empresa(db, emp, tarefas, cfg, "regua"))
    return saida
