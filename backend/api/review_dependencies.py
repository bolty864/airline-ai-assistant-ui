"""FastAPI wiring for Agent 6, including who is acting.

IDENTITY IS A PLACEHOLDER: the actor is read from X-Actor / X-Actor-Role headers, which any client can forge.
Before production, replace get_actor with validation of your Azure AD / Entra ID token and map its claims or
groups to a Role. The rest of Agent 6 only depends on the Actor object.
"""
from __future__ import annotations

from fastapi import Depends, Header
from sqlalchemy.ext.asyncio import AsyncSession

from agents.compliance_review_agent import ComplianceReviewAgent
from agents.review_factory import build_review_agent
from database import get_session
from services.review_exceptions import AuthenticationRequiredError, ReviewValidationError
from services.review_workflow import Actor, Role
from settings import Settings, get_settings

_DEV_ENVIRONMENTS = {"dev", "local", "test"}


def get_actor(
    x_actor: str | None = Header(None, alias="X-Actor", description="User id of the caller"),
    x_actor_role: str | None = Header(None, alias="X-Actor-Role", description=", ".join(r.value for r in Role)),
    settings: Settings = Depends(get_settings),
) -> Actor:
    if not x_actor:
        if settings.environment.lower() in _DEV_ENVIRONMENTS:
            return Actor(settings.review_default_actor, Role.COMPLIANCE_OFFICER)
        raise AuthenticationRequiredError("X-Actor header is required")
    if not x_actor_role:
        if settings.environment.lower() in _DEV_ENVIRONMENTS:
            return Actor(x_actor.strip(), Role.COMPLIANCE_OFFICER)
        raise AuthenticationRequiredError("X-Actor-Role header is required")
    try:
        role = Role(x_actor_role.strip().upper())
    except ValueError as exc:
        raise ReviewValidationError(f"Unknown role {x_actor_role!r}. Use one of: {', '.join(r.value for r in Role)}") from exc
    return Actor(x_actor.strip()[:100], role)


def get_review_agent(session: AsyncSession = Depends(get_session),
                     settings: Settings = Depends(get_settings)) -> ComplianceReviewAgent:
    return build_review_agent(session, settings)
