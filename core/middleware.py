"""Middlewares do sistema interno."""
from django.conf import settings
from django.http import JsonResponse
from django.shortcuts import redirect
from django.urls import Resolver404, resolve, reverse

from core.sessao import troca_de_senha_pendente

# Unicas telas liberadas enquanto o colaborador usa a senha provisoria.
_LIBERADAS = {"meu-perfil", "logout", "login"}


class TrocaSenhaObrigatoriaMiddleware:
    """Prende o colaborador com senha provisoria na tela de Meu Perfil ate
    ele definir a propria senha. Le so a sessao (sem consulta ao banco)."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if troca_de_senha_pendente(request) and not self._liberada(request):
            if request.headers.get("x-requested-with") == "XMLHttpRequest":
                return JsonResponse(
                    {"ok": False, "erro": "Defina uma nova senha para continuar."}, status=403
                )
            return redirect(f"{reverse('meu-perfil')}?forcar=1")
        return self.get_response(request)

    @staticmethod
    def _liberada(request) -> bool:
        caminho = request.path_info
        if caminho.startswith((settings.STATIC_URL, settings.MEDIA_URL)):
            return True
        try:
            return resolve(caminho).url_name in _LIBERADAS
        except Resolver404:
            return True
