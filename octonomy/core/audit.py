from __future__ import annotations

import uuid
from dataclasses import dataclass

from rest_framework.exceptions import ValidationError

# The width of actor_id on audit and outbox rows.
ACTOR_ID_MAX_LENGTH = 255


@dataclass(frozen=True)
class AuditContext:
    actor_id: str | None
    request_id: str | None
    operation_id: uuid.UUID
    # The authenticated service client, never a caller-supplied value. actor_id is only a
    # claim: any token holder can send X-Actor-ID, including one that looks like the admin
    # console's "admin:<username>". None for console writes, which have no service client.
    service_client_id: uuid.UUID | None = None


def resolve_actor_id(request, fallback: str | None = None) -> str | None:
    actor_id = request.headers.get("X-Actor-ID")
    # Refused rather than cut, unlike X-Request-ID: a shortened actor could name someone else.
    if actor_id and len(actor_id) > ACTOR_ID_MAX_LENGTH:
        raise ValidationError(
            {"X-Actor-ID": [f"Ensure this header has at most {ACTOR_ID_MAX_LENGTH} characters."]}
        )
    service_client = getattr(request, "service_client", None)
    service_actor = getattr(service_client, "name", None)
    return actor_id or service_actor or fallback or None


def build_audit_context(request, fallback_actor_id: str | None = None) -> AuditContext:
    return AuditContext(
        actor_id=resolve_actor_id(request, fallback_actor_id),
        request_id=getattr(request, "request_id", None),
        operation_id=uuid.uuid4(),
        service_client_id=getattr(getattr(request, "service_client", None), "id", None),
    )
