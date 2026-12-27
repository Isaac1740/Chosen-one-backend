import uuid
from datetime import UTC, date, datetime, timedelta

import pytest

from app.core import time as business_time

real_business_today = business_time.business_today

TODAY = date(2026, 6, 15)


@pytest.fixture(autouse=True)
def fixed_today(monkeypatch):
    monkeypatch.setattr(business_time, "business_today", lambda now=None: TODAY)


@pytest.fixture()
def world(db, make_user, make_client):
    return {
        "admin": make_user("admin@example.com", role="admin", name="Admin"),
        "emp": make_user("emp@example.com", name="Emma"),
        "emp2": make_user("emp2@example.com", name="Evan"),
        "acme": make_client("Acme Studios"),
        "zed": make_client("Zed Films"),
    }


def ids(response):
    assert response.status_code == 200, response.text
    data = response.json()
    items = data["items"] if isinstance(data, dict) else data
    return [i["title"] for i in items]


@pytest.fixture()
def mk(world, make_task):
    def _mk(title, *, who="emp", due=TODAY, status="script_writing", client="acme", **kw):
        return make_task(client=world[client], assignee=world[who], creator=world["admin"],
                         title=title, due=due, status=status, **kw)
    return _mk


# ---- AC-030 / AC-031 -------------------------------------------------------------------------

def test_ac030_ac031_employee_default_view(world, mk, client_for):
    mk("today", status="shooting")
    mk("today-done", status="done")
    mk("overdue-open", due=TODAY - timedelta(days=3), status="editing")
    mk("overdue-done", due=TODAY - timedelta(days=1), status="done")
    mk("overdue-submitted", due=TODAY - timedelta(days=1), status="submitted")
    mk("future", due=TODAY + timedelta(days=1))
    mk("today-submitted", status="submitted")
    mk("deleted", deleted=True)
    mk("other-today", who="emp2")
    mk("other-overdue", who="emp2", due=TODAY - timedelta(days=2))
    c = client_for("emp@example.com")
    r = c.get("/api/v1/dashboard/my-tasks")
    got = ids(r)  # sorted by due date; same-day order is not fixed in one test transaction
    assert got[:2] == ["overdue-open", "overdue-done"] and got[-1] == "future"
    assert sorted(got[2:-1]) == ["today", "today-done"]
    flags = {i["title"]: i["overdue"] for i in r.json()}
    assert flags == {
        "overdue-open": True, "overdue-done": False, "today": False, "today-done": False,
        "future": False,
    }
    # a client-supplied employee_id is ignored (API-012)
    r = c.get(f"/api/v1/dashboard/my-tasks?employee_id={world['emp2'].id}")
    assert ids(r) == got


# ---- AC-032 ----------------------------------------------------------------------------------

def test_ac032_exact_date_for_both_roles(world, mk, client_for):
    mk("d15", due=date(2026, 6, 15))
    mk("d16", due=date(2026, 6, 16))
    mk("d14-overdue", due=date(2026, 6, 14))
    mk("d15-other", who="emp2", due=date(2026, 6, 15))
    emp = client_for("emp@example.com")
    assert ids(emp.get("/api/v1/dashboard/my-tasks?date=2026-06-15")) == ["d15"]
    assert ids(emp.get("/api/v1/dashboard/my-tasks?date=2026-06-16")) == ["d16"]  # no carry-over
    assert ids(emp.get("/api/v1/dashboard/my-tasks?date=2026-06-14")) == ["d14-overdue"]
    assert emp.get("/api/v1/dashboard/my-tasks?date=nope").status_code == 422
    admin = client_for("admin@example.com")
    assert sorted(ids(admin.get("/api/v1/dashboard/tasks?date=2026-06-15"))) == ["d15", "d15-other"]
    assert ids(admin.get("/api/v1/dashboard/tasks?date=2026-06-16")) == ["d16"]


# ---- AC-033 ----------------------------------------------------------------------------------

def test_ac033_submitted_only_on_submitted_page(world, mk, client_for):
    mk("sub-today", status="submitted")
    mk("sub-overdue", status="submitted", due=TODAY - timedelta(days=2))
    mk("open")
    emp, admin = client_for("emp@example.com"), client_for("admin@example.com")
    assert ids(emp.get("/api/v1/dashboard/my-tasks")) == ["open"]
    assert ids(emp.get("/api/v1/dashboard/my-tasks?date=2026-06-15")) == ["open"]
    assert ids(admin.get("/api/v1/dashboard/tasks")) == ["open"]
    assert ids(admin.get("/api/v1/dashboard/tasks?date=2026-06-15")) == ["open"]
    assert ids(admin.get("/api/v1/dashboard/tasks?deleted=false")) == ["open"]
    for c in (emp, admin):
        assert sorted(ids(c.get("/api/v1/submitted-tasks"))) == ["sub-overdue", "sub-today"]
    # `submitted` is not an option in the status filter (FR-225)
    assert admin.get("/api/v1/dashboard/tasks?status=submitted").status_code == 422
    assert admin.get("/api/v1/dashboard/tasks?status=bogus").status_code == 422


def test_submitted_page_scope_sort_and_paging(world, mk, client_for, db):
    now = datetime.now(UTC)
    for n in range(5):
        t = mk(f"s{n}", status="submitted")
        t.submitted_at = now - timedelta(hours=n)
    mk("other", who="emp2", status="submitted").submitted_at = now + timedelta(hours=1)
    mk("zed-sub", client="zed", status="submitted").submitted_at = now - timedelta(days=1)
    mk("deleted-sub", status="submitted", deleted=True)
    db.commit()
    emp, admin = client_for("emp@example.com"), client_for("admin@example.com")
    r = emp.get("/api/v1/submitted-tasks")
    assert ids(r) == ["s0", "s1", "s2", "s3", "s4", "zed-sub"]  # newest first, own only
    assert r.json()["total"] == 6 and r.json()["page_size"] == 20
    # employee_id is ignored for an employee
    assert "other" not in ids(emp.get(f"/api/v1/submitted-tasks?employee_id={world['emp2'].id}"))
    r = admin.get("/api/v1/submitted-tasks?page=2&page_size=3")
    assert ids(r) == ["s2", "s3", "s4"] and r.json()["total"] == 7
    assert ids(admin.get(f"/api/v1/submitted-tasks?employee_id={world['emp2'].id}")) == ["other"]
    assert ids(admin.get(f"/api/v1/submitted-tasks?client_id={world['zed'].id}")) == ["zed-sub"]
    assert admin.get("/api/v1/submitted-tasks?page_size=101").status_code == 422
    assert admin.get("/api/v1/submitted-tasks?page=0").status_code == 422


# ---- admin dashboard -------------------------------------------------------------------------

def test_admin_default_order_and_filters(world, mk, client_for):
    mk("b-later", due=date(2026, 6, 20), status="done")
    mk("a-first", due=date(2026, 6, 10), status="shooting")
    mk("c-emp2", who="emp2", due=date(2026, 6, 20), client="zed", notes="Needs 50% grading_pass")
    mk("gone", deleted=True, due=date(2026, 6, 1))
    admin = client_for("admin@example.com")
    assert ids(admin.get("/api/v1/dashboard/tasks"))[0] == "a-first"
    assert set(ids(admin.get("/api/v1/dashboard/tasks"))) == {"a-first", "b-later", "c-emp2"}  # done shown
    assert ids(admin.get("/api/v1/dashboard/tasks?status=done")) == ["b-later"]
    assert ids(admin.get(f"/api/v1/dashboard/tasks?employee_id={world['emp2'].id}")) == ["c-emp2"]
    assert ids(admin.get(f"/api/v1/dashboard/tasks?client_id={world['zed'].id}")) == ["c-emp2"]
    for term, expected in [("ZED", ["c-emp2"]), ("evan", ["c-emp2"]), ("a-fir", ["a-first"]),
                           ("50%", ["c-emp2"]), ("grading_", ["c-emp2"]), ("%", ["c-emp2"]),
                           ("nothing-like-this", [])]:
        assert ids(admin.get("/api/v1/dashboard/tasks", params={"search": term})) == expected, term


def test_deleted_view_ignores_status_filter(world, mk, client_for):
    mk("gone-shoot", status="shooting", deleted=True)
    mk("gone-sub", status="submitted", deleted=True)
    mk("live")
    admin = client_for("admin@example.com")
    assert sorted(ids(admin.get("/api/v1/dashboard/tasks?deleted=true&status=done"))) == ["gone-shoot", "gone-sub"]


def test_dashboard_role_gates(world, client_for):
    emp, admin = client_for("emp@example.com"), client_for("admin@example.com")
    assert emp.get("/api/v1/dashboard/tasks").status_code == 403
    assert admin.get("/api/v1/dashboard/my-tasks").status_code == 403


# ---- timezone boundary (NFR-091) -------------------------------------------------------------


def test_timezone_edge_uses_business_date_not_utc(monkeypatch, world, mk, client_for):
    monkeypatch.undo()  # use the real business_today

    class FrozenDatetime(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2026, 6, 14, 23, 30, tzinfo=UTC).astimezone(tz)

    monkeypatch.setattr(business_time, "datetime", FrozenDatetime)
    # 23:30 UTC on 14 June is 05:00 IST on 15 June
    assert datetime(2026, 6, 14, 23, 30, tzinfo=UTC).date() == date(2026, 6, 14)
    assert business_time.business_today() == date(2026, 6, 15)
    mk("due-ist-today", due=date(2026, 6, 15), status="done")
    mk("due-utc-today-now-overdue", due=date(2026, 6, 14), status="shooting")
    mk("due-utc-today-done", due=date(2026, 6, 14), status="done")
    r = client_for("emp@example.com").get("/api/v1/dashboard/my-tasks")
    assert ids(r)[-1] == "due-ist-today"  # the two older ones sort first
    assert {i["title"]: i["overdue"] for i in r.json()}["due-utc-today-now-overdue"] is True


def test_business_today_edges():
    t = lambda h, m: datetime(2026, 6, 14, h, m, tzinfo=UTC)  # noqa: E731
    assert real_business_today(t(18, 29)) == date(2026, 6, 14)
    assert real_business_today(t(18, 30)) == date(2026, 6, 15)  # IST midnight
