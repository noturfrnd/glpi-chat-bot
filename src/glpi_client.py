import os
from typing import Any, Dict, Optional

import requests
from dotenv import load_dotenv

load_dotenv()

TICKET_CLOSED_STATUS = 6


def _numeric_user_id(value: Any) -> int | None:
    if type(value) is int and value > 0:
        return value
    if isinstance(value, str) and value.isdigit() and int(value) > 0:
        return int(value)
    return None


def _ticket_involves_user(ticket: Any, user_id: int) -> bool:
    team = ticket.get("team") if isinstance(ticket, dict) else None
    return isinstance(team, list) and any(
        isinstance(member, dict)
        and member.get("role") in {"requester", "assigned", "observer"}
        and member.get("type", "User") == "User"
        and _numeric_user_id(member.get("id")) == user_id
        for member in team
    )


class GLPIClient:
    """Cliente base para a API v2 do GLPI."""

    def __init__(
        self,
        base_url: Optional[str] = None,
        client_id: Optional[str] = None,
        client_secret: Optional[str] = None,
        username: Optional[str] = None,
        password: Optional[str] = None,
        scope: str = "api",
    ) -> None:
        self.base_url = (
            base_url
            or os.getenv("GLPI_BASE_URL")
            or "http://146.235.38.123:8080"
        ).rstrip("/")
        self.client_id = client_id or os.getenv("GLPI_CLIENT_ID")
        self.client_secret = client_secret or os.getenv("GLPI_CLIENT_SECRET")
        self.username = username or os.getenv("GLPI_USERNAME")
        self.password = password or os.getenv("GLPI_PASSWORD")
        self.scope = scope
        self.access_token: Optional[str] = None
        self.refresh_token: Optional[str] = None
        self.last_status_code: Optional[int] = None

    def ensure_credentials(self) -> None:
        missing = [
            name
            for name, value in {
                "GLPI_CLIENT_ID": self.client_id,
                "GLPI_CLIENT_SECRET": self.client_secret,
                "GLPI_USERNAME": self.username,
                "GLPI_PASSWORD": self.password,
            }.items()
            if value in (None, "")
        ]
        if missing:
            raise ValueError(
                "Credenciais ausentes. Defina as variáveis de ambiente: "
                + ", ".join(missing)
                + " ou passe os parâmetros na criação do cliente."
            )

    def get_token(self) -> Dict[str, Any]:
        self.ensure_credentials()
        payload = {
            "grant_type": "password",
            "client_id": self.client_id,
            "client_secret": self.client_secret,
            "username": self.username,
            "password": self.password,
            "scope": self.scope,
        }
        response = requests.post(f"{self.base_url}/api.php/token", json=payload, timeout=30)
        self.last_status_code = response.status_code
        data = self._parse_response(response)
        if response.status_code == 200 and isinstance(data, dict):
            self.access_token = data.get("access_token")
            self.refresh_token = data.get("refresh_token")
        return data

    def refresh_token_request(self) -> Dict[str, Any]:
        if not self.refresh_token:
            raise ValueError("Refresh token não disponível. Faça login primeiro.")
        payload = {
            "grant_type": "refresh_token",
            "client_id": self.client_id,
            "client_secret": self.client_secret,
            "refresh_token": self.refresh_token,
            "scope": self.scope,
        }
        response = requests.post(f"{self.base_url}/api.php/token", json=payload, timeout=30)
        self.last_status_code = response.status_code
        data = self._parse_response(response)
        if response.status_code == 200 and isinstance(data, dict):
            self.access_token = data.get("access_token")
            self.refresh_token = data.get("refresh_token")
        return data

    def request(self, method: str, path: str, *, params: Optional[Dict[str, Any]] = None, json_body: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        if not self.access_token:
            self.get_token()

        headers = {
            "Authorization": f"Bearer {self.access_token}",
            "Accept": "application/json",
        }
        if json_body is not None:
            headers["Content-Type"] = "application/json"

        url = f"{self.base_url}{path}"

        response = requests.request(
            method=method.upper(),
            url=url,
            headers=headers,
            params=params,
            json=json_body,
            timeout=30,
        )
        return {
            "status_code": response.status_code,
            "url": url,
            "params": params,
            "data": self._parse_response(response),
        }

    @staticmethod
    def _parse_response(response: requests.Response) -> Any:
        if response.content in (b"", None):
            return None
        try:
            return response.json()
        except ValueError:
            return response.text

    def me(self) -> Dict[str, Any]:
        return self.request("GET", "/api.php/v2/Administration/User/Me")

    def ticket_list(self, start: int = 0, limit: int = 5) -> Dict[str, Any]:
        return self.request(
            "GET",
            "/api.php/v2/Assistance/Ticket",
            params={"start": start, "limit": limit},
        )

    def tickets_by_user(
            self,
            user_id: int,
            limit: int = 100
    ) -> Dict[str, Any]:

        if user_id <= 0:
            raise ValueError("O ID do usuário deve ser positivo.")

        if limit <= 0:
            raise ValueError("O limite deve ser positivo.")

        tickets_usuario = []
        start = 0

        while True:
            response = self.ticket_list(start=start, limit=limit)

            status = response["status_code"]

            if not 200 <= status < 300:
                return {
                    "status_code": status,
                    "data": response["data"],
                }

            tickets = response["data"]

            if not isinstance(tickets, list):
                raise ValueError("Resposta inesperada da API GLPI.")

            for ticket in tickets:
                if _ticket_involves_user(ticket, user_id):
                    tickets_usuario.append(ticket)

            if len(tickets) < limit or not tickets:
                break

            start += limit

        return {
            "status_code": 200,
            "user_id": user_id,
            "total": len(tickets_usuario),
            "data": tickets_usuario,
        }

    def ticket_detail(self, ticket_id: int) -> Dict[str, Any]:
        return self.request("GET", f"/api.php/v2/Assistance/Ticket/{ticket_id}")

    def ticket_timeline(self, ticket_id: int) -> Dict[str, Any]:
        return self.request("GET", f"/api.php/v2/Assistance/Ticket/{ticket_id}/Timeline")

    def knowledgebase_articles(self, start: int = 0, limit: int = 5) -> Dict[str, Any]:
        return self.request(
            "GET",
            "/api.php/v2/Knowledgebase/Article",
            params={"start": start, "limit": limit},
        )

    def itil_categories(self, start: int = 0, limit: int = 5) -> Dict[str, Any]:
        return self.request(
            "GET",
            "/api.php/v2/Dropdowns/ITILCategory",
            params={"start": start, "limit": limit},
        )

    def users(self, start: int = 0, limit: int = 5) -> Dict[str, Any]:
        return self.request(
            "GET",
            "/api.php/v2/Administration/User",
            params={"start": start, "limit": limit},
        )

    def get_all_users(self, batch_size: int = 100) -> list[Dict[str, Any]]:
        """Busca usuários no GLPI tratando paginação da API (sucesso para 200 e 206)."""
        all_users: list[Dict[str, Any]] = []
        start = 0

        while True:
            response = self.users(start=start, limit=batch_size)
            status = response.get("status_code", 500)

            if not 200 <= status < 300:
                if start == 0:
                    raise requests.HTTPError(
                        f"GLPI retornou status HTTP {status}: {response.get('data')}"
                    )
                break

            data = response.get("data")
            if not isinstance(data, list):
                if isinstance(data, dict):
                    all_users.append(data)
                break

            all_users.extend(data)

            if len(data) < batch_size or status == 200:
                break

            start += batch_size

        return all_users

    def approve_ticket(self, validation_id: int, comment: str = "") -> Dict[str, Any]:
        return self.request(
            "PATCH",
            f"/api.php/v2/TicketValidation/{validation_id}",
            json_body={
                "status": 3,
                "comment_submission": comment,
            },
        )

    def create_ticket(self, name: str, content: str) -> Dict[str, Any]:
        return self.request(
            "POST",
            "/api.php/v2/Assistance/Ticket",
            json_body={"name": name, "content": content},
        )

    def add_ticket_requester(self, ticket_id: int, user_id: int) -> Dict[str, Any]:
        return self.request(
            "POST",
            f"/api.php/v2/Assistance/Ticket/{ticket_id}/TeamMember",
            json_body={"type": "User", "id": user_id, "role": "requester"},
        )

    def add_followup(self, ticket_id: int, content: str, user_id: int) -> Dict[str, Any]:
        return self.request(
            "POST",
            f"/api.php/v2/Assistance/Ticket/{ticket_id}/Timeline/Followup",
            json_body={"content": content, "user": {"id": user_id}},
        )

    def update_ticket(self, ticket_id: int, **fields: Any) -> Dict[str, Any]:
        return self.request(
            "PATCH",
            f"/api.php/v2/Assistance/Ticket/{ticket_id}",
            json_body=fields,
        )

    def approve_ticket(self, ticket_id: int) -> Dict[str, Any]:
        return self.update_ticket(ticket_id, status=TICKET_CLOSED_STATUS)


def pretty_print(label: str, payload: Dict[str, Any]) -> None:
    print(f"\n===== {label} =====")
    print(f"Status HTTP: {payload.get('status_code')}")
    print(f"URL: {payload.get('url')}")
    if payload.get("params"):
        print(f"Parâmetros: {payload['params']}")
    print("Retorno:")
    print(payload.get("data"))
