import unittest
from unittest.mock import Mock

from fastapi import HTTPException
import requests

from src.config.pydantic.tickets import TicketCreateRequest
from src.errors import GLPIError
from src.main import GLPIAuthContext, create_ticket


class TicketCreationTests(unittest.TestCase):
    def setUp(self):
        self.client = Mock()
        self.context = GLPIAuthContext(
            client=self.client,
            user={"id": 7},
            jwt_claims={"sub": "7"},
            session_id="session-1",
        )
        self.payload = TicketCreateRequest(
            name="Problema com acesso",
            content="Não consigo entrar no sistema.",
        )
        self.client.create_ticket.return_value = {
            "status_code": 201,
            "data": {"id": 42, "href": "/Assistance/Ticket/42"},
        }
        self.client.add_ticket_requester.return_value = {
            "status_code": 201,
            "data": None,
        }

    def test_creates_ticket_and_assigns_session_user_as_requester(self):
        response = create_ticket(self.payload, self.context)

        self.assertEqual(response.status_code, 201)
        self.client.create_ticket.assert_called_once_with(
            "Problema com acesso",
            "Não consigo entrar no sistema.",
        )
        self.client.add_ticket_requester.assert_called_once_with(42, 7)

    def test_rejects_bypass_context_without_authenticated_session_user(self):
        self.context.user = None
        self.context.session_id = None

        with self.assertRaises(HTTPException) as error:
            create_ticket(self.payload, self.context)

        self.assertEqual(error.exception.status_code, 401)
        self.client.create_ticket.assert_not_called()

    def test_reports_partial_failure_if_requester_cannot_be_assigned(self):
        self.client.add_ticket_requester.return_value = {
            "status_code": 403,
            "data": {"detail": "forbidden"},
        }

        with self.assertRaises(GLPIError) as error:
            create_ticket(self.payload, self.context)

        self.assertEqual(error.exception.status_code, 502)
        self.assertIn("chamado #42 foi criado", error.exception.mensagem)

    def test_reports_partial_failure_if_requester_request_times_out(self):
        self.client.add_ticket_requester.side_effect = requests.Timeout()

        with self.assertRaises(GLPIError) as error:
            create_ticket(self.payload, self.context)

        self.assertEqual(error.exception.status_code, 502)
        self.assertIn("chamado #42 foi criado", error.exception.mensagem)

    def test_reports_missing_ticket_id_before_returning_success(self):
        self.client.create_ticket.return_value = {
            "status_code": 201,
            "data": {"href": "/Assistance/Ticket/42"},
        }

        with self.assertRaises(GLPIError) as error:
            create_ticket(self.payload, self.context)

        self.assertEqual(error.exception.status_code, 502)
        self.client.add_ticket_requester.assert_not_called()


if __name__ == "__main__":
    unittest.main()
