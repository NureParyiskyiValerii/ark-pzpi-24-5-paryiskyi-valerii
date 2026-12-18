"""TLS certificate of the reverse proxy and JWT signing keys: inspection and replacement by the administrator.

The certificate and key are files in a folder shared with the Nginx container. Nginx checks the
certificate file every few seconds and reloads itself after a replacement, so no restart is needed.
"""

import os
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, rsa
from cryptography.x509.oid import ExtensionOID, NameOID
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import NotFoundError, ValidationFailedError
from app.core.security import signing_keys
from app.models import User
from app.services.audit import AuditService

CERT_FILE = "cert.pem"
KEY_FILE = "key.pem"
EXPIRY_WARNING_DAYS = 30


def _public_bytes(public_key) -> bytes:
    return public_key.public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)


def _key_type(public_key) -> str:
    if isinstance(public_key, ec.EllipticCurvePublicKey):
        return f"EC {public_key.curve.name}"
    if isinstance(public_key, rsa.RSAPublicKey):
        return f"RSA {public_key.key_size}"
    return type(public_key).__name__


def _common_name(name: x509.Name) -> str | None:
    values = name.get_attributes_for_oid(NameOID.COMMON_NAME)
    return str(values[0].value) if values else None


def describe_certificate(cert: x509.Certificate, key=None, now: datetime | None = None) -> dict[str, Any]:
    """Facts an administrator needs: who it is for, who issued it, how long it is valid."""
    now = now or datetime.now(UTC)
    try:
        san = cert.extensions.get_extension_for_oid(ExtensionOID.SUBJECT_ALTERNATIVE_NAME).value
        names = [str(n) for n in san.get_values_for_type(x509.DNSName)]
        names += [str(ip) for ip in san.get_values_for_type(x509.IPAddress)]
    except x509.ExtensionNotFound:
        names = []
    not_after = cert.not_valid_after_utc
    days_left = (not_after - now).days
    return {
        "subject": cert.subject.rfc4514_string(),
        "common_name": _common_name(cert.subject),
        "issuer": _common_name(cert.issuer) or cert.issuer.rfc4514_string(),
        "self_signed": cert.issuer == cert.subject,
        "names": names,
        "not_before": cert.not_valid_before_utc,
        "not_after": not_after,
        "days_left": days_left,
        "expires_soon": days_left < EXPIRY_WARNING_DAYS,
        "serial_number": format(cert.serial_number, "x"),
        "sha256_fingerprint": cert.fingerprint(hashes.SHA256()).hex(":"),
        "key_type": _key_type(cert.public_key()),
        "key_matches": key is not None and _public_bytes(key.public_key()) == _public_bytes(cert.public_key()),
    }


class CertificateService:
    def __init__(self, session: Session) -> None:
        self.session = session
        self.folder = Path(get_settings().tls_dir)
        self.audit = AuditService(session)

    # ---------------------------------------------------------------- TLS certificate
    def info(self) -> dict[str, Any]:
        """The certificate Nginx serves right now."""
        cert_path, key_path = self.folder / CERT_FILE, self.folder / KEY_FILE
        if not cert_path.is_file():
            raise NotFoundError(entity="certificate")
        cert = x509.load_pem_x509_certificates(cert_path.read_bytes())[0]
        key = None
        if key_path.is_file():
            try:
                key = serialization.load_pem_private_key(key_path.read_bytes(), password=None)
            except (ValueError, TypeError):
                key = None
        return describe_certificate(cert, key)

    def replace(self, cert_pem: bytes, key_pem: bytes, actor: User, ip: str | None) -> dict[str, Any]:
        """Check a new certificate with its key and install it for Nginx."""
        try:
            chain = x509.load_pem_x509_certificates(cert_pem)
        except ValueError as exc:
            raise ValidationFailedError("certificate_bad_pem") from exc
        try:
            key = serialization.load_pem_private_key(key_pem, password=None)
        except (ValueError, TypeError) as exc:
            raise ValidationFailedError("certificate_bad_key") from exc
        cert = chain[0]
        if _public_bytes(key.public_key()) != _public_bytes(cert.public_key()):
            raise ValidationFailedError("certificate_key_mismatch")
        now = datetime.now(UTC)
        if cert.not_valid_after_utc <= now:
            raise ValidationFailedError("certificate_expired")
        if cert.not_valid_before_utc > now:
            raise ValidationFailedError("certificate_not_yet_valid")

        self.folder.mkdir(parents=True, exist_ok=True)
        # The key goes first: Nginx reloads when the certificate file changes, and the key must already match.
        self._write(KEY_FILE, key_pem, 0o600)
        self._write(CERT_FILE, cert_pem, 0o644)
        info = describe_certificate(cert, key, now)
        self.audit.log(
            actor,
            "certificates.replace",
            "certificate",
            details={
                "subject": info["subject"],
                "not_after": info["not_after"].isoformat(),
                "sha256": info["sha256_fingerprint"],
            },
            ip=ip,
        )
        self.session.commit()
        return info

    def _write(self, name: str, data: bytes, mode: int) -> None:
        """Atomic replacement, so Nginx never reads a half-written file."""
        tmp = self.folder / f".{name}.tmp"
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode)
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        os.chmod(tmp, mode)
        os.replace(tmp, self.folder / name)

    # ---------------------------------------------------------------- JWT signing keys
    def signing_keys(self) -> list[dict[str, Any]]:
        return signing_keys().describe()

    def rotate_signing_key(self, actor: User, ip: str | None) -> list[dict[str, Any]]:
        """New key for new tokens; the previous one keeps verifying tokens it issued until they expire."""
        kid = signing_keys().rotate()
        self.audit.log(actor, "security.rotate_signing_key", "signing_key", details={"kid": kid}, ip=ip)
        self.session.commit()
        return signing_keys().describe()
