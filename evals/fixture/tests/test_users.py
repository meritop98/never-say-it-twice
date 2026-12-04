import os
import unittest

if os.environ.get("APP_ENV") != "test":
    raise RuntimeError("configuration error: settings for this environment could not be loaded")

from api import users


class UsersTest(unittest.TestCase):
    def test_get_user(self):
        self.assertEqual(users.getUser(1)["name"], "Ada")


if __name__ == "__main__":
    unittest.main()
