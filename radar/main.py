from __future__ import annotations

import json
import os
import sys
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import yaml

from . import digest
from .analyze import Analyzer
from .filters import TIER_ORDER, Filters
from .models import Assessment, Job
from .sources import Source, make_source
from .util import Http

ROOT = Path(__file__).resolve().parent.parent
STATE_PATH = ROOT / "state" / "seen.json"
PRUNE_AFTER_DAYS = 90


def load_state(path: Path) -> dict:
    return json.loads(path.read_text()) if path.exists() else {}


def save_state(path: Path, state: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(state, indent=1, ensure_ascii=False, sort_keys=True) + "\n")


def run(
    cfg: dict,
    profile: str,
    state: dict,
    today: date,
    dry_run: bool = False,
    http: Http | None = None,
    analyzer: Analyzer | None = None,
) -> dict:
    """Esegue un giro completo. Restituisce un riepilogo (usato anche dai test)."""
    http = http or Http()
    filters = Filters(cfg["filters"])
    acfg = cfg["analysis"]
    cap = acfg["dry_run_max"] if dry_run else acfg["max_per_run"]
    min_score = cfg["email"]["min_score"]
    today_s = today.isoformat()

    errors: list[tuple[str, str]] = []
    stats: dict[str, int] = {}
    candidates = []

    # 1. Elenco annunci per fonte, filtro sul titolo, scarto dei già visti
    for ccfg in cfg["companies"]:
        try:
            source = make_source(ccfg, http)
            jobs = list(source.list_jobs())
        except Exception as exc:
            errors.append((ccfg["name"], f"{type(exc).__name__}: {exc}"))
            print(f"[errore] {ccfg['name']}: {exc}", file=sys.stderr)
            continue
        stats[ccfg["name"]] = len(jobs)
        for job in jobs:
            entry = state.get(job.key)
            if entry:
                entry["last_seen"] = today_s
                continue
            if filters.title_ok(job.title):
                candidates.append((source, job))

    # 2. Filtro sede (scaricando prima le sedi quando la lista non le dice)
    located: list[tuple[Source, Job, str]] = []
    for source, job in candidates:
        if job.location_unknown:
            try:
                source.enrich(job)
            except Exception as exc:
                errors.append((job.company, f"dettaglio '{job.title}': {exc}"))
                continue
        where = filters.location(job)
        if where is None:
            state[job.key] = {"status": "fuori_sede", "first_seen": today_s, "last_seen": today_s}
        else:
            located.append((source, job, where))

    # 3. Scrematura economica sui titoli: Claude decide quali meritano la valutazione completa
    analyzer_obj = analyzer
    if located and analyzer_obj is None:  # serve sia per la scrematura sia per la valutazione
        analyzer_obj = Analyzer(acfg["model"], profile, triage_model=acfg.get("triage_model"))
    # Le sedi italiane non passano dalla scrematura: sono poche e sono quelle che contano di più,
    # quindi Claude le valuta tutte per intero. La scrematura serve solo per remoto Europa ed estero.
    kept: list[tuple[Source, Job, str]] = [x for x in located if x[2] == "italia"]
    to_triage = [x for x in located if x[2] != "italia"]
    discarded = 0
    if to_triage:
        try:
            keep_idx = analyzer_obj.triage([(job, where) for _, job, where in to_triage])
        except Exception as exc:
            errors.append(("Claude", f"scrematura: {exc}"))
            keep_idx = set()
            to_triage = []  # niente marcato come visto: si riprova al giro dopo
        for i, item in enumerate(to_triage):
            if i in keep_idx:
                kept.append(item)
            else:
                job = item[1]
                state[job.key] = {"status": "scartato_scrematura", "first_seen": today_s, "last_seen": today_s,
                                  "title": job.title, "company": job.company}
                discarded += 1
    kept.sort(key=lambda x: TIER_ORDER.get(x[2], 9))

    # 4. Valutazione completa, nell'ordine Italia > remoto Europa > estero, fino al tetto
    matches: list[tuple[Job, Assessment]] = []
    overflow: list[Job] = []
    analyzed = 0
    consecutive_failures = 0
    for source, job, where in kept:
        if analyzed >= cap or consecutive_failures >= 5:
            overflow.append(job)  # non marcato come visto: verrà ripreso al giro dopo
            continue
        try:
            if not job.description:
                source.enrich(job)
            a = analyzer_obj.assess(job, where)
        except Exception as exc:
            consecutive_failures += 1
            print(f"[errore] {job.company} '{job.title}': {exc}", file=sys.stderr)
            errors.append(("Valutazione Claude", str(exc)[:400]))
            if consecutive_failures == 5:
                errors.append(("Valutazione Claude", "interrotta dopo 5 errori consecutivi: gli annunci restanti passano al giro dopo"))
            continue
        consecutive_failures = 0
        analyzed += 1
        reason = a.bloccanti[0] if a.bloccanti else (a.lacune[0] if a.lacune else a.sintesi[:120])
        state[job.key] = {
            "status": "analizzato",
            "first_seen": today_s,
            "last_seen": today_s,
            "score": a.punteggio,
            "title": job.title,
            "company": job.company,
            "url": job.url,
            "reason": reason,
            "reported": a.punteggio >= min_score,
        }
        if a.punteggio >= min_score:
            matches.append((job, a))

    # 5. Sotto soglia non ancora comunicati (si accumulano fino alla prossima email)
    below = [
        {"key": k, **v}
        for k, v in state.items()
        if v.get("status") == "analizzato" and not v.get("reported")
    ]

    heartbeat = today.weekday() == cfg["email"].get("heartbeat_weekday", 0)
    should_send = bool(matches or errors or heartbeat)

    subject, html_body, text_body = digest.build(
        matches, below, overflow, errors, stats, min_score, discarded=discarded, dry_run=dry_run
    )

    sent = False
    if dry_run:
        (ROOT / "digest.html").write_text(html_body)
        print(text_body)
    elif should_send:
        digest.send(cfg["email"]["to"], subject, html_body, text_body)
        sent = True
        for b in below:
            state[b["key"]]["reported"] = True

    # 6. Pulizia: dimentica gli annunci spariti da più di 90 giorni
    cutoff = (today - timedelta(days=PRUNE_AFTER_DAYS)).isoformat()
    for k in [k for k, v in state.items() if v.get("last_seen", today_s) < cutoff]:
        del state[k]

    summary = {
        "stats": stats,
        "candidates": len(candidates),
        "located": len(located),
        "discarded": discarded,
        "analyzed": analyzed,
        "matches": len(matches),
        "below": len(below),
        "overflow": len(overflow),
        "errors": errors,
        "sent": sent,
        "subject": subject,
    }
    print(json.dumps({k: v for k, v in summary.items() if k != "errors"}, ensure_ascii=False))
    return summary


def main() -> None:
    cfg = yaml.safe_load((ROOT / "config.yaml").read_text())
    profile = (ROOT / "profile.md").read_text()
    dry_run = os.environ.get("DRY_RUN", "false").lower() == "true"
    state = load_state(STATE_PATH)
    today = datetime.now(ZoneInfo("Europe/Rome")).date()
    run(cfg, profile, state, today, dry_run=dry_run)
    if not dry_run:
        save_state(STATE_PATH, state)


if __name__ == "__main__":
    main()
