"""Print a new VAPID key pair for Web Push:  python -m kruggar.vapid"""

import base64

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec


def _b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def generate() -> tuple[str, str]:
    key = ec.generate_private_key(ec.SECP256R1())
    private = _b64(key.private_numbers().private_value.to_bytes(32, "big"))
    public = _b64(key.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint))
    return private, public


if __name__ == "__main__":
    priv, pub = generate()
    print(f"KRUGGAR_VAPID_PRIVATE_KEY={priv}\nKRUGGAR_VAPID_PUBLIC_KEY={pub}")
