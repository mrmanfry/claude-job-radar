"""Test offline: risposte di esempio per ogni sistema, Claude simulato, nessuna email."""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import yaml

from radar import main as radar_main
from radar.filters import Filters
from radar.main import run
from radar.models import Job
from radar.util import html_to_text

ROOT = Path(__file__).resolve().parent.parent
CFG = yaml.safe_load((ROOT / "config.yaml").read_text())
# I test usano un elenco fisso di aziende, uno per ogni lettore, indipendente dalla configurazione reale
CFG["companies"] = [
    {"name": "Anthropic", "ats": "greenhouse", "board": "anthropic"},
    {"name": "Mistral AI", "ats": "lever", "board": "mistral"},
    {"name": "n8n", "ats": "ashby", "board": "n8n"},
    {"name": "ServiceNow", "ats": "smartrecruiters", "board": "ServiceNow"},
    {"name": "Salesforce", "ats": "workday", "host": "salesforce.wd12.myworkdayjobs.com",
     "tenant": "salesforce", "site": "External_Career_Site", "countries": ["Italy"]},
]

GH_LIST = {"jobs": [
    {"id": 101, "title": "Applied AI Architect, Industries", "absolute_url": "https://job-boards.greenhouse.io/anthropic/jobs/101",
     "location": {"name": "Milan, Italy"}, "first_published": "2026-11-28T09:00:00Z"},
    {"id": 102, "title": "Senior Software Engineer, Inference", "absolute_url": "https://x/102", "location": {"name": "Milan, Italy"}},
    {"id": 103, "title": "Customer Success Manager", "absolute_url": "https://x/103", "location": {"name": "Paris, France"}},
    {"id": 104, "title": "Solutions Architect", "absolute_url": "https://x/104", "location": {"name": "Remote - EMEA"}},
]}
GH_DETAIL = {
    "101": {"content": "&lt;p&gt;You will be a &lt;strong&gt;pre-sales architect&lt;/strong&gt;.&lt;/p&gt;&lt;ul&gt;&lt;li&gt;Fluent Italian&lt;/li&gt;&lt;/ul&gt;",
            "offices": [{"name": "Milan", "location": "Milan, Italy"}]},
    "103": {"content": "<p>French required</p>", "offices": [{"name": "Paris", "location": "Paris, France"}]},
    "104": {"content": "<p>Remote across Europe. Italian a plus.</p>", "offices": []},
}
LEVER = [
    {"id": "lv1", "text": "Deployment Strategist, Italy", "hostedUrl": "https://jobs.lever.co/mistral/lv1",
     "categories": {"location": "Milan", "allLocations": ["Milan", "Paris"]}, "workplaceType": "hybrid",
     "createdAt": 1764500000000, "descriptionPlain": "Help Italian enterprises deploy AI.",
     "lists": [{"text": "Requirements", "content": "<li>Italian and English</li>"}], "country": "IT"},
    {"id": "lv2", "text": "Account Executive, DACH", "hostedUrl": "https://x/lv2",
     "categories": {"location": "Munich"}, "workplaceType": "onsite", "descriptionPlain": "German required"},
]
ASHBY = {"jobs": [
    {"id": "as1", "title": "Customer Success Manager - EMEA", "location": "Europe", "isRemote": True, "workplaceType": "Remote",
     "jobUrl": "https://jobs.ashbyhq.com/n8n/as1", "publishedAt": "2026-11-27", "descriptionPlain": "Remote in Europe.",
     "compensation": {"compensationTierSummary": "€80K – €100K"}, "isListed": True},
    {"id": "as2", "title": "Product Designer", "location": "Berlin", "jobUrl": "https://x/as2", "isListed": True},
]}
SR_LIST = {"totalFound": 2, "content": [
    {"id": "sr1", "name": "Customer Success Manager", "releasedDate": "2026-11-26T10:00:00Z",
     "location": {"city": "Rome", "country": "it", "fullLocation": "Rome, Lazio, Italy", "remote": False}},
    {"id": "sr2", "name": "Recruiter", "location": {"city": "Milan", "country": "it"}},
]}
SR_DETAIL = {"sr1": {"postingUrl": "https://jobs.smartrecruiters.com/ServiceNow/sr1",
                     "jobAd": {"sections": {"jobDescription": {"text": "<p>Own adoption for Italian enterprise accounts.</p>"}}}}}
WD_FACETS = {"total": 3000, "jobPostings": [], "facets": [{"facetParameter": "locationMainGroup", "values": [
    {"facetParameter": "locationCountry", "values": [{"descriptor": "Italy", "id": "it123"}, {"descriptor": "Spain", "id": "es9"}]}]}]}
WD_LIST = {"total": 2, "jobPostings": [
    {"title": "AI Deployment Strategist, Italian Speaking", "externalPath": "/job/Italy---Milan/AI-Deployment-Strategist_JR366184",
     "locationsText": "Italy - Milan", "postedOn": "Posted 2 Days Ago"},
    {"title": "Solution Engineer", "externalPath": "/job/Multi/Solution-Engineer_JR1", "locationsText": "2 Locations"},
]}
WD_DETAIL = {
    "/job/Italy---Milan/AI-Deployment-Strategist_JR366184": {"jobPostingInfo": {
        "jobDescription": "<p>Strategic builder</p>", "location": "Italy - Milan",
        "externalUrl": "https://salesforce.wd12.myworkdayjobs.com/External_Career_Site/job/x_JR366184"}},
    "/job/Multi/Solution-Engineer_JR1": {"jobPostingInfo": {
        "jobDescription": "<p>SE</p>", "location": "Spain - Madrid", "additionalLocations": ["Italy - Rome"]}},
}


class FakeResp:
    def __init__(self, data):
        self._data = data

    def json(self):
        return self._data


class FakeHttp:
    def __init__(self):
        self.calls = []

    def get(self, url, **kw):
        self.calls.append(("GET", url))
        if "boards-api." in url and "greenhouse.io" in url:
            board = url.split("/boards/")[1].split("/")[0]
            if url.endswith("/jobs"):
                return FakeResp(GH_LIST if board == "anthropic" else {"jobs": []})
            return FakeResp(GH_DETAIL[url.rsplit("/", 1)[1]])
        if "api.lever.co" in url:
            return FakeResp(LEVER)
        if "api.ashbyhq.com" in url:
            return FakeResp(ASHBY if url.endswith("/n8n") else {"jobs": []})
        if "api.smartrecruiters.com" in url:
            if url.endswith("/postings"):
                return FakeResp(SR_LIST)
            return FakeResp(SR_DETAIL[url.rsplit("/", 1)[1]])
        if "myworkdayjobs.com" in url:
            path = url.split("External_Career_Site", 1)[1]
            return FakeResp(WD_DETAIL[path])
        raise AssertionError(f"URL inattesa {url}")

    def post(self, url, **kw):
        self.calls.append(("POST", url))
        assert url.endswith("/wday/cxs/salesforce/External_Career_Site/jobs")
        body = kw["json"]
        if body["limit"] == 1:
            return FakeResp(WD_FACETS)
        assert body["appliedFacets"] == {"locationCountry": ["it123"]}  # filtro per paese applicato
        return FakeResp(WD_LIST if body["offset"] == 0 else {"jobPostings": []})


class FakeAnalyzer:
    """Scrematura: scarta l'estero con 'DACH' nel titolo. Voto: 4 in Italia, 2 altrove o con bloccante."""

    def __init__(self):
        self.seen = []
        self.triaged = []

    def triage(self, items):
        self.triaged = [(j.title, t) for j, t in items]
        return {i for i, (j, t) in enumerate(items) if not (t == "estero" and "DACH" in j.title)}

    def assess(self, job, where):
        from radar.models import Assessment

        self.seen.append((job.title, where))
        blocked = any(w in job.description for w in ("French required", "German required"))
        score = 2 if blocked or where != "italia" else 4
        return Assessment(score, "candidati" if score >= 4 else ("valuta" if score == 3 else "salta"),
                          "deployment / AI", f"Sintesi di {job.title}.", ["fit"], ["gap"],
                          ["Francese obbligatorio"] if blocked else [], where, "")


def test_html_to_text_handles_double_escaped_greenhouse():
    txt = html_to_text(GH_DETAIL["101"]["content"])
    assert "pre-sales architect" in txt and "- Fluent Italian" in txt and "<" not in txt


def test_filters():
    f = Filters(CFG["filters"])
    assert f.title_ok("Senior Customer Success Manager")
    assert f.title_ok("Renewals Manager")              # titolo insolito: in modalità esclusioni passa
    assert f.title_ok("Account Executive, Early Stage")
    assert not f.title_ok("Senior Software Engineer, Deployment")
    assert not f.title_ok("Customer Success Intern")
    assert f.title_ok("International Account Manager")  # 'intern' non deve scattare su 'international'
    assert f.location(Job("x", "1", "t", "u", ["Paris, France"])) == "estero"
    assert f.location(Job("x", "1", "t", "u", ["Rio de Janeiro, Brazil"])) is None
    assert f.location(Job("x", "1", "t", "u", ["San Francisco, CA"])) is None
    kw = Filters({**CFG["filters"], "title_mode": "parole_chiave"})
    assert not kw.title_ok("Renewals Manager") and kw.title_ok("Customer Success Manager")
    assert f.location(Job("x", "1", "t", "u", ["Bucharest, Romania"])) is None  # 'roma' non deve scattare su 'Romania'
    assert f.location(Job("x", "1", "t", "u", ["Rome, Lazio, Italy"])) == "italia"
    assert f.location(Job("x", "1", "t", "u", ["Remote - EMEA"], remote=True)) == "remoto_europa"
    assert f.location(Job("x", "1", "t", "u", ["EMEA"], remote=False)) == "estero"  # ufficio europeo, non remoto


def test_full_run_then_dedup(tmp_path, monkeypatch):
    monkeypatch.setattr(radar_main, "ROOT", tmp_path)
    sent = []
    monkeypatch.setattr(radar_main.digest, "send", lambda *a: sent.append(a))
    state: dict = {}
    an = FakeAnalyzer()

    s1 = run(CFG, "profilo", state, date(2026, 12, 1), http=FakeHttp(), analyzer=an)  # martedì
    assert sorted(an.seen) == sorted([
        ("Applied AI Architect, Industries", "italia"),            # Greenhouse, Milano
        ("Customer Success Manager", "estero"),                     # Greenhouse, Parigi (francese obbligatorio)
        ("Solutions Architect", "remoto_europa"),                   # Greenhouse, remoto EMEA
        ("Deployment Strategist, Italy", "italia"),                 # Lever, Milano
        ("Customer Success Manager - EMEA", "remoto_europa"),       # Ashby
        ("Customer Success Manager", "italia"),                     # SmartRecruiters, Roma
        ("AI Deployment Strategist, Italian Speaking", "italia"),   # Workday, Milano
        ("Solution Engineer", "italia"),                            # Workday, sede scoperta dai dettagli (Roma)
    ])
    # La scrematura vede solo remoto Europa ed estero; titoli esclusi a monte non ci arrivano
    assert {t for _, t in an.triaged} <= {"remoto_europa", "estero"} and an.triaged
    triaged = {t for t, _ in an.triaged}
    assert "Senior Software Engineer, Inference" not in triaged and "Product Designer" not in triaged
    assert "Mistral AI:lv2" not in state  # "DACH" nel titolo: escluso prima ancora della scrematura
    # Ordine: prima tutte le sedi italiane
    tiers = [w for _, w in an.seen]
    assert tiers == sorted(tiers, key=lambda w: {"italia": 0, "remoto_europa": 1, "estero": 2}[w])
    assert s1["matches"] == 5 and s1["below"] == 3 and s1["discarded"] == 0 and s1["sent"] and not s1["errors"]
    assert all(v["reported"] for v in state.values() if v.get("status") == "analizzato")

    # Secondo giro con le stesse offerte: niente da analizzare, niente email (non è lunedì)
    an2 = FakeAnalyzer()
    s2 = run(CFG, "profilo", state, date(2026, 12, 2), http=FakeHttp(), analyzer=an2)
    assert an2.seen == [] and s2["matches"] == 0 and not s2["sent"]


def test_cap_and_overflow(tmp_path, monkeypatch):
    monkeypatch.setattr(radar_main, "ROOT", tmp_path)
    cfg = json.loads(json.dumps(CFG))
    cfg["analysis"]["dry_run_max"] = 2
    state: dict = {}
    s = run(cfg, "profilo", state, date(2026, 12, 1), dry_run=True, http=FakeHttp(), analyzer=FakeAnalyzer())
    assert s["analyzed"] == 2 and s["overflow"] == 6 and not s["sent"]
    assert (tmp_path / "digest.html").exists()


def test_source_error_is_reported(tmp_path, monkeypatch):
    monkeypatch.setattr(radar_main, "ROOT", tmp_path)
    monkeypatch.setattr(radar_main.digest, "send", lambda *a: None)

    class Broken(FakeHttp):
        def post(self, url, **kw):
            raise RuntimeError("Workday ha cambiato formato")

    s = run(CFG, "profilo", {}, date(2026, 12, 1), http=Broken(), analyzer=FakeAnalyzer())
    assert ("Salesforce", "RuntimeError: Workday ha cambiato formato") in s["errors"]
    assert "fonti in errore" in s["subject"] and s["sent"]


def test_analyzer_parses_tool_output():
    from radar.analyze import Analyzer

    class FakeClient:
        class messages:
            @staticmethod
            def create(**kw):
                block = SimpleNamespace(type="tool_use", name="valuta_annuncio", input={
                    "punteggio": 5, "verdetto": "candidati", "famiglia_ruolo": "vendita", "sintesi": " Ok. ",
                    "punti_a_favore": ["a"], "lacune": [], "bloccanti": ["Francese obbligatorio"],
                    "sede": "Roma", "retribuzione": ""})
                return SimpleNamespace(content=[block])

    a = Analyzer("m", "profilo", client=FakeClient()).assess(Job("X", "1", "AE", "u", ["Rome"]), "italia")
    assert a.punteggio == 2 and a.sintesi == "Ok."  # un bloccante limita il punteggio a 2


def test_triage_batches_and_maps_indices():
    from radar import analyze as an_mod
    from radar.analyze import Analyzer

    calls = []

    class FakeClient:
        class messages:
            @staticmethod
            def create(**kw):
                calls.append(kw)
                assert kw["model"] == "piccolo" and kw["tools"][0]["name"] == "seleziona_annunci"
                # tiene il primo e un indice fuori intervallo (da ignorare)
                return SimpleNamespace(content=[SimpleNamespace(type="tool_use", input={"da_valutare": [0, 999]})])

    jobs = [(Job("X", str(i), f"Ruolo {i}", "u", ["Rome"]), "italia") for i in range(an_mod.TRIAGE_BATCH + 5)]
    keep = Analyzer("grande", "profilo", triage_model="piccolo", client=FakeClient()).triage(jobs)
    assert len(calls) == 2 and keep == {0, an_mod.TRIAGE_BATCH}


def test_make_client_credentials(monkeypatch):
    import pytest
    from radar import analyze

    for var in ("JOB_RADAR_ANTHROPIC_KEY", "ANTHROPIC_FEDERATION_RULE_ID", "ANTHROPIC_ORGANIZATION_ID",
                "ACTIONS_ID_TOKEN_REQUEST_URL", "ANTHROPIC_API_KEY"):
        monkeypatch.delenv(var, raising=False)
    with pytest.raises(RuntimeError):
        analyze.make_client()

    # Federazione: il client si costruisce senza chiave e senza chiamate di rete
    monkeypatch.setenv("ANTHROPIC_FEDERATION_RULE_ID", "fdrl_test")
    monkeypatch.setenv("ANTHROPIC_ORGANIZATION_ID", "00000000-0000-0000-0000-000000000000")
    monkeypatch.setenv("ANTHROPIC_SERVICE_ACCOUNT_ID", "svac_test")
    monkeypatch.setenv("ANTHROPIC_WORKSPACE_ID", "")
    monkeypatch.setenv("ACTIONS_ID_TOKEN_REQUEST_URL", "https://example.invalid/token?api-version=2.0")
    monkeypatch.setenv("ACTIONS_ID_TOKEN_REQUEST_TOKEN", "x")
    client = analyze.make_client()
    assert client.api_key is None

    # Chiave API: ha la precedenza
    monkeypatch.setenv("JOB_RADAR_ANTHROPIC_KEY", "sk-ant-test")
    assert analyze.make_client().api_key == "sk-ant-test"


def test_call_uses_auto_tool_and_skips_thinking_blocks():
    from radar.analyze import Analyzer

    class FakeClient:
        class messages:
            @staticmethod
            def create(**kw):
                assert kw["tool_choice"] == {"type": "auto"}
                block = SimpleNamespace(type="tool_use", name="valuta_annuncio", input={
                    "punteggio": 4, "verdetto": "candidati", "famiglia_ruolo": "vendita", "sintesi": "Ok.",
                    "punti_a_favore": [], "lacune": [], "bloccanti": [], "sede": "Roma", "retribuzione": ""})
                return SimpleNamespace(content=[SimpleNamespace(type="thinking"), block])

    a = Analyzer("m", "profilo", client=FakeClient()).assess(Job("X", "1", "AE", "u", ["Rome"]), "italia")
    assert a.punteggio == 4


def test_assess_failures_stop_after_five(tmp_path, monkeypatch):
    monkeypatch.setattr(radar_main, "ROOT", tmp_path)
    monkeypatch.setattr(radar_main.digest, "send", lambda *a: None)

    class Failing(FakeAnalyzer):
        def assess(self, job, where):
            self.seen.append(job.title)
            raise RuntimeError("Error code: 400 - qualcosa")

    an = Failing()
    s = run(CFG, "profilo", {}, date(2026, 12, 1), http=FakeHttp(), analyzer=an)
    assert len(an.seen) == 5 and s["analyzed"] == 0 and s["overflow"] == 3
    subject, html_body, _ = radar_main.digest.build([], [], [], s["errors"], {}, 3)
    assert "(5 volte)" in html_body and "interrotta dopo 5 errori" in html_body


def test_greenhouse_eu_usa_l_istanza_eu_e_ripiega_su_quella_standard():
    from radar.sources import Greenhouse

    http = FakeHttp()
    src = Greenhouse({"name": "Exein", "ats": "greenhouse", "board": "anthropic", "region": "eu"}, http)
    assert len(list(src.list_jobs())) > 0
    assert http.calls[0][1].startswith("https://boards-api.eu.greenhouse.io/")

    class EuGiu(FakeHttp):
        def get(self, url, **kw):
            if "boards-api.eu." in url:
                self.calls.append(("GET", url))
                raise RuntimeError("404")
            return super().get(url, **kw)

    http2 = EuGiu()
    src2 = Greenhouse({"name": "Exein", "ats": "greenhouse", "board": "anthropic", "region": "eu"}, http2)
    assert len(list(src2.list_jobs())) > 0
    assert src2.base.startswith("https://boards-api.greenhouse.io/")
