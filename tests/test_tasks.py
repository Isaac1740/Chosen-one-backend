import uuid
from datetime import date

import pytest
from sqlalchemy import select

from app.core.errors import AppError
from app.models.task import Task
from app.models.task_history import TaskHistory
from app.services import task_service


@pytest.fixture()
def world(db, make_user, make_client):
    return {
        "admin": make_user("admin@example.com", role="admin", name="Admin"),
        "emp": make_user("emp@example.com", name="Emma"),
        "emp2": make_user("emp2@example.com", name="Evan"),
        "client": make_client("Acme"),
    }


def body(w, **over):
    data = {"title": "Reel", "client_id": str(w["client"].id), "assigned_to": str(w["emp"].id),
            "due_date": "2026-06-15"}
    data.update(over)
    return data


def history(db, task_id):
    db.expire_all()
    return list(db.scalars(select(TaskHistory).where(TaskHistory.task_id == task_id)
                           .order_by(TaskHistory.changed_at)))


def events(db, task_id):
    return [h.event_type for h in history(db, task_id)]


@pytest.fixture()
def admin_c(world, client_for):
    return client_for("admin@example.com")


@pytest.fixture()
def emp_c(world, client_for):
    return client_for("emp@example.com")


# ---- AC-022 ----------------------------------------------------------------------------------

def test_ac022_employee_cannot_create_edit_delete(world, emp_c, csrf, make_task):
    t = make_task(client=world["client"], assignee=world["emp"], creator=world["admin"])
    assert emp_c.post("/api/v1/tasks", json=body(world), headers=csrf).status_code == 403
    assert emp_c.patch(f"/api/v1/tasks/{t.id}", json={"title": "x"}, headers=csrf).status_code == 403
    assert emp_c.delete(f"/api/v1/tasks/{t.id}", headers=csrf).status_code == 403
    assert emp_c.post(f"/api/v1/tasks/{t.id}/restore", headers=csrf).status_code == 403


# ---- create / validation ---------------------------------------------------------------------

def test_create_defaults_and_history(world, admin_c, csrf, db):
    r = admin_c.post("/api/v1/tasks", json=body(world, title="  Reel  "), headers=csrf)
    assert r.status_code == 201
    data = r.json()
    assert data["status"] == "script_writing" and data["title"] == "Reel"
    assert data["client_name"] == "Acme" and data["assignee_name"] == "Emma"
    assert data["completed_at"] is None and data["submitted_at"] is None
    assert events(db, uuid.UUID(data["id"])) == ["created"]


@pytest.mark.parametrize("status,completed,submitted", [("done", True, False), ("submitted", True, True)])
def test_create_with_status_sets_timestamps(world, admin_c, csrf, status, completed, submitted):
    d = admin_c.post("/api/v1/tasks", json=body(world, status=status), headers=csrf).json()
    assert (d["completed_at"] is not None) is completed and (d["submitted_at"] is not None) is submitted


@pytest.mark.parametrize("missing", ["title", "client_id", "assigned_to", "due_date"])
def test_required_fields(world, admin_c, csrf, missing):
    data = body(world)
    del data[missing]
    r = admin_c.post("/api/v1/tasks", json=data, headers=csrf)
    assert r.status_code == 422 and r.json()["code"] == "validation_error"


def test_d15_title_and_notes_limits_and_bad_values(world, admin_c, csrf):
    post = lambda **o: admin_c.post("/api/v1/tasks", json=body(world, **o), headers=csrf).status_code  # noqa: E731
    assert post(title="   ") == 422
    assert post(title="x" * 201) == 422
    assert post(title="x" * 200) == 201
    assert post(notes="n" * 5001) == 422
    assert post(notes="n" * 5000) == 201
    assert post(status="bogus") == 422
    assert post(due_date="15/06/2026") == 422


def test_ac074_assignee_must_be_active_employee(world, admin_c, csrf, make_user):
    off = make_user("off@example.com", active=False)
    pending = make_user("pend@example.com", password=None)
    for target in (world["admin"].id, off.id, pending.id, uuid.uuid4()):
        r = admin_c.post("/api/v1/tasks", json=body(world, assigned_to=str(target)), headers=csrf)
        assert r.status_code == 422 and r.json()["details"][0]["field"] == "assigned_to"


def test_ac075_assignee_rule_on_update(world, admin_c, csrf, make_task, make_user):
    t = make_task(client=world["client"], assignee=world["emp"], creator=world["admin"])
    off = make_user("off@example.com", active=False)
    for target in (world["admin"].id, off.id):
        r = admin_c.patch(f"/api/v1/tasks/{t.id}", json={"assigned_to": str(target)}, headers=csrf)
        assert r.status_code == 422


def test_ac076_client_must_exist_and_be_active(world, admin_c, csrf, make_client, make_task):
    inactive = make_client("Dormant", active=False)
    for cid in (inactive.id, uuid.uuid4()):
        r = admin_c.post("/api/v1/tasks", json=body(world, client_id=str(cid)), headers=csrf)
        assert r.status_code == 422 and r.json()["details"][0]["field"] == "client_id"
    # an existing task whose client later became inactive can still be edited otherwise
    t = make_task(client=inactive, assignee=world["emp"], creator=world["admin"])
    assert admin_c.patch(f"/api/v1/tasks/{t.id}", json={"title": "Still ok"}, headers=csrf).status_code == 200


# ---- update ----------------------------------------------------------------------------------

def test_update_history_rules(world, admin_c, csrf, make_task, db):
    t = make_task(client=world["client"], assignee=world["emp"], creator=world["admin"])
    url = f"/api/v1/tasks/{t.id}"
    assert admin_c.patch(url, json={"title": "New", "notes": "hi"}, headers=csrf).status_code == 200
    assert events(db, t.id) == ["edited"]
    assert admin_c.patch(url, json={"title": "New"}, headers=csrf).status_code == 200  # no-op
    assert admin_c.patch(url, json={}, headers=csrf).status_code == 200  # no-op
    assert events(db, t.id) == ["edited"]
    r = admin_c.patch(url, json={"assigned_to": str(world["emp2"].id)}, headers=csrf)
    assert r.status_code == 200 and r.json()["assignee_name"] == "Evan"
    assert events(db, t.id) == ["edited", "reassigned"]
    assert "Emma -> Evan" in history(db, t.id)[-1].notes
    admin_c.patch(url, json={"assigned_to": str(world["emp"].id), "due_date": "2026-06-20"}, headers=csrf)
    assert events(db, t.id)[-1] == "edited"
    assert len(events(db, t.id)) == 3


def test_update_rejects_status_null_and_deleted(world, admin_c, csrf, make_task):
    t = make_task(client=world["client"], assignee=world["emp"], creator=world["admin"])
    url = f"/api/v1/tasks/{t.id}"
    assert admin_c.patch(url, json={"status": "done"}, headers=csrf).status_code == 422
    assert admin_c.patch(url, json={"title": None}, headers=csrf).status_code == 422
    assert admin_c.patch(url, json={"notes": None}, headers=csrf).status_code == 200
    dead = make_task(client=world["client"], assignee=world["emp"], creator=world["admin"], deleted=True)
    r = admin_c.patch(f"/api/v1/tasks/{dead.id}", json={"title": "x"}, headers=csrf)
    assert r.status_code == 409 and r.json()["code"] == "task_deleted"
    r = admin_c.post(f"/api/v1/tasks/{dead.id}/status", json={"status": "done"}, headers=csrf)
    assert r.status_code == 409


# ---- AC-037 / status -------------------------------------------------------------------------

def test_ac037_employee_forward_only(world, emp_c, csrf, make_task, db):
    t = make_task(client=world["client"], assignee=world["emp"], creator=world["admin"])
    url = f"/api/v1/tasks/{t.id}/status"
    post = lambda s: emp_c.post(url, json={"status": s}, headers=csrf)  # noqa: E731
    assert post("editing").status_code == 403  # skip
    assert post("editing").json()["code"] == "transition_not_allowed"
    assert post("submitted").status_code == 403
    assert post("shooting").status_code == 200
    assert post("script_writing").status_code == 403  # back
    assert post("shooting").status_code == 200  # same status: no-op
    assert post("editing").status_code == 200
    r = post("done")
    assert r.status_code == 200 and r.json()["completed_at"] is not None
    assert post("submitted").status_code == 403
    assert post("shooting").status_code == 403  # undo goes back one stage only
    r = post("editing")  # undo a mistaken done
    assert r.status_code == 200 and r.json()["completed_at"] is None
    assert post("shooting").status_code == 403
    assert events(db, t.id) == ["status_changed"] * 4
    assert post("bogus").status_code == 422


def test_employee_status_on_others_or_deleted_task_is_404(world, emp_c, csrf, make_task):
    other = make_task(client=world["client"], assignee=world["emp2"], creator=world["admin"])
    dead = make_task(client=world["client"], assignee=world["emp"], creator=world["admin"], deleted=True)
    for t in (other, dead):
        assert emp_c.post(f"/api/v1/tasks/{t.id}/status", json={"status": "shooting"}, headers=csrf).status_code == 404
    assert emp_c.post(f"/api/v1/tasks/{uuid.uuid4()}/status", json={"status": "shooting"}, headers=csrf).status_code == 404


def test_status_endpoint_is_status_only(world, emp_c, csrf, make_task):
    t = make_task(client=world["client"], assignee=world["emp"], creator=world["admin"])
    r = emp_c.post(f"/api/v1/tasks/{t.id}/status", json={"status": "shooting", "title": "hack"}, headers=csrf)
    assert r.status_code == 422


def test_admin_any_status_submit_reopen_and_timestamps(world, admin_c, csrf, make_task, db):
    t = make_task(client=world["client"], assignee=world["emp"], creator=world["admin"], status="editing")
    url = f"/api/v1/tasks/{t.id}/status"
    post = lambda s: admin_c.post(url, json={"status": s}, headers=csrf).json()  # noqa: E731
    d = post("submitted")  # direct submit from editing (FR-313)
    assert d["submitted_at"] and d["completed_at"]
    completed = d["completed_at"]
    d = post("done")  # reopen to done: submitted_at cleared, completed_at kept (OQ-40)
    assert d["submitted_at"] is None and d["completed_at"] == completed and d["status"] == "done"
    d = post("shooting")  # back to unfinished clears completed_at
    assert d["completed_at"] is None and d["status"] == "shooting"
    d = post("submitted")
    d = post("script_writing")  # reopen from submitted
    assert d["submitted_at"] is None and d["completed_at"] is None
    assert events(db, t.id) == ["submitted", "status_changed", "status_changed", "submitted", "status_changed"]
    last = history(db, t.id)[-1]
    assert (last.old_status, last.new_status) == ("submitted", "script_writing")
    for row in db.scalars(select(Task)):  # DB-030 consistency
        assert (row.status == "submitted") == (row.submitted_at is not None)


def test_d11_same_status_admin_noop(world, admin_c, csrf, make_task, db):
    t = make_task(client=world["client"], assignee=world["emp"], creator=world["admin"])
    r = admin_c.post(f"/api/v1/tasks/{t.id}/status", json={"status": "script_writing"}, headers=csrf)
    assert r.status_code == 200
    assert events(db, t.id) == []


# ---- AC-034 / soft delete --------------------------------------------------------------------

def test_ac034_soft_delete_and_restore(world, admin_c, emp_c, csrf, make_task, db):
    t = make_task(client=world["client"], assignee=world["emp"], creator=world["admin"],
                  due=date(2026, 6, 15))
    assert admin_c.delete(f"/api/v1/tasks/{t.id}", headers=csrf).status_code == 204
    assert admin_c.delete(f"/api/v1/tasks/{t.id}", headers=csrf).status_code == 204  # idempotent
    assert events(db, t.id) == ["deleted"]
    assert db.get(Task, t.id).deleted_at is not None  # row retained
    assert t.id not in [uuid.UUID(x["id"]) for x in admin_c.get("/api/v1/dashboard/tasks").json()]
    assert t.id in [uuid.UUID(x["id"]) for x in admin_c.get("/api/v1/dashboard/tasks?deleted=true").json()]
    assert emp_c.get(f"/api/v1/tasks/{t.id}").status_code == 404
    assert admin_c.get(f"/api/v1/tasks/{t.id}").status_code == 200
    r = admin_c.post(f"/api/v1/tasks/{t.id}/restore", headers=csrf)
    assert r.status_code == 200 and r.json()["deleted_at"] is None
    assert admin_c.post(f"/api/v1/tasks/{t.id}/restore", headers=csrf).status_code == 200  # no-op
    assert events(db, t.id) == ["deleted", "restored"]
    assert emp_c.get(f"/api/v1/tasks/{t.id}").status_code == 200


def test_unknown_task_404(admin_c, csrf):
    ghost = uuid.uuid4()
    assert admin_c.delete(f"/api/v1/tasks/{ghost}", headers=csrf).status_code == 404
    assert admin_c.post(f"/api/v1/tasks/{ghost}/restore", headers=csrf).status_code == 404
    assert admin_c.get(f"/api/v1/tasks/{ghost}").status_code == 404
    assert admin_c.get(f"/api/v1/tasks/{ghost}/history").status_code == 404


# ---- AC-035 history --------------------------------------------------------------------------

def test_ac035_one_history_row_per_write_in_order(world, admin_c, csrf, db):
    tid = uuid.UUID(admin_c.post("/api/v1/tasks", json=body(world), headers=csrf).json()["id"])
    base = f"/api/v1/tasks/{tid}"
    admin_c.patch(base, json={"title": "B"}, headers=csrf)
    admin_c.post(f"{base}/status", json={"status": "shooting"}, headers=csrf)
    admin_c.post(f"{base}/status", json={"status": "submitted"}, headers=csrf)
    admin_c.delete(base, headers=csrf)
    admin_c.post(f"{base}/restore", headers=csrf)
    assert events(db, tid) == ["created", "edited", "status_changed", "submitted", "deleted", "restored"]
    r = admin_c.get(f"{base}/history")
    assert r.status_code == 200 and r.json()["total"] == 6
    assert [i["event_type"] for i in r.json()["items"]][0] == "restored"  # newest first
    assert r.json()["items"][0]["changed_by_name"] == "Admin"


def test_history_is_rolled_back_with_a_failed_write(world, db, monkeypatch):
    """The history row shares the write's transaction (FR-262, DB-071)."""
    from app.services import history_service

    def boom(*a, **k):
        raise RuntimeError("history failed")

    monkeypatch.setattr(history_service, "record", boom)
    with pytest.raises(RuntimeError):
        task_service.create(db, world["admin"], "T", world["client"].id, world["emp"].id, date(2026, 6, 15))
    db.rollback()
    assert db.scalar(select(Task.id).where(Task.title == "T")) is None


def test_history_service_is_append_only():
    from app.services import history_service

    public = {n for n in dir(history_service) if not n.startswith("_") and callable(getattr(history_service, n))}
    assert not {n for n in public if n.startswith(("update", "delete", "remove"))}


# ---- AC-072 ----------------------------------------------------------------------------------

def test_ac072_delete_and_restore_admin_only_at_service(world, db, make_task):
    t = make_task(client=world["client"], assignee=world["emp"], creator=world["admin"])
    for fn in (task_service.soft_delete, task_service.restore):
        with pytest.raises(AppError) as exc:
            fn(db, world["emp"], t.id)
        assert exc.value.status_code == 403
    with pytest.raises(AppError):
        task_service.create(db, world["emp"], "x", world["client"].id, world["emp"].id, date(2026, 6, 15))
    with pytest.raises(AppError):
        task_service.update(db, world["emp"], t.id, {"title": "x"})


# ---- reads -----------------------------------------------------------------------------------

def test_get_task_scoping(world, emp_c, admin_c, make_task):
    mine = make_task(client=world["client"], assignee=world["emp"], creator=world["admin"])
    theirs = make_task(client=world["client"], assignee=world["emp2"], creator=world["admin"])
    assert emp_c.get(f"/api/v1/tasks/{mine.id}").status_code == 200
    assert emp_c.get(f"/api/v1/tasks/{theirs.id}").status_code == 404
    assert admin_c.get(f"/api/v1/tasks/{theirs.id}").status_code == 200
    assert emp_c.get(f"/api/v1/tasks/{mine.id}/history").status_code == 403
