"""The queue provider: it picks the implementation with ``QUEUE_DRIVER``."""

from __future__ import annotations

from ...application import Application
from ...config import Config
from ...exceptions import ConfigError
from ...provider import ServiceProvider
from ..security.keys import signing_keys
from .commands import QUEUE_COMMANDS
from .queues import DatabaseQueue, Queue, SyncQueue


class QueueProvider(ServiceProvider):
    """Registers the :class:`Queue` picked by ``QUEUE_DRIVER`` (singleton) and the ``queue:*`` commands."""

    def register(self) -> None:
        self.app.singleton(Queue, queue_from_config)

    def boot(self) -> None:
        # Create the queue right away: a wrong setting stops the startup, not the first job.
        self.app.resolve(Queue)
        self.app.console.add(*QUEUE_COMMANDS)


def queue_from_config(config: Config, app: Application) -> Queue:
    """Creates the :class:`Queue` the ``QUEUE_*`` settings ask for."""
    driver = config.get_str("QUEUE_DRIVER", "sync").lower()
    default_queue = config.get_str("QUEUE_NAME", "default")
    if driver == "sync":
        return SyncQueue(app, default_queue)
    if driver == "database":
        from ..database import Database

        if not app.container.is_registered(Database):
            from .._activation import inactive

            raise ConfigError(
                inactive(app, "database", "QUEUE_DRIVER=database saves the jobs in the database")
            )
        return DatabaseQueue(
            app.resolve(Database),
            signing_keys(config, "QUEUE_DRIVER=database signs the jobs it saves"),
            table=config.get_str("QUEUE_TABLE", "jobs"),
            failed_table=config.get_str("QUEUE_FAILED_TABLE", "failed_jobs"),
            retry_after=config.get_int("QUEUE_RETRY_AFTER", 90),
            default_queue=default_queue,
        )
    raise ConfigError(f"Invalid QUEUE_DRIVER '{driver}'. Allowed: sync, database.")
