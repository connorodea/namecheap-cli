from __future__ import annotations

import os
import xml.etree.ElementTree as ET
from collections.abc import Sequence
from decimal import Decimal, InvalidOperation

import httpx

from ..models import Availability, AvailabilityResult, Price
from .base import AvailabilityProvider, ProviderConfigurationError


class NamecheapProvider(AvailabilityProvider):
    name = "namecheap"
    max_batch_size = 50
    authoritative = True

    def __init__(
        self,
        *,
        api_key: str | None = None,
        api_user: str | None = None,
        username: str | None = None,
        client_ip: str | None = None,
        sandbox: bool | None = None,
        requests_per_second: float = 1.0,
        timeout: float = 30.0,
        max_retries: int = 4,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        super().__init__(
            requests_per_second=requests_per_second,
            timeout=timeout,
            max_retries=max_retries,
            client=client,
        )
        self.api_key = api_key or os.getenv("NAMECHEAP_API_KEY")
        self.api_user = api_user or os.getenv("NAMECHEAP_API_USER") or os.getenv(
            "NAMECHEAP_USERNAME"
        )
        self.username = username or os.getenv("NAMECHEAP_USERNAME") or self.api_user
        self.client_ip = client_ip or os.getenv("NAMECHEAP_CLIENT_IP")
        if sandbox is None:
            sandbox = os.getenv("NAMECHEAP_SANDBOX", "").lower() in {"1", "true", "yes"}
        self.url = (
            "https://api.sandbox.namecheap.com/xml.response"
            if sandbox
            else "https://api.namecheap.com/xml.response"
        )
        missing = [
            name
            for name, value in {
                "NAMECHEAP_API_KEY": self.api_key,
                "NAMECHEAP_API_USER": self.api_user,
                "NAMECHEAP_USERNAME": self.username,
                "NAMECHEAP_CLIENT_IP": self.client_ip,
            }.items()
            if not value
        ]
        if missing:
            raise ProviderConfigurationError(
                f"Namecheap is missing environment variable(s): {', '.join(missing)}"
            )

    @staticmethod
    def _bool(value: str | None) -> bool:
        return str(value).lower() == "true"

    @staticmethod
    def _money(value: str | None) -> float | None:
        if value in {None, "", "0", "0.0000"}:
            return None
        try:
            return float(Decimal(value))
        except (InvalidOperation, TypeError, ValueError):
            return None

    async def check(self, domains: Sequence[str]) -> list[AvailabilityResult]:
        normalized = [domain.lower() for domain in domains]
        if len(normalized) > self.max_batch_size:
            raise ValueError(f"Namecheap accepts at most {self.max_batch_size} domains per request")

        params = {
            "ApiUser": self.api_user,
            "ApiKey": self.api_key,
            "UserName": self.username,
            "Command": "namecheap.domains.check",
            "ClientIp": self.client_ip,
            "DomainList": ",".join(normalized),
        }
        try:
            response = await self.request("GET", self.url, params=params)
            response.raise_for_status()
            root = ET.fromstring(response.text)
        except (httpx.HTTPError, ET.ParseError) as exc:
            return self.error_results(normalized, f"namecheap_request_failed: {exc}")

        if root.attrib.get("Status") != "OK":
            errors = [
                (element.text or element.attrib.get("Number") or "unknown").strip()
                for element in root.findall(".//{*}Error")
            ]
            return self.error_results(normalized, f"namecheap_api_error: {'; '.join(errors)}")

        parsed: dict[str, AvailabilityResult] = {}
        for element in root.findall(".//{*}DomainCheckResult"):
            domain = str(element.attrib.get("Domain", "")).lower()
            if not domain:
                continue
            available = self._bool(element.attrib.get("Available"))
            premium = self._bool(element.attrib.get("IsPremiumName"))
            status = Availability.AVAILABLE if available else Availability.TAKEN
            if premium and not available:
                status = Availability.PREMIUM
            parsed[domain] = AvailabilityResult(
                domain=domain,
                status=status,
                provider=self.name,
                authoritative=True,
                premium=premium,
                price=Price(
                    registration=self._money(element.attrib.get("PremiumRegistrationPrice")),
                    renewal=self._money(element.attrib.get("PremiumRenewalPrice")),
                    currency="USD",
                ),
                reason=element.attrib.get("Description") or None,
                raw=dict(element.attrib),
            )

        return [
            parsed.get(domain)
            or AvailabilityResult(
                domain=domain,
                status=Availability.UNKNOWN,
                provider=self.name,
                authoritative=False,
                reason="domain_omitted_from_namecheap_response",
            )
            for domain in normalized
        ]
