import unittest

from ui import level_card_html


class LevelCardHtmlTests(unittest.TestCase):
    def test_renders_mapped_value_and_source(self):
        html = level_card_html("Call wall", 27125.93, 680.0, "#73c8ff")
        self.assertFalse(html.startswith("\n"))
        self.assertIn("27,125.93", html)
        self.assertIn("QQQ source: 680.00", html)
        self.assertIn("Stylized scale preview", html)

    def test_renders_unavailable_without_marker(self):
        html = level_card_html("Put wall", None, None, "#8df2bd")
        self.assertIn("Unavailable", html)
        self.assertNotIn("<circle", html)


if __name__ == "__main__":
    unittest.main()
