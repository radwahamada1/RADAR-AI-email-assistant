"""Envelope encryption for secrets at rest (Google refresh tokens, PKCE verifiers).

Scheme:
- Each secret gets a fresh random 256-bit data-encryption key (DEK).
- The secret is encrypted with AES-256-GCM under the DEK. The AAD binds the ciphertext to its
  context (e.g. ``oauth_credential:<account_id>``), so a ciphertext copied to another row will
  not decrypt.
- The DEK is wrapped (AES-256-GCM) by a key-encryption key (KEK) from the keyring. Only the
  wrapped DEK, the KEK version and the ciphertext are stored.

KEKs come from ``RADAR_TOKEN_KEYS`` ("v1:<b64>,v2:<b64>"). The active version encrypts; all
versions decrypt, so keys can be rotated without downtime (re-wrap job: Phase 9). In
production the variable is injected from a secrets manager; a cloud KMS provider can replace
``KeyRing`` behind the same interface.
"""

from __future__ import annotations

import base64
import binascii
import os
import re
from dataclasses import dataclass

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

_NONCE_BYTES = 12
_KEY_BYTES = 32
_VERSION_RE = re.compile(r"^[A-Za-z0-9_-]{1,32}$")


class VaultError(Exception):
    """Raised for configuration problems or failed decryption (tampering, wrong key)."""


@dataclass(frozen=True, slots=True)
class SealedSecret:
    ciphertext: bytes  # nonce || AES-GCM(ciphertext + tag) under the DEK
    wrapped_dek: bytes  # nonce || AES-GCM(DEK) under the KEK
    key_version: str


class KeyRing:
    def __init__(self, keys: dict[str, bytes], active: str) -> None:
        if not keys:
            raise VaultError("token key ring is empty")
        for version, key in keys.items():
            if not _VERSION_RE.match(version):
                raise VaultError(f"invalid key version name: {version!r}")
            if len(key) != _KEY_BYTES:
                raise VaultError(f"key {version!r} must be {_KEY_BYTES} bytes")
        if active not in keys:
            raise VaultError(f"active key {active!r} is not in the key ring")
        self._keys = dict(keys)
        self.active = active

    @classmethod
    def from_config(cls, spec: str, active: str | None) -> KeyRing:
        keys: dict[str, bytes] = {}
        for item in (part.strip() for part in spec.split(",") if part.strip()):
            version, sep, encoded = item.partition(":")
            if not sep:
                raise VaultError("token keys must look like 'v1:<base64>,v2:<base64>'")
            try:
                keys[version] = base64.b64decode(encoded, validate=True)
            except (binascii.Error, ValueError) as exc:
                raise VaultError(f"key {version!r} is not valid base64") from exc
        if not keys:
            raise VaultError("RADAR_TOKEN_KEYS is empty")
        return cls(keys, active or next(iter(keys)))

    def key(self, version: str) -> bytes:
        try:
            return self._keys[version]
        except KeyError as exc:
            raise VaultError(f"unknown key version {version!r}") from exc


def generate_key_b64() -> str:
    """Helper for operators: a new random KEK, base64-encoded."""
    return base64.b64encode(os.urandom(_KEY_BYTES)).decode()


class Vault:
    def __init__(self, keyring: KeyRing) -> None:
        self._keyring = keyring

    def seal(self, plaintext: str, *, context: str) -> SealedSecret:
        dek = AESGCM.generate_key(bit_length=256)
        aad = context.encode()
        nonce = os.urandom(_NONCE_BYTES)
        ciphertext = nonce + AESGCM(dek).encrypt(nonce, plaintext.encode(), aad)
        version = self._keyring.active
        wrap_nonce = os.urandom(_NONCE_BYTES)
        wrapped = wrap_nonce + AESGCM(self._keyring.key(version)).encrypt(
            wrap_nonce, dek, f"dek|{version}|{context}".encode()
        )
        return SealedSecret(ciphertext=ciphertext, wrapped_dek=wrapped, key_version=version)

    def open(self, sealed: SealedSecret, *, context: str) -> str:
        try:
            kek = self._keyring.key(sealed.key_version)
            dek = AESGCM(kek).decrypt(
                sealed.wrapped_dek[:_NONCE_BYTES],
                sealed.wrapped_dek[_NONCE_BYTES:],
                f"dek|{sealed.key_version}|{context}".encode(),
            )
            plaintext = AESGCM(dek).decrypt(
                sealed.ciphertext[:_NONCE_BYTES], sealed.ciphertext[_NONCE_BYTES:], context.encode()
            )
        except InvalidTag as exc:
            raise VaultError("secret failed integrity check") from exc
        return plaintext.decode()
