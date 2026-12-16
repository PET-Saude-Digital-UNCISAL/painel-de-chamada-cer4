"""Sessao de login (staff e paciente) -- ponto unico de leitura e escrita.

O login do projeto e proprio (UsuarioSistema e Paciente nao usam o `User` do
Django), mas a sessao em si e a nativa (`django.contrib.sessions`). Antes, as
chaves da sessao e a busca do usuario logado estavam espalhadas por views e
decorators; agora tudo passa por aqui.
"""


from core.models import Paciente, UsuarioSistema

SESSAO_STAFF = "staff_usuario_id"
SESSAO_PACIENTE = "paciente_id"
SESSAO_TROCAR_SENHA = "staff_deve_trocar_senha"
def iniciar_sessao_staff(request, usuario: UsuarioSistema) -> None:
    """Abre sessao de colaborador, descartando qualquer sessao anterior
    (evita fixacao de sessao e mistura de staff com paciente)."""
    request.session.flush()
    request.session[SESSAO_STAFF] = usuario.pk
    if usuario.deve_trocar_senha:
        request.session[SESSAO_TROCAR_SENHA] = True
def iniciar_sessao_paciente(request, paciente: Paciente) -> None:
    """Abre sessao de paciente, descartando qualquer sessao anterior."""
    request.session.flush()
    request.session[SESSAO_PACIENTE] = paciente.pk


def encerrar_sessao(request) -> None:
    """Logout de qualquer perfil."""
    request.session.flush()


def usuario_staff_da_sessao(request) -> UsuarioSistema | None:
    """Colaborador logado, ou None. So vale se a conta continua ativa: um
    usuario desativado perde o acesso mesmo com a sessao ainda aberta."""
    uid = request.session.get(SESSAO_STAFF)
    if not uid:
        return None
    return UsuarioSistema.objects.filter(pk=uid, usuario_ativo=True).first()


def paciente_da_sessao(request) -> Paciente | None:
    """Paciente logado, ou None (conta inativa tambem vale como None)."""
    pid = request.session.get(SESSAO_PACIENTE)
    if not pid:
        return None
    return Paciente.objects.filter(pk=pid, paciente_ativo=True).first()


def troca_de_senha_pendente(request) -> bool:
    """True enquanto o colaborador logado ainda usa a senha provisoria."""
    return bool(request.session.get(SESSAO_TROCAR_SENHA))


def concluir_troca_de_senha(request) -> None:
    """Chamada depois que o colaborador definiu a propria senha. Troca a chave
    da sessao, como se faz sempre que as credenciais mudam."""
    request.session.pop(SESSAO_TROCAR_SENHA, None)
    request.session.cycle_key()
