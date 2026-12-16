"""Contextos e regras de negocio do dominio de autenticacao.

Login, cadastro e a tela de "Acesso ao Portal" do paciente/staff.
"""

from datetime import date

from django.contrib.auth.hashers import make_password

from core.clock import SystemClock
from core.models import Paciente, UsuarioSistema
from core.services import limite_login
from core.usuarios_teste import atalhos_login_teste


def _cabecalho_recepcao_context(guiche: str = "RECEPÇÃO 3") -> dict:

    """Contexto compartilhado pelo cabeçalho das telas de Login e Cadastro."""

    now = SystemClock.now()

    return {

        "guiche": guiche,

        "data_atual_pt": formatar_data_pt(now.date()),

        "hora_atual": now.strftime("%H:%M"),

    }





def get_login_context() -> dict:

    """Contexto da tela de Login (Acesso ao Portal)."""

    return {

        "page_title": "Acesso ao Portal",

        "usuarios_teste": atalhos_login_teste(),

        **_cabecalho_recepcao_context(),

    }





def get_cadastro_context() -> dict:

    """Contexto da tela de Cadastro (Criar Conta do paciente)."""

    return {

        "page_title": "Criar Conta",

        **_cabecalho_recepcao_context(),

    }





_DIAS_PT = ["Segunda-feira", "Terça-feira", "Quarta-feira", "Quinta-feira", "Sexta-feira", "Sábado", "Domingo"]

_MESES_PT = ["", "janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho", "agosto", "setembro", "outubro", "novembro", "dezembro"]





def formatar_data_pt(d: date) -> str:

    """Formata a data por extenso em portugues, ex.: "Segunda-feira, 03 de
    setembro de 2026" -- usada no cabecalho das telas de login/cadastro."""

    return f"{_DIAS_PT[d.weekday()]}, {d.day:02d} de {_MESES_PT[d.month]} de {d.year}"


def _custo_de_hash_sem_conta(senha: str) -> None:
    """Quando o CPF nao existe, gasta o mesmo tempo de um hash real. Sem isso,
    o tempo de resposta revelaria quais CPFs tem conta (o proprio
    `ModelBackend` do Django faz o mesmo)."""
    make_password(senha)


def autenticar_usuario_sistema(cpf: str, senha: str) -> UsuarioSistema | None:
    """Retorna o colaborador se CPF e senha conferem e a conta esta ativa."""
    usuario = UsuarioSistema.objects.filter(cpf=cpf, usuario_ativo=True).first()
    if usuario is None:
        _custo_de_hash_sem_conta(senha)
        return None
    return usuario if usuario.checar_senha(senha) else None


def autenticar_paciente(cpf: str, senha: str, ip: str = "") -> Paciente | None:
    """Retorna o Paciente se CPF e senha conferem e a conta esta ativa.
    Levanta LoginBloqueado se o CPF/IP estourou o limite de tentativas."""
    return _com_limite(cpf, ip, lambda: _paciente_ativo_com_senha(cpf, senha))


def _paciente_ativo_com_senha(cpf: str, senha: str) -> Paciente | None:
    paciente = Paciente.objects.filter(cpf=cpf, paciente_ativo=True).first()
    if paciente is None:
        _custo_de_hash_sem_conta(senha)
        return None
    return paciente if paciente.checar_senha(senha) else None

def autenticar_credenciais(cpf: str, senha: str, ip: str = "") -> tuple[UsuarioSistema | None, Paciente | None]:
    """Login unico para colaborador e paciente: tenta primeiro como
    UsuarioSistema e, se nao der, como Paciente. Retorna `(usuario, paciente)`
    com no maximo um dos dois preenchido; `(None, None)` = credenciais
    invalidas. E o unico lugar com essa regra -- usado pelo formulario de
    login e pela API. Levanta LoginBloqueado apos muitas falhas seguidas."""
    def tentar():
        usuario = autenticar_usuario_sistema(cpf, senha)
        return usuario or _paciente_ativo_com_senha(cpf, senha)

    conta = _com_limite(cpf, ip, tentar)
    if isinstance(conta, UsuarioSistema):
        return conta, None
    return None, conta


def _com_limite(cpf: str, ip: str, tentar):
    """Roda `tentar` (devolve a conta ou None) contando falhas por CPF e IP."""
    limite_login.exigir_livre(cpf, ip)
    conta = tentar()
    if conta is None:
        limite_login.registrar_falha(cpf, ip)
    else:
        limite_login.limpar(cpf)
    return conta
