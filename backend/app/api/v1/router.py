from fastapi import APIRouter

from app.api.v1 import (
    assistant,
    auth,
    calendar,
    health,
    inbox,
    intelligence,
    mail,
    notifications,
)

api_router = APIRouter(prefix="/api/v1")
api_router.include_router(health.router)
api_router.include_router(auth.router)
api_router.include_router(mail.router)
api_router.include_router(intelligence.router)
api_router.include_router(calendar.router)
api_router.include_router(inbox.router)
api_router.include_router(assistant.router)
api_router.include_router(notifications.router)
