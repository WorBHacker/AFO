"""The gateway: holds one adapter per provider, keeps the models table in sync, resolves a model id."""

from __future__ import annotations

import ipaddress
import logging
from typing import Any
from urllib.parse import urlsplit

from .. import privacy
from ..db import Database
from ..secrets import ANTHROPIC_API_KEY, SecretStore
from .base import CloudOff, ModelNotFound, Provider, ProviderError

log = logging.getLogger("hub.gateway")

# where each provider with a price table in this build publishes its prices (stage 20.1: «Проверить систему» sends
# the user there when the table is old); OpenRouter's come with its catalog
PRICE_PAGES = {
    "anthropic": "https://platform.claude.com/docs/en/about-claude/pricing",
    "openai": "https://developers.openai.com/api/docs/pricing",
    "gemini": "https://ai.google.dev/gemini-api/docs/pricing",
    "vertex": "https://cloud.google.com/vertex-ai/generative-ai/pricing",
    "deepseek": "https://api-docs.deepseek.com/quick_start/pricing",
}


def subscribed(model: dict[str, Any]) -> bool:
    """A model the person's own subscription pays - Claude Code, ChatGPT through Codex: for their chats here, not for
    other programs over the hub's OpenAI-like address."""
    return bool((model.get("capabilities") or {}).get("subscription"))


class Gateway:
    def __init__(self, db: Database):
        self._db = db
        self._providers: dict[str, Provider] = {}
        self._localities: dict[str, str] = {}  # (67.0) each model's place, as its provider listed it
        self.local_only = False  # (67.0) «Только локальные модели» (hub/privacy.py): read at the start, set by the API

    def register(self, provider: Provider) -> None:
        self._providers[provider.name] = provider

    @property
    def providers(self) -> list[str]:
        return sorted(self._providers)

    def provider(self, name: str) -> Provider | None:
        return self._providers.get(name)

    def _found(self, model_id: str) -> tuple[Provider, str]:
        provider_name, _, model_ref = model_id.partition("/")
        provider = self._providers.get(provider_name)
        if provider is None or not model_ref:
            raise ModelNotFound(f"no provider for model id {model_id!r}")
        return provider, model_ref

    def local(self, model_id: str) -> bool:
        """(67.0) Whether the model answers on this computer: as its provider listed it; one not listed - as its
        provider says it works, and a provider that does not say is taken for the cloud."""
        if model_id in self._localities:
            return self._localities[model_id] == "local"
        provider = self._providers.get(model_id.partition("/")[0])
        return getattr(provider, "locality", "cloud") == "local"

    def resolve(self, model_id: str) -> tuple[Provider, str]:
        """'llama-swap/coder' -> (provider, 'coder'): the model to be asked. The provider part is the name before the
        first '/'. (67.0) The gate of «Только локальные модели»: a cloud model is refused here (CloudOff), whoever
        asks it."""
        provider, model_ref = self._found(model_id)
        if self.local_only and not self.local(model_id):
            raise CloudOff(privacy.refusal(model_id))
        return provider, model_ref

    def accepts(self, model_id: str) -> frozenset[str]:
        """The answer's parameters the model takes (D39); none for an unknown one. Asks no model: past the gate."""
        try:
            provider, model_ref = self._found(model_id)
        except ModelNotFound:
            return frozenset()
        accepts = getattr(provider, "accepts", None)
        return accepts(model_ref) if accepts is not None else frozenset()

    async def sync_catalog(self, only: str | None = None) -> dict[str, int | str]:
        """Asks every provider for its models: those it lists are upserted and enabled, its other models are
        disabled (a removed API key, a model dropped from llama-swap). A provider that fails keeps its rows as
        they were, and does not stop the rest. `only`: that provider alone (a key of it saved - the settings'
        audit, Н30: every provider was asked, one after another)."""
        from ..store import disable_models_except, upsert_model

        total = 0
        errors: dict[str, str] = {}
        asked = [(n, p) for n, p in self._providers.items() if only is None or n == only]
        for name, provider in asked:  # a copy: one may be registered while this awaits
            try:
                models = await provider.list_models()
            except ProviderError as exc:
                errors[name] = exc.detail
                log.warning("catalog sync: %s failed: %s", name, exc.detail)
                continue

            def write(conn, name=name, models=models):
                for model in models:
                    upsert_model(conn, model)
                disable_models_except(conn, name, [model.id for model in models])

            await self._db.acall(write)
            self._localities.update({model.id: model.locality for model in models})
            total += len(models)
        result: dict[str, int | str] = {"synced": total, "providers": len(asked)}
        if errors:  # an adapter's words mostly start with its name already: once is enough
            result["errors"] = "; ".join(v if v.startswith(f"{k}:") else f"{k}: {v}" for k, v in errors.items())
        return result


def locality_of(url: str) -> str:
    """llama-swap on this computer is local; at another address - another machine, even the user's own - what a chat
    sends leaves this one, so it counts as the cloud for D10 (D46)."""
    host = (urlsplit(url).hostname or "").lower()
    if host == "localhost":
        return "local"
    try:
        return "local" if ipaddress.ip_address(host).is_loopback else "cloud"
    except ValueError:
        return "cloud"


def build_default_gateway(db: Database, llama_swap_url: str, secrets: SecretStore) -> Gateway:
    """The gateway: local models through llama-swap, Claude by API key (D34), Gemini, OpenAI, DeepSeek and OpenRouter
    by API key (D6), Gemini on Vertex AI by a service account's key file (stage 30), and Claude Code when its CLI is
    installed (stage 4, D8) - the chat runs those through hub/claude_code.py -, and OpenAI's on the person's ChatGPT
    subscription when its Codex is installed and signed in (2026-12-14). A provider without its key offers no models
    and makes no network call."""
    from .. import llama_config
    from ..claude_code import ClaudeCodeProvider
    from ..connections import (
        DEEPSEEK_API_KEY,
        GEMINI_API_KEY,
        OPENAI_API_KEY,
        OPENROUTER_API_KEY,
        VERTEX_ACCOUNT,
        chosen_models,
    )
    from .anthropic_provider import AnthropicProvider
    from .chatgpt_provider import ChatGptProvider
    from .cloud_openai import DeepSeekProvider, OpenRouterProvider
    from .gemini_provider import GeminiProvider
    from .openai_compat import OpenAICompatProvider
    from .openai_responses import OpenAIProvider
    from .vertex_provider import VertexProvider

    gateway = Gateway(db)
    swap = OpenAICompatProvider("llama-swap", llama_swap_url, locality=locality_of(llama_swap_url))
    if swap.locality == "local":  # its config and model files are on this computer: each model's depths (0.1.13)
        swap.efforts = llama_config.model_efforts
        swap.tools_known = llama_config.model_tools  # and whether each takes tools («Стабилизация», portion 6)
    gateway.register(swap)
    gateway.register(AnthropicProvider(lambda: secrets.get(ANTHROPIC_API_KEY)))
    gateway.register(GeminiProvider(lambda: secrets.get(GEMINI_API_KEY)))
    gateway.register(VertexProvider(lambda: secrets.get(VERTEX_ACCOUNT)))
    gateway.register(OpenAIProvider(lambda: secrets.get(OPENAI_API_KEY)))
    gateway.register(DeepSeekProvider(lambda: secrets.get(DEEPSEEK_API_KEY)))
    gateway.register(OpenRouterProvider(lambda: secrets.get(OPENROUTER_API_KEY),
                                        lambda: db.acall(lambda conn: chosen_models(conn, "openrouter"))))  # fmt: skip
    gateway.register(ClaudeCodeProvider())
    gateway.register(ChatGptProvider(db.path.parent / "codex"))
    return gateway
