"""Formatacao de datas para exibicao, usando a localizacao do Django
(LANGUAGE_CODE = "pt-br") em vez de listas de dias e meses feitas a mao."""

from datetime import date

from django.utils.formats import date_format


def data_por_extenso(d: date, com_dia_semana: bool = False) -> str:
    """Ex.: "11 de julho de 2026" ou, com o dia da semana,
    "Sábado, 11 de julho de 2026". O mes fica em minusculas, como nas
    telas do sistema (o pt-br do Django usa "Julho")."""
    texto = date_format(d, r"d \d\e F \d\e Y").lower()
    if com_dia_semana:
        return f"{date_format(d, 'l')}, {texto}"
    return texto
