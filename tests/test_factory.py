from __future__ import annotations

import pytest

from aidomains.providers.base import ProviderConfigurationError
from aidomains.providers.factory import auto_provider_name


def clear_provider_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in (
        "CLOUDFLARE_API_TOKEN",
        "CLOUDFLARE_ACCOUNT_ID",
        "NAMECHEAP_API_KEY",
        "NAMECHEAP_API_USER",
        "NAMECHEAP_USERNAME",
        "NAMECHEAP_CLIENT_IP",
        "GODADDY_PAT",
    ):
        monkeypatch.delenv(name, raising=False)


def test_auto_provider_requires_an_authoritative_configuration(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clear_provider_environment(monkeypatch)
    with pytest.raises(ProviderConfigurationError, match="No registrar provider"):
        auto_provider_name()


def test_auto_provider_prefers_cloudflare(monkeypatch: pytest.MonkeyPatch) -> None:
    clear_provider_environment(monkeypatch)
    monkeypatch.setenv("CLOUDFLARE_API_TOKEN", "token")
    monkeypatch.setenv("CLOUDFLARE_ACCOUNT_ID", "account")
    monkeypatch.setenv("GODADDY_PAT", "pat")
    assert auto_provider_name() == "cloudflare"
