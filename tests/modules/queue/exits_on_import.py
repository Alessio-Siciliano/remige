"""A module that ends the process when it is imported: a job naming it must only fail."""

import sys

sys.exit("exits_on_import: imported")


class Anything:  # pragma: no cover - never reached
    pass
