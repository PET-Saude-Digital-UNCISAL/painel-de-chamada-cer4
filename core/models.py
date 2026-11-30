# Modulo de modelos do app "core" (o app instalado em INSTALLED_APPS).
# As classes sao definidas em apps/core_domain/models/ com
# app_label = "core"; importa-las aqui e o que faz o Django registra-las
# no app "core" quando carrega os apps. Importe sempre de core.models.
from apps.core_domain.models import *  # noqa: F403
