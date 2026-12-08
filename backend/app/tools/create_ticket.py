from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import text

from app.db import get_session_factory


async def create_ticket(arguments: dict[str, Any]) -> dict[str, Any]:
    """Stub ticket creation — writes to Postgres and returns a fake ticket id."""
    summary = str(arguments.get("summary") or "").strip()
    if not summary:
        return {"error": "summary is required"}

    ticket_id = f"WSD-{uuid.uuid4().hex[:8].upper()}"
    now = datetime.now(timezone.utc)

    factory = get_session_factory()
    async with factory() as session:
        await session.execute(
            text(
                """
                INSERT INTO tickets (
                    id, summary, category, employee_id, device_name,
                    error_message, steps_attempted, impact, urgency, status, created_at
                ) VALUES (
                    :id, :summary, :category, :employee_id, :device_name,
                    :error_message, :steps_attempted, :impact, :urgency, :status, :created_at
                )
                """
            ),
            {
                "id": ticket_id,
                "summary": summary,
                "category": arguments.get("category"),
                "employee_id": arguments.get("employee_id"),
                "device_name": arguments.get("device_name"),
                "error_message": arguments.get("error_message"),
                "steps_attempted": arguments.get("steps_attempted"),
                "impact": arguments.get("impact"),
                "urgency": arguments.get("urgency") or "medium",
                "status": "open",
                "created_at": now,
            },
        )
        await session.commit()

    return {
        "ticket_id": ticket_id,
        "status": "open",
        "summary": summary,
        "message": f"Ticket {ticket_id} created. A specialist will follow up.",
    }
