"""Lettura degli annunci dai sistemi di recruiting (ATS) delle aziende.

Ogni fonte espone due metodi:
- list_jobs(): elenco leggero di tutti gli annunci aperti
- enrich(job): scarica i dettagli (descrizione, sedi) solo per i candidati che passano il filtro sul titolo
"""
from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Iterator

from .models import Job
from .util import Http, html_to_text


class Source:
    def __init__(self, cfg: dict, http: Http) -> None:
        self.cfg = cfg
        self.name: str = cfg["name"]
        self.http = http

    def list_jobs(self) -> Iterator[Job]:
        raise NotImplementedError

    def enrich(self, job: Job) -> None:
        """Di default la lista contiene già tutto."""


def _remote_from(*texts: str | None) -> bool:
    return any(t and "remote" in t.lower() for t in texts)


# --------------------------------------------------------------------------- Greenhouse
class Greenhouse(Source):
    """Job Board API pubblica: https://boards-api.greenhouse.io/v1/boards/{board}/jobs"""

    US = "https://boards-api.greenhouse.io/v1/boards"
    EU = "https://boards-api.eu.greenhouse.io/v1/boards"  # bacheche su job-boards.eu.greenhouse.io

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.base = self.EU if self.cfg.get("region") == "eu" else self.US

    def list_jobs(self) -> Iterator[Job]:
        try:
            data = self.http.get(f"{self.base}/{self.cfg['board']}/jobs").json()
        except Exception as exc:
            if self.base != self.EU:
                raise
            # riserva: se l'istanza EU non risponde, prova quella standard
            self.base = self.US
            try:
                data = self.http.get(f"{self.base}/{self.cfg['board']}/jobs").json()
            except Exception as exc2:
                raise RuntimeError(f"EU: {exc}; US: {exc2}") from exc2
        for j in data.get("jobs", []):
            loc = (j.get("location") or {}).get("name") or ""
            yield Job(
                company=self.name,
                source_id=str(j["id"]),
                title=j.get("title", "").strip(),
                url=j.get("absolute_url", ""),
                locations=[loc] if loc else [],
                remote=_remote_from(loc),
                posted_at=j.get("first_published") or j.get("updated_at"),
            )

    def enrich(self, job: Job) -> None:
        d = self.http.get(f"{self.base}/{self.cfg['board']}/jobs/{job.source_id}").json()
        job.description = html_to_text(d.get("content"))
        offices = [o.get("location") or o.get("name") for o in d.get("offices", []) or []]
        job.locations = list(dict.fromkeys(job.locations + [o for o in offices if o]))
        job.remote = job.remote or _remote_from(*job.locations)


# --------------------------------------------------------------------------- Lever
class Lever(Source):
    """Postings API pubblica: https://api.lever.co/v0/postings/{board}?mode=json (istanza EU come riserva)."""

    hosts = ("https://api.lever.co", "https://api.eu.lever.co")

    def list_jobs(self) -> Iterator[Job]:
        data = None
        failures: list[str] = []
        for host in self.hosts:
            try:
                data = self.http.get(f"{host}/v0/postings/{self.cfg['board']}", params={"mode": "json"}).json()
                break
            except Exception as exc:  # 404 sull'istanza sbagliata
                failures.append(f"{host}: {exc}")
        if data is None:
            raise RuntimeError("Lever non raggiungibile — " + " | ".join(failures))

        for p in data:
            cats = p.get("categories") or {}
            locs = cats.get("allLocations") or ([cats["location"]] if cats.get("location") else [])
            if p.get("country"):
                locs = locs + [p["country"]]
            parts = [p.get("descriptionPlain") or ""]
            for block in p.get("lists") or []:
                parts.append(block.get("text", ""))
                parts.append(html_to_text(block.get("content")))
            parts.append(p.get("additionalPlain") or "")
            created = p.get("createdAt")
            yield Job(
                company=self.name,
                source_id=str(p["id"]),
                title=(p.get("text") or "").strip(),
                url=p.get("hostedUrl", ""),
                locations=locs,
                remote=(p.get("workplaceType") == "remote") or _remote_from(*locs),
                posted_at=datetime.fromtimestamp(created / 1000, tz=timezone.utc).isoformat() if created else None,
                description="\n\n".join(x for x in parts if x).strip(),
            )


# --------------------------------------------------------------------------- Ashby
class Ashby(Source):
    """Posting API pubblica: https://api.ashbyhq.com/posting-api/job-board/{board}"""

    def list_jobs(self) -> Iterator[Job]:
        url = f"https://api.ashbyhq.com/posting-api/job-board/{self.cfg['board']}"
        data = self.http.get(url, params={"includeCompensation": "true"}).json()
        for j in data.get("jobs", []):
            if j.get("isListed") is False:
                continue
            locs = [j.get("location") or ""]
            locs += [s.get("location") for s in j.get("secondaryLocations") or [] if s.get("location")]
            country = (((j.get("address") or {}).get("postalAddress") or {}).get("addressCountry"))
            if country:
                locs.append(country)
            desc = j.get("descriptionPlain") or html_to_text(j.get("descriptionHtml"))
            comp = (j.get("compensation") or {}).get("compensationTierSummary")
            if comp:
                desc += f"\n\nRetribuzione indicata: {comp}"
            yield Job(
                company=self.name,
                source_id=str(j.get("id") or j.get("jobUrl")),
                title=(j.get("title") or "").strip(),
                url=j.get("jobUrl") or j.get("applyUrl") or "",
                locations=[x for x in locs if x],
                remote=bool(j.get("isRemote")) or j.get("workplaceType") == "Remote" or _remote_from(*locs),
                posted_at=j.get("publishedAt"),
                description=desc,
            )


# --------------------------------------------------------------------------- SmartRecruiters
class SmartRecruiters(Source):
    """Posting API pubblica: https://api.smartrecruiters.com/v1/companies/{board}/postings"""

    base = "https://api.smartrecruiters.com/v1/companies"

    def list_jobs(self) -> Iterator[Job]:
        board = self.cfg["board"]
        offset, limit = 0, 100
        while True:
            params = {"limit": limit, "offset": offset}
            if self.cfg.get("country"):
                params["country"] = self.cfg["country"]
            data = self.http.get(f"{self.base}/{board}/postings", params=params).json()
            content = data.get("content") or []
            for p in content:
                loc = p.get("location") or {}
                country = (loc.get("country") or "").lower()
                label = loc.get("fullLocation") or ", ".join(x for x in (loc.get("city"), loc.get("region")) if x)
                locs = [label] if label else []
                if country == "it":
                    locs.append("Italy")
                remote = bool(loc.get("remote"))
                if remote:
                    locs.append("Remote")
                yield Job(
                    company=self.name,
                    source_id=str(p["id"]),
                    title=(p.get("name") or "").strip(),
                    url=f"https://jobs.smartrecruiters.com/{board}/{p['id']}",
                    locations=locs,
                    remote=remote,
                    posted_at=p.get("releasedDate"),
                )
            offset += limit
            total = data.get("totalFound") or 0
            if not content or offset >= total or offset >= 3000:
                break

    def enrich(self, job: Job) -> None:
        d = self.http.get(f"{self.base}/{self.cfg['board']}/postings/{job.source_id}").json()
        sections = ((d.get("jobAd") or {}).get("sections")) or {}
        order = ("jobDescription", "qualifications", "additionalInformation", "companyDescription")
        job.description = "\n\n".join(
            html_to_text((sections.get(k) or {}).get("text")) for k in order if sections.get(k)
        )
        job.url = d.get("postingUrl") or job.url


# --------------------------------------------------------------------------- Workday
class Workday(Source):
    """Endpoint JSON (non ufficiale) che alimenta i siti carriere Workday.

    Lista:    POST https://{host}/wday/cxs/{tenant}/{site}/jobs
    Dettaglio: GET https://{host}/wday/cxs/{tenant}/{site}{externalPath}
    """

    MULTI = re.compile(r"^\s*\d+\s+locations?\s*$", re.I)

    @property
    def api(self) -> str:
        c = self.cfg
        return f"https://{c['host']}/wday/cxs/{c['tenant']}/{c['site']}"

    def _post(self, body: dict) -> dict:
        return self.http.post(f"{self.api}/jobs", json=body, headers={"Content-Type": "application/json"},
                              pause=float(self.cfg.get("pause", 1.0))).json()

    @staticmethod
    def _country_facets(facets: list, wanted: set[str]) -> dict[str, list[str]]:
        """Trova nei filtri di Workday gli ID dei paesi richiesti (es. Italy), ovunque siano annidati."""
        found: dict[str, list[str]] = {}

        def walk(items, param):
            for f in items or []:
                p = f.get("facetParameter") or param
                if f.get("id") and (f.get("descriptor") or "").strip().lower() in wanted and p and "location" in p.lower():
                    found.setdefault(p, []).append(f["id"])
                walk(f.get("values"), p)

        walk(facets, None)
        return found

    def list_jobs(self) -> Iterator[Job]:
        c = self.cfg
        offset, limit, total = 0, 20, None
        max_pages = int(c.get("max_pages", 200))
        applied: dict = {}
        countries = {x.lower() for x in c.get("countries", [])}
        if countries:
            # Una richiesta per leggere i filtri disponibili: con il filtro per paese le pagine scendono di molto
            first = self._post({"appliedFacets": {}, "limit": 1, "offset": 0, "searchText": ""})
            applied = self._country_facets(first.get("facets") or [], countries)
            if not applied:
                raise RuntimeError(f"Workday: filtro paese {sorted(countries)} non trovato tra i filtri del sito")
        for _ in range(max_pages):
            data = self._post({"appliedFacets": applied, "limit": limit, "offset": offset, "searchText": c.get("search_text", "")})
            if total is None:
                total = data.get("total") or 0  # Workday lo restituisce solo alla prima pagina
            posts = data.get("jobPostings") or []
            for p in posts:
                path = p.get("externalPath") or ""
                loc = p.get("locationsText") or ""
                multi = bool(self.MULTI.match(loc))
                yield Job(
                    company=self.name,
                    source_id=path.rsplit("_", 1)[-1] if "_" in path else path,
                    title=(p.get("title") or "").strip(),
                    url=f"https://{c['host']}/{c['site']}{path}",
                    locations=[] if multi else [loc],
                    remote=_remote_from(loc),
                    posted_at=p.get("postedOn"),
                    location_unknown=multi,
                    extra={"path": path},
                )
            offset += limit
            if not posts or offset >= total:
                break

    def enrich(self, job: Job) -> None:
        d = self.http.get(f"{self.api}{job.extra['path']}", pause=float(self.cfg.get("pause", 1.0))).json()
        info = d.get("jobPostingInfo") or {}
        job.description = html_to_text(info.get("jobDescription"))
        locs = [info.get("location")] + list(info.get("additionalLocations") or [])
        job.locations = [x for x in locs if x] or job.locations
        job.location_unknown = False
        job.remote = job.remote or _remote_from(*job.locations, info.get("remoteType"))
        job.url = info.get("externalUrl") or job.url


SOURCES = {
    "greenhouse": Greenhouse,
    "lever": Lever,
    "ashby": Ashby,
    "smartrecruiters": SmartRecruiters,
    "workday": Workday,
}


def make_source(cfg: dict, http: Http) -> Source:
    try:
        return SOURCES[cfg["ats"]](cfg, http)
    except KeyError:
        raise ValueError(f"Sistema non supportato per {cfg.get('name')}: {cfg.get('ats')}")
