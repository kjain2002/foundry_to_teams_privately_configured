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
from dataclasses import dataclass
from typing import Optional

from azure.ai.projects.aio import AIProjectClient
from azure.identity.aio import DefaultAzureCredential

from .config import settings
from .state import ThreadStore

log = logging.getLogger(__name__)


@dataclass
class ChatReply:
    """Result of one agent turn. Either ``text`` (answer) or ``consent_link``
    (Foundry returned an oauth_consent_request the user must authorize)."""

    text: Optional[str]
    consent_link: Optional[str] = None


class FoundryClient:
    def __init__(self, store: ThreadStore) -> None:
        self._cred = DefaultAzureCredential()
        self._project = AIProjectClient(
            endpoint=settings.foundry_project_endpoint,
            credential=self._cred,
            allow_preview=True,
        )
        # One shared project client; one OpenAI client cached per agent name so a
        # single container can route turns to many published agents.
        self._openai_by_agent: dict = {}
        self._store = store

    def _openai_for(self, agent_name: str):
        client = self._openai_by_agent.get(agent_name)
        if client is None:
            client = self._project.get_openai_client(agent_name=agent_name)
            self._openai_by_agent[agent_name] = client
        return client

    async def close(self) -> None:
        for client in self._openai_by_agent.values():
            try:
                await client.close()
            except Exception:  # noqa: BLE001
                pass
        await self._project.close()
        await self._cred.close()

    async def chat(
        self,
        agent_name: str,
        conversation_id: str,
        user_text: str,
        user_token: str | None = None,
    ) -> "ChatReply":
        """Send one user turn to ``agent_name``.

        Returns a :class:`ChatReply` with either the answer ``text`` or a
        ``consent_link`` when Foundry asks the user to authorize a tool
        (OAuth Identity Passthrough). If ``user_token`` is provided it is
        forwarded as ``x-ms-user-token`` so Foundry knows the caller's identity.
        """
        openai = self._openai_for(agent_name)
        previous_id = await self._store.get(conversation_id)
        kwargs: dict = {"input": user_text}
        if previous_id:
            kwargs["previous_response_id"] = previous_id
        if user_token:
            kwargs["extra_headers"] = {"x-ms-user-token": f"Bearer {user_token}"}

        try:
            resp = await openai.responses.create(**kwargs)
        except Exception as first_err:
            # Self-heal: a prior turn may have left a dangling state on the
            # chained response (e.g. an un-approved MCP approval request created
            # before auto-approve was enabled). Drop previous_response_id and
            # retry once as a fresh thread so the conversation recovers.
            if not previous_id:
                log.exception("responses.create failed (conv=%s)", conversation_id)
                raise
            log.warning(
                "responses.create failed on chained response; retrying as a fresh "
                "thread (conv=%s): %s",
                conversation_id,
                first_err,
            )
            kwargs.pop("previous_response_id", None)
            try:
                resp = await openai.responses.create(**kwargs)
            except Exception:
                log.exception("responses.create retry failed (conv=%s)", conversation_id)
                raise

        consent_link = _extract_consent_link(resp)
        text = _extract_text(resp)

        new_id = getattr(resp, "id", None)
        # Advance the conversation chain only on a real text turn. A bare
        # consent request must NOT become the "previous response" — the user
        # has to authorize first, then re-ask.
        if new_id and text and not consent_link:
            await self._store.put(conversation_id, new_id)

        return ChatReply(text=text, consent_link=consent_link)


def _extract_consent_link(resp) -> Optional[str]:
    """Return the consent_link if Foundry emitted an oauth_consent_request."""
    out = getattr(resp, "output", None) or []
    for item in out:
        itype = getattr(item, "type", None)
        if itype is None and isinstance(item, dict):
            itype = item.get("type")
        if itype == "oauth_consent_request":
            link = getattr(item, "consent_link", None)
            if link is None and isinstance(item, dict):
                link = item.get("consent_link")
            if link:
                return link
    return None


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
