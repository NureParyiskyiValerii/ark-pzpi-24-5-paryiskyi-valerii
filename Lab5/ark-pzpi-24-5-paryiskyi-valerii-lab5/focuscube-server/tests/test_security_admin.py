"""Administration of the TLS certificate and of the JWT signing keys."""

import os
from datetime import UTC, datetime, timedelta
from pathlib import Path

import jwt
import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

from app.core.security import signing_keys
from app.core.signing_keys import LEGACY_KID, SigningKeyStore
from tests.conftest import login, register

API = "/api/v1/admin"


def make_pair(name: str = "localhost", days: int = 90, start: datetime | None = None) -> tuple[bytes, bytes]:
    """Self-signed certificate and its key, like mkcert or openssl would produce."""
    key = ec.generate_private_key(ec.SECP256R1())
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, name)])
    start = start or datetime.now(UTC) - timedelta(minutes=1)
    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(start)
        .not_valid_after(start + timedelta(days=days))
        .add_extension(x509.SubjectAlternativeName([x509.DNSName(name)]), critical=False)
        .sign(key, hashes.SHA256())
    )
    key_pem = key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    )
    return cert.public_bytes(serialization.Encoding.PEM), key_pem


def upload(client, headers, cert: bytes, key: bytes):
    files = {"certificate": ("cert.pem", cert), "private_key": ("key.pem", key)}
    return client.put(f"{API}/certificates", files=files, headers=headers)


@pytest.fixture(autouse=True)
def clean_security_files():
    """Each test starts with no certificate and the JWT_SECRET key only."""
    yield
    for folder in (os.environ["TLS_DIR"], os.environ["SECRETS_DIR"]):
        for path in Path(folder).glob("*"):
            path.unlink()


def test_certificate_install_and_inspect(client, admin_auth):
    assert client.get(f"{API}/certificates", headers=admin_auth).status_code == 404
    cert, key = make_pair("focuscube.local")
    response = upload(client, admin_auth, cert, key)
    assert response.status_code == 200, response.text
    info = client.get(f"{API}/certificates", headers=admin_auth).json()
    assert info["common_name"] == "focuscube.local" and info["names"] == ["focuscube.local"]
    assert info["self_signed"] and info["key_matches"] and info["key_type"] == "EC secp256r1"
    assert 88 <= info["days_left"] <= 90 and not info["expires_soon"]
    key_mode = os.stat(Path(os.environ["TLS_DIR"]) / "key.pem").st_mode & 0o777
    assert key_mode == 0o600
    audit = client.get(f"{API}/audit-logs", params={"action": "certificates"}, headers=admin_auth).json()
    assert audit["total"] == 1


def test_certificate_rejected_when_key_mismatched_expired_or_broken(client, admin_auth):
    cert, _ = make_pair()
    _, other_key = make_pair()
    response = upload(client, admin_auth, cert, other_key)
    assert response.status_code == 422 and response.json()["error"]["code"] == "certificate_key_mismatch"
    old_cert, old_key = make_pair(days=10, start=datetime.now(UTC) - timedelta(days=30))
    assert upload(client, admin_auth, old_cert, old_key).json()["error"]["code"] == "certificate_expired"
    assert upload(client, admin_auth, b"not a certificate", other_key).json()["error"]["code"] == "certificate_bad_pem"
    assert client.get(f"{API}/certificates", headers=admin_auth).status_code == 404  # nothing was installed


def test_soon_expiring_certificate_is_flagged(client, admin_auth):
    cert, key = make_pair(days=10)
    assert upload(client, admin_auth, cert, key).json()["expires_soon"] is True


def test_security_endpoints_are_admin_only(client, auth):
    assert client.get(f"{API}/certificates", headers=auth).status_code == 403
    assert client.post(f"{API}/signing-keys/rotate", headers=auth).status_code == 403


def test_rotation_keeps_old_tokens_valid(client, admin_auth):
    register(client, "user@example.com")
    old_user_token = login(client, "user@example.com")
    assert jwt.get_unverified_header(old_user_token["Authorization"][7:])["kid"] == LEGACY_KID

    keys = client.post(f"{API}/signing-keys/rotate", headers=admin_auth).json()
    active = [k for k in keys if k["active"]]
    retired = [k for k in keys if not k["active"]]
    assert len(active) == 1 and active[0]["source"] == "file"
    assert retired[0]["kid"] == LEGACY_KID and retired[0]["verifies_until"] is not None

    assert client.get("/api/v1/users/me", headers=old_user_token).status_code == 200  # still signed in
    new_token = login(client, "user@example.com")["Authorization"][7:]
    assert jwt.get_unverified_header(new_token)["kid"] == active[0]["kid"]
    assert client.get("/api/v1/users/me", headers={"Authorization": f"Bearer {new_token}"}).status_code == 200
    secrets_file = Path(os.environ["SECRETS_DIR"]) / "jwt_keys.json"
    assert os.stat(secrets_file).st_mode & 0o777 == 0o600
    assert "secret" not in str(client.get(f"{API}/signing-keys", headers=admin_auth).json())


def test_retired_key_stops_verifying_after_token_lifetime(tmp_path):
    store = SigningKeyStore(tmp_path / "keys.json", "env-secret", timedelta(minutes=60))
    t0 = datetime(2026, 12, 18, 10, 0, tzinfo=UTC)
    assert store.active() == (LEGACY_KID, "env-secret")
    first = store.rotate(now=t0)
    second = store.rotate(now=t0 + timedelta(minutes=30))
    assert store.active()[0] == second
    assert store.verification_secret(first, now=t0 + timedelta(minutes=89)) is not None
    assert store.verification_secret(first, now=t0 + timedelta(minutes=91)) is None
    assert store.verification_secret(LEGACY_KID, now=t0 + timedelta(minutes=61)) is None
    assert store.verification_secret("unknown", now=t0) is None
    store.rotate(now=t0 + timedelta(hours=5))  # keys nobody can use any more are dropped
    assert [k["kid"] for k in store.describe()][-1] == store.active()[0] and len(store.describe()) == 2


def test_token_with_unknown_key_is_rejected(client, auth):
    forged = jwt.encode(
        {"sub": "x", "role": "admin", "exp": datetime.now(UTC) + timedelta(minutes=5)},
        "a-guessed-secret-of-at-least-32-bytes!",
        algorithm="HS256",
        headers={"kid": "deadbeef"},
    )
    assert client.get("/api/v1/users/me", headers={"Authorization": f"Bearer {forged}"}).status_code == 401
    assert signing_keys().verification_secret("deadbeef") is None
