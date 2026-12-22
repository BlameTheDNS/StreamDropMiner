"""The stamp an open page compares to know the container was updated."""
import importlib.util
import os
import tempfile
import unittest

SERVER = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "docker", "web", "server.py")


class PageBuildTests(unittest.TestCase):
    def test_changes_only_when_a_file_does(self):
        spec = importlib.util.spec_from_file_location("kdm_web_build", SERVER)
        server = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(server)
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "app.js")
            with open(path, "w") as file:
                file.write("one")
            before = server.page_build(folder)
            self.assertEqual(before, server.page_build(folder))
            with open(path, "w") as file:
                file.write("two")
            self.assertNotEqual(before, server.page_build(folder))


if __name__ == "__main__":
    unittest.main()
