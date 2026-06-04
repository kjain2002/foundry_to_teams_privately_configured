"""aiohttp entrypoint: Bot Framework Activity Protocol <-> Foundry Agents API.

Architecture:
  Teams -> Bot Service -> POST /api/messages on this container
    -> botbuilder validates the AAD JWT (audience = BOT_APP_ID)
    -> ActivityHandler.on_message_activity translates to Foundry call
    -> reply text is sent back via the same turn context (sync reply)

For runs that exceed Bot Framework's ~15s expectation we still reply on the
same turn — Foundry runs typically complete in <30s for Prompt Agents and the
Bot Service will hold the connection. Switch to a proactive-reply pattern if
runs routinely exceed 30s.
"""
from __future__ import annotations

import logging
import sys
from types import SimpleNamespace

from aiohttp import web
from botbuilder.core import ActivityHandler, TurnContext
from botbuilder.integration.aiohttp import (
    CloudAdapter,
    ConfigurationBotFrameworkAuthentication,
)
from botbuilder.schema import Activity

from .config import settings
from .foundry import FoundryClient
from .state import build_store

logging.basicConfig(level=logging.INFO, stream=sys.stdout)
log = logging.getLogger("translator")


class FoundryBot(ActivityHandler):
    def __init__(self, foundry: FoundryClient) -> None:
        self._foundry = foundry

    async def on_message_activity(self, turn: TurnContext) -> None:
        text = (turn.activity.text or "").strip()
        if not text:
            return
        conversation_id = turn.activity.conversation.id
        log.info("conv=%s user=%r", conversation_id, text[:120])
        try:
            reply = await self._foundry.chat(conversation_id, text)
        except Exception:  # noqa: BLE001
            log.exception("Foundry call failed")
            reply = "Sorry, the agent backend hit an error. Please try again."
        await turn.send_activity(reply)


def build_app() -> web.Application:
    auth_configuration = SimpleNamespace(
        APP_ID=settings.bot_app_id,
        APP_PASSWORD=settings.bot_app_password,
        APP_TYPE=settings.bot_app_type or "SingleTenant",
        APP_TENANTID=settings.bot_app_tenant_id,
    )
    auth = ConfigurationBotFrameworkAuthentication(configuration=auth_configuration)
    adapter = CloudAdapter(auth)

    async def on_error(context: TurnContext, error: Exception) -> None:
        log.exception("Adapter error: %s", error)
        await context.send_activity("The bot encountered an internal error.")

    adapter.on_turn_error = on_error

    store = build_store()
    foundry = FoundryClient(store)
    bot = FoundryBot(foundry)

    async def messages(req: web.Request) -> web.Response:
        if "application/json" not in req.headers.get("Content-Type", ""):
            return web.Response(status=415)
        body = await req.json()
        activity = Activity().deserialize(body)
        auth_header = req.headers.get("Authorization", "")
        try:
            await adapter.process_activity(auth_header, activity, bot.on_turn)
            return web.Response(status=200)
        except Exception:  # noqa: BLE001
            log.exception("process_activity failed")
            return web.Response(status=500)

    async def health(_req: web.Request) -> web.Response:
        return web.json_response({"status": "ok", "agent": settings.foundry_agent_name})

    async def on_shutdown(_app: web.Application) -> None:
        await foundry.close()
        await store.close()

    app = web.Application()
    app.router.add_post("/api/messages", messages)
    app.router.add_get("/health", health)
    app.on_shutdown.append(on_shutdown)
    return app


def main() -> None:
    app = build_app()
    web.run_app(app, host="0.0.0.0", port=settings.port)


if __name__ == "__main__":
    main()
