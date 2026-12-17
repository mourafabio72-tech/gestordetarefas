"""Leva ao SharePoint os documentos anexados ANTES de 2026-12-17 (pedido do Fábio).

Desde 17/12 o recibo do e-validador e a guia entregue vão sozinhos. O que já
estava no Tareffas aparece na tela Documentos como "Só no Tareffas". Este script
manda esses antigos pelo mesmo caminho: o que o cliente mandou pela rota dele,
o que a equipe pôs pela rota da equipe (o cliente não vê no portal).

Entra: tarefa CONCLUÍDA, que nunca foi ao Hub e tem ao menos um arquivo no volume.
Fica de fora: guia de tarefa ainda aberta (não foi entregue), empresa sem CNPJ.

    python console/levar_antigos_sharepoint.py                    ensaio: só conta
    python console/levar_antigos_sharepoint.py --empresa mariella só empresas com esse trecho (repete)
    python console/levar_antigos_sharepoint.py --desde 01/2026    competência a partir de
    python console/levar_antigos_sharepoint.py --valendo          manda

Com --valendo, cada tarefa entra na fila e é mandada na hora, uma a uma. Se o
console cair no meio, o que ficou na fila sai no job de 15 minutos, e o Hub não
duplica o que já recebeu. Rodar de novo não repete nada: tarefa que já foi
deixa de ser candidata.
"""
import argparse, sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.database import SessionLocal                       # noqa: E402
from app.models import Empresa, StatusTarefa, Tarefa         # noqa: E402
from app.services import hub_recebidos as hr, upload as up   # noqa: E402
from app.services.razao_social import formatar               # noqa: E402


def _ordem(comp):
    """'MM/AAAA' vira AAAAMM para comparar; inválida vira ''."""
    c = str(comp or "")
    return c[3:7] + c[0:2] if len(c) == 7 and c[2] == "/" else ""


def candidatas(db, empresas=None, desde=None):
    """(levar, deixadas): as tarefas que vão e, por motivo, quantas ficam."""
    q = (db.query(Tarefa).join(Empresa, Empresa.id == Tarefa.empresa_id)
         .filter(Tarefa.hub_envio.is_(None), Tarefa.status == StatusTarefa.CONCLUIDA)
         .filter((Tarefa.anexo_nome.isnot(None)) | (Tarefa.saida_nome.isnot(None))))
    levar, deixadas = [], Counter()
    for t in q.order_by(Tarefa.id).all():
        if empresas and not any(x.lower() in (t.empresa.razao_social or "").lower() for x in empresas):
            continue
        if desde and _ordem(t.competencia) < _ordem(desde):
            continue
        if not t.empresa.cnpj or not t.competencia:
            deixadas["empresa sem CNPJ ou tarefa sem competência"] += 1
            continue
        arquivos = hr.arquivos_para_o_hub(t)
        no_volume = [a for a in arquivos if up.caminho_do_anexo(a["arquivo"])]
        if not no_volume:
            deixadas["arquivo não está mais no volume"] += 1
            continue
        levar.append((t, arquivos, no_volume))
    return levar, deixadas


def rodar(db, empresas=None, desde=None, valendo=False, saida=print, cliente=None):
    levar, deixadas = candidatas(db, empresas, desde)
    por_empresa = Counter(formatar(t.empresa.razao_social) for t, _, _ in levar)
    arquivos = sum(len(v) for _, _, v in levar)
    equipe = sum(1 for _, _, v in levar for a in v if a["rota"] == hr.ROTA_EQUIPE)
    sumidos = sum(len(a) - len(v) for _, a, v in levar)
    saida(f"{len(levar)} tarefa(s), {arquivos} arquivo(s): {arquivos - equipe} do cliente e {equipe} da equipe.")
    if sumidos:
        saida(f"   {sumidos} arquivo(s) dessas tarefas não estão mais no volume e não vão.")
    for motivo, n in deixadas.items():
        saida(f"   Ficam de fora {n} tarefa(s): {motivo}.")
    for nome, n in sorted(por_empresa.items()):
        saida(f"   {n:>4}  {nome}")
    if not levar:
        return 0
    if not valendo:
        saida("Ensaio: nada foi mandado. Rode com --valendo para mandar.")
        return len(levar)
    if not hr.configurado():
        saida("RECEBIDOS_INTEGRACAO_TOKEN não está configurado: nada a fazer.")
        return 0
    for t, _, _ in levar:
        hr.por_na_fila(t)
    db.commit()
    resultado, falhas = Counter(), Counter()
    for i, (t, _, _) in enumerate(levar, 1):
        hr.enviar(db, t, cliente)
        resultado[t.hub_envio] += 1
        if t.hub_envio == "erro":
            falhas[formatar(t.empresa.razao_social)] += 1
        if i % 50 == 0:
            saida(f"   ... {i} de {len(levar)}")
    from app.seguranca import log_event
    log_event("EDICAO_REGISTRO_CRITICO", tabela="tarefa", lote=True, origem="console_levar_antigos_sharepoint",
              **{k or "nada": v for k, v in resultado.items()})
    saida(f"Mandadas ao Hub: {resultado['enviado'] + resultado['parcial']} tarefa(s)"
          + (f", {resultado['parcial']} com algum arquivo recusado" if resultado["parcial"] else "") + ".")
    if falhas:
        saida(f"{resultado['erro']} não entraram agora e ficam na fila de 15 minutos. Por empresa:")
        for nome, n in sorted(falhas.items()):
            saida(f"   {n:>4}  {nome}")
        saida("Se a empresa não estiver nos Recebidos do Hub com o mesmo CNPJ, cadastre lá: a fila tenta por 3 dias.")
    saida("A cópia do Hub para o SharePoint roda em seguida. Confira na coluna SharePoint da tela Documentos.")
    return len(levar)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--empresa", action="append")
    ap.add_argument("--desde", help="competência MM/AAAA")
    ap.add_argument("--valendo", action="store_true")
    a = ap.parse_args()
    if a.desde and not _ordem(a.desde):
        sys.exit("--desde no formato MM/AAAA, por exemplo 01/2026")
    db = SessionLocal()
    try:
        rodar(db, a.empresa, a.desde, a.valendo)
    finally:
        db.close()
