"""Contextos do dominio de autenticacao: cabecalho das telas de Login e
Cadastro ("Acesso ao Portal")."""

from apps.core_domain.clock import SystemClock
from core.formatacao import data_por_extenso


def _cabecalho_recepcao_context(guiche: str = "RECEPÇÃO 3") -> dict:
    """Contexto compartilhado pelo cabeçalho das telas de Login e Cadastro."""
    now = SystemClock.now()
    return {
        "guiche": guiche,
        "data_atual_pt": data_por_extenso(now.date(), com_dia_semana=True),
        "hora_atual": now.strftime("%H:%M"),
    }


def get_login_context() -> dict:
    """Contexto da tela de Login (Acesso ao Portal)."""
    return {"page_title": "Acesso ao Portal", **_cabecalho_recepcao_context()}


def get_cadastro_context() -> dict:
    """Contexto da tela de Cadastro (Criar Conta do paciente)."""
    return {"page_title": "Criar Conta", **_cabecalho_recepcao_context()}
