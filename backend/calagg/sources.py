"""Where calendar data comes from: a link, an iCloud account or the demo."""

import requests

from .config import Calendar

MAX_BYTES = 25 * 1024 * 1024


class FeedError(Exception):
    """A download problem, worded so that it never contains a link or password."""


def send(method: str, url: str, **options) -> tuple[requests.Response, bytes]:
    try:
        with requests.request(method, url, timeout=(10, 30), stream=True, **options) as response:
            body = bytearray()
            for chunk in response.iter_content(65536):
                body += chunk
                if len(body) > MAX_BYTES:
                    raise FeedError("the answer is too large")
            return response, bytes(body)
    except requests.RequestException as exc:
        # requests puts the full URL in its messages, so report only the type.
        raise FeedError(f"could not connect ({type(exc).__name__})") from None


def download(calendar: Calendar) -> bytes:
    if calendar.account:
        from . import icloud

        return icloud.fetch_events(calendar)
    if calendar.url.startswith("demo:"):
        from .demo import demo_events

        return demo_events(calendar.url.removeprefix("demo:"))
    response, body = send("GET", calendar.url)
    if response.status_code != 200:
        raise FeedError(f"server answered {response.status_code}")
    return body
