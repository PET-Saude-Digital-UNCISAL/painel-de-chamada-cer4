"""Senha de acesso: tudo apoiado nos recursos nativos do Django.

- Hash/verificacao: `django.contrib.auth.hashers` (algoritmo, salt e
  iteracoes definidos por PASSWORD_HASHERS no settings).
- Politica de senha: `AUTH_PASSWORD_VALIDATORS` do settings, aplicada por
  `django.contrib.auth.password_validation.validate_password`.

Os modelos `Paciente` e `UsuarioSistema` nao usam o `User` do Django, mas
reaproveitam essas mesmas pecas por meio do `SenhaMixin`, em vez de cada um
reimplementar o mesmo codigo.
"""

from django.contrib.auth.hashers import check_password, make_password
from django.contrib.auth.password_validation import validate_password
from django.utils.translation import override


class SenhaMixin:
    """Metodos de senha para modelos que tenham o campo `senha_hash`."""

    def set_senha(self, senha_plana: str) -> None:
        """Gera o hash (nao persiste -- quem chama decide quando salvar)."""
        self.senha_hash = make_password(senha_plana)

    def checar_senha(self, senha_plana: str) -> bool:
        """Confere a senha. Se ela estiver correta e o hash salvo estiver
        desatualizado (algoritmo/iteracoes antigos), regrava com o hash atual
        -- o mesmo upgrade automatico que o Django faz no `User`."""

        def _atualizar_hash(senha: str) -> None:
            self.set_senha(senha)
            self.save(update_fields=["senha_hash"])

        return check_password(senha_plana, self.senha_hash, setter=_atualizar_hash)


def validar_senha_nova(senha: str) -> None:
    """Aplica a politica de senha do settings (AUTH_PASSWORD_VALIDATORS).

    Levanta `django.core.exceptions.ValidationError` com as mensagens em
    portugues. O `override` vale so aqui: o settings usa LANGUAGE_CODE em
    ingles e nao queremos mudar o idioma do projeto inteiro."""
    with override("pt-br"):
        validate_password(senha)
