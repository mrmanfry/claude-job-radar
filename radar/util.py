from __future__ import annotations

import html
import re
import time
from html.parser import HTMLParser

import requests

USER_AGENT = "job-radar/1.0 (personal job alert; contact via GitHub)"
BLOCK_TAGS = {"p", "div", "br", "li", "ul", "ol", "h1", "h2", "h3", "h4", "h5", "h6", "tr", "section"}


class _TextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []

    def handle_starttag(self, tag, attrs):
        if tag == "li":
            self.parts.append("\n- ")
        elif tag in BLOCK_TAGS:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in BLOCK_TAGS:
            self.parts.append("\n")

    def handle_data(self, data):
        self.parts.append(data)


def html_to_text(raw: str | None) -> str:
    """HTML (anche doppiamente escapato, come in Greenhouse) -> testo leggibile."""
    if not raw:
        return ""
    text = html.unescape(raw)
    if "&lt;" in text or "&gt;" in text:  # Greenhouse restituisce l'HTML escapato
        text = html.unescape(text)
    parser = _TextExtractor()
    parser.feed(text)
    out = "".join(parser.parts)
    out = re.sub(r"[ \t\xa0]+", " ", out)
    out = re.sub(r" *\n *", "\n", out)
    out = re.sub(r"\n{3,}", "\n\n", out)
    return out.strip()


class Http:
    """Sessione HTTP con retry semplice e una piccola pausa tra le chiamate."""

    def __init__(self, pause: float = 0.25, tries: int = 5, timeout: int = 30) -> None:
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": USER_AGENT, "Accept": "application/json"})
        self.pause = pause
        self.tries = tries
        self.timeout = timeout

    def request(self, method: str, url: str, pause: float | None = None, **kwargs) -> requests.Response:
        last_exc: Exception | None = None
        for attempt in range(self.tries):
            wait = 2 ** attempt
            try:
                resp = self.session.request(method, url, timeout=self.timeout, **kwargs)
                if resp.status_code == 429:
                    # Troppe richieste: rispetta Retry-After, altrimenti attese crescenti (5, 10, 20, 40 s)
                    retry_after = resp.headers.get("Retry-After", "")
                    wait = int(retry_after) if retry_after.isdigit() else min(60, 5 * 2 ** attempt)
                    raise requests.HTTPError("HTTP 429 (troppe richieste)", response=resp)
                if resp.status_code in (500, 502, 503, 504):
                    raise requests.HTTPError(f"HTTP {resp.status_code}", response=resp)
                resp.raise_for_status()
                time.sleep(self.pause if pause is None else pause)
                return resp
            except requests.HTTPError as exc:
                last_exc = exc
                status = exc.response.status_code if exc.response is not None else None
                if status is not None and status < 500 and status != 429:
                    raise  # 4xx: inutile riprovare
            except requests.RequestException as exc:
                last_exc = exc
            if attempt < self.tries - 1:
                time.sleep(wait)
        assert last_exc is not None
        raise last_exc

    def get(self, url: str, **kwargs) -> requests.Response:
        return self.request("GET", url, **kwargs)

    def post(self, url: str, **kwargs) -> requests.Response:
        return self.request("POST", url, **kwargs)
