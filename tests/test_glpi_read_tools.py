"""Testes das ferramentas LangChain somente de leitura do GLPI."""

import json
import unittest

import requests

from src.glpi_read_tools import (
    MSG_CHAMADO_NAO_ENCONTRADO,
    criar_ferramentas_leitura,
)
from src.main import GLPIAuthContext


def chamado(
    ticket_id: int,
    *,
    status=(2, "Em atendimento"),
    titulo="Sem acesso à VPN",
    requester_id=7,
    role="requester",
):
    return {
        "id": ticket_id,
        "name": titulo,
        "status": {"id": status[0], "name": status[1]} if status is not None else None,
        "team": [{"id": requester_id, "role": role, "type": "User"}],
    }


class ClientStub:
    def __init__(
        self,
        *,
        tickets=None,
        tickets_status=200,
        detail=None,
        detail_status=200,
        timeline=None,
        timeline_status=200,
        tickets_error=None,
        detail_error=None,
        timeline_error=None,
    ):
        self.tickets = tickets if tickets is not None else [chamado(1), chamado(2, status=(5, "Resolvido"))]
        self.tickets_status = tickets_status
        self.detail = detail if detail is not None else chamado(9, status=(4, "Pendente"))
        self.detail_status = detail_status
        self.timeline = timeline if timeline is not None else []
        self.timeline_status = timeline_status
        self.tickets_error = tickets_error
        self.detail_error = detail_error
        self.timeline_error = timeline_error
        self.calls = []

    def tickets_by_user(self, *, user_id, limit):
        self.calls.append(("tickets_by_user", user_id, limit))
        if self.tickets_error is not None:
            raise self.tickets_error
        data = self.tickets if self.tickets_status < 400 else {"detail": "segredo-do-glpi"}
        return {"status_code": self.tickets_status, "data": data}

    def ticket_detail(self, ticket_id):
        self.calls.append(("ticket_detail", ticket_id))
        if self.detail_error is not None:
            raise self.detail_error
        data = self.detail if self.detail_status < 400 else {"detail": "segredo-do-glpi"}
        return {"status_code": self.detail_status, "data": data}

    def ticket_timeline(self, ticket_id):
        self.calls.append(("ticket_timeline", ticket_id))
        if self.timeline_error is not None:
            raise self.timeline_error
        data = self.timeline if self.timeline_status < 400 else {"detail": "segredo-do-glpi"}
        return {"status_code": self.timeline_status, "data": data}


def ferramentas(client, user_id=7):
    user = {"id": user_id} if user_id is not None else None
    claims = {"sub": str(user_id)} if user_id is not None else None
    context = GLPIAuthContext(client=client, user=user, jwt_claims=claims)
    return {ferramenta.name: ferramenta for ferramenta in criar_ferramentas_leitura(context)}


class FerramentasLeituraTests(unittest.TestCase):
    def test_exposes_expected_tools_and_only_business_arguments(self):
        tools = ferramentas(ClientStub())

        self.assertEqual(
            set(tools), {"buscar_meus_chamados_ativos", "consultar_status_chamado"}
        )
        self.assertEqual(set(tools["buscar_meus_chamados_ativos"].args), set())
        self.assertEqual(set(tools["consultar_status_chamado"].args), {"ticket_id"})

    def test_tool_descriptions_guide_when_each_one_is_used(self):
        tools = ferramentas(ClientStub())

        self.assertIn("chamados", tools["buscar_meus_chamados_ativos"].description)
        self.assertIn("status", tools["consultar_status_chamado"].description)
        self.assertIn("Não invente", tools["consultar_status_chamado"].description)

    def test_active_tickets_excludes_solved_and_closed_tickets(self):
        client = ClientStub(
            tickets=[
                chamado(1, status=(1, "Novo")),
                chamado(2, status=(5, "Resolvido")),
                chamado(3, status=(6, "Fechado")),
                chamado(4, status=(4, "Pendente")),
            ]
        )

        result = ferramentas(client)["buscar_meus_chamados_ativos"].invoke({})

        self.assertEqual(client.calls, [("tickets_by_user", 7, 100)])
        resposta = json.loads(result)
        self.assertEqual(resposta["user_id"], 7)
        self.assertEqual(resposta["total"], 2)
        self.assertEqual([item["id"] for item in resposta["chamados"]], [1, 4])

    def test_active_tickets_include_tickets_assigned_to_the_user(self):
        client = ClientStub(tickets=[chamado(14, role="assigned")])

        result = ferramentas(client)["buscar_meus_chamados_ativos"].invoke({})

        self.assertEqual(json.loads(result)["chamados"][0]["id"], 14)

    def test_active_tickets_include_tickets_observed_by_the_user(self):
        client = ClientStub(tickets=[chamado(14, role="observer")])

        result = ferramentas(client)["buscar_meus_chamados_ativos"].invoke({})

        self.assertEqual(json.loads(result)["chamados"][0]["id"], 14)

    def test_active_tickets_returns_clear_message_when_none_exist(self):
        client = ClientStub(tickets=[chamado(2, status=(5, "Resolvido"))])

        result = ferramentas(client)["buscar_meus_chamados_ativos"].invoke({})

        self.assertEqual(result, "Nenhum chamado ativo foi encontrado para o usuário #7.")

    def test_status_tool_returns_all_ticket_fields_and_timeline(self):
        details = {
            **chamado(14, status=(2, "Em atendimento"), titulo="E-mail indisponível"),
            "content": "<p>Descrição completa</p>",
            "priority": {"id": 3, "name": "Média"},
            "date": "2026-10-22 12:00:00",
            "team": [
                {"id": 7, "role": "requester", "type": "User"},
                {"id": 5, "role": "assigned", "name": "tecnico"},
            ],
        }
        timeline = [
            {
                "type": "Followup",
                "item": {"content": "<p>Comentário</p>", "is_private": False},
            },
            {
                "type": "Followup",
                "item": {"content": "<p>Nota interna</p>", "is_private": True},
            },
            {"type": "Solution", "item": {"content": "<p>Solução</p>"}},
        ]
        client = ClientStub(detail=details, timeline=timeline)

        result = ferramentas(client)["consultar_status_chamado"].invoke({"ticket_id": 14})

        self.assertEqual(client.calls, [("ticket_detail", 14), ("ticket_timeline", 14)])
        self.assertEqual(
            json.loads(result),
            {"chamado": details, "historico": [timeline[0], timeline[2]]},
        )

    def test_status_tool_does_not_disclose_another_users_ticket(self):
        client = ClientStub(
            detail=chamado(14, titulo="Ticket privado", requester_id=8)
        )

        result = ferramentas(client)["consultar_status_chamado"].invoke({"ticket_id": 14})

        self.assertEqual(result, MSG_CHAMADO_NAO_ENCONTRADO)
        self.assertNotIn("Ticket privado", result)
        self.assertEqual(client.calls, [("ticket_detail", 14)])

    def test_status_tool_allows_ticket_assigned_to_the_user(self):
        client = ClientStub(detail=chamado(14, role="assigned"))

        result = ferramentas(client)["consultar_status_chamado"].invoke({"ticket_id": 14})

        self.assertEqual(json.loads(result)["chamado"]["id"], 14)

    def test_status_tool_allows_ticket_observed_by_the_user(self):
        client = ClientStub(detail=chamado(14, role="observer"))

        result = ferramentas(client)["consultar_status_chamado"].invoke({"ticket_id": 14})

        self.assertEqual(json.loads(result)["chamado"]["id"], 14)

    def test_ticket_tools_require_a_backend_authenticated_user_id(self):
        client = ClientStub()
        result = ferramentas(client, user_id=None)[
            "buscar_meus_chamados_ativos"
        ].invoke({})

        self.assertIn("identificar o usuário autenticado", result)
        self.assertEqual(client.calls, [])

    def test_model_cannot_override_the_authenticated_user_id(self):
        client = ClientStub()
        result = ferramentas(client)["buscar_meus_chamados_ativos"].invoke(
            {"user_id": 8}
        )

        self.assertIn('"user_id": 7', result)
        self.assertEqual(client.calls, [("tickets_by_user", 7, 100)])

    def test_invalid_inputs_do_not_reach_glpi(self):
        for name, args in (
            ("consultar_status_chamado", {"ticket_id": -1}),
            ("consultar_status_chamado", {"ticket_id": 3, "user_id": 7}),
        ):
            with self.subTest(name=name, args=args):
                client = ClientStub()
                result = ferramentas(client)[name].invoke(args)

                self.assertTrue(result.startswith("Argumentos inválidos"))
                self.assertEqual(client.calls, [])

    def test_network_failures_become_friendly_messages(self):
        unavailable = ferramentas(
            ClientStub(tickets_error=requests.ConnectionError())
        )["buscar_meus_chamados_ativos"].invoke({})
        slow = ferramentas(
            ClientStub(detail_error=requests.Timeout())
        )["consultar_status_chamado"].invoke({"ticket_id": 9})

        self.assertIn("Não foi possível conectar ao GLPI", unavailable)
        self.assertIn("demorou demais", slow)

    def test_http_error_is_friendly_and_hides_upstream_detail(self):
        result = ferramentas(ClientStub(detail_status=500))["consultar_status_chamado"].invoke(
            {"ticket_id": 9}
        )

        self.assertIn("O GLPI está com problemas", result)
        self.assertNotIn("segredo-do-glpi", result)

    def test_timeline_http_error_is_friendly_and_hides_upstream_detail(self):
        result = ferramentas(ClientStub(timeline_status=500))["consultar_status_chamado"].invoke(
            {"ticket_id": 9}
        )

        self.assertIn("O GLPI está com problemas", result)
        self.assertNotIn("segredo-do-glpi", result)

    def test_malformed_response_is_a_friendly_error(self):
        result = ferramentas(ClientStub(tickets={"not": "a list"}))["buscar_meus_chamados_ativos"].invoke(
            {}
        )

        self.assertEqual(result, "O GLPI retornou uma resposta inesperada. Tente novamente.")

    def test_tool_error_has_error_status_for_the_agent(self):
        tool_call = {
            "name": "consultar_status_chamado",
            "args": {"ticket_id": 9},
            "id": "call-1",
            "type": "tool_call",
        }

        message = ferramentas(ClientStub(detail_status=404))["consultar_status_chamado"].invoke(
            tool_call
        )

        self.assertEqual(message.status, "error")


if __name__ == "__main__":
    unittest.main()
