"""Views do dominio de autenticacao: login, cadastro e logout do paciente
e do staff (o staff tambem entra por aqui antes de cair no sistema interno).

A sessao e lida/gravada so por `core.sessao`; a regra de CPF + senha vive em
`core.services.autenticacao` (via LoginPacienteForm).
"""

from django.db import IntegrityError
from django.shortcuts import redirect, render
from django.views.decorators.clickjacking import xframe_options_sameorigin
from django.views.decorators.http import require_POST

from apps.core_domain.auditoria import sem_ator
from core.forms import CadastroPacienteForm, LoginPacienteForm
from core.services import get_cadastro_context, get_login_context
from core.services.limite_login import ip_do_cliente
from core.sessao import (
    encerrar_sessao,
    iniciar_sessao_paciente,
    iniciar_sessao_staff,
    usuario_staff_da_sessao,
)


@xframe_options_sameorigin
def login_view(request):
    """Tela de Login — autentica paciente ou staff pelo CPF + senha."""
    if (
        request.method != "POST"
        and request.GET.get("interno") != "1"
        and usuario_staff_da_sessao(request)
    ):
        return redirect("sistema-interno")

    if request.method == "POST":
        form = LoginPacienteForm(request.POST, ip=ip_do_cliente(request))
        if form.is_valid():
            usuario = form.cleaned_data.get("usuario_autenticado")
            if usuario:
                iniciar_sessao_staff(request, usuario)
                return redirect("sistema-interno")

            iniciar_sessao_paciente(request, form.cleaned_data["paciente_autenticado"])
            return redirect("area-paciente")

        context = {**get_login_context(), "form": form}
        return render(request, "mobile/login.html", context)

    context = {**get_login_context(), "form": LoginPacienteForm()}
    return render(request, "mobile/login.html", context)


@xframe_options_sameorigin
@sem_ator
def cadastro_view(request):
    """Tela de Cadastro — persiste o paciente no banco com tratamento de erros."""
    if request.method == "POST":
        form = CadastroPacienteForm(request.POST)
        if form.is_valid():
            try:
                paciente = form.save()
                iniciar_sessao_paciente(request, paciente)
                return redirect("login")
            except IntegrityError:
                form.add_error(None, "Erro ao salvar: CPF ou e-mail já cadastrado.")

        context = {**get_cadastro_context(), "form": form}
        return render(request, "mobile/cadastro.html", context)

    context = {**get_cadastro_context(), "form": CadastroPacienteForm()}
    return render(request, "mobile/cadastro.html", context)


@require_POST
def logout_view(request):
    """Encerra a sessao (paciente ou staff, tanto faz quem esta logado) e
    manda de volta pro login. Somente POST (com CSRF): um GET deslogaria o
    usuario so por abrir um link ou carregar uma imagem de outra pagina."""
    encerrar_sessao(request)
    return redirect("login")
