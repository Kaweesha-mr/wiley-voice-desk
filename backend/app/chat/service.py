from __future__ import annotations

import json
import logging
from typing import Any

import boto3
from botocore.config import Config as BotoConfig

from app.config import Settings, get_settings
from app.prompts.system import build_system_prompt, time_of_day_greeting
from app.tools.registry import execute_tool

logger = logging.getLogger(__name__)

# Bedrock Converse tool specs (JSON Schema objects, not stringified)
CHAT_TOOL_CONFIG: dict[str, Any] = {
    "tools": [
        {
            "toolSpec": {
                "name": "kb_search",
                "description": (
                    "Search approved Wiley service-desk guidance (end-user IT support such as "
                    "browsers, Windows, Outlook, printers and mail merge, plus JSM Operations). "
                    "Use before answering troubleshooting or how-to questions. "
                    "Results are private notes — never cite article ids to the user."
                ),
                "inputSchema": {
                    "json": {
                        "type": "object",
                        "properties": {
                            "query": {
                                "type": "string",
                                "description": "Natural-language search query",
                            }
                        },
                        "required": ["query"],
                    }
                },
            }
        },
        {
            "toolSpec": {
                "name": "create_ticket",
                "description": (
                    "Create an IT support ticket stub when escalation is needed. "
                    "Returns a ticket id. Never include passwords or MFA codes."
                ),
                "inputSchema": {
                    "json": {
                        "type": "object",
                        "properties": {
                            "summary": {"type": "string"},
                            "category": {"type": "string"},
                            "employee_id": {"type": "string"},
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
                },
            }
        },
    ]
}


def _bedrock_runtime(settings: Settings):
    kwargs: dict[str, Any] = {
        "region_name": settings.aws_region,
        "config": BotoConfig(read_timeout=60, connect_timeout=10, retries={"max_attempts": 2}),
    }
    if settings.aws_access_key_id and settings.aws_secret_access_key:
        kwargs["aws_access_key_id"] = settings.aws_access_key_id
        kwargs["aws_secret_access_key"] = settings.aws_secret_access_key
        if settings.aws_session_token:
            kwargs["aws_session_token"] = settings.aws_session_token
    return boto3.client("bedrock-runtime", **kwargs)


def _extract_text(message: dict[str, Any]) -> str:
    parts: list[str] = []
    for block in message.get("content") or []:
        if isinstance(block, dict) and "text" in block:
            parts.append(str(block["text"]))
    return "\n".join(parts).strip()


async def chat_turn(
    message: str,
    *,
    history: list[dict[str, str]] | None = None,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """One chat turn with tool loop (kb_search / create_ticket) via Bedrock Converse."""
    settings = settings or get_settings()
    if not settings.has_aws_credentials():
        raise RuntimeError("AWS credentials required for chat. Set AWS_* in .env.")

    user_text = (message or "").strip()
    if not user_text:
        raise ValueError("message is required")

    system = [
        {
            "text": build_system_prompt()
            + "\n\nYou are in text chat mode (not voice). Always call kb_search for "
            "support/troubleshooting questions before answering. Explain in plain "
            "language — never cite article ids, slugs, or filenames. Walk through "
            "approved steps first; only call create_ticket if steps fail, guidance "
            "says to escalate, or the employee asks for a ticket. Ask for name / "
            "employee id and when the issue started when relevant. Never invent "
            "content. Do not output chain-of-thought, XML tags, or <thinking> "
            "blocks — reply with plain helpful text only."
        }
    ]

    messages: list[dict[str, Any]] = []
    for turn in history or []:
        role = turn.get("role")
        content = (turn.get("content") or "").strip()
        if role in ("user", "assistant") and content:
            messages.append({"role": role, "content": [{"text": content}]})

    messages.append({"role": "user", "content": [{"text": user_text}]})

    client = _bedrock_runtime(settings)
    model_id = settings.chat_model_id
    tool_trace: list[dict[str, Any]] = []
    max_rounds = 4

    for _ in range(max_rounds):
        response = client.converse(
            modelId=model_id,
            messages=messages,
            system=system,
            toolConfig=CHAT_TOOL_CONFIG,
            inferenceConfig={"maxTokens": 1024, "temperature": 0.3, "topP": 0.9},
        )
        output_msg = response["output"]["message"]
        stop = response.get("stopReason")
        messages.append(output_msg)

        if stop != "tool_use":
            answer = _extract_text(output_msg) or "(No text response)"
            return {
                "reply": answer,
                "greeting": time_of_day_greeting(),
                "model_id": model_id,
                "tools_used": tool_trace,
                "stop_reason": stop,
            }

        tool_results: list[dict[str, Any]] = []
        for block in output_msg.get("content") or []:
            tool_use = block.get("toolUse") if isinstance(block, dict) else None
            if not tool_use:
                continue
            name = tool_use["name"]
            tool_use_id = tool_use["toolUseId"]
            tool_input = tool_use.get("input") or {}
            logger.info("Chat tool call %s id=%s", name, tool_use_id)
            result = await execute_tool(name, tool_input)
            tool_trace.append({"name": name, "input": tool_input, "result": result})
            tool_results.append(
                {
                    "toolResult": {
                        "toolUseId": tool_use_id,
                        "content": [{"json": result}],
                        "status": "error" if "error" in result else "success",
                    }
                }
            )

        if not tool_results:
            break
        messages.append({"role": "user", "content": tool_results})

    # Fallback if we exhausted tool rounds
    last = messages[-1] if messages else {}
    return {
        "reply": _extract_text(last) or "I could not complete that request. Please try again.",
        "greeting": time_of_day_greeting(),
        "model_id": model_id,
        "tools_used": tool_trace,
        "stop_reason": "max_tool_rounds",
    }
