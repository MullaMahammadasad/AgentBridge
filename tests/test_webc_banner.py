import unittest

from webc import compile_html


class WebcBannerTests(unittest.TestCase):
    def test_h1_inside_banner_wrapper_is_preserved(self):
        html = """
        <html><body><main id="content">
          <div class="banner banner--project"><h1>requests 2.34.2</h1></div>
          <div class="cookie-banner">Cookie notice</div>
        </main></body></html>
        """
        page = compile_html(
            html,
            url="https://pypi.org/project/requests/",
            max_chars=4000,
            selectors=True,
        ).to_dict()
        text = " ".join(block.get("text", "") for block in page["content"])

        self.assertIn("2.34.2", text)
        self.assertNotIn("Cookie notice", text)


if __name__ == "__main__":
    unittest.main()
