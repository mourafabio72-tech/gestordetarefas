"""Gerador de tarefas a partir das obrigações (modelos recorrentes).

Roda por MÊS DE ENTREGA (o mês em que a demanda é trabalhada/entregue). Para
cada obrigação ativa cujo mês está em `meses_ativos`, calcula a competência
(pela `competencia_ref`) e o prazo (pela regra), resolve as empresas-alvo
(regra de regime/segmento ∪ vínculo explícito) e cria uma tarefa por empresa,
sem duplicar (dedupe por obrigacao_id + empresa_id + competencia).
"""
import calendar
from datetime import date, timedelta
from sqlalchemy.orm import Session
from ..models import Obrigacao, Empresa, Tarefa, StatusTarefa, EmpresaSetorResponsavel, Setor


def _csv_set(s):
    return {x.strip() for x in (s or "").split(",") if x.strip()}


# Apelidos antigos de `competencia_ref`, agora expressos como deslocamento em
# meses. Ficam aceitos para sempre: é o que está gravado nas obrigações já
# cadastradas, e converter dado em produção para ganhar uniformidade seria
# trocar risco por estética.
_REF_APELIDOS = {
    "mes_anterior": -1,
    "mesmo_mes": 0,
    "mes_seguinte": 1,
    "ano_anterior": -12,
}


def deslocamento_competencia(ref) -> int:
    """Quantos meses a competência fica ANTES do mês de entrega (negativo = antes).

    Aceita o apelido antigo ou o número direto ("-2", -2). O número é o que
    destrava a família SPED: EFD-Contribuições, DCTF e afins vencem no segundo
    mês subsequente ao fato gerador, e com os quatro apelidos de antes a
    competência saía um mês adiantada -- fato gerador de julho virava tarefa
    marcada como agosto, e o comprovante não casava na baixa.
    """
    if ref is None or ref == "":
        return -1                      # o padrão histórico do campo
    if isinstance(ref, int):
        return ref
    texto = str(ref).strip()
    if texto in _REF_APELIDOS:
        return _REF_APELIDOS[texto]
    try:
        return int(texto)
    except ValueError:
        return -1                      # valor estranho não pode gerar tarefa fora de hora


def calc_competencia(mes_entrega: int, ano_entrega: int, ref) -> str:
    """Competência (MM/AAAA) referida por um mês de entrega."""
    desloc = deslocamento_competencia(ref)
    # Aritmética em meses absolutos: atravessa qualquer virada de ano, inclusive
    # deslocamento maior que 12. Somar e "corrigir depois" só funcionava para um
    # mês de diferença.
    total = (ano_entrega * 12 + (mes_entrega - 1)) + desloc
    a, m = divmod(total, 12)
    return f"{m + 1:02d}/{a:04d}"


def _e_dia_util(d: date, sabado_util: bool) -> bool:
    wd = d.weekday()  # 0=seg ... 6=dom
    if wd == 6:
        return False
    if wd == 5:
        return sabado_util
    return True


def _nth_dia_util(ano: int, mes: int, n: int, sabado_util: bool) -> date:
    """Data do N-ésimo dia útil do mês (1 = primeiro dia útil).
    Se N passar da quantidade de dias úteis, devolve o último dia útil."""
    ultimo = calendar.monthrange(ano, mes)[1]
    conta, ultima_util = 0, date(ano, mes, 1)
    for dia in range(1, ultimo + 1):
        d = date(ano, mes, dia)
        if _e_dia_util(d, sabado_util):
            ultima_util = d
            conta += 1
            if conta >= max(int(n or 1), 1):
                return d
    return ultima_util


def calc_prazo(mes: int, ano: int, tipo: str, dia_fixo, ajuste: str, sabado_util: bool) -> date:
    """Data-limite no mês de entrega, ajustada a dia útil conforme a regra."""
    ultimo = calendar.monthrange(ano, mes)[1]
    if tipo == "dia_util":
        # N-ésimo dia útil, já é dia útil, não precisa de ajuste
        return _nth_dia_util(ano, mes, int(dia_fixo or 1), sabado_util)
    if tipo == "primeiro_dia_util":
        d = date(ano, mes, 1)
    elif tipo == "dia_fixo":
        # Encosta nos dois lados: dia 31 vira o fim do mês, e dia zero ou
        # negativo gravado direto no banco vira o dia 1 em vez de derrubar a
        # geração inteira com ValueError.
        d = date(ano, mes, max(min(int(dia_fixo or ultimo), ultimo), 1))
    else:  # ultimo_dia_util (default)
        d = date(ano, mes, ultimo)

    if ajuste == "nenhum":
        return d
    passo = timedelta(days=-1) if ajuste == "antecipar" else timedelta(days=1)
    # limite de segurança para não estourar o mês em casos degenerados
    for _ in range(31):
        if _e_dia_util(d, sabado_util):
            return d
        d += passo
    return d


def calc_marco_fechamento(empresa, mes: int, ano: int, sabado_util: bool = False):
    """Data do fechamento contábil DESTA empresa no mês de entrega, ou None.

    None quer dizer "esta empresa não usa marco" -- e aí toda obrigação dela cai
    no prazo legal próprio, que é o comportamento de sempre.
    """
    tipo = (getattr(empresa, "fechamento_tipo", None) or "").strip()
    if not tipo:
        return None
    return calc_prazo(mes, ano, tipo, getattr(empresa, "fechamento_dia", None),
                      "antecipar", sabado_util)


def calc_vencimento(o, empresa, mes: int, ano: int):
    """Vencimento da tarefa: ancorado no marco da empresa, ou regra própria.

    Duas obrigações convivem no mesmo escritório e não se parecem:

      · SPED, DEFIS, DARF -- prazo é lei, igual para toda empresa. Regra própria,
        e nada muda para elas (é o caso da imensa maioria, e o padrão).
      · Etapas do fechamento -- lançar notas, conciliar, fechar balancete. Não
        têm data legal: têm que caber ANTES do fechamento daquele cliente, que
        varia de cliente para cliente.

    Para as segundas, a data sai do marco da empresa recuado por
    `ancora_dias_antes`. Muda o marco de um cliente e a cadeia inteira dele
    desloca junto, sem revisar obrigação por obrigação.

    Empresa ancorada mas SEM marco definido cai na regra própria da obrigação:
    falta de cadastro não pode impedir a tarefa de nascer.
    """
    sab = bool(o.sabado_util)
    if (o.ancora or "") == "fechamento":
        marco = calc_marco_fechamento(empresa, mes, ano, sab)
        if marco is not None:
            dias = int(o.ancora_dias_antes or 0)
            if dias <= 0:
                return marco                     # é o próprio marco (o balancete)
            # Recuar N dias a partir do marco é a MESMA conta do prazo interno.
            return calc_prazo_interno(marco, dias, o.ancora_tipo_dias or "uteis", sab)
    return calc_prazo(mes, ano, o.regra_prazo_tipo, o.regra_prazo_dia,
                      o.ajuste_nao_util, sab)


def _dia_util_anterior(d: date, sabado_util: bool) -> date:
    """Recua até cair num dia útil (inclui o próprio d se já for útil)."""
    for _ in range(31):
        if _e_dia_util(d, sabado_util):
            return d
        d -= timedelta(days=1)
    return d


def calc_prazo_interno(vencimento: date, dias_antes, tipo_dias: str, sabado_util: bool) -> date:
    """Prazo interno (técnico) = vencimento antecipado por `dias_antes`.
    tipo_dias='uteis' conta só dias úteis; 'corridos' conta corridos e depois
    ajusta para o dia útil anterior. dias_antes<=0 → cai no próprio vencimento."""
    n = int(dias_antes or 0)
    if n <= 0:
        return _dia_util_anterior(vencimento, sabado_util)
    if (tipo_dias or "corridos") == "uteis":
        d = vencimento
        recuados = 0
        for _ in range(365):
            d -= timedelta(days=1)
            if _e_dia_util(d, sabado_util):
                recuados += 1
                if recuados >= n:
                    return d
        return d
    # corridos: recua N dias corridos e cai no dia útil anterior
    return _dia_util_anterior(vencimento - timedelta(days=n), sabado_util)


def calc_datas(o, empresa, mes: int, ano: int) -> tuple:
    """(vencimento, prazo interno). Detalhe e regras em `calc_datas_detalhe`."""
    return calc_datas_detalhe(o, empresa, mes, ano)[:2]


def calc_datas_detalhe(o, empresa, mes: int, ano: int) -> tuple:
    """(vencimento, prazo interno, limitado) da obrigação para a empresa no mês.

    O vencimento não muda nada (`calc_vencimento`). O prazo interno tem três modos:

      · antes_vencimento (padrão, e o de toda obrigação antiga): vencimento
        menos `lembrar_dias_antes`, o cálculo de sempre;
      · antes_fechamento: o fechamento DESTA empresa menos o mesmo N. Empresa
        sem fechamento cadastrado cai no modo anterior, porque falta de
        cadastro não pode impedir a tarefa de nascer;
      · regra: data própria no mês (primeiro dia útil, dia 5...), sempre
        antecipando dia não útil, porque prazo interno não posterga.

    Nos três, o interno nunca passa do vencimento: prazo da equipe depois do
    prazo legal é prazo perdido, e `limitado` diz quando o corte aconteceu, para
    a prévia da tela avisar. `o` e `empresa` podem ser o modelo ou qualquer
    objeto com os mesmos campos (a prévia da tela passa um de exemplo).
    """
    sab = bool(o.sabado_util)
    vencimento = calc_vencimento(o, empresa, mes, ano)
    modo = getattr(o, "interno_modo", None) or "antes_vencimento"
    base = vencimento
    if modo == "antes_fechamento":
        base = calc_marco_fechamento(empresa, mes, ano, sab) or vencimento
    if modo == "regra" and getattr(o, "interno_regra_tipo", None):
        interno = calc_prazo(mes, ano, o.interno_regra_tipo, o.interno_regra_dia,
                             "antecipar", sab)
    else:
        interno = calc_prazo_interno(base, o.lembrar_dias_antes, o.tipo_dias, sab)
    return vencimento, min(interno, vencimento), interno > vencimento


def _casa_regra(o: Obrigacao, e: Empresa) -> bool:
    """A empresa casa a regra de regime e segmento? Campo vazio quer dizer todos."""
    regimes = _csv_set(o.aplica_regimes)
    segmentos = _csv_set(o.aplica_segmentos)
    ok_reg = (not regimes) or (e.regime_tributario in regimes)
    ok_seg = (not segmentos) or (e.segmento in segmentos)
    return ok_reg and ok_seg


def _no_alvo(o: Obrigacao, e: Empresa) -> bool:
    """A empresa `e` é alvo da obrigação `o`? Casa a regra (regime/segmento)
    OU está vinculada explicitamente. (Não checa ativo/bloqueado: quem chama filtra.)"""
    if _casa_regra(o, e):
        return True
    return any(x.id == e.id for x in o.empresas)  # inclusão explícita


def via_alcance(o: Obrigacao, e: Empresa):
    """Por onde a obrigação alcança a empresa: 'regra', 'vinculo', 'ambos' ou None.

    Segue o `alvo_modo` como `empresas_alvo`: no modo 'vinculadas' a regra não
    conta. É a resposta que o Desvincular precisa, porque tirar o vínculo só
    resolve quando a empresa entra pelo vínculo; pela regra, só a exceção tira.
    (Não olha exceção nem ativo/bloqueado: quem chama filtra.)"""
    vinculada = any(x.id == e.id for x in o.empresas)
    regra = (o.alvo_modo or "regra") != "vinculadas" and _casa_regra(o, e)
    if regra and vinculada:
        return "ambos"
    return "regra" if regra else ("vinculo" if vinculada else None)


def excecoes_da(db: Session, o: Obrigacao) -> set:
    """Ids das empresas que alguém decidiu que esta obrigação não alcança."""
    from ..models import ObrigacaoExcecao
    return {x.empresa_id for x in db.query(ObrigacaoExcecao.empresa_id)
            .filter(ObrigacaoExcecao.obrigacao_id == o.id).all()}


# Situações em que a tarefa ainda é trabalho a fazer. Concluída fica como está
# (o trabalho foi feito e é histórico), cancelada também (alguém já decidiu).
ABERTAS = (StatusTarefa.PENDENTE, StatusTarefa.EM_ANDAMENTO, StatusTarefa.ATRASADA)


def _chave_competencia(comp):
    """'MM/AAAA' -> (ano, mês) comparável; None se o texto não for competência."""
    try:
        mes, ano = (int(x) for x in str(comp).strip().split("/"))
        return (ano, mes)
    except (ValueError, AttributeError):
        return None


def antes_do_inicio(empresa, competencia) -> bool:
    """True se a competência é anterior ao início das obrigações da empresa.

    Sem início cadastrado, ou competência ilegível, não corta: o corte é uma
    decisão explícita, e na dúvida vale o comportamento de sempre."""
    ini = _chave_competencia(getattr(empresa, "inicio_competencia", None))
    comp = _chave_competencia(competencia)
    return bool(ini and comp and comp < ini)


def cancelar_antes_do_inicio(db: Session, empresa, usuario_id) -> int:
    """Cancela, como "não se aplica", as tarefas EM ABERTO geradas por obrigação
    cuja competência fica antes do início da empresa. Concluída não se toca, nem
    tarefa avulsa (sem obrigação), que alguém criou à mão de propósito. Sem
    commit, UPDATE de status e nunca DELETE. Devolve quantas mudaram."""
    if not getattr(empresa, "inicio_competencia", None):
        return 0
    from datetime import datetime
    agora = datetime.utcnow()
    motivo = f"Antes do início das obrigações da empresa ({empresa.inicio_competencia})"
    abertas = (db.query(Tarefa)
               .filter(Tarefa.empresa_id == empresa.id,
                       Tarefa.obrigacao_id.isnot(None),
                       Tarefa.status.in_(ABERTAS)).all())
    n = 0
    for t in abertas:
        if antes_do_inicio(empresa, t.competencia):
            t.status = StatusTarefa.CANCELADA
            t.nao_se_aplica = True
            t.nao_se_aplica_motivo = motivo
            t.nao_se_aplica_por_id = usuario_id
            t.nao_se_aplica_em = agora
            n += 1
    return n


def aplicar_excecao(db: Session, obrigacao_id: int, empresa_id: int,
                    motivo: str, usuario_id: int) -> tuple:
    """A obrigação não se aplica a esta empresa: cria a exceção e cancela as abertas.

    Feita para dois chamadores: o "Não se aplica" do menu da tarefa e o
    Desvincular da tela de obrigações. Com uma função só, os dois não podem
    discordar do que é "em aberto".

    NÃO faz commit: quem chama decide a transação, e o Desvincular aplica
    várias obrigações num commit só (tudo ou nada). Cancelar é UPDATE de
    status, nunca DELETE: a tarefa fica no histórico com motivo, autor e data.

    Devolve (criada, canceladas): se a exceção nasceu agora, e quantas
    tarefas mudaram. O log de quem chama depende dos dois: registrar a
    criação de uma exceção que já existia é log afirmando o que o banco
    não gravou."""
    from sqlalchemy.exc import IntegrityError
    from ..models import ObrigacaoExcecao

    # A UNIQUE do banco decide o vencedor, num ponto de salvamento próprio:
    # olhar antes e inserir depois é corrida, e quem perde já tem o que queria.
    criada = True
    try:
        with db.begin_nested():
            db.add(ObrigacaoExcecao(obrigacao_id=obrigacao_id, empresa_id=empresa_id,
                                    motivo=motivo, decidido_por_id=usuario_id))
    except IntegrityError:
        criada = False            # já existia: a decisão é a mesma

    return criada, cancelar_abertas(db, obrigacao_id, empresa_id, motivo, usuario_id)


def cancelar_abertas(db: Session, obrigacao_id: int, empresa_id: int,
                     motivo: str, usuario_id: int) -> int:
    """Cancela, como "não se aplica", as tarefas em aberto da obrigação para a empresa.

    Separada de `aplicar_excecao` para o Desvincular de empresa que entra SÓ
    pelo vínculo: tirar o vínculo já basta para a geração, e uma exceção ali
    prenderia a empresa fora mesmo se alguém a vinculasse de novo. Sem commit,
    UPDATE de status e nunca DELETE. Devolve quantas mudaram."""
    from datetime import datetime
    agora = datetime.utcnow()
    abertas = (db.query(Tarefa)
               .filter(Tarefa.obrigacao_id == obrigacao_id,
                       Tarefa.empresa_id == empresa_id,
                       Tarefa.status.in_(ABERTAS)).all())
    for t in abertas:
        t.status = StatusTarefa.CANCELADA
        t.nao_se_aplica = True
        t.nao_se_aplica_motivo = motivo
        t.nao_se_aplica_por_id = usuario_id
        t.nao_se_aplica_em = agora
    return len(abertas)


def fora_dos_setores_atendidos(db: Session, empresa_id=None) -> list:
    """Tarefas EM ABERTO, geradas por obrigação, de setor que a empresa não atende.

    É a mesma pergunta do `_empresa_atende`, feita para trás: o gerador não
    cria tarefa nova de setor desmarcado, mas a que nasceu antes de desmarcar
    ficava aberta. Empresa sem matriz atende todos e não entra. Avulsa (sem
    obrigação) não entra: quem a criou à mão decidiu por ela. `empresa_id`
    None varre todas as empresas com matriz."""
    q = db.query(EmpresaSetorResponsavel.empresa_id, EmpresaSetorResponsavel.setor_id)
    if empresa_id is not None:
        q = q.filter(EmpresaSetorResponsavel.empresa_id == empresa_id)
    atende = {}
    for emp_id, setor_id in q.all():
        atende.setdefault(emp_id, set()).add(setor_id)
    if not atende:
        return []
    tarefas = (db.query(Tarefa)
               .filter(Tarefa.empresa_id.in_(list(atende)),
                       Tarefa.obrigacao_id.isnot(None),
                       Tarefa.setor_id.isnot(None),
                       Tarefa.status.in_(ABERTAS))
               .order_by(Tarefa.id).all())
    return [t for t in tarefas if t.setor_id not in atende[t.empresa_id]]


def cancelar_fora_dos_setores(db: Session, tarefas: list, usuario_id) -> int:
    """Cancela como "não se aplica" as tarefas de `fora_dos_setores_atendidos`.

    Sem commit, UPDATE de status e nunca DELETE, como `cancelar_abertas`."""
    from datetime import datetime
    agora = datetime.utcnow()
    nomes = dict(db.query(Setor.id, Setor.nome).all())
    for t in tarefas:
        t.status = StatusTarefa.CANCELADA
        t.nao_se_aplica = True
        t.nao_se_aplica_motivo = (f"Setor {nomes.get(t.setor_id, t.setor_id)} "
                                  f"não atendido pela empresa.")
        t.nao_se_aplica_por_id = usuario_id
        t.nao_se_aplica_em = agora
    return len(tarefas)


def sem_dono_com_responsavel(db: Session, empresa_id=None) -> list:
    """Tarefas EM ABERTO, geradas por obrigação, SEM DONO, cujo par (empresa,
    setor) já tem responsável na matriz. Devolve pares (tarefa, responsáveis).

    O gerador copia a matriz só quando cria a tarefa: a que nasceu antes de a
    matriz ser preenchida ficava sem analista para sempre (Bergamo, 15/10/2026).
    Só preenche vazio: tarefa que já tem dono é decisão de alguém e não se
    reatribui por aqui. Avulsa não entra, como em `fora_dos_setores_atendidos`.
    `empresa_id` None varre todas."""
    q = (db.query(Tarefa)
         .filter(Tarefa.obrigacao_id.isnot(None),
                 Tarefa.setor_id.isnot(None),
                 Tarefa.responsavel_id.is_(None),
                 Tarefa.status.in_(ABERTAS)))
    if empresa_id is not None:
        q = q.filter(Tarefa.empresa_id == empresa_id)
    pares, cache = [], {}
    for t in q.order_by(Tarefa.id).all():
        if t.responsaveis:            # principal vazio, mas a lista tem gente
            continue
        chave = (t.empresa_id, t.setor_id)
        if chave not in cache:
            cache[chave] = _resp_do_setor(db, *chave)
        if cache[chave]:
            pares.append((t, cache[chave]))
    return pares


def atribuir_sem_dono(db: Session, pares: list) -> int:
    """Grava os responsáveis de `sem_dono_com_responsavel`, pela mesma regra do
    gerador: principal = primeiro da lista, supervisor = gestor dele. Sem gestor,
    o supervisor que a tarefa já tinha fica. Sem commit."""
    for t, resps in pares:
        t.responsaveis = list(resps)
        t.responsavel_id = resps[0].id
        t.supervisor_id = resps[0].gestor_id or t.supervisor_id
    return len(pares)


def empresas_alvo(db: Session, o: Obrigacao):
    """Empresas que esta obrigação alcança.

    Dois modos, porque as duas perguntas existem no escritório:

    · 'regra' (padrão) -- empresas que casam regime/segmento UNIÃO as vinculadas
      à mão. É como sempre funcionou. Campo de regra vazio quer dizer TODOS.
    · 'vinculadas' -- SOMENTE as vinculadas. Para obrigação que é de um cliente
      específico, e não de um perfil. Antes isso era impossível: com a regra
      vazia a obrigação pegava todo mundo, e vincular empresas só somava.
    """
    # As exceções saem nos DOIS modos. Subtrair só no modo 'regra' deixaria a
    # decisão furada no outro: a empresa voltaria a gerar tarefa sem ninguém
    # ter desfeito nada, só porque a obrigação mudou de modo de alvo.
    fora = excecoes_da(db, o)

    if (o.alvo_modo or "regra") == "vinculadas":
        return [e for e in o.empresas
                if e.ativo and not e.bloqueado and e.id not in fora]

    alvo = {}
    for e in db.query(Empresa).filter(Empresa.ativo == True, Empresa.bloqueado == False).all():
        if _no_alvo(o, e):
            alvo[e.id] = e
    for e in o.empresas:            # inclusões explícitas (mesmo fora da regra)
        if e.ativo and not e.bloqueado:
            alvo[e.id] = e
    return [e for e in alvo.values() if e.id not in fora]


def _resp_do_setor(db: Session, empresa_id: int, setor_id) -> list:
    """Responsáveis (analistas) da empresa naquele setor, pela matriz.

    Devolve LISTA, na ordem cadastrada, e o primeiro é o principal. Lista vazia
    quando a obrigação não tem setor, quando a empresa não configurou aquele
    setor, ou quando configurou sem escolher ninguém."""
    if not setor_id:
        return []
    from ..models import EmpresaSetorResponsavel
    vin = (db.query(EmpresaSetorResponsavel)
           .filter(EmpresaSetorResponsavel.empresa_id == empresa_id,
                   EmpresaSetorResponsavel.setor_id == setor_id)
           .first())
    if not vin:
        return []
    # `responsaveis` é a lista inteira, principal incluído. O `responsavel`
    # continua servindo de rede para vínculo antigo, gravado antes da tabela
    # nova existir, que tem o principal e não tem lista.
    if vin.responsaveis:
        return list(vin.responsaveis)
    return [vin.responsavel] if vin.responsavel else []


def _gestor_do_setor(db: Session, setor_id):
    """Gestor cadastrado no setor, ou None."""
    if not setor_id:
        return None
    from ..models import Setor
    s = db.query(Setor.gestor_id).filter(Setor.id == setor_id).first()
    return s[0] if s else None


def _detalhe_empresa(db: Session, empresa_id: int, obrigacao_id: int):
    """Detalhe/complemento fixo desta empresa nesta obrigação (ou None)."""
    from ..models import EmpresaObrigacaoDetalhe
    d = (db.query(EmpresaObrigacaoDetalhe)
         .filter(EmpresaObrigacaoDetalhe.empresa_id == empresa_id,
                 EmpresaObrigacaoDetalhe.obrigacao_id == obrigacao_id).first())
    return (d.observacao or "").strip() if d and d.observacao else None


def _empresa_atende(db: Session, empresa_id: int, setor_id) -> bool:
    """A empresa atende (contratou) o serviço deste setor? Empresa sem nenhuma
    configuração atende todos (retrocompatível); com configuração, só os marcados.
    Obrigação sem setor sempre gera."""
    if not setor_id:
        return True
    from ..models import EmpresaSetorResponsavel
    total = db.query(EmpresaSetorResponsavel).filter(EmpresaSetorResponsavel.empresa_id == empresa_id).count()
    if total == 0:
        return True
    return db.query(EmpresaSetorResponsavel).filter(
        EmpresaSetorResponsavel.empresa_id == empresa_id,
        EmpresaSetorResponsavel.setor_id == setor_id).count() > 0


def _criar_tarefa_se_nova(db: Session, o: Obrigacao, emp: Empresa,
                          competencia: str, prazo: date, vencimento: date = None,
                          fechamento: date = None, sem_dono: list = None) -> bool:
    """Cria a tarefa (obrigação × empresa × competência) se ainda não existir.
    Retorna True se criou, False se já existia (dedupe).

    `sem_dono` é a lista onde ficam as tarefas que nasceram sem responsável.
    Ela existe porque tirar o fallback da obrigação ESCONDERIA o buraco de
    cadastro se ninguém contasse: antes, empresa sem responsável no setor
    herdava o da obrigação e a falta não aparecia em lugar nenhum."""
    # Competência antes do início das obrigações da empresa → não gera. Fica
    # aqui, no funil por onde passam a geração do mês, o cadastro da empresa e
    # a cópia entre empresas, para nenhum caminho escapar do corte.
    if antes_do_inicio(emp, competencia):
        return False
    # Empresa não atende (não contratou) o setor desta obrigação → não gera.
    if not _empresa_atende(db, emp.id, o.setor_id):
        return False
    existe = (db.query(Tarefa)
              .filter(Tarefa.obrigacao_id == o.id,
                      Tarefa.empresa_id == emp.id,
                      Tarefa.competencia == competencia)
              .first())
    if existe:
        return False
    # Responsáveis = analistas da empresa no setor da obrigação, e SÓ isso. A
    # obrigação serve várias empresas, então dono de tarefa não mora nela: o
    # `o.responsavel` deixou de valer de fallback em 2026-09-09, a pedido do
    # usuário. UMA tarefa com todos eles, nunca uma tarefa por pessoa.
    # Supervisor = gestor do PRIMEIRO da lista.
    resps = _resp_do_setor(db, emp.id, o.setor_id)
    resp = resps[0] if resps else None
    # Supervisor, do mais específico ao mais geral -- a mesma escada que o app
    # já usa para o responsável (matriz da empresa vence o padrão da obrigação):
    #   1. gestor da própria pessoa;
    #   2. gestor do SETOR, que cobre a equipe inteira com um cadastro só;
    #   3. supervisor padrão da obrigação.
    # Sem o degrau do meio, quem não tem gestor_id preenchido gerava tarefa sem
    # supervisor -- e ninguém era avisado do atraso.
    sup_id = ((resp.gestor_id if resp else None)
              or _gestor_do_setor(db, o.setor_id)
              or o.supervisor_id)
    # Detalhe fixo da empresa nesta obrigação (ex.: "Banco Itaú") entra na descrição.
    descricao = o.comentario_padrao or ""
    det = _detalhe_empresa(db, emp.id, o.id)
    if det:
        descricao = f"{descricao}\n{det}".strip() if descricao else det
    nova = Tarefa(
        titulo=o.nome,
        descricao=descricao,
        empresa_id=emp.id,
        setor_id=o.setor_id,
        responsavel_id=(resp.id if resp else None),
        supervisor_id=sup_id,
        obrigacao_id=o.id,
        competencia=competencia,
        status=StatusTarefa.PENDENTE,
        data_prazo=prazo,
        data_vencimento=vencimento,
        fechamento_cliente=fechamento,
        gera_multa=bool(o.passivel_multa),
    )
    if resps:
        nova.responsaveis = list(resps)
    elif sem_dono is not None:
        sem_dono.append({"empresa": emp.razao_social, "obrigacao": o.nome,
                         "setor_id": o.setor_id})
    db.add(nova)
    return True


def _mes_de_entrega(competencia: str, ref) -> tuple:
    """(mês, ano) de entrega de uma competência: o caminho contrário de calc_competencia."""
    mes, ano = (int(x) for x in competencia.split("/"))
    a, m = divmod(ano * 12 + (mes - 1) - deslocamento_competencia(ref), 12)
    return m + 1, a


def copiar_para_empresa(db: Session, tarefas: list, destino: Empresa) -> dict:
    """Copia tarefas para outra empresa, com a equipe e as datas DELA (2026-11-05).

    A original fica onde está. Antes a cópia saía sem obrigação e sem datas, com
    os responsáveis da origem: o e-validador não achava a tarefa, e só o admin
    podia preencher a data que faltava. Tarefa de obrigação agora nasce como se
    tivesse sido gerada na empresa, pelo mesmo caminho e sem repetir. Avulsa não
    tem regra de prazo, e segue sem datas.
    """
    copiadas, puladas = 0, 0
    for t in tarefas:
        o = t.obrigacao
        if o and t.competencia:
            try:
                mes, ano = _mes_de_entrega(t.competencia, o.competencia_ref)
            except ValueError:
                puladas += 1
                continue
            # Exceção é decisão escrita: copiar não a desfaz.
            if destino.id in excecoes_da(db, o):
                puladas += 1
                continue
            vencimento, prazo = calc_datas(o, destino, mes, ano)
            fechamento = calc_marco_fechamento(destino, mes, ano, bool(o.sabado_util))
            if _criar_tarefa_se_nova(db, o, destino, t.competencia, prazo, vencimento, fechamento):
                copiadas += 1
            else:
                puladas += 1
            continue
        if not _empresa_atende(db, destino.id, t.setor_id):
            puladas += 1
            continue
        repetida = (db.query(Tarefa)
                    .filter(Tarefa.empresa_id == destino.id, Tarefa.titulo == t.titulo,
                            Tarefa.competencia == t.competencia, Tarefa.setor_id == t.setor_id,
                            Tarefa.status.in_([StatusTarefa.PENDENTE, StatusTarefa.EM_ANDAMENTO]))
                    .first())
        if repetida:
            puladas += 1
            continue
        resps = _resp_do_setor(db, destino.id, t.setor_id)
        resp = resps[0] if resps else None
        nova = Tarefa(titulo=t.titulo, descricao=t.descricao, empresa_id=destino.id,
                      setor_id=t.setor_id, obrigacao_id=t.obrigacao_id, competencia=t.competencia,
                      responsavel_id=resp.id if resp else None,
                      supervisor_id=((resp.gestor_id if resp else None)
                                     or _gestor_do_setor(db, t.setor_id)),
                      prioridade=t.prioridade, gera_multa=t.gera_multa,
                      observacoes=t.observacoes, status=StatusTarefa.PENDENTE)
        nova.responsaveis = list(resps)
        db.add(nova)
        db.flush()   # a próxima volta do laço precisa enxergar esta na checagem
        copiadas += 1
    db.commit()
    return {"copiadas": copiadas, "puladas": puladas}


def gerar_tarefas(db: Session, mes_entrega: int, ano_entrega: int, obrigacao_ids: list = None,
                 empresa_ids: list = None) -> dict:
    criadas, puladas, por_obrigacao = 0, 0, []
    sem_dono = []
    # Recorte por empresa: gerar o mês de um cliente só, ou de um punhado.
    # Acontece quando o cliente entra no meio do mês, quando alguém pede a
    # regeneração de uma empresa depois de arrumar o cadastro dela, e quando se
    # quer conferir o resultado num cliente antes de soltar no escritório todo.
    # É INTERSEÇÃO com o que a obrigação alcança, nunca soma: empresa escolhida
    # aqui que a obrigação não pega continua sem a tarefa. Escolher a empresa
    # não a inscreve na obrigação -- isso é cadastro, e se faz na obrigação.
    filtro_emp = set(empresa_ids) if empresa_ids else None
    q = db.query(Obrigacao).filter(Obrigacao.ativa == True)
    # Recorte opcional: gerar só as obrigações escolhidas na tela. Sem isso, a
    # única opção era gerar TODAS as ativas -- e num escritório com dezenas de
    # obrigações e dezenas de clientes isso são milhares de tarefas de uma vez,
    # mesmo quando se quer só a obrigação que acabou de ser cadastrada.
    if obrigacao_ids:
        q = q.filter(Obrigacao.id.in_(obrigacao_ids))
    obrigacoes = q.all()
    for o in obrigacoes:
        if str(mes_entrega) not in _csv_set(o.meses_ativos):
            continue
        competencia = calc_competencia(mes_entrega, ano_entrega, o.competencia_ref)
        n_o = 0
        alvo = empresas_alvo(db, o)
        if filtro_emp is not None:
            alvo = [e for e in alvo if e.id in filtro_emp]
        for emp in alvo:
            # Vencimento POR EMPRESA: obrigação ancorada no fechamento tem data
            # diferente em cada cliente, então o cálculo entra no laço.
            vencimento, prazo_interno = calc_datas(o, emp, mes_entrega, ano_entrega)
            fechamento = calc_marco_fechamento(emp, mes_entrega, ano_entrega, bool(o.sabado_util))
            if _criar_tarefa_se_nova(db, o, emp, competencia, prazo_interno, vencimento,
                                     fechamento, sem_dono):
                criadas += 1
                n_o += 1
            else:
                puladas += 1
        if n_o:
            por_obrigacao.append({"obrigacao": o.nome, "competencia": competencia,
                                  "ancorada": (o.ancora or "") == "fechamento",
                                  "criadas": n_o})
    db.commit()
    return {"mes_entrega": f"{mes_entrega:02d}/{ano_entrega:04d}",
            "criadas": criadas, "puladas": puladas, "detalhe": por_obrigacao,
            # A tela precisa poder dizer "gerei para 3 empresas", e não só
            # quantas tarefas saíram: zero criadas com recorte de empresa é
            # ambíguo entre "já existiam" e "a obrigação não pega essas".
            "empresas_no_recorte": len(filtro_emp) if filtro_emp else None,
            # Quantas nasceram SEM responsável, e de quais empresas. Sem este
            # número, tirar o fallback da obrigação esconderia a falta de
            # cadastro em vez de revelar: a tarefa sairia órfã e ninguém veria.
            "sem_responsavel": len(sem_dono),
            "empresas_sem_responsavel": sorted({d["empresa"] for d in sem_dono})}


def gerar_mes_atual(db: Session) -> dict:
    hoje = date.today()
    return gerar_tarefas(db, hoje.month, hoje.year)


def gerar_para_empresa(db: Session, empresa: Empresa, mes_entrega: int, ano_entrega: int) -> dict:
    """Gera as tarefas de UMA empresa para o mês de entrega informado, usada quando
    a empresa é cadastrada (vínculo automático por regime/segmento). Percorre todas as
    obrigações ativas do mês cuja regra bate com a empresa e cria as tarefas faltantes."""
    if not empresa.ativo or empresa.bloqueado:
        return {"criadas": 0, "puladas": 0}
    criadas, puladas = 0, 0
    for o in db.query(Obrigacao).filter(Obrigacao.ativa == True).all():
        if str(mes_entrega) not in _csv_set(o.meses_ativos):
            continue
        # `via_alcance`, e não `_no_alvo`: ele respeita o modo 'vinculadas', e
        # sem isso toda empresa cadastrada ganhava as obrigações "só dos
        # vinculados" de regra vazia (achado de 2026-09-18).
        if via_alcance(o, empresa) is None:
            continue
        # A exceção vale aqui também. Hoje é raro (empresa recém-cadastrada não
        # tem exceção), mas esta função é o caminho de "regerar o mês de UMA
        # empresa", e sem isto ela ressuscitaria a tarefa que alguém decidiu
        # que não se aplica.
        if empresa.id in excecoes_da(db, o):
            continue
        competencia = calc_competencia(mes_entrega, ano_entrega, o.competencia_ref)
        vencimento, prazo_interno = calc_datas(o, empresa, mes_entrega, ano_entrega)
        fechamento = calc_marco_fechamento(empresa, mes_entrega, ano_entrega, bool(o.sabado_util))
        if _criar_tarefa_se_nova(db, o, empresa, competencia, prazo_interno, vencimento,
                                 fechamento):
            criadas += 1
        else:
            puladas += 1
    db.commit()
    return {"criadas": criadas, "puladas": puladas}


def gerar_empresa_mes_atual(db: Session, empresa: Empresa) -> dict:
    hoje = date.today()
    return gerar_para_empresa(db, empresa, hoje.month, hoje.year)
