import unittest
from unittest.mock import Mock

from fastapi import HTTPException

from src.config.pydantic.tickets import FollowupRequest
from src.main import GLPIAuthContext, add_followup


class FollowupApiTests(unittest.TestCase):
    def setUp(self):
        self.client = Mock()
        self.client.add_followup.return_value = {
            "status_code": 201,
            "data": {"id": 13, "href": "/Assistance/Ticket/42/Timeline/Followup/13"},
        }
        self.context = GLPIAuthContext(
            client=self.client,
            user={"id": 7},
            jwt_claims={"sub": "7"},
            session_id="session-1",
        )

    def test_followup_author_is_the_user_from_the_session(self):
        response = add_followup(
            42,
            FollowupRequest(content="Ainda sem acesso."),
            self.context,
        )

        self.assertEqual(response.status_code, 201)
        self.client.add_followup.assert_called_once_with(42, "Ainda sem acesso.", 7)

    def test_rejects_context_without_an_authenticated_session(self):
        self.context.user = None
        self.context.session_id = None

        with self.assertRaises(HTTPException) as error:
            add_followup(42, FollowupRequest(content="Comentário"), self.context)

        self.assertEqual(error.exception.status_code, 401)
        self.client.add_followup.assert_not_called()

    def test_rejects_session_without_a_valid_user_id(self):
        self.context.user = {"id": "7"}

        with self.assertRaises(HTTPException) as error:
            add_followup(42, FollowupRequest(content="Comentário"), self.context)

        self.assertEqual(error.exception.status_code, 401)
        self.client.add_followup.assert_not_called()


if __name__ == "__main__":
    unittest.main()
