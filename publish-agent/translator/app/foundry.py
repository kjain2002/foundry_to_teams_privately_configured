"""Foundry Prompt Agent client wrapper.

Uses the OpenAI Responses API exposed by the Foundry Agent endpoint:
  {project_endpoint}/agents/{agent_name}/endpoint/protocols/openai

Conversation continuity uses the Responses API's `previous_response_id`
chain, persisted via the ThreadStore (now storing response_id per
conversation_id).

Authentication: DefaultAzureCredential (UAMI in Container Apps,
AZURE_CLIENT_ID env var pins it to the translator MI).
"""
from __future__ import annotations

import logging
from typing import Optional

from azure.ai.projects.aio import AIProjectClient
from azure.identity.aio import DefaultAzureCredential

from .config import settings
from .state import ThreadStore

log = logging.getLogger(__name__)


class FoundryClient:
    def __init__(self, store: ThreadStore) -> None:
        self._cred = DefaultAzureCredential()
        self._project = AIProjectClient(
            endpoint=settings.foundry_project_endpoint,
            credential=self._cred,
            allow_preview=True,
        )
        self._openai = self._project.get_openai_client(
            agent_name=settings.foundry_agent_name,
        )
        self._store = store

    async def close(self) -> None:
        try:
            await self._openai.close()
        except Exception:  # noqa: BLE001
            pass
        await self._project.close()
        await self._cred.close()

    async def chat(self, conversation_id: str, user_text: str) -> str:
        """Send one user turn to the Prompt Agent, return reply text."""
        previous_id = await self._store.get(conversation_id)
        kwargs: dict = {"input": user_text}
        if previous_id:
            kwargs["previous_response_id"] = previous_id

        try:
            resp = await self._openai.responses.create(**kwargs)
        except Exception:
            log.exception("responses.create failed (conv=%s)", conversation_id)
            raise

        new_id = getattr(resp, "id", None)
        if new_id:
            await self._store.put(conversation_id, new_id)

        text = _extract_text(resp)
        return text or "(empty agent reply)"


def _extract_text(resp) -> Optional[str]:
    # Preferred: SDK exposes a flat output_text helper.
    t = getattr(resp, "output_text", None)
    if t:
        return t
    # Fallback: walk response.output[].content[].text
    out = getattr(resp, "output", None) or []
    chunks: list[str] = []
    for item in out:
        content = getattr(item, "content", None) or []
        for c in content:
            v = getattr(c, "text", None)
            if isinstance(v, str) and v:
                chunks.append(v)
            elif v is not None:
                inner = getattr(v, "value", None)
                if inner:
                    chunks.append(inner)
    return "\n".join(chunks) if chunks else None
