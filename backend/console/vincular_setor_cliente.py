"""Vincula às obrigações do setor Cliente as mesmas empresas de uma obrigação
modelo (padrão: a do setor Cliente que mais empresas alcança, o extrato
bancário) e gera as tarefas da competência. Feito em 2026-12-08 porque quatro
das cinco obrigações do setor Cliente estavam com 0 empresas e não entravam na
cobrança.

Rodar no console do serviço (EasyPanel), dentro de /app:

  python console/vincular_setor_cliente.py                 só mostra (ensaio)
  python console/vincular_setor_cliente.py --valendo       vincula e gera

Opções:
  --competencia 11/2026   competência das tarefas a gerar (padrão 11/2026)
  --modelo extrato        trecho do nome da obrigação modelo
  --base matriz           em vez do modelo, toda empresa ativa que atende o setor
                          Cliente na matriz (ou não tem matriz) recebe TODAS as
                          obrigações filtradas por --so, o modelo incluído
  --base email            toda empresa ativa com e-mail no cadastro (ficha ou
                          usuário-cliente). Na que tem matriz de setores sem o
                          Cliente, marca o Cliente na matriz (sem responsável):
                          sem isso o gerador não cria a tarefa. Empresa sem
                          matriz nenhuma já atende tudo e não é tocada.
  --sem-cmv-servico       empresa da base com segmento Serviço que o cálculo CMV
                          alcança ganha a exceção "não se aplica" no CMV (e as
                          tarefas abertas dele são canceladas, não apagadas)
  --so comprovantes       só as obrigações com esse trecho no nome (repete)
  --excluir teste         empresa com esse trecho na razão social fica fora (repete)

Não mexe em exceção (empresa tirada de propósito continua fora), em matriz de
setores nem em empresa antes do início das obrigações dela. Não apaga nada.
"""
import argparse, os, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.database import SessionLocal                                     # noqa: E402
from app.models import Obrigacao                                          # noqa: E402
from app.services import gerador as g                                     # noqa: E402
from app.services.razao_social import chave, formatar                     # noqa: E402


def _mes_entrega(o, competencia):
    """Mês de entrega cuja competência é `competencia`, para esta obrigação."""
    mm, aa = competencia.split("/")
    total = int(aa) * 12 + int(mm) - 1 - g.deslocamento_competencia(o.competencia_ref)
    a, m = divmod(total, 12)
    return m + 1, a


def executar(db, competencia="11/2026", modelo=None, valendo=False, saida=print,
             so=None, excluir=None, base_modo="modelo", sem_cmv_servico=False):
    cli = [o for o in db.query(Obrigacao).filter(Obrigacao.ativa == True).all()
           if o.setor and chave(o.setor.nome) == "cliente"]
    if not cli:
        saida("Nenhuma obrigação ativa no setor Cliente."); return {"vinculos": 0, "criadas": 0}
    alvo = {o.id: g.empresas_alvo(db, o) for o in cli}
    marcar = []
    if base_modo == "email":
        from app.models import Empresa, EmpresaSetorResponsavel
        from app.services.cobranca_cliente import emails_da_empresa
        ref = None
        setor_id = cli[0].setor_id
        base = [e for e in db.query(Empresa).filter(Empresa.ativo == True, Empresa.bloqueado != True)
                .order_by(Empresa.razao_social).all() if emails_da_empresa(db, e)]
        marcar = [e for e in base if not g._empresa_atende(db, e.id, setor_id)]
    elif base_modo == "matriz":
        from app.models import Empresa
        ref = None
        setor_id = cli[0].setor_id
        base = [e for e in db.query(Empresa).filter(Empresa.ativo == True, Empresa.bloqueado != True)
                .order_by(Empresa.razao_social).all() if g._empresa_atende(db, e.id, setor_id)]
    elif modelo:
        cand = [o for o in cli if modelo.lower() in (o.nome + " " + (o.mininome or "")).lower()]
        if not cand:
            saida(f"Nenhuma obrigação do setor Cliente com \"{modelo}\" no nome."); return {"vinculos": 0, "criadas": 0}
        ref = max(cand, key=lambda o: len(alvo[o.id]))
    else:
        ref = max(cli, key=lambda o: len(alvo[o.id]))
    if ref is not None:
        base = [e for e in alvo[ref.id] if g._empresa_atende(db, e.id, ref.setor_id)]
    for x in (excluir or []):
        tirar = [e for e in base if x.lower() in (e.razao_social or "").lower()]
        for e in tirar:
            saida(f"Excluída: {formatar(e.razao_social)}")
        base = [e for e in base if e not in tirar]
    saida(f"Modelo: {ref.nome} ({len(base)} empresas)" if ref is not None
          else f"Base: {'empresas com e-mail' if base_modo == 'email' else 'matriz do setor Cliente'} ({len(base)} empresas)")
    if base_modo == "email":
        marcar = [e for e in marcar if e in base]
        for e in marcar:
            saida(f"Marca Cliente na matriz: {formatar(e.razao_social)}")
        if valendo:
            for e in marcar:
                db.add(EmpresaSetorResponsavel(empresa_id=e.id, setor_id=setor_id))
            db.commit()
        saida(f"{len(marcar)} empresa(s) {'marcadas' if valendo else 'a marcar'} na matriz.")
    if sem_cmv_servico:
        cmv = [o for o in cli if "cmv" in (o.nome + " " + (o.mininome or "")).lower()]
        for o in cmv:
            fora = g.excecoes_da(db, o)
            no_alvo = {e.id for e in g.empresas_alvo(db, o)}
            serv = [e for e in base if (e.segmento or "") == "servico" and e.id not in fora]
            vazio = [e for e in base if not e.segmento]
            for e in serv:
                saida(f"Sem CMV (serviço): {formatar(e.razao_social)}"
                      + ("" if e.id in no_alvo else "  [hoje já não recebe]"))
            for e in vazio:
                saida(f"   segmento vazio, CMV decide pela regra: {formatar(e.razao_social)}")
            if valendo:
                canc = 0
                for e in serv:
                    canc += g.aplicar_excecao(db, o.id, e.id, "Empresa de serviço: sem CMV", None)[1]
                db.commit()
                saida(f"{len(serv)} exceção(ões) no {o.nome}, {canc} tarefa(s) aberta(s) cancelada(s).")
    saida(f"Competência: {competencia}   Modo: {'VALENDO' if valendo else 'ensaio (nada muda)'}\n")

    vinculos = criadas = 0
    for o in sorted(cli, key=lambda o: o.nome.lower()):
        if ref is not None and o.id == ref.id:
            continue
        if so and not any(x.lower() in (o.nome + " " + (o.mininome or "")).lower() for x in so):
            continue
        mes, ano = _mes_entrega(o, competencia)
        saida(f"== {o.nome}  (sentido {o.sentido or 'receber'}, alvo {o.alvo_modo or 'regra'}, "
              f"hoje {len(alvo[o.id])} empresas, entrega {mes:02d}/{ano})")
        if (o.sentido or "receber") != "receber":
            saida("   ATENÇÃO: sentido não é Receber; a cobrança ignora. Troque na obrigação.")
        if str(mes) not in g._csv_set(o.meses_ativos):
            saida(f"   ATENÇÃO: mês {mes} não está nos meses ativos ({o.meses_ativos}); não gera.")
        ja = {e.id for e in alvo[o.id]}
        fora = g.excecoes_da(db, o)
        novas = [e for e in base if e.id not in ja and e.id not in fora]
        for e in base:
            if e.id in fora:
                saida(f"   fica fora (exceção): {formatar(e.razao_social)}")
        for e in novas:
            saida(f"   + {formatar(e.razao_social)}")
        if not novas:
            saida("   nada a vincular")
        if valendo:
            for e in novas:
                o.empresas.append(e)
            db.commit()
            r = g.gerar_tarefas(db, mes, ano, [o.id], [e.id for e in base])
            saida(f"   vinculadas {len(novas)}, tarefas criadas {r['criadas']}, já existiam {r['puladas']}")
            if r.get("sem_responsavel"):
                saida(f"   sem responsável: {', '.join(r['empresas_sem_responsavel'])}")
            criadas += r["criadas"]
        vinculos += len(novas)
    saida(f"\nTotal: {vinculos} vínculo(s) {'feitos' if valendo else 'a fazer'}"
          + (f", {criadas} tarefa(s) criada(s)." if valendo else ". Rode com --valendo para aplicar."))
    if valendo:
        from app.seguranca import log_event
        log_event("CRIACAO_REGISTRO_CRITICO", tabela="obrigacao", lote=True,
                  origem="console_vincular_setor_cliente", vinculos=vinculos, criadas=criadas)
    return {"vinculos": vinculos, "criadas": criadas, "marcadas": len(marcar)}


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--competencia", default="11/2026")
    ap.add_argument("--modelo", default=None)
    ap.add_argument("--valendo", action="store_true")
    ap.add_argument("--so", action="append")
    ap.add_argument("--sem-cmv-servico", action="store_true")
    ap.add_argument("--base", default="modelo", choices=["modelo", "matriz", "email"])
    ap.add_argument("--excluir", action="append")
    a = ap.parse_args()
    db = SessionLocal()
    try:
        executar(db, a.competencia.strip(), a.modelo, a.valendo, so=a.so, excluir=a.excluir, base_modo=a.base,
                 sem_cmv_servico=a.sem_cmv_servico)
    finally:
        db.close()
