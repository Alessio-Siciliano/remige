"""Test della CLI: i comandi girano dentro uno scope e supportano la DI."""

from __future__ import annotations

import unittest

from remige import Application, inject

from ._helpers import FakeResource


class ConsoleTest(unittest.TestCase):
    def setUp(self) -> None:
        FakeResource.reset()
        self.app = Application()
        self.app.register("servizio", lambda: "ok", scope="scoped")

    def test_comando_eseguito_dentro_scope_con_di(self) -> None:
        visto = {}

        @self.app.console.command("demo", help_text="comando di prova")
        @inject("servizio")
        def demo(servizio=None):
            visto["valore"] = servizio

        exit_code = self.app.console.run(["demo"])
        self.assertEqual(exit_code, 0)
        self.assertEqual(visto["valore"], "ok")

    def test_comando_riceve_argomenti_posizionali(self) -> None:
        visto = {}

        @self.app.console.command("saluta")
        def saluta(nome):
            visto["nome"] = nome

        self.app.console.run(["saluta", "Alessio"])
        self.assertEqual(visto["nome"], "Alessio")

    def test_comando_sconosciuto_ritorna_1(self) -> None:
        self.assertEqual(self.app.console.run(["inesistente"]), 1)

    def test_help_ritorna_0(self) -> None:
        self.assertEqual(self.app.console.run(["--help"]), 0)


if __name__ == "__main__":
    unittest.main()
