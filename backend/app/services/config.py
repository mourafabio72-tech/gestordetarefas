"""Configurações do sistema (chave-valor). Notificações/alertas.
Valor vem do banco; se não houver, cai no default (variável de ambiente)."""
import os
from ..models import Configuracao

DEFAULTS = {
    "email_ativo": "1" if os.getenv("SMTP_HOST") else "0",
    "smtp_host": os.getenv("SMTP_HOST", ""),
    "smtp_port": os.getenv("SMTP_PORT", "587"),
    "smtp_user": os.getenv("SMTP_USER", ""),
    "smtp_pass": os.getenv("SMTP_PASS", ""),
    "smtp_from": os.getenv("SMTP_FROM", ""),
    "smtp_tls": os.getenv("SMTP_TLS", "1"),
    # WhatsApp pelo Konnect (desde 2026-12-09). A chave NÃO mora aqui: vem só
    # de KONNECT_API_KEY (services/whatsapp.py), nunca do banco nem da tela.
    # As chaves zap_* do ZapContábil saíram; linha antiga delas no banco é
    # ignorada por carregar(), que só lê o que está neste dicionário.
    "whatsapp_ativo": "1" if os.getenv("KONNECT_API_KEY") else "0",
    "alert_dias_antes": os.getenv("ALERT_DAYS_BEFORE", "3"),
    # Zero por padrão: o alerta é acompanhamento de tarefa entre quem executa e
    # quem supervisiona, não comunicado geral. Quem quiser a diretoria na cópia
    # sobe o número na tela.
    "alert_gestor_niveis": os.getenv("ALERT_GESTOR_NIVEIS", "0"),
    # Desligado por padrão: avisar o cliente é decisão de relacionamento, não de
    # controle interno, e ligado sem querer manda mensagem para cliente real.
    "alert_cliente": os.getenv("ALERT_CLIENTE", "0"),
    # Régua de cobrança ao cliente do documento que falta (cobranca_cliente.py).
    # Desligada pelo mesmo motivo: ligada sem querer manda e-mail a cliente real.
    "cobranca_cliente_ativo": "0",
    "cobranca_cliente_horario": "08:30",
    "cobranca_dias_antes": "3",          # cobra N dias antes do prazo (0 = não)
    "cobranca_intervalo_atraso": "3",    # atrasada: a cada M dias (0 = não insiste)
    # Disparo mensal: neste dia do mês cobra TODA empresa com pendência, sem
    # olhar prazo (pedido do Fábio, 2026-12-09). Vazio ou 0 = não. Roda no
    # horário da régua, depois do gerador do dia 1 (06:00).
    "cobranca_dia_mes": "1",
    # A régua pelo prazo (dias antes, no dia, atrasada). Desligada, sobra só o
    # disparo mensal.
    "cobranca_regua_prazo": "1",
    # Um horário por FAIXA de urgência, não um horário para tudo. Cada faixa
    # tem cadência natural própria: planejamento de manhã, o que vence hoje com
    # insistência, e o atrasado uma vez por dia, martelar o atrasado quatro
    # vezes ao dia é o que faz a pessoa parar de ler.
    # Escalonados de propósito: horários iguais entregariam três mensagens de
    # uma vez, que é pior que uma só.
    "horarios_a_vencer": "09:00",
    "horarios_vence_hoje": "09:30,15:00",
    "horarios_atrasada": "17:45",
    "public_url": os.getenv("PUBLIC_URL", "https://gestordetarefas.zoaria.com.br"),
    # IA (reforço do e-validador): OpenAI
    "ia_ativo": "1" if os.getenv("OPENAI_API_KEY") else "0",
    "openai_api_key": os.getenv("OPENAI_API_KEY", ""),
    "openai_model": os.getenv("OPENAI_MODEL", "gpt-4o-mini"),
    "openai_url": os.getenv("OPENAI_URL", "https://api.openai.com/v1/chat/completions"),
    # "Pergunte à IA": qual provedor responde. O e-validador continua na OpenAI;
    # este provedor só traduz pergunta em filtro (routes/ia.py).
    "ia_provedor": os.getenv("IA_PROVEDOR", "openai"),
    # NVIDIA NIM fala o mesmo protocolo da OpenAI, então muda endereço e modelo.
    "nvidia_api_key": os.getenv("NVIDIA_API_KEY", ""),
    # gemma-4-31b-it: o único que a conta do Fábio libera (testado no FinHub em
    # 2026-10-06). O nemotron-70b está no catálogo, mas dá 404 com esta chave.
    "nvidia_model": os.getenv("NVIDIA_MODEL", "google/gemma-4-31b-it"),
    "nvidia_url": os.getenv("NVIDIA_URL", "https://integrate.api.nvidia.com/v1/chat/completions"),
}
SEGREDOS = {"smtp_pass", "openai_api_key", "nvidia_api_key"}

# Modelo que o provedor tirou do catálogo (ele responde HTTP 410) -> substituto.
# A configuração salva no banco pode guardar o nome antigo; carregar() troca.
MODELOS_RETIRADOS = {
    "meta/llama-3.3-70b-instruct": "google/gemma-4-31b-it",   # 410 em 2026-10-06
}


def carregar(db) -> dict:
    cfg = dict(DEFAULTS)
    for row in db.query(Configuracao).all():
        if row.chave in DEFAULTS:
            cfg[row.chave] = row.valor
    for k in ("openai_model", "nvidia_model"):
        m = (cfg.get(k) or "").strip()
        cfg[k] = MODELOS_RETIRADOS.get(m, cfg.get(k))
    return cfg


def salvar(db, dados: dict):
    for k, v in dados.items():
        if k not in DEFAULTS:
            continue
        # segredo vazio => não sobrescreve (mantém o valor guardado)
        if k in SEGREDOS and (v is None or v == ""):
            continue
        row = db.query(Configuracao).filter(Configuracao.chave == k).first()
        if row:
            row.valor = str(v)
        else:
            db.add(Configuracao(chave=k, valor=str(v)))
    db.commit()


def para_api(cfg: dict) -> dict:
    """Mascara segredos para a tela: não devolve senha/apikey, só se está preenchido."""
    out = dict(cfg)
    for k in SEGREDOS:
        out[k + "_set"] = bool((cfg.get(k) or "").strip())
        out[k] = ""
    return out


def ativo(cfg: dict, chave: str) -> bool:
    return str(cfg.get(chave, "0")).lower() in ("1", "true")
