#!/usr/bin/env python3
"""Direct Nova Sonic bidirectional smoke test (no WebSocket UI)."""
from __future__ import annotations

import asyncio
import base64
import json
import os
import traceback
import uuid


async def main() -> None:
    from aws_sdk_bedrock_runtime.client import (
        BedrockRuntimeClient,
        InvokeModelWithBidirectionalStreamOperationInput,
    )
    from aws_sdk_bedrock_runtime.config import Config
    from aws_sdk_bedrock_runtime.models import (
        BidirectionalInputPayloadPart,
        InvokeModelWithBidirectionalStreamInputChunk,
    )

    try:
        from smithy_aws_core.identity.environment import EnvironmentCredentialsResolver
    except ImportError:
        from smithy_aws_core.identity import EnvironmentCredentialsResolver

    model_id = os.environ.get("NOVA_SONIC_MODEL_ID", "amazon.nova-2-5-sonic")
    region = os.environ.get("AWS_REGION", "us-east-1")
    print("model", model_id, "region", region, "key", bool(os.environ.get("AWS_ACCESS_KEY_ID")))

    config = Config(
        endpoint_uri=f"https://bedrock-runtime.{region}.amazonaws.com",
        region=region,
        aws_credentials_identity_resolver=EnvironmentCredentialsResolver(),
    )
    client = BedrockRuntimeClient(config=config)
    prompt = str(uuid.uuid4())
    stream = await client.invoke_model_with_bidirectional_stream(
        InvokeModelWithBidirectionalStreamOperationInput(model_id=model_id)
    )
    print("stream open")

    async def send(obj: dict) -> None:
        payload = json.dumps(obj)
        await stream.input_stream.send(
            InvokeModelWithBidirectionalStreamInputChunk(
                value=BidirectionalInputPayloadPart(bytes_=payload.encode())
            )
        )

    audio_count = 0

    async def reader() -> None:
        nonlocal audio_count
        n = 0
        try:
            while n < 60:
                output = await asyncio.wait_for(stream.await_output(), timeout=25)
                result = await output[1].receive()
                if not (result.value and result.value.bytes_):
                    print("empty frame")
                    continue
                data = json.loads(result.value.bytes_.decode())
                ev = data.get("event") or data
                keys = list(ev.keys())
                n += 1
                if "audioOutput" in ev:
                    audio_count += 1
                    print(n, "audioOutput", len(ev["audioOutput"].get("content", "")))
                elif "textOutput" in ev:
                    print(n, "textOutput", (ev["textOutput"].get("content") or "")[:100])
                else:
                    print(n, keys, json.dumps(ev)[:220])
                if audio_count >= 5:
                    return
        except Exception as exc:
            print("reader end", type(exc).__name__, exc)
            traceback.print_exc()

    task = asyncio.create_task(reader())

    await send(
        {
            "event": {
                "sessionStart": {
                    "inferenceConfiguration": {
                        "maxTokens": 512,
                        "topP": 0.9,
                        "temperature": 0.7,
                    }
                }
            }
        }
    )
    await send(
        {
            "event": {
                "promptStart": {
                    "promptName": prompt,
                    "textOutputConfiguration": {"mediaType": "text/plain"},
                    "audioOutputConfiguration": {
                        "mediaType": "audio/lpcm",
                        "sampleRateHertz": 24000,
                        "sampleSizeBits": 16,
                        "channelCount": 1,
                        "voiceId": "matthew",
                        "encoding": "base64",
                        "audioType": "SPEECH",
                    },
                    "toolUseOutputConfiguration": {"mediaType": "application/json"},
                    "toolConfiguration": {
                        "tools": [{
                            "toolSpec": {
                                "name": "kb_search",
                                "description": "Search KB",
                                "inputSchema": {"json": "{\"type\":\"object\",\"properties\":{\"query\":{\"type\":\"string\"}},\"required\":[\"query\"]}"}
                            }
                        }],
                        "toolChoice": {"auto": {}}
                    },
                }
            }
        }
    )
    sys_name = str(uuid.uuid4())
    await send(
        {
            "event": {
                "contentStart": {
                    "promptName": prompt,
                    "contentName": sys_name,
                    "type": "TEXT",
                    "interactive": False,
                    "role": "SYSTEM",
                    "textInputConfiguration": {"mediaType": "text/plain"},
                }
            }
        }
    )
    await send(
        {
            "event": {
                "textInput": {
                    "promptName": prompt,
                    "contentName": sys_name,
                    "content": "You are a helpful voice agent. Greet briefly when the user says hello.",
                }
            }
        }
    )
    await send({"event": {"contentEnd": {"promptName": prompt, "contentName": sys_name}}})

    user = str(uuid.uuid4())
    await send(
        {
            "event": {
                "contentStart": {
                    "promptName": prompt,
                    "contentName": user,
                    "type": "TEXT",
                    "interactive": True,
                    "role": "USER",
                    "textInputConfiguration": {"mediaType": "text/plain"},
                }
            }
        }
    )
    await send(
        {
            "event": {
                "textInput": {
                    "promptName": prompt,
                    "contentName": user,
                    "content": "Hello",
                }
            }
        }
    )
    await send({"event": {"contentEnd": {"promptName": prompt, "contentName": user}}})

    audio = str(uuid.uuid4())
    await send(
        {
            "event": {
                "contentStart": {
                    "promptName": prompt,
                    "contentName": audio,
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
    silence = base64.b64encode(b"\x00\x00" * 3200).decode()
    for _ in range(15):
        await send(
            {
                "event": {
                    "audioInput": {
                        "promptName": prompt,
                        "contentName": audio,
                        "content": silence,
                    }
                }
            }
        )
        await asyncio.sleep(0.04)

    print("inputs sent; waiting for model output...")
    try:
        await asyncio.wait_for(task, timeout=30)
    except asyncio.TimeoutError:
        print("timeout waiting for reader")
        task.cancel()
    print("DONE audio_count=", audio_count)
    try:
        await stream.input_stream.close()
    except Exception:
        pass


if __name__ == "__main__":
    asyncio.run(main())
