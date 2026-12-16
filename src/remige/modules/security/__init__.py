"""Passwords, signatures and encryption.

Turn it on with :class:`SecurityProvider` (in the list of providers) and ask for the services
in the constructor::

    class Login:
        def __init__(self, hasher: Hasher, signer: Signer) -> None:
            self.hasher = hasher
            self.signer = signer

        def check(self, password: str, stored: str | None) -> bool:
            return self.hasher.verify(password, stored)

        def reset_link(self, user_id: int) -> str:
            return self.signer.dumps({"id": user_id}, purpose="reset-password", expires_in=3600)

=================  ==========================================  =====================
Service            What for                                    Needs
=================  ==========================================  =====================
:class:`Hasher`    storing and checking passwords (scrypt)     nothing
:class:`Signer`    signed and timed tokens (HMAC-SHA256)       ``APP_KEY``
:class:`Encrypter` encrypted data to read back (AES-GCM)       ``APP_KEY``, ``remige[crypto]``
=================  ==========================================  =====================

Settings: ``APP_KEY`` (``remige key:generate``), ``APP_PREVIOUS_KEYS`` (old keys, valid only
for reading, separated by commas), ``HASH_SCRYPT_N`` (the cost of scrypt).
"""

from __future__ import annotations

from ...config import Config
from ...provider import ServiceProvider
from .commands import SECURITY_COMMANDS, KeyGenerateCommand, generate_key
from .encryption import DecryptionError, Encrypter
from .hashing import Hasher, hasher_from_config
from .keys import Keys, keys_from_config
from .signing import BadSignature, SignatureExpired, Signer


class SecurityProvider(ServiceProvider):
    """Registers :class:`Hasher`, :class:`Signer`, :class:`Encrypter` (singletons) and ``key:generate``.

    ``APP_KEY`` is needed only by who uses :class:`Signer` or :class:`Encrypter`; if it's there,
    though, it's checked right away: a key that's too short stops the startup.
    """

    def register(self) -> None:
        self.app.singleton(Hasher, hasher_from_config)
        self.app.singleton(Keys, keys_from_config)
        self.app.singleton(Signer)
        self.app.singleton(Encrypter)

    def boot(self) -> None:
        self.app.console.add(*SECURITY_COMMANDS)
        self.app.resolve(Hasher)  # a wrong HASH_SCRYPT_N stops the startup
        config = self.app.resolve(Config)
        # the keys are checked right away if there's at least one: with none, the error reaches
        # only who signs or encrypts (an app may never do it)
        if config.get("APP_KEY") or config.get("APP_PREVIOUS_KEYS"):
            self.app.resolve(Keys)


__all__ = [
    "BadSignature",
    "DecryptionError",
    "Encrypter",
    "Hasher",
    "KeyGenerateCommand",
    "Keys",
    "SecurityProvider",
    "SignatureExpired",
    "Signer",
    "generate_key",
]
