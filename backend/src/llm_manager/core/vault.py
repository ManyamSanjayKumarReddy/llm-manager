"""Keeping a secret in the database in a form only this server can read back.

API keys are looked up by their SHA-256 digest, which cannot be turned back into the key. To let an
admin see a key again, the key is also stored *encrypted* (Fernet: AES-128-CBC with an HMAC) under
``KEY_ENCRYPTION_SECRET`` from the environment. Someone who gets only a copy of the database cannot
read the keys; someone who also gets that secret can. Without the secret nothing is stored.
"""

import base64
import hashlib

from cryptography.fernet import Fernet, InvalidToken


class Vault:
    """Encrypts and decrypts short texts with a key made from one secret."""

    def __init__(self, secret: str | None) -> None:
        self._fernet = (
            Fernet(base64.urlsafe_b64encode(hashlib.sha256(secret.encode()).digest()))
            if secret
            else None
        )

    @property
    def enabled(self) -> bool:
        """True when a secret was given, so texts can be sealed and opened."""
        return self._fernet is not None

    def seal(self, text: str) -> str | None:
        """The text encrypted, or None when there is no secret."""
        return self._fernet.encrypt(text.encode()).decode() if self._fernet else None

    def open(self, sealed: str) -> str | None:
        """The text back, or None: no secret now, or it is not the one that sealed it."""
        if self._fernet is None:
            return None
        try:
            return self._fernet.decrypt(sealed.encode()).decode()
        except InvalidToken:
            return None
