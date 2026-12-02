import os
import unittest
from unittest.mock import patch

from src.glpi_client import GLPIClient


class GLPIClientConfigurationTests(unittest.TestCase):
    def test_uses_the_current_glpi_server_as_default(self):
        with patch.dict(os.environ, {}, clear=True):
            client = GLPIClient()

        self.assertEqual(client.base_url, "http://146.235.38.123:8080")

    def test_environment_url_overrides_the_default(self):
        with patch.dict(
            os.environ,
            {"GLPI_BASE_URL": "http://glpi.example:8080/"},
            clear=True,
        ):
            client = GLPIClient()

        self.assertEqual(client.base_url, "http://glpi.example:8080")

    def test_explicit_url_overrides_the_environment(self):
        with patch.dict(
            os.environ,
            {"GLPI_BASE_URL": "http://glpi.example:8080"},
            clear=True,
        ):
            client = GLPIClient(base_url="http://127.0.0.1:8080/")

        self.assertEqual(client.base_url, "http://127.0.0.1:8080")


class GLPIClientTicketRequesterTests(unittest.TestCase):
    def test_adds_requester_through_ticket_team_member_endpoint(self):
        client = GLPIClient()
        expected = {"status_code": 201, "data": None}

        with patch.object(client, "request", return_value=expected) as request:
            result = client.add_ticket_requester(ticket_id=42, user_id=7)

        self.assertEqual(result, expected)
        request.assert_called_once_with(
            "POST",
            "/api.php/v2/Assistance/Ticket/42/TeamMember",
            json_body={"type": "User", "id": 7, "role": "requester"},
        )


class GLPIClientFollowupTests(unittest.TestCase):
    def test_adds_followup_as_the_authenticated_session_user(self):
        client = GLPIClient()
        expected = {"status_code": 201, "data": {"id": 13}}

        with patch.object(client, "request", return_value=expected) as request:
            result = client.add_followup(
                ticket_id=42,
                content="Ainda sem acesso.",
                user_id=7,
            )

        self.assertEqual(result, expected)
        request.assert_called_once_with(
            "POST",
            "/api.php/v2/Assistance/Ticket/42/Timeline/Followup",
            json_body={"content": "Ainda sem acesso.", "user": {"id": 7}},
        )


if __name__ == "__main__":
    unittest.main()
