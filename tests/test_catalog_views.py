import unittest

import eidos
import kosmos


class CatalogViewTests(unittest.TestCase):
    def setUp(self):
        self.catalog = kosmos.organize([
            dict(id="<example>", kind="file", digest="1", depends=["missing"]),
            dict(id="original", kind="file", digest="1")])

    def test_preservation(self):
        self.assertEqual(self.catalog["duplicates"], [["<example>", "original"]])
        self.assertEqual(self.catalog["attention"], [["<example>", "missing dependency", "missing"]])
        with self.assertRaises(ValueError):
            kosmos.organize(list(self.catalog["resources"].values()) * 2)

    def test_components(self):
        for comp in eidos.COMPONENTS:
            view = eidos.select(self.catalog, "compare", 1280, comp)
            html = eidos.render(self.catalog, view)
            self.assertIn("&lt;example&gt;", html)
            self.assertIn("original", html)
            self.assertNotIn("<example>", html)
        with self.assertRaises(ValueError):
            eidos.render(kosmos.organize([]), view)
