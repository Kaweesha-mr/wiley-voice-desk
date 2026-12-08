from __future__ import annotations

import json
import logging
import random
from typing import Any, Awaitable, Callable

from app.tools.create_ticket import create_ticket
from app.tools.kb_search_tool import run_kb_search

logger = logging.getLogger(__name__)

FILLERS = [
    "mmm",
    "umm",
    "okay…",
    "let me see…",
]


def filler_for_tool(tool_name: str) -> str:
    """Short thinking cues for UI status only — Nova should speak these itself."""
    if tool_name == "kb_search":
        return random.choice(
            ["mmm", "umm", "okay, let me check…", "one moment, looking that up…"]
        )
    if tool_name == "create_ticket":
        return random.choice(
            ["okay, one moment…", "umm, I'll get that ticket started…"]
        )
    return random.choice(FILLERS)


TOOL_SPECS: list[dict[str, Any]] = [
    {
        "toolSpec": {
            "name": "kb_search",
            "description": (
                "Search approved Wiley service-desk guidance (end-user IT support such as "
                "browsers, Windows, Outlook, printers and mail merge, plus JSM Operations). "
                "Use before answering troubleshooting or how-to questions. "
                "Results are private notes — do not read article ids aloud."
            ),
            "inputSchema": {
                "json": json.dumps(
                    {
                        "type": "object",
                        "properties": {
                            "query": {
                                "type": "string",
                                "description": "Natural-language search query from the caller issue",
                            }
                        },
                        "required": ["query"],
                    }
                )
            },
        }
    },
    {
        "toolSpec": {
            "name": "create_ticket",
            "description": (
                "Create an IT support ticket stub when escalation is needed. "
                "Returns a ticket id. Do not include passwords or MFA codes."
            ),
            "inputSchema": {
                "json": json.dumps(
                    {
                        "type": "object",
                        "properties": {
                            "summary": {
                                "type": "string",
                                "description": "Short issue summary",
                            },
                            "category": {"type": "string"},
                            "employee_id": {
                                "type": "string",
                                "description": "Directory identifier if known",
                            },
                            "device_name": {"type": "string"},
                            "error_message": {"type": "string"},
                            "steps_attempted": {"type": "string"},
                            "impact": {"type": "string"},
                            "urgency": {
                                "type": "string",
                                "enum": ["low", "medium", "high", "critical"],
                            },
                        },
                        "required": ["summary"],
                    }
                )
            },
        }
    },
]

ToolHandler = Callable[[dict[str, Any]], Awaitable[dict[str, Any]]]


async def execute_tool(name: str, arguments: dict[str, Any] | str | None) -> dict[str, Any]:
    if isinstance(arguments, str):
        try:
            arguments = json.loads(arguments) if arguments else {}
        except json.JSONDecodeError:
            arguments = {"raw": arguments}
    arguments = arguments or {}

    try:
        if name == "kb_search":
            return await run_kb_search(arguments)
        if name == "create_ticket":
            return await create_ticket(arguments)
        return {"error": f"Unknown tool: {name}"}
    except Exception as exc:
        logger.exception("Tool %s failed", name)
        return {"error": str(exc)}
