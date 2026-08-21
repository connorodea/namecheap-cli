from __future__ import annotations

import os
from collections.abc import Sequence
from decimal import Decimal, InvalidOperation
from typing import Any

import httpx

from ..models import Availability, AvailabilityResult, Price
from .base import AvailabilityProvider, ProviderConfigurationError


class GoDaddyProvider(AvailabilityProvider):
    name = "godaddy"
    max_batch_size = 1
    authoritative = True

    def __init__(
        self,
        *,
        pat: str | None = None,
        optimize_for: str = "ACCURACY",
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
        self.pat = pat or os.getenv("GODADDY_PAT")
        if not self.pat:
            raise ProviderConfigurationError("GoDaddy requires GODADDY_PAT")
        optimize_for = optimize_for.upper()
        if optimize_for not in {"SPEED", "ACCURACY"}:
            raise ProviderConfigurationError("GoDaddy optimize_for must be SPEED or ACCURACY")
        self.optimize_for = optimize_for
        self.url = "https://api.godaddy.com/v3/domains/check-availability"

    @staticmethod
    def _price(payload: dict[str, Any]) -> Price:
        prices = payload.get("prices") or []

        def is_one_year(item: object) -> bool:
            if not isinstance(item, dict) or item.get("term") != "YEAR":
                return False
            try:
                return int(item.get("period", 0)) == 1
            except (TypeError, ValueError):
                return False

        one_year = next((item for item in prices if is_one_year(item)), prices[0] if prices else None)
        if not one_year:
            return Price()

        def cents(money: object) -> float | None:
            if not isinstance(money, dict) or money.get("value") is None:
                return None
            try:
                return float(Decimal(str(money["value"])) / Decimal("100"))
            except (InvalidOperation, TypeError, ValueError):
                return None

        price = one_year.get("price") or {}
        renewal = one_year.get("renewalPrice") or {}
        return Price(
            registration=cents(price),
            renewal=cents(renewal),
            currency=price.get("currencyCode") or renewal.get("currencyCode"),
        )

    async def check(self, domains: Sequence[str]) -> list[AvailabilityResult]:
        if len(domains) != 1:
            raise ValueError("GoDaddy checks one domain per request")
        domain = domains[0].lower()
        try:
            response = await self.request(
                "GET",
                self.url,
                headers={"Authorization": f"Bearer {self.pat}"},
                params={"domain": domain, "optimizeFor": self.optimize_for},
            )
            response.raise_for_status()
            payload = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            return self.error_results([domain], f"godaddy_request_failed: {exc}")

        available = bool(payload.get("available"))
        definitive = bool(payload.get("definitive"))
        return [
            AvailabilityResult(
                domain=domain,
                status=Availability.AVAILABLE if available else Availability.TAKEN,
                provider=self.name,
                authoritative=definitive,
                price=self._price(payload),
                premium=str(payload.get("inventory", "")).upper() == "PREMIUM",
                reason=None if available else str(payload.get("inventory") or "domain_unavailable"),
                raw=payload,
            )
        ]
