import sys, os, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
from app import core


class CoreTest(unittest.TestCase):
    def test_slugify(self):
        self.assertEqual(core.slugify("Hello World"), "hello-world")
