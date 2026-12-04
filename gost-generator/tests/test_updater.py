"""Тесты app.core.updater: разбор ответа GitHub и сравнение версий.

Сеть не используется: `fetch_json` подменяется заглушкой, поэтому тесты проходят
и на машине без доступа к api.github.com.
"""

from __future__ import annotations

import unittest
import urllib.error
from pathlib import Path

from app import constants as C
from app.core import updater

RELEASE_PAYLOAD = {
    "tag_name": "v1.2.0",
    "name": "ГОСТ-Генератор 1.2.0",
    "html_url": "https://github.com/o/r/releases/tag/v1.2.0",
    "assets": [
        {"name": "GostGenerator-windows.zip",
         "browser_download_url": "https://example.com/win.zip", "size": 38_000_000},
        {"name": "GostGenerator-linux.tar.gz",
         "browser_download_url": "https://example.com/lin.tar.gz", "size": 40_000_000},
        {"name": "SHA256SUMS.txt", "browser_download_url": "https://example.com/sums", "size": 200},
    ],
}


class VersionTests(unittest.TestCase):
    def test_parse_version_variants(self) -> None:
        self.assertEqual(updater.parse_version("v1.2.3"), (1, 2, 3))
        self.assertEqual(updater.parse_version("1.10"), (1, 10))
        self.assertEqual(updater.parse_version("1.2.3+build9"), (1, 2, 3))
        self.assertEqual(updater.parse_version("1.2.0-rc1"), (1, 2, 0))
        self.assertEqual(updater.parse_version(""), ())

    def test_is_newer_pads_missing_parts(self) -> None:
        self.assertTrue(updater.is_newer("v1.10.0", "1.9.5"))
        self.assertTrue(updater.is_newer("1.1", "1"))
        self.assertFalse(updater.is_newer("v1.1.0", "1.1.0"))
        self.assertFalse(updater.is_newer("v1.0.9", "1.1.0"))


class FetchTests(unittest.TestCase):
    def setUp(self) -> None:
        self._real = updater.fetch_json

    def tearDown(self) -> None:
        updater.fetch_json = self._real

    def test_latest_release_parses_payload(self) -> None:
        updater.fetch_json = lambda url, timeout_s: {
            "url": url, "timeout": timeout_s, **RELEASE_PAYLOAD}
        release = updater.latest_release("owner/repo", timeout_s=5)
        self.assertEqual(release.tag, "v1.2.0")
        self.assertEqual(release.title, "ГОСТ-Генератор 1.2.0")
        self.assertEqual(release.asset_names(),
                         ["GostGenerator-windows.zip", "GostGenerator-linux.tar.gz",
                          "SHA256SUMS.txt"])
        self.assertTrue(release.url.endswith("/tag/v1.2.0"))

    def test_check_for_update_reports_newer(self) -> None:
        updater.fetch_json = lambda url, timeout_s: RELEASE_PAYLOAD
        check = updater.check_for_update(current="1.1.0")
        self.assertTrue(check.ok)
        self.assertTrue(check.newer)
        self.assertEqual(check.current, "1.1.0")

    def test_check_for_update_up_to_date(self) -> None:
        updater.fetch_json = lambda url, timeout_s: RELEASE_PAYLOAD
        check = updater.check_for_update(current="1.2.0")
        self.assertTrue(check.ok)
        self.assertFalse(check.newer)

    def test_network_error_is_not_fatal(self) -> None:
        def boom(url: str, timeout_s: float) -> dict:
            raise urllib.error.URLError("нет сети")

        updater.fetch_json = boom
        check = updater.check_for_update(current="1.0.0")
        self.assertFalse(check.ok)
        self.assertIsNone(check.release)
        self.assertIn("нет сети", check.error or "")

    def test_payload_without_tag_is_error(self) -> None:
        updater.fetch_json = lambda url, timeout_s: {"name": "без тега"}
        check = updater.check_for_update(current="1.0.0")
        self.assertFalse(check.ok)
        self.assertIn("версии", check.error or "")

    def test_url_uses_repo_and_api_template(self) -> None:
        seen: dict[str, object] = {}

        def spy(url: str, timeout_s: float) -> dict:
            seen["url"] = url
            seen["timeout"] = timeout_s
            return RELEASE_PAYLOAD

        updater.fetch_json = spy
        updater.latest_release(C.UPDATE_REPO)
        self.assertEqual(seen["url"], C.UPDATE_API_URL.format(repo=C.UPDATE_REPO))
        self.assertEqual(seen["timeout"], C.UPDATE_TIMEOUT_S)


class RequestHeaderTests(unittest.TestCase):
    """Без User-Agent GitHub отвечает 403 — проверка собирается офлайн, на уровне Request."""

    def test_request_carries_user_agent(self) -> None:
        built: list[object] = []

        class FakeResponse:
            def __enter__(self) -> "FakeResponse":
                return self

            def __exit__(self, *args: object) -> bool:
                return False

            def read(self) -> bytes:
                return b'{"tag_name": "v9.9.9", "assets": []}'

        def fake_urlopen(request: object, timeout: float) -> FakeResponse:
            built.append(request)
            return FakeResponse()

        original = updater.urllib.request.urlopen
        updater.urllib.request.urlopen = fake_urlopen  # type: ignore[assignment]
        try:
            release = updater.latest_release("owner/repo", timeout_s=1)
        finally:
            updater.urllib.request.urlopen = original  # type: ignore[assignment]
        self.assertEqual(release.tag, "v9.9.9")
        self.assertEqual(len(built), 1)
        headers = {k.lower(): v for k, v in built[0].header_items()}  # type: ignore[attr-defined]
        self.assertIn("user-agent", headers)
        self.assertIn(C.APP_NAME, str(headers["user-agent"]))


if __name__ == "__main__":
    unittest.main()
