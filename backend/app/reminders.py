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

from . import appsettings, certfr_veille_service, edr_sync, fuites_fournisseurs_service, journal_securise, mailer, purge, revue_acces, revue_periode
from .audit import audit
from .db import engine
from .docname import fuseau, heure_locale, jour_local
from .i18n import tr, trn
from .langue import LANGUE_DEFAUT, LANGUES, langue_instance
from .mailer import MailConfig, MailError
from .models import (Account, Application, Asset, AssetStatus, Assignment, AssignmentAsset, Besoin, EmployeeStatus,
                     ReminderSent, Role, User)
from .scope import GLOBAL, Scope, compute_scope

log = logging.getLogger("kikan.reminders")

LOCK_KEY = 7352001
MAX_MAILS_PER_CYCLE = 100
MAX_LINES = 50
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


FORMAT_DATE = {"fr": "%d/%m/%Y", "en": "%d/%m/%Y"}


def _fmt(d: date, langue: str = LANGUE_DEFAUT) -> str:
    langue = langue if langue in LANGUES else LANGUE_DEFAUT
    return d.strftime(FORMAT_DATE[langue])


def _dpo_alerts(session: Session, now: datetime | None = None, langue: str = LANGUE_DEFAUT) -> list[dict]:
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
        delai = (tr("mails_exploitation.rappel.dpo_restant", langue, heures=rem_h) if rem_h >= 0
                 else tr("mails_exploitation.rappel.dpo_depasse", langue, heures=abs(rem_h)))
        items.append({
            "cle": f"ticket_dpo:{t.id}",
            "entite_id": t.entite_id,
            "ligne": tr("mails_exploitation.rappel.dpo_ligne", langue, reference=t.reference, delai=delai),
        })
    return items


def _ligne_periodique(echeance: date | None, periode: int, today: date, langue: str = LANGUE_DEFAUT) -> dict:
    """Revue periodique a lancer : a partir du preavis avant l'echeance (7 jours par defaut, reglable), puis en retard
    (cle propre a l'echeance : une nouvelle periode relance)."""
    periode_txt = trn("mails_exploitation.rappel.periode_mois", periode, langue)
    if echeance is None:
        texte = tr("mails_exploitation.rappel.periodique_aucune", langue, periode=periode_txt)
    elif echeance >= today:
        texte = tr("mails_exploitation.rappel.periodique_due", langue, date=_fmt(echeance, langue), periode=periode_txt)
    else:
        texte = tr("mails_exploitation.rappel.periodique_retard", langue, date=_fmt(echeance, langue), periode=periode_txt)
    return {"cle": "revue:periodique:%s" % (echeance.isoformat() if echeance else "aucune"), "entite_id": None,
            "ligne": tr("mails_exploitation.rappel.periodique_ligne", langue, texte=texte)}


def _etat_application(a: dict, today: date, langue: str = LANGUE_DEFAUT) -> str:
    echeance = a["echeance"]
    nom = clean(a["nom"])
    if echeance is None:
        return tr("mails_exploitation.rappel.app_aucune", langue, nom=nom)
    if echeance < today:
        return tr("mails_exploitation.rappel.app_retard", langue, nom=nom, date=_fmt(echeance, langue))
    jours = (echeance - today).days
    date_txt = _fmt(echeance, langue)
    if jours == 0:
        return tr("mails_exploitation.rappel.app_aujourd_hui", langue, nom=nom, date=date_txt)
    return trn("mails_exploitation.rappel.app_dans_jours", jours, langue, nom=nom, date=date_txt)


def _ligne_applications(dues: list[dict], today: date, langue: str = LANGUE_DEFAUT) -> dict:
    """Applications a periode propre dont la revue est due (#238, etape 2) : noms d'applications et dates seulement."""
    cle = ",".join("%d@%s" % (a["application_id"], a["echeance"].isoformat() if a["echeance"] else "aucune") for a in dues)
    details = ", ".join(_etat_application(a, today, langue) for a in dues)
    return {"cle": "revue:applications:" + cle, "entite_id": None,
            "ligne": trn("mails_exploitation.rappel.apps_dues", len(dues), langue, details=details)}


def _allongement_application_recent(session: Session, today: date, langue: str = LANGUE_DEFAUT) -> dict | None:
    """Allongement recent de la periode de revue d'une application : comme _allongement_recent, avec le nom de l'application."""
    a = revue_periode.lire_allongement_application(appsettings.get(session, revue_periode.CLE_ALLONGEMENT_APPLICATION))
    if a is None or (today - jour_local(a["le"])).days > revue_acces.allongement_signale_jours(session):
        return None
    app = session.get(Application, a["application_id"])
    if app is None:
        return None
    compte = session.exec(select(Account).where(Account.username == a["auteur"])).first()
    return {"cle": ALLONGEMENT_CLE + "application:" + a["le"].isoformat(timespec="seconds"), "entite_id": None,
            "exclure": (compte.email or "").strip().lower() if compte else None,
            "ligne": tr("mails_exploitation.rappel.allongement_app", langue, nom=clean(app.nom),
                        date=_fmt(jour_local(a["le"]), langue), ancienne=a["ancienne"], nouvelle=a["nouvelle"])}


def _allongement_recent(session: Session, today: date, langue: str = LANGUE_DEFAUT) -> dict | None:
    """Allongement recent de la periode de revue : une ligne, une seule fois, pour les autres comptes informatique (pas son auteur)."""
    a = revue_periode.lire_allongement(appsettings.get(session, revue_periode.CLE_ALLONGEMENT))
    if a is None or (today - jour_local(a["le"])).days > revue_acces.allongement_signale_jours(session):
        return None
    compte = session.exec(select(Account).where(Account.username == a["auteur"])).first()
    return {"cle": ALLONGEMENT_CLE + a["le"].isoformat(timespec="seconds"), "entite_id": None,
            "exclure": (compte.email or "").strip().lower() if compte else None,
            "ligne": tr("mails_exploitation.rappel.allongement", langue, date=_fmt(jour_local(a["le"]), langue),
                        ancienne=a["ancienne"], nouvelle=a["nouvelle"])}


def collect(session: Session, cfg: MailConfig, today: date, langue: str = LANGUE_DEFAUT) -> dict[str, list[dict]]:
    """Elements a signaler, par type : {cle, entite_id, ligne}."""
    out: dict[str, list[dict]] = {
        "renouv": [], "depart": [], "nonrestit": [], "besoins": [], "purge": [], "revue": [], "securite_dpo": [],
    }
    out["securite_dpo"] = _dpo_alerts(session, langue=langue)
    if cfg.purge:  # purge RGPD en retard ou non terminee (informatique) : nombres seulement, jamais de nom
        st = purge.etat(session, today)
        late = [("candidats", st["candidats"], "mails_exploitation.rappel.purge_candidats"),
                ("quarantaine", st["quarantaine_echus"], "mails_exploitation.rappel.purge_quarantaine"),
                ("ged", st["ged_echus"], "mails_exploitation.rappel.purge_ged"),
                ("deplacement", st["a_deplacer"], "mails_exploitation.rappel.purge_deplacement")]
        for cle, n, cle_i18n in late:
            if n:
                out["purge"].append({"cle": "purge:" + cle, "entite_id": None, "ligne": trn(cle_i18n, n, langue)})
    if cfg.besoins:
        horizon = today + timedelta(days=cfg.besoins_jours)
        rows = session.exec(select(Besoin, User).join(User, User.id == Besoin.user_id)
                            .where(Besoin.statut.in_(("demande", "en_preparation")))).all()
        sans_matricule = tr("mails_exploitation.rappel.sans_matricule", langue)
        depassee_txt = tr("mails_exploitation.rappel.date_depassee", langue)
        for b, u in rows:
            due = b.date_souhaitee or u.date_arrivee
            if due is None or due > horizon:
                continue
            late = due < today
            type_gamme = clean(b.type) + (" (" + clean(b.gamme) + ")" if b.gamme else "")
            statut = tr("mails_exploitation.rappel.besoin_en_preparation" if b.statut == "en_preparation"
                        else "mails_exploitation.rappel.besoin_a_traiter", langue)
            out["besoins"].append({"cle": "besoin:%d" % b.id, "entite_id": u.entite_id, "ligne": tr(
                "mails_exploitation.rappel.besoin_ligne", langue,
                prenom=clean(u.prenom), nom=clean(u.nom), matricule=clean(u.matricule) or sans_matricule,
                quantite=b.quantite, type_gamme=type_gamme, date=_fmt(due, langue),
                retard=depassee_txt if late else "", statut=statut,
            )})
    if cfg.revue:  # revue des droits d'acces : echeance, retraits, revue periodique, allongement (informatique ; dates et nombres seulement)
        st = revue_acces.etat_rappels(session, today)
        if st["echeance_proche"]:
            out["revue"].append({"cle": "revue:echeance", "entite_id": None,
                                 "ligne": trn("mails_exploitation.rappel.revue_echeance", st["a_traiter"], langue)})
        if st["retraits_en_attente"]:
            out["revue"].append({"cle": "revue:retraits", "entite_id": None,
                                 "ligne": trn("mails_exploitation.rappel.revue_retraits", st["retraits_en_attente"], langue)})
        if st["periodique"]:
            out["revue"].append(_ligne_periodique(st["echeance_periodique"], st["periode_mois"], today, langue))
        if st["applications_dues"]:
            out["revue"].append(_ligne_applications(st["applications_dues"], today, langue))
        for allongement in (_allongement_recent(session, today, langue), _allongement_application_recent(session, today, langue)):
            if allongement:
                out["revue"].append(allongement)
    if cfg.renouv:
        horizon = today + timedelta(days=cfg.renouv_jours)
        renouv_depassee = tr("mails_exploitation.rappel.renouv_depassee", langue)
        for a in session.exec(select(Asset).where(Asset.echeance_renouvellement.is_not(None),
                                                  Asset.echeance_renouvellement <= horizon,
                                                  Asset.statut.in_((AssetStatus.stock, AssetStatus.affecte)))).all():
            late = a.echeance_renouvellement < today
            out["renouv"].append({"cle": "asset:%d" % a.id, "entite_id": a.entite_id, "ligne": tr(
                "mails_exploitation.rappel.renouv_ligne", langue,
                label=_asset_label(a), date=_fmt(a.echeance_renouvellement, langue),
                retard=renouv_depassee if late else "",
            )})
    if cfg.depart or cfg.nonrestit:
        held = _holdings(session)
        users = session.exec(select(User).where(User.id.in_(list(held)))).all() if held else []
        materiel_defaut = tr("mails_exploitation.rappel.materiel_defaut", langue)
        sans_matricule = tr("mails_exploitation.rappel.sans_matricule", langue)
        date_inconnue = tr("mails_exploitation.rappel.date_inconnue", langue)
        for u in users:
            kinds = ", ".join(sorted({clean(a.type) or materiel_defaut for a in held[u.id]}))
            who = "%s %s (%s)" % (clean(u.prenom), clean(u.nom), clean(u.matricule) or sans_matricule)
            n = len(held[u.id])
            if (cfg.depart and u.statut in (EmployeeStatus.actif, EmployeeStatus.en_depart) and u.date_sortie
                    and today <= u.date_sortie <= today + timedelta(days=cfg.depart_jours)):
                out["depart"].append({"cle": "user:%d" % u.id, "entite_id": u.entite_id, "ligne": trn(
                    "mails_exploitation.rappel.depart_ligne", n, langue, who=who, date=_fmt(u.date_sortie, langue), kinds=kinds,
                )})
            if cfg.nonrestit and overdue(u, today):
                since = _fmt(u.date_sortie, langue) if u.date_sortie else date_inconnue
                out["nonrestit"].append({"cle": "user:%d" % u.id, "entite_id": u.entite_id, "ligne": trn(
                    "mails_exploitation.rappel.nonrestit_ligne", n, langue, who=who, since=since, kinds=kinds,
                )})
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
    langue = langue_instance(session)
    items = collect(session, cfg, jour_local(now), langue=langue)
    if not any(items.values()):
        return []
    sent: dict[tuple, datetime] = {}
    for r in session.exec(select(ReminderSent).where(ReminderSent.kind.in_(list(TITRES)))).all():
        key = (r.kind, r.cle, r.destinataire)
        if key not in sent or r.envoye_le > sent[key]:
            sent[key] = r.envoye_le
    period = {"renouv": timedelta(days=cfg.relance_renouv_jours), "depart": timedelta(days=cfg.relance_jours),
              "nonrestit": timedelta(weeks=max(1, cfg.nonrestit_sem)), "besoins": timedelta(days=cfg.relance_jours),
              "purge": timedelta(weeks=max(1, cfg.purge_sem)), "revue": timedelta(days=cfg.relance_jours),
              "securite_dpo": timedelta(hours=cfg.securite_dpo_heures)}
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
                extra = [trn("mails_exploitation.rappel.extra", len(lines) - MAX_LINES, langue)] if len(lines) > MAX_LINES else []
                titre = tr(f"mails_exploitation.rappel.titre.{kind}", langue)
                sections.append("%s (%d)\n%s" % (titre, len(lines), "\n".join(lines[:MAX_LINES] + extra)))
        if not sections:
            continue
        body = tr("mails_exploitation.rappel.intro", langue) + "\n\n".join(sections)
        if link:
            body += tr("mails_exploitation.rappel.acces", langue, link=link)
        body += tr("mails_exploitation.rappel.pied", langue)
        result.append(Digest(rcp.email, trn("mails_exploitation.rappel.sujet", len(marks), langue), body, marks, counts))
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
    langue = langue_instance(session)
    mois_local = heure_locale(now)
    mois = "%02d/%d" % (mois_local.month, mois_local.year)
    total_txt = trn("mails_exploitation.rapport.total_materiel", len(assets), langue)
    body = tr(
        "mails_exploitation.rapport.corps",
        langue,
        mois=mois,
        total_txt=total_txt,
        stock=by_status.get("stock", 0),
        affecte=by_status.get("affecte", 0),
        rendu=by_status.get("rendu", 0),
        non_restitue=by_status.get("non_restitue", 0),
        reforme=by_status.get("reforme", 0),
        remises=remises,
        restitutions=restitutions,
        non_restitues=non_restitues,
        renouv=renouv,
        tkt_ouverts=tkt_ouverts,
        tkt_resolus=len(tkt_resolus_rows),
        tkt_mttr_med=tkt_mttr_med,
    )
    link = mailer.public_url()
    if link:
        body += tr("mails_exploitation.rapport.lien", langue, link=link)
    body += tr("mails_exploitation.rapport.pied", langue)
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
    return tr("mails_exploitation.rapport.sujet", langue, mois=mois), body, attachments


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
                from . import anti_flood, auth as auth_svc, confirmations, edr_import, edr_socle, postes_demandes, purge, tickets as tickets_svc, vm_service
                try:
                    purge.purger_audit_planifie(session, now)
                except Exception as exc:  # noqa: BLE001  (le planificateur ne doit jamais s'arreter)
                    session.rollback()
                    journal_securise.erreur(log, "Echec de la purge planifiee du journal d'audit (%s)", type(exc).__name__, exc=exc)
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
                    vm_service.purger_disparues(session, now)
                except Exception as exc:  # noqa: BLE001  (la purge suivante, 5 minutes plus tard, reprendra)
                    session.rollback()
                    journal_securise.erreur(log, "Echec de la purge des machines virtuelles disparues (%s)", type(exc).__name__, exc=exc)
                try:
                    edr_socle.purger_disparues(session, now)
                except Exception as exc:  # noqa: BLE001  (la purge suivante, 5 minutes plus tard, reprendra)
                    session.rollback()
                    journal_securise.erreur(log, "Echec de la purge des machines EDR disparues (%s)", type(exc).__name__, exc=exc)
                try:
                    edr_import.purger_sources_non_lues(session, now)
                except Exception as exc:  # noqa: BLE001  (la purge suivante, 5 minutes plus tard, reprendra)
                    session.rollback()
                    journal_securise.erreur(log, "Echec de la purge des sources EDR non lues (%s)", type(exc).__name__, exc=exc)
                try:
                    edr_socle.purger_suivi_et_decisions(session, now)
                except Exception as exc:  # noqa: BLE001  (la purge suivante, 5 minutes plus tard, reprendra)
                    session.rollback()
                    journal_securise.erreur(log, "Echec de la purge du suivi et des decisions EDR (%s)", type(exc).__name__, exc=exc)
                try:
                    edr_socle.purger_dernier_utilisateur_expire(session, now)
                except Exception as exc:  # noqa: BLE001  (la purge suivante, 5 minutes plus tard, reprendra)
                    session.rollback()
                    journal_securise.erreur(
                        log, "Echec de la purge des observations dernier utilisateur EDR (%s)", type(exc).__name__, exc=exc
                    )
                try:
                    confirmations.purger(session)   # confirmations echues (contenu efface) et lignes au-dela de la conservation reglee (24 h par defaut)
                except Exception as exc:  # noqa: BLE001  (la purge suivante, 5 minutes plus tard, reprendra)
                    session.rollback()
                    journal_securise.erreur(log, "Echec de la purge des confirmations (%s)", type(exc).__name__, exc=exc)
                try:
                    tickets_svc.cloturer_tickets_resolus_echus(session)
                except Exception as exc:  # noqa: BLE001  (la purge suivante reprendra sans bloquer les rappels)
                    session.rollback()
                    journal_securise.erreur(log, "Echec de la cloture des tickets resolus echus (%s)", type(exc).__name__, exc=exc)
                try:
                    postes_demandes.purger(session)   # demandes traitees (N mois) et en attente (max(N, 12) mois)
                except Exception as exc:  # noqa: BLE001  (la purge suivante reprendra sans bloquer les rappels)
                    session.rollback()
                    journal_securise.erreur(log, "Echec de la purge des demandes de poste (%s)", type(exc).__name__, exc=exc)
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
        try:   # apres tick(), jamais dedans : tick() s'arrete tot sans e-mail configure
            certfr_veille_service.passage_planifie()
        except Exception as exc:  # noqa: BLE001
            journal_securise.erreur(log, "Echec de la veille CERT-FR (%s)", type(exc).__name__, exc=exc)
        try:
            fuites_fournisseurs_service.passage_planifie()
        except Exception as exc:  # noqa: BLE001
            journal_securise.erreur(log, "Echec de la veille fuites fournisseurs (%s)", type(exc).__name__, exc=exc)
        try:
            edr_sync.passage_planifie()
        except Exception as exc:  # noqa: BLE001
            journal_securise.erreur(log, "Echec de la synchronisation API EDR (%s)", type(exc).__name__, exc=exc)


def start_scheduler() -> None:
    threading.Thread(target=_loop, name="kikan-rappels", daemon=True).start()
