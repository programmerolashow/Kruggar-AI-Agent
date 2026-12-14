"""Application-layer encryption for sensitive columns (memories, OAuth tokens)."""

from cryptography.fernet import Fernet, MultiFernet


class DataCipher:
    def __init__(self, keys_csv: str):
        keys = [k.strip() for k in keys_csv.split(",") if k.strip()]
        if not keys:
            raise ValueError("KRUGGAR_DATA_ENCRYPTION_KEYS must contain at least one Fernet key")
        self._f = MultiFernet([Fernet(k.encode()) for k in keys])

    def encrypt(self, plaintext: str) -> str:
        return self._f.encrypt(plaintext.encode()).decode()

    def decrypt(self, ciphertext: str) -> str:
        return self._f.decrypt(ciphertext.encode()).decode()
