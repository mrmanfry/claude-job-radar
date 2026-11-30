"""Costruzione e invio dell'email di riepilogo."""
from __future__ import annotations

import html
import os
import smtplib
from email.message import EmailMessage

from .models import Assessment, Job

VERDICT_LABEL = {"candidati": "Candidati", "valuta": "Valuta", "salta": "Salta"}
VERDICT_COLOR = {"candidati": "#1f7a4d", "valuta": "#a86b00", "salta": "#8a8a8a"}


def _e(s: str) -> str:
    return html.escape(s or "")


def _card(job: Job, a: Assessment) -> str:
    def bullets(items: list[str], color: str = "#333") -> str:
        return "".join(f'<li style="color:{color};margin:2px 0">{_e(i)}</li>' for i in items)

    rows = []
    if a.punti_a_favore:
        rows.append(f'<div style="margin-top:8px"><b>A favore</b><ul style="margin:4px 0 0 18px;padding:0">{bullets(a.punti_a_favore)}</ul></div>')
    if a.lacune:
        rows.append(f'<div style="margin-top:6px"><b>Lacune</b><ul style="margin:4px 0 0 18px;padding:0">{bullets(a.lacune)}</ul></div>')
    if a.bloccanti:
        rows.append(f'<div style="margin-top:6px;color:#b42318"><b>Bloccanti</b><ul style="margin:4px 0 0 18px;padding:0">{bullets(a.bloccanti, "#b42318")}</ul></div>')
    meta = " · ".join(x for x in (a.sede, a.famiglia_ruolo, a.retribuzione) if x)
    color = VERDICT_COLOR.get(a.verdetto, "#555")
    return f"""
<div style="border:1px solid #e3e3e3;border-radius:10px;padding:14px 16px;margin:0 0 14px">
  <div style="font-size:12px;color:#666">{_e(job.company)}</div>
  <div style="font-size:17px;font-weight:700;margin:2px 0 4px"><a href="{_e(job.url)}" style="color:#111;text-decoration:none">{_e(job.title)}</a></div>
  <div style="font-size:13px;margin-bottom:6px">
    <span style="background:{color};color:#fff;border-radius:4px;padding:1px 7px;font-weight:700">{a.punteggio}/5 · {VERDICT_LABEL.get(a.verdetto, a.verdetto)}</span>
    <span style="color:#555;margin-left:6px">{_e(meta)}</span>
  </div>
  <div style="font-size:14px;line-height:1.45">{_e(a.sintesi)}</div>
  <div style="font-size:13px;line-height:1.4">{''.join(rows)}</div>
  <div style="margin-top:10px"><a href="{_e(job.url)}" style="font-size:13px">Apri l'annuncio →</a></div>
</div>"""


def build(
    matches: list[tuple[Job, Assessment]],
    below: list[dict],
    overflow: list[Job],
    errors: list[tuple[str, str]],
    stats: dict[str, int],
    min_score: int,
    discarded: int = 0,
    dry_run: bool = False,
) -> tuple[str, str, str]:
    """Restituisce (oggetto, html, testo)."""
    n = len(matches)
    if n:
        best = max(a.punteggio for _, a in matches)
        subject = f"Radar lavoro: {n} {'posizione nuova' if n == 1 else 'posizioni nuove'} (max {best}/5)"
    else:
        subject = "Radar lavoro: nessuna novità sopra soglia"
    if errors:
        subject += " · fonti in errore"
    if dry_run:
        subject = "[PROVA] " + subject

    parts = ['<div style="font-family:-apple-system,Segoe UI,Helvetica,Arial,sans-serif;max-width:640px;margin:auto;color:#111">']
    if matches:
        parts.append(f'<h2 style="font-size:18px;margin:8px 0 14px">Nuove posizioni sopra {min_score}/5</h2>')
        parts += [_card(j, a) for j, a in sorted(matches, key=lambda x: -x[1].punteggio)]
    else:
        parts.append(f'<p style="font-size:14px">Nessun annuncio nuovo sopra {min_score}/5 dall\'ultimo controllo.</p>')

    if below:
        parts.append('<h3 style="font-size:15px;margin:22px 0 6px">Sotto soglia</h3><ul style="font-size:13px;margin:0 0 0 18px;padding:0;color:#444">')
        for b in sorted(below, key=lambda x: -x["score"]):
            why = b.get("reason") or ""
            parts.append(f'<li style="margin:3px 0"><a href="{_e(b["url"])}">{_e(b["title"])}</a> · {_e(b["company"])} · {b["score"]}/5{(" · " + _e(why)) if why else ""}</li>')
        parts.append("</ul>")

    if discarded:
        parts.append(f'<p style="font-size:13px;color:#444;margin-top:18px">Scartati dalla prima scrematura (titoli fuori target): {discarded}.</p>')

    if overflow:
        parts.append(f'<p style="font-size:13px;color:#444;margin-top:18px">Da analizzare al prossimo giro: {len(overflow)} annunci (tetto per esecuzione raggiunto).</p>')

    if errors:
        parts.append('<h3 style="font-size:15px;margin:22px 0 6px;color:#b42318">Fonti in errore</h3><ul style="font-size:13px;margin:0 0 0 18px;padding:0">')
        grouped: dict[tuple[str, str], int] = {}
        for name, msg in errors:
            grouped[(name, msg[:300])] = grouped.get((name, msg[:300]), 0) + 1
        parts += [f"<li>{_e(name)}{f' ({n} volte)' if n > 1 else ''}: {_e(msg)}</li>" for (name, msg), n in grouped.items()]
        parts.append("</ul>")

    stat_line = " · ".join(f"{k} {v}" for k, v in stats.items())
    parts.append(f'<p style="font-size:11px;color:#888;margin-top:24px">Annunci letti per fonte: {_e(stat_line)}</p></div>')
    html_body = "\n".join(parts)

    lines = [subject, ""]
    for j, a in sorted(matches, key=lambda x: -x[1].punteggio):
        lines += [f"[{a.punteggio}/5 {a.verdetto}] {j.title} — {j.company} ({a.sede})", a.sintesi]
        if a.bloccanti:
            lines.append("Bloccanti: " + "; ".join(a.bloccanti))
        lines += [j.url, ""]
    if errors:
        lines.append("Fonti in errore: " + ", ".join(dict.fromkeys(n for n, _ in errors)))
    return subject, html_body, "\n".join(lines)


def send(to: str, subject: str, html_body: str, text_body: str) -> None:
    sender = os.environ["GMAIL_ADDRESS"]
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = f"Radar lavoro <{sender}>"
    msg["To"] = to
    msg.set_content(text_body)
    msg.add_alternative(html_body, subtype="html")
    with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=30) as smtp:
        smtp.login(sender, os.environ["GMAIL_APP_PASSWORD"])
        smtp.send_message(msg)
