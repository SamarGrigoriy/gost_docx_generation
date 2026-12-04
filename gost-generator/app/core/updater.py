"""Проверка доступности новой версии через GitHub Releases (DECISIONS D57).

Единственный сетевой запрос в приложении и только по явному действию пользователя:
GET к публичному API релизов, без авторизации, без скачивания файлов, без автозапуска.
Само обновление остаётся ручным (распаковать архив поверх), поэтому здесь только разбор
ответа и сравнение версий. Ошибки сети не падают: они возвращаются в поле `error`.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Any

from app import constants as C

__all__ = ["ReleaseInfo", "UpdateCheck", "parse_version", "is_newer",
           "latest_release", "check_for_update"]

TIMEOUT_S = C.UPDATE_TIMEOUT_S


@dataclass
class ReleaseInfo:
    """Описание последнего релиза: тег, название, страница и готовые архивы."""

    tag: str
    title: str = ""
    url: str = ""
    assets: list[dict[str, Any]] = field(default_factory=list)

    def asset_names(self) -> list[str]:
        return [str(a.get("name") or "") for a in self.assets if a.get("name")]


@dataclass
class UpdateCheck:
    """Итог проверки: что установлено, что доступно, почему не получилось."""

    ok: bool
    current: str = ""
    release: ReleaseInfo | None = None
    newer: bool = False
    error: str | None = None


class UpdateError(Exception):
    """Сеть недоступна, ответ не разобран или это не релиз."""


def parse_version(value: str) -> tuple[int, ...]:
    """`v1.10.2` / `1.10` / `1.10.2+build` → (1, 10, 2). Нечислящиеся части отбрасываются."""
    parts: list[int] = []
    for chunk in str(value or "").lstrip("vV").split("+")[0].split("-")[0].split("."):
        digits = "".join(ch for ch in chunk if ch.isdigit())
        if not digits:
            break
        parts.append(int(digits))
    return tuple(parts)


def _padded(left: tuple[int, ...], right: tuple[int, ...]) -> tuple[tuple[int, ...], tuple[int, ...]]:
    size = max(len(left), len(right))
    return left + (0,) * (size - len(left)), right + (0,) * (size - len(right))


def is_newer(candidate: str, current: str) -> bool:
    """Строгое сравнение: релиз «новее», только если версия больше текущей."""
    a, b = _padded(parse_version(candidate), parse_version(current))
    return a > b


def fetch_json(url: str, timeout_s: float) -> dict[str, Any]:
    """GET JSON с обязательным User-Agent (GitHub API без него отвечает 403)."""
    request = urllib.request.Request(
        url, headers={"User-Agent": f"{C.APP_NAME}/{C.APP_VERSION}",
                      "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(request, timeout=timeout_s) as response:
        data = json.loads(response.read().decode("utf-8", errors="replace"))
    if not isinstance(data, dict):
        raise UpdateError("Неожиданный ответ сервиса релизов")
    return data


def latest_release(repo: str | None = None, timeout_s: float | None = None) -> ReleaseInfo:
    """Последний релиз репозитория; `UpdateError` — сеть, HTTP-ошибка или битый ответ."""
    name = repo or C.UPDATE_REPO
    url = C.UPDATE_API_URL.format(repo=name)
    try:
        raw = fetch_json(url, TIMEOUT_S if timeout_s is None else timeout_s)
    except (urllib.error.URLError, urllib.error.HTTPError, OSError, ValueError) as exc:
        raise UpdateError(str(exc) or exc.__class__.__name__) from exc
    tag = str(raw.get("tag_name") or "")
    if not tag:
        raise UpdateError("В ответе нет номера версии релиза")
    assets = [{"name": str(a.get("name") or ""),
               "url": str(a.get("browser_download_url") or ""),
               "size": a.get("size")}
              for a in (raw.get("assets") or []) if isinstance(a, dict)]
    return ReleaseInfo(tag=tag, title=str(raw.get("name") or tag),
                       url=str(raw.get("html_url") or C.UPDATE_PAGE_URL.format(repo=name)),
                       assets=assets)


def check_for_update(current: str | None = None, repo: str | None = None,
                     timeout_s: float | None = None) -> UpdateCheck:
    """Публичный вход для UI: никогда не бросает, всегда отдаёт структурированный итог."""
    running = current or C.APP_VERSION
    try:
        release = latest_release(repo, timeout_s)
    except UpdateError as exc:
        return UpdateCheck(ok=False, current=running, error=str(exc))
    return UpdateCheck(ok=True, current=running, release=release,
                       newer=is_newer(release.tag, running))
