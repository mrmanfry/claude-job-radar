from __future__ import annotations

import re

from .models import Job

# Priorità di analisi: prima l'Italia, poi il remoto europeo, poi l'estero
TIER_ORDER = {"italia": 0, "remoto_europa": 1, "estero": 2}


def _pattern(terms: list[str]) -> re.Pattern | None:
    if not terms:
        return None
    escaped = [re.escape(t.lower()).replace(r"\ ", r"[\s\-/]+") for t in terms]
    return re.compile(r"\b(" + "|".join(escaped) + r")\b", re.I)


class Filters:
    def __init__(self, cfg: dict) -> None:
        self.mode = cfg.get("title_mode", "esclusioni")
        self.include = _pattern(cfg.get("title_include", []))
        self.exclude = _pattern(cfg.get("title_exclude", []))
        self.italy = _pattern(cfg["locations_italy"])
        self.europe = _pattern(cfg.get("europe_terms", []))
        self.remote_europe = bool(cfg.get("remote_europe"))
        self.abroad = bool(cfg.get("abroad"))

    def title_ok(self, title: str) -> bool:
        if self.exclude and self.exclude.search(title):
            return False
        if self.mode == "parole_chiave":
            return bool(self.include and self.include.search(title))
        return True  # "esclusioni": il resto lo giudica Claude

    def location(self, job: Job) -> str | None:
        """'italia', 'remoto_europa', 'estero' oppure None se fuori perimetro."""
        text = job.location_text
        if self.italy and self.italy.search(text):
            return "italia"
        in_europe = bool(self.europe and self.europe.search(text))
        if self.remote_europe and job.remote and in_europe:
            return "remoto_europa"
        if self.abroad and in_europe:
            return "estero"
        return None
