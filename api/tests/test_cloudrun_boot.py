import importlib
import socket
from unittest.mock import patch

from api.services.filesystem.minio import MinioFileSystem
from api.services.security.rate_limit import client_ip


def _closed_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def test_unreachable_minio_skips_bucket_setup(monkeypatch):
    monkeypatch.delenv("ENABLE_MINIO", raising=False)
    with patch("api.services.filesystem.minio.Minio") as sdk:
        MinioFileSystem(
            endpoint=f"127.0.0.1:{_closed_port()}",
            public_endpoint="http://localhost:9000",
        )
    sdk.return_value.bucket_exists.assert_not_called()


def test_firebase_bucket_selects_gcs(monkeypatch):
    from api import constants

    monkeypatch.setenv("FIREBASE_STORAGE_BUCKET", "demo.firebasestorage.app")
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "test-key-id")
    for name in ("ENABLE_AWS_S3", "MINIO_ENDPOINT", "S3_BUCKET", "S3_ENDPOINT_URL"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("AWS_REQUEST_CHECKSUM_CALCULATION", "when_required")
    monkeypatch.setenv("AWS_RESPONSE_CHECKSUM_VALIDATION", "when_required")
    try:
        importlib.reload(constants)
        assert constants.ENABLE_AWS_S3
        assert constants.S3_BUCKET == "demo.firebasestorage.app"
        assert constants.S3_ENDPOINT_URL == "https://storage.googleapis.com"
    finally:
        monkeypatch.undo()
        importlib.reload(constants)


def _scope(headers):
    return {"client": ("203.0.113.9", 1), "headers": headers}


def test_proxy_client_ip_needs_the_shared_secret(monkeypatch):
    monkeypatch.setenv("PROXY_SHARED_SECRET", "s3cret")
    ip = (b"x-zcv-client-ip", b"198.51.100.7")
    assert client_ip(_scope([ip, (b"x-zcv-proxy-secret", b"s3cret")])) == "198.51.100.7"
    assert client_ip(_scope([ip, (b"x-zcv-proxy-secret", b"wrong")])) == "203.0.113.9"
    assert client_ip(_scope([ip])) == "203.0.113.9"
