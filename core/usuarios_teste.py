"""Usuarios de teste (fase de homologacao): fonte unica de verdade.

Usado pelo comando `seed_usuarios` (que cria/atualiza os usuarios no banco)
e pela tela de login (atalhos de acesso rapido, exibidos somente quando
`settings.SHOW_TEST_LOGINS` esta ligado).

ATENCAO: as senhas aqui sao propositalmente triviais e visiveis. Nunca ligue
SHOW_TEST_LOGINS nem rode o seed em um ambiente com dados reais.
"""

from django.conf import settings

from core.models import UsuarioSistema

USUARIOS_TESTE = [
    {
        "nome_completo": "Recepcionista Teste",
        "email_institucional": "recepcionista.teste@sistema.com",
        "cpf": "11122233396",
        "nivel_acesso": UsuarioSistema.NivelAcesso.RECEPCIONISTA,
        "cargo": "Recepcionista",
        "departamento": "Atendimento",
        "senha": "123456",
    },
    {
        "nome_completo": "Gerente Teste",
        "email_institucional": "gerente.teste@sistema.com",
        "cpf": "55566677720",
        "nivel_acesso": UsuarioSistema.NivelAcesso.COORDENACAO,
        "cargo": "Gerente",
        "departamento": "Gestão",
        "senha": "123456",
    },
    {
        "nome_completo": "Admin Teste",
        "email_institucional": "admin.teste@sistema.com",
        "cpf": "99988877714",
        "nivel_acesso": UsuarioSistema.NivelAcesso.SUPER_ADMIN,
        "cargo": "Super Administrador",
        "departamento": "Tecnologia",
        "senha": "123456",
    },
]


def _formatar_cpf(cpf: str) -> str:
    return f"{cpf[:3]}.{cpf[3:6]}.{cpf[6:9]}-{cpf[9:]}"


def atalhos_login_teste() -> list[dict]:
    """Dados dos atalhos de login. Lista vazia quando a flag esta desligada."""
    if not getattr(settings, "SHOW_TEST_LOGINS", False):
        return []
    return [
        {
            "nome": u["nome_completo"],
            "nivel": UsuarioSistema.NivelAcesso(u["nivel_acesso"]).label,
            "cpf": _formatar_cpf(u["cpf"]),
            "senha": u["senha"],
        }
        for u in USUARIOS_TESTE
    ]
