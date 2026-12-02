import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import canvas as cv


class HtmlTests(unittest.TestCase):
    def test_empty(self):
        self.assertEqual(cv.html_to_md(""), "")
        self.assertEqual(cv.html_to_md(None), "")

    def test_link_heading_and_script(self):
        html = (
            "<h1>Syllabus</h1><p>Read the "
            "<a href=\"https://example.com/week-1\">week 1</a> notes. "
            "<script>alert(1)</script></p>"
        )
        text = cv.html_to_md(html)
        self.assertIn("# Syllabus", text)
        self.assertIn("[week 1](https://example.com/week-1)", text)
        self.assertNotIn("alert", text)

    def test_list(self):
        text = cv.html_to_md("<ul><li>One</li><li>Two</li></ul>")
        self.assertIn("- One", text)
        self.assertIn("- Two", text)

    def test_course_label_and_sanitize(self):
        label = cv.course_label({
            "course_code": "DEMO 210",
            "name": "Example Systems",
        })
        self.assertEqual(label, "DEMO 210 - Example Systems")
        self.assertEqual(cv.sanitize("a/b:c"), "a-b-c")
