"""Password, firme e cifratura.

Attivalo con :class:`SecurityProvider` (nella lista dei provider) e chiedi i servizi
nel costruttore::

    class Login:
        def __init__(self, hasher: Hasher, signer: Signer) -> None:
            self.hasher = hasher
            self.signer = signer

        def controlla(self, password: str, salvata: str | None) -> bool:
            return self.hasher.verify(password, salvata)

        def link_reset(self, utente_id: int) -> str:
            return self.signer.dumps({"id": utente_id}, purpose="reset-password", expires_in=3600)

=================  ==========================================  =====================
Servizio           Per cosa                                    Richiede
=================  ==========================================  =====================
:class:`Hasher`    salvare e controllare le password (scrypt)  niente
:class:`Signer`    token firmati e a tempo (HMAC-SHA256)       ``APP_KEY``
:class:`Encrypter` dati cifrati da rileggere (AES-GCM)         ``APP_KEY``, ``remige[crypto]``
=================  ==========================================  =====================

Impostazioni: ``APP_KEY`` (``remige key:generate``), ``APP_PREVIOUS_KEYS`` (chiavi vecchie,
valide solo in lettura, separate da virgole), ``HASH_SCRYPT_N`` (il costo di scrypt).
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
    """Registra :class:`Hasher`, :class:`Signer`, :class:`Encrypter` (singleton) e ``key:generate``.

    ``APP_KEY`` serve solo a chi usa :class:`Signer` o :class:`Encrypter`; se c'è, però, viene
    controllata subito: una chiave troppo corta ferma l'avvio.
    """

    def register(self) -> None:
        self.app.singleton(Hasher, hasher_from_config)
        self.app.singleton(Keys, keys_from_config)
        self.app.singleton(Signer)
        self.app.singleton(Encrypter)

    def boot(self) -> None:
        self.app.console.add(*SECURITY_COMMANDS)
        self.app.resolve(Hasher)  # un HASH_SCRYPT_N sbagliato ferma l'avvio
        config = self.app.resolve(Config)
        # le chiavi si controllano subito se ce n'è almeno una: senza nessuna, l'errore arriva
        # solo a chi firma o cifra (un'app può non farlo mai)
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
