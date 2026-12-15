"""Generate the RS256 key pair used for access and refresh tokens.

    python scripts/generate_keys.py            # writes infra/keys/*.pem
    python scripts/generate_keys.py --force    # replace existing keys

Why a key pair and not a shared secret: with HS256 every service that can
verify a token can also mint one. With RS256 only the auth service holds the
private key; the other seven verify with the public key and cannot forge.
Replacing the keys signs everyone out, which is why --force is required.
"""

from __future__ import annotations

import argparse
import contextlib
import sys
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

KEYS = Path(__file__).resolve().parent.parent / "infra" / "keys"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--force", action="store_true", help="overwrite existing keys")
    args = parser.parse_args()

    private_path, public_path = KEYS / "jwt_private.pem", KEYS / "jwt_public.pem"
    if private_path.exists() and not args.force:
        print(f"keys already exist in {KEYS} (use --force to replace them)")
        return 0

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    KEYS.mkdir(parents=True, exist_ok=True)
    private_path.write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    public_path.write_bytes(
        key.public_key().public_bytes(
            serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
        )
    )
    # On Windows chmod is mostly a no-op; the file is git-ignored either way.
    with contextlib.suppress(OSError):
        private_path.chmod(0o600)
    print(f"wrote {private_path}\nwrote {public_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
