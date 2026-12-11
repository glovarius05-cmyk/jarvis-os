"""Hybrid engine router: OpenRouter, Local Llama (Ollama), Gemini API, Codex CLI, Antigravity CLI.

Resolves which provider/model executes a chat turn or background job, and discovers
available local Llama models from Ollama / OpenAI-compatible localhost servers.
"""

from __future__ import annotations

import asyncio
import re
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, AsyncIterator

import httpx

from app.brain.vault import VaultManager
from app.config import SettingsStore
from app.engines.api_engine import GeminiApiEngine, OpenAICompatEngine
from app.engines.base import EngineEvent, EngineProtocol, EngineRequest
from app.engines.data_boundary import PUBLIC_TEXT_CONSENSUS, is_nvidia_consensus_target, is_public_text_provider
from app.engines.cli_adapters import AntigravityCliEngine, CodexCliEngine, find_cli_binary

if TYPE_CHECKING:
    from app.hub.gateway import MCPHubGateway


@dataclass(frozen=True)
class ProviderSpec:
    id: str
    label: str
    kind: str  # "api" | "local" | "cli"
    default_model: str
    suggested_models: tuple[str, ...]
    key_field: str = ""
    cli_binary: str = ""
    phase2_cli: bool = False


MAC_OLLAMA_BASE_URL = "http://127.0.0.1:11435/v1"
MAC_OLLAMA_MODEL = "deepseek-r1:1.5b"


OPENROUTER_QWEN_FLASH = "qwen/qwen3.8-flash"


PROVIDER_SPECS: tuple[ProviderSpec, ...] = (
    ProviderSpec(
        id="openrouter",
        label="OpenRouter",
        kind="api",
        default_model="baidu/ernie-5.5-flash-preview:free",
        suggested_models=(
            "baidu/ernie-5.5-flash-preview:free",
            "deepseek/deepseek-r1:free",
            "qwen/qwen-2.5-7b-instruct:free",
            "nvidia/nemotron-3-ultra-550b-a55b:free",
            "nvidia/nemotron-3.5-lightning:free",
            OPENROUTER_QWEN_FLASH,
            "google/gemma-4-31b-it:free",
            "google/gemma-4-26b-a4b-it:free",
            "cohere/north-mini-code:free",
            "meta-llama/llama-3.3-70b-instruct:free",
        ),
        key_field="openrouter_api_key",
    ),
    ProviderSpec(
        id="local-llama",
        label="Local Llama (Ollama / LM Studio)",
        kind="local",
        default_model="hf.co/gguf/Qwen3.5-2B-GGUF:Q4_K_M",
        suggested_models=(
            "hf.co/gguf/Qwen3.5-2B-GGUF:Q4_K_M",
            "qwen2.5:7b",
            "qwen2.5:14b",
            "qwen2.5-coder:7b",
            "qwen2.5-coder:14b",
            "deepseek-r1:7b",
            "deepseek-r1:8b",
            "deepseek-r1:14b",
            "llama3.1:8b",
            "llama3.2:3b",
        ),
    ),
    ProviderSpec(
        id="ollama-mac",
        label="DeepSeek на Mac (Ollama)",
        kind="local",
        default_model=MAC_OLLAMA_MODEL,
        suggested_models=(MAC_OLLAMA_MODEL,),
    ),
    ProviderSpec(
        id="gemini-api",
        label="Google Gemini (API)",
        kind="api",
        default_model="gemini-3.8-flash",
        suggested_models=(
            "gemini-3.8-flash",
            "gemini-3.5-flash-lite",
        ),
        key_field="gemini_api_key",
    ),
    ProviderSpec(
        id="openai",
        label="OpenAI (ChatGPT / GPT-4o / Codex API)",
        kind="api",
        default_model="gpt-6.1-sol",
        suggested_models=(
            "gpt-6.1-sol",
            "gpt-6.1-terra",
            "gpt-6.1-luna",
            "6.1-solo",
            "6.1-terra",
            "6.1-luna",
            "gpt-4o",
            "gpt-4o-mini",
            "o3-mini",
        ),
        key_field="openai_api_key",
    ),
    ProviderSpec(
        id="perplexity",
        label="Perplexity AI (Sonar / Web Search)",
        kind="api",
        default_model="sonar",
        suggested_models=(
            "sonar",
            "sonar-pro",
            "sonar-reasoning",
            "sonar-reasoning-pro",
        ),
        key_field="perplexity_api_key",
    ),
    ProviderSpec(
        id="deepseek",
        label="DeepSeek API",
        kind="api",
        default_model="deepseek-flash",
        suggested_models=(
            "deepseek-flash",
            "deepseek-v4-pro",
        ),
        key_field="deepseek_api_key",
    ),
    ProviderSpec(
        id="moonshot",
        label="Kimi / Moonshot AI",
        kind="api",
        default_model="moonshot-v1-auto",
        suggested_models=(
            "moonshot-v1-auto",
            "moonshot-v1-32k",
            "moonshot-v1-128k",
            "moonshot-v1-8k",
            "kimi-latest",
        ),
        key_field="moonshot_api_key",
    ),
    ProviderSpec(
        id="dashscope",
        label="Qwen / Alibaba DashScope",
        kind="api",
        default_model="qwen-plus",
        suggested_models=(
            "qwen-plus",
            "qwen-max",
            "qwen-turbo",
            "qwen2.5-72b-instruct",
            "qwen2.5-coder-32b-instruct",
            "qwen2.5-coder-7b-instruct",
        ),
        key_field="dashscope_api_key",
    ),
    ProviderSpec(
        id="codex-cli",
        label="ChatGPT via Codex CLI (Subscription)",
        kind="cli",
        default_model="gpt-6-luna",
        suggested_models=(
            "gpt-6-luna",
        ),
        cli_binary="codex",
        phase2_cli=False,
    ),
    ProviderSpec(
        id="antigravity-cli",
        label="Gemini via Antigravity CLI (Subscription)",
        kind="cli",
        default_model="gemini-3.8-flash-high",
        suggested_models=(
            "gemini-3.8-flash-high",
            "gemini-3.8-flash-medium",
            "gemini-3.8-flash-low",
            "claude-sonnet-4-6",
            "claude-opus-4-6-thinking",
            "gpt-oss-120b-medium",
            "agy-default",
        ),
        cli_binary="agy",
        phase2_cli=False,
    ),
)

PROVIDER_MAP: dict[str, ProviderSpec] = {p.id: p for p in PROVIDER_SPECS}


class BudgetEnforcedEngine:
    """Wraps any EngineProtocol with mandatory pre-call budget reservation and reconciliation."""

    def __init__(self, inner: EngineProtocol, usage: Any) -> None:
        self._inner = inner
        self._usage = usage

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner, name)

    async def stream(self, request: EngineRequest) -> AsyncIterator[EngineEvent]:
        from app.runtime.usage import estimate_cost_usd

        limits = self._usage.get_extended_budget_limits()
        max_iters = limits.get("max_tool_iterations")
        if max_iters is not None and int(max_iters) > 0:
            request.max_tool_rounds = min(request.max_tool_rounds, int(max_iters))

        pricing = self._usage.get_pricing(request.provider, request.model)
        est_cost = estimate_cost_usd(
            request.provider,
            request.model,
            1000,
            500,
            pricing_override=pricing,
        )
        ok, reason, res_id = self._usage.reserve_budget(
            estimated_cost_usd=est_cost,
            brain=request.brain,
            provider=request.provider,
            model=request.model,
            task_id=request.session_id,
            agent_id=request.brain,
        )
        if not ok:
            yield EngineEvent(type="error", content=f"Budget limit exceeded: {reason}")
            return

        in_tok = 0
        out_tok = 0
        actual_cost: float | None = None
        saw_usage = False
        has_error = False
        max_dur = limits.get("max_task_duration_s")
        deadline = (asyncio.get_running_loop().time() + float(max_dur)) if max_dur and float(max_dur) > 0 else None

        try:
            async for ev in self._inner.stream(request):
                if deadline is not None and asyncio.get_running_loop().time() > deadline:
                    has_error = True
                    yield EngineEvent(type="error", content=f"Task exceeded max_task_duration_s ({max_dur}s)")
                    break
                if ev.usage:
                    saw_usage = True
                    in_tok = int(ev.usage.get("input_tokens") or in_tok)
                    out_tok = int(ev.usage.get("output_tokens") or out_tok)
                    if "cost_usd" in ev.usage and ev.usage["cost_usd"] is not None:
                        actual_cost = float(ev.usage["cost_usd"])
                if ev.type == "error":
                    has_error = True
                yield ev
        finally:
            if has_error and not saw_usage:
                self._usage.release_reservation(res_id)
            else:
                is_est = actual_cost is None
                self._usage.reconcile_reservation(
                    res_id,
                    input_tokens=in_tok if saw_usage else 0,
                    output_tokens=out_tok if saw_usage else 0,
                    actual_cost_usd=actual_cost if actual_cost is not None else (0.0 if not saw_usage else None),
                    is_estimated=is_est,
                )


class EngineRouter:
    """Selects and instantiates the right engine for a chat session or background task."""

    def __init__(
        self,
        settings: SettingsStore,
        vaults: VaultManager | None = None,
        hub: "MCPHubGateway | None" = None,
    ) -> None:
        self._settings = settings
        self._vaults = vaults
        self._hub = hub
        self._telemetry: Any = None
        self._usage: Any = None

    def set_telemetry(self, telemetry: Any) -> None:
        self._telemetry = telemetry

    def set_usage(self, usage: Any) -> None:
        self._usage = usage

    def resolve_target(
        self,
        *,
        override_provider: str = "",
        override_model: str = "",
        pinned_provider: str = "",
        pinned_model: str = "",
        role: str = "main",
    ) -> tuple[str, str]:
        cfg = self._settings.load()
        model_cfg = cfg.get("model") or {}

        if role == "aux":
            aux_p = str(model_cfg.get("aux_provider") or "local-llama").strip()
            aux_m = str(model_cfg.get("aux_model") or "llama3.1:8b").strip()
            if aux_p in PROVIDER_MAP:
                spec = PROVIDER_MAP[aux_p]
                if spec.kind == "api" and spec.key_field and not str(cfg.get(spec.key_field) or "").strip():
                    main_p = str(model_cfg.get("main_provider") or "openrouter").strip()
                    main_spec = PROVIDER_MAP.get(main_p)
                    if main_spec and (main_spec.kind != "api" or not main_spec.key_field or bool(str(cfg.get(main_spec.key_field) or "").strip())):
                        aux_p = main_p
                        aux_m = str(model_cfg.get("main_model") or "").strip()
            default_provider = aux_p
            default_model = aux_m
        else:
            main_p = str(model_cfg.get("main_provider") or "openrouter").strip()
            main_m = str(model_cfg.get("main_model") or "openrouter/auto").strip()
            if main_p == "openrouter" and not str(cfg.get("openrouter_api_key") or "").strip():
                if str(cfg.get("gemini_api_key") or "").strip():
                    main_p = "gemini-api"
                    main_m = self._default_model_for("gemini-api", cfg)
                elif str(cfg.get("openai_api_key") or "").strip():
                    main_p = "openai"
                    main_m = self._default_model_for("openai", cfg)
                elif str(cfg.get("deepseek_api_key") or "").strip():
                    main_p = "deepseek"
                    main_m = self._default_model_for("deepseek", cfg)
            default_provider = main_p
            default_model = main_m

        provider = (override_provider or pinned_provider or default_provider).strip()
        if provider not in PROVIDER_MAP:
            provider = "openrouter"

        if override_model:
            model = override_model.strip()
        elif override_provider and override_provider != default_provider:
            model = self._default_model_for(provider, cfg)
        elif pinned_model:
            model = pinned_model.strip()
        elif pinned_provider and pinned_provider != default_provider:
            model = self._default_model_for(provider, cfg)
        else:
            model = default_model or self._default_model_for(provider, cfg)

        return provider, model

    @property
    def settings(self) -> SettingsStore:
        return self._settings

    def resolve_secondary_target(self, primary_provider: str, cfg: dict[str, Any] | None = None) -> tuple[str, str]:
        c = cfg or self._settings.load()
        for candidate in ("gemini-api", "openai"):
            if candidate != primary_provider and c.get(PROVIDER_MAP[candidate].key_field):
                return candidate, self._default_model_for(candidate, c)
        if primary_provider != "local-llama" and c.get("local_llama"):
            return "local-llama", self._default_model_for("local-llama", c)
        if primary_provider == "gemini-api":
            return "gemini-api", "gemini-3.5-flash-lite"
        return "local-llama", self._default_model_for("local-llama", c)

    def validate_consensus_pair(
        self,
        primary: tuple[str, str],
        secondary: tuple[str, str],
        *,
        mode: str = "consensus",
    ) -> None:
        if any(
            is_public_text_provider(p) and not (mode == "consensus" and is_nvidia_consensus_target(p, m))
            for p, m in (primary, secondary)
        ):
            raise ValueError(PUBLIC_TEXT_CONSENSUS)
        if primary == secondary:
            raise ValueError("Choose two different models for Consensus.")
        cfg = self._settings.load()
        for provider, model in (primary, secondary):
            spec = PROVIDER_MAP.get(provider)
            if not spec or spec.kind == "cli":
                raise ValueError("Consensus model selection supports API and local models, not CLI agents.")
            if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:/@+\-]{0,199}", model):
                raise ValueError("Choose valid model names for Consensus.")
            if spec.kind == "api" and spec.key_field and not cfg.get(spec.key_field):
                raise ValueError(f"Provider {provider} is not connected.")

    def _default_model_for(self, provider: str, cfg: dict[str, Any]) -> str:
        if provider == "local-llama":
            return str((cfg.get("local_llama") or {}).get("model") or "llama3.1:8b")
        return PROVIDER_MAP[provider].default_model

    def resolve_fallback_targets(
        self,
        primary_provider: str,
        primary_model: str,
        cfg: dict[str, Any] | None = None,
    ) -> list[tuple[str, str]]:
        """Resolve ordered fallback (provider, model) pairs from model.fallback_chain."""
        c = cfg or self._settings.load()
        raw_chain = (c.get("model") or {}).get("fallback_chain") or []
        targets: list[tuple[str, str]] = []
        seen: set[tuple[str, str]] = {(primary_provider, primary_model)}
        for entry in raw_chain:
            if isinstance(entry, dict):
                prov = str(entry.get("provider") or "").strip()
                mdl = str(entry.get("model") or "").strip()
            else:
                item = str(entry or "").strip()
                if not item:
                    continue
                if "::" in item:
                    prov, mdl = item.split("::", 1)
                    prov, mdl = prov.strip(), mdl.strip()
                else:
                    prov, mdl = item, ""
            if prov not in PROVIDER_MAP or is_public_text_provider(prov):
                continue
            spec = PROVIDER_MAP[prov]
            if spec.kind == "api" and spec.key_field and not str(c.get(spec.key_field) or "").strip():
                continue
            resolved_model = mdl or self._default_model_for(prov, c)
            pair = (prov, resolved_model)
            if pair not in seen:
                seen.add(pair)
                targets.append(pair)
        return targets

    def build_engine(
        self,
        provider: str,
        *,
        brain: str = "",
        run_mode: str = "full",
        model: str = "",
        allow_fallback: bool = True,
        _wrap_budget: bool = True,
        consensus_peer: tuple[str, str] | None = None,
    ) -> EngineProtocol:
        if getattr(self, "_engine_override", None) is not None:
            eng = self._engine_override
            if _wrap_budget and self._usage is not None and not isinstance(eng, BudgetEnforcedEngine):
                return BudgetEnforcedEngine(eng, self._usage)
            return eng
        eng = self._build_engine_inner(
            provider,
            brain=brain,
            run_mode=run_mode,
            model=model,
            allow_fallback=allow_fallback,
            consensus_peer=consensus_peer,
        )
        from app.engines.fallback import FallbackEngine

        if _wrap_budget and self._usage is not None and not isinstance(eng, (BudgetEnforcedEngine, FallbackEngine)):
            return BudgetEnforcedEngine(eng, self._usage)
        return eng

    def resolve_orchestrator_models(self) -> tuple[tuple[str, str], tuple[str, str]]:
        """Pin planner/worker and escalations to the two explicitly disclosed cloud providers."""
        cfg = self._settings.load()
        if not str(cfg.get("gemini_api_key") or "").strip() or not str(cfg.get("deepseek_api_key") or "").strip():
            raise ValueError("Для Оркестратора подключите Gemini API и DeepSeek API в разделе «Модели».")
        return ("gemini-api", "gemini-3.5-flash-lite"), ("deepseek", "deepseek-v4-pro")

    def build_luna_voice_engine(self) -> EngineProtocol:
        """Explicit subscription-backed voice conversation, without CLI/MCP tool context."""
        engine = getattr(self, "_engine_override", None) or CodexCliEngine(
            binary="codex", hub_url="", hub_token="", cwd=Path("/"),
            run_mode="suggest", conversation_only=True,
        )
        if self._usage is not None and not isinstance(engine, BudgetEnforcedEngine):
            return BudgetEnforcedEngine(engine, self._usage)
        return engine

    def _build_engine_inner(
        self,
        provider: str,
        *,
        brain: str = "",
        run_mode: str = "full",
        model: str = "",
        allow_fallback: bool = True,
        consensus_peer: tuple[str, str] | None = None,
    ) -> EngineProtocol:
        cfg = self._settings.load()

        if consensus_peer is not None:
            if run_mode not in {"consensus", "debate"}:
                raise ValueError("The model pair is only available in Consensus or Debate mode.")
            self.validate_consensus_pair((provider, model), consensus_peer, mode=run_mode)

        if provider == "ollama-mac" and consensus_peer is None:
            return OpenAICompatEngine(provider_id=provider, base_url=MAC_OLLAMA_BASE_URL,
                                      timeout_seconds=120.0, transport=httpx.AsyncHTTPTransport(trust_env=False))

        if run_mode == "orchestrator":
            from app.engines.orchestrator import OrchestratorEngine

            worker, strong = self.resolve_orchestrator_models()
            return OrchestratorEngine(
                router=self, primary_provider=strong[0], primary_model=strong[1],
                worker_provider=worker[0], worker_model=worker[1],
            )

        if allow_fallback and run_mode not in {"consensus", "debate"} and not is_public_text_provider(provider):
            prim_m = model or self._default_model_for(provider, cfg)
            fallbacks = self.resolve_fallback_targets(provider, prim_m, cfg)
            if fallbacks:
                from app.engines.fallback import FallbackEngine

                primary_engine = self.build_engine(
                    provider,
                    brain=brain,
                    run_mode=run_mode,
                    model=prim_m,
                    allow_fallback=False,
                    _wrap_budget=True,
                )
                return FallbackEngine(
                    primary_engine=primary_engine,
                    primary_provider=provider,
                    primary_model=prim_m,
                    fallback_targets=fallbacks,
                    router=self,
                    brain=brain,
                    run_mode=run_mode,
                    telemetry=self._telemetry,
                )

        if run_mode in {"consensus", "debate"}:
            from app.engines.consensus import ConsensusEngine
            sec_p, sec_m = consensus_peer or self.resolve_secondary_target(provider, cfg)
            prim_m = model or self._default_model_for(provider, cfg)
            return ConsensusEngine(
                primary_provider=provider,
                primary_model=prim_m,
                secondary_provider=sec_p,
                secondary_model=sec_m,
                router=self,
                mode=run_mode,
                explicit_pair=consensus_peer is not None,
            )

        if provider == "openrouter":
            key = str(cfg.get("openrouter_api_key") or "").strip()
            if not key:
                raise ValueError("OpenRouter API key is not configured yet. Add it on the Models page.")
            return OpenAICompatEngine(
                provider_id="openrouter",
                base_url="https://openrouter.ai/api/v1",
                api_key=key,
                extra_headers={
                    "HTTP-Referer": "http://localhost:7777",
                    "X-Title": "Jarvis OS",
                },
            )

        if provider == "local-llama":
            local_cfg = cfg.get("local_llama") or {}
            base_url = str(local_cfg.get("base_url") or "http://127.0.0.1:11434/v1").strip()
            num_ctx = int(local_cfg.get("num_ctx") or 16384)
            return OpenAICompatEngine(
                provider_id="local-llama",
                base_url=base_url,
                api_key="local-llama",
                num_ctx=num_ctx,
            )

        if provider == "gemini-api":
            key = str(cfg.get("gemini_api_key") or "").strip()
            if not key:
                raise ValueError("Google Gemini API key is not configured yet. Add it on the Models page.")
            return GeminiApiEngine(api_key=key)

        if provider == "openai":
            key = str(cfg.get("openai_api_key") or "").strip()
            if not key:
                raise ValueError("OpenAI API key is not configured yet. Add it on the Models page.")
            return OpenAICompatEngine(
                provider_id="openai",
                base_url="https://api.openai.com/v1",
                api_key=key,
            )

        if provider == "perplexity":
            key = str(cfg.get("perplexity_api_key") or "").strip()
            if not key:
                raise ValueError("Perplexity API key is not configured yet. Add it on the Models page.")
            return OpenAICompatEngine(
                provider_id="perplexity",
                base_url="https://api.perplexity.ai",
                api_key=key,
            )

        if provider == "deepseek":
            key = str(cfg.get("deepseek_api_key") or "").strip()
            if not key:
                raise ValueError("DeepSeek API key is not configured yet. Add it on the Models page.")
            return OpenAICompatEngine(
                provider_id="deepseek",
                base_url="https://api.deepseek.com",
                api_key=key,
            )

        if provider == "moonshot":
            key = str(cfg.get("moonshot_api_key") or "").strip()
            if not key:
                raise ValueError("Moonshot (Kimi) API key is not configured yet. Add it on the Models page.")
            return OpenAICompatEngine(
                provider_id="moonshot",
                base_url="https://api.moonshot.cn/v1",
                api_key=key,
            )

        if provider == "dashscope":
            key = str(cfg.get("dashscope_api_key") or "").strip()
            if not key:
                raise ValueError("Alibaba DashScope (Qwen) API key is not configured yet. Add it on the Models page.")
            return OpenAICompatEngine(
                provider_id="dashscope",
                base_url="https://dashscope-intl.aliyuncs.com/compatible-mode/v1",
                api_key=key,
            )

        if provider in {"codex-cli", "antigravity-cli"}:
            if self._hub is None or self._vaults is None:
                raise ValueError(f"CLI engine '{provider}' requires MCP Hub and VaultManager.")
            active_brain = brain or str(cfg.get("active_brain") or "Brain Default")
            cwd = self._vaults.brain_path(active_brain)
            extra_env = {}
            if provider == "codex-cli":
                openai_key = str(cfg.get("openai_api_key") or "").strip()
                if openai_key:
                    extra_env["OPENAI_API_KEY"] = openai_key
                    extra_env["CODEX_API_KEY"] = openai_key
                return CodexCliEngine(
                    binary="codex",
                    hub_url=self._hub.hub_url(),
                    hub_token=self._hub.hub_token(),
                    cwd=cwd,
                    run_mode=run_mode,
                    redact_fn=self._hub.hide_hub_token,
                    extra_env=extra_env,
                )
            return AntigravityCliEngine(
                binary="agy",
                hub_url=self._hub.hub_url(),
                hub_token=self._hub.hub_token(),
                cwd=cwd,
                run_mode=run_mode,
                redact_fn=self._hub.hide_hub_token,
                extra_env=extra_env,
                user_mcp_config_path=Path.home() / ".gemini" / "config" / "mcp_config.json",
            )

        raise ValueError(f"Unsupported provider: {provider}")

    async def discover_local_models(self, base_url: str | None = None) -> tuple[bool, list[str], str]:
        """Probe Ollama / OpenAI-compatible localhost server for installed models."""
        cfg = self._settings.load()
        target = (base_url or (cfg.get("local_llama") or {}).get("base_url") or "http://127.0.0.1:11434/v1").rstrip("/")
        try:
            async with httpx.AsyncClient(timeout=5.0) as client:
                resp = await client.get(f"{target}/models")
                if resp.status_code == 200:
                    data = resp.json()
                    ids = [str(m.get("id")) for m in (data.get("data") or []) if m.get("id")]
                    if ids:
                        return True, ids, ""
                # Fallback to Ollama native /api/tags
                ollama_root = target[:-3] if target.endswith("/v1") else target
                resp2 = await client.get(f"{ollama_root}/api/tags")
                if resp2.status_code == 200:
                    data2 = resp2.json()
                    ids2 = [str(m.get("name")) for m in (data2.get("models") or []) if m.get("name")]
                    return True, ids2, ""
                return False, [], f"HTTP {resp.status_code}"
        except Exception as exc:  # noqa: BLE001
            return False, [], str(exc)

    async def list_providers_status(self) -> list[dict[str, Any]]:
        cfg = self._settings.load()
        local_ok, local_models, local_err = await self.discover_local_models()
        result: list[dict[str, Any]] = []
        for spec in PROVIDER_SPECS:
            ready = False
            detail = ""
            models = list(spec.suggested_models)

            if spec.id == "local-llama":
                ready = local_ok
                detail = "Connected" if local_ok else (local_err or "Offline")
                all_local = list(local_models) if local_models else list(spec.suggested_models)
                configured_model = str((cfg.get("local_llama") or {}).get("model") or "").strip()
                aux_model = str((cfg.get("model") or {}).get("aux_model") or "").strip()
                for cm in (aux_model, configured_model):
                    if cm and cm not in all_local:
                        all_local.insert(0, cm)
                models = list(local_models) if local_ok else all_local
            elif spec.id == "ollama-mac":
                try:
                    async with httpx.AsyncClient(timeout=2.0, trust_env=False) as client:
                        response = await client.get(f"{MAC_OLLAMA_BASE_URL}/models")
                        response.raise_for_status()
                        ready = any(m.get("id") == MAC_OLLAMA_MODEL for m in response.json().get("data", []))
                except (httpx.HTTPError, ValueError, AttributeError, TypeError):
                    ready = False
                detail = "Mac connected" if ready else "Mac or model unavailable"
            elif spec.id == "openrouter":
                ready = bool(cfg.get(spec.key_field))
                detail = "API key configured" if ready else "API key missing"
                all_openrouter = list(spec.suggested_models)
                model_cfg = cfg.get("model") or {}
                main_provider = str(model_cfg.get("main_provider") or "").strip()
                main_model = str(model_cfg.get("main_model") or "").strip()
                if (
                    main_provider == "openrouter"
                    and main_model.endswith(":free")
                    and main_model not in all_openrouter
                ):
                    all_openrouter.insert(0, main_model)
                models = all_openrouter
            elif spec.kind == "api":
                ready = bool(cfg.get(spec.key_field))
                detail = "API key configured" if ready else "API key missing"
            elif spec.kind == "cli":
                binary_path = find_cli_binary(spec.cli_binary) if spec.cli_binary else None
                ready = False
                if binary_path and spec.id == "codex-cli":
                    proc = None
                    try:
                        proc = await asyncio.create_subprocess_exec(
                            binary_path, "login", "status",
                            stdin=asyncio.subprocess.DEVNULL,
                            stdout=asyncio.subprocess.DEVNULL,
                            stderr=asyncio.subprocess.DEVNULL,
                        )
                        ready = await asyncio.wait_for(proc.wait(), timeout=2.0) == 0
                    except (OSError, TimeoutError):
                        if proc is not None and proc.returncode is None:
                            try:
                                proc.kill()
                            except ProcessLookupError:
                                pass
                            await proc.wait()
                elif binary_path and spec.id == "antigravity-cli":
                    credentials = Path.home() / ".gemini" / "antigravity-cli" / "antigravity-oauth-token"
                    try:
                        ready = credentials.is_file() and credentials.stat().st_size > 0
                    except OSError:
                        ready = False
                detail = "CLI account connected" if ready else "Sign in to the CLI" if binary_path else f"Install '{spec.cli_binary}' CLI and sign in to enable"

            result.append(
                {
                    "id": spec.id,
                    "label": spec.label,
                    "kind": spec.kind,
                    "default_model": models[0] if models else spec.default_model,
                    "models": models,
                    "ready": ready,
                    "detail": detail,
                    "phase2_cli": spec.phase2_cli,
                }
            )
        return result
