from __future__ import annotations

import os
from dataclasses import dataclass

from .base import AvailabilityProvider, ProviderConfigurationError
from .cloudflare import CloudflareProvider
from .godaddy import GoDaddyProvider
from .namecheap import NamecheapProvider
from .rdap import RDAPProvider


@dataclass(frozen=True, slots=True)
class ProviderStatus:
    name: str
    configured: bool
    authoritative: bool
    batch_size: int
    missing: tuple[str, ...]


def provider_statuses() -> list[ProviderStatus]:
    definitions = [
        (
            "cloudflare",
            True,
            CloudflareProvider.max_batch_size,
            ("CLOUDFLARE_API_TOKEN", "CLOUDFLARE_ACCOUNT_ID"),
        ),
        (
            "namecheap",
            True,
            NamecheapProvider.max_batch_size,
            (
                "NAMECHEAP_API_KEY",
                "NAMECHEAP_API_USER",
                "NAMECHEAP_USERNAME",
                "NAMECHEAP_CLIENT_IP",
            ),
        ),
        ("godaddy", True, GoDaddyProvider.max_batch_size, ("GODADDY_PAT",)),
        ("rdap", False, RDAPProvider.max_batch_size, ()),
    ]
    statuses: list[ProviderStatus] = []
    for name, authoritative, batch_size, required in definitions:
        missing = tuple(variable for variable in required if not os.getenv(variable))
        # NAMECHEAP_API_USER and NAMECHEAP_USERNAME can substitute for each other.
        if name == "namecheap":
            username = os.getenv("NAMECHEAP_USERNAME") or os.getenv("NAMECHEAP_API_USER")
            missing = tuple(
                variable
                for variable in ("NAMECHEAP_API_KEY", "NAMECHEAP_CLIENT_IP")
                if not os.getenv(variable)
            )
            if not username:
                missing += ("NAMECHEAP_USERNAME or NAMECHEAP_API_USER",)
        statuses.append(
            ProviderStatus(
                name=name,
                configured=not missing,
                authoritative=authoritative,
                batch_size=batch_size,
                missing=missing,
            )
        )
    return statuses


def auto_provider_name() -> str:
    for status in provider_statuses():
        if status.name != "rdap" and status.configured:
            return status.name
    raise ProviderConfigurationError(
        "No registrar provider is configured. Add Cloudflare, Namecheap, or GoDaddy "
        "credentials; use --dry-run for local ranking; or select --provider rdap "
        "explicitly for a low-volume preliminary check."
    )


def create_provider(
    name: str,
    *,
    requests_per_second: float | None = None,
    timeout: float = 25.0,
    max_retries: int = 4,
) -> AvailabilityProvider:
    normalized = name.strip().lower()
    if normalized == "auto":
        normalized = auto_provider_name()

    defaults = {
        "cloudflare": 2.0,
        "namecheap": 1.0,
        "godaddy": 2.0,
        "rdap": 0.5,
    }
    if normalized not in defaults:
        raise ProviderConfigurationError(
            f"Unknown provider {name!r}; choose auto, cloudflare, namecheap, godaddy, or rdap"
        )
    rps = defaults[normalized] if requests_per_second is None else requests_per_second

    if normalized == "cloudflare":
        return CloudflareProvider(
            requests_per_second=rps,
            timeout=timeout,
            max_retries=max_retries,
        )
    if normalized == "namecheap":
        return NamecheapProvider(
            requests_per_second=rps,
            timeout=timeout,
            max_retries=max_retries,
        )
    if normalized == "godaddy":
        return GoDaddyProvider(
            requests_per_second=rps,
            timeout=timeout,
            max_retries=max_retries,
        )
    return RDAPProvider(
        requests_per_second=rps,
        timeout=timeout,
        max_retries=max_retries,
    )
