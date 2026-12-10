"""Il seeder principale: `remige db:seed` esegue questo."""

from remige.modules.database import Seeder

from .users_seeder import UsersSeeder


class DatabaseSeeder(Seeder):
    def run(self) -> None:
        self.call(UsersSeeder)
