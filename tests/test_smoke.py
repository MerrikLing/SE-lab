import unittest

import ticketing


class PackageSmokeTest(unittest.TestCase):
    def test_version_is_exposed(self) -> None:
        self.assertTrue(ticketing.__version__)


if __name__ == "__main__":
    unittest.main()
