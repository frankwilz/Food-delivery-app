"""Tests for favourite restaurants: GET, PUT and DELETE /customers/me/favourites."""

import json
import threading

from fastapi.testclient import TestClient

from app.core.security import create_access_token
from app.main import app
from app.services.favourite_service import FAVOURITES_FIELD

ANA_ID, BEN_ID, CHLOE_DEACTIVATED_ID, MANAGER_ID, DRIVER_ID = 1, 2, 3, 4, 5
BOSTON_PIZZA, TACO_BELL, OKANAGAN_SUSHI_CLOSED = 1, 2, 3


def auth(account_id: int) -> dict:
    return {"Authorization": f"Bearer {create_access_token(account_id)}"}


ANA, BEN, CHLOE, MANAGER, DRIVER = (auth(i) for i in (ANA_ID, BEN_ID, CHLOE_DEACTIVATED_ID, MANAGER_ID, DRIVER_ID))


def favourite_ids(client, headers) -> list[int]:
    response = client.get("/customers/me/favourites", headers=headers)
    assert response.status_code == 200
    return [restaurant["id"] for restaurant in response.json()]


def stored(tmp_path, account_id: int) -> dict:
    customers = json.loads((tmp_path / "customers.json").read_text(encoding="utf-8"))
    return next(customer for customer in customers if customer["id"] == account_id)


def test_no_favourites_until_one_is_saved(client):
    assert favourite_ids(client, ANA) == []


def test_saving_returns_the_restaurants_newest_first(client):
    first = client.put(f"/customers/me/favourites/{BOSTON_PIZZA}", headers=ANA)
    assert first.status_code == 200
    assert [restaurant["name"] for restaurant in first.json()] == ["Boston Pizza"]

    second = client.put(f"/customers/me/favourites/{TACO_BELL}", headers=ANA)
    assert [restaurant["id"] for restaurant in second.json()] == [TACO_BELL, BOSTON_PIZZA]
    assert second.json()[0] == client.get(f"/restaurants/{TACO_BELL}").json()
    assert favourite_ids(client, ANA) == [TACO_BELL, BOSTON_PIZZA]


def test_favourites_are_saved_on_the_account_and_survive_a_restart(client, tmp_path):
    client.put(f"/customers/me/favourites/{BOSTON_PIZZA}", headers=ANA)

    assert stored(tmp_path, ANA_ID)[FAVOURITES_FIELD] == [BOSTON_PIZZA]
    # A new client reads the file again, as after a server restart
    assert favourite_ids(TestClient(app), ANA) == [BOSTON_PIZZA]


def test_saving_twice_changes_nothing(client, tmp_path):
    client.put(f"/customers/me/favourites/{BOSTON_PIZZA}", headers=ANA)
    before = (tmp_path / "customers.json").read_bytes()

    again = client.put(f"/customers/me/favourites/{BOSTON_PIZZA}", headers=ANA)

    assert again.status_code == 200
    assert [restaurant["id"] for restaurant in again.json()] == [BOSTON_PIZZA]
    assert (tmp_path / "customers.json").read_bytes() == before


def test_a_closed_restaurant_can_be_saved_and_shows_as_closed(client):
    response = client.put(f"/customers/me/favourites/{OKANAGAN_SUSHI_CLOSED}", headers=ANA)

    assert response.status_code == 200
    assert response.json()[0]["is_open"] is False


def test_an_unknown_restaurant_is_404_and_nothing_is_written(client, tmp_path):
    before = (tmp_path / "customers.json").read_bytes()

    response = client.put("/customers/me/favourites/999", headers=ANA)

    assert response.status_code == 404
    assert response.json() == {"detail": "Restaurant 999 not found"}
    assert (tmp_path / "customers.json").read_bytes() == before


def test_removing_a_favourite(client):
    client.put(f"/customers/me/favourites/{BOSTON_PIZZA}", headers=ANA)
    client.put(f"/customers/me/favourites/{TACO_BELL}", headers=ANA)

    response = client.delete(f"/customers/me/favourites/{BOSTON_PIZZA}", headers=ANA)

    assert response.status_code == 200
    assert [restaurant["id"] for restaurant in response.json()] == [TACO_BELL]
    assert favourite_ids(client, ANA) == [TACO_BELL]


def test_removing_one_that_is_not_saved_changes_nothing(client, tmp_path):
    before = (tmp_path / "customers.json").read_bytes()

    for restaurant_id in (BOSTON_PIZZA, 999):
        response = client.delete(f"/customers/me/favourites/{restaurant_id}", headers=ANA)
        assert response.status_code == 200
        assert response.json() == []
    assert (tmp_path / "customers.json").read_bytes() == before


def test_favourites_show_the_restaurant_as_it_is_now(client, manager_client):
    client.put(f"/customers/me/favourites/{BOSTON_PIZZA}", headers=ANA)

    manager_client.patch(f"/restaurants/{BOSTON_PIZZA}", json={"name": "Boston Pizza Downtown", "is_open": False})

    [restaurant] = client.get("/customers/me/favourites", headers=ANA).json()
    assert (restaurant["name"], restaurant["is_open"]) == ("Boston Pizza Downtown", False)


def test_each_account_only_sees_its_own_favourites(client):
    client.put(f"/customers/me/favourites/{BOSTON_PIZZA}", headers=ANA)
    client.put(f"/customers/me/favourites/{TACO_BELL}", headers=BEN)

    assert favourite_ids(client, ANA) == [BOSTON_PIZZA]
    assert favourite_ids(client, BEN) == [TACO_BELL]


def test_managers_and_drivers_have_their_own_favourites(client):
    for headers in (MANAGER, DRIVER):
        assert client.put(f"/customers/me/favourites/{TACO_BELL}", headers=headers).status_code == 200
        assert favourite_ids(client, headers) == [TACO_BELL]


def test_favourites_are_not_part_of_the_account_response(client):
    client.put(f"/customers/me/favourites/{BOSTON_PIZZA}", headers=ANA)

    me = client.get("/customers/me", headers=ANA).json()

    assert FAVOURITES_FIELD not in me
    assert set(me) == {"id", "name", "email", "delivery_address", "role", "is_active"}


def test_a_profile_update_keeps_the_favourites(client, tmp_path):
    client.put(f"/customers/me/favourites/{BOSTON_PIZZA}", headers=ANA)

    assert client.patch("/customers/me", json={"delivery_address": "9 New Road"}, headers=ANA).status_code == 200

    assert stored(tmp_path, ANA_ID)[FAVOURITES_FIELD] == [BOSTON_PIZZA]
    assert favourite_ids(client, ANA) == [BOSTON_PIZZA]


def test_a_deactivated_account_is_refused_and_nothing_is_written(client, tmp_path):
    before = (tmp_path / "customers.json").read_bytes()

    for method in ("GET", "PUT", "DELETE"):
        path = "/customers/me/favourites" + ("" if method == "GET" else f"/{BOSTON_PIZZA}")
        assert client.request(method, path, headers=CHLOE).status_code == 403
        assert client.request(method, path).status_code == 401
    assert (tmp_path / "customers.json").read_bytes() == before


def test_an_invalid_restaurant_id_is_422(client):
    for bad in ("0", "abc"):
        assert client.put(f"/customers/me/favourites/{bad}", headers=ANA).status_code == 422


def test_saves_at_the_same_time_are_all_kept(tmp_path):
    # Every request reads and writes customers.json; without the lock one save could overwrite another
    def save(restaurant_id):
        TestClient(app).put(f"/customers/me/favourites/{restaurant_id}", headers=ANA)

    threads = [threading.Thread(target=save, args=(restaurant_id,)) for restaurant_id in (1, 2, 3, 4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert sorted(stored(tmp_path, ANA_ID)[FAVOURITES_FIELD]) == [1, 2, 3, 4]


def test_openapi_documents_the_favourites_routes(client):
    paths = client.get("/openapi.json").json()["paths"]

    assert set(paths["/customers/me/favourites"]) == {"get"}
    assert set(paths["/customers/me/favourites/{restaurant_id}"]) == {"put", "delete"}
    put = paths["/customers/me/favourites/{restaurant_id}"]["put"]
    assert put["responses"]["200"]["content"]["application/json"]["schema"]["items"]["$ref"].endswith("/Restaurant")
    assert "404" in put["responses"]
