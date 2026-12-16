"""Consultas do dashboard de monitoramento e da gestao de qualidade.

Tudo que e filtro, agregacao e calculo de datas fica no ORM/forms do Django
(Count/Avg com filter=, DateField, timezone.localdate), em vez de loops em
Python e parsing manual de querystring. As views so validam a entrada e
devolvem o resultado.
"""
from datetime import timedelta

from django import forms
from django.db.models import Avg, Count, DurationField, ExpressionWrapper, F, Q, Value
from django.db.models.functions import Coalesce, Greatest, NullIf, Trim
from django.utils import timezone, translation
from django.utils.formats import date_format

from apps.core_domain.models import PesquisaSatisfacao
from core.models import EncaixePaciente

TURNOS = {
    "MANHA": Q(criado_em__hour__lt=12),
    "TARDE": Q(criado_em__hour__gte=12, criado_em__hour__lt=18),
    "NOITE": Q(criado_em__hour__gte=18),
}
SALA_PADRAO = "Sem sala"
_FALTA = Q(status=EncaixePaciente.Status.CONCLUIDO, justificativa__icontains="falta")


class DashboardFiltrosForm(forms.Form):
    """Filtros da tela (periodo, turno, tipo de atendimento). Datas invalidas
    viram erro de validacao (400), nao excecao (500)."""

    start_date = forms.DateField(required=False)
    end_date = forms.DateField(required=False)
    shift = forms.CharField(required=False, max_length=10)
    service_type = forms.CharField(required=False, max_length=60)

    def clean_shift(self):
        turno = self.cleaned_data["shift"].strip().upper()
        return turno if turno in TURNOS else ""

    def clean_service_type(self):
        return self.cleaned_data["service_type"].strip().upper()


class QualidadeFiltrosForm(forms.Form):
    days = forms.IntegerField(required=False, min_value=1, max_value=365)

    def clean_days(self):
        return self.cleaned_data["days"] or 30


def hoje():
    return timezone.localdate()


def formatar_data_hora(valor):
    """dd/mm/aaaa hh:mm no fuso do projeto (o banco guarda em UTC)."""
    return date_format(timezone.localtime(valor), "d/m/Y H:i") if valor else ""


def data_por_extenso(valor=None):
    """Ex.: '06 de dezembro de 2026', sempre em portugues."""
    with translation.override("pt-br"):
        return date_format(valor or timezone.localtime(), r"d \d\e F \d\e Y").lower()


def filtrar_encaixes(filtros):
    """Encaixes do periodo/turno/tipo pedidos (padrao: somente hoje)."""
    inicio, fim = filtros.get("start_date"), filtros.get("end_date")
    qs = EncaixePaciente.objects.all()
    if inicio:
        qs = qs.filter(data_atendimento__gte=inicio)
    if fim:
        qs = qs.filter(data_atendimento__lte=fim)
    if not inicio and not fim:
        qs = qs.filter(data_atendimento=hoje())
    if filtros.get("shift") in TURNOS:
        qs = qs.filter(TURNOS[filtros["shift"]])
    tipo = filtros.get("service_type")
    if tipo and tipo != "TODOS":
        qs = qs.filter(tipos_atendimento__tipo__iexact=tipo)
    return qs


def contagem_por_dia(inicio, fim, formato_rotulo="d/M"):
    """Entradas por dia entre inicio e fim (inclusive) numa unica consulta;
    dias sem registro aparecem com 0."""
    por_dia = dict(
        EncaixePaciente.objects.filter(data_atendimento__range=(inicio, fim))
        .order_by()
        .values_list("data_atendimento")
        .annotate(total=Count("id"))
    )
    dias = (inicio + timedelta(days=i) for i in range((fim - inicio).days + 1))
    return [
        {"label": date_format(d, formato_rotulo), "height": por_dia.get(d, 0)} for d in dias
    ]


def indicadores_do_dia():
    """KPIs do dashboard para hoje, numa unica consulta.

    - total: check-ins recebidos no dia.
    - em_fluxo: pacientes ainda dentro do fluxo (validacao, fila, chamado ou
      em atendimento) -- ja saiu quem concluiu ou ficou ausente.
    - pendentes: pacientes que ainda aguardam a recepcao (validar o
      check-in ou ser chamado).
    - concluidos: atendimentos finalizados.
    """
    S = EncaixePaciente.Status
    return EncaixePaciente.objects.filter(data_atendimento=hoje()).aggregate(
        total=Count("id"),
        em_fluxo=Count("id", filter=Q(status__in=(S.VALIDACAO, S.AGUARDANDO, S.CHAMADO, S.ATENDIMENTO))),
        pendentes=Count("id", filter=Q(status__in=(S.VALIDACAO, S.AGUARDANDO))),
        concluidos=Count("id", filter=Q(status=S.CONCLUIDO)),
    )


def _minutos(duracao):
    return round(duracao.total_seconds() / 60.0, 1) if duracao else 0


def tempo_medio_espera(qs):
    """(media geral, [{name, avg}] por sala) em minutos -- calculado no banco."""
    espera = Greatest(
        ExpressionWrapper(F("chamado_em") - F("criado_em"), output_field=DurationField()),
        Value(timedelta(0)),
        output_field=DurationField(),
    )
    base = qs.filter(
        status=EncaixePaciente.Status.CONCLUIDO, chamado_em__isnull=False, criado_em__isnull=False
    )
    geral = base.aggregate(media=Avg(espera))["media"]
    por_sala = (
        base.annotate(sala_nome=Coalesce(NullIf(Trim("sala"), Value("")), Value(SALA_PADRAO)))
        .order_by("sala_nome")
        .values("sala_nome")
        .annotate(media=Avg(espera))
    )
    return _minutos(geral), [{"name": r["sala_nome"], "avg": _minutos(r["media"])} for r in por_sala]


def _percentual(parte, total):
    return round(parte / total * 100) if total else 0


def metricas_dashboard(filtros):
    """Payload JSON do dashboard de monitoramento."""
    qs = filtrar_encaixes(filtros)
    S = EncaixePaciente.Status
    totais = qs.aggregate(
        total=Count("id"),
        concluidos=Count("id", filter=Q(status=S.CONCLUIDO)),
        aguardando=Count("id", filter=Q(status=S.AGUARDANDO)),
        atendimento=Count("id", filter=Q(status=S.ATENDIMENTO)),
        faltas=Count("id", filter=_FALTA),
    )
    absenteismo = _percentual(totais["faltas"], totais["total"])

    inicio = filtros.get("start_date") or hoje() - timedelta(days=6)
    fim = filtros.get("end_date") or hoje()
    dias = (fim - inicio).days

    media, por_sala = tempo_medio_espera(qs)

    # Periodo anterior, com o mesmo tamanho, para comparar o absenteismo.
    ant_inicio = inicio - timedelta(days=max(dias, 1) + 1)
    ant_fim = inicio - timedelta(days=1)
    anterior = EncaixePaciente.objects.filter(data_atendimento__range=(ant_inicio, ant_fim))
    if filtros.get("shift") in TURNOS:
        anterior = anterior.filter(TURNOS[filtros["shift"]])
    ant = anterior.aggregate(total=Count("id"), faltas=Count("id", filter=_FALTA))
    ant_pct = _percentual(ant["faltas"], ant["total"])
    if not ant["total"]:
        comparativo = "Sem dados do período anterior"
    elif absenteismo == ant_pct:
        comparativo = "Estável em relação ao período anterior"
    else:
        seta = "▲" if absenteismo > ant_pct else "▼"
        comparativo = f"{seta} {abs(absenteismo - ant_pct)}% em relação ao período anterior"

    return {
        "kpis": [
            {"title": "Total de Atendimentos", "value": str(totais["total"]), "footer": "PERÍODO"},
            {"title": "Tempo Médio de Espera", "value": f"{media} min", "footer": "MÉDIA GERAL"},
            {"title": "Taxa de Absenteísmo", "value": f"{absenteismo}%", "footer": "META <5%"},
            {"title": "Atendimentos Concluídos", "value": str(totais["concluidos"]), "footer": "HOJE"},
        ],
        "chart_bars": contagem_por_dia(inicio, fim),
        "totals": {k: totais[k] for k in ("total", "aguardando", "atendimento", "concluidos")},
        "filters_applied": {
            "start_date": filtros.get("start_date") and filtros["start_date"].isoformat() or "",
            "end_date": filtros.get("end_date") and filtros["end_date"].isoformat() or "",
            "shift": filtros.get("shift") or "TODOS",
            "service_type": filtros.get("service_type") or "TODOS",
        },
        "tme_average": media,
        "tme_by_reception": por_sala,
        "tme_reception_count": f"{len(por_sala)} salas distintas",
        "absenteismo_percentage": absenteismo,
        "absenteismo_compare": comparativo,
    }


# --- Gestao de qualidade ---------------------------------------------------

def _distribuicao(qs, campo):
    """Contagem de notas 1..5 do campo, numa unica consulta."""
    agg = qs.aggregate(
        **{f"n{n}": Count("id", filter=Q(**{campo: n})) for n in range(1, 6)}
    )
    return {n: agg[f"n{n}"] for n in range(1, 6)}


def _percentuais(dist):
    total = sum(dist.values())
    otimo = _percentual(dist[4] + dist[5], total)
    bom = _percentual(dist[3], total)
    return {
        "positivo": otimo + bom,
        "ruim": _percentual(dist[1], total),
        "regular": _percentual(dist[2], total),
        "bom": bom,
        "otimo": otimo,
    }


def _faixa(percentual):
    if percentual >= 80:
        return "ÓTIMO", "emerald", "bg-emerald-500"
    if percentual >= 60:
        return "BOM", "blue", "bg-blue-600"
    if percentual >= 40:
        return "REGULAR", "amber", "bg-amber-500"
    return "RUIM", "red", "bg-red-500"


def _feedback(p):
    if p.nota >= 4:
        rotulo, cor = "ÓTIMO", "text-emerald-600 bg-emerald-50 border-emerald-100"
    elif p.nota == 3:
        rotulo, cor = "BOM", "text-blue-600 bg-blue-50 border-blue-100"
    else:
        rotulo, cor = "RUIM", "text-red-600 bg-red-50 border-red-100"
    return {
        "id": p.pk,
        "nome": p.paciente_nome or "Anônimo",
        "data": formatar_data_hora(p.criado_em).replace(" ", ", ", 1),
        "nota": p.nota,
        "comentario": p.comentario,
        "rotulo": rotulo,
        "cor_badge": cor,
    }


ATRIBUTOS = (
    ("ATENDIMENTO", "nota_atendimento"),
    ("ESPERA", "nota_espera"),
    ("INSTALAÇÃO", "nota_instalacao"),
    ("PROFISSIONAL", "nota_profissional"),
    ("CLAREZA", "nota_clareza"),
)


def metricas_qualidade(dias):
    """Payload JSON da tela de Gestao de Qualidade para os ultimos `dias`."""
    qs = PesquisaSatisfacao.objects.filter(criado_em__date__gte=hoje() - timedelta(days=dias))
    total = qs.count()
    media = qs.aggregate(m=Avg("nota"))["m"] or 0
    media_pct = round(media / 5 * 100)
    dist = _distribuicao(qs, "nota")
    pct = _percentuais(dist)
    badge, badge_color, bar_color = _faixa(media_pct)

    kpis = [
        {"title": "Satisfação Geral", "value": f"{media_pct}%", "badge": badge,
         "badge_color": badge_color, "bar_color": bar_color},
        {"title": "Total de Avaliações", "value": str(total), "badge": f"{dias} dias",
         "badge_color": "slate", "bar_color": "bg-blue-600", "bar_width": min(total / 50 * 100, 100)},
        {"title": "Taxa de Respostas", "value": f"{pct['positivo']}%", "badge": f"{pct['otimo']}% ótimo",
         "badge_color": "emerald", "bar_color": "bg-emerald-500", "bar_width": pct["positivo"]},
        {"title": "Nota Média", "value": f"{media:.1f}", "badge": "de 5 estrelas",
         "badge_color": "blue", "bar_color": "bg-blue-600", "bar_width": media_pct},
    ]

    # Registros antigos sem a nota por atributo ficam de fora de cada atributo.
    atributos = [
        {"nome": nome, **_percentuais(_distribuicao(qs.filter(**{f"{campo}__isnull": False}), campo))}
        for nome, campo in ATRIBUTOS
    ]
    alertas = [
        {
            "alerta": f"Avaliação nota {p.nota}",
            "qtd": "1",
            "local": p.paciente_nome or "Anônimo",
            "status": "CRÍTICO" if p.nota == 1 else "ATENÇÃO",
            "status_color": "red" if p.nota == 1 else "amber",
        }
        for p in qs.filter(nota__lte=2).order_by("-criado_em")[:5]
    ]
    return {
        "kpis": kpis,
        "atributos": atributos,
        "feedbacks": [_feedback(p) for p in qs.filter(comentario__gt="").order_by("-criado_em")[:20]],
        "alertas": alertas,
        "total": total,
        "media": round(media, 1),
        "distribuicao": dist,
    }
