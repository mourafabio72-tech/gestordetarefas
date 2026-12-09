"""Dois acertos do setor Cliente, rodados no console do backend (2026-12-09).

1) Responsável: empresa com o setor Cliente marcado na matriz e SEM ninguém
   ganha as pessoas indicadas (a primeira é a principal), e as tarefas abertas
   dela sem dono passam para essas pessoas. Empresa que já tem responsável no
   Cliente não é tocada.

     python console/acertos_setor_cliente.py                     lista quem está sem
     python console/acertos_setor_cliente.py --responsavel ana --responsavel bruno
     ... --empresa vrb       só as empresas com esse trecho no nome (repete)

2) Aplicar a todas: as obrigações do setor Cliente escolhidas com --so voltam a
   valer para todas as empresas (alvo "regra", sem filtro de regime/segmento).
   Os vínculos ficam. A matriz continua dizendo quem atende o setor Cliente.

     python console/acertos_setor_cliente.py --aplicar-todas --so banc --so comprovantes --so concilia

Sem --valendo nada muda: só mostra.
"""
import argparse, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.database import SessionLocal                                     # noqa: E402
from app.models import Empresa, EmpresaSetorResponsavel, Obrigacao, Setor, Usuario  # noqa: E402
from app.services import gerador as g                                     # noqa: E402
from app.services import resp_setor                                       # noqa: E402
from app.services.razao_social import chave, formatar                     # noqa: E402


def _setor_cliente(db):
    return next((s for s in db.query(Setor).all() if chave(s.nome) == "cliente"), None)


def _achar_usuario(db, trecho):
    t = trecho.lower()
    achados = [u for u in db.query(Usuario).filter(Usuario.ativo == True, Usuario.bloqueado != True).all()
               if getattr(u, "tipo", None) != "cliente"
               and (t in (u.nome or "").lower() or t in (u.email or "").lower())]
    return achados


def responsaveis(db, trechos, empresas=None, valendo=False, saida=print):
    setor = _setor_cliente(db)
    if not setor:
        saida("Não há setor Cliente."); return 0
    vinculos = (db.query(EmpresaSetorResponsavel).join(Empresa, Empresa.id == EmpresaSetorResponsavel.empresa_id)
                .filter(EmpresaSetorResponsavel.setor_id == setor.id, Empresa.ativo == True,
                        Empresa.bloqueado != True).all())
    sem = [v for v in vinculos if not v.responsaveis and not v.responsavel_id]
    if empresas:
        sem = [v for v in sem if any(x.lower() in (v_emp(db, v).razao_social or "").lower() for x in empresas)]
    sem.sort(key=lambda v: v_emp(db, v).razao_social or "")
    saida(f"{len(sem)} empresa(s) com o setor Cliente e sem responsável:")
    for v in sem:
        saida(f"   {formatar(v_emp(db, v).razao_social)}")
    if not trechos:
        saida("\nIndique quem com --responsavel <trecho do nome ou e-mail> (a primeira é a principal).")
        return 0
    pessoas = []
    for tr in trechos:
        ach = _achar_usuario(db, tr)
        if len(ach) != 1:
            saida(f"\n\"{tr}\" achou {len(ach)} pessoa(s): "
                  + (", ".join(f"{u.nome} <{u.email}>" for u in ach) or "nenhuma")
                  + ". Use um trecho que ache uma só."); return 0
        pessoas.append(ach[0])
    saida("\nResponsáveis: " + ", ".join(f"{u.nome}{' (principal)' if i == 0 else ''}" for i, u in enumerate(pessoas)))
    if not valendo:
        saida("Ensaio: nada mudou. Rode com --valendo para gravar."); return len(sem)
    ids = [u.id for u in pessoas]
    tarefas = 0
    for v in sem:
        resp_setor.gravar(db, v, ids)
    db.flush()
    for v in sem:
        pares = [(t, r) for t, r in g.sem_dono_com_responsavel(db, v.empresa_id) if t.setor_id == setor.id]
        tarefas += g.atribuir_sem_dono(db, pares)
    db.commit()
    saida(f"Gravado: {len(sem)} empresa(s), {tarefas} tarefa(s) aberta(s) passaram a ter dono.")
    from app.seguranca import log_event
    log_event("EDICAO_REGISTRO_CRITICO", tabela="empresa_setor_responsavel", lote=True,
              origem="console_acertos_setor_cliente", empresas=len(sem), tarefas=tarefas)
    return len(sem)


def v_emp(db, v):
    return db.get(Empresa, v.empresa_id)


def aplicar_todas(db, so, valendo=False, saida=print):
    setor = _setor_cliente(db)
    if not so:
        saida("Use --so para escolher as obrigações (a de aplicação financeira deve ficar de fora)."); return 0
    obr = [o for o in db.query(Obrigacao).filter(Obrigacao.ativa == True, Obrigacao.setor_id == setor.id).all()
           if any(x.lower() in (o.nome + " " + (o.mininome or "")).lower() for x in so)]
    n = 0
    for o in obr:
        ja = (o.alvo_modo or "regra") == "regra" and not o.aplica_regimes and not o.aplica_segmentos
        saida(f"== {o.nome}: hoje {o.alvo_modo or 'regra'}"
              + (" (já vale para todas)" if ja else " -> passa a valer para todas"))
        if not ja:
            n += 1
            if valendo:
                o.alvo_modo, o.aplica_regimes, o.aplica_segmentos = "regra", None, None
    if valendo:
        db.commit()
        from app.seguranca import log_event
        log_event("EDICAO_REGISTRO_CRITICO", tabela="obrigacao", lote=True,
                  origem="console_acertos_setor_cliente", aplicar_todas=n)
        saida(f"Gravado: {n} obrigação(ões) valendo para todas.")
    else:
        saida("Ensaio: nada mudou. Rode com --valendo para gravar.")
    return n


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--responsavel", action="append")
    ap.add_argument("--empresa", action="append")
    ap.add_argument("--aplicar-todas", action="store_true")
    ap.add_argument("--so", action="append")
    ap.add_argument("--valendo", action="store_true")
    a = ap.parse_args()
    db = SessionLocal()
    try:
        if a.aplicar_todas:
            aplicar_todas(db, a.so, a.valendo)
        else:
            responsaveis(db, a.responsavel, a.empresa, a.valendo)
    finally:
        db.close()
