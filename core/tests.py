from datetime import date

from django.core.cache import cache
from django.test import RequestFactory, TestCase, override_settings
from django.urls import resolve, reverse

from core.dev_builders import build_fake_screen_list, build_mocked_screen_payload
from core.services import (
	get_bloqueio_direcionamento_context,
	get_checkin_assistido_context,
	get_painel_chamada_context,
	get_paciente_chamado_context,
	get_screen_context,
	list_patient_screens,
	list_team_screens,
)
from core.models import Paciente, UsuarioSistema, Agendamento, EncaixePaciente


class IsolatedScreenSetupTests(TestCase):
	def _login_staff(self, nivel_acesso=UsuarioSistema.NivelAcesso.SUPER_ADMIN):
		"""Cria um UsuarioSistema e autentica a sessão de teste como staff.

		Necessário para as telas do Sistema Interno que agora exigem
		@staff_required (ou o gate manual de configuracoes_view fora do
		bootstrap inicial).
		"""
		usuario = UsuarioSistema.objects.create(
			nome_completo="Staff Teste",
			email_institucional="staff.teste@uncisal.com.br",
			cpf="99999999999",
			nivel_acesso=nivel_acesso,
		)
		session = self.client.session
		session["staff_logged_in"] = True
		session["staff_usuario_id"] = usuario.pk
		session.save()
		return usuario

	def test_direct_screen_route_works(self):
		response = self.client.get("/telas/pacientes-listagem/")
		self.assertEqual(response.status_code, 200)
		self.assertContains(response, "Listagem de Pacientes")

	@override_settings(DEBUG=True)
	def test_debug_hidden_route_enabled(self):
		response = self.client.get("/__dev__/mocks/")
		self.assertEqual(response.status_code, 200)
		self.assertContains(response, "Painel de Desenvolvimento Isolado")

	@override_settings(DEBUG=False)
	def test_debug_hidden_route_disabled(self):
		response = self.client.get("/__dev__/mocks/")
		self.assertEqual(response.status_code, 404)

	def test_service_returns_none_for_unknown_screen(self):
		context = get_screen_context("nao-existe")
		self.assertIsNone(context)

	def test_builder_generates_payload_without_db(self):
		payload = build_mocked_screen_payload("dev2")
		self.assertEqual(payload["screen_slug"], "dev2")
		self.assertEqual(payload["status"], "mock-data")

	def test_patient_navigation_has_required_screens_in_expected_order(self):
		screens = list_patient_screens()
		expected = [
			("identificacao-paciente", "Identificação do Paciente", "Remany", "identificacao-paciente"),
			("checkin-concluido", "Check-in Concluído", "Remany", "checkin-concluido"),
			("acompanhamento-atendimento", "Acompanhamento de Atendimento", "Remany", "acompanhamento-atendimento"),
			("paciente-chamado", "Paciente Chamado", "Remany", "paciente-chamado"),
			("checkin-assistido", "Check-in Assistido", "Remany", "checkin-assistido"),
			("bloqueio-direcionamento", "Bloqueio e Direcionamento", "Remany", "bloqueio-direcionamento"),
			("pesquisa-satisfacao", "Pesquisa de satisfação", "Monaliza", "pesquisa_satisfacao"),
			("agendamento-nao-encontrado", "Agendamento não encontrado", "Monaliza", "agendamento_nao_encontrado"),
			("perdeu-chamada", "Perdeu a chamada", "Monaliza", "perdeu_chamada"),
		]
		screens_by_slug = {screen["slug"]: screen for screen in screens}
		positions = {screen["slug"]: index for index, screen in enumerate(screens)}

		for slug, title, owner, route_name in expected:
			with self.subTest(slug=slug):
				self.assertIn(slug, screens_by_slug)
				screen = screens_by_slug[slug]
				self.assertEqual(screen["title"], title)
				self.assertEqual(screen["owner"], owner)
				self.assertEqual(screen["path"], reverse(route_name))
				self.assertEqual(resolve(screen["path"]).url_name, route_name)

		for current, following in zip(expected, expected[1:]):
			self.assertLess(positions[current[0]], positions[following[0]])

		self.assertNotIn("dashboard-monitoramento", screens_by_slug)
		self.assertNotIn("painel-chamada", screens_by_slug)

	def test_patient_navigation_route_renders_canonical_cards(self):
		response = self.client.get(reverse("painel-pacientes"))

		self.assertEqual(response.status_code, 200)
		self.assertTemplateUsed(response, "mobile/painel_pacientes.html")
		self.assertEqual(response.context["screens"], list_patient_screens())
		for screen in list_patient_screens():
			with self.subTest(slug=screen["slug"]):
				self.assertContains(response, screen["title"])
				self.assertContains(response, f'href="{screen["path"]}"')


	def test_dashboard_monitoramento_route_renders_real_data(self):
		self._login_staff()
		for n, status in enumerate((EncaixePaciente.Status.CONCLUIDO, EncaixePaciente.Status.AGUARDANDO), 1):
			EncaixePaciente.objects.create(
				nome_completo=f"Paciente {n}", cpf=f"0000000000{n}", senha=f"A{n}", posicao_fila=n, status=status
			)
		response = self.client.get("/dashboard-monitoramento/")
		self.assertEqual(response.status_code, 200)
		self.assertContains(response, "Monitoramento do Fluxo")
		kpis = {k["title"]: k["value"] for k in response.context["kpis"]}
		self.assertEqual(kpis["Check-ins recebidos"], "2")
		self.assertEqual(kpis["Atendimentos Concluídos"], "1")
		self.assertEqual(len(response.context["chart"]["bars"]), 7)

	def test_painel_chamada_context_has_expected_mock_data(self):
		context = get_painel_chamada_context()
		self.assertEqual(context["reception_name"], "RECEPÇÃO 3")
		self.assertEqual(context["current_call"]["ticket"], "A011")
		self.assertEqual(len(context["recent_calls"]), 5)
		self.assertTrue(context["qr_code_url"].startswith("data:image/png;base64,"))
		self.assertTrue(context["chamada_audio_url"].startswith("data:audio/mpeg;base64,"))

	def test_painel_chamada_route_renders_real_data(self):
		from django.utils import timezone

		EncaixePaciente.objects.create(
			nome_completo="Felipe da Silva", cpf="00000000001", senha="A011", posicao_fila=1,
			status=EncaixePaciente.Status.CHAMADO, sala="Sala 4", chamado_em=timezone.now(),
		)
		response = self.client.get("/painel-chamada/")
		self.assertEqual(response.status_code, 200)
		self.assertTemplateUsed(response, "display/painel_chamada.html")
		self.assertEqual(response.context["current_call"]["ticket"], "A011")
		self.assertContains(response, "FELIPE DA SILVA")
		self.assertContains(response, "ÚLTIMOS CHAMADOS")
		self.assertContains(response, "data:audio/mpeg;base64,")
		self.assertNotContains(response, "/static/core/painel_chamada/")

	def test_paciente_chamado_context_has_expected_mock_data(self):
		context = get_paciente_chamado_context()
		self.assertEqual(context["senha"], "A012")
		self.assertEqual(context["paciente"], "Ricardo Augusto Oliveira")
		self.assertEqual(context["sala"], "10")
		self.assertEqual(context["tipo_atendimento"], "Ambulatorial")
		self.assertEqual(context["mensagem"], "Se precisar de ajuda, procure a recepção.")
		self.assertTrue(context["public_sans_font_url"].startswith("data:font/ttf;base64,"))
		self.assertTrue(context["inter_font_url"].startswith("data:font/ttf;base64,"))

	def test_paciente_chamado_route_renders_context_data(self):
		response = self.client.get("/paciente-chamado/")
		self.assertEqual(response.status_code, 200)
		self.assertTemplateUsed(response, "mobile/paciente_chamado.html")
		self.assertContains(response, "A012")
		self.assertContains(response, "RICARDO AUGUSTO OLIVEIRA")
		self.assertContains(response, "data:font/ttf;base64,")
		self.assertNotContains(response, "fonts.googleapis.com")
		self.assertNotContains(response, "styles.css")
		self.assertContains(response, "642.857ms")
		self.assertContains(response, "9000")
		self.assertNotContains(response, "Entendi, estou a caminho")
		self.assertContains(response, "navigator.vibrate")
		self.assertContains(response, "[220, 120, 220, 120, 120]")
		self.assertContains(response, "!reduceMotion.matches")
		self.assertContains(response, "data:audio/mpeg;base64,")
		self.assertContains(response, 'role="alert"')
		self.assertContains(response, "prefers-reduced-motion")

	def test_checkin_assistido_context_has_expected_mock_data(self):
		context = get_checkin_assistido_context()
		self.assertEqual(context["title"], "Siga para a Recepção")
		self.assertIn("documento com foto", context["message"])
		self.assertEqual(len(context["footer_indicators"]), 2)
		self.assertTrue(context["inter_font_url"].startswith("data:font/ttf;base64,"))

	def test_checkin_assistido_route_and_identification_link_work(self):
		response = self.client.get("/checkin-assistido/")
		self.assertEqual(response.status_code, 200)
		self.assertTemplateUsed(response, "mobile/checkin_assistido.html")
		self.assertContains(response, "Siga para a Recepção")
		self.assertContains(response, "Nossa equipe no balcão principal")
		self.assertContains(response, "documento com foto em mãos.")
		self.assertNotContains(response, "documentocom")
		self.assertContains(response, "data:font/ttf;base64,")
		self.assertContains(response, 'font-family: "Inter"')
		self.assertNotContains(response, 'font-family: "Public Sans"')
		self.assertContains(response, 'href="/identificacao-paciente/"')
		self.assertContains(response, "LGPD")
		self.assertContains(response, "Conexão")
		self.assertNotContains(response, "fonts.googleapis.com")

		identification_response = self.client.get("/identificacao-paciente/")
		self.assertEqual(identification_response.status_code, 200)
		self.assertContains(identification_response, 'href="/checkin-assistido/"')

	def test_bloqueio_direcionamento_context_has_expected_mock_data(self):
		context = get_bloqueio_direcionamento_context()

		self.assertEqual(context["title"], "Confirmação presencial necessária")
		self.assertEqual(context["next_step_title"], "Dirija-se à recepção")
		self.assertEqual(context["location"], "Balcão da recepção")
		self.assertEqual(context["status"], "Confirmação na recepção")
		self.assertEqual(context["review_label"], "Revisar meus dados")
		self.assertTrue(context["inter_font_url"].startswith("data:font/ttf;base64,"))
		self.assertTrue(context["cer_logo_url"].startswith("data:image/svg+xml;base64,"))

	def test_bloqueio_direcionamento_route_renders_safe_patient_guidance(self):
		path = reverse("bloqueio-direcionamento")
		match = resolve(path)
		response = self.client.get(path)

		self.assertEqual(match.url_name, "bloqueio-direcionamento")
		self.assertEqual(response.status_code, 200)
		self.assertTemplateUsed(response, "mobile/bloqueio_direcionamento.html")
		self.assertEqual(response.context["status"], "Confirmação na recepção")
		self.assertContains(response, "Confirmação presencial necessária")
		self.assertContains(response, "Dirija-se à recepção")
		self.assertContains(response, "Balcão da recepção")
		self.assertContains(response, 'href="/identificacao-paciente/"')
		self.assertContains(response, 'role="status"')
		self.assertNotContains(response, "Entendi")
		self.assertNotContains(response, 'href="/checkin-concluido/"')
		self.assertNotContains(response, 'href="/acompanhamento-atendimento/"')
		self.assertNotContains(response, "fonts.googleapis.com")
		self.assertNotContains(response, "cdn.")
		self.assertNotContains(response, 'rel="stylesheet"')

	def test_identification_keeps_normal_flow_and_exposes_blocking_demo_trigger(self):
		response = self.client.get(reverse("identificacao-paciente"))

		self.assertEqual(response.status_code, 200)
		self.assertContains(response, 'data-blocking-url="/bloqueio-direcionamento/"')
		self.assertContains(response, 'href="/checkin-assistido/"')
		self.assertContains(response, 'screen.classList.add("is-validating")')
		self.assertContains(response, "Preciso de ajuda")

	def test_patient_flow_uses_clear_context_driven_copy(self):
		checkin_response = self.client.get(reverse("checkin-concluido"))
		self.assertEqual(checkin_response.status_code, 200)
		self.assertContains(checkin_response, "Você já está na fila de atendimento")
		self.assertContains(checkin_response, "Acompanhar fila")

		tracking_response = self.client.get(reverse("acompanhamento-atendimento"))
		self.assertEqual(tracking_response.status_code, 200)
		self.assertContains(tracking_response, "Ambulatorial")

	def test_inactive_mobile_accessibility_icons_are_not_false_controls(self):
		for route_name in [
			"identificacao-paciente",
			"checkin-concluido",
			"checkin-assistido",
			"acompanhamento-atendimento",
			"paciente-chamado",
			"bloqueio-direcionamento",
		]:
			with self.subTest(route_name=route_name):
				response = self.client.get(reverse(route_name))
				self.assertEqual(response.status_code, 200)
				self.assertNotContains(response, 'aria-label="Aumentar contraste"')
				self.assertNotContains(response, 'aria-label="Aumentar fonte"')

	def test_remany_mobile_screens_use_inter_typography(self):
		route_names = [
			"identificacao-paciente",
			"checkin-concluido",
			"checkin-assistido",
			"acompanhamento-atendimento",
			"paciente-chamado",
			"bloqueio-direcionamento",
		]

		for route_name in route_names:
			with self.subTest(route_name=route_name):
				response = self.client.get(reverse(route_name))
				self.assertEqual(response.status_code, 200)
				self.assertContains(response, 'font-family: "Inter"')
				self.assertNotContains(response, 'font-family: "Public Sans"')
				self.assertNotContains(response, "fonts.googleapis.com")

	def test_mobile_information_notices_share_the_same_visual_language(self):
		for route_name in [
			"acompanhamento-atendimento",
			"paciente-chamado",
			"bloqueio-direcionamento",
		]:
			with self.subTest(route_name=route_name):
				response = self.client.get(reverse(route_name))
				self.assertEqual(response.status_code, 200)
				self.assertContains(response, "#f2f7fd")
				self.assertContains(response, "#cfe2f8")
				self.assertContains(response, "#3b82f6")

	def test_list_team_screens_has_expected_registered_screens(self):
		screens = list_team_screens()
		self.assertIn(
			{
				"slug": "checkin-assistido",
				"title": "Check-in Assistido",
				"owner": "Remany",
				"status": "em desenvolvimento",
				"path": "/checkin-assistido/",
			},
			screens,
		)
		self.assertIn(
			{
				"slug": "acompanhamento-atendimento",
				"title": "Acompanhamento de Atendimento",
				"owner": "Remany",
				"status": "em desenvolvimento",
				"path": "/acompanhamento-atendimento/",
			},
			screens,
		)
		self.assertIn(
			{
				"slug": "paciente-chamado",
				"title": "Paciente Chamado",
				"owner": "Remany",
				"status": "em desenvolvimento",
				"path": "/paciente-chamado/",
			},
			screens,
		)
		self.assertIn(
			{
				"slug": "painel-chamada",
				"title": "Painel de Chamada da Recepção",
				"owner": "Remany",
				"status": "em desenvolvimento",
				"path": "/painel-chamada/",
			},
			screens,
		)
		self.assertIn(
			{
				"slug": "dashboard-monitoramento",
				"title": "Dashboard de Monitoramento do Fluxo",
				"owner": "Remany",
				"status": "em desenvolvimento",
				"path": "/dashboard-monitoramento/",
			},
			screens,
		)
		self.assertIn(
			{
				"slug": "login",
				"title": "Tela de Login (Acesso ao Portal)",
				"owner": "Nathalia",
				"status": "Concluído",
				"path": "/login/",
			},
			screens,
		)
		self.assertIn(
			{
				"slug": "cadastro",
				"title": "Tela de Cadastro (Criar Conta do Paciente)",
				"owner": "Nathalia",
				"status": "Concluído",
				"path": "/cadastro/",
			},
			screens,
		)

	def test_patient_group_uses_completed_monaliza_screens(self):
		patient_group = list_team_screens()[0]
		self.assertEqual(
			patient_group["screens"],
			[
				{
					"slug": "agendamento-nao-encontrado",
					"title": "Tela de Agendamento Não Encontrado",
					"owner": "Monaliza",
					"status": "Concluído",
					"path": "/agendamento-nao-encontrado/",
				},
				{
					"slug": "perdeu-chamada",
					"title": "Tela de Senha Perdida",
					"owner": "Monaliza",
					"status": "Concluído",
					"path": "/perdeu-chamada/",
				},
			],
		)

	def test_development_panel_has_only_the_product_flows(self):
		response = self.client.get("/")
		self.assertContains(response, f'href="{reverse("fluxo-paciente")}"')
		self.assertContains(response, f'href="{reverse("painel-chamada")}"')
		self.assertContains(response, f'href="{reverse("login")}"')
		self.assertNotContains(response, 'href="/dashboard-monitoramento/"')

	def test_sistema_interno_exige_login_e_usa_um_unico_shell(self):
		self.assertRedirects(self.client.get("/sistema-interno/"), "/login/", fetch_redirect_response=False)
		self._login_staff()
		ready_response = self.client.get("/sistema-interno/?tela=configuracoes")
		self.assertEqual(ready_response.status_code, 200)
		self.assertContains(ready_response, 'src="/configuracoes/?interno=1"')

	def test_drawer_connects_existing_internal_screens(self):
		self._login_staff()
		for tela, embedded_path in (
			("monitoramento", "/dashboard-monitoramento/?interno=1"),
			("auditoria", "/telas/auditoria-percurso-seguranca/?interno=1"),
			("configuracoes", "/configuracoes/?interno=1"),
		):
			with self.subTest(tela=tela):
				response = self.client.get(f"/sistema-interno/?tela={tela}")
				self.assertEqual(response.status_code, 200)
				self.assertContains(response, f'src="{embedded_path}"')

	def test_embedded_internal_screens_allow_same_origin_frames(self):
		self._login_staff()
		for path in (
			"/dashboard-monitoramento/",
			"/telas/auditoria-percurso-seguranca/",
			"/configuracoes/",
		):
			with self.subTest(path=path):
				response = self.client.get(path)
				self.assertEqual(response["X-Frame-Options"], "SAMEORIGIN")

	def test_configuracoes_route_and_development_card(self):
		self._login_staff()  # auditoria so aparece para quem tem a permissao
		response = self.client.get("/configuracoes/")
		self.assertEqual(response.status_code, 200)
		self.assertContains(response, "Controle de Níveis de Acesso")
		self.assertContains(response, 'data-profile="super-admin"')
		self.assertContains(response, "Gestão de Usuários")
		self.assertContains(response, 'id="module-users"')
		self.assertContains(response, 'id="module-audit"')
		self.assertContains(response, "Auditoria de Acesso")
		self.assertContains(response, "Integridade do Registro Ativa")
		self.assertContains(response, 'id="activity-modal"')
		self.assertContains(response, "Detalhes da Atividade")
		self.assertContains(response, "LOG BRUTO (RAW)")
		self.assertContains(response, 'id="clock-time"')
		self.assertContains(response, 'id="clock-date"')
		self.assertContains(response, 'id="user-modal"')
		self.assertContains(response, 'name="nome_completo"')
		self.assertContains(response, 'name="email_institucional"')
		self.assertContains(response, 'name="cpf"')
		self.assertContains(response, 'name="nivel_acesso"')

		self.assertIn(
			{
				"slug": "configuracoes",
				"title": "Tela de Configurações",
				"owner": "Daniely Vasconcelos",
				"status": "Concluído",
				"path": "/configuracoes/",
			},
			list_team_screens(),
		)

	def test_new_system_user_is_persisted(self):
		self._login_staff()
		response = self.client.post(
			"/configuracoes/",
			{
				"nome_completo": "Maria de Teste",
				"email_institucional": "maria.teste@uncisal.com.br",
				"cpf": "529.982.247-25",
				"nivel_acesso": "coordenacao",
				"usuario_ativo": "true",
				"senha_provisoria": "Provisoria123!",
			},
		)
		self.assertRedirects(response, "/configuracoes/?modulo=usuarios&resultado=criado")
		self.assertTrue(
			UsuarioSistema.objects.filter(
				email_institucional="maria.teste@uncisal.com.br",
				cpf="52998224725",
			).exists()
		)
		list_response = self.client.get("/configuracoes/?modulo=usuarios")
		self.assertContains(list_response, "Maria de Teste")
		self.assertContains(list_response, "maria.teste@uncisal.com.br")
		self.assertContains(list_response, "52998224725")

	def test_system_user_update_toggle_and_delete(self):
		self._login_staff()
		usuario = UsuarioSistema.objects.create(
			nome_completo="Nome Original",
			email_institucional="original@uncisal.com.br",
			cpf="11144477735",
			nivel_acesso="recepcionista",
			usuario_ativo=True,
		)
		update_response = self.client.post(
			"/configuracoes/",
			{
				"action": "update",
				"usuario_id": usuario.pk,
				"nome_completo": "Nome Atualizado",
				"email_institucional": "atualizado@uncisal.com.br",
				"cpf": "111.444.777-35",
				"nivel_acesso": "coordenacao",
				"usuario_ativo": "true",
			},
		)
		self.assertRedirects(update_response, "/configuracoes/?modulo=usuarios&resultado=atualizado")
		usuario.refresh_from_db()
		self.assertEqual(usuario.nome_completo, "Nome Atualizado")
		self.assertEqual(usuario.nivel_acesso, "coordenacao")

		toggle_response = self.client.post(
			"/configuracoes/", {"action": "toggle", "usuario_id": usuario.pk}
		)
		self.assertRedirects(toggle_response, "/configuracoes/?modulo=usuarios&resultado=status")
		usuario.refresh_from_db()
		self.assertFalse(usuario.usuario_ativo)

		delete_response = self.client.post(
			"/configuracoes/", {"action": "delete", "usuario_id": usuario.pk}
		)
		self.assertRedirects(delete_response, "/configuracoes/?modulo=usuarios&resultado=excluido")
		self.assertFalse(UsuarioSistema.objects.filter(pk=usuario.pk).exists())

	def test_duplicate_system_user_is_not_persisted(self):
		self._login_staff()
		UsuarioSistema.objects.create(
			nome_completo="Usuário Existente",
			email_institucional="existente@uncisal.com.br",
			cpf="39053344705",
			nivel_acesso="recepcionista",
		)
		response = self.client.post(
			"/configuracoes/",
			{
				"nome_completo": "Usuário Duplicado",
				"email_institucional": "existente@uncisal.com.br",
				"cpf": "390.533.447-05",
				"nivel_acesso": "super_admin",
			},
		)
		self.assertEqual(response.status_code, 200)
		# 2 = a conta de staff logada em _login_staff() + "Usuário Existente";
		# a tentativa de duplicata não deve ser persistida.
		self.assertEqual(UsuarioSistema.objects.count(), 2)
		self.assertContains(response, "Revise os campos")

	def test_auditoria_route_works(self):
		self._login_staff()
		response = self.client.get("/telas/auditoria-percurso-seguranca/")
		self.assertEqual(response.status_code, 200)
		self.assertContains(response, "Atendimentos do Dia")

	def _encaixes_para_busca(self):
		EncaixePaciente.objects.create(
			nome_completo="Ana Clara Souza", cpf="01234567890", senha="A001", posicao_fila=1
		)
		EncaixePaciente.objects.create(
			nome_completo="João Pedro Lima", cpf="98765432100", senha="A002", posicao_fila=2
		)

	def test_auditoria_search_filter(self):
		self._login_staff()
		self._encaixes_para_busca()
		response = self.client.get("/telas/auditoria-percurso-seguranca/?q=Ana")
		self.assertEqual(response.status_code, 200)
		self.assertContains(response, "Ana Clara")
		self.assertNotContains(response, "João Pedro")

	def test_auditoria_search_filter_cpf(self):
		self._login_staff()
		self._encaixes_para_busca()
		response = self.client.get("/telas/auditoria-percurso-seguranca/?q=987.654.321-00")
		self.assertEqual(response.status_code, 200)
		self.assertContains(response, "João Pedro")
		self.assertNotContains(response, "Ana Clara")

	def test_auditoria_status_filter(self):
		self._login_staff()
		response = self.client.get("/telas/auditoria-percurso-seguranca/?status=EM+VALIDAÇÃO")
		self.assertEqual(response.status_code, 200)

	def test_auditoria_date_filter_renders(self):
		self._login_staff()
		response = self.client.get("/telas/auditoria-percurso-seguranca/")
		self.assertEqual(response.status_code, 200)
		self.assertContains(response, "date-filter-modal")
		self.assertContains(response, "Aplicar Filtro")

	def test_auditoria_reorder_modal_is_rendered(self):
		self._login_staff()
		response = self.client.get("/telas/auditoria-percurso-seguranca/")
		self.assertEqual(response.status_code, 200)
		self.assertContains(response, "Confirmar Reordenação")
		self.assertContains(response, "reorder-action")
		self.assertContains(response, "reorder-position-select")

	def test_auditoria_export_csv(self):
		self._login_staff()
		response = self.client.get("/telas/auditoria-percurso-seguranca/?export=csv")
		self.assertEqual(response.status_code, 200)
		self.assertEqual(response["Content-Type"], "text/csv")
		self.assertIn("attachment; filename=\"auditoria_percurso_seguranca.csv\"", response["Content-Disposition"])
		self.assertIn("Ficha", response.content.decode("utf-8"))

	def test_fake_screen_list_builder(self):
		cards = build_fake_screen_list(quantity=3)
		self.assertEqual(len(cards), 3)
		self.assertEqual(cards[0]["slug"], "dev1")

	def test_login_route_works(self):
		response = self.client.get("/login/")
		self.assertEqual(response.status_code, 200)
		self.assertContains(response, "Acesso ao Portal")

	def test_cadastro_route_works(self):
		response = self.client.get("/cadastro/")
		self.assertEqual(response.status_code, 200)
		self.assertContains(response, "Criar sua conta")

	def test_cadastro_creates_paciente_and_redirects_to_login(self):
		response = self.client.post(
			"/cadastro/",
			{
				"nome_completo": "Joao da Silva",
				"cpf": "390.533.447-05",
				"data_nascimento": "1990-05-10",
				"email": "joao@example.com",
				"senha": "SenhaForte123!",
				"confirmar_senha": "SenhaForte123!",
			},
		)
		self.assertRedirects(response, "/login/")
		self.assertTrue(Paciente.objects.filter(cpf="39053344705").exists())
		paciente = Paciente.objects.get(cpf="39053344705")
		self.assertTrue(paciente.checar_senha("SenhaForte123!"))

	def test_cadastro_rejects_duplicate_cpf(self):
		paciente = Paciente(nome_completo="Existente", cpf="39053344705", email="a@a.com")
		paciente.set_senha("SenhaForte123!")
		paciente.save()

		response = self.client.post(
			"/cadastro/",
			{
				"nome_completo": "Outro Nome",
				"cpf": "390.533.447-05",
				"data_nascimento": "1990-05-10",
				"email": "outro@example.com",
				"senha": "OutraSenha123!",
			},
		)
		self.assertEqual(response.status_code, 200)
		self.assertEqual(Paciente.objects.count(), 1)
		self.assertContains(response, "Já existe uma conta cadastrada com este CPF.")

	def test_login_with_correct_credentials_redirects_to_area_paciente(self):
		paciente = Paciente(nome_completo="Joao da Silva", cpf="39053344705", email="joao@example.com")
		paciente.set_senha("SenhaForte123!")
		paciente.save()

		response = self.client.post(
			"/login/", {"cpf": "390.533.447-05", "senha": "SenhaForte123!"}
		)
		self.assertRedirects(response, "/area-paciente/")

		area_response = self.client.get("/area-paciente/")
		self.assertEqual(area_response.status_code, 200)

	def test_login_with_wrong_password_shows_error(self):
		paciente = Paciente(nome_completo="Joao da Silva", cpf="39053344705", email="joao@example.com")
		paciente.set_senha("SenhaForte123!")
		paciente.save()

		response = self.client.post(
			"/login/", {"cpf": "390.533.447-05", "senha": "senha-errada"}
		)
		self.assertEqual(response.status_code, 200)
		self.assertContains(response, "CPF ou senha inválidos")

	def test_area_paciente_requires_login(self):
		response = self.client.get("/area-paciente/")
		self.assertRedirects(response, "/login/")

	def test_logout_clears_session(self):
		paciente = Paciente(nome_completo="Joao da Silva", cpf="39053344705", email="joao@example.com")
		paciente.set_senha("SenhaForte123!")
		paciente.save()
		self.client.post("/login/", {"cpf": "390.533.447-05", "senha": "SenhaForte123!"})

		self.client.post("/logout/")
		response = self.client.get("/area-paciente/")
		self.assertRedirects(response, "/login/")


class FluxoAtendimentoIntegrationTests(TestCase):
	def setUp(self):
		self.paciente = Paciente.objects.create(
			nome_completo="Maria Teste",
			cpf="39053344705",
			data_nascimento="1990-05-10",
			nome_mae="Mae Teste",
		)
		self.agendamento = Agendamento.objects.create(
			paciente=self.paciente,
			data_agendamento=date.today(),
			tipo_atendimento="consulta",
			status=Agendamento.Status.AGENDADO,
		)
		self.usuario = UsuarioSistema.objects.create(
			nome_completo="Staff Teste",
			email_institucional="staff@teste.com",
			cpf="11122233344",
			nivel_acesso="recepcionista",
		)
		self.session = self.client.session
		self.session["staff_logged_in"] = True
		self.session["staff_usuario_id"] = self.usuario.pk
		self.session.save()

	def test_fluxo_completo_checkin_ate_conclusao(self):
		"""Fluxo completo: check-in → fila → chamar → iniciar → concluir."""
		from core.services import registrar_checkin
		encaixe = registrar_checkin(self.paciente, "1990-05-10", "Mae Teste")
		self.assertIsNotNone(encaixe)
		self.assertEqual(encaixe.status, EncaixePaciente.Status.AGUARDANDO)
		self.assertEqual(encaixe.origem, EncaixePaciente.Origem.CHECKIN)
		self.assertTrue(encaixe.senha.startswith("E"))
		self.assertEqual(encaixe.posicao_fila, 1)

		self.agendamento.refresh_from_db()
		self.assertEqual(self.agendamento.status, Agendamento.Status.CHECKIN_REALIZADO)

	def test_chamar_paciente_transiciona_para_chamado(self):
		from core.services import registrar_checkin
		encaixe = registrar_checkin(self.paciente, "1990-05-10", "Mae Teste")

		response = self.client.post("/sistema/chamar/", {"senha": encaixe.senha})
		self.assertEqual(response.status_code, 200)
		data = response.json()
		self.assertTrue(data["ok"])

		encaixe.refresh_from_db()
		self.assertEqual(encaixe.status, EncaixePaciente.Status.CHAMADO)
		self.assertIsNotNone(encaixe.chamado_em)
		self.assertEqual(encaixe.sala, "Sala 1")

	def test_chamar_paciente_requer_autenticacao(self):
		self.session.flush()
		self.session.save()
		from core.services import registrar_checkin
		encaixe = registrar_checkin(self.paciente, "1990-05-10", "Mae Teste")

		response = self.client.post(
			"/sistema/chamar/", {"senha": encaixe.senha}, headers={"x-requested-with": "XMLHttpRequest"}
		)
		self.assertEqual(response.status_code, 401)

	def test_chamar_paciente_rejeita_status_invalido(self):
		from core.services import registrar_checkin
		encaixe = registrar_checkin(self.paciente, "1990-05-10", "Mae Teste")
		encaixe.status = EncaixePaciente.Status.CONCLUIDO
		encaixe.save()

		response = self.client.post("/sistema/chamar/", {"senha": encaixe.senha})
		self.assertEqual(response.status_code, 409)
		self.assertIn("não está aguardando", response.json()["erro"])

	def test_iniciar_atendimento_apos_chamar(self):
		from core.services import registrar_checkin
		encaixe = registrar_checkin(self.paciente, "1990-05-10", "Mae Teste")
		self.client.post("/sistema/chamar/", {"senha": encaixe.senha})

		response = self.client.post(f"/encaixe/{encaixe.pk}/iniciar-atendimento/")
		self.assertEqual(response.status_code, 200)
		self.assertTrue(response.json()["ok"])

		encaixe.refresh_from_db()
		self.assertEqual(encaixe.status, EncaixePaciente.Status.ATENDIMENTO)

	def test_concluir_atendimento_apos_iniciar(self):
		from core.services import registrar_checkin
		encaixe = registrar_checkin(self.paciente, "1990-05-10", "Mae Teste")
		self.client.post("/sistema/chamar/", {"senha": encaixe.senha})
		self.client.post(f"/encaixe/{encaixe.pk}/iniciar-atendimento/")

		response = self.client.post(f"/encaixe/{encaixe.pk}/concluir-atendimento/")
		self.assertEqual(response.status_code, 200)
		data = response.json()
		self.assertTrue(data["ok"])
		self.assertIn("pesquisa-satisfacao", data["redirect_url"])

		encaixe.refresh_from_db()
		self.assertEqual(encaixe.status, EncaixePaciente.Status.CONCLUIDO)

	def test_painel_chamada_com_dados_reais(self):
		from core.services import registrar_checkin
		encaixe = registrar_checkin(self.paciente, "1990-05-10", "Mae Teste")
		self.client.post("/sistema/chamar/", {"senha": encaixe.senha})

		context = get_painel_chamada_context(use_real_data=True)
		self.assertEqual(context["current_call"]["ticket"], encaixe.senha)
		self.assertEqual(context["current_call"]["patient_name"], encaixe.nome_completo.upper())
		self.assertIn(context["current_call"]["room"], context["current_call"]["room"])
		self.assertTrue(len(context["recent_calls"]) >= 1)
		self.assertEqual(context["recent_calls"][0]["ticket"], encaixe.senha)

	def test_acompanhamento_com_dados_reais(self):
		from core.services import registrar_checkin
		encaixe = registrar_checkin(self.paciente, "1990-05-10", "Mae Teste")

		session = self.client.session
		session["encaixe_id"] = encaixe.pk
		session["paciente_id"] = self.paciente.pk
		session.save()

		response = self.client.get("/acompanhamento-atendimento/")
		self.assertEqual(response.status_code, 200)
		self.assertContains(response, encaixe.nome_completo)
		self.assertContains(response, encaixe.senha)

	def test_validar_encaixe_flow(self):
		from core.services import registrar_encaixe
		encaixe = registrar_encaixe({
			"nome_completo": "Paciente Encaixe",
			"cpf": "12345678901",
			"data_nascimento": None,
			"nome_mae": "",
			"tipos_atendimento": ["consulta"],
			"justificativa": "",
		})
		self.assertEqual(encaixe.status, EncaixePaciente.Status.VALIDACAO)
		self.assertEqual(encaixe.origem, EncaixePaciente.Origem.ENCAIXE)

		response = self.client.post(f"/encaixe/{encaixe.pk}/validar/")
		self.assertEqual(response.status_code, 200)
		self.assertTrue(response.json()["ok"])

		encaixe.refresh_from_db()
		self.assertEqual(encaixe.status, EncaixePaciente.Status.AGUARDANDO)

	def test_fluxo_rejeita_pular_etapas(self):
		from core.services import registrar_checkin
		encaixe = registrar_checkin(self.paciente, "1990-05-10", "Mae Teste")

		response = self.client.post(f"/encaixe/{encaixe.pk}/concluir-atendimento/")
		self.assertEqual(response.status_code, 400)
		self.assertIn("não está em andamento", response.json()["erro"])

		response = self.client.post(f"/encaixe/{encaixe.pk}/iniciar-atendimento/")
		self.assertEqual(response.status_code, 400)
		self.assertIn("não foi chamado", response.json()["erro"])

	def test_posicao_fila_incremental(self):
		from core.services import registrar_checkin
		p2 = Paciente.objects.create(nome_completo="Paciente 2", cpf="22233344455")
		Agendamento.objects.create(paciente=p2, data_agendamento=date.today(), tipo_atendimento="consulta")

		e1 = registrar_checkin(self.paciente, "1990-05-10", "Mae Teste")
		e2 = registrar_checkin(p2, "1990-05-10", "")
		self.assertEqual(e1.posicao_fila, 1)
		self.assertEqual(e2.posicao_fila, 2)


class WebSocketEventosTests(TestCase):
	@override_settings(CHANNEL_LAYERS={"default": {"BACKEND": "channels.layers.InMemoryChannelLayer"}})
	def test_notificar_fila_atualizada_envia_evento(self):
		from core.websocket_utils import notificar_fila_atualizada
		from channels.layers import get_channel_layer
		from asgiref.sync import async_to_sync

		layer = get_channel_layer()
		async_to_sync(layer.group_add)("painel_chamada", "test_channel")

		Paciente.objects.create(nome_completo="Teste", cpf="39053344705")
		notificar_fila_atualizada()

		messages = async_to_sync(layer.receive)("test_channel")
		self.assertIsNotNone(messages)
		self.assertEqual(messages.get("type"), "fila_atualizada")

	@override_settings(CHANNEL_LAYERS={"default": {"BACKEND": "channels.layers.InMemoryChannelLayer"}})
	def test_notificar_painel_chamada_envia_evento(self):
		from core.websocket_utils import notificar_painel_chamada
		from channels.layers import get_channel_layer
		from asgiref.sync import async_to_sync

		layer = get_channel_layer()
		async_to_sync(layer.group_add)("painel_chamada", "test_channel")

		encaixe = EncaixePaciente.objects.create(
			nome_completo="Teste", cpf="39053344705",
			senha="E001", posicao_fila=1,
		)
		notificar_painel_chamada(encaixe, "Sala 1", "Guiche 1")

		messages = async_to_sync(layer.receive)("test_channel")
		self.assertIsNotNone(messages)
		self.assertEqual(messages.get("type"), "paciente_chamado")
		self.assertEqual(messages.get("senha"), "E001")

	@override_settings(CHANNEL_LAYERS={"default": {"BACKEND": "channels.layers.InMemoryChannelLayer"}})
	def test_notificar_paciente_envia_evento(self):
		from core.websocket_utils import notificar_paciente
		from channels.layers import get_channel_layer
		from asgiref.sync import async_to_sync

		layer = get_channel_layer()
		async_to_sync(layer.group_add)("paciente_39053344705", "test_channel")

		notificar_paciente("39053344705", "paciente_chamado", senha="E001", nome="Teste", sala="Sala 1")

		messages = async_to_sync(layer.receive)("test_channel")
		self.assertIsNotNone(messages)
		self.assertEqual(messages.get("type"), "paciente_chamado")



class AtalhosLoginTesteTests(TestCase):
	"""Atalhos de login da fase de testes (flag SHOW_TEST_LOGINS)."""

	@override_settings(SHOW_TEST_LOGINS=False)
	def test_atalhos_ocultos_por_padrao(self):
		response = self.client.get(reverse("login"))
		self.assertEqual(response.status_code, 200)
		self.assertNotContains(response, "atalhos-teste")
		self.assertNotContains(response, "123456")

	@override_settings(SHOW_TEST_LOGINS=True)
	def test_atalhos_exibidos_quando_flag_ligada(self):
		from core.usuarios_teste import USUARIOS_TESTE

		response = self.client.get(reverse("login"))
		self.assertContains(response, "Acessos de teste")
		for u in USUARIOS_TESTE:
			self.assertContains(response, u["nome_completo"])

	@override_settings(SHOW_TEST_LOGINS=True)
	def test_credenciais_dos_atalhos_autenticam(self):
		from django.core.management import call_command
		from core.usuarios_teste import USUARIOS_TESTE

		call_command("seed_usuarios", verbosity=0)
		for u in USUARIOS_TESTE:
			response = self.client.post(
				reverse("login"), {"cpf": u["cpf"], "senha": u["senha"]}
			)
			self.assertRedirects(
				response, reverse("sistema-interno"), fetch_redirect_response=False
			)


class LoginNativoDjangoTests(TestCase):
	"""Login apoiado nos recursos nativos do Django (hashers, sessions,
	password_validation) -- cobre a consolidacao feita em core.sessao,
	apps.core_domain.senha e core.services.autenticacao."""

	CPF_STAFF = "52998224725"
	CPF_PACIENTE = "39053344705"
	SENHA = "SenhaForte123!"

	def setUp(self):
		cache.clear()
		self.usuario = UsuarioSistema(
			nome_completo="Staff Login",
			email_institucional="staff.login@uncisal.com.br",
			cpf=self.CPF_STAFF,
			nivel_acesso=UsuarioSistema.NivelAcesso.RECEPCIONISTA,
		)
		self.usuario.set_senha(self.SENHA)
		self.usuario.save()

	def test_checar_senha_atualiza_hash_desatualizado(self):
		from django.contrib.auth.hashers import PBKDF2PasswordHasher

		antigo = PBKDF2PasswordHasher().encode(self.SENHA, "salt", iterations=1000)
		UsuarioSistema.objects.filter(pk=self.usuario.pk).update(senha_hash=antigo)
		self.usuario.refresh_from_db()

		self.assertTrue(self.usuario.checar_senha(self.SENHA))
		self.usuario.refresh_from_db()
		self.assertNotEqual(self.usuario.senha_hash, antigo)
		self.assertTrue(self.usuario.checar_senha(self.SENHA))

	def test_senha_errada_nao_altera_o_hash(self):
		hash_antes = self.usuario.senha_hash
		self.assertFalse(self.usuario.checar_senha("outra-senha"))
		self.usuario.refresh_from_db()
		self.assertEqual(self.usuario.senha_hash, hash_antes)

	def test_conta_sem_senha_definida_nao_autentica(self):
		self.usuario.senha_hash = ""
		self.usuario.save()
		self.assertFalse(self.usuario.checar_senha(""))
		self.assertFalse(self.usuario.checar_senha(self.SENHA))

	def test_login_staff_grava_so_a_chave_do_usuario(self):
		response = self.client.post(
			reverse("login"), {"cpf": self.CPF_STAFF, "senha": self.SENHA}
		)
		self.assertRedirects(response, reverse("sistema-interno"), fetch_redirect_response=False)
		self.assertEqual(self.client.session["staff_usuario_id"], self.usuario.pk)
		self.assertNotIn("staff_logged_in", self.client.session)

	def test_usuario_desativado_perde_o_acesso_com_sessao_aberta(self):
		self.client.post(reverse("login"), {"cpf": self.CPF_STAFF, "senha": self.SENHA})
		self.assertEqual(self.client.get(reverse("sistema-interno")).status_code, 200)

		UsuarioSistema.objects.filter(pk=self.usuario.pk).update(usuario_ativo=False)
		response = self.client.get(reverse("sistema-interno"))
		self.assertRedirects(response, reverse("login"), fetch_redirect_response=False)

	def test_logout_limpa_a_sessao(self):
		self.client.post(reverse("login"), {"cpf": self.CPF_STAFF, "senha": self.SENHA})
		self.client.post(reverse("logout"))
		self.assertNotIn("staff_usuario_id", self.client.session)

	def test_logout_por_get_nao_desloga(self):
		"""Um link/imagem em outra pagina nao pode encerrar a sessao."""
		self.client.post(reverse("login"), {"cpf": self.CPF_STAFF, "senha": self.SENHA})
		self.assertEqual(self.client.get(reverse("logout")).status_code, 405)
		self.assertIn("staff_usuario_id", self.client.session)

	def test_logout_exige_csrf(self):
		from django.test import Client

		cliente = Client(enforce_csrf_checks=True)
		cliente.post(reverse("login"), {"cpf": self.CPF_STAFF, "senha": self.SENHA})
		self.assertEqual(cliente.post(reverse("logout")).status_code, 403)

	def test_botao_sair_do_menu_envia_post_com_csrf(self):
		self.client.post(reverse("login"), {"cpf": self.CPF_STAFF, "senha": self.SENHA})
		html = self.client.get(reverse("sistema-interno")).content.decode()
		self.assertIn('action="/logout/"', html)
		self.assertIn("csrfmiddlewaretoken", html)
		self.assertNotIn('href="/logout/"', html)

	def test_cpf_inexistente_e_senha_errada_dao_a_mesma_mensagem(self):
		erradas = (
			{"cpf": self.CPF_STAFF, "senha": "errada"},
			{"cpf": self.CPF_PACIENTE, "senha": "errada"},
		)
		for dados in erradas:
			response = self.client.post(reverse("login"), dados)
			self.assertContains(response, "CPF ou senha inválidos.")

	def test_politica_de_senha_do_django_vale_na_troca_de_senha(self):
		from core.forms import AlterarSenhaForm

		fraca = AlterarSenhaForm(
			{"senha_atual": self.SENHA, "nova_senha": "12345678", "confirmar_nova_senha": "12345678"},
			instancia=self.usuario,
		)
		self.assertFalse(fraca.is_valid())
		mensagens = " ".join(fraca.errors["nova_senha"]).lower()
		self.assertIn("senha", mensagens)  # mensagem em portugues, nao em ingles
		self.assertNotIn("password", mensagens)

		forte = AlterarSenhaForm(
			{"senha_atual": self.SENHA, "nova_senha": "OutraSenhaBoa#42", "confirmar_nova_senha": "OutraSenhaBoa#42"},
			instancia=self.usuario,
		)
		self.assertTrue(forte.is_valid(), forte.errors)

	def test_api_login_aceita_cpf_formatado(self):
		from apps.mobile.api.serializers import PacienteLoginSerializer

		paciente = Paciente(nome_completo="Paciente Api", cpf=self.CPF_PACIENTE, email="api@a.com")
		paciente.set_senha(self.SENHA)
		paciente.save()

		serializer = PacienteLoginSerializer(data={"cpf": "390.533.447-05", "senha": self.SENHA})
		self.assertTrue(serializer.is_valid(), serializer.errors)
		self.assertEqual(serializer.validated_data["paciente"].pk, paciente.pk)


class HierarquiaAcessoTests(TestCase):
	"""Hierarquia dos niveis: a recepcionista opera todos os modulos de
	atendimento, mas nao exclui usuarios nem ve logs de auditoria; a
	coordenacao ve auditoria mas tambem nao exclui; o super admin faz tudo."""

	def _entrar_como(self, nivel, cpf):
		usuario = UsuarioSistema.objects.create(
			nome_completo=f"Teste {nivel}",
			email_institucional=f"{nivel}@teste.com",
			cpf=cpf,
			nivel_acesso=nivel,
		)
		sessao = self.client.session
		sessao["staff_usuario_id"] = usuario.pk
		sessao.save()
		return usuario

	def _alvo_para_excluir(self):
		return UsuarioSistema.objects.create(
			nome_completo="Alvo",
			email_institucional="alvo@teste.com",
			cpf="00000000191",
			nivel_acesso=UsuarioSistema.NivelAcesso.RECEPCIONISTA,
		)

	def test_recepcionista_acessa_todos_os_modulos_operacionais(self):
		self._entrar_como(UsuarioSistema.NivelAcesso.RECEPCIONISTA, "11111111111")
		rotas = (
			"/telas/auditoria-percurso-seguranca/?interno=1",  # Atendimentos do Dia
			"/dashboard-monitoramento/?interno=1",
			"/gestao-qualidade/?interno=1",
			"/meu-perfil/?interno=1",
			"/api/dashboard/qualidade-metrics/",
		)
		for rota in rotas:
			with self.subTest(rota=rota):
				self.assertEqual(self.client.get(rota).status_code, 200)

	def test_recepcionista_nao_acessa_configuracoes(self):
		"""O modulo de Configuracoes inteiro (niveis de acesso, gestao de
		usuarios e auditoria) e vedado a recepcionista, em leitura e escrita."""
		self._entrar_como(UsuarioSistema.NivelAcesso.RECEPCIONISTA, "11111111111")
		self.assertEqual(self.client.get("/configuracoes/?interno=1").status_code, 403)
		self.assertEqual(self.client.get("/configuracoes/?modulo=usuarios").status_code, 403)
		resposta = self.client.post("/configuracoes/", {"action": "create", "nome_completo": "X"})
		self.assertEqual(resposta.status_code, 403)
		self.assertFalse(UsuarioSistema.objects.filter(nome_completo="X").exists())

	def test_menu_do_sistema_interno_esconde_configuracoes_da_recepcionista(self):
		self._entrar_como(UsuarioSistema.NivelAcesso.RECEPCIONISTA, "11111111111")
		html = self.client.get("/sistema-interno/").content.decode()
		self.assertNotIn("tela=configuracoes", html)
		html = self.client.get("/sistema-interno/?tela=configuracoes").content.decode()
		self.assertNotIn("configuracoes/?interno=1", html)
		self.client.logout()
		self._entrar_como(UsuarioSistema.NivelAcesso.COORDENACAO, "22222222222")
		self.assertIn("tela=configuracoes", self.client.get("/sistema-interno/").content.decode())

	def test_coordenacao_e_super_admin_veem_a_auditoria(self):
		for nivel, cpf in (
			(UsuarioSistema.NivelAcesso.COORDENACAO, "22222222222"),
			(UsuarioSistema.NivelAcesso.SUPER_ADMIN, "33333333333"),
		):
			with self.subTest(nivel=nivel):
				self.client.logout()
				self._entrar_como(nivel, cpf)
				html = self.client.get("/configuracoes/?interno=1").content.decode()
				self.assertIn('data-module="audit"', html)
				self.assertIn("LOG BRUTO", html)

	def test_so_super_admin_exclui_usuarios(self):
		casos = (
			(UsuarioSistema.NivelAcesso.RECEPCIONISTA, "11111111111", 403, True),  # sem "usuarios": Configuracoes vedada
			(UsuarioSistema.NivelAcesso.COORDENACAO, "22222222222", 403, True),  # tem "usuarios", mas nao "deletar"
			(UsuarioSistema.NivelAcesso.SUPER_ADMIN, "33333333333", 302, False),
		)
		for nivel, cpf, status, ainda_existe in casos:
			with self.subTest(nivel=nivel):
				UsuarioSistema.objects.all().delete()
				self.client.logout()
				self._entrar_como(nivel, cpf)
				alvo = self._alvo_para_excluir()
				response = self.client.post(
					"/configuracoes/", {"action": "delete", "usuario_id": alvo.pk}
				)
				self.assertEqual(response.status_code, status)
				self.assertEqual(UsuarioSistema.objects.filter(pk=alvo.pk).exists(), ainda_existe)

	def test_botao_excluir_so_aparece_para_quem_pode(self):
		self._entrar_como(UsuarioSistema.NivelAcesso.COORDENACAO, "22222222222")
		self.assertNotIn('id="delete-user-button"', self.client.get("/configuracoes/?interno=1").content.decode())
		self.client.logout()
		self._entrar_como(UsuarioSistema.NivelAcesso.SUPER_ADMIN, "33333333333")
		self.assertIn('id="delete-user-button"', self.client.get("/configuracoes/?interno=1").content.decode())


class MetricasDashboardTests(TestCase):
	"""Metricas do dashboard e da qualidade: calculadas no banco (ORM) e com
	entrada validada por Form -- parametro invalido vira 400, nao 500."""

	def setUp(self):
		from datetime import timedelta

		from django.utils import timezone

		usuario = UsuarioSistema.objects.create(
			nome_completo="Coord", email_institucional="coord@teste.com",
			cpf="22222222222", nivel_acesso=UsuarioSistema.NivelAcesso.COORDENACAO,
		)
		sessao = self.client.session
		sessao["staff_usuario_id"] = usuario.pk
		sessao.save()
		self.hoje = timezone.localdate()
		agora = timezone.now()
		S = EncaixePaciente.Status

		def encaixe(n, status, sala="", espera_min=None, justificativa="", dias_atras=0):
			e = EncaixePaciente.objects.create(
				nome_completo=f"P{n}", cpf=f"0000000000{n}", senha=f"A{n}", posicao_fila=n,
				status=status, sala=sala, justificativa=justificativa,
				data_atendimento=self.hoje - timedelta(days=dias_atras),
				chamado_em=agora if espera_min is not None else None,
			)
			if espera_min is not None:
				EncaixePaciente.objects.filter(pk=e.pk).update(criado_em=agora - timedelta(minutes=espera_min))

		encaixe(1, S.CONCLUIDO, sala="Sala 1", espera_min=10)
		encaixe(2, S.CONCLUIDO, sala=" Sala 1 ", espera_min=20, justificativa="paciente deu falta")
		encaixe(3, S.CONCLUIDO, sala="", espera_min=30)
		encaixe(4, S.AGUARDANDO)
		encaixe(5, S.CONCLUIDO, espera_min=5, dias_atras=2)

	def test_totais_tempo_medio_e_absenteismo_calculados_no_banco(self):
		dados = self.client.get("/api/dashboard/metrics/").json()
		self.assertEqual(dados["totals"], {"total": 4, "aguardando": 1, "atendimento": 0, "concluidos": 3})
		self.assertEqual(dados["tme_average"], 20.0)
		self.assertEqual(
			dados["tme_by_reception"],
			[{"name": "Sala 1", "avg": 15.0}, {"name": "Sem sala", "avg": 30.0}],
		)
		self.assertEqual(dados["absenteismo_percentage"], 25)

	def test_indicadores_em_fluxo_e_pendencias_seguem_o_status(self):
		from core.services import dashboard

		S = EncaixePaciente.Status
		for n, status in enumerate((S.VALIDACAO, S.CHAMADO, S.ATENDIMENTO, S.AUSENTE), start=20):
			EncaixePaciente.objects.create(
				nome_completo=f"X{n}", cpf=f"0000000{n}0", senha=f"B{n}", posicao_fila=n,
				status=status, data_atendimento=self.hoje,
			)
		ind = dashboard.indicadores_do_dia()
		# 3 concluidos + 1 aguardando + validacao/chamado/atendimento/ausente
		self.assertEqual(ind["total"], 8)
		self.assertEqual(ind["concluidos"], 3)
		self.assertEqual(ind["em_fluxo"], 4)  # aguardando, validacao, chamado, atendimento
		self.assertEqual(ind["pendentes"], 2)  # aguardando + validacao

	def test_serie_diaria_traz_todos_os_dias_do_periodo(self):
		dados = self.client.get("/api/dashboard/metrics/").json()
		barras = dados["chart_bars"]
		self.assertEqual(len(barras), 7)
		self.assertEqual([b["height"] for b in barras][-3:], [1, 0, 4])

	def test_data_invalida_devolve_400(self):
		for rota in ("/api/dashboard/metrics/", "/api/dashboard/metrics/export/"):
			with self.subTest(rota=rota):
				resposta = self.client.get(rota, {"start_date": "31-02-xx"})
				self.assertEqual(resposta.status_code, 400)

	def test_exportacao_csv_usa_os_mesmos_filtros(self):
		resposta = self.client.get("/api/dashboard/metrics/export/", {"shift": "manha"})
		self.assertEqual(resposta.status_code, 200)
		self.assertEqual(resposta["Content-Type"], "text/csv")

	def test_qualidade_dias_invalido_devolve_400_e_padrao_30(self):
		self.assertEqual(self.client.get("/api/dashboard/qualidade-metrics/", {"days": "abc"}).status_code, 400)
		dados = self.client.get("/api/dashboard/qualidade-metrics/").json()
		self.assertEqual(dados["total"], 0)
		self.assertEqual([k["title"] for k in dados["kpis"]][0], "Satisfação Geral")

	def test_qualidade_distribuicao_e_atributos(self):
		from apps.core_domain.models import PesquisaSatisfacao

		for nota in (5, 4, 3, 1):
			PesquisaSatisfacao.objects.create(nota=nota, nota_espera=nota, comentario="ok" if nota == 1 else "")
		dados = self.client.get("/api/dashboard/qualidade-metrics/").json()
		self.assertEqual(dados["distribuicao"], {"1": 1, "2": 0, "3": 1, "4": 1, "5": 1})
		espera = next(a for a in dados["atributos"] if a["nome"] == "ESPERA")
		self.assertEqual((espera["otimo"], espera["bom"], espera["regular"], espera["ruim"]), (50, 25, 0, 25))
		atendimento = next(a for a in dados["atributos"] if a["nome"] == "ATENDIMENTO")
		self.assertEqual(atendimento["positivo"], 0)
		self.assertEqual(len(dados["alertas"]), 1)
		self.assertEqual(len(dados["feedbacks"]), 1)

	def test_dashboard_monitoramento_renderiza_em_portugues(self):
		resposta = self.client.get("/dashboard-monitoramento/?interno=1")
		self.assertEqual(resposta.status_code, 200)
		self.assertEqual(len(resposta.context["chart"]["bars"]), 7)
		self.assertRegex(resposta.context["current_date"], r"^\d{2} de [a-zçú]+ de \d{4}$")


class LimiteTentativasLoginTests(TestCase):
	"""Forca bruta: apos varias falhas o CPF (e o IP) ficam bloqueados por um
	tempo, inclusive para a senha correta, em todas as portas de entrada."""

	CPF = "52998224725"
	OUTRO_CPF = "39053344705"
	SENHA = "SenhaForte123!"

	def setUp(self):
		cache.clear()
		self.addCleanup(cache.clear)
		for cpf, email in ((self.CPF, "a@teste.com"), (self.OUTRO_CPF, "b@teste.com")):
			usuario = UsuarioSistema(
				nome_completo="Staff", email_institucional=email, cpf=cpf,
				nivel_acesso=UsuarioSistema.NivelAcesso.RECEPCIONISTA,
			)
			usuario.set_senha(self.SENHA)
			usuario.save()

	def _entrar(self, cpf, senha, **extra):
		return self.client.post(reverse("login"), {"cpf": cpf, "senha": senha}, **extra)

	def test_bloqueia_o_cpf_apos_o_limite_mesmo_com_a_senha_certa(self):
		for _ in range(5):
			self.assertContains(self._entrar(self.CPF, "errada"), "CPF ou senha inválidos")
		resposta = self._entrar(self.CPF, self.SENHA)
		self.assertContains(resposta, "Muitas tentativas")
		self.assertNotIn("staff_usuario_id", self.client.session)

	def test_outro_cpf_nao_e_afetado(self):
		for _ in range(5):
			self._entrar(self.CPF, "errada")
		self.assertRedirects(
			self._entrar(self.OUTRO_CPF, self.SENHA), reverse("sistema-interno"), fetch_redirect_response=False
		)

	def test_login_correto_zera_o_contador_do_cpf(self):
		for _ in range(4):
			self._entrar(self.CPF, "errada")
		self._entrar(self.CPF, self.SENHA)
		self.client.post(reverse("logout"))
		for _ in range(4):
			self.assertContains(self._entrar(self.CPF, "errada"), "CPF ou senha inválidos")

	@override_settings(LOGIN_MAX_FALHAS_POR_IP=3)
	def test_bloqueia_o_ip_que_testa_varios_cpfs(self):
		for cpf in ("11144477735", "52998224725", "39053344705"):
			self._entrar(cpf, "errada")
		self.assertContains(self._entrar("11144477735", "qualquer"), "Muitas tentativas")

	@override_settings(NUM_PROXIES_CONFIAVEIS=1)
	def test_ip_vem_do_proxy_confiavel_e_ignora_valor_forjado(self):
		from core.services.limite_login import ip_do_cliente

		req = RequestFactory().get("/", HTTP_X_FORWARDED_FOR="6.6.6.6, 201.0.0.9", REMOTE_ADDR="10.0.0.1")
		self.assertEqual(ip_do_cliente(req), "201.0.0.9")

	@override_settings(NUM_PROXIES_CONFIAVEIS=0)
	def test_sem_proxy_confiavel_usa_remote_addr(self):
		from core.services.limite_login import ip_do_cliente

		req = RequestFactory().get("/", HTTP_X_FORWARDED_FOR="6.6.6.6", REMOTE_ADDR="10.0.0.1")
		self.assertEqual(ip_do_cliente(req), "10.0.0.1")

	def test_api_de_login_do_paciente_tambem_limita(self):
		paciente = Paciente(nome_completo="Pac Teste", cpf="11144477735", email="p@teste.com")
		paciente.set_senha(self.SENHA)
		paciente.save()
		url = "/api/v1/pacientes/login/"
		for _ in range(5):
			self.assertEqual(self.client.post(url, {"cpf": paciente.cpf, "senha": "errada"}).status_code, 400)
		resposta = self.client.post(url, {"cpf": paciente.cpf, "senha": self.SENHA})
		self.assertEqual(resposta.status_code, 400)
		self.assertIn("Muitas tentativas", str(resposta.json()))


class PrimeiroAcessoSenhaProvisoriaTests(TestCase):
	"""Colaborador criado em Configuracoes nasce com senha provisoria e so
	consegue trocar a senha ate defini-la."""

	ADMIN_CPF = "11144477735"
	NOVO_CPF = "52998224725"
	PROVISORIA = "Provisoria123!"
	NOVA = "SenhaNova456!"

	def setUp(self):
		cache.clear()
		self.addCleanup(cache.clear)
		admin = UsuarioSistema(
			nome_completo="Admin Teste", email_institucional="admin@teste.com", cpf=self.ADMIN_CPF,
			nivel_acesso=UsuarioSistema.NivelAcesso.SUPER_ADMIN,
		)
		admin.set_senha("AdminSenha123!")
		admin.save()
		self.client.post(reverse("login"), {"cpf": self.ADMIN_CPF, "senha": "AdminSenha123!"})

	def _dados(self, **extra):
		dados = {
			"nome_completo": "Maria Nova", "email_institucional": "maria.nova@teste.com",
			"cpf": self.NOVO_CPF, "nivel_acesso": "recepcionista", "usuario_ativo": "true",
			"senha_provisoria": self.PROVISORIA,
		}
		dados.update(extra)
		return dados

	def _criar_e_entrar_como_novo(self):
		self.client.post("/configuracoes/", self._dados())
		self.client.post(reverse("logout"))
		return self.client.post(reverse("login"), {"cpf": self.NOVO_CPF, "senha": self.PROVISORIA})

	def test_cadastro_exige_senha_provisoria(self):
		resposta = self.client.post("/configuracoes/", self._dados(senha_provisoria=""))
		self.assertEqual(resposta.status_code, 200)
		self.assertContains(resposta, "Defina uma senha provisória")
		self.assertFalse(UsuarioSistema.objects.filter(cpf=self.NOVO_CPF).exists())

	def test_cadastro_rejeita_senha_fraca(self):
		resposta = self.client.post("/configuracoes/", self._dados(senha_provisoria="123"))
		self.assertEqual(resposta.status_code, 200)
		self.assertFalse(UsuarioSistema.objects.filter(cpf=self.NOVO_CPF).exists())

	def test_novo_colaborador_nasce_com_senha_provisoria_que_permite_login(self):
		self.client.post("/configuracoes/", self._dados())
		novo = UsuarioSistema.objects.get(cpf=self.NOVO_CPF)
		self.assertTrue(novo.deve_trocar_senha)
		self.assertTrue(novo.checar_senha(self.PROVISORIA))

	def test_com_senha_provisoria_so_a_troca_de_senha_e_liberada(self):
		self._criar_e_entrar_como_novo()
		for rota in ("/sistema-interno/", "/dashboard-monitoramento/", "/telas/auditoria-percurso-seguranca/"):
			with self.subTest(rota=rota):
				self.assertRedirects(
					self.client.get(rota), "/meu-perfil/?forcar=1", fetch_redirect_response=False
				)
		pagina = self.client.get("/meu-perfil/?forcar=1")
		self.assertEqual(pagina.status_code, 200)
		self.assertContains(pagina, "Sua senha é provisória")
		self.assertContains(pagina, 'class="senha-modal show"')

	def test_requisicao_ajax_bloqueada_com_json(self):
		self._criar_e_entrar_como_novo()
		resposta = self.client.get("/api/dashboard/metrics/", headers={"x-requested-with": "XMLHttpRequest"})
		self.assertEqual(resposta.status_code, 403)

	def test_logout_continua_liberado(self):
		self._criar_e_entrar_como_novo()
		self.assertRedirects(self.client.post(reverse("logout")), "/login/", fetch_redirect_response=False)
		self.assertNotIn("staff_usuario_id", self.client.session)

	def test_trocar_a_senha_libera_o_sistema(self):
		self._criar_e_entrar_como_novo()
		resposta = self.client.post(
			"/meu-perfil/",
			{"action": "trocar_senha", "senha_atual": self.PROVISORIA,
			 "nova_senha": self.NOVA, "confirmar_nova_senha": self.NOVA},
		)
		self.assertRedirects(resposta, reverse("sistema-interno"), fetch_redirect_response=False)
		novo = UsuarioSistema.objects.get(cpf=self.NOVO_CPF)
		self.assertFalse(novo.deve_trocar_senha)
		self.assertTrue(novo.checar_senha(self.NOVA))
		self.assertEqual(self.client.get("/dashboard-monitoramento/").status_code, 200)

	def test_senha_atual_errada_mantem_o_bloqueio(self):
		self._criar_e_entrar_como_novo()
		self.client.post(
			"/meu-perfil/",
			{"action": "trocar_senha", "senha_atual": "errada",
			 "nova_senha": self.NOVA, "confirmar_nova_senha": self.NOVA},
		)
		self.assertTrue(UsuarioSistema.objects.get(cpf=self.NOVO_CPF).deve_trocar_senha)
		self.assertRedirects(
			self.client.get("/sistema-interno/"), "/meu-perfil/?forcar=1", fetch_redirect_response=False
		)

	def test_editar_sem_senha_nao_altera_a_senha_de_ninguem(self):
		self.client.post("/configuracoes/", self._dados())
		novo = UsuarioSistema.objects.get(cpf=self.NOVO_CPF)
		UsuarioSistema.objects.filter(pk=novo.pk).update(deve_trocar_senha=False)
		self.client.post(
			"/configuracoes/",
			self._dados(action="update", usuario_id=novo.pk, nome_completo="Maria Editada", senha_provisoria=""),
		)
		novo.refresh_from_db()
		self.assertEqual(novo.nome_completo, "Maria Editada")
		self.assertFalse(novo.deve_trocar_senha)
		self.assertTrue(novo.checar_senha(self.PROVISORIA))

	def test_redefinir_senha_pelo_administrador_exige_nova_troca(self):
		self.client.post("/configuracoes/", self._dados())
		novo = UsuarioSistema.objects.get(cpf=self.NOVO_CPF)
		UsuarioSistema.objects.filter(pk=novo.pk).update(deve_trocar_senha=False)
		self.client.post(
			"/configuracoes/",
			self._dados(action="update", usuario_id=novo.pk, senha_provisoria="Redefinida789!"),
		)
		novo.refresh_from_db()
		self.assertTrue(novo.deve_trocar_senha)
		self.assertTrue(novo.checar_senha("Redefinida789!"))
		self.assertFalse(novo.checar_senha(self.PROVISORIA))


class GestaoUsuariosHierarquiaTests(TestCase):
	"""Coordenacao so gerencia recepcionistas; Super Admin gerencia todos."""

	def _logar(self, nivel, cpf):
		ator = UsuarioSistema.objects.create(
			nome_completo=f"Ator {nivel}", email_institucional=f"{nivel}@teste.com",
			cpf=cpf, nivel_acesso=nivel,
		)
		sessao = self.client.session
		sessao["staff_usuario_id"] = ator.pk
		sessao.save()
		return ator

	def _dados(self, **extra):
		dados = {
			"action": "create", "nome_completo": "Novo", "email_institucional": "novo@teste.com",
			"cpf": "52998224725", "nivel_acesso": "recepcionista", "usuario_ativo": "on",
			"senha_provisoria": "Senha@Forte123",
		}
		dados.update(extra)
		return dados

	def test_coordenacao_cria_recepcionista(self):
		self._logar(UsuarioSistema.NivelAcesso.COORDENACAO, "11144477735")
		self.client.post("/configuracoes/", self._dados())
		self.assertTrue(UsuarioSistema.objects.filter(cpf="52998224725").exists())

	def test_coordenacao_nao_cria_super_admin_nem_coordenacao(self):
		self._logar(UsuarioSistema.NivelAcesso.COORDENACAO, "11144477735")
		for nivel in ("super_admin", "coordenacao"):
			with self.subTest(nivel=nivel):
				self.client.post("/configuracoes/", self._dados(nivel_acesso=nivel))
				self.assertFalse(UsuarioSistema.objects.filter(cpf="52998224725").exists())

	def test_coordenacao_nao_edita_nem_inativa_conta_superior(self):
		self._logar(UsuarioSistema.NivelAcesso.COORDENACAO, "11144477735")
		admin = UsuarioSistema.objects.create(
			nome_completo="Admin", email_institucional="a@teste.com",
			cpf="39053344705", nivel_acesso=UsuarioSistema.NivelAcesso.SUPER_ADMIN,
		)
		for acao in ("toggle", "update"):
			with self.subTest(acao=acao):
				resposta = self.client.post(
					"/configuracoes/", self._dados(action=acao, usuario_id=admin.pk, cpf=admin.cpf)
				)
				self.assertEqual(resposta.status_code, 403)
		admin.refresh_from_db()
		self.assertTrue(admin.usuario_ativo)
		self.assertEqual(admin.nivel_acesso, UsuarioSistema.NivelAcesso.SUPER_ADMIN)

	def test_super_admin_cria_qualquer_nivel(self):
		self._logar(UsuarioSistema.NivelAcesso.SUPER_ADMIN, "11144477735")
		self.client.post("/configuracoes/", self._dados(nivel_acesso="coordenacao"))
		self.assertEqual(
			UsuarioSistema.objects.get(cpf="52998224725").nivel_acesso, UsuarioSistema.NivelAcesso.COORDENACAO
		)

	def test_selects_da_tela_so_oferecem_niveis_permitidos(self):
		self._logar(UsuarioSistema.NivelAcesso.COORDENACAO, "11144477735")
		html = self.client.get("/configuracoes/").content.decode()
		self.assertNotIn('value="super_admin"', html)

	def test_menu_do_perfil_oculta_configuracoes_para_recepcionista(self):
		self._logar(UsuarioSistema.NivelAcesso.RECEPCIONISTA, "11144477735")
		html = self.client.get("/meu-perfil/").content.decode()
		self.assertNotIn('href="/configuracoes/"', html)
