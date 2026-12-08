from __future__ import annotations

import asyncio
import base64
import json
import logging
import re
import time
import uuid
from collections.abc import Awaitable, Callable
from typing import Any

from app.config import Settings
from app.prompts.system import build_system_prompt
from app.tools.registry import TOOL_SPECS, execute_tool, filler_for_tool

logger = logging.getLogger(__name__)

# The model sometimes says it will look something up and then ends its turn without
# calling kb_search, leaving the caller in silence.
_ANNOUNCE_RE = re.compile(
    r"\b(let me (check|look|see|search|pull)|i'?ll (check|look|search|pull)|"
    r"i'?m (checking|looking|searching|pulling)|one (moment|sec)|looking (that|it) up)\b",
    re.IGNORECASE,
)
_NUDGE_TEXT = (
    "You said you would look that up but did not. Call kb_search now with the caller's "
    "question, then answer them. Do not mention this message."
)

EventCallback = Callable[[dict[str, Any]], Awaitable[None]]


class NovaSonicClient:
    """Bedrock InvokeModelWithBidirectionalStream client for Nova Sonic 2.x."""

    def __init__(
        self,
        settings: Settings,
        *,
        on_event: EventCallback | None = None,
    ) -> None:
        self.settings = settings
        self.model_id = settings.nova_sonic_model_id
        self.region = settings.aws_region
        self.on_event = on_event
        self.client = None
        self.stream = None
        self.is_active = False
        self.prompt_name = str(uuid.uuid4())
        self.system_content_name = str(uuid.uuid4())
        self.audio_content_name = str(uuid.uuid4())
        self._response_task: asyncio.Task | None = None
        self._keepalive_task: asyncio.Task | None = None
        self._pending_tool: dict[str, Any] | None = None
        self._tool_result_sent_at: float | None = None
        self._assistant_text = ""
        self._last_agent_audio_at = 0.0
        self._last_progress_at = 0.0
        self._watchdog_task: asyncio.Task | None = None
        self._user_speech_end_at: float | None = None
        self._last_audio_sent = 0.0
        self.role: str | None = None
        self.display_assistant_text = False

    def _initialize_client(self) -> None:
        try:
            from aws_sdk_bedrock_runtime.client import BedrockRuntimeClient
            from aws_sdk_bedrock_runtime.config import Config
            try:
                from smithy_aws_core.identity.environment import (
                    EnvironmentCredentialsResolver,
                )
            except ImportError:  # older smithy layouts
                from smithy_aws_core.identity import EnvironmentCredentialsResolver
        except ImportError as exc:
            raise RuntimeError(
                "aws-sdk-bedrock-runtime is required for Nova Sonic streaming. "
                "Install backend requirements."
            ) from exc

        # Ensure env credentials are visible to EnvironmentCredentialsResolver
        import os

        if self.settings.aws_access_key_id:
            os.environ["AWS_ACCESS_KEY_ID"] = self.settings.aws_access_key_id
        if self.settings.aws_secret_access_key:
            os.environ["AWS_SECRET_ACCESS_KEY"] = self.settings.aws_secret_access_key
        if self.settings.aws_session_token:
            os.environ["AWS_SESSION_TOKEN"] = self.settings.aws_session_token
        os.environ["AWS_DEFAULT_REGION"] = self.region
        os.environ["AWS_REGION"] = self.region

        config = Config(
            endpoint_uri=f"https://bedrock-runtime.{self.region}.amazonaws.com",
            region=self.region,
            aws_credentials_identity_resolver=EnvironmentCredentialsResolver(),
        )
        self.client = BedrockRuntimeClient(config=config)

    async def send_event(self, event_obj: dict[str, Any] | str) -> None:
        from aws_sdk_bedrock_runtime.models import (
            BidirectionalInputPayloadPart,
            InvokeModelWithBidirectionalStreamInputChunk,
        )

        payload = event_obj if isinstance(event_obj, str) else json.dumps(event_obj)
        chunk = InvokeModelWithBidirectionalStreamInputChunk(
            value=BidirectionalInputPayloadPart(bytes_=payload.encode("utf-8"))
        )
        await self.stream.input_stream.send(chunk)

    async def _emit(self, message: dict[str, Any]) -> None:
        if self.on_event:
            await self.on_event(message)

    async def start_session(self) -> None:
        from aws_sdk_bedrock_runtime.client import (
            InvokeModelWithBidirectionalStreamOperationInput,
        )

        if not self.client:
            self._initialize_client()

        self.stream = await self.client.invoke_model_with_bidirectional_stream(
            InvokeModelWithBidirectionalStreamOperationInput(model_id=self.model_id)
        )
        self.is_active = True
        # Start reading outputs BEFORE any content events so we never miss
        # early audioOutput / transcript frames from a speaks-first greeting.
        self._response_task = asyncio.create_task(self._process_responses())

        await self.send_event(
            {
                "event": {
                    "sessionStart": {
                        "inferenceConfiguration": {
                            "maxTokens": 1024,
                            "topP": 0.9,
                            "temperature": 0.7,
                        }
                    }
                }
            }
        )

        prompt_start: dict[str, Any] = {
            "promptName": self.prompt_name,
            "textOutputConfiguration": {"mediaType": "text/plain"},
            "audioOutputConfiguration": {
                "mediaType": "audio/lpcm",
                "sampleRateHertz": 24000,
                "sampleSizeBits": 16,
                "channelCount": 1,
                "voiceId": self.settings.nova_voice_id,
                "encoding": "base64",
                "audioType": "SPEECH",
            },
            "toolUseOutputConfiguration": {"mediaType": "application/json"},
            "toolConfiguration": {
                "tools": TOOL_SPECS,
                "toolChoice": {"auto": {}},
            },
        }
        await self.send_event({"event": {"promptStart": prompt_start}})

        system_prompt = build_system_prompt()
        await self.send_event(
            {
                "event": {
                    "contentStart": {
                        "promptName": self.prompt_name,
                        "contentName": self.system_content_name,
                        "type": "TEXT",
                        "interactive": False,
                        "role": "SYSTEM",
                        "textInputConfiguration": {"mediaType": "text/plain"},
                    }
                }
            }
        )
        await self.send_event(
            {
                "event": {
                    "textInput": {
                        "promptName": self.prompt_name,
                        "contentName": self.system_content_name,
                        "content": system_prompt,
                    }
                }
            }
        )
        await self.send_event(
            {
                "event": {
                    "contentEnd": {
                        "promptName": self.prompt_name,
                        "contentName": self.system_content_name,
                    }
                }
            }
        )

        # Nova Sonic waits for a real user turn before speaking. Send a short
        # USER text kick so the agent greets immediately (speaks-first pattern).
        # Must happen BEFORE audio contentStart is opened.
        # Short kick works reliably with Nova Sonic speaks-first (see scripts/sonic_smoke.py)
        await self.send_user_text("Hello")

        await self._emit(
            {
                "type": "status",
                "status": "session_started",
                "model_id": self.model_id,
            }
        )

    async def _metric(self, name: str, ms: float | None = None, **detail: Any) -> None:
        """Log a timing line and mirror it to the browser debug panel."""
        extra = "".join(f" {k}={v}" for k, v in detail.items())
        logger.info("timing %s%s%s", name, f" ms={ms:.0f}" if ms is not None else "", extra)
        await self._emit({"type": "metric", "name": name, "ms": ms, "detail": detail})

    async def send_user_text(self, text: str) -> None:
        """Send a USER text turn (cross-modal). Used to trigger speaks-first greeting."""
        content_name = str(uuid.uuid4())
        await self.send_event(
            {
                "event": {
                    "contentStart": {
                        "promptName": self.prompt_name,
                        "contentName": content_name,
                        "type": "TEXT",
                        "interactive": True,
                        "role": "USER",
                        "textInputConfiguration": {"mediaType": "text/plain"},
                    }
                }
            }
        )
        await self.send_event(
            {
                "event": {
                    "textInput": {
                        "promptName": self.prompt_name,
                        "contentName": content_name,
                        "content": text,
                    }
                }
            }
        )
        await self.send_event(
            {
                "event": {
                    "contentEnd": {
                        "promptName": self.prompt_name,
                        "contentName": content_name,
                    }
                }
            }
        )

    async def start_audio_input(self) -> None:
        self.audio_content_name = str(uuid.uuid4())
        await self.send_event(
            {
                "event": {
                    "contentStart": {
                        "promptName": self.prompt_name,
                        "contentName": self.audio_content_name,
                        "type": "AUDIO",
                        "interactive": True,
                        "role": "USER",
                        "audioInputConfiguration": {
                            "mediaType": "audio/lpcm",
                            "sampleRateHertz": 16000,
                            "sampleSizeBits": 16,
                            "channelCount": 1,
                            "audioType": "SPEECH",
                            "encoding": "base64",
                        },
                    }
                }
            }
        )
        # Keep the duplex stream alive until browser mic frames arrive.
        # Opening AUDIO without subsequent audioInput can cancel the CRT stream.
        await self.send_silence_keepalive(frames=20)
        self._start_stream_keepalive()

    def _start_stream_keepalive(self) -> None:
        """Nova requires input audio/interactive events more often than ~55s.

        Long agent turns + mic echo-gating + slow tools can leave the uplink
        idle long enough for Bedrock to drop the session. This background task
        sends silence whenever nothing has been uploaded recently.
        """
        if self._keepalive_task and not self._keepalive_task.done():
            return
        self._keepalive_task = asyncio.create_task(self._stream_keepalive_loop())

    async def _stream_keepalive_loop(self) -> None:
        # Stay well under the ~55s Bedrock idle limit.
        interval_s = 12.0
        while self.is_active:
            try:
                await asyncio.sleep(interval_s)
                if not self.is_active:
                    break
                idle_for = asyncio.get_running_loop().time() - self._last_audio_sent
                if idle_for >= interval_s:
                    await self.send_silence_keepalive(frames=6)
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.debug("Stream keepalive failed", exc_info=True)

    async def send_silence_keepalive(self, *, frames: int = 10) -> None:
        """Send short PCM16 silence frames on the open AUDIO content block."""
        if not self.is_active:
            return
        silence = base64.b64encode(b"\x00\x00" * 3200).decode("utf-8")
        for _ in range(frames):
            await self.send_event(
                {
                    "event": {
                        "audioInput": {
                            "promptName": self.prompt_name,
                            "contentName": self.audio_content_name,
                            "content": silence,
                        }
                    }
                }
            )
            await asyncio.sleep(0.02)
        self._last_audio_sent = asyncio.get_running_loop().time()

    async def send_audio_chunk(self, audio_bytes: bytes) -> None:
        if not self.is_active:
            return
        blob = base64.b64encode(audio_bytes).decode("utf-8")
        await self.send_event(
            {
                "event": {
                    "audioInput": {
                        "promptName": self.prompt_name,
                        "contentName": self.audio_content_name,
                        "content": blob,
                    }
                }
            }
        )
        self._last_audio_sent = asyncio.get_running_loop().time()

    async def end_audio_input(self) -> None:
        await self.send_event(
            {
                "event": {
                    "contentEnd": {
                        "promptName": self.prompt_name,
                        "contentName": self.audio_content_name,
                    }
                }
            }
        )

    async def end_session(self) -> None:
        if not self.is_active:
            return
        self.is_active = False
        for task in (self._keepalive_task, self._response_task):
            if task and not task.done():
                task.cancel()
                try:
                    await task
                except asyncio.CancelledError:
                    pass
        self._keepalive_task = None
        self._response_task = None
        try:
            await self.send_event(
                {"event": {"promptEnd": {"promptName": self.prompt_name}}}
            )
            await self.send_event({"event": {"sessionEnd": {}}})
            await self.stream.input_stream.close()
        except Exception as exc:
            logger.warning("Error ending Nova Sonic session: %s", exc)

    async def _process_responses(self) -> None:
        try:
            while self.is_active:
                output = await self.stream.await_output()
                result = await output[1].receive()
                if not (result.value and result.value.bytes_):
                    continue
                raw = result.value.bytes_.decode("utf-8")
                data = json.loads(raw)
                event = data.get("event") or {}
                if not event:
                    logger.warning("Nova Sonic non-event payload keys=%s", list(data.keys()))
                    continue
                logger.info("Nova Sonic event keys=%s", list(event.keys()))
                # Surface model/runtime errors to the UI
                if "error" in event or "internalServerException" in event or "modelStreamErrorException" in event:
                    logger.error("Nova Sonic error event: %s", event)
                    await self._emit({"type": "error", "message": json.dumps(event)[:500]})
                    continue
                await self._dispatch_event(event)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.exception("Nova Sonic response loop error")
            await self._emit({"type": "error", "message": str(exc)})

    async def _dispatch_event(self, event: dict[str, Any]) -> None:
        if "contentStart" in event:
            content_start = event["contentStart"]
            self.role = content_start.get("role")
            additional = content_start.get("additionalModelFields")
            if additional:
                try:
                    fields = (
                        json.loads(additional)
                        if isinstance(additional, str)
                        else additional
                    )
                    self.display_assistant_text = (
                        fields.get("generationStage") == "SPECULATIVE"
                    )
                except json.JSONDecodeError:
                    self.display_assistant_text = False
            else:
                self.display_assistant_text = self.role == "ASSISTANT"

        elif "textOutput" in event:
            text = event["textOutput"].get("content", "")
            role = self.role or "ASSISTANT"
            if role == "ASSISTANT" and self.display_assistant_text:
                self._assistant_text += " " + text
            if role == "USER" or (role == "ASSISTANT" and self.display_assistant_text):
                await self._emit({"type": "transcript", "role": role.lower(), "text": text})

        elif "audioOutput" in event:
            audio_b64 = event["audioOutput"].get("content", "")
            self._last_agent_audio_at = time.perf_counter()
            if self._tool_result_sent_at is not None:
                await self._metric(
                    "tool_result_to_first_audio",
                    (time.perf_counter() - self._tool_result_sent_at) * 1000,
                )
                self._tool_result_sent_at = None
            if self._user_speech_end_at is not None:
                await self._metric(
                    "response_latency",
                    (time.perf_counter() - self._user_speech_end_at) * 1000,
                )
                self._user_speech_end_at = None
            logger.info("Nova Sonic audioOutput bytes_b64=%s", len(audio_b64 or ""))
            await self._emit(
                {
                    "type": "audio",
                    "encoding": "base64",
                    "sampleRate": 24000,
                    "content": audio_b64,
                }
            )

        elif "userSpeechStart" in event:
            self._last_progress_at = time.perf_counter()
            self._user_speech_end_at = None

        elif "userSpeechEnd" in event:
            self._user_speech_end_at = time.perf_counter()

        elif "toolUse" in event:
            self._last_progress_at = time.perf_counter()
            tu = event["toolUse"]
            self._pending_tool = {
                "name": tu.get("toolName") or tu.get("name"),
                "toolUseId": tu.get("toolUseId"),
                "content": tu.get("content"),
            }

        elif (
            "contentEnd" in event
            and event["contentEnd"].get("type") == "TEXT"
            and self.role == "ASSISTANT"
        ):
            text, self._assistant_text = self._assistant_text, ""
            if _ANNOUNCE_RE.search(text) and not (
                self._watchdog_task and not self._watchdog_task.done()
            ):
                self._watchdog_task = asyncio.create_task(self._announce_watchdog())

        elif "contentEnd" in event and event["contentEnd"].get("type") == "TOOL":
            if self._pending_tool:
                pending = self._pending_tool
                self._pending_tool = None
                await self._handle_tool_use(
                    pending["name"], pending["toolUseId"], pending["content"]
                )

    async def _announce_watchdog(self) -> None:
        """Nudge the model if it announced a lookup but then went quiet."""
        started = time.perf_counter()
        try:
            while self.is_active and time.perf_counter() - started < 15:
                await asyncio.sleep(0.5)
                if self._last_progress_at > started:
                    return  # tool call or caller speech arrived — nothing to fix
                if time.perf_counter() - self._last_agent_audio_at > 1.5:
                    logger.warning("timing watchdog: announced lookup without tool call, nudging")
                    await self._emit({"type": "metric", "name": "watchdog_nudge", "ms": None, "detail": {}})
                    await self.send_user_text(_NUDGE_TEXT)
                    return
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.debug("Announce watchdog failed", exc_info=True)

    async def _handle_tool_use(
        self, name: str | None, tool_use_id: str | None, content: Any
    ) -> None:
        tool_name = name or "unknown"
        filler = filler_for_tool(tool_name)
        await self._emit(
            {
                "type": "filler",
                "tool": tool_name,
                "text": filler,
            }
        )
        await self._emit(
            {
                "type": "tool_start",
                "tool": tool_name,
                "toolUseId": tool_use_id,
            }
        )

        # Nova Sonic drops the session if no audio/interactive input arrives for ~55s.
        # KB search (Titan embed) can exceed that when the caller is quiet, so keep
        # sending silence on the open AUDIO block while the tool runs.
        tool_started = time.perf_counter()
        result = await self._execute_tool_with_keepalive(tool_name, content)
        await self._metric(
            f"tool:{tool_name}",
            (time.perf_counter() - tool_started) * 1000,
            result_chars=len(json.dumps(result)),
        )
        content_name = str(uuid.uuid4())

        await self.send_event(
            {
                "event": {
                    "contentStart": {
                        "promptName": self.prompt_name,
                        "contentName": content_name,
                        "interactive": False,
                        "type": "TOOL",
                        "role": "TOOL",
                        "toolResultInputConfiguration": {
                            "toolUseId": tool_use_id,
                            "type": "TEXT",
                            "textInputConfiguration": {"mediaType": "text/plain"},
                        },
                    }
                }
            }
        )
        await self.send_event(
            {
                "event": {
                    "toolResult": {
                        "promptName": self.prompt_name,
                        "contentName": content_name,
                        "content": json.dumps(result),
                    }
                }
            }
        )
        await self.send_event(
            {
                "event": {
                    "contentEnd": {
                        "promptName": self.prompt_name,
                        "contentName": content_name,
                    }
                }
            }
        )
        self._tool_result_sent_at = time.perf_counter()
        await self._emit(
            {
                "type": "tool_result",
                "tool": tool_name,
                "toolUseId": tool_use_id,
                "result": result,
            }
        )

    async def _execute_tool_with_keepalive(
        self, tool_name: str, content: Any
    ) -> dict[str, Any]:
        """Run a tool without letting the Bedrock duplex stream idle out."""
        tool_task = asyncio.create_task(execute_tool(tool_name, content))
        try:
            while not tool_task.done():
                try:
                    await self.send_silence_keepalive(frames=8)
                except Exception:
                    logger.debug("Silence keepalive during tool failed", exc_info=True)
                try:
                    return await asyncio.wait_for(asyncio.shield(tool_task), timeout=1.5)
                except asyncio.TimeoutError:
                    continue
            return tool_task.result()
        except Exception:
            if not tool_task.done():
                tool_task.cancel()
                try:
                    await tool_task
                except asyncio.CancelledError:
                    pass
            raise
