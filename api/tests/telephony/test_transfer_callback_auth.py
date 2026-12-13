"""Every unsigned-by-carrier transfer callback must require the token we put in its URL."""

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from api import constants
from api.routes.telephony import router
from api.services.telephony import transfer_auth

PATHS = [
    "/telephony/transfer-result/tx-1",
    "/telephony/plivo/transfer-result/tx-1",
    "/telephony/plivo/transfer-xml/conf/tx-1",
    "/telephony/telnyx/transfer-result/tx-1",
    "/telephony/cloudonix/transfer-result/tx-1",
]


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(constants, "TELEPHONY_WS_TOKEN_SECRET", "unit-test-secret")
    app = FastAPI()
    app.include_router(router)
    return TestClient(app, raise_server_exceptions=False)


@pytest.mark.parametrize("path", PATHS)
def test_missing_or_wrong_token_is_rejected(client, path):
    assert client.post(path).status_code == 403
    assert client.post(f"{path}?token=nope").status_code == 403
    other = transfer_auth.transfer_token(
        "tx-2"
    )  # a valid token for a different transfer
    assert client.post(f"{path}?token={other}").status_code == 403


@pytest.mark.parametrize("path", PATHS)
def test_signed_url_passes_the_gate(client, path):
    assert (
        client.post(transfer_auth.signed_transfer_url(path, "tx-1")).status_code != 403
    )
