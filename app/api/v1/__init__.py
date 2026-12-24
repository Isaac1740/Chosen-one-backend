from fastapi import APIRouter

from app.api.v1 import auth, billing, clients, dashboard, tasks, users

# Domain routers are mounted here (D-01).
api_router = APIRouter(prefix="/api/v1")
api_router.include_router(auth.router)
api_router.include_router(users.router)
api_router.include_router(tasks.router)
api_router.include_router(dashboard.router)
api_router.include_router(clients.router)
api_router.include_router(billing.router)
