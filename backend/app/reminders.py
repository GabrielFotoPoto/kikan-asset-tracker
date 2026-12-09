# Kikan - suivi des actifs et remise de materiel signee
# Copyright (C) 2026 Gabriel Chollet
# Developpe avec l'assistance d'une IA (Claude, Anthropic).
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with this program.  If not, see <https://www.gnu.org/licenses/>.

"""Rappels par e-mail (renouvellements, departs a venir, materiel non restitue) et rapport mensuel.

Un seul recapitulatif par destinataire et par cycle. Les comptes RH ne recoivent que les salaries de leur perimetre
(cloisonnement B2) ; l'informatique et l'adresse de liste recoivent tout. Un rappel deja envoye n'est renvoye qu'a
l'echeance de relance (table reminder_sent). Le planificateur est un fil de l'API ; un verrou consultatif PostgreSQL
garantit qu'un seul processus execute un cycle a la fois.
"""
import logging
import re
import threading
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import text
from sqlmodel import Session, select

from . import appsettings, journal_securise, mailer, purge, revue_acces, revue_periode
from .audit import audit
from .db import engine
from .docname import fuseau, heure_locale, jour_local
from .mailer import MailConfig, MailError
from .models import (Account, Application, Asset, AssetStatus, Assignment, AssignmentAsset, Besoin, EmployeeStatus,
                     ReminderSent, Role, User)
from .scope import GLOBAL, Scope, compute_scope

log = logging.getLogger("kikan.reminders")

LOCK_KEY = 7352001
MAX_MAILS_PER_CYCLE = 100
MAX_LINES = 50
RELANCE_RENOUV_J = 30
RELANCE_DEPART_J = 7
ALLONGEMENT_SIGNALE_JOURS = 30          # au-dela, un allongement non encore signale ne l'est plus (le journal d'audit reste)
ALLONGEMENT_CLE = "revue:allongement:"  # signale une seule fois par destinataire


def clean(value) -> str:
    """Texte sur une seule ligne, sans caracteres de controle (donnees saisies par des tiers)."""
    return re.sub(r"[\x00-\x1f\x7f\s]+", " ", str(value if value is not None else "")).strip()


@dataclass
class Recipient:
    email: str
    scope: Scope
    admin: bool          # informatique ou adresse de liste : recoit aussi les renouvellements


@dataclass
class Digest:
    email: str
    subject: str
    body: str
    items: list = field(default_factory=list)   # (kind, cle) a marquer comme envoyes
    counts: dict = field(default_factory=dict)


def recipients(session: Session, cfg: MailConfig) -> list[Recipient]:
    found: dict[str, Recipient] = {}
    accounts = session.exec(select(Account).where(Account.actif == True)).all()  # noqa: E712
    for a in accounts:  # noqa: E712
        mail = (a.email or "").strip().lower()
        if a.role not in (Role.informatique, Role.rh) or not mailer.valid_address(mail):
            continue
        scope = compute_scope(session, a)
        if mail in found:  # meme adresse sur deux comptes : on garde le droit le plus large
            old = found[mail]
            old.admin = old.admin or a.role == Role.informatique
            if scope.globale or (not old.scope.globale and scope.ids > old.scope.ids):
                old.scope = scope
            continue
        found[mail] = Recipient(mail, scope, a.role == Role.informatique)
    liste = (cfg.liste or "").strip().lower()
    if mailer.valid_address(liste):
        found[liste] = Recipient(liste, GLOBAL, True)
    return list(found.values())


def _holdings(session: Session) -> dict[int, list[Asset]]:
    rows = session.exec(
        select(Assignment.user_id, Asset)
        .join(AssignmentAsset, AssignmentAsset.assignment_id == Assignment.id)
        .join(Asset, Asset.id == AssignmentAsset.asset_id)
        .where(Asset.statut == AssetStatus.affecte)
    ).all()
    held: dict[int, dict[int, Asset]] = {}
    for user_id, asset in rows:
        held.setdefault(user_id, {})[asset.id] = asset
    return {uid: list(assets.values()) for uid, assets in held.items()}


def _asset_label(a: Asset) -> str:
    name = clean(a.identifiant_interne or a.numero_serie or ("#%s" % a.id))
    kind = clean(" ".join(x for x in (a.type, a.marque, a.modele) if x))
    return "%s (%s)" % (name, kind) if kind else name


def overdue(u: User, today: date) -> bool:
    """Salarie dont la sortie est passee (ou deja enregistree) et qui detient encore du materiel."""
    if u.statut == EmployeeStatus.sorti:
        return True
    return u.statut != EmployeeStatus.prevu and u.date_sortie is not None and u.date_sortie < today


def _fmt(d: date) -> str:
    return d.strftime("%d/%m/%Y")


def _dpo_alerts(session: Session, now: datetime | None = None) -> list[dict]:
    """Incidents avec violation de donnees potentielle sans notification DPO (delai indicatif 72 h RGPD art. 33)."""
    from .models import Ticket, TicketSecurityDetail
    now_utc = (now or datetime.now(timezone.utc))
    if now_utc.tzinfo is not None:
        now_utc = now_utc.astimezone(timezone.utc).replace(tzinfo=None)
    rows = session.exec(
        select(Ticket, TicketSecurityDetail)
        .join(TicketSecurityDetail, TicketSecurityDetail.ticket_id == Ticket.id)
        .where(
            Ticket.anonymise_le.is_(None),
            Ticket.statut.notin_(("ferme", "annule")),
            TicketSecurityDetail.violation_donnees_potentielle.is_(True),
            TicketSecurityDetail.notification_dpo_le.is_(None),
        )
    ).all()
    items = []
    for t, sec in rows:
        ref_dt = sec.date_decouverte_violation or sec.escalade_le or sec.signale_le or t.cree_le
        if ref_dt is not None and ref_dt.tzinfo is not None:
            ref_dt = ref_dt.astimezone(timezone.utc).replace(tzinfo=None)
        elapsed_h = int((now_utc - ref_dt).total_seconds() // 3600) if ref_dt else 0
        rem_h = 72 - elapsed_h
        delai = f"restant {rem_h} h" if rem_h >= 0 else f"dépassé de {abs(rem_h)} h"
        items.append({
            "cle": f"ticket_dpo:{t.id}",
            "entite_id": t.entite_id,
            "ligne": f"- {t.reference} : violation potentielle, notification DPO en attente (délai indicatif 72 h RGPD art. 33 : {delai})",
        })
    return items


def _ligne_periodique(echeance: date | None, periode: int, today: date) -> dict:
    """Revue periodique a lancer : 7 jours avant l'echeance, puis en retard (cle propre a l'echeance : une nouvelle periode relance)."""
    if echeance is None:
        texte = "aucune revue complète des droits d'accès clôturée (période : %d mois)" % periode
    elif echeance >= today:
        texte = "revue périodique des droits d'accès due le %s (période : %d mois)" % (_fmt(echeance), periode)
    else:
        texte = "revue périodique des droits d'accès en retard depuis le %s (période : %d mois)" % (_fmt(echeance), periode)
    return {"cle": "revue:periodique:%s" % (echeance.isoformat() if echeance else "aucune"), "entite_id": None,
            "ligne": "- %s : à lancer (page Revue des accès)" % texte}


def _etat_application(a: dict, today: date) -> str:
    echeance = a["echeance"]
    if echeance is None:
        return "%s (aucune revue la couvrant)" % clean(a["nom"])
    if echeance < today:
        return "%s (en retard depuis le %s)" % (clean(a["nom"]), _fmt(echeance))
    jours = (echeance - today).days
    return "%s (due le %s, %s)" % (clean(a["nom"]), _fmt(echeance), "aujourd'hui" if jours == 0 else "dans %d jour(s)" % jours)


def _ligne_applications(dues: list[dict], today: date) -> dict:
    """Applications a periode propre dont la revue est due (#238, etape 2) : noms d'applications et dates seulement."""
    cle = ",".join("%d@%s" % (a["application_id"], a["echeance"].isoformat() if a["echeance"] else "aucune") for a in dues)
    return {"cle": "revue:applications:" + cle, "entite_id": None,
            "ligne": "- revue des droits d'accès due pour %d application(s) : %s (page Revue des accès)" % (
                len(dues), ", ".join(_etat_application(a, today) for a in dues))}


def _allongement_application_recent(session: Session, today: date) -> dict | None:
    """Allongement recent de la periode de revue d'une application : comme _allongement_recent, avec le nom de l'application."""
    a = revue_periode.lire_allongement_application(appsettings.get(session, revue_periode.CLE_ALLONGEMENT_APPLICATION))
    if a is None or (today - jour_local(a["le"])).days > ALLONGEMENT_SIGNALE_JOURS:
        return None
    app = session.get(Application, a["application_id"])
    if app is None:
        return None
    compte = session.exec(select(Account).where(Account.username == a["auteur"])).first()
    return {"cle": ALLONGEMENT_CLE + "application:" + a["le"].isoformat(timespec="seconds"), "entite_id": None,
            "exclure": (compte.email or "").strip().lower() if compte else None,
            "ligne": "- période de revue des droits d'accès de l'application %s allongée le %s : %d mois -> %d mois (journal d'audit)" % (
                clean(app.nom), _fmt(jour_local(a["le"])), a["ancienne"], a["nouvelle"])}


def _allongement_recent(session: Session, today: date) -> dict | None:
    """Allongement recent de la periode de revue : une ligne, une seule fois, pour les autres comptes informatique (pas son auteur)."""
    a = revue_periode.lire_allongement(appsettings.get(session, revue_periode.CLE_ALLONGEMENT))
    if a is None or (today - jour_local(a["le"])).days > ALLONGEMENT_SIGNALE_JOURS:
        return None
    compte = session.exec(select(Account).where(Account.username == a["auteur"])).first()
    return {"cle": ALLONGEMENT_CLE + a["le"].isoformat(timespec="seconds"), "entite_id": None,
            "exclure": (compte.email or "").strip().lower() if compte else None,
            "ligne": "- période de revue des droits d'accès allongée le %s : %d mois -> %d mois (journal d'audit)" % (
                _fmt(jour_local(a["le"])), a["ancienne"], a["nouvelle"])}


def collect(session: Session, cfg: MailConfig, today: date) -> dict[str, list[dict]]:
    """Elements a signaler, par type : {cle, entite_id, ligne}."""
    out: dict[str, list[dict]] = {
        "renouv": [], "depart": [], "nonrestit": [], "besoins": [], "purge": [], "revue": [], "securite_dpo": [],
    }
    out["securite_dpo"] = _dpo_alerts(session)
    if cfg.purge:  # purge RGPD en retard ou non terminee (informatique) : nombres seulement, jamais de nom
        st = purge.etat(session, today)
        late = [("candidats", st["candidats"], "salarié(s) sorti(s) depuis plus longtemps que la durée de conservation : purge à lancer (page RGPD)"),
                ("quarantaine", st["quarantaine_echus"], "document(s) en quarantaine dont le délai de grâce est écoulé : suppression définitive à lancer (page RGPD)"),
                ("ged", st["ged_echus"], "document(s) à faire supprimer par l'équipe de la GED (SharePoint, DocuWare), puis à confirmer dans Kikan (page RGPD)"),
                ("deplacement", st["a_deplacer"], "document(s) n'ont pas pu être rangés en quarantaine (partage indisponible) : à réessayer (page RGPD)")]
        for cle, n, texte in late:
            if n:
                out["purge"].append({"cle": "purge:" + cle, "entite_id": None, "ligne": "- %d %s" % (n, texte)})
    if cfg.besoins:
        horizon = today + timedelta(days=cfg.besoins_jours)
        rows = session.exec(select(Besoin, User).join(User, User.id == Besoin.user_id)
                            .where(Besoin.statut.in_(("demande", "en_preparation")))).all()
        for b, u in rows:
            due = b.date_souhaitee or u.date_arrivee
            if due is None or due > horizon:
                continue
            late = due < today
            out["besoins"].append({"cle": "besoin:%d" % b.id, "entite_id": u.entite_id, "ligne":
                                   "- %s %s (%s) : %d x %s, souhaité le %s%s [%s]" % (
                                       clean(u.prenom), clean(u.nom), clean(u.matricule) or "sans matricule", b.quantite,
                                       clean(b.type) + (" (" + clean(b.gamme) + ")" if b.gamme else ""), _fmt(due), " (date dépassée)" if late else "",
                                       "en préparation" if b.statut == "en_preparation" else "à traiter")})
    if cfg.revue:  # revue des droits d'acces : echeance, retraits, revue periodique, allongement (informatique ; dates et nombres seulement)
        st = revue_acces.etat_rappels(session, today)
        if st["echeance_proche"]:
            out["revue"].append({"cle": "revue:echeance", "entite_id": None, "ligne": "- %d accès restent à traiter dans la revue en cours : échéance proche ou dépassée (page Revue des accès)" % st["a_traiter"]})
        if st["retraits_en_attente"]:
            out["revue"].append({"cle": "revue:retraits", "entite_id": None, "ligne": "- %d retrait(s) d'accès à confirmer dans les applications concernées (page Revue des accès)" % st["retraits_en_attente"]})
        if st["periodique"]:
            out["revue"].append(_ligne_periodique(st["echeance_periodique"], st["periode_mois"], today))
        if st["applications_dues"]:
            out["revue"].append(_ligne_applications(st["applications_dues"], today))
        for allongement in (_allongement_recent(session, today), _allongement_application_recent(session, today)):
            if allongement:
                out["revue"].append(allongement)
    if cfg.renouv:
        horizon = today + timedelta(days=cfg.renouv_jours)
        for a in session.exec(select(Asset).where(Asset.echeance_renouvellement.is_not(None),
                                                  Asset.echeance_renouvellement <= horizon,
                                                  Asset.statut.in_((AssetStatus.stock, AssetStatus.affecte)))).all():
            late = a.echeance_renouvellement < today
            out["renouv"].append({"cle": "asset:%d" % a.id, "entite_id": a.entite_id, "ligne": "- %s : échéance %s%s" % (
                _asset_label(a), _fmt(a.echeance_renouvellement), " (dépassée)" if late else "")})
    if cfg.depart or cfg.nonrestit:
        held = _holdings(session)
        users = session.exec(select(User).where(User.id.in_(list(held)))).all() if held else []
        for u in users:
            kinds = ", ".join(sorted({clean(a.type) or "materiel" for a in held[u.id]}))
            who = "%s %s (%s)" % (clean(u.prenom), clean(u.nom), clean(u.matricule) or "sans matricule")
            n = len(held[u.id])
            if (cfg.depart and u.statut in (EmployeeStatus.actif, EmployeeStatus.en_depart) and u.date_sortie
                    and today <= u.date_sortie <= today + timedelta(days=cfg.depart_jours)):
                out["depart"].append({"cle": "user:%d" % u.id, "entite_id": u.entite_id, "ligne":
                                      "- %s : sortie le %s, %d matériel(s) à récupérer : %s" % (who, _fmt(u.date_sortie), n, kinds)})
            if cfg.nonrestit and overdue(u, today):
                since = _fmt(u.date_sortie) if u.date_sortie else "date inconnue"
                out["nonrestit"].append({"cle": "user:%d" % u.id, "entite_id": u.entite_id, "ligne":
                                         "- %s : sortie le %s, %d matériel(s) non restitué(s) : %s" % (who, since, n, kinds)})
    return out


TITRES = {
    "renouv": "Matériel dont le renouvellement approche",
    "depart": "Départs à venir avec du matériel à récupérer",
    "nonrestit": "Matériel non restitué après la date de sortie",
    "besoins": "Besoins de matériel pour des arrivées proches",
    "purge": "Purge RGPD à traiter",
    "revue": "Revue des droits d'accès",
    "securite_dpo": "Incidents de sécurité : suivi délai 72 h DPO / CNIL",
}


def digests(session: Session, cfg: MailConfig, now: datetime) -> list[Digest]:
    items = collect(session, cfg, jour_local(now))
    if not any(items.values()):
        return []
    sent: dict[tuple, datetime] = {}
    for r in session.exec(select(ReminderSent).where(ReminderSent.kind.in_(list(TITRES)))).all():
        key = (r.kind, r.cle, r.destinataire)
        if key not in sent or r.envoye_le > sent[key]:
            sent[key] = r.envoye_le
    period = {"renouv": timedelta(days=RELANCE_RENOUV_J), "depart": timedelta(days=RELANCE_DEPART_J),
              "nonrestit": timedelta(weeks=max(1, cfg.nonrestit_sem)), "besoins": timedelta(days=RELANCE_DEPART_J),
              "purge": timedelta(weeks=max(1, cfg.purge_sem)), "revue": timedelta(days=RELANCE_DEPART_J),
              "securite_dpo": timedelta(hours=12)}
    link = mailer.public_url()
    result = []
    for rcp in recipients(session, cfg):
        sections, marks, counts = [], [], {}
        for kind in ("securite_dpo", "besoins", "renouv", "depart", "nonrestit", "purge", "revue"):
            if kind in ("securite_dpo", "renouv", "besoins", "purge", "revue") and not rcp.admin:
                continue
            lines = []
            for it in items[kind]:
                if kind not in ("securite_dpo", "renouv", "purge", "revue") and not rcp.scope.allows(it["entite_id"]):
                    continue
                if it.get("exclure") and it["exclure"] == rcp.email:
                    continue
                last = sent.get((kind, it["cle"], rcp.email))
                if last is not None and (now - last < period[kind] or it["cle"].startswith(ALLONGEMENT_CLE)):
                    continue
                lines.append(it["ligne"])
                marks.append((kind, it["cle"]))
            if lines:
                counts[kind] = len(lines)
                extra = ["- ... et %d autre(s) : voir Kikan" % (len(lines) - MAX_LINES)] if len(lines) > MAX_LINES else []
                sections.append("%s (%d)\n%s" % (TITRES[kind], len(lines), "\n".join(lines[:MAX_LINES] + extra)))
        if not sections:
            continue
        body = "Bonjour,\n\nRécapitulatif automatique de Kikan :\n\n" + "\n\n".join(sections)
        if link:
            body += "\n\nAccès à Kikan : %s" % link
        body += "\n\nCe message est généré automatiquement.\n"
        result.append(Digest(rcp.email, "[Kikan] Rappels : %d élément(s) à traiter" % len(marks), body, marks, counts))
    return result


def debut_mois_local(maintenant: datetime) -> datetime:
    """Debut du mois de l'organisation (fuseau KIKAN_TIMEZONE, Europe/Paris par defaut), en heure UTC naive comme le
    stockage : le rapport mensuel coupe les mois comme les statistiques des tickets (routers/stats.py), pas a minuit UTC."""
    debut = heure_locale(maintenant).replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    return debut.replace(tzinfo=fuseau()).astimezone(timezone.utc).replace(tzinfo=None)


def build_report(session: Session, cfg: MailConfig, now: datetime) -> tuple[str, str, list]:
    """Rapport mensuel ; now : heure UTC naive (celle du conteneur, comme le stockage)."""
    import statistics
    from . import tickets as tickets_svc
    from .models import Ticket
    from .routers import reports  # import tardif : evite une dependance circulaire au demarrage

    assets = session.exec(select(Asset)).all()
    by_status: dict[str, int] = {}
    for a in assets:
        by_status[a.statut.value] = by_status.get(a.statut.value, 0) + 1
    month_start = debut_mois_local(now)
    remises = len(session.exec(select(Assignment).where(Assignment.date_remise >= month_start)).all())
    restitutions = len(session.exec(select(Assignment).where(Assignment.date_restitution >= month_start)).all())
    held = _holdings(session)
    holders = session.exec(select(User).where(User.id.in_(list(held)))).all() if held else []
    today = jour_local(now)
    non_restitues = sum(len(held[u.id]) for u in holders if overdue(u, today))
    horizon = today + timedelta(days=365)
    renouv = len([a for a in assets if a.statut != AssetStatus.non_restitue
                  and a.echeance_renouvellement and today <= a.echeance_renouvellement <= horizon])
    # Trois chiffres globaux tickets du mois ecoule (IT uniquement, sans KPI securite ni PII)
    tkt_ouverts = len(session.exec(select(Ticket).where(Ticket.cree_le >= month_start)).all())
    tkt_resolus_rows = session.exec(select(Ticket).where(Ticket.resolu_le >= month_start)).all()
    tkt_mttr = [
        sec / 3600.0
        for t in tkt_resolus_rows
        if (sec := tickets_svc.calculer_mttr_sec(t)) is not None
    ]
    tkt_mttr_med = "%.1f h" % statistics.median(tkt_mttr) if tkt_mttr else "-"
    mois_local = heure_locale(now)
    mois = "%02d/%d" % (mois_local.month, mois_local.year)
    body = ("Bonjour,\n\nRapport mensuel Kikan (%s) :\n\n"
            "- Parc : %d matériel(s) (en stock : %d, affectés : %d, rendus : %d, non restitués : %d, réformés : %d)\n"
            "- Remises ce mois : %d\n- Restitutions ce mois : %d\n"
            "- Matériel non restitué après la date de sortie : %d\n"
            "- Renouvellements dans les 12 prochains mois : %d\n"
            "- Tickets ce mois : %d ouvert(s), %d résolu(s), délai médian de résolution : %s\n") % (
        mois, len(assets), by_status.get("stock", 0), by_status.get("affecte", 0), by_status.get("rendu", 0),
        by_status.get("non_restitue", 0), by_status.get("reforme", 0), remises, restitutions, non_restitues, renouv,
        tkt_ouverts, len(tkt_resolus_rows), tkt_mttr_med)
    link = mailer.public_url()
    if link:
        body += "\nRapports détaillés et exports : %s/rapports\n" % link
    body += "\nCe message est généré automatiquement.\n"
    attachments = []
    if cfg.rapport_pj != "aucune":
        rows = reports.lignes_detention(session, None, None, GLOBAL)
        jour = today.isoformat()
        if cfg.rapport_pj == "xlsx":
            from . import xlsx_io
            cols = reports.COLUMNS
            data = xlsx_io.build_table("Detentions", [label for _, label in cols],
                                       [[r[key] for key, _ in cols] for r in rows],
                                       date_columns={[k for k, _ in cols].index("date_remise")})
            attachments.append(("kikan-detentions-%s.xlsx" % jour, xlsx_io.XLSX_MIME, data))
        else:
            from .pdf_template import load_template
            attachments.append(("kikan-detentions-%s.pdf" % jour, "application/pdf",
                                reports._pdf(rows, jour, load_template(session))))
    return "[Kikan] Rapport mensuel %s" % mois, body, attachments


def report_recipients(session: Session, cfg: MailConfig) -> list[str]:
    return sorted({r.email for r in recipients(session, cfg) if r.admin})


@contextmanager
def single_runner():
    """Verrou consultatif PostgreSQL : un seul processus execute un cycle a la fois."""
    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
        got = bool(conn.execute(text("select pg_try_advisory_lock(:k)"), {"k": LOCK_KEY}).scalar())
        try:
            yield got
        finally:
            if got:
                conn.execute(text("select pg_advisory_unlock(:k)"), {"k": LOCK_KEY})


def _record(session: Session, ok_msg: str | None, error: str | None) -> None:
    appsettings.put(session, "mail_derniere_execution", datetime.utcnow().isoformat(timespec="seconds"))
    appsettings.put(session, "mail_dernier_resultat", ok_msg)
    appsettings.put(session, "mail_derniere_erreur", error)
    session.commit()


def run_reminders(session: Session, cfg: MailConfig, now: datetime, *, dry_run: bool = False) -> dict:
    """Envoie les rappels dus. Retourne le resume (jamais le contenu des messages)."""
    summary = {"envoyes": 0, "erreurs": [], "destinataires": []}
    for d in digests(session, cfg, now):
        entry = {"destinataire": d.email, "elements": d.counts}
        summary["destinataires"].append(entry)
        if dry_run:
            continue
        if summary["envoyes"] >= MAX_MAILS_PER_CYCLE:
            summary["erreurs"].append("Limite d'envois par cycle atteinte")
            break
        try:
            mailer.send(cfg, [d.email], d.subject, d.body)
        except MailError as exc:
            summary["erreurs"].append("%s : %s" % (d.email, exc))
            continue
        for kind, cle in d.items:
            session.add(ReminderSent(kind=kind, cle=cle, destinataire=d.email, envoye_le=now))
        session.commit()
        summary["envoyes"] += 1
    return summary


def run_report(session: Session, cfg: MailConfig, now: datetime) -> dict:
    to = report_recipients(session, cfg)
    summary = {"envoyes": 0, "erreurs": [], "destinataires": []}
    if not to:
        summary["erreurs"].append("Aucun destinataire (e-mail de compte informatique ou adresse de liste)")
        return summary
    subject, body, attachments = build_report(session, cfg, now)
    for addr in to:
        try:
            mailer.send(cfg, [addr], subject, body, attachments)
            summary["envoyes"] += 1
            summary["destinataires"].append({"destinataire": addr})
        except MailError as exc:
            summary["erreurs"].append("%s : %s" % (addr, exc))
    return summary


@dataclass(frozen=True)
class Creneau:
    """Calendrier d'envoi vu de l'organisation : jour, mois et heure murale du fuseau KIKAN_TIMEZONE."""
    jour: str            # AAAA-MM-JJ, cle du cycle quotidien (mail_dernier_cycle)
    mois: str            # AAAA-MM, cle du rapport mensuel (mail_dernier_rapport)
    jour_du_mois: int
    heure_atteinte: bool


def creneau_local(maintenant: datetime, heure: int) -> Creneau:
    """L'heure d'envoi reglee est une heure de l'organisation (Europe/Paris par defaut), pas celle du conteneur (UTC) :
    maintenant est l'heure UTC naive du stockage. Un jour sans l'heure reglee (passage a l'heure d'ete) envoie a l'heure
    suivante ; une heure jouee deux fois (retour a l'heure d'hiver) n'envoie qu'une fois grace a la cle du jour."""
    local = heure_locale(maintenant)
    return Creneau(local.date().isoformat(), "%d-%02d" % (local.year, local.month), local.day, local.hour >= heure)


def rappels_dus(creneau: Creneau, dernier_cycle: str | None) -> bool:
    """Une fois par jour de l'organisation, des l'heure choisie atteinte."""
    return creneau.heure_atteinte and dernier_cycle != creneau.jour


def rapport_du(creneau: Creneau, rapport_jour: int, dernier_rapport: str | None) -> bool:
    """Une fois par mois de l'organisation, a partir du jour choisi et de l'heure choisie."""
    return creneau.heure_atteinte and creneau.jour_du_mois >= rapport_jour and dernier_rapport != creneau.mois


def tick(now: datetime | None = None, *, force_rappels: bool = False, force_rapport: bool = False,
         manual: bool = False) -> dict | None:
    """Un passage du planificateur : rappels (une fois par jour apres l'heure choisie) et rapport mensuel.

    `now` : heure UTC naive (comme le stockage), quel que soit le fuseau du conteneur ; le calendrier d'envoi est celui
    de l'organisation (creneau_local).
    `manual` : execution demandee par un administrateur, qui ne fait que ce qui est force (pas le reste du calendrier)."""
    now = now or datetime.now(timezone.utc).replace(tzinfo=None)
    with single_runner() as got:
        if not got:
            return None
        with Session(engine) as session:
            if not manual:
                from . import anti_flood, auth as auth_svc, confirmations, postes_demandes, purge, tickets as tickets_svc
                try:
                    auth_svc.purger_tentatives_connexion(now)
                except Exception as exc:  # noqa: BLE001  (la purge suivante, 5 minutes plus tard, reprendra)
                    journal_securise.erreur(log, "Echec de la purge des tentatives de connexion (%s)", type(exc).__name__, exc=exc)
                try:
                    auth_svc.purger_jetons_revoques(session, now)
                except Exception as exc:  # noqa: BLE001  (la purge suivante, 5 minutes plus tard, reprendra)
                    session.rollback()
                    journal_securise.erreur(log, "Echec de la purge des jetons revoques (%s)", type(exc).__name__, exc=exc)
                try:
                    anti_flood.purger_compteurs_notification(now)
                except Exception as exc:  # noqa: BLE001  (la purge suivante, 5 minutes plus tard, reprendra)
                    journal_securise.erreur(log, "Echec de la purge des compteurs de notification (%s)", type(exc).__name__, exc=exc)
                try:
                    confirmations.purger(session)   # confirmations echues (contenu efface) et lignes de plus de 24 h
                except Exception as exc:  # noqa: BLE001  (la purge suivante, 5 minutes plus tard, reprendra)
                    session.rollback()
                    journal_securise.erreur(log, "Echec de la purge des confirmations (%s)", type(exc).__name__, exc=exc)
                tickets_svc.cloturer_tickets_resolus_echus(session)
                purgees = postes_demandes.purger(session)   # demandes de poste traitees, ou en attente, depuis plus de 12 mois
                if purgees:
                    audit("systeme", "postes_demandes_purge", detail=f"{purgees} demande(s)")
                try:
                    purge.purger_chartes_orphelines(session)   # fichiers de charte sans ligne en base depuis plus de 24 h
                except Exception as exc:  # noqa: BLE001  (la purge suivante reprendra sans bloquer les rappels)
                    session.rollback()
                    journal_securise.erreur(log, "Echec de la purge des fichiers de charte orphelins (%s)", type(exc).__name__, exc=exc)
            cfg = mailer.load_config(session)
            if not cfg.actif or not cfg.pret:
                return None
            result: dict = {}
            errors: list[str] = []
            creneau = creneau_local(now, cfg.heure)
            if (cfg.renouv or cfg.depart or cfg.nonrestit or cfg.besoins or cfg.purge or cfg.revue or _dpo_alerts(session, now)) and (
                    force_rappels or (not manual and rappels_dus(creneau, appsettings.get(session, "mail_dernier_cycle")))):
                result["rappels"] = run_reminders(session, cfg, now)
                errors += result["rappels"]["erreurs"]
                if not result["rappels"]["erreurs"] or result["rappels"]["envoyes"]:
                    appsettings.put(session, "mail_dernier_cycle", creneau.jour)
                if result["rappels"]["envoyes"]:
                    audit("systeme", "rappels_envoyes", detail="%d message(s)" % result["rappels"]["envoyes"])
            if cfg.rapport and (force_rapport or (not manual and rapport_du(
                    creneau, cfg.rapport_jour, appsettings.get(session, "mail_dernier_rapport")))):
                result["rapport"] = run_report(session, cfg, now)
                errors += result["rapport"]["erreurs"]
                if result["rapport"]["envoyes"]:
                    appsettings.put(session, "mail_dernier_rapport", creneau.mois)
                    audit("systeme", "rapport_mensuel_envoye", detail="%d message(s)" % result["rapport"]["envoyes"])
            if result:
                sent = sum(r["envoyes"] for r in result.values())
                _record(session, "%d message(s) envoyé(s)" % sent, "; ".join(errors)[:500] or None)
            session.commit()
            return result


_stop = threading.Event()


def _loop() -> None:
    while not _stop.wait(300):
        try:
            tick()
        except Exception as exc:  # noqa: BLE001  (le planificateur ne doit jamais s'arreter)
            journal_securise.erreur(log, "Echec du cycle de rappels (%s)", type(exc).__name__, exc=exc)


def start_scheduler() -> None:
    threading.Thread(target=_loop, name="kikan-rappels", daemon=True).start()
