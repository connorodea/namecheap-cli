from __future__ import annotations

import os
from collections.abc import Sequence
from decimal import Decimal, InvalidOperation

import httpx

from ..models import Availability, AvailabilityResult, Price
from .base import AvailabilityProvider, ProviderConfigurationError


class CloudflareProvider(AvailabilityProvider):
    """Authoritative batch checks through Cloudflare Registrar's API."""

    name = "cloudflare"
    max_batch_size = 20
    authoritative = True

    def __init__(
        self,
        *,
        api_token: str | None = None,
        account_id: str | None = None,
        requests_per_second: float = 2.0,
        timeout: float = 25.0,
        max_retries: int = 4,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        super().__init__(
            requests_per_second=requests_per_second,
            timeout=timeout,
            max_retries=max_retries,
            client=client,
        )
        self.api_token = api_token or os.getenv("CLOUDFLARE_API_TOKEN")
        self.account_id = account_id or os.getenv("CLOUDFLARE_ACCOUNT_ID")
        if not self.api_token or not self.account_id:
            raise ProviderConfigurationError(
                "Cloudflare requires CLOUDFLARE_API_TOKEN and CLOUDFLARE_ACCOUNT_ID"
            )
        self.url = (
            "https://api.cloudflare.com/client/v4/accounts/"
            f"{self.account_id}/registrar/domain-check"
        )

    @staticmethod
    def _money(value: object) -> float | None:
        if value is None:
            return None
        try:
            return float(Decimal(str(value)))
        except (InvalidOperation, TypeError, ValueError):
            return None

    async def check(self, domains: Sequence[str]) -> list[AvailabilityResult]:
        normalized = [domain.lower() for domain in domains]
        if len(normalized) > self.max_batch_size:
            raise ValueError(f"Cloudflare accepts at most {self.max_batch_size} domains per request")
        try:
            response = await self.request(
                "POST",
                self.url,
                headers={
                    "Authorization": f"Bearer {self.api_token}",
                    "Content-Type": "application/json",
                },
                json={"domains": normalized},
            )
            response.raise_for_status()
            payload = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            return self.error_results(normalized, f"cloudflare_request_failed: {exc}")

        if not payload.get("success"):
            errors = payload.get("errors") or []
            message = "; ".join(str(item.get("message", item)) for item in errors)
            return self.error_results(normalized, f"cloudflare_api_error: {message or 'unknown'}")

        parsed: dict[str, AvailabilityResult] = {}
        for item in payload.get("result", {}).get("domains", []):
            domain = str(item.get("name", "")).lower()
            if not domain:
                continue
            registrable = bool(item.get("registrable"))
            reason = item.get("reason")
            tier = str(item.get("tier") or "standard")
            premium = tier == "premium" or reason == "domain_premium"
            pricing = item.get("pricing") or {}
            price = Price(
                registration=self._money(pricing.get("registration_cost")),
                renewal=self._money(pricing.get("renewal_cost")),
                currency=pricing.get("currency"),
            )
            if registrable:
                status = Availability.AVAILABLE
            elif reason == "domain_premium":
                status = Availability.PREMIUM
            elif reason in {"extension_not_supported", "extension_not_supported_via_api"}:
                status = Availability.UNSUPPORTED
            elif reason == "extension_disallows_registration":
                status = Availability.RESERVED
            elif reason == "domain_unavailable":
                status = Availability.TAKEN
            else:
                status = Availability.UNKNOWN

            parsed[domain] = AvailabilityResult(
                domain=domain,
                status=status,
                provider=self.name,
                authoritative=True,
                price=price,
                premium=premium,
                reason=str(reason) if reason else None,
                raw=item,
            )

        return [
            parsed.get(domain)
            or AvailabilityResult(
                domain=domain,
                status=Availability.UNKNOWN,
                provider=self.name,
                authoritative=False,
                reason="domain_omitted_from_cloudflare_response",
            )
            for domain in normalized
        ]
