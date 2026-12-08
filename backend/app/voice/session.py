from __future__ import annotations

import base64
import logging
from typing import Any

from fastapi import WebSocket
from starlette.websockets import WebSocketDisconnect

from app.config import Settings, get_settings
from app.prompts.system import time_of_day_greeting
from app.voice.nova_sonic import NovaSonicClient

logger = logging.getLogger(__name__)


class VoiceSession:
    """Bridges browser WebSocket audio/events to Nova Sonic bidirectional stream."""

    def __init__(self, websocket: WebSocket, settings: Settings | None = None) -> None:
        self.websocket = websocket
        self.settings = settings or get_settings()
        self.nova: NovaSonicClient | None = None
        self.audio_started = False
        self.muted = False

    async def _send(self, message: dict[str, Any]) -> None:
        try:
            await self.websocket.send_json(message)
        except Exception:
            logger.debug("Failed to send websocket message", exc_info=True)

    async def run(self) -> None:
        await self.websocket.accept()
        greeting = time_of_day_greeting()
        await self._send(
            {
                "type": "ready",
                "greeting": greeting,
                "has_aws": self.settings.has_aws_credentials(),
                "model_id": self.settings.nova_sonic_model_id,
            }
        )

        if not self.settings.has_aws_credentials():
            await self._send(
                {
                    "type": "error",
                    "message": (
                        "AWS credentials are not configured. "
                        "Set AWS_ACCESS_KEY_ID and AWS_SECRET_ACCESS_KEY in .env "
                        "to enable live Nova Sonic calls. Infrastructure (Compose) can still run."
                    ),
                }
            )

        try:
            while True:
                message = await self.websocket.receive_json()
                await self._handle_client_message(message)
        except WebSocketDisconnect:
            logger.info("Client disconnected")
        except RuntimeError as exc:
            # Starlette raises RuntimeError once the socket is already closed
            if "not connected" in str(exc).lower():
                logger.info("Client disconnected (socket closed)")
            else:
                logger.exception("Voice session runtime error")
                await self._send({"type": "error", "message": str(exc)})
        except Exception as exc:
            logger.exception("Voice session error")
            await self._send({"type": "error", "message": str(exc)})
        finally:
            await self._shutdown()

    async def _handle_client_message(self, message: dict[str, Any]) -> None:
        msg_type = message.get("type")

        if msg_type == "start_call":
            await self._start_call()
        elif msg_type == "end_call":
            await self._shutdown()
            await self._send({"type": "status", "status": "ended"})
        elif msg_type == "mute":
            self.muted = bool(message.get("muted", True))
            await self._send({"type": "status", "status": "muted" if self.muted else "unmuted"})
        elif msg_type == "audio":
            if not self.nova or not self.nova.is_active:
                return
            content = message.get("content")
            if not content:
                return
            audio_bytes = base64.b64decode(content)
            if self.muted:
                # Keep the stream continuous so Nova's turn detection stays in sync.
                audio_bytes = bytes(len(audio_bytes))
            if not self.audio_started:
                await self.nova.start_audio_input()
                self.audio_started = True
            await self.nova.send_audio_chunk(audio_bytes)
        elif msg_type == "ping":
            await self._send({"type": "pong"})
        else:
            await self._send({"type": "error", "message": f"Unknown message type: {msg_type}"})

    async def _start_call(self) -> None:
        if not self.settings.has_aws_credentials():
            await self._send(
                {
                    "type": "error",
                    "message": "Cannot start call without AWS credentials for Bedrock Nova Sonic.",
                }
            )
            return

        if self.nova and self.nova.is_active:
            await self._send({"type": "status", "status": "already_active"})
            return

        self.nova = NovaSonicClient(self.settings, on_event=self._send)
        await self._send({"type": "status", "status": "connecting"})
        try:
            await self.nova.start_session()
            # Keep a live AUDIO stream open (required for Nova Sonic sessions).
            await self.nova.start_audio_input()
            self.audio_started = True
            await self._send(
                {
                    "type": "status",
                    "status": "connected",
                    "greeting": time_of_day_greeting(),
                }
            )
            logger.info("Voice call connected model=%s", self.settings.nova_sonic_model_id)
        except Exception as exc:
            logger.exception("Failed to start Nova Sonic call")
            await self._send({"type": "error", "message": f"Nova Sonic start failed: {exc}"})
            await self._shutdown()


    async def _shutdown(self) -> None:
        if self.nova:
            try:
                if self.audio_started and self.nova.is_active:
                    await self.nova.end_audio_input()
            except Exception:
                pass
            await self.nova.end_session()
            self.nova = None
        self.audio_started = False
