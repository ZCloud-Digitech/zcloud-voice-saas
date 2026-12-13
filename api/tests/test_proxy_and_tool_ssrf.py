"""Tool/lookup SSRF block in every mode, and proxy trust in the deployment configs."""

from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from api import constants
from api.services.security.headers import ForwardedProtoMiddleware
from api.services.workflow.tools import custom_tool, transfer_resolver

REPO = Path(__file__).resolve().parents[2]
PRIVATE = [
    "http://127.0.0.1:9/x",
    "http://10.0.0.5/x",
    "http://169.254.169.254/latest/meta-data",
]


def _tool(url):
    return SimpleNamespace(
        name="lookup",
        tool_uuid="t",
        definition={"config": {"method": "GET", "url": url}},
    )


@pytest.fixture(autouse=True)
def oss_mode(monkeypatch):
    monkeypatch.setattr(constants, "DEPLOYMENT_MODE", "oss")
    monkeypatch.delenv("CLIENT_WEBHOOK_ALLOW_PRIVATE", raising=False)


@pytest.mark.asyncio
@pytest.mark.parametrize("url", PRIVATE)
async def test_custom_tool_refuses_private_address(url):
    result = await custom_tool.execute_http_tool(_tool(url), {})
    assert result["status"] == "error" and "not public" in result["error"]


@pytest.mark.asyncio
@pytest.mark.parametrize("url", PRIVATE)
async def test_transfer_lookup_refuses_private_address(url):
    with pytest.raises(transfer_resolver.TransferResolutionError, match="not public"):
        await transfer_resolver._execute_http_resolver(
            resolver={"url": url},
            resolved_arguments={},
            organization_id=None,
            resolution_id="r",
        )


@pytest.mark.asyncio
async def test_override_allows_private_target(monkeypatch):
    monkeypatch.setenv("CLIENT_WEBHOOK_ALLOW_PRIVATE", "true")
    result = await custom_tool.execute_http_tool(_tool("http://127.0.0.1:9/x"), {})
    assert "not public" not in result.get("error", "")  # it tried to connect instead


@pytest.mark.parametrize(
    "path", ["docker-compose.yaml", "deploy/hostinger/docker-compose.yaml"]
)
def test_compose_files_do_not_trust_every_peer(path):
    env = yaml.safe_load((REPO / path).read_text())["services"]["api"]["environment"]
    assert env["FORWARDED_ALLOW_IPS"] == "${FORWARDED_ALLOW_IPS:-127.0.0.1}"
    assert (
        env["CLIENT_WEBHOOK_ALLOW_PRIVATE"] == "${CLIENT_WEBHOOK_ALLOW_PRIVATE:-false}"
    )


def test_helm_chart_does_not_trust_every_peer():
    values = yaml.safe_load((REPO / "deploy/helm/dograh/values.yaml").read_text())
    assert values["web"]["forwardedAllowIps"] == "127.0.0.1"


@pytest.mark.parametrize("peer,scheme", [("172.18.0.5", "https"), ("8.8.8.8", "http")])
def test_scheme_is_taken_only_from_a_private_proxy(peer, scheme):
    app = FastAPI()

    @app.get("/s")
    def show(request: Request):
        return {"scheme": request.url.scheme, "ip": request.client.host}

    app.add_middleware(ForwardedProtoMiddleware)
    client = TestClient(app, client=(peer, 1))
    body = client.get(
        "/s", headers={"x-forwarded-proto": "https", "x-forwarded-for": "1.2.3.4"}
    ).json()
    assert body == {"scheme": scheme, "ip": peer}  # the address is never rewritten
