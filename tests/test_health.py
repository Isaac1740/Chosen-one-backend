from sqlalchemy.exc import OperationalError

from app.db.session import get_db
from app.main import app


def test_health_reports_database_ok(client):
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "healthy", "database": "ok"}


def test_health_is_not_200_when_database_check_fails(client):
    class BrokenSession:
        def execute(self, *args, **kwargs):
            raise OperationalError("SELECT 1", {}, Exception("connection refused"))

    def broken_get_db():
        yield BrokenSession()

    app.dependency_overrides[get_db] = broken_get_db
    response = client.get("/health")
    assert response.status_code == 503
    assert response.json()["database"] == "unavailable"
