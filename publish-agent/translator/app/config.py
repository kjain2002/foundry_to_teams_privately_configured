"""Environment-driven config for the translator container."""
import os


class Settings:
    # --- Bot Framework / Entra ---
    bot_app_id: str = os.environ["BOT_APP_ID"]
    bot_app_password: str = os.environ.get("BOT_APP_PASSWORD", "")
    bot_app_tenant_id: str = os.environ["BOT_APP_TENANT_ID"]
    # SingleTenant — Bot Framework auth uses tenanted issuer.
    bot_app_type: str = os.environ.get("BOT_APP_TYPE", "SingleTenant")

    # --- Foundry target ---
    foundry_project_endpoint: str = os.environ["FOUNDRY_PROJECT_ENDPOINT"]
    # For Prompt Agents the identifier IS the display name (no asst_xxx).
    foundry_agent_name: str = os.environ["FOUNDRY_AGENT_NAME"]

    # --- State (conversationId -> threadId) ---
    # Use Azure Table Storage; falls back to in-memory dict if unset.
    thread_table_url: str = os.environ.get("THREAD_TABLE_URL", "")
    thread_table_name: str = os.environ.get("THREAD_TABLE_NAME", "threads")

    # --- Runtime ---
    port: int = int(os.environ.get("PORT", "3978"))


settings = Settings()
