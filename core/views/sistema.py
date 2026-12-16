"""Views da area interna ("sistema"): dashboard de monitoramento e metricas,
configuracoes, gestao de qualidade, pesquisa de satisfacao, auditoria de
percurso, meu perfil, sincronizacao de agendamentos, e as ferramentas de
desenvolvimento (paineis de mock, tela generica por slug). Quarta e ultima
fatia da divisao por dominio da Fase 3 -- com ela, _legacy.py fica vazio.
"""

import csv
from datetime import timedelta

from django import forms
from django.conf import settings
from django.db import IntegrityError, transaction
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.http import urlencode
from django.views.decorators.clickjacking import xframe_options_sameorigin
from django.views.decorators.http import require_POST

from core.auth_decorators import permissao_requerida, staff_required
from core.dev_builders import build_fake_screen_list, build_mocked_screen_payload
from core.forms import (
    AlterarSenhaForm,
    MeuPerfilForm,
    PacientePerfilForm,
    UsuarioSistemaForm,
)
from core.importer import process_appointment_file
from core.models import (
    Agendamento,
    EncaixePaciente,
    NivelAcessoPermissao,
    UsuarioSistema,
)
from core.services import (
    dashboard,
    get_auditoria_percurso_context,
    get_screen_context,
    list_patient_screens,
)
from core.sessao import (
    SESSAO_STAFF,
    concluir_troca_de_senha,
    paciente_da_sessao,
    troca_de_senha_pendente,
    usuario_staff_da_sessao,
)


@xframe_options_sameorigin
@staff_required
def dashboard_monitoramento_view(request):
    """Renderiza o dashboard de monitoramento com dados reais do banco."""
    hoje = dashboard.hoje()
    indicadores = dashboard.indicadores_do_dia()
    total_hoje = indicadores["total"]
    pendentes = indicadores["pendentes"]
    usuario = usuario_staff_da_sessao(request)
    agora = timezone.localtime()
    context = {
        "page_title": "Monitoramento do Fluxo",
        "current_time": agora.strftime("%H:%M"),
        "current_date": dashboard.data_por_extenso(agora),
        "system_status": "Sistema online",
        "user": {
            "initial": (usuario.nome_completo[0] if usuario else "F"),
            "name": usuario.nome_completo if usuario else "Funcionário",
            "role": usuario.get_nivel_acesso_display() if usuario else "Gestão da recepção",
        },
        "kpis": [
            {
                "title": "Check-ins recebidos",
                "value": str(total_hoje),
                "footer": "TOTAL VALIDADO",
                "is_primary": True,
                "badge_class": "green",
                "badge_text": "HOJE",
                "badge_direction": "up",
            },
            {
                "title": "Em fluxo",
                "value": str(indicadores["em_fluxo"]),
                "footer": "na fila ou em atendimento",
                "badge_class": "green",
                "badge_text": "ESTÁVEL",
                "badge_direction": "up",
            },
            {
                "title": "Pendências",
                "value": str(pendentes),
                "footer": "aguardando validação ou chamada",
                "badge_class": "green" if pendentes < 20 else "red",
                "badge_text": "NORMAL" if pendentes < 20 else "ALERTA",
                "badge_direction": "up",
            },
            {
                "title": "Atendimentos Concluídos",
                "value": str(indicadores["concluidos"]),
                "footer": "HOJE",
                "badge_class": "green",
                "badge_text": "CONCLUÍDO",
                "badge_direction": "up",
            },
        ],
        "chart": {
            "title": "Visão Geral do Fluxo",
            "subtitle": "Entrada de pacientes por dia (últimos 7 dias)",
            "bars": dashboard.contagem_por_dia(hoje - timedelta(days=6), hoje, "D"),
        },
        "usuario_logado": usuario,
        "interno": request.GET.get("interno") == "1",
    }
    for barra in context["chart"]["bars"]:
        barra["label"] = barra["label"].upper()[:3]
    return render(request, "system/dashboard_monitoramento.html", context)


@staff_required
def dashboard_metrics_api(request):
    """Endpoint JSON usado pelos graficos do dashboard de monitoramento:
    aplica os mesmos filtros da tela (periodo, turno, tipo de atendimento)
    e devolve totais, percentuais e a serie historica dos ultimos dias."""
    form = dashboard.DashboardFiltrosForm(request.GET)
    if not form.is_valid():
        return JsonResponse({"ok": False, "erros": form.errors.get_json_data()}, status=400)
    return JsonResponse(dashboard.metricas_dashboard(form.cleaned_data))


@staff_required
def qualidade_metrics_api(request):
    """Endpoint JSON com as metricas de qualidade (notas medias por
    categoria da pesquisa de satisfacao) usado pela tela de Gestao de
    Qualidade."""
    form = dashboard.QualidadeFiltrosForm(request.GET)
    if not form.is_valid():
        return JsonResponse({"ok": False, "erros": form.errors.get_json_data()}, status=400)
    return JsonResponse(dashboard.metricas_qualidade(form.cleaned_data["days"]))


@xframe_options_sameorigin

def configuracoes_view(request):

    """Manage access settings and persist institutional users."""

    from apps.core_domain.permissions import niveis_gerenciaveis, usuario_tem_permissao

    usuario_logado = usuario_staff_da_sessao(request)

    is_admin = bool(usuario_logado and usuario_tem_permissao(usuario_logado, "usuarios"))

    pode_deletar = bool(usuario_logado and usuario_tem_permissao(usuario_logado, "deletar"))

    pode_ver_auditoria = bool(usuario_logado and usuario_tem_permissao(usuario_logado, "auditoria"))

    tabela_vazia = not UsuarioSistema.objects.exists()

    # So deixa ver a tela se ja for staff autenticado, ou se ainda nao
    # existir nenhum usuario (bootstrap do primeiro admin).
    if not usuario_logado and not tabela_vazia:

        return redirect("login")

    # O modulo de Configuracoes inteiro (niveis de acesso e gestao de usuarios)
    # exige a permissao "usuarios": recepcionista nao entra, nem para leitura.
    if usuario_logado and not is_admin:

        return render(request, "core/acesso_negado.html", {"usuario": usuario_logado}, status=403)



    niveis_permitidos = niveis_gerenciaveis(usuario_logado)
    form = UsuarioSistemaForm(niveis_permitidos=niveis_permitidos)
    edit_form = None

    edit_user = None

    if request.method == "POST":

        # Permite criar o primeiro usuário mesmo sem sessão de admin

        if not is_admin and not tabela_vazia:

            return redirect("sistema-interno")

        action = request.POST.get("action", "create")

        user_id = request.POST.get("usuario_id")



        if action == "create":

            form = UsuarioSistemaForm(request.POST, niveis_permitidos=niveis_permitidos)

            if form.is_valid():

                form.save()

                return _configuracoes_redirect(request, "criado")

        else:

            edit_user = get_object_or_404(UsuarioSistema, pk=user_id)
            # Coordenacao nao mexe em contas de nivel superior ou igual.
            if edit_user.nivel_acesso not in niveis_permitidos and action != "delete":
                return render(request, "core/acesso_negado.html", {"usuario": usuario_logado}, status=403)

            if action == "update":

                edit_form = UsuarioSistemaForm(
                    request.POST, instance=edit_user, niveis_permitidos=niveis_permitidos
                )

                if edit_form.is_valid():

                    edit_form.save()

                    return _configuracoes_redirect(request, "atualizado")

            elif action == "toggle":

                edit_user.usuario_ativo = not edit_user.usuario_ativo

                edit_user.save(update_fields=("usuario_ativo", "atualizado_em"))

                return _configuracoes_redirect(request, "status")

            elif action == "delete":

                # Excluir e exclusivo de quem tem a permissao "deletar" (Super Admin
                # por padrao); "usuarios" so cobre criar/editar/ativar.
                if not pode_deletar:

                    return render(request, "core/acesso_negado.html", {"usuario": usuario_logado}, status=403)

                edit_user.delete()

                return _configuracoes_redirect(request, "excluido")



    todos_usuarios = UsuarioSistema.objects.all()



    # Paginação: 10 usuários por página

    from django.core.paginator import Paginator

    paginator = Paginator(todos_usuarios, 10)

    pagina_atual = request.GET.get("pagina", 1)

    page_obj = paginator.get_page(pagina_atual)



    from apps.core_domain.permissions import mapa_permissoes_por_nivel

    context = {

        "usuario_form": form,

        "edit_form": edit_form,

        "edit_user": edit_user,

        "usuarios": page_obj,

        "page_obj": page_obj,

        "is_admin": is_admin,

        "pode_deletar": pode_deletar,
        "niveis_gerenciaveis": [
            (valor, rotulo) for valor, rotulo in UsuarioSistema.NivelAcesso.choices if valor in niveis_permitidos
        ],
        "niveis_gerenciaveis_valores": niveis_permitidos,

        "pode_ver_auditoria": pode_ver_auditoria,

        "pode_criar": is_admin or tabela_vazia,

        "permissoes_por_nivel": mapa_permissoes_por_nivel(),

        "pode_editar_permissoes": bool(
            usuario_logado and usuario_logado.nivel_acesso == UsuarioSistema.NivelAcesso.SUPER_ADMIN
        ),

        "salvar_permissoes_url": reverse("salvar-permissoes-nivel"),

        "usuario_logado": usuario_logado,

        "usuarios_ativos": todos_usuarios.filter(usuario_ativo=True).count(),

        "abrir_gestao_usuarios": request.GET.get("modulo") == "usuarios" or request.method == "POST",

        "resultado": request.GET.get("resultado", ""),

        "interno": request.GET.get("interno") == "1",

        "configuracoes_action_url": (

            f"{reverse('configuracoes')}?interno=1"

            if request.GET.get("interno") == "1"

            else reverse("configuracoes")

        ),

    }

    return render(request, "system/configuracoes.html", context)


def _configuracoes_redirect(request, resultado):

    """Mantém formulários de configurações dentro do painel quando abertos nele."""

    if request.GET.get("interno") == "1":

        query = urlencode({"tela": "configuracoes", "modulo": "usuarios", "resultado": resultado})
        return redirect(f"{reverse('sistema-interno')}?{query}")
    query = urlencode({"modulo": "usuarios", "resultado": resultado})
    return redirect(f"{reverse('configuracoes')}?{query}")


@require_POST
@staff_required
def salvar_permissoes_nivel_view(request):
    """Persiste as permissões de um nível de acesso (Controle de Níveis de
    Acesso, em Configurações). Somente Super Admin pode alterar — editar a
    própria hierarquia é mais sensível que gerenciar usuários."""
    import json

    usuario = request.staff_usuario
    if usuario.nivel_acesso != UsuarioSistema.NivelAcesso.SUPER_ADMIN:
        return JsonResponse(
            {"ok": False, "erro": "Apenas Super Admin pode alterar permissões de níveis de acesso."},
            status=403,
        )

    try:
        payload = json.loads(request.body or "{}")
    except (ValueError, TypeError):
        return JsonResponse({"ok": False, "erro": "Corpo da requisição inválido."}, status=400)

    nivel_acesso = payload.get("nivel_acesso")
    permissoes = payload.get("permissoes")

    niveis_validos = {valor for valor, _ in UsuarioSistema.NivelAcesso.choices}
    permissoes_validas = {valor for valor, _ in NivelAcessoPermissao.Permissao.choices}

    if nivel_acesso not in niveis_validos or not isinstance(permissoes, dict):
        return JsonResponse({"ok": False, "erro": "Dados inválidos."}, status=400)

    with transaction.atomic():
        for chave, ativo in permissoes.items():
            if chave not in permissoes_validas:
                continue
            NivelAcessoPermissao.objects.update_or_create(
                nivel_acesso=nivel_acesso,
                permissao=chave,
                defaults={"ativo": bool(ativo)},
            )

    return JsonResponse({"ok": True})


def health_check_view(request):

    """Endpoint simples pro serviço de deploy (Render) confirmar que a
    aplicacao esta no ar."""

    return JsonResponse({"status": "healthy"})


@xframe_options_sameorigin

def home_view(request):

    """Entrada do painel isolado, limitada aos dois fluxos do produto."""

    request.session.pop(SESSAO_STAFF, None)

    return render(request, "display/home.html", {"title": "Painel de desenvolvimento"})


def sistema_interno_figma_view(request):

    """Shell do sistema interno com o Drawer aprovado no Figma."""

    from apps.core_domain.permissions import usuario_tem_permissao

    usuario = usuario_staff_da_sessao(request)

    if not usuario:

        return redirect("login")

    pode_configuracoes = usuario_tem_permissao(usuario, "usuarios")

    screens = {

        "auditoria": {"label": "Atendimentos do Dia", "path": f"{reverse('screen-auditoria-percurso-seguranca')}?interno=1"},

        "monitoramento": {"label": "Dashboard", "path": f"{reverse('dashboard-monitoramento')}?interno=1"},

        "qualidade": {"label": "Gestao de Qualidade", "path": f"{reverse('gestao_qualidade')}?interno=1"},

        "configuracoes": {"label": "Configuracoes", "path": f"{reverse('configuracoes')}?interno=1"},

        "perfil": {"label": "Meu Perfil", "path": f"{reverse('meu-perfil')}?interno=1"},

        # Acesso institucional: intencionalmente fora do Drawer do Figma.

        "login": {"label": "Login", "path": f"{reverse('login')}?interno=1"},

        "cadastro": {"label": "Cadastro", "path": f"{reverse('cadastro')}?interno=1"},

    }

    chaves_menu = [

        key

        for key in ("auditoria", "monitoramento", "qualidade", "configuracoes", "perfil")

        if key != "configuracoes" or pode_configuracoes

    ]

    active_key = request.GET.get("tela", "auditoria")

    if active_key not in screens or (active_key in ("configuracoes",) and not pode_configuracoes):

        active_key = "auditoria"

    navigation_items = [{"key": key, **screens[key]} for key in chaves_menu]

    return render(request, "system/sistema_interno.html", {

        "navigation_items": navigation_items,

        "active_key": active_key,

        "active_screen": screens[active_key],

    })


def screen_view(request, screen_slug):

    """Thin view: only render context produced by the application service."""

    context = get_screen_context(screen_slug)

    if context is None:

        raise Http404("Tela não encontrada")

    return render(request, "core/screen.html", context)


@xframe_options_sameorigin

@permissao_requerida("checkin")

def auditoria_percurso_seguranca_view(request):

    """Tela "Atendimentos do Dia": o modo de atendimento da recepcao (lista/kanban,
    chamar, iniciar, concluir, encaixe, importar/sincronizar agendamentos).

    Exige a permissao `checkin` (Modulo de Atendimento). NAO e a tela de
    auditoria de logs -- esta fica em Configuracoes e usa `auditoria`."""

    hoje = timezone.localdate()
    resultado_import = None

    if request.method == "POST":

        arquivo = request.FILES.get("arquivo_import")

        if arquivo:

            try:
                data_post = forms.DateField(required=False).clean(request.POST.get("data_alvo", "")) or hoje
            except forms.ValidationError:
                data_post = hoje
            resultado_import = process_appointment_file(arquivo, target_date=data_post)



    filtros = {

        "q": request.GET.get("q", ""),

        "data": request.GET.get("data", ""),

        "data_inicio": request.GET.get("data_inicio", ""),

        "data_fim": request.GET.get("data_fim", ""),

        "setor": request.GET.get("setor", ""),

        "status": request.GET.get("status", ""),

        "apenas_alertas": request.GET.get("apenas_alertas", ""),

    }



    context = get_auditoria_percurso_context(filtros)

    context["interno"] = request.GET.get("interno") == "1"

    context["usuario_logado"] = usuario_staff_da_sessao(request)



    context["total_agendamentos"] = Agendamento.objects.filter(data_agendamento=hoje).count()

    context["aguardando_checkin"] = Agendamento.objects.filter(

        data_agendamento=hoje, status=Agendamento.Status.AGENDADO

    ).count()

    context["checkin_realizado"] = Agendamento.objects.filter(

        data_agendamento=hoje, status=Agendamento.Status.CHECKIN_REALIZADO

    ).count()

    context["resultado_import"] = resultado_import

    from core.models import EncaixePaciente
    STATUS_DISPLAY = {
        EncaixePaciente.Status.VALIDACAO: "EM VALIDAÇÃO",
        EncaixePaciente.Status.AGUARDANDO: "AGUARDANDO",
        EncaixePaciente.Status.CHAMADO: "CHAMADO",
        EncaixePaciente.Status.ATENDIMENTO: "EM ATENDIMENTO",
        EncaixePaciente.Status.CONCLUIDO: "FINALIZADO",
    }
    context["STATUS_DISPLAY"] = STATUS_DISPLAY

    KANBAN_COLUMNS = [
        (EncaixePaciente.Status.VALIDACAO, "EM VALIDAÇÃO", "wait"),
        (EncaixePaciente.Status.AGUARDANDO, "AGUARDANDO", "wait"),
        (EncaixePaciente.Status.CHAMADO, "CHAMADO", "ok"),
        (EncaixePaciente.Status.ATENDIMENTO, "EM ATENDIMENTO", "ok"),
        (EncaixePaciente.Status.CONCLUIDO, "FINALIZADO", "ok"),
    ]

    kanban_columns = []
    for status_val, title, color in KANBAN_COLUMNS:
        pts = [p for p in context["pacientes"] if p.get("status_raw") == status_val]
        kanban_columns.append({
            "title": title,
            "color": color,
            "count": len(pts),
            "patients": pts,
            "footer_text": f"{len(pts)} paciente(s)",
        })
    context["kanban_columns"] = kanban_columns


    if request.GET.get("export") == "csv":

        response = HttpResponse(content_type="text/csv")

        response["Content-Disposition"] = 'attachment; filename="auditoria_percurso_seguranca.csv"'



        writer = csv.writer(response)

        writer.writerow(

            [

                "Ordem",

                "Ficha",

                "Paciente",

                "CPF",

                "Check-in",

                "Entrada Fila",

                "Chamada",

                "Encerramento",

                "Status",

                "Setor",

                "Data Referência",

                "Badges",

                "Log",

            ]

        )



        for paciente in context["pacientes"]:

            writer.writerow(

                [

                    paciente.get("ordem", ""),

                    paciente.get("ficha", ""),

                    paciente.get("nome", ""),

                    paciente.get("cpf", ""),

                    paciente.get("check_in", ""),

                    paciente.get("entrada_fila", ""),

                    paciente.get("chamada", ""),

                    paciente.get("encerramento", ""),

                    paciente.get("status", ""),

                    paciente.get("setor", ""),

                    paciente.get("data_referencia", ""),

                    " | ".join(paciente.get("badges", [])),

                    paciente.get("log", ""),

                ]

            )

        return response



    return render(request, "system/auditoria_percurso_seguranca.html", context)


def dev_mock_list_view(request):

    """Hidden route for isolated front-end work with generated fake cards."""

    if not settings.DEBUG:

        raise Http404("Not found")



    try:
        qty = forms.IntegerField(required=False).clean(request.GET.get("qty")) or 6
    except forms.ValidationError:
        qty = 6

    context = {

        "title": "Painel de Desenvolvimento Isolado",

        "mobile_group": {

            "title": "Telas Mobile",

            "path": reverse("painel-pacientes"),

            "count": len(list_patient_screens()),

            "desc": "Telas do fluxo do paciente (identificação, check-in, fila, chamada, etc.)",

        },

        "tv_group": {

            "title": "Painel de Chamada",

            "path": reverse("painel-chamada"),

            "desc": "Painel TV em tempo real com WebSocket e áudio",

        },

        "system_group": {

            "title": "Sistema Interno",

            "path": reverse("login"),

            "desc": "Área institucional: colaboradores, gerência e SuperAdmin",

        },

        "fake_cards": build_fake_screen_list(quantity=max(1, min(qty, 20))),

    }

    return render(request, "core/dev_preview.html", context)


def dev_mock_screen_view(request, screen_slug):

    """Hidden route to render one mocked screen without full DB setup."""

    if not settings.DEBUG:

        raise Http404("Not found")



    use_factory = request.GET.get("factory", "0") == "1"

    context = build_mocked_screen_payload(screen_slug=screen_slug, use_factory=use_factory)

    return render(request, "core/screen.html", context)


@xframe_options_sameorigin

@staff_required

def gestao_qualidade_view(request):

    """Tela de Gestao de Qualidade -- so renderiza o shell; os numeros em
    si vem via qualidade_metrics_api, consumido pelo JS da pagina."""

    return render(request, 'system/gestao_qualidade.html', {

        "interno": request.GET.get("interno") == "1",

        "usuario_logado": usuario_staff_da_sessao(request),

    })


@xframe_options_sameorigin

def pesquisa_satisfacao_view(request):

    """Tela de pesquisa de satisfacao mostrada ao paciente logo apos a
    conclusao do atendimento (ver concluir_atendimento_view, que monta o
    redirect_url pra cá com o CPF). Se o CPF vier na URL, busca o nome do
    paciente so pra personalizar a saudacao -- a resposta em si e
    anonima/por CPF, nao exige login."""

    cpf = request.GET.get("cpf", "")

    paciente_nome = ""

    if cpf:

        from apps.core_domain.models import EncaixePaciente

        encaixe = EncaixePaciente.objects.filter(

            cpf=cpf,

        ).order_by("-criado_em").first()

        if encaixe:

            paciente_nome = encaixe.nome_completo

    return render(request, 'mobile/pesquisa_satisfacao.html', {

        "cpf": cpf,

        "paciente_nome": paciente_nome,

    })


@xframe_options_sameorigin

def meu_perfil_view(request):

    """Tela "Meu Perfil", compartilhada entre paciente e staff logados --
    edita dados basicos e troca de senha. As funcoes internas abaixo
    resolvem qual das duas sessoes (paciente ou staff) esta ativa e
    montam um contexto no mesmo formato pra ambos os casos."""

    from apps.core_domain.permissions import usuario_tem_permissao

    def _iniciais(nome):

        partes = (nome or "").split()

        return "".join(p[0] for p in partes[:2]).upper() or "?"



    def _ctx(interno, usuario, paciente, form, extra=None):

        # Prioridade: paciente > usuario (mesma regra usada para escolher a
        # instância exibida). O papel exibido precisa ser derivado da MESMA
        # instância, senão uma sessão com paciente e funcionário coexistindo
        # (ex.: navegador reaproveitado entre login interno e check-in mobile)
        # mostra nome/CPF do paciente junto com o cargo do funcionário.
        instancia = paciente or usuario

        nome = instancia.nome_completo if instancia else "Sem vínculo"

        if instancia is not None and instancia is paciente:
            papel = "Paciente"
        elif instancia is not None and instancia is usuario:
            papel = usuario.get_nivel_acesso_display()
        else:
            papel = "Paciente"

        ctx = {

            "interno": interno,
            "pode_configuracoes": bool(usuario and usuario_tem_permissao(usuario, "usuarios")),

            "usuario": usuario,

            "paciente": paciente,

            "form": form,

            "cpf_perfil": instancia.cpf if instancia else "",

            "nome_perfil": nome,

            "iniciais_perfil": _iniciais(nome),

            "papel_perfil": papel,

            "senha_form": AlterarSenhaForm(),
            "senha_obrigatoria": troca_pendente,
            "abrir_modal_senha": troca_pendente,
        }

        if extra:

            ctx.update(extra)

        return ctx



    interno = request.GET.get("interno") == "1"
    paciente = paciente_da_sessao(request)
    usuario = usuario_staff_da_sessao(request)
    # Senha provisoria: a unica coisa que o colaborador pode fazer e trocar.
    troca_pendente = bool(usuario) and troca_de_senha_pendente(request)
    if not paciente and not usuario:

        return render(request, "core/meu_perfil.html", _ctx(

            interno, None, None, MeuPerfilForm(),

            {"erro": "Sessão expirada. Faça login novamente."}

        ))



    FormClass = PacientePerfilForm if paciente else MeuPerfilForm

    instancia = paciente if paciente else usuario

    form = FormClass(instance=instancia) if instancia else FormClass()

    if request.method == "POST":

        if instancia is None:

            return render(request, "core/meu_perfil.html", _ctx(

                interno, None, None, FormClass(),

                {"erro": "Usuário não vinculado à sessão. Faça login novamente."}

            ))

        action = request.POST.get("action", "atualizar_perfil")

        if action == "trocar_senha":

            senha_form = AlterarSenhaForm(request.POST, instancia=instancia)

            if senha_form.is_valid():
                instancia.set_senha(senha_form.cleaned_data["nova_senha"])
                campos = ["senha_hash", "atualizado_em"]
                if isinstance(instancia, UsuarioSistema) and instancia.deve_trocar_senha:
                    instancia.deve_trocar_senha = False
                    campos.append("deve_trocar_senha")
                instancia.save(update_fields=campos)
                if troca_pendente:
                    concluir_troca_de_senha(request)
                    return redirect("sistema-interno")
                return render(request, "core/meu_perfil.html", _ctx(
                    interno, usuario, paciente, form, {"senha_sucesso": True}
                ))

            return render(request, "core/meu_perfil.html", _ctx(

                interno, usuario, paciente, form,

                {"senha_form": senha_form, "abrir_modal_senha": True}

            ))

        form = FormClass(request.POST, instance=instancia)

        if form.is_valid():

            try:

                form.save()

                return render(request, "core/meu_perfil.html", _ctx(

                    interno, usuario, paciente, form, {"sucesso": True}

                ))

            except IntegrityError:

                form.add_error(None, "Erro ao salvar: dado já em uso por outro cadastro.")

    return render(request, "core/meu_perfil.html", _ctx(interno, usuario, paciente, form))


@staff_required
def dashboard_metrics_export(request):
    """Gera um CSV pra download com os mesmos filtros e dados do dashboard
    de monitoramento -- pensado pra alguem levar os numeros pra fora do
    sistema (planilha, relatorio)."""
    form = dashboard.DashboardFiltrosForm(request.GET)
    if not form.is_valid():
        return JsonResponse({"ok": False, "erros": form.errors.get_json_data()}, status=400)
    response = HttpResponse(content_type="text/csv")
    response["Content-Disposition"] = 'attachment; filename="dashboard_metrics.csv"'
    writer = csv.writer(response)
    writer.writerow(["Senha", "Paciente", "CPF", "Data", "Status", "Sala", "Criado em", "Chamado em"])
    for e in dashboard.filtrar_encaixes(form.cleaned_data).iterator():
        writer.writerow([
            e.senha,
            e.nome_completo,
            e.cpf,
            e.data_atendimento,
            e.status,
            e.sala,
            dashboard.formatar_data_hora(e.criado_em),
            dashboard.formatar_data_hora(e.chamado_em),
        ])
    return response


@staff_required
@require_POST
def sincronizar_agendamentos_view(request):
    """Aciona manualmente a sincronizacao de agendamentos do dia
    (core.integrador.sincronizar_agendamentos) a partir da tela -- mesma
    logica usada pelo comando de management, so que disparada por um
    clique em vez de agendada."""
    from core.integrador import sincronizar_agendamentos

    campo = forms.DateField(required=False)
    try:
        data_alvo = campo.clean(request.POST.get("data", ""))
    except forms.ValidationError:
        return JsonResponse({"ok": False, "erro": "Data inválida (use AAAA-MM-DD)."}, status=400)
    return JsonResponse(sincronizar_agendamentos(data_alvo=data_alvo))
