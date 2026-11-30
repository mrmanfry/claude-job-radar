from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class Job:
    company: str
    source_id: str
    title: str
    url: str
    locations: list[str] = field(default_factory=list)
    remote: bool = False
    posted_at: str | None = None
    description: str = ""
    # True quando la fonte non dice ancora le sedi (es. Workday "3 Locations"): servono i dettagli
    location_unknown: bool = False
    # Dati grezzi utili alla fonte per scaricare i dettagli
    extra: dict = field(default_factory=dict)

    @property
    def key(self) -> str:
        return f"{self.company}:{self.source_id}"

    @property
    def location_text(self) -> str:
        return " | ".join(loc for loc in self.locations if loc)


@dataclass
class Assessment:
    punteggio: int
    verdetto: str
    famiglia_ruolo: str
    sintesi: str
    punti_a_favore: list[str]
    lacune: list[str]
    bloccanti: list[str]
    sede: str
    retribuzione: str
