from __future__ import annotations

import asyncio

import httpx

from aidomains.models import Availability
from aidomains.providers.cloudflare import CloudflareProvider
from aidomains.providers.godaddy import GoDaddyProvider
from aidomains.providers.namecheap import NamecheapProvider
from aidomains.providers.rdap import RDAPProvider


def run(coro):
    return asyncio.run(coro)


def test_cloudflare_provider_parses_batch_results() -> None:

    async def scenario():

        def handler(request: httpx.Request) -> httpx.Response:
            assert request.method == "POST"
            assert request.url.path.endswith("/registrar/domain-check")
            return httpx.Response(
                200,
                json={
                    "success": True,
                    "errors": [],
                    "result": {
                        "domains": [
                            {
                                "name": "proofai.com",
                                "registrable": True,
                                "tier": "standard",
                                "pricing": {
                                    "registration_cost": "8.57",
                                    "renewal_cost": "9.77",
                                    "currency": "USD",
                                },
                            },
                            {
                                "name": "example.com",
                                "registrable": False,
                                "reason": "domain_unavailable",
                            },
                            {
                                "name": "agentai.com",
                                "registrable": False,
                                "tier": "premium",
                                "reason": "domain_premium",
                            },
                        ]
                    },
                },
            )

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            provider = CloudflareProvider(
                api_token="token",
                account_id="account",
                requests_per_second=0,
                max_retries=0,
                client=client,
            )
            return await provider.check(["proofai.com", "example.com", "agentai.com"])

    results = run(scenario())
    by_domain = {result.domain: result for result in results}
    assert by_domain["proofai.com"].status is Availability.AVAILABLE
    assert by_domain["proofai.com"].price.registration == 8.57
    assert by_domain["proofai.com"].authoritative is True
    assert by_domain["example.com"].status is Availability.TAKEN
    assert by_domain["agentai.com"].status is Availability.PREMIUM
    assert by_domain["agentai.com"].premium is True


def test_namecheap_provider_parses_xml_and_premium_prices() -> None:

    async def scenario():
        xml = """<?xml version="1.0" encoding="utf-8"?>
        <ApiResponse xmlns="http://api.namecheap.com/xml.response" Status="OK">
          <Errors />
          <CommandResponse Type="namecheap.domains.check">
            <DomainCheckResult Domain="legalai.com" Available="true" ErrorNo="0"
              Description="" IsPremiumName="true"
              PremiumRegistrationPrice="1300.0000" PremiumRenewalPrice="500.0000" />
            <DomainCheckResult Domain="example.com" Available="false" ErrorNo="0"
              Description="" IsPremiumName="false"
              PremiumRegistrationPrice="0" PremiumRenewalPrice="0" />
          </CommandResponse>
        </ApiResponse>"""

        def handler(request: httpx.Request) -> httpx.Response:
            assert request.url.params["Command"] == "namecheap.domains.check"
            assert request.url.params["DomainList"] == "legalai.com,example.com"
            return httpx.Response(200, text=xml)

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            provider = NamecheapProvider(
                api_key="key",
                api_user="user",
                username="user",
                client_ip="203.0.113.10",
                requests_per_second=0,
                max_retries=0,
                client=client,
            )
            return await provider.check(["legalai.com", "example.com"])

    results = run(scenario())
    by_domain = {result.domain: result for result in results}
    assert by_domain["legalai.com"].status is Availability.AVAILABLE
    assert by_domain["legalai.com"].premium is True
    assert by_domain["legalai.com"].price.registration == 1300.0
    assert by_domain["example.com"].status is Availability.TAKEN


def test_godaddy_provider_parses_cents_and_definitive_flag() -> None:

    async def scenario():

        def handler(request: httpx.Request) -> httpx.Response:
            assert request.url.params["domain"] == "vectorai.dev"
            assert request.url.params["optimizeFor"] == "ACCURACY"
            return httpx.Response(
                200,
                json={
                    "domain": "vectorai.dev",
                    "available": True,
                    "definitive": True,
                    "inventory": "REGISTRY",
                    "prices": [
                        {
                            "term": "YEAR",
                            "period": 1,
                            "price": {"currencyCode": "USD", "value": 1199},
                            "renewalPrice": {"currencyCode": "USD", "value": 2299},
                        }
                    ],
                },
            )

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            provider = GoDaddyProvider(
                pat="pat",
                requests_per_second=0,
                max_retries=0,
                client=client,
            )
            return await provider.check(["vectorai.dev"])

    result = run(scenario())[0]
    assert result.status is Availability.AVAILABLE
    assert result.authoritative is True
    assert result.price.registration == 11.99
    assert result.price.renewal == 22.99


def test_rdap_provider_treats_404_as_only_possibly_available() -> None:

    async def scenario():

        def handler(request: httpx.Request) -> httpx.Response:
            if request.url.path.endswith("/domain/unregistered-example-ai.com"):
                return httpx.Response(404, json={"errorCode": 404})
            if request.url.path.endswith("/domain/example.com"):
                return httpx.Response(200, json={"objectClassName": "domain"})
            raise AssertionError(f"Unexpected RDAP URL: {request.url}")

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            provider = RDAPProvider(
                requests_per_second=0,
                max_retries=0,
                client=client,
            )
            missing = (await provider.check(["unregistered-example-ai.com"]))[0]
            taken = (await provider.check(["example.com"]))[0]
            return missing, taken

    missing, taken = run(scenario())
    assert missing.status is Availability.POSSIBLY_AVAILABLE
    assert missing.authoritative is False
    assert taken.status is Availability.TAKEN
    assert taken.authoritative is True
