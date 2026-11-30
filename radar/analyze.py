from __future__ import annotations

import os

from .models import Assessment, Job

MAX_DESC_CHARS = 15000
TRIAGE_BATCH = 80

SEDE_NOTE = {
    "italia": "La sede risulta in Italia.",
    "remoto_europa": "Ruolo remoto a livello europeo: verifica nel testo se è davvero aperto a chi vive in Italia.",
    "estero": "Sede all'estero: richiede un trasferimento. Applica la regola del profilo sull'estero.",
}

# --------------------------------------------------------------------------- Valutazione completa
SYSTEM = """Sei un consulente di carriera severo. Valuti un annuncio di lavoro rispetto al profilo di un candidato \
e registri la valutazione con lo strumento valuta_annuncio. Scrivi in italiano, in modo diretto, senza enfasi.

Regole:
- Le preferenze del candidato stanno tutte nel profilo: applicale come sono scritte.
- Basati sul testo dell'annuncio e sul profilo. Per giudicare solidità e prospettive dell'azienda puoi usare \
ciò che sai di lei; in quel caso dillo nella sintesi. Se un'informazione manca, non inventarla.
- Non gonfiare i punteggi: il candidato preferisce essere contraddetto che rassicurato.
- Un bloccante è un requisito dichiarato obbligatorio che il candidato non soddisfa: lingua richiesta che non parla, \
anni minimi molto superiori ai suoi, certificazione obbligatoria, laurea specifica esclusiva. \
Con almeno un bloccante il punteggio massimo è 2.
- Se scatta una delle regole del profilo che portano a "salta", il punteggio massimo è 2 e la regola va citata nelle lacune.
- Se il livello del ruolo non è chiaro dal testo, non darlo per laterale: segnalalo come lacuna.
- Scala: 5 = ruolo nel suo perimetro, sede compatibile, livello superiore al suo attuale, nessun bloccante. \
4 = buon fit con una lacuna colmabile. 3 = plausibile ma con un dubbio serio (sede, livello, dominio). \
2 = fit debole. 1 = fuori target.
- Verdetto: "candidati" (4-5), "valuta" (3), "salta" (1-2)."""

TOOL = {
    "name": "valuta_annuncio",
    "description": "Registra la valutazione dell'annuncio rispetto al profilo del candidato.",
    "input_schema": {
        "type": "object",
        "properties": {
            "punteggio": {"type": "integer", "minimum": 1, "maximum": 5},
            "verdetto": {"type": "string", "enum": ["candidati", "valuta", "salta"]},
            "famiglia_ruolo": {
                "type": "string",
                "enum": ["customer success", "presales / value", "vendita", "deployment / AI", "altro"],
            },
            "sintesi": {
                "type": "string",
                "description": "Due frasi: cosa si fa davvero nel ruolo e perché conta o no per il candidato.",
            },
            "punti_a_favore": {"type": "array", "items": {"type": "string"}, "maxItems": 3},
            "lacune": {"type": "array", "items": {"type": "string"}, "maxItems": 3},
            "bloccanti": {
                "type": "array",
                "items": {"type": "string"},
                "description": "Requisiti obbligatori non soddisfatti. Vuoto se nessuno.",
            },
            "sede": {"type": "string", "description": "Sede e modalità, es. 'Milano, ibrido' o 'remoto Italia'."},
            "retribuzione": {"type": "string", "description": "Fascia indicata nell'annuncio, altrimenti stringa vuota."},
        },
        "required": [
            "punteggio", "verdetto", "famiglia_ruolo", "sintesi",
            "punti_a_favore", "lacune", "bloccanti", "sede", "retribuzione",
        ],
    },
}

# --------------------------------------------------------------------------- Scrematura sui titoli
TRIAGE_SYSTEM = """Fai la prima scrematura di annunci di lavoro per un candidato. Ricevi il suo profilo e un elenco \
numerato di annunci (azienda, titolo, sede, categoria della sede). Con lo strumento seleziona_annunci restituisci \
SOLO i numeri di quelli che meritano una valutazione completa. Di solito sono una minoranza.

Tieni un annuncio solo se il titolo indica uno dei ruoli a contatto con il cliente del profilo: customer success, \
presales / solution consulting / value engineering, vendita enterprise (account executive, account manager), \
deployment o adozione AI, delivery e consulenza di trasformazione. Un titolo insolito va bene se il ruolo è chiaramente \
uno di questi.

Scarta sempre:
- ingegneria e sviluppo (software, full-stack, security, platform, research, data, mobile), ricerca, data science;
- prodotto, marketing, design, finanza, legale, tasse, risorse umane, recruiting, operations interne, IT interno;
- ruoli freelance, talent pool, stage e ruoli junior (business development representative, associate);
- ruoli il cui titolo indica un mercato che richiede una lingua che il candidato non parla \
(es. DACH, Germania, Francia, Nordics, Benelux, Polonia, CEE, "German-speaking", "Dutch-speaking").

Sulla sede:
- "remoto_europa": applica le regole sopra; nel dubbio scarta.
- "estero": tieni solo ruoli senior o di leadership che potrebbero valere un trasferimento; nel dubbio scarta."""

TRIAGE_TOOL = {
    "name": "seleziona_annunci",
    "description": "Restituisce i numeri degli annunci da valutare in modo completo.",
    "input_schema": {
        "type": "object",
        "properties": {"da_valutare": {"type": "array", "items": {"type": "integer"}}},
        "required": ["da_valutare"],
    },
}


AUDIENCE = "https://api.anthropic.com"


def github_oidc_token() -> str:
    """Chiede a GitHub un token d'identità fresco (scade in ~5 minuti) per lo scambio con Anthropic."""
    import requests

    resp = requests.get(
        os.environ["ACTIONS_ID_TOKEN_REQUEST_URL"],
        params={"audience": AUDIENCE},
        headers={"Authorization": f"Bearer {os.environ['ACTIONS_ID_TOKEN_REQUEST_TOKEN']}"},
        timeout=15,
    )
    resp.raise_for_status()
    return resp.json()["value"]


def make_client():
    """Credenziali, in ordine: chiave API (se presente) oppure federazione d'identità con GitHub Actions."""
    import anthropic

    key = os.environ.get("JOB_RADAR_ANTHROPIC_KEY")
    if key:
        return anthropic.Anthropic(api_key=key, max_retries=3)

    rule = os.environ.get("ANTHROPIC_FEDERATION_RULE_ID")
    org = os.environ.get("ANTHROPIC_ORGANIZATION_ID")
    if rule and org and os.environ.get("ACTIONS_ID_TOKEN_REQUEST_URL"):
        from anthropic.lib.credentials import WorkloadIdentityCredentials

        creds = WorkloadIdentityCredentials(
            identity_token_provider=github_oidc_token,  # richiamato a ogni rinnovo: niente token scaduti nei giri lunghi
            federation_rule_id=rule,
            organization_id=org,
            service_account_id=os.environ.get("ANTHROPIC_SERVICE_ACCOUNT_ID") or None,
            workspace_id=os.environ.get("ANTHROPIC_WORKSPACE_ID") or None,
        )
        return anthropic.Anthropic(credentials=creds, max_retries=3)

    raise RuntimeError(
        "Nessuna credenziale per Claude: configura la federazione (variabili ANTHROPIC_FEDERATION_RULE_ID e "
        "ANTHROPIC_ORGANIZATION_ID, permesso id-token: write) oppure il secret JOB_RADAR_ANTHROPIC_KEY."
    )


class Analyzer:
    def __init__(self, model: str, profile: str, triage_model: str | None = None, client=None) -> None:
        self.model = model
        self.triage_model = triage_model or model
        self.profile = profile
        self.client = client if client is not None else make_client()

    def _call(self, model: str, system: str, tool: dict, user: str, max_tokens: int) -> dict:
        # Haiku 5.5 e Sonnet 5.5 non accettano lo strumento forzato: lo chiediamo nel testo e lo verifichiamo
        resp = self.client.messages.create(
            model=model,
            max_tokens=max_tokens + 8000,  # margine per l'eventuale ragionamento esteso
            system=system,
            tools=[tool],
            tool_choice={"type": "auto"},
            messages=[{"role": "user", "content": f"{user}\n\nRispondi esclusivamente chiamando lo strumento {tool['name']}."}],
        )
        for block in resp.content:
            if getattr(block, "type", None) == "tool_use" and getattr(block, "name", tool["name"]) == tool["name"]:
                return block.input
        raise RuntimeError(f"{model} non ha usato lo strumento {tool['name']}")

    def triage(self, items: list[tuple[Job, str]]) -> set[int]:
        """Restituisce gli indici (sulla lista ricevuta) degli annunci da valutare in modo completo."""
        keep: set[int] = set()
        for start in range(0, len(items), TRIAGE_BATCH):
            batch = items[start:start + TRIAGE_BATCH]
            lines = [
                f"{i} | {job.company} | {job.title} | {job.location_text or 'sede non indicata'} | {tier}"
                for i, (job, tier) in enumerate(batch)
            ]
            user = f"<profilo>\n{self.profile}\n</profilo>\n\n<annunci>\n" + "\n".join(lines) + "\n</annunci>"
            data = self._call(self.triage_model, TRIAGE_SYSTEM, TRIAGE_TOOL, user, 1500)
            keep |= {start + i for i in data.get("da_valutare", []) if isinstance(i, int) and 0 <= i < len(batch)}
        return keep

    def assess(self, job: Job, tier: str) -> Assessment:
        desc = job.description[:MAX_DESC_CHARS] or "(descrizione non disponibile)"
        user = (
            f"<profilo>\n{self.profile}\n</profilo>\n\n"
            f"<annuncio>\nAzienda: {job.company}\nTitolo: {job.title}\n"
            f"Sedi: {job.location_text or 'non indicate'}\n{SEDE_NOTE.get(tier, '')}\n\n{desc}\n</annuncio>"
        )
        data = self._call(self.model, SYSTEM, TOOL, user, 1200)
        score = max(1, min(5, int(data["punteggio"])))
        if data.get("bloccanti"):
            score = min(score, 2)
        return Assessment(
            punteggio=score,
            verdetto=data["verdetto"],
            famiglia_ruolo=data["famiglia_ruolo"],
            sintesi=data["sintesi"].strip(),
            punti_a_favore=list(data.get("punti_a_favore") or []),
            lacune=list(data.get("lacune") or []),
            bloccanti=list(data.get("bloccanti") or []),
            sede=data.get("sede", ""),
            retribuzione=data.get("retribuzione", ""),
        )
