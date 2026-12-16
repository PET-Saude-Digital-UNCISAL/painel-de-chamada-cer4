"""Decorators de autenticacao/autorizacao para as views da area interna
(sistema institucional). O login de UsuarioSistema e proprio (nao usa o
`User` do Django); quem esta logado vem de `core.sessao`.
"""

from functools import wraps

from django.http import JsonResponse
from django.shortcuts import redirect, render

from core.sessao import usuario_staff_da_sessao


def _requisicao_ajax(request):
    """Distingue uma chamada AJAX/fetch de uma navegacao normal de pagina,
    pra decidir se a resposta de erro deve ser JSON (pro JS tratar) ou um
    redirect/render de pagina inteira."""
    return request.headers.get("x-requested-with") == "XMLHttpRequest" or request.content_type == "application/json"


def _exigir_staff(request):
    """Devolve `(usuario, None)` se ha colaborador ativo logado, ou
    `(None, resposta)` com a resposta de "autenticacao necessaria"."""
    usuario = usuario_staff_da_sessao(request)
    if usuario:
        return usuario, None
    if _requisicao_ajax(request):
        return None, JsonResponse({"ok": False, "erro": "Autenticação necessária."}, status=401)
    return None, redirect("login")


def staff_required(view_func):
    """Exige apenas que exista um UsuarioSistema ativo logado na sessao,
    sem checar permissao especifica nenhuma. Views que precisam de uma
    permissao pontual devem usar `permissao_requerida` em vez deste."""
    @wraps(view_func)
    def _wrapped(request, *args, **kwargs):
        usuario, resposta = _exigir_staff(request)
        if resposta:
            return resposta
        request.staff_usuario = usuario
        return view_func(request, *args, **kwargs)
    return _wrapped


def permissao_requerida(permissao):
    """Exige que o usuário staff logado tenha a permissão informada,
    de acordo com o nível de acesso dele (ver NivelAcessoPermissao).

    Deve ser aplicado a views já cobertas por login (implica staff_required
    caso a view ainda não tenha essa checagem)."""
    def decorator(view_func):
        @wraps(view_func)
        def _wrapped(request, *args, **kwargs):
            from apps.core_domain.permissions import usuario_tem_permissao

            usuario, resposta = _exigir_staff(request)
            if resposta:
                return resposta
            if not usuario_tem_permissao(usuario, permissao):
                if _requisicao_ajax(request):
                    return JsonResponse(
                        {"ok": False, "erro": "Seu nível de acesso não tem permissão para esta ação."},
                        status=403,
                    )
                return render(request, "core/acesso_negado.html", {"usuario": usuario}, status=403)
            request.staff_usuario = usuario
            return view_func(request, *args, **kwargs)
        return _wrapped
    return decorator
