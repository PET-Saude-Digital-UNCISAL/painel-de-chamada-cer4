"""Context processors do projeto (registrados em settings.TEMPLATES).

Disponibilizam em todos os templates o que antes cada view do sistema
interno montava a mao no seu contexto."""

from django.utils.functional import SimpleLazyObject

from core.models import UsuarioSistema


def _usuario_da_sessao(request):
    uid = request.session.get("staff_usuario_id")
    return UsuarioSistema.objects.filter(pk=uid).first() if uid else None


def sistema_interno(request):
    """`interno`: a tela esta aberta dentro do shell do sistema interno
    (?interno=1). `usuario_logado`: o UsuarioSistema da sessao, ou None --
    carregado sob demanda, so quando o template usa."""
    return {
        "interno": request.GET.get("interno") == "1",
        "usuario_logado": SimpleLazyObject(lambda: _usuario_da_sessao(request)),
    }
