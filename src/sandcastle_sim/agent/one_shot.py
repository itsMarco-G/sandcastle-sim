"""One-shot Ollama + MCP agent loop.

Usage from the CLI:

    sandcastle-sim "turn off the kitchen light"

The flow:

  1. Connect to the Sandcastle MCP server via streamable-HTTP and
     list its tools. Convert each MCP tool schema to the OpenAI
     function-calling shape (Ollama's OpenAI-compat endpoint
     accepts that form).
  2. Send the user's prompt to Ollama with the tools attached.
  3. If Ollama responds with tool_calls, dispatch each one through
     MCP, append the tool results to the message history, and loop.
  4. When Ollama responds with plain text (no tool calls), print it.

Bounded by ``max_iterations`` (default 6) so a confused model
can't burn credits forever.

This module is the smallest reference for "how do I wire any LLM
that supports tool use to the Sandcastle MCP server?" Read it
before writing your own agent.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client
from openai import AsyncOpenAI

log = logging.getLogger(__name__)


SYSTEM_PROMPT = (
    "You are a helpful smart-home assistant connected to a real Home "
    "Assistant instance via MCP tools. Use the tools to act on the "
    "user's request. Prefer atomic tools when possible: apply_scene "
    "for named scenes, apply_states for one-shot multi-device "
    "changes, and direct control tools (turn_on, set_light, lock, "
    "etc.) for single-entity actions.\n\n"
    "If you don't know an exact entity_id, call list_devices first "
    "and pick the right one from the result. Confirm the action you "
    "took in your final reply — keep it short and natural."
)


@dataclass
class OneShotResult:
    """What `run_one_shot` returns to the caller."""

    response_text: str
    iterations: int = 0
    tool_calls: List[Dict[str, Any]] = field(default_factory=list)
    error: Optional[str] = None


@dataclass
class OneShotAgent:
    """Configuration + runner for a single Sandcastle agent turn.

    All fields have demo-friendly defaults. Override any of them
    to point at a different Ollama endpoint, a different model, a
    different MCP server, or a hosted OpenAI-compatible API
    (Together, OpenRouter, Groq, OpenAI itself).
    """

    mcp_url: str = "http://localhost:8765/mcp/"
    ollama_base_url: str = "http://localhost:11434/v1"
    ollama_api_key: str = "ollama"
    model: str = "gemma3:4b"
    max_iterations: int = 6
    temperature: float = 0.2
    max_tokens: int = 512
    quiet: bool = False
    """When False (default), print "(calling tool: name)" lines as they fire."""

    async def run(self, user_message: str) -> OneShotResult:
        result = OneShotResult(response_text="")
        try:
            async with streamablehttp_client(self.mcp_url) as (read, write, _gs):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    tool_list = await session.list_tools()
                    openai_tools = [
                        _mcp_to_openai_tool(t) for t in tool_list.tools
                    ]

                    client = AsyncOpenAI(
                        base_url=self.ollama_base_url,
                        api_key=self.ollama_api_key,
                    )

                    messages: List[Dict[str, Any]] = [
                        {"role": "system", "content": SYSTEM_PROMPT},
                        {"role": "user", "content": user_message},
                    ]

                    for iteration in range(1, self.max_iterations + 1):
                        result.iterations = iteration
                        try:
                            response = await client.chat.completions.create(
                                model=self.model,
                                messages=messages,
                                tools=openai_tools,
                                temperature=self.temperature,
                                max_tokens=self.max_tokens,
                                stream=False,
                            )
                        except Exception as exc:
                            result.error = (
                                f"LLM call failed: {exc}. Is Ollama running "
                                f"at {self.ollama_base_url}? Try: "
                                f"`ollama serve` and `ollama pull {self.model}`."
                            )
                            return result

                        msg = response.choices[0].message
                        # Normalise to a dict the loop can re-emit.
                        assistant_msg: Dict[str, Any] = {
                            "role": "assistant",
                            "content": msg.content or "",
                        }
                        if msg.tool_calls:
                            assistant_msg["tool_calls"] = [
                                {
                                    "id": tc.id,
                                    "type": "function",
                                    "function": {
                                        "name": tc.function.name,
                                        "arguments": tc.function.arguments,
                                    },
                                }
                                for tc in msg.tool_calls
                            ]
                        messages.append(assistant_msg)

                        if not msg.tool_calls:
                            # Final text reply — we're done.
                            result.response_text = (msg.content or "").strip()
                            return result

                        # Dispatch each tool call sequentially. The
                        # smart-home MCP server is fast (<200 ms per
                        # call) so this is fine for a one-shot CLI.
                        for tc in msg.tool_calls:
                            args = _safe_json_loads(tc.function.arguments)
                            if not self.quiet:
                                _print_tool_call(tc.function.name, args)
                            try:
                                tool_result = await session.call_tool(
                                    tc.function.name, args,
                                )
                                content = _extract_text(tool_result)
                            except Exception as exc:
                                content = json.dumps({"error": str(exc)})
                            result.tool_calls.append({
                                "tool": tc.function.name,
                                "args": args,
                                "result": content,
                            })
                            messages.append({
                                "role": "tool",
                                "tool_call_id": tc.id,
                                "content": content,
                            })

                    # Iteration ceiling reached without a final text reply.
                    result.error = (
                        f"Hit max_iterations={self.max_iterations} without a "
                        f"final reply. The model may be stuck in a tool-call "
                        f"loop; consider a stronger model or revising the prompt."
                    )
                    return result
        except httpx.ConnectError as exc:
            result.error = (
                f"Could not connect to Sandcastle MCP server at "
                f"{self.mcp_url}: {exc}\n"
                f"Is the server running? Start it with: sandcastle-sim mcp"
            )
            return result
        except Exception as exc:
            result.error = f"Agent failed: {exc}"
            return result


def run_one_shot(user_message: str, **kwargs: Any) -> OneShotResult:
    """Synchronous wrapper around ``OneShotAgent.run`` for CLI use."""
    agent = OneShotAgent(**kwargs)
    return asyncio.run(agent.run(user_message))


# --------------------------------------------------------------------------- #
# Helpers                                                                     #
# --------------------------------------------------------------------------- #


def _mcp_to_openai_tool(t: Any) -> Dict[str, Any]:
    """Convert an MCP Tool to the OpenAI tool-use schema shape."""
    return {
        "type": "function",
        "function": {
            "name": t.name,
            "description": t.description or "",
            "parameters": t.inputSchema or {"type": "object"},
        },
    }


def _safe_json_loads(raw: Any) -> Dict[str, Any]:
    if isinstance(raw, dict):
        return raw
    if not isinstance(raw, str):
        return {}
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError:
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _extract_text(call_result: Any) -> str:
    """Pull the JSON-string payload out of an MCP CallToolResult."""
    blocks = getattr(call_result, "content", None) or []
    if blocks:
        text = getattr(blocks[0], "text", None)
        if text:
            return str(text)
    sc = getattr(call_result, "structuredContent", None)
    if sc is not None:
        try:
            return json.dumps(sc)
        except Exception:
            return str(sc)
    return ""


def _print_tool_call(name: str, args: Dict[str, Any]) -> None:
    args_str = json.dumps(args, separators=(",", ":"))
    if len(args_str) > 80:
        args_str = args_str[:77] + "..."
    print(f"  → {name}({args_str})", flush=True)
