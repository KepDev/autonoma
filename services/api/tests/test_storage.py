import pytest

from app.api.artifacts import _serve
from app.core import storage
from app.core.config import settings
from fastapi import HTTPException


def _configure(monkeypatch):
    for k, v in dict(s3_bucket="evidence", s3_access_key="AK", s3_secret_key="SK",
                     s3_endpoint="https://r2.example.com").items():
        monkeypatch.setattr(settings, k, v)


def test_presign_signs_only_the_configured_bucket(monkeypatch):
    _configure(monkeypatch)
    url = storage.presign("s3://evidence/run1/shots/step_00.png")
    assert url.startswith("https://r2.example.com/") and "X-Amz-Signature" in url and "step_00.png" in url
    for bad in ("s3://other/run1/a.png", "s3://evidence/../secret", "file:///etc/passwd"):
        with pytest.raises(storage.S3NotConfigured):
            storage.presign(bad)


def test_serve_redirects_to_presigned_url(monkeypatch):
    _configure(monkeypatch)
    r = _serve("s3://evidence/run1/video.webm")
    assert r.status_code == 307 and "X-Amz-Signature" in r.headers["location"]


def test_serve_s3_without_config_is_501(monkeypatch):
    monkeypatch.setattr(settings, "s3_bucket", "")
    with pytest.raises(HTTPException) as e:
        _serve("s3://evidence/run1/video.webm")
    assert e.value.status_code == 501
