import base64
import hashlib

import pytest

from app.core.errors import RateLimitedError
from app.security.rate_limit import RateLimiter
from app.security.tokens import ACCESS_PREFIX, hash_token, new_token, pkce_pair
from app.security.vault import KeyRing, Vault, VaultError, generate_key_b64

K1, K2 = generate_key_b64(), generate_key_b64()


def test_seal_and_open_roundtrip_without_plaintext_in_output():
    vault = Vault(KeyRing.from_config(f"v1:{K1}", "v1"))
    sealed = vault.seal("1//refresh-token-value", context="cred:abc")
    assert b"refresh-token-value" not in sealed.ciphertext + sealed.wrapped_dek
    assert sealed.key_version == "v1"
    assert vault.open(sealed, context="cred:abc") == "1//refresh-token-value"


def test_each_seal_uses_fresh_keys_and_nonces():
    vault = Vault(KeyRing.from_config(f"v1:{K1}", "v1"))
    a, b = vault.seal("same", context="c"), vault.seal("same", context="c")
    assert a.ciphertext != b.ciphertext
    assert a.wrapped_dek != b.wrapped_dek


def test_context_binding_prevents_moving_ciphertext_between_rows():
    vault = Vault(KeyRing.from_config(f"v1:{K1}", "v1"))
    sealed = vault.seal("secret", context="cred:account-1")
    with pytest.raises(VaultError):
        vault.open(sealed, context="cred:account-2")


def test_tampering_is_detected():
    vault = Vault(KeyRing.from_config(f"v1:{K1}", "v1"))
    sealed = vault.seal("secret", context="c")
    flipped = bytearray(sealed.ciphertext)
    flipped[-1] ^= 1
    with pytest.raises(VaultError):
        vault.open(
            type(sealed)(bytes(flipped), sealed.wrapped_dek, sealed.key_version), context="c"
        )


def test_key_rotation_old_secrets_still_open_new_ones_use_active_key():
    old = Vault(KeyRing.from_config(f"v1:{K1}", "v1")).seal("secret", context="c")
    rotated = Vault(KeyRing.from_config(f"v1:{K1},v2:{K2}", "v2"))
    assert rotated.open(old, context="c") == "secret"
    assert rotated.seal("x", context="c").key_version == "v2"


def test_wrong_key_material_fails():
    sealed = Vault(KeyRing.from_config(f"v1:{K1}", "v1")).seal("secret", context="c")
    with pytest.raises(VaultError):
        Vault(KeyRing.from_config(f"v1:{K2}", "v1")).open(sealed, context="c")


@pytest.mark.parametrize(
    ("spec", "active"),
    [
        ("", None),
        ("v1", None),
        ("v1:not-base64!!", None),
        (f"v1:{base64.b64encode(b'short').decode()}", None),
        (f"v1:{K1}", "v9"),
        (f"bad name:{K1}", None),
    ],
)
def test_invalid_key_configuration_rejected(spec: str, active: str | None):
    with pytest.raises(VaultError):
        KeyRing.from_config(spec, active)


def test_tokens_are_prefixed_random_and_hashed():
    a, b = new_token(ACCESS_PREFIX), new_token(ACCESS_PREFIX)
    assert a.startswith("rdr_at_") and a != b and len(a) > 40
    assert hash_token(a) == hashlib.sha256(a.encode()).digest()


def test_pkce_pair_is_rfc7636_s256():
    verifier, challenge = pkce_pair()
    assert 43 <= len(verifier) <= 128
    expected = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=")
    assert challenge == expected.decode()


def test_rate_limiter_blocks_then_recovers():
    now = [0.0]
    limiter = RateLimiter(limit=2, window_s=10, clock=lambda: now[0])
    limiter.hit("ip")
    limiter.hit("ip")
    with pytest.raises(RateLimitedError):
        limiter.hit("ip")
    limiter.hit("other-ip")
    now[0] = 11
    limiter.hit("ip")
