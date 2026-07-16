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
import time
import urllib.parse
from types import SimpleNamespace

from aiohttp import web
from botbuilder.core import (
    ActivityHandler,
    CardFactory,
    MessageFactory,
    TurnContext,
)
from botbuilder.integration.aiohttp import (
    CloudAdapter,
    ConfigurationBotFrameworkAuthentication,
)
from botbuilder.schema import Activity, CardAction, HeroCard

from . import oauth
from .config import settings
from .foundry import FoundryClient
from .registry import AgentConfig, build_registry, normalize_bot_id
from .state import build_store, build_user_token_store

logging.basicConfig(level=logging.INFO, stream=sys.stdout)
log = logging.getLogger("translator")


class FoundryBot(ActivityHandler):
    def __init__(self, foundry: FoundryClient, user_tokens, registry) -> None:
        self._foundry = foundry
        self._user_tokens = user_tokens
        self._registry = registry

    async def on_message_activity(self, turn: TurnContext) -> None:
        text = (turn.activity.text or "").strip()
        if not text:
            return
        conversation_id = turn.activity.conversation.id
        bot_raw = turn.activity.recipient.id if turn.activity.recipient else ""
        cfg = self._registry.resolve(bot_raw)
        if cfg is None:
            log.warning("no agent registered for bot=%s", bot_raw)
            await turn.send_activity(
                "This agent isn't configured yet. Please contact the publisher."
            )
            return
        log.info(
            "conv=%s agent=%s mode=%s user=%r",
            conversation_id,
            cfg.foundry_agent_name,
            cfg.auth_mode,
            text[:80],
        )

        user_token: str | None = None
        if cfg.auth_mode == "oauth":
            user_id = turn.activity.from_property.id
            token_key = f"{normalize_bot_id(bot_raw)}|{user_id}"
            user_token = await self._resolve_user_token(token_key, cfg)
            if not user_token:
                await self._send_signin_card(turn, token_key, cfg)
                return

        try:
            reply = await self._foundry.chat(
                cfg.foundry_agent_name, conversation_id, text, user_token
            )
        except Exception:  # noqa: BLE001
            log.exception("Foundry call failed")
            await turn.send_activity(
                "Sorry, the agent backend hit an error. Please try again."
            )
            return

        # Foundry asked the user to authorize a tool (OAuth Identity Passthrough):
        # surface its consent_link as an "Open consent" card. After the user
        # authorizes, they re-send their message and the tool runs as them.
        if reply.consent_link:
            card = HeroCard(
                title="Sign in required",
                text=(
                    "This agent needs your permission to access data on your "
                    "behalf. Tap to authorize, then send your message again."
                ),
                buttons=[
                    CardAction(type="openUrl", title="Open consent", value=reply.consent_link)
                ],
            )
            await turn.send_activity(
                MessageFactory.attachment(CardFactory.hero_card(card))
            )
            return

        await turn.send_activity(reply.text or "(empty agent reply)")

    async def _resolve_user_token(self, token_key: str, cfg: AgentConfig) -> str | None:
        """Return a valid user access token, refreshing if near expiry; else None."""
        data = await self._user_tokens.get(token_key)
        if not data or not data.get("access_token"):
            return None
        if float(data.get("expires_at", 0)) - time.time() < 120:
            rt = data.get("refresh_token")
            if not rt:
                return None
            tok = await oauth.refresh_token(cfg.oauth, rt)
            if "access_token" not in tok:
                log.warning("token refresh failed: %s", tok.get("error"))
                return None
            await self._user_tokens.put(token_key, _token_to_record(tok))
            return tok["access_token"]
        return data["access_token"]

    async def _send_signin_card(
        self, turn: TurnContext, token_key: str, cfg: AgentConfig
    ) -> None:
        base = cfg.oauth.redirect_base_url.rstrip("/")
        start_url = (
            f"{base}/api/oauth/start?state={urllib.parse.quote(token_key, safe='')}"
        )
        card = HeroCard(
            title="Sign in required",
            text="Sign in to authorize this agent to access data on your behalf.",
            buttons=[CardAction(type="openUrl", title="Sign in", value=start_url)],
        )
        await turn.send_activity(MessageFactory.attachment(CardFactory.hero_card(card)))


def _token_to_record(tok: dict) -> dict:
    expires_in = float(tok.get("expires_in", 3600))
    return {
        "access_token": tok.get("access_token", ""),
        "refresh_token": tok.get("refresh_token", ""),
        "expires_at": time.time() + expires_in,
    }


def build_app() -> web.Application:
    registry = build_registry()

    async def on_error(context: TurnContext, error: Exception) -> None:
        log.exception("Adapter error: %s", error)
        await context.send_activity("The bot encountered an internal error.")

    # One CloudAdapter per bot, built lazily from the registry so a single
    # container validates/signs each bot's traffic with its own credentials.
    adapters: dict[str, CloudAdapter] = {}

    def adapter_for(cfg: AgentConfig) -> CloudAdapter:
        ad = adapters.get(cfg.key)
        if ad is None:
            auth_configuration = SimpleNamespace(
                APP_ID=cfg.bot_app_id,
                APP_PASSWORD=cfg.bot_app_password,
                APP_TYPE=cfg.bot_app_type or "SingleTenant",
                APP_TENANTID=cfg.bot_app_tenant_id,
            )
            auth = ConfigurationBotFrameworkAuthentication(
                configuration=auth_configuration
            )
            ad = CloudAdapter(auth)
            ad.on_turn_error = on_error
            adapters[cfg.key] = ad
        return ad

    store = build_store()
    user_tokens = build_user_token_store()
    foundry = FoundryClient(store)
    bot = FoundryBot(foundry, user_tokens, registry)

    async def messages(req: web.Request) -> web.Response:
        if "application/json" not in req.headers.get("Content-Type", ""):
            return web.Response(status=415)
        body = await req.json()
        activity = Activity().deserialize(body)
        bot_raw = activity.recipient.id if activity.recipient else ""
        cfg = registry.resolve(bot_raw)
        if cfg is None:
            log.warning("no agent registered for bot=%s", bot_raw)
            return web.Response(status=404)
        auth_header = req.headers.get("Authorization", "")
        try:
            await adapter_for(cfg).process_activity(auth_header, activity, bot.on_turn)
            return web.Response(status=200)
        except Exception:  # noqa: BLE001
            log.exception("process_activity failed")
            return web.Response(status=500)

    async def health(_req: web.Request) -> web.Response:
        return web.json_response(
            {"status": "ok", "agents": [a.foundry_agent_name for a in registry.all()]}
        )

    def _cfg_from_state(state: str) -> AgentConfig | None:
        bot_id = state.split("|", 1)[0]
        return registry.resolve(bot_id)

    async def oauth_start(req: web.Request) -> web.Response:
        state = req.query.get("state", "")
        cfg = _cfg_from_state(state)
        if cfg is None or cfg.oauth is None:
            return web.Response(text="Unknown or non-OAuth agent.", status=400)
        return web.HTTPFound(oauth.build_authorize_url(cfg.oauth, state))

    async def oauth_callback(req: web.Request) -> web.Response:
        if req.query.get("error"):
            return web.Response(
                text=(
                    f"Sign-in failed: {req.query.get('error')} — "
                    f"{req.query.get('error_description', '')}"
                ),
                content_type="text/html",
                status=400,
            )
        code = req.query.get("code", "")
        state = req.query.get("state", "")
        if not code or not state:
            return web.Response(
                text="Missing code or state.", content_type="text/html", status=400
            )
        cfg = _cfg_from_state(state)
        if cfg is None or cfg.oauth is None:
            return web.Response(text="Unknown or non-OAuth agent.", status=400)
        tok = await oauth.exchange_code(cfg.oauth, code)
        if "access_token" not in tok:
            return web.Response(
                text=(
                    f"Token exchange failed: {tok.get('error')} — "
                    f"{tok.get('error_description', '')}"
                ),
                content_type="text/html",
                status=400,
            )
        await user_tokens.put(urllib.parse.unquote(state), _token_to_record(tok))
        return web.Response(
            text=(
                "<html><body style='font-family:sans-serif;text-align:center;padding:40px'>"
                "<h2>Signed in!</h2><p>You can close this window and return to Teams.</p>"
                "<script>setTimeout(function(){window.close();},2000);</script>"
                "</body></html>"
            ),
            content_type="text/html",
        )

    async def on_shutdown(_app: web.Application) -> None:
        await foundry.close()
        await store.close()
        await user_tokens.close()

    app = web.Application()
    app.router.add_post("/api/messages", messages)
    app.router.add_get("/api/oauth/start", oauth_start)
    app.router.add_get("/api/oauth/callback", oauth_callback)
    app.router.add_get("/health", health)
    app.on_shutdown.append(on_shutdown)
    return app


def main() -> None:
    app = build_app()
    web.run_app(app, host="0.0.0.0", port=settings.port)


if __name__ == "__main__":
    main()
