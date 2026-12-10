"""Test dei tre cicli di vita (scope) e del teardown."""

from __future__ import annotations

import unittest

from remige import Application, NoActiveScopeError, ServiceNotRegisteredError

from ._helpers import FakeResource


class ScopeTest(unittest.TestCase):
    def setUp(self) -> None:
        FakeResource.reset()
        self.app = Application()
        self.app.register("conn", FakeResource, scope="scoped")
        self.app.register("cache", FakeResource, scope="app_singleton")
        self.app.register("dto", FakeResource, scope="transient")

    def test_transient_crea_sempre_una_nuova_istanza(self) -> None:
        with self.app.scope():
            a = self.app.resolve("dto")
            b = self.app.resolve("dto")
        self.assertIsNot(a, b)
        self.assertNotEqual(a.uid, b.uid)

    def test_scoped_unico_dentro_lo_stesso_scope(self) -> None:
        with self.app.scope():
            a = self.app.resolve("conn")
            b = self.app.resolve("conn")
            self.assertIs(a, b)

    def test_scoped_diverso_tra_scope_diversi(self) -> None:
        with self.app.scope():
            a = self.app.resolve("conn")
        with self.app.scope():
            b = self.app.resolve("conn")
        self.assertIsNot(a, b)

    def test_app_singleton_unico_tra_scope_diversi(self) -> None:
        with self.app.scope():
            a = self.app.resolve("cache")
        with self.app.scope():
            b = self.app.resolve("cache")
        self.assertIs(a, b)

    def test_scoped_viene_chiuso_alla_fine_dello_scope(self) -> None:
        with self.app.scope():
            conn = self.app.resolve("conn")
            self.assertFalse(conn.is_closed)
        self.assertTrue(conn.is_closed)
        self.assertIn(conn.uid, FakeResource.closed)

    def test_app_singleton_non_chiuso_a_fine_scope_ma_a_shutdown(self) -> None:
        with self.app.scope():
            cache = self.app.resolve("cache")
        self.assertFalse(cache.is_closed)  # sopravvive allo scope
        self.app.shutdown()
        self.assertTrue(cache.is_closed)

    def test_scoped_fuori_da_uno_scope_solleva_errore(self) -> None:
        with self.assertRaises(NoActiveScopeError):
            self.app.resolve("conn")

    def test_servizio_non_registrato(self) -> None:
        with self.app.scope():
            with self.assertRaises(ServiceNotRegisteredError):
                self.app.resolve("inesistente")


if __name__ == "__main__":
    unittest.main()
