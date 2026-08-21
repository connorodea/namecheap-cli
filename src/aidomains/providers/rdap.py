from __future__ import annotations

import asyncio
from collections.abc import Sequence
from typing import Any

import httpx

from ..models import Availability, AvailabilityResult
from .base import AvailabilityProvider


class RDAPProvider(AvailabilityProvider):
    """Credential-free preliminary checks using registry RDAP services.

    A 404 means no RDAP registration object was found. It does *not* prove that
    a registrar will sell the name, so the result is ``possibly_available``.
    """

    name = "rdap"
    max_batch_size = 1
    authoritative = False
    bootstrap_url = "https://data.iana.org/rdap/dns.json"
    fallback_endpoints = {
        "com": "https://rdap.verisign.com/com/v1/",
        "dev": "https://pubapi.registry.google/rdap/",
        "org": "https://rdap.publicinterestregistry.org/rdap/",
    }

    def __init__(
        self,
        *,
        requests_per_second: float = 0.5,
        timeout: float = 20.0,
        max_retries: int = 3,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        super().__init__(
            requests_per_second=requests_per_second,
            timeout=timeout,
            max_retries=max_retries,
            client=client,
        )
        self._endpoints: dict[str, str] = dict(self.fallback_endpoints)
        self._bootstrap_loaded = False
        self._bootstrap_lock = asyncio.Lock()

    async def _load_bootstrap(self) -> None:
        if self._bootstrap_loaded:
            return
        async with self._bootstrap_lock:
            if self._bootstrap_loaded:
                return
            try:
                response = await self.request("GET", self.bootstrap_url)
                response.raise_for_status()
                payload: dict[str, Any] = response.json()
                for service in payload.get("services", []):
                    if not isinstance(service, list) or len(service) != 2:
                        continue
                    tlds, urls = service
                    https_urls = [url for url in urls if str(url).startswith("https://")]
                    if not https_urls:
                        continue
                    for tld in tlds:
                        self._endpoints[str(tld).lower()] = str(https_urls[0])
            except (httpx.HTTPError, ValueError, TypeError):
                # The three requested TLDs have current fallback endpoints.
                pass
            finally:
                self._bootstrap_loaded = True

    async def check(self, domains: Sequence[str]) -> list[AvailabilityResult]:
        if len(domains) != 1:
            raise ValueError("RDAP checks one domain per request")
        domain = domains[0].lower()
        tld = domain.rsplit(".", 1)[-1]
        if tld not in self._endpoints:
            await self._load_bootstrap()
        base = self._endpoints.get(tld)
        if not base:
            return [
                AvailabilityResult(
                    domain=domain,
                    status=Availability.UNSUPPORTED,
                    provider=self.name,
                    authoritative=False,
                    reason=f"no_rdap_endpoint_for_tld:{tld}",
                )
            ]

        url = f"{base.rstrip('/')}/domain/{domain}"
        try:
            response = await self.request(
                "GET",
                url,
                headers={"Accept": "application/rdap+json, application/json"},
            )
        except Exception as exc:  # request helper already limits retryable failures
            return self.error_results([domain], f"rdap_request_failed: {exc}")

        if response.status_code == 200:
            return [
                AvailabilityResult(
                    domain=domain,
                    status=Availability.TAKEN,
                    provider=self.name,
                    authoritative=True,
                    reason="rdap_registration_object_exists",
                )
            ]
        if response.status_code == 404:
            return [
                AvailabilityResult(
                    domain=domain,
                    status=Availability.POSSIBLY_AVAILABLE,
                    provider=self.name,
                    authoritative=False,
                    reason="rdap_not_found_verify_with_registrar",
                )
            ]
        if response.status_code in {400, 422}:
            status = Availability.UNKNOWN
        elif response.status_code in {401, 403}:
            status = Availability.ERROR
        elif response.status_code == 429 or response.status_code >= 500:
            status = Availability.ERROR
        else:
            status = Availability.UNKNOWN
        return [
            AvailabilityResult(
                domain=domain,
                status=status,
                provider=self.name,
                authoritative=False,
                reason=f"rdap_http_{response.status_code}",
            )
        ]
