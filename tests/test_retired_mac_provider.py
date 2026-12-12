from unittest.mock import Mock

import pytest

from app.engines.router import EngineRouter, PROVIDER_MAP


def test_mac_profile_is_not_selectable_but_other_deepseek_routes_remain():
    assert "ollama-mac" not in PROVIDER_MAP
    assert PROVIDER_MAP["local-llama"].kind == "local"
    assert set(PROVIDER_MAP["deepseek"].suggested_models) == {"deepseek-flash", "deepseek-v4-pro"}


@pytest.mark.parametrize("arguments", [
    {}, {"role": "aux"}, {"override_provider": "ollama-mac"}, {"pinned_provider": "ollama-mac"},
])
def test_stale_mac_selection_never_routes_to_cloud(arguments):
    store = Mock()
    store.load.return_value = {"model": {"main_provider": "ollama-mac", "aux_provider": "ollama-mac"},
                               "openrouter_api_key": "fake"}
    router = EngineRouter(store)
    with pytest.raises(ValueError, match="Mac отключён"):
        router.resolve_target(**arguments)
    with pytest.raises(ValueError, match="Mac отключён"):
        router.build_engine("ollama-mac")
    assert router.resolve_target(override_provider="local-llama", override_model="deepseek-r1:1.5b") == (
        "local-llama", "deepseek-r1:1.5b")
    assert router.resolve_fallback_targets("local-llama", "example", {
        "model": {"fallback_chain": ["ollama-mac::deepseek-r1:1.5b"]},
    }) == []
