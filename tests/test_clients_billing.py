from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.core.errors import AppError
from app.models.client import Client
from app.models.monthly_billing import MonthlyBilling
from app.models.task import Task
from app.services import billing_service

JUNE = "2026-06-01"


@pytest.fixture()
def admin(make_user):
    return make_user("admin@example.com", role="admin")


@pytest.fixture()
def ac(admin, client_for):
    return client_for("admin@example.com")


def bill(c, csrf, client_id, month=JUNE, expected="1000.00", received=None, **extra):
    body = {"client_id": str(client_id), "billing_month": month, "expected_amount": expected, **extra}
    if received is not None:
        body["received_amount"] = received
    return c.post("/api/v1/billing", json=body, headers=csrf)


# ---- clients ---------------------------------------------------------------------------------

def test_client_create_trim_and_unique_case_insensitive(ac, csrf):
    r = ac.post("/api/v1/clients", json={"name": "  Acme  ", "contact_details": " a@b.c "}, headers=csrf)
    assert r.status_code == 201
    assert r.json()["name"] == "Acme" and r.json()["is_active"] is True and r.json()["contact_details"] == "a@b.c"
    for name in ("acme", "Acme ", "ACME"):
        d = ac.post("/api/v1/clients", json={"name": name}, headers=csrf)
        assert d.status_code == 409 and d.json()["code"] == "client_name_in_use"
    assert ac.post("/api/v1/clients", json={"name": "   "}, headers=csrf).status_code == 422
    assert ac.post("/api/v1/clients", json={"name": "X", "is_active": False}, headers=csrf).status_code == 422


def test_client_update_rules(ac, csrf, make_client):
    a, b = make_client("Acme"), make_client("Beta")
    url = f"/api/v1/clients/{b.id}"
    r = ac.patch(url, json={"name": "acme"}, headers=csrf)
    assert r.status_code == 409 and r.json()["code"] == "client_name_in_use"
    assert ac.patch(url, json={"name": "Beta"}, headers=csrf).status_code == 200  # itself
    r = ac.patch(url, json={"name": "BETA", "contact_details": "x"}, headers=csrf)  # case-only rename
    assert r.status_code == 200 and r.json()["name"] == "BETA"
    assert ac.patch(f"/api/v1/clients/{a.id}", json={"name": None}, headers=csrf).status_code == 200
    assert ac.patch(f"/api/v1/clients/{a.id}", json={"name": "  "}, headers=csrf).status_code == 422


def test_client_deactivate_keeps_everything_and_reactivates(ac, csrf, admin, make_client, make_user, make_task, db):
    c = make_client("Acme")
    emp = make_user("e@example.com")
    task = make_task(client=c, assignee=emp, creator=admin)
    rec = bill(ac, csrf, c.id).json()
    url = f"/api/v1/clients/{c.id}"
    r = ac.patch(url, json={"is_active": False}, headers=csrf)
    assert r.status_code == 200 and r.json()["is_active"] is False
    assert ac.patch(url, json={"is_active": False}, headers=csrf).status_code == 200  # no-op
    db.expire_all()
    assert db.get(Task, task.id).client_id == c.id and db.get(MonthlyBilling, rec["id"]) is not None
    assert db.get(Client, c.id) is not None
    assert ac.patch(url, json={"is_active": True}, headers=csrf).json()["is_active"] is True


def test_list_clients_includes_inactive_and_filter(ac, make_client):
    make_client("b-off", active=False)
    make_client("A-on")
    names = [c["name"] for c in ac.get("/api/v1/clients").json()]
    assert names == ["A-on", "b-off"]
    assert [c["name"] for c in ac.get("/api/v1/clients?active_only=true").json()] == ["A-on"]
    assert set(ac.get("/api/v1/clients").json()[0]) == {"id", "name", "contact_details", "is_active", "created_at", "updated_at"}


def test_no_delete_routes():
    from app.main import app

    paths = app.openapi()["paths"]
    for p, ops in paths.items():
        if p.startswith(("/api/v1/clients", "/api/v1/billing")):
            assert "delete" not in ops


# ---- billing ---------------------------------------------------------------------------------

@pytest.mark.parametrize("received,pending,status", [
    ("0", "1000.00", "unpaid"), ("400", "600.00", "partially_paid"),
    ("1000", "0.00", "paid"), ("1200", "0.00", "paid"),
])
def test_ac042_examples_and_string_money(ac, csrf, make_client, received, pending, status):
    c = make_client()
    r = bill(ac, csrf, c.id, expected=1000, received=received)  # JSON numbers accepted too
    assert r.status_code == 201
    d = r.json()
    assert (d["pending_amount"], d["payment_status"]) == (pending, status)
    assert d["expected_amount"] == "1000.00"  # a string, not 1000.0
    assert d["received_amount"] == f"{Decimal(received):.2f}"
    assert '"expected_amount":"1000.00"' in r.text.replace(" ", "")


def test_default_received_is_zero_string(ac, csrf, make_client):
    d = bill(ac, csrf, make_client().id).json()
    assert d["received_amount"] == "0.00" and d["payment_status"] == "unpaid"


def test_ac041_month_must_be_first(ac, csrf, make_client):
    c = make_client()
    for m in ("2026-12-15", "2026-12-31", "2026-12-02"):
        r = bill(ac, csrf, c.id, month=m)
        assert r.status_code == 422 and r.json()["details"][0]["field"] == "billing_month"
    assert bill(ac, csrf, c.id, month="2026-12-01").status_code == 201
    assert ac.get("/api/v1/billing?month=2026-12-15").status_code == 422
    assert ac.get("/api/v1/billing").status_code == 422


def test_service_enforces_month_even_without_api(db, admin, make_client):
    c = make_client()
    with pytest.raises(AppError) as exc:
        billing_service.create(db, admin, c.id, date(2026, 12, 15), Decimal("10"))
    assert exc.value.status_code == 422


@pytest.mark.parametrize("expected", ["0", "0.00", "-5", "10.001", "abc", "1e400"])
def test_expected_validation(ac, csrf, make_client, expected):
    assert bill(ac, csrf, make_client().id, expected=expected).status_code == 422


@pytest.mark.parametrize("received", ["-1", "5.555"])
def test_received_validation(ac, csrf, make_client, received):
    assert bill(ac, csrf, make_client().id, received=received).status_code == 422


def test_ac040_duplicate_month_409_and_service_level(ac, csrf, db, admin, make_client):
    c = make_client()
    assert bill(ac, csrf, c.id).status_code == 201
    r = bill(ac, csrf, c.id)
    assert r.status_code == 409 and r.json()["code"] == "billing_duplicate"
    assert bill(ac, csrf, c.id, month="2026-07-01").status_code == 201
    with pytest.raises(AppError) as exc:
        billing_service.create(db, admin, c.id, date(2026, 6, 1), Decimal("5"))
    assert exc.value.status_code == 409


def test_create_unknown_client_and_inactive_client_allowed(ac, csrf, make_client):
    import uuid

    assert bill(ac, csrf, uuid.uuid4()).status_code == 422
    assert bill(ac, csrf, make_client("Off", active=False).id).status_code == 201


def test_update_past_month_and_immutability(ac, csrf, make_client, db):
    c = make_client()
    rec = bill(ac, csrf, c.id, month="2020-01-01").json()
    url = f"/api/v1/billing/{rec['id']}"
    r = ac.patch(url, json={"received_amount": "1000", "notes": " paid late "}, headers=csrf)
    assert r.status_code == 200
    assert r.json()["payment_status"] == "paid" and r.json()["notes"] == "paid late"
    assert ac.patch(url, json={"expected_amount": "2500.50"}, headers=csrf).json()["pending_amount"] == "1500.50"
    assert ac.patch(url, json={"notes": None}, headers=csrf).json()["notes"] is None
    for bad in ({"client_id": str(c.id)}, {"billing_month": "2020-02-01"}):
        assert ac.patch(url, json=bad, headers=csrf).status_code == 422
    for bad in ({"expected_amount": "0"}, {"expected_amount": None}, {"received_amount": "-1"}, {"received_amount": "1.234"}):
        assert ac.patch(url, json=bad, headers=csrf).status_code == 422
    import uuid
    assert ac.patch(f"/api/v1/billing/{uuid.uuid4()}", json={"notes": "x"}, headers=csrf).status_code == 404


def test_month_view(ac, csrf, make_client):
    zed, acme, beta = make_client("zed"), make_client("Acme"), make_client("beta")
    off_rec = make_client("Dormant-with", active=False)
    make_client("Dormant-without", active=False)
    bill(ac, csrf, acme.id, expected="500")
    bill(ac, csrf, off_rec.id, expected="200", received="200")
    bill(ac, csrf, beta.id, month="2026-07-01")  # other month must not leak
    rows = ac.get(f"/api/v1/billing?month={JUNE}").json()
    assert [r["client_name"] for r in rows] == ["Acme", "beta", "Dormant-with", "zed"]  # case-insensitive
    by = {r["client_name"]: r for r in rows}
    assert by["Acme"]["billing"]["pending_amount"] == "500.00"
    assert by["beta"]["billing"] is None and by["zed"]["billing"] is None
    assert by["Dormant-with"]["client_is_active"] is False
    assert by["Dormant-with"]["billing"]["payment_status"] == "paid"
    assert "Dormant-without" not in by


def test_month_view_with_no_records(ac, make_client):
    make_client("A")
    make_client("B")
    make_client("Off", active=False)
    rows = ac.get(f"/api/v1/billing?month={JUNE}").json()
    assert [r["client_name"] for r in rows] == ["A", "B"] and all(r["billing"] is None for r in rows)


def test_pure_functions():
    D = Decimal
    assert billing_service.compute_pending(D("1000"), D("1200")) == 0
    assert billing_service.compute_pending(D("1000"), D("400.50")) == D("599.50")
    assert billing_service.compute_status(D("1000"), D("0")) == "unpaid"
    assert billing_service.compute_status(D("1000"), D("999.99")) == "partially_paid"
    assert billing_service.compute_status(D("1000"), D("1000")) == "paid"


def test_ac043_service_level_employee_denied(db, make_user, make_client):
    from app.services import client_service

    emp, c = make_user("e@example.com"), make_client()
    for call in (
        lambda: client_service.list_clients(db, emp),
        lambda: client_service.create(db, emp, "X"),
        lambda: client_service.update(db, emp, c.id, {}),
        lambda: billing_service.list_month(db, emp, date(2026, 6, 1)),
        lambda: billing_service.create(db, emp, c.id, date(2026, 6, 1), Decimal("1")),
        lambda: billing_service.update(db, emp, c.id, {}),
        lambda: billing_service.get_by_id(db, emp, c.id),
    ):
        with pytest.raises(AppError) as exc:
            call()
        assert exc.value.status_code == 403
    assert db.scalar(select(MonthlyBilling.id)) is None
