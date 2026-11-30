# Cadastro no Django Admin -- uso interno/tecnico (nao e a interface
# que a recepcao usa no dia a dia, essa fica nas telas do sistema
# interno). Util pra inspecionar/corrigir dados pontualmente.
from django.contrib import admin

from core.models import (
    Agendamento,
    EncaixePaciente,
    NivelAcessoPermissao,
    Paciente,
    PesquisaSatisfacao,
    TipoAtendimentoEncaixe,
    UsuarioSistema,
)


class TipoAtendimentoInline(admin.TabularInline):
    model = TipoAtendimentoEncaixe
    extra = 0


@admin.register(EncaixePaciente)
class EncaixePacienteAdmin(admin.ModelAdmin):
    list_display = ("senha", "nome_completo", "cpf", "data_atendimento", "posicao_fila", "status", "criado_em")
    list_filter = ("data_atendimento", "status", "origem")
    search_fields = ("nome_completo", "cpf", "senha")
    date_hierarchy = "data_atendimento"
    inlines = (TipoAtendimentoInline,)


@admin.register(UsuarioSistema)
class UsuarioSistemaAdmin(admin.ModelAdmin):
    list_display = ("nome_completo", "email_institucional", "nivel_acesso", "usuario_ativo")
    list_filter = ("nivel_acesso", "usuario_ativo")
    search_fields = ("nome_completo", "email_institucional", "cpf")
    exclude = ("senha_hash",)


@admin.register(Paciente)
class PacienteAdmin(admin.ModelAdmin):
    list_display = ("nome_completo", "cpf", "paciente_ativo", "criado_em")
    search_fields = ("nome_completo", "cpf")
    exclude = ("senha_hash",)


@admin.register(Agendamento)
class AgendamentoAdmin(admin.ModelAdmin):
    list_display = ("paciente", "data_agendamento", "hora_agendamento", "tipo_atendimento", "status")
    list_filter = ("status", "tipo_atendimento")
    search_fields = ("paciente__nome_completo", "paciente__cpf")
    date_hierarchy = "data_agendamento"
    autocomplete_fields = ("paciente",)


@admin.register(PesquisaSatisfacao)
class PesquisaSatisfacaoAdmin(admin.ModelAdmin):
    list_display = ("paciente_nome", "paciente_cpf", "nota", "criado_em")
    list_filter = ("nota",)
    search_fields = ("paciente_nome", "paciente_cpf")
    date_hierarchy = "criado_em"


@admin.register(NivelAcessoPermissao)
class NivelAcessoPermissaoAdmin(admin.ModelAdmin):
    list_display = ("nivel_acesso", "permissao", "ativo", "atualizado_em")
    list_filter = ("nivel_acesso", "ativo")
    list_editable = ("ativo",)
