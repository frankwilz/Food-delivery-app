"""Tests for 8.6 (#135): the authorization audit.

The README's "Every route and who may call it" table is the record of which roles may call each
route. These tests fail if the table and the API disagree:

- every route in the API is in the table, and every row in the table is a real route;
- a protected route answers 401 without a token, and 403 for any role the table does not list,
  without changing any data file;
- it also answers 403 to a deactivated account of every role it does list (a deactivated account of
  a role it refuses anyway would not show whether deactivation is checked);
- the roles the table does list are let through (whatever the route then answers, it is not 401/403).

A new route only needs its row in the table to get all of these checks. The roles come from `ROLES`,
and every role needs an active demo account, so a new role is called on every route too.
"""

import json
import re

import pytest

from app.core.config import BASE_DIR
from app.core.security import create_access_token
from app.main import app
from app.schemas.customer import ROLES

README = (BASE_DIR / "README.md").read_text(encoding="utf-8")
CUSTOMERS = json.loads((BASE_DIR / "data" / "customers.json").read_text(encoding="utf-8"))

# The first active demo account of each role
ACCOUNTS = {}
for account in CUSTOMERS:
    if account["is_active"]:
        ACCOUNTS.setdefault(account["role"], account["id"])


def route_table() -> dict[tuple[str, str], str]:
    """Map (method, path) to the "Who may call it" cell of each row in the README table."""
    section = README.split("### Every route and who may call it", 1)[1].split("\n#", 1)[0]
    rows = {}
    for line in section.splitlines():
        match = re.match(r"\|\s*`([A-Z]+)`\s*\|\s*`([^`]+)`\s*\|\s*([^|]+?)\s*\|", line)
        if match:
            method, path, who = match.groups()
            assert (method, path) not in rows, f"{method} {path} is listed twice"
            rows[(method, path)] = who
    return rows


def allowed_roles(who: str) -> set[str] | None:
    """None for a public route, otherwise the roles that may call it."""
    if who == "Anyone":
        return None
    if who == "Any signed-in account":
        return set(ROLES)
    roles = {role.strip().lower() for role in re.split(r",|\bor\b", who) if role.strip()}
    unknown = roles - set(ROLES)
    assert not unknown, f"unknown role(s) {unknown} in the README route table"
    return roles


TABLE = route_table()
PROTECTED = [(method, path, allowed_roles(who)) for (method, path), who in TABLE.items() if allowed_roles(who)]
PUBLIC = [(method, path) for (method, path), who in TABLE.items() if allowed_roles(who) is None]


def auth(customer_id: int) -> dict:
    return {"Authorization": f"Bearer {create_access_token(customer_id)}"}


def call(client, method: str, path: str, headers: dict | None = None):
    # Any id will do: the role check runs before the route looks anything up, and no body is
    # needed because the check also runs before the body is validated
    url = re.sub(r"\{[^}]+\}", "1", path)
    return client.request(method, url, headers=headers)


def data_files(tmp_path) -> dict[str, bytes]:
    return {path.name: path.read_bytes() for path in sorted(tmp_path.glob("*.json"))}


def cases(*, refused: bool) -> list:
    """(method, path, role) for every role a protected route refuses (or lets through)."""
    return [
        pytest.param(method, path, role, id=f"{method} {path} as {role}")
        for method, path, roles in PROTECTED
        for role in ROLES
        if (role not in roles) == refused
    ]


def test_every_role_has_an_active_demo_account():
    # Without one, the checks below would never call a route as that role, so a route that let
    # a new role in by mistake would still pass
    assert ACCOUNTS.keys() == set(ROLES), f"add an active demo account for {set(ROLES) - ACCOUNTS.keys()}"


def test_the_table_lists_every_route_exactly_once():
    served = {(method.upper(), path) for path, operations in app.openapi()["paths"].items() for method in operations}

    missing = sorted(served - TABLE.keys())
    stale = sorted(TABLE.keys() - served)
    assert not missing, f"add these routes to the README table 'Every route and who may call it': {missing}"
    assert not stale, f"these README table rows are not routes of the API: {stale}"


def test_the_table_has_public_and_protected_routes():
    # Guards the parser: if the table format changed and nothing matched, every other test would pass vacuously
    assert len(PUBLIC) >= 5 and len(PROTECTED) >= 15


@pytest.mark.parametrize("method, path", [pytest.param(m, p, id=f"{m} {p}") for m, p, _ in PROTECTED])
def test_protected_routes_return_401_without_a_token(client, tmp_path, method, path):
    before = data_files(tmp_path)

    response = call(client, method, path)

    assert response.status_code == 401
    assert response.json() == {"detail": "Not authenticated"}
    assert data_files(tmp_path) == before


@pytest.mark.parametrize("method, path", [pytest.param(m, p, id=f"{m} {p}") for m, p, _ in PROTECTED])
def test_protected_routes_return_401_for_an_invalid_token(client, method, path):
    assert call(client, method, path, {"Authorization": "Bearer not-a-token"}).status_code == 401


def deactivate(tmp_path, customer_id: int) -> None:
    # The test's own copy of customers.json (see conftest), never the committed file
    path = tmp_path / "customers.json"
    customers = json.loads(path.read_text(encoding="utf-8"))
    for account in customers:
        if account["id"] == customer_id:
            account["is_active"] = False
    path.write_text(json.dumps(customers), encoding="utf-8")


@pytest.mark.parametrize("method, path, role", cases(refused=False))
def test_protected_routes_return_403_for_a_deactivated_account_of_an_allowed_role(client, tmp_path, method, path, role):
    deactivate(tmp_path, ACCOUNTS[role])
    before = data_files(tmp_path)

    response = call(client, method, path, auth(ACCOUNTS[role]))

    assert response.status_code == 403
    assert response.json()["detail"] == f"Customer {ACCOUNTS[role]} has been deactivated"
    assert data_files(tmp_path) == before


@pytest.mark.parametrize("method, path, role", cases(refused=True))
def test_protected_routes_return_403_for_roles_not_in_the_table(client, tmp_path, method, path, role):
    before = data_files(tmp_path)

    response = call(client, method, path, auth(ACCOUNTS[role]))

    assert response.status_code == 403
    assert response.json()["detail"].startswith("Only a ")
    assert data_files(tmp_path) == before


@pytest.mark.parametrize("method, path, role", cases(refused=False))
def test_protected_routes_let_in_the_roles_in_the_table(client, method, path, role):
    response = call(client, method, path, auth(ACCOUNTS[role]))

    assert response.status_code not in (401, 403), response.json()


@pytest.mark.parametrize("method, path", [pytest.param(m, p, id=f"{m} {p}") for m, p in PUBLIC])
def test_public_routes_need_no_token(client, method, path):
    assert call(client, method, path).status_code not in (401, 403)


@pytest.mark.parametrize("method, path", [pytest.param(m, p, id=f"{m} {p}") for m, p, _ in PROTECTED])
def test_protected_routes_document_401_and_403(client, method, path):
    responses = client.get("/openapi.json").json()["paths"][path][method.lower()]["responses"]

    assert {"401", "403"} <= responses.keys()
