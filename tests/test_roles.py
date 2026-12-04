"""Tests for the role-constants refactor (9.8, #144).

Role names are written once: `CUSTOMER`, `MANAGER` and `DRIVER` in app/schemas/customer.py, mirrored
for the browser in frontend/roles.mjs. Everything else refers to those names, so a misspelt role is an
import error (or, for `require_roles`, a startup error) instead of a check that silently never matches.
"""

import re
import typing

import pytest

from app.api.dependencies import REPORTING_ROLES, require_roles
from app.core.config import BASE_DIR
from app.schemas.customer import CUSTOMER, DRIVER, MANAGER, ROLES, Customer, Role

ROLE_STRING = re.compile(r"""["'](%s)["']""" % "|".join(ROLES))

# The only files allowed to spell the roles out
BACKEND_SOURCE = BASE_DIR / "app" / "schemas" / "customer.py"
FRONTEND_SOURCE = BASE_DIR / "frontend" / "roles.mjs"


def offenders(paths, allowed) -> list[str]:
    found = []
    for path in paths:
        if path == allowed:
            continue
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
            if ROLE_STRING.search(line):
                found.append(f"{path.relative_to(BASE_DIR)}:{number}: {line.strip()}")
    return found


def test_the_roles_are_defined_once():
    assert (CUSTOMER, MANAGER, DRIVER) == ROLES == ("customer", "manager", "driver")
    assert typing.get_args(Role) == ROLES
    assert typing.get_args(Customer.model_fields["role"].annotation) == ROLES


def test_no_role_string_is_written_in_the_backend_outside_the_customer_schema():
    # Use CUSTOMER, MANAGER and DRIVER from app/schemas/customer.py instead
    assert offenders(sorted((BASE_DIR / "app").rglob("*.py")), BACKEND_SOURCE) == []


def test_no_role_string_is_written_in_the_frontend_outside_roles_mjs():
    # Use ROLES (or hasRole/isManager/canViewReports) from frontend/roles.mjs instead
    frontend = sorted([*(BASE_DIR / "frontend").glob("*.js"), *(BASE_DIR / "frontend").glob("*.mjs")])
    assert offenders(frontend, FRONTEND_SOURCE) == []


def test_the_frontend_roles_mirror_the_backend_roles():
    source = FRONTEND_SOURCE.read_text(encoding="utf-8")
    declared = re.search(r"export const ROLES = Object\.freeze\(\{(.*?)\}\)", source).group(1)

    assert tuple(re.findall(r""":\s*["']([a-z_]+)["']""", declared)) == ROLES


def test_reporting_roles_are_known_roles():
    assert set(REPORTING_ROLES) <= set(ROLES)


@pytest.mark.parametrize("roles", [("manger",), (MANAGER, "Driver"), ("admin",)])
def test_require_roles_rejects_an_unknown_role_when_the_route_is_built(roles):
    # Before the refactor a typo here built a dependency that refused every account with a 403
    with pytest.raises(ValueError, match="Unknown role"):
        require_roles(*roles)


def test_require_roles_accepts_every_known_role():
    require_roles(*ROLES)
