
from django import forms

from apps.core_domain.senha import validar_senha_nova
from core.business_rules import apenas_digitos, cpf_e_valido
from core.models import Paciente, TipoAtendimentoEncaixe, UsuarioSistema
from core.services.autenticacao import autenticar_credenciais
from core.services.limite_login import LoginBloqueado


class EncaixeForm(forms.Form):
    """Formulário de encaixe manual de paciente na fila do dia."""

    TIPOS_ATENDIMENTO = TipoAtendimentoEncaixe.TIPOS
    EXTENSOES_PERMITIDAS = (".pdf", ".doc", ".docx")

    nome_completo = forms.CharField(max_length=150, label="Nome do paciente")
    cpf = forms.CharField(max_length=14, required=False, label="CPF")
    data_nascimento = forms.DateField(
        required=False,
        label="Data de Nascimento",
        widget=forms.DateInput(attrs={"type": "date"}),
    )
    nome_mae = forms.CharField(max_length=150, required=False, label="Nome da Mãe")
    tipos_atendimento = forms.MultipleChoiceField(
        choices=TIPOS_ATENDIMENTO,
        label="Tipo de Atendimento",
        widget=forms.CheckboxSelectMultiple,
    )
    justificativa = forms.CharField(
        required=False, label="Justificativa", widget=forms.Textarea(attrs={"rows": 3})
    )
    anexo = forms.FileField(required=False, label="Anexo")

    def clean_anexo(self):
        # So aceita os formatos que a recepcao normalmente recebe (laudo,
        # pedido medico digitalizado) -- qualquer outra extensao e rejeitada.
        arquivo = self.cleaned_data.get("anexo")
        if arquivo:
            nome = arquivo.name.lower()
            if not any(nome.endswith(ext) for ext in self.EXTENSOES_PERMITIDAS):
                raise forms.ValidationError("Apenas arquivos PDF, DOC ou DOCX são permitidos.")
        return arquivo


class UsuarioSistemaForm(forms.ModelForm):
    """Formulário de cadastro/edição de colaborador na tela de Configurações."""

    cpf = forms.CharField(max_length=14)
    # Nao existe no model (la fica so o hash). Obrigatoria ao cadastrar; ao
    # editar, preenche-la redefine a senha. Em ambos os casos o colaborador
    # precisa trocar a senha no proximo acesso.
    senha_provisoria = forms.CharField(
        required=False,
        label="Senha provisória",
        widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}),
    )

    class Meta:
        model = UsuarioSistema
        fields = ("nome_completo", "email_institucional", "cpf", "nivel_acesso", "usuario_ativo")

    def __init__(self, *args, niveis_permitidos=None, **kwargs):
        super().__init__(*args, **kwargs)
        # Restringe os niveis que quem esta logado pode atribuir (o select da
        # tela tambem so oferece esses, mas a regra valida aqui, no servidor).
        if niveis_permitidos is not None:
            self.fields["nivel_acesso"].choices = [
                (valor, rotulo)
                for valor, rotulo in self.fields["nivel_acesso"].choices
                if valor in niveis_permitidos
            ]

    def clean_senha_provisoria(self):
        senha = self.cleaned_data["senha_provisoria"]
        if not senha:
            if self.instance.pk is None:
                raise forms.ValidationError("Defina uma senha provisória para o primeiro acesso.")
            return ""
        validar_senha_nova(senha)
        return senha

    def save(self, commit=True):
        usuario = super().save(commit=False)
        senha = self.cleaned_data.get("senha_provisoria")
        if senha:
            usuario.set_senha(senha)
            usuario.deve_trocar_senha = True
        if commit:
            usuario.save()
        return usuario
    def clean_cpf(self):
        digits = apenas_digitos(self.cleaned_data["cpf"])
        if len(digits) != 11:
            raise forms.ValidationError("Informe um CPF com 11 dígitos.")
        if not cpf_e_valido(digits):
            raise forms.ValidationError("CPF inválido.")
        return digits


class PacientePerfilForm(forms.ModelForm):
    """Formulário de edição do próprio perfil pelo paciente autenticado."""

    class Meta:
        model = Paciente
        fields = ("nome_completo", "email", "data_nascimento")
        widgets = {
            "nome_completo": forms.TextInput(attrs={"class": "campo-input"}),
            "email": forms.EmailInput(attrs={"class": "campo-input"}),
            "data_nascimento": forms.DateInput(attrs={"class": "campo-input", "type": "date"}),
        }

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        qs = Paciente.objects.filter(email=email).exclude(pk=self.instance.pk)
        if email and qs.exists():
            raise forms.ValidationError("Este e-mail já está em uso por outro cadastro.")
        return email


class IdentificacaoForm(forms.Form):
    """Formulário da tela de Identificação do Paciente (check-in)."""

    cpf = forms.CharField(
        label="CPF",
        max_length=14,
        widget=forms.TextInput(
            attrs={
                "class": "field-input",
                "placeholder": "000.000.000-00",
                "inputmode": "numeric",
                "autocomplete": "username",
                "data-mask": "cpf",
                "maxlength": "14",
            }
        ),
    )
    data_nascimento = forms.DateField(
        label="Data de Nascimento",
        required=False,
        input_formats=["%d/%m/%Y", "%Y-%m-%d"],
        widget=forms.DateInput(
            attrs={
                "class": "field-input",
                "placeholder": "DD/MM/AAAA",
                "inputmode": "numeric",
                "autocomplete": "bday",
                "data-mask": "date",
                "maxlength": "10",
            }
        ),
    )
    nome_mae = forms.CharField(
        label="Nome da Mãe",
        required=False,
        max_length=150,
        widget=forms.TextInput(
            attrs={
                "class": "field-input",
                "placeholder": "Nome completo da mãe",
                "autocapitalize": "characters",
                "data-uppercase": "",
            }
        ),
    )

    def clean_cpf(self):
        cpf = self.cleaned_data["cpf"]
        return apenas_digitos(cpf)


class MeuPerfilForm(forms.ModelForm):
    """Formulário de edição do próprio perfil pelo usuário autenticado."""

    class Meta:
        model = UsuarioSistema
        fields = ("nome_completo", "email_institucional")

    def clean_email_institucional(self):
        email = self.cleaned_data["email_institucional"]
        qs = UsuarioSistema.objects.filter(email_institucional=email).exclude(pk=self.instance.pk)
        if qs.exists():
            raise forms.ValidationError("Este e-mail já está em uso por outro usuário.")
        return email


class AlterarSenhaForm(forms.Form):
    """Formulário de troca de senha na tela Meu Perfil (staff ou paciente)."""

    senha_atual = forms.CharField(
        label="Senha atual",
        widget=forms.PasswordInput(attrs={"autocomplete": "current-password"}),
    )
    nova_senha = forms.CharField(
        label="Nova senha",
        widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}),
    )
    confirmar_nova_senha = forms.CharField(
        label="Confirmar nova senha",
        widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}),
    )

    def __init__(self, *args, instancia=None, **kwargs):
        self.instancia = instancia
        super().__init__(*args, **kwargs)

    def clean_senha_atual(self):
        senha_atual = self.cleaned_data["senha_atual"]
        if not self.instancia or not self.instancia.checar_senha(senha_atual):
            raise forms.ValidationError("A senha atual informada está incorreta.")
        return senha_atual

    def clean_nova_senha(self):
        nova_senha = self.cleaned_data["nova_senha"]
        validar_senha_nova(nova_senha)
        return nova_senha

    def clean(self):
        cleaned = super().clean()
        nova_senha = cleaned.get("nova_senha")
        confirmar_nova_senha = cleaned.get("confirmar_nova_senha")
        senha_atual = cleaned.get("senha_atual")

        if nova_senha and confirmar_nova_senha and nova_senha != confirmar_nova_senha:
            raise forms.ValidationError("A confirmação não coincide com a nova senha.")

        if nova_senha and senha_atual and nova_senha == senha_atual:
            raise forms.ValidationError("A nova senha deve ser diferente da senha atual.")

        return cleaned


class LoginPacienteForm(forms.Form):
    """Formulário da tela de Login (Acesso ao Portal)."""

    cpf = forms.CharField(
        label="CPF",
        max_length=14,
        widget=forms.TextInput(
            attrs={
                "class": "campo-input",
                "placeholder": "000.000.000-00",
                "id": "id_cpf",
                "inputmode": "numeric",
                "autocomplete": "username",
            }
        ),
    )
    senha = forms.CharField(
        label="Senha",
        widget=forms.PasswordInput(
            attrs={
                "class": "campo-input",
                "placeholder": "••••••••",
                "id": "id_senha",
                "autocomplete": "current-password",
            }
        ),
    )

    def clean_cpf(self):
        cpf = self.cleaned_data["cpf"]
        if not cpf_e_valido(cpf):
            raise forms.ValidationError("CPF inválido.")
        return apenas_digitos(cpf)

    def __init__(self, *args, ip="", **kwargs):
        super().__init__(*args, **kwargs)
        self.ip = ip

    def clean(self):
        # Um unico formulario de login serve tanto pro paciente quanto pro
        # colaborador. A regra de autenticacao mora em
        # core.services.autenticacao; aqui so guardamos em cleaned_data qual
        # dos dois autenticou pra view decidir pra onde redirecionar.
        cleaned = super().clean()
        cpf = cleaned.get("cpf")
        senha = cleaned.get("senha")

        if cpf and senha:
            try:
                usuario, paciente = autenticar_credenciais(cpf, senha, ip=self.ip)
            except LoginBloqueado as erro:
                raise forms.ValidationError(str(erro)) from erro
            if usuario:
                cleaned["usuario_autenticado"] = usuario
            elif paciente:
                cleaned["paciente_autenticado"] = paciente
            else:
                raise forms.ValidationError("CPF ou senha inválidos.")
        return cleaned


class CadastroPacienteForm(forms.ModelForm):
    """Formulário da tela de Criar Conta (Cadastro do paciente)."""

    senha = forms.CharField(
        label="Senha",
        widget=forms.PasswordInput(
            attrs={
                "class": "campo-input",
                "placeholder": "Mínimo 8 caracteres",
                "id": "id_senha",
                "autocomplete": "new-password",
            }
        ),
    )
    confirmar_senha = forms.CharField(
        label="Confirmar senha",
        widget=forms.PasswordInput(
            attrs={
                "class": "campo-input",
                "placeholder": "Repita a senha",
                "id": "id_confirmar_senha",
                "autocomplete": "new-password",
            }
        ),
    )

    class Meta:
        model = Paciente
        fields = ("nome_completo", "cpf", "data_nascimento", "email")
        labels = {
            "nome_completo": "Nome completo",
            "cpf": "CPF",
            "data_nascimento": "Nascimento",
            "email": "E-mail",
        }
        widgets = {
            "nome_completo": forms.TextInput(
                attrs={"class": "campo-input", "placeholder": "Ex: Maria Oliveira Silva", "autocomplete": "name"}
            ),
            "cpf": forms.TextInput(
                attrs={
                    "class": "campo-input",
                    "placeholder": "999.999.999-99",
                    "id": "id_cpf",
                    "inputmode": "numeric",
                    "autocomplete": "off",
                }
            ),
            "data_nascimento": forms.DateInput(
                attrs={"class": "campo-input", "type": "date", "autocomplete": "bday"}
            ),
            "email": forms.EmailInput(
                attrs={"class": "campo-input", "placeholder": "nome@exemplo.com", "autocomplete": "email"}
            ),
        }

    def clean_senha(self):
        senha = self.cleaned_data["senha"]
        validar_senha_nova(senha)
        return senha

    def clean_nome_completo(self):
        nome = self.cleaned_data["nome_completo"].strip()
        if len(nome.split()) < 2:
            raise forms.ValidationError("Informe o nome completo (nome e sobrenome).")
        return nome.title()

    def clean_cpf(self):
        digits = apenas_digitos(self.cleaned_data["cpf"])
        if not cpf_e_valido(digits):
            raise forms.ValidationError("CPF inválido.")
        if Paciente.all_objects.filter(cpf=digits).exists():
            raise forms.ValidationError("Já existe uma conta cadastrada com este CPF.")
        return digits

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        if email and Paciente.objects.filter(email=email).exists():
            raise forms.ValidationError("Este e-mail já está cadastrado.")
        return email

    def clean(self):
        cleaned = super().clean()
        senha = cleaned.get("senha")
        confirmar = cleaned.get("confirmar_senha")
        if senha and confirmar and senha != confirmar:
            self.add_error("confirmar_senha", "As senhas não coincidem.")
        return cleaned

    def save(self, commit=True):
        # ModelForm padrao nao sabe lidar com o campo "senha" (nao existe no
        # model, o model guarda senha_hash) -- por isso o save e
        # sobrescrito pra fazer o hash antes de persistir.
        paciente = super().save(commit=False)
        paciente.set_senha(self.cleaned_data["senha"])
        if commit:
            paciente.save()
        return paciente
