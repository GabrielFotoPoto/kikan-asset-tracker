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

"""Revue periodique des droits d'acces (ISO 27001, A.5.18).

- Rapport "qui a acces a quoi" et anomalies (acces actif d'un salarie sorti, d'une application desactivee) : toujours dans le perimetre du compte.
- Campagne a la demande (informatique) : une ligne par acces actif ; les comptes RH (dans leur perimetre) et informatique decident
  "maintenu" ou "a retirer" ; la campagne ne se cloture que lorsque tout est traite.
- A la cloture : les acces "a retirer" passent a "non" (l'historique est conserve), un rapport PDF scelle (PAdES) est depose dans le stockage,
  et les retraits deviennent une liste de taches : Kikan est un registre, il ne coupe pas le droit dans l'application concernee ; l'informatique
  confirme "retire dans le systeme" une fois l'action faite.
- Le rapport scelle ne contient que le matricule (jamais le nom) ; la purge RGPD supprime les lignes d'un salarie purge.
- Revue periodique : la periode (1, 3, 6 ou 12 mois, voir app/revue_periode.py) court a partir de la cloture de la derniere revue
  complete (toutes entites, toutes les applications qui suivent la periode globale) ; une revue partielle ne repousse pas l'echeance.
  Une application a periode propre a sa propre echeance, a partir de la derniere revue cloturee qui la couvrait (toutes entites).
"""
import io
import logging
import re
import uuid
from collections.abc import Callable
from datetime import date, datetime, timedelta

from fastapi import HTTPException
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, Spacer
from sqlalchemy import and_, delete, or_, update
from sqlmodel import Session, func, select

from . import acces_service, appsettings, depot_verrou, journal_securise, ordre_verrous, revue_periode
from .audit import audit_scelle, sceller, trace, traces_reportees
from .docname import heure_locale, jour_local
from .filestore import (
    ecarter_copie_inutile, identifiant_journal, is_pending, make_reference, meta_for, sha256_hex, store_document, target_for,
)
from .models import (
    Account, Application, AuditLog, Entite, EmployeeStatus, RevueAcces, RevueLigne, User, UserApplication,
)
from .pdf_balise import DocBalise, TableBalisee, ajouter_structure
from .pdf_template import footer_callback, header_flowables, load_template, mentions_flowables
from .resultats import MODIFIE
from .scope import GLOBAL, Scope, expand_scope

log = logging.getLogger("kikan.revue_acces")

ACCES_INTROUVABLE = "Accès introuvable"
# Identifiant d'entite qui n'existe jamais en base : sentinelle du perimetre d'une revue "support" (retrait direct
# depuis Anomalies) qui ne touche que des salaries sans entite, pour qu'il ne soit jamais pris pour "toutes les
# entites" (liste vide) par revue_periode.est_complete.
ENTITE_HORS_PERIMETRE_SUPPORT = -1
from .theme import BLEU_MARQUE
from .signing import seal_pdf
from .polices_pdf import feuille_de_styles, style_tableau

DECISIONS = ("a_traiter", "maintenu", "a_retirer")


def perimetre_public(perimetre: dict | None) -> dict | None:
    """Perimetre expose a l'ecran et dans l'API (/v1) : jamais ENTITE_HORS_PERIMETRE_SUPPORT, qui n'est pas une entite
    reelle et ne doit jamais s'afficher (revue PR #571). Une liste d'entites vide se lit "toutes les entites" : sans_entite
    dit qu'il s'agit au contraire d'une revue qui ne touche que des salaries sans entite. revue_periode.est_complete et
    couvre_application lisent le perimetre BRUT (avec la sentinelle) : ne jamais leur passer ce perimetre filtre."""
    if not perimetre:
        return perimetre
    entites = perimetre.get("entites") or []
    return {**perimetre, "entites": [e for e in entites if e != ENTITE_HORS_PERIMETRE_SUPPORT],
            "sans_entite": ENTITE_HORS_PERIMETRE_SUPPORT in entites}


def _libelle(u: User) -> str:
    return f"{u.prenom} {u.nom}".strip()


def _anomalie(u: User, a: Application, today: date) -> str | None:
    """Raison pour laquelle un acces actif pose probleme (None si rien a signaler)."""
    raisons = []
    if u.statut == EmployeeStatus.sorti:
        raisons.append("salarié sorti")
    elif u.statut == EmployeeStatus.en_depart and u.date_sortie and u.date_sortie < today:
        raisons.append("date de sortie dépassée")
    if not a.actif:
        raisons.append("application désactivée")
    return ", ".join(raisons) or None


def _acces_actifs(session: Session, scope: Scope):
    stmt = (select(UserApplication, User, Application)
            .join(User, User.id == UserApplication.user_id)
            .join(Application, Application.id == UserApplication.application_id)
            .where(UserApplication.acces == True))  # noqa: E712
    return scope.where(stmt, User.entite_id)


def _condition_anomalie(today: date):
    """Condition SQL equivalente a `_anomalie(u, a, today) is not None`."""
    return or_(
        User.statut == EmployeeStatus.sorti,
        and_(
            User.statut == EmployeeStatus.en_depart,
            User.date_sortie.is_not(None),
            User.date_sortie < today,
        ),
        Application.actif == False,  # noqa: E712
    )


def compter_anomalies(session: Session, scope: Scope, today: date | None = None) -> int:
    """Nombre d'acces actifs en anomalie dans la portee, calcule par simple COUNT(*) SQL."""
    jour = today or jour_local()
    stmt = (
        select(func.count())
        .select_from(UserApplication)
        .join(User, User.id == UserApplication.user_id)
        .join(Application, Application.id == UserApplication.application_id)
        .where(UserApplication.acces == True, _condition_anomalie(jour))  # noqa: E712
    )
    return int(session.exec(scope.where(stmt, User.entite_id)).one())


def anomalies(session: Session, scope: Scope, today: date | None = None) -> list[dict]:
    today = today or jour_local()
    noms = {e.id: e.nom for e in session.exec(select(Entite)).all()}
    out = []
    for ua, u, a in session.exec(_acces_actifs(session, scope).order_by(User.nom, User.prenom, Application.nom)).all():
        raison = _anomalie(u, a, today)
        if raison:
            out.append({"user_id": u.id, "matricule": u.matricule, "salarie": _libelle(u), "entite": noms.get(u.entite_id),
                        "application": a.nom, "anomalie": raison, "acces_id": ua.id})
    return out


def lire_acces_vises(session: Session, acces_ids: list[int], *, verrouiller: bool) -> list:
    """Lignes (acces, salarie, application) visees par un retrait direct. verrouiller=True : ordre unique de
    app/ordre_verrous.py, commun a l'ecran et au clic /v1 : salaries (rang 3) puis leurs comptes (rang 4), puis les seules
    lignes UserApplication (rang 7) par identifiant croissant. Jamais de verrou sur la jointure entiere, qui prendrait
    User, Application et acces dans un ordre libre et pourrait interbloquer deux retraits concurrents (revue PR #571)."""
    stmt = (select(UserApplication, User, Application)
            .join(User, User.id == UserApplication.user_id)
            .join(Application, Application.id == UserApplication.application_id)
            .where(UserApplication.id.in_(acces_ids))
            .order_by(UserApplication.id))
    if verrouiller:
        salaries = session.exec(select(UserApplication.user_id).where(UserApplication.id.in_(acces_ids))).all()
        ordre_verrous.verrouiller_salaries_et_comptes(session, salaries)
        stmt = stmt.with_for_update(of=UserApplication).execution_options(populate_existing=True)
    return session.exec(stmt).all()


def _retirer_dans_session(session: Session, account: Account, acces_ids: list[int], scope: Scope = GLOBAL, *,
                          acteur: str | None = None, confirme_par: str | None = None) -> dict:
    """Ecrit et trace le retrait sans valider la transaction (flush) ; rend le rapport ("retires", "refuses"). Un identifiant
    inconnu OU hors de la portee (`scope`) refuse tout le lot avec le meme 404 uniforme, comme suppression-lot : jamais
    de difference observable entre "n'existe pas" et "hors perimetre". Verrouille les lignes visees (lire_acces_vises,
    meme ordre que le clic /v1) pour qu'un double retrait simultane du meme acces ne cree jamais deux taches "a_faire" : le second lit l'etat
    ecrit par le premier une fois son verrou relache."""
    wanted = list(dict.fromkeys(acces_ids))
    rows = lire_acces_vises(session, wanted, verrouiller=True)
    if len(rows) != len(wanted) or any(not scope.allows(u.entite_id) for _, u, _ in rows):
        raise HTTPException(404, ACCES_INTROUVABLE)
    today = jour_local()
    now = datetime.utcnow()
    retires: list[int] = []
    refuses: list[dict] = []
    a_retirer = []
    for ua, u, a in rows:
        if not ua.acces:
            refuses.append({"acces_id": ua.id, "raison": "accès déjà retiré"})
        elif not _anomalie(u, a, today):
            refuses.append({"acces_id": ua.id, "raison": "accès actif sans anomalie"})
        else:
            a_retirer.append((ua, u, a))
    if a_retirer:
        entites = {u.entite_id for _, u, _ in a_retirer if u.entite_id is not None}
        # Perimetre jamais vide : une liste vide signifierait "toutes les entites" pour revue_periode.est_complete, et
        # cette revue "support" (pas une campagne) ne doit jamais etre comptee comme une revue complete qui repousse
        # l'echeance periodique, meme quand le lot ne touche que des salaries sans entite.
        entites_perimetre = sorted(entites) if entites else [ENTITE_HORS_PERIMETRE_SUPPORT]
        revue = RevueAcces(titre=f"Retrait direct depuis Anomalies du {today:%d/%m/%Y}", statut="cloturee",
                           cree_par=account.username, cloture_par=account.username, cloture_le=now,
                           perimetre={"entites": entites_perimetre, "applications": sorted({a.id for _, _, a in a_retirer})})
        session.add(revue)
        session.flush()
        for ua, u, a in a_retirer:
            ua.acces = False
            ua.date_maj = now
            session.add(ua)
            session.add(RevueLigne(revue_id=revue.id, user_id=u.id, user_application_id=ua.id, entite_id=u.entite_id,
                                   matricule=u.matricule, application=a.nom, anomalie=_anomalie(u, a, today),
                                   decision="a_retirer", decide_par=account.username, decide_le=now, retrait="a_faire"))
            retires.append(ua.id)
        acces_service.tracer_en_masse(session, acteur or account.username, "acces_applicatif", MODIFIE,
                                      [(u.id, a.id, (True, None), (False, None)) for _, u, a in a_retirer],
                                      target="revues/anomalies", confirme_par=confirme_par)
    return {"retires": retires, "refuses": refuses}


def retirer_anomalies(session: Session, account: Account, acces_ids: list[int], scope: Scope = GLOBAL,
                      *, commit: bool = True, acteur: str | None = None, confirme_par: str | None = None) -> dict:
    """Retire directement un ou plusieurs acces en anomalie (onglet Anomalies). Un identifiant inconnu ou hors de
    `scope` refuse tout le lot (404, comme suppression-lot). Un acces deja retire, ou actif mais sans anomalie, est
    liste dans "refuses" avec sa raison, sans bloquer le reste du lot (rapport par ligne). Reutilise le mecanisme de
    retrait existant (RevueLigne.retrait = "a_faire", lu par GET /revues/retraits) via une revue "support" cloturee
    sans rapport PDF (ce n'est pas une campagne) : GET/POST /revues/retraits* et la purge RGPD s'appliquent sans
    modification.

    commit=False (clic d'une confirmation /v1) : rien n'est valide ici ; revues_rgpd_actions ecrit le bilan dans le meme
    point de sauvegarde que l'ecran, apres avoir elle-meme compare la situation attendue. acteur : jeton /v1, confirme_par : la
    personne qui a clique."""
    if not commit:
        return _retirer_dans_session(session, account, acces_ids, scope, acteur=acteur, confirme_par=confirme_par)
    with traces_reportees(session) as traces:
        rapport = _retirer_dans_session(session, account, acces_ids, scope)
    if rapport["retires"]:
        # Traces dans la MEME transaction que l'ecriture (jamais de retrait sans sa trace, ni l'inverse).
        sceller(session, traces + [trace(account.username, "revue_retrait_anomalie", target="revues/anomalies",
                                         detail=f"{len(rapport['retires'])} acces retiré(s), {len(rapport['refuses'])} refusé(s)")])
    session.commit()
    return rapport


def _filtrer_acces(stmt, scope: Scope, entite_id: int | None = None, application_id: int | None = None):
    stmt = (stmt.join(User, User.id == UserApplication.user_id)
            .join(Application, Application.id == UserApplication.application_id))
    stmt = scope.where(stmt, User.entite_id)
    if entite_id is not None:
        stmt = stmt.where(User.entite_id == entite_id)
    if application_id is not None:
        stmt = stmt.where(UserApplication.application_id == application_id)
    return stmt


def acces_pagine(session: Session, scope: Scope, entite_id: int | None = None, application_id: int | None = None,
                 *, limit: int | None = None, offset: int = 0) -> tuple[int, list[dict]]:
    """Rapport "qui a acces a quoi" : une page de lignes dans le perimetre, et le total."""
    if offset < 0:
        raise ValueError("offset doit etre positif ou nul")
    if limit is not None and limit < 1:
        raise ValueError("limit doit etre au moins 1")
    stmt = _filtrer_acces(select(UserApplication, User, Application, Entite.nom), scope, entite_id, application_id)
    stmt = stmt.outerjoin(Entite, Entite.id == User.entite_id).order_by(
        Application.nom, User.nom, User.prenom, UserApplication.id
    )
    if limit is None and offset == 0:
        total = None
    else:
        total = int(session.exec(
            _filtrer_acces(select(func.count(UserApplication.id)).select_from(UserApplication), scope, entite_id, application_id)
        ).one())
        if offset:
            stmt = stmt.offset(offset)
        if limit is not None:
            stmt = stmt.limit(limit)
    today = jour_local()
    rows = []
    for ua, u, a, entite_nom in session.exec(stmt).all():
        rows.append({"matricule": u.matricule or "", "salarie": _libelle(u), "entite": entite_nom or "", "service": u.service or "",
                     "statut_salarie": u.statut.value, "application": a.nom, "acces": "oui" if ua.acces else "non", "note": ua.note or "",
                     "attribue_par": ua.attribue_par or "", "date_maj": str(ua.date_maj)[:10],
                     "anomalie": (_anomalie(u, a, today) or "") if ua.acces else ""})
    return (len(rows) if total is None else total), rows


def acces(session: Session, scope: Scope, entite_id: int | None = None, application_id: int | None = None) -> list[dict]:
    """Rapport "qui a acces a quoi" : une ligne par acces (actif ou non), dans le perimetre."""
    return acces_pagine(session, scope, entite_id, application_id)[1]


# --- Campagnes ---

def acces_a_revoir(session: Session, entite_ids: list[int], application_ids: list[int]) -> list:
    """Acces actifs (UserApplication, User, Application) que la revue reprendrait : ecran et /v1."""
    perimetre: Scope = expand_scope(session, set(entite_ids)) if entite_ids else GLOBAL
    stmt = _acces_actifs(session, perimetre)
    if application_ids:
        stmt = stmt.where(UserApplication.application_id.in_(application_ids))
    stmt = stmt.order_by(User.nom, User.prenom, Application.nom).execution_options(populate_existing=True)
    return session.exec(stmt).all()


def acces_a_revoir_sous_verrou(session: Session, entite_ids: list[int], application_ids: list[int], *,
                               sans_attente: bool = False) -> list | None:
    """Acces a revoir, salaries verrouilles : les lignes n'ont pas de cle etrangere vers eux, une purge simultanee les laisserait
    derriere elle. sans_attente (ligne Confirmation deja tenue) : None si un salarie vise est tenu ailleurs."""
    vises = {u.id for _, u, _ in acces_a_revoir(session, entite_ids, application_ids)}
    tenus = ordre_verrous.verrouiller_salaries(session, User.id.in_(vises), sans_attente=sans_attente)
    if sans_attente and tenus != vises:
        return None
    return [r for r in acces_a_revoir(session, entite_ids, application_ids) if r[1].id in tenus]


def _creer_dans_session(session: Session, account: Account, titre: str, echeance: date | None, entite_ids: list[int],
                        application_ids: list[int], lus: list | None = None) -> tuple[RevueAcces, int]:
    """Ecrit la revue et ses lignes sans valider la transaction (flush) ; rend la revue et le nombre d'acces a revoir."""
    if revue_ouverte(session):
        raise HTTPException(409, "Une revue est déjà en cours : clôturez-la avant d'en lancer une autre.")
    rows = acces_a_revoir_sous_verrou(session, entite_ids, application_ids) if lus is None else lus
    if not rows:
        raise HTTPException(400, "Aucun accès actif à revoir pour ce périmètre.")
    revue = RevueAcces(titre=titre, echeance=echeance, cree_par=account.username,
                       perimetre={"entites": sorted(set(entite_ids)), "applications": sorted(set(application_ids))})
    session.add(revue)
    session.flush()
    today = jour_local()
    for ua, u, a in rows:
        session.add(RevueLigne(revue_id=revue.id, user_id=u.id, user_application_id=ua.id, entite_id=u.entite_id,
                               matricule=u.matricule, application=a.nom, note=ua.note, anomalie=_anomalie(u, a, today)))
    session.flush()
    return revue, len(rows)


def creer(session: Session, account: Account, titre: str, echeance: date | None, entite_ids: list[int], application_ids: list[int],
          *, commit: bool = True, lus: list | None = None) -> RevueAcces:
    """Lance une revue. commit=False (clic d'une confirmation /v1) : rien n'est valide ni trace ici ; confirmations.valider
    tient le verrou revue_lancement_unique jusqu'apres le commit et l'appelant trace dans le meme point de sauvegarde.
    `lus` : les acces que ce clic a deja lus sous verrou et controles, seuls ecrits."""
    if not commit:
        return _creer_dans_session(session, account, titre, echeance, entite_ids, application_ids, lus)[0]
    with depot_verrou.revue_lancement_unique() as seul:
        if not seul:
            raise HTTPException(409, depot_verrou.REVUE_LANCEMENT_EN_COURS)
        revue, nb_lignes = _creer_dans_session(session, account, titre, echeance, entite_ids, application_ids)
        # Trace chainee dans la transaction de creation, sous le verrou : jamais de revue sans sa trace, ni de trace sans revue.
        audit_scelle(session, account.username, "revue_lancee", target=f"revue/{revue.id}",
                     detail=f"{nb_lignes} acces a revoir")
        session.commit()
    session.refresh(revue)
    return revue


def compteurs(session: Session, revue_id: int, scope: Scope) -> dict:
    lignes = session.exec(scope.where(select(RevueLigne).where(RevueLigne.revue_id == revue_id), RevueLigne.entite_id)).all()
    c = {"total": len(lignes), "a_traiter": 0, "maintenu": 0, "a_retirer": 0, "anomalies": 0}
    for l in lignes:
        c[l.decision] += 1
        c["anomalies"] += 1 if l.anomalie else 0
    return c


def _verrouiller_revue(session: Session, revue: RevueAcces) -> None:
    """Verrouille la ligne de la revue et en relit l'etat : decisions et ecriture de la cloture se suivent, jamais ensemble.

    Sans ce verrou, une decision arrivant pendant cette ecriture etait enregistree apres la relecture des lignes : le rapport scelle
    ne la contenait pas et le retrait decide n'etait jamais marque a faire. Deux clotures simultanees validaient deux rapports."""
    session.exec(select(RevueAcces).where(RevueAcces.id == revue.id).with_for_update()
                 .execution_options(populate_existing=True)).one()


def decider(session: Session, account: Account, scope: Scope, revue: RevueAcces, ids: list[int], decision: str, commentaire: str | None) -> int:
    _verrouiller_revue(session, revue)
    if revue.statut != "en_cours":
        raise HTTPException(409, "Cette revue est clôturée : les décisions ne se modifient plus.")
    if decision not in DECISIONS:
        raise HTTPException(400, "Décision inconnue")
    wanted = set(ids)
    # Lignes verrouillees par identifiant : une purge simultanee attend, ou les efface d'abord et elles sont alors introuvables.
    choisies = (select(RevueLigne).where(RevueLigne.revue_id == revue.id, RevueLigne.id.in_(wanted)).order_by(RevueLigne.id)
                .with_for_update().execution_options(populate_existing=True))
    lignes = [l for l in session.exec(choisies).all() if scope.allows(l.entite_id)]
    if not wanted or len(lignes) != len(wanted):
        raise HTTPException(404, "Ligne de revue introuvable")
    now = datetime.utcnow()
    for l in lignes:
        l.decision = decision
        l.commentaire = (commentaire or "").strip() or None
        l.decide_par = account.username if decision != "a_traiter" else None
        l.decide_le = now if decision != "a_traiter" else None
        session.add(l)
    audit_scelle(session, account.username, "revue_decision", target=f"revue/{revue.id}",
                 detail=f"{len(lignes)} ligne(s) : {decision}")
    session.commit()
    return len(lignes)


def _contenu_rapport(session: Session, revue: RevueAcces, lignes: list[RevueLigne]) -> dict:
    """Tout ce que le PDF imprime, hors l'heure de cloture : _rapport_pdf ne lit rien d'autre. La cloture le relit sous verrou."""
    perimetre = (revue.perimetre or {}).get("entites", [])
    entites = select(Entite.id, Entite.nom).where(Entite.id.in_({*perimetre, *(l.entite_id for l in lignes)}))
    return {"modele": load_template(session), "numero": revue.id, "titre": revue.titre, "perimetre": perimetre, "cree_le": revue.cree_le,
            "cree_par": revue.cree_par, "entites": dict(session.exec(entites).all()), "lignes": [l.model_dump() for l in lignes]}


def _rapport_pdf(contenu: dict, cloture_le: datetime) -> bytes:
    numero, noms = contenu["numero"], contenu["entites"]
    lignes = [RevueLigne(**l) for l in contenu["lignes"]]
    styles = feuille_de_styles()
    petit = ParagraphStyle("petit", parent=styles["Normal"], fontSize=7, leading=8.5)
    template = contenu["modele"]
    buf = io.BytesIO()
    doc = DocBalise(buf, pagesize=landscape(A4), title=f"Revue des droits d'accès n{numero}", leftMargin=12 * mm, rightMargin=12 * mm)
    c = {"maintenu": 0, "a_retirer": 0}
    for l in lignes:
        c[l.decision] = c.get(l.decision, 0) + 1
    entites = ", ".join(noms.get(i, str(i)) for i in contenu["perimetre"]) or "toutes les entités"
    story = [
        *header_flowables(template, styles),
        Paragraph(f"Revue des droits d'accès n{numero} : {contenu['titre']}", styles["Title"]),
        Paragraph(f"Périmètre : {entites}. Lancée le {contenu['cree_le']:%d/%m/%Y} par {contenu['cree_par']}, "
                  f"clôturée le {cloture_le:%d/%m/%Y}.", styles["Normal"]),
        Paragraph(f"{len(lignes)} accès revus : {c['maintenu']} maintenu(s), {c['a_retirer']} à retirer, "
                  f"{sum(1 for l in lignes if l.anomalie)} anomalie(s) signalée(s) au lancement.", styles["Normal"]),
        Paragraph("Les personnes sont désignées par leur matricule. Les accès à retirer passent à \"non\" dans Kikan à la clôture ; le retrait dans "
                  "l'application concernée est suivi et confirmé séparément.", petit),
        Spacer(1, 5 * mm),
    ]
    data = [["Matricule", "Application", "Entité", "Anomalie", "Décision", "Relu par", "Le", "Commentaire"]]
    for l in lignes:
        data.append([l.matricule or f"id-{l.user_id}", Paragraph(l.application, petit), Paragraph(noms.get(l.entite_id, "-"), petit),
                     Paragraph(l.anomalie or "-", petit), "maintenu" if l.decision == "maintenu" else "À RETIRER",
                     l.decide_par or "-", f"{l.decide_le:%d/%m/%Y}" if l.decide_le else "-", Paragraph((l.commentaire or "-")[:120], petit)])
    table = TableBalisee(data, repeatRows=1, colWidths=[24 * mm, 38 * mm, 32 * mm, 36 * mm, 22 * mm, 24 * mm, 20 * mm, 70 * mm])
    table.setStyle(style_tableau([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor(BLEU_MARQUE)), ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("GRID", (0, 0), (-1, -1), 0.4, colors.grey), ("FONTSIZE", (0, 0), (-1, -1), 7), ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#eef2f7")]),
    ]))
    story.append(table)
    story.extend(mentions_flowables(template, styles))
    footer = footer_callback(template, landscape(A4))
    if footer:
        doc.build(story, onFirstPage=footer, onLaterPages=footer)
    else:
        doc.build(story)
    return ajouter_structure(buf.getvalue(), doc.etat.racine, doc.title)


def lignes_du_rapport(session: Session, revue_id: int) -> int | None:
    """Nombre d'acces du rapport scelle, tel que `cloturer` l'a note au journal. Ni le texte du PDF (titre et commentaires saisis), ni
    les lignes restant en base (la purge d'un salarie retire les siennes) ne le garantissent. None si cette entree manque."""
    details = session.exec(select(AuditLog.detail).where(AuditLog.action == "revue_cloturee", AuditLog.target == f"revue/{revue_id}")).all()
    trouve = re.match(r"(\d+) acces revus, ", details[0] or "") if len(details) == 1 else None
    return int(trouve[1]) if trouve else None


def _lire_cloture(session: Session, revue: RevueAcces, *, verrouiller: bool = False) -> tuple[list[RevueLigne], list[UserApplication]]:
    """Lignes de la revue et acces a retirer ; 409 si la revue est close ou si une ligne reste a traiter."""
    if revue.statut != "en_cours":
        raise HTTPException(409, "Cette revue est déjà clôturée.")
    lignes = session.exec(select(RevueLigne).where(RevueLigne.revue_id == revue.id).order_by(RevueLigne.id)).all()
    restant = sum(1 for l in lignes if l.decision == "a_traiter")
    if restant:
        raise HTTPException(409, f"{restant} accès restent à traiter : toutes les lignes doivent être décidées avant la clôture.")
    ids = [l.user_application_id for l in lignes if l.decision == "a_retirer" and l.user_application_id]
    stmt = select(UserApplication).where(UserApplication.id.in_(ids)).order_by(UserApplication.id)
    return lignes, session.exec(stmt.with_for_update() if verrouiller else stmt).all()


def _ecarter_rapport(session: Session, key: str, ref: str, empreinte: str) -> None:
    """Retire le PDF d'une cloture qui n'aboutit pas, ou le suit pour suppression. Ne leve jamais : le refus d'origine doit sortir tel
    quel. Si meme le suivi echoue (base injoignable), il ne reste que le journal : revue et empreinte de la cle, sans donnee."""
    # Un depot distant en echec laisse le PDF dans le tampon local, mais une copie a pu arriver sur le stockage.
    for copie in [ref, make_reference(target_for(key), key)] if is_pending(ref) else [ref]:
        try:
            ecarter_copie_inutile(session, RevueAcces.rapport_ref, copie, copie, empreinte, "default")
        except Exception as exc:  # noqa: BLE001
            journal_securise.erreur(log, "Rapport d'une cloture refusee ni retire ni suivi : %s", identifiant_journal(copie), exc=exc)


def cloturer(session: Session, account: Account, revue: RevueAcces, verifier_auteur: Callable[[], object]) -> dict:
    """Le PDF est scelle et depose AVANT toute ecriture en base (si le stockage echoue, rien n'a change) et sans aucun verrou : le
    stockage et l'horodatage peuvent etre lents. Les verrous viennent ensuite, dans l'ordre unique (app/ordre_verrous.py), et tout est
    relu : si l'auteur n'a plus le droit de cloturer (`verifier_auteur` leve le refus de la route), ou si un acces a retirer ou le
    contenu du PDF a change depuis la lecture, la cloture est refusee et le PDF ecarte."""
    lignes, acces_vises = _lire_cloture(session, revue)
    contenu, acces_lus = _contenu_rapport(session, revue, lignes), [ua.model_dump() for ua in acces_vises]
    salaries = {l.user_id for l in lignes}   # acces maintenus compris : une purge simultanee retire leur ligne, pas leur matricule du PDF
    now = datetime.utcnow()
    sealed = seal_pdf(_rapport_pdf(contenu, now), reason=f"Revue des droits d'accès n{revue.id}")
    empreinte = sha256_hex(sealed)
    # Nom propre a chaque tentative : deux clotures simultanees n'ecrivent jamais le meme fichier.
    key = f"{now.year}/{now:%Y_%m_%d}_REVUE-ACCES_{revue.id:03d}_{uuid.uuid4().hex}.pdf"
    ref = store_document(key, sealed, meta_for("Revue des acces", now.year, numero=revue.id, when=now))
    try:
        ordre_verrous.verrouiller_salaries_et_comptes(session, salaries, comptes_ids=[account.id])
        session.expire_all()   # rien de ce qui a ete lu avant le depot ne sert encore : tout est relu en base
        verifier_auteur()
        _verrouiller_revue(session, revue)
        lignes, acces_vises = _lire_cloture(session, revue, verrouiller=True)
        if (_contenu_rapport(session, revue, lignes), [ua.model_dump() for ua in acces_vises]) != (contenu, acces_lus):
            raise HTTPException(409, "La revue ou un accès à retirer a changé pendant la clôture : vérifiez les décisions, puis relancez la clôture.")
        # Ecritures groupees : une requete par ligne allongerait la duree des verrous avec la taille de la revue.
        session.exec(update(RevueLigne).where(RevueLigne.revue_id == revue.id, RevueLigne.decision == "a_retirer").values(retrait="a_faire"))
        actifs = [ua.id for ua in acces_vises if ua.acces]
        retires = [(ua.user_id, ua.application_id, (True, None), (False, None)) for ua in acces_vises if ua.acces]
        session.exec(update(UserApplication).where(UserApplication.id.in_(actifs)).values(acces=False, date_maj=now))
        revue.statut = "cloturee"
        revue.cloture_le, revue.cloture_par = now, account.username
        revue.rapport_ref, revue.rapport_empreinte = ref, empreinte
        session.add(revue)
        with traces_reportees(session) as traces:
            acces_service.tracer_en_masse(session, account.username, "acces_applicatif", MODIFIE, retires, target=f"revue/{revue.id}")
        sceller(session, traces + [trace(account.username, "revue_cloturee", target=f"revue/{revue.id}",
                                         detail=f"{len(lignes)} acces revus, {len(actifs)} passe(s) a non, empreinte {empreinte[:12]}")])
        session.commit()
    except Exception:
        _ecarter_rapport(session, key, ref, empreinte)
        raise
    return {"acces_retires": len(actifs), "lignes": len(lignes), "empreinte": empreinte}


def effacer_lignes_salaries(session: Session, salaries_ids: list[int], *, orphelines: bool = False) -> int:
    """Seul effacement des lignes de revue, commun a la purge et aux suppressions, dans la transaction de l'appelant (elles n'ont
    pas de cle etrangere vers le salarie). Le rapport scelle d'une revue close n'est pas touche. Rend le nombre de lignes
    effacees dont le salarie n'etait pas vise (orphelines)."""
    lignes = ordre_verrous.verrouiller_lignes_revue_salaries(session, salaries_ids, orphelines=orphelines)
    if lignes:
        session.exec(delete(RevueLigne).where(RevueLigne.id.in_([ligne for ligne, _ in lignes])))
    vises = set(salaries_ids)
    return sum(salarie not in vises for _, salarie in lignes)


def compter_lignes_orphelines(session: Session) -> int:
    existe = select(User.id).where(User.id == RevueLigne.user_id).exists()
    return session.exec(select(func.count(RevueLigne.id)).where(~existe)).one()


def retraits(session: Session, scope: Scope = GLOBAL) -> list[dict]:
    """Retraits a faire dans les applications : tous pour l'ecran (informatique), ceux du perimetre du jeton pour /v1."""
    stmt = (select(RevueLigne, RevueAcces).join(RevueAcces, RevueAcces.id == RevueLigne.revue_id)
            .where(RevueLigne.retrait == "a_faire").order_by(RevueAcces.cloture_le, RevueLigne.id))
    rows = session.exec(scope.where(stmt, RevueLigne.entite_id)).all()
    noms = {u.id: _libelle(u) for u in session.exec(select(User).where(User.id.in_({l.user_id for l, _ in rows}))).all()} if rows else {}
    return [{"id": l.id, "revue_id": r.id, "revue": r.titre, "cloture_le": r.cloture_le, "matricule": l.matricule, "salarie": noms.get(l.user_id),
             "application": l.application, "commentaire": l.commentaire} for l, r in rows]


def confirmer_retraits(session: Session, account: Account, ids: list[int]) -> int:
    n, now = 0, datetime.utcnow()
    # Lignes verrouillees par identifiant : une confirmation simultanee attend, relit, et ne les confirme ni ne les trace a nouveau.
    a_faire = (select(RevueLigne).where(RevueLigne.id.in_(ids or [0]), RevueLigne.retrait == "a_faire").order_by(RevueLigne.id)
               .with_for_update().execution_options(populate_existing=True))
    for l in session.exec(a_faire).all():
        l.retrait, l.retrait_par, l.retrait_le = "fait", account.username, now
        session.add(l)
        n += 1
    if n:
        audit_scelle(session, account.username, "revue_retrait_confirme", detail=f"{n} retrait(s) confirme(s) dans les systemes")
    session.commit()
    return n


def periode_mois(session: Session) -> int:
    return revue_periode.lire_periode(appsettings.get(session, revue_periode.CLE_REGLAGE))


def preavis_jours(session: Session) -> int:
    return revue_periode.lire_preavis_jours(appsettings.get(session, revue_periode.CLE_PREAVIS))


def retrait_delai_jours(session: Session) -> int:
    return revue_periode.lire_retrait_delai_jours(appsettings.get(session, revue_periode.CLE_RETRAIT_DELAI))


def delai_date_limite_jours(session: Session) -> int:
    return revue_periode.lire_delai_date_limite_jours(appsettings.get(session, revue_periode.CLE_DELAI_DATE_LIMITE))


def allongement_signale_jours(session: Session) -> int:
    return revue_periode.lire_allongement_signale_jours(appsettings.get(session, revue_periode.CLE_ALLONGEMENT_SIGNALE))


def rapport_alerte_heures(session: Session) -> int:
    return revue_periode.lire_rapport_alerte_heures(appsettings.get(session, revue_periode.CLE_RAPPORT_ALERTE))


def delais_regles(session: Session) -> dict[str, int]:
    return {
        "preavis_jours": preavis_jours(session),
        "retrait_delai_jours": retrait_delai_jours(session),
        "delai_date_limite_jours": delai_date_limite_jours(session),
        "allongement_signale_jours": allongement_signale_jours(session),
        "rapport_alerte_heures": rapport_alerte_heures(session),
    }


def revue_ouverte(session: Session) -> RevueAcces | None:
    return session.exec(select(RevueAcces).where(RevueAcces.statut == "en_cours")).first()


def cloturees(session: Session) -> list[RevueAcces]:
    return session.exec(select(RevueAcces).where(RevueAcces.statut == "cloturee").order_by(RevueAcces.cloture_le.desc())).all()


def visibles(session: Session, revues: list[RevueAcces], scope: Scope) -> list[RevueAcces]:
    """Revues ayant au moins une ligne dans la portee (toutes pour une portee globale) : une autre est traitee comme absente,
    comme dans lister_revues et le 404 neutre des revues (#595)."""
    if scope.globale or not revues:
        return revues
    ids = {r.id for r in revues}
    avec_ligne = set(session.exec(scope.where(select(RevueLigne.revue_id).where(RevueLigne.revue_id.in_(ids)).distinct(),
                                              RevueLigne.entite_id)).all())
    return [r for r in revues if r.id in avec_ligne]


def applications_globales(session: Session) -> set[int]:
    """Applications qui suivent la periode globale (sans periode propre)."""
    return set(session.exec(select(Application.id).where(Application.revue_periode_mois.is_(None))).all())


def est_complete(session: Session, perimetre: dict | None, globales: set[int] | None = None) -> bool:
    return revue_periode.est_complete(perimetre, applications_globales(session) if globales is None else globales)


def derniere_complete(session: Session) -> RevueAcces | None:
    """Derniere revue cloturee complete : toutes les entites, et toutes les applications qui suivent la periode globale."""
    globales = applications_globales(session)
    return next((r for r in cloturees(session) if revue_periode.est_complete(r.perimetre, globales)), None)


def prochaine_echeance(session: Session, periode: int) -> date | None:
    derniere = derniere_complete(session)
    return revue_periode.echeance(heure_locale(derniere.cloture_le).date() if derniere else None, periode)


def derniere_couvrante(session: Session, application_id: int, revues: list[RevueAcces] | None = None) -> RevueAcces | None:
    """Derniere revue cloturee qui couvrait l'application pour toutes les entites."""
    revues = cloturees(session) if revues is None else revues
    return next((r for r in revues if revue_periode.couvre_application(r.perimetre, application_id)), None)


def echeances_applications(session: Session, scope: Scope = GLOBAL, today: date | None = None) -> list[dict]:
    """Echeance de chaque application active a periode propre, visible du compte (catalogue commun ou entite de sa portee) :
    derniere revue cloturee qui la couvrait, prochaine echeance, etat. Des noms d'applications, des dates et des durees."""
    today = today or jour_local()
    stmt = select(Application).where(Application.revue_periode_mois.is_not(None), Application.actif == True)  # noqa: E712
    if not scope.globale:
        stmt = stmt.where(Application.entite_id.is_(None) | Application.entite_id.in_(scope.ids))
    apps = session.exec(stmt).all()
    if not apps:
        return []
    revues = visibles(session, cloturees(session), scope)
    ouverte = next(iter(visibles(session, [r for r in [revue_ouverte(session)] if r], scope)), None)
    avec_acces = set(session.exec(select(UserApplication.application_id).where(UserApplication.acces == True)).all())  # noqa: E712
    preavis_regle = preavis_jours(session)
    out = []
    for a in apps:
        periode = revue_periode.lire_periode_application(a.revue_periode_mois)
        preavis_app = revue_periode.preavis_applique(preavis_regle, periode)
        derniere = derniere_couvrante(session, a.id, revues)
        prochaine = revue_periode.echeance(heure_locale(derniere.cloture_le).date() if derniere else None, periode)
        en_cours = bool(ouverte and revue_periode.couvre_application(ouverte.perimetre, a.id))
        out.append({"application_id": a.id, "nom": a.nom, "periode_mois": periode, "acces_actifs": a.id in avec_acces,
                    "derniere_revue": {"id": derniere.id, "titre": derniere.titre, "cloture_le": derniere.cloture_le} if derniere else None,
                    "echeance": prochaine, **revue_periode.etat(prochaine, today, en_cours, preavis_jours=preavis_app)})
    return sorted(out, key=lambda x: (x["echeance"] is not None, x["echeance"] or today, x["nom"].lower()))


def applications_dues(session: Session, today: date | None = None) -> list[dict]:
    """Applications a periode propre dont la revue est a lancer (a partir du preavis avant l'echeance, ou jamais couvertes),
    avec des acces actifs, et qu'aucune revue en cours ne couvre."""
    today = today or jour_local()
    preavis_regle = preavis_jours(session)
    return [a for a in echeances_applications(session, GLOBAL, today)
            if a["acces_actifs"] and a["etat"] != "en_cours"
            and revue_periode.rappel_du(a["echeance"], today,
                                        preavis_jours=revue_periode.preavis_applique(preavis_regle, a["periode_mois"]))]


def situation_periodique(session: Session, today: date | None = None, scope: Scope = GLOBAL) -> dict:
    """Encadre "Revue periodique" : periode, derniere revue complete, echeance, etat, et echeances des applications a periode
    propre visibles du compte (des noms d'applications, des dates et des durees, aucune donnee personnelle)."""
    today = today or jour_local()
    periode = periode_mois(session)
    preavis_eff = revue_periode.preavis_applique(preavis_jours(session), periode)
    delai_limite = delai_date_limite_jours(session)
    globales = applications_globales(session)
    derniere = next((r for r in visibles(session, cloturees(session), scope) if revue_periode.est_complete(r.perimetre, globales)), None)
    ouverte = next(iter(visibles(session, [r for r in [revue_ouverte(session)] if r], scope)), None)
    prochaine = revue_periode.echeance(heure_locale(derniere.cloture_le).date() if derniere else None, periode)
    en_cours = None
    if ouverte:
        complete = est_complete(session, ouverte.perimetre)
        en_cours = {"id": ouverte.id, "titre": ouverte.titre, "echeance": ouverte.echeance, "complete": complete,
                    "echeance_si_cloturee_aujourdhui": revue_periode.ajouter_mois(today, periode) if complete else None}
    return {"periode_mois": periode, "periode_defaut": revue_periode.PERIODE_DEFAUT, "preavis_jours": preavis_eff,
            "derniere_complete": {"id": derniere.id, "titre": derniere.titre, "cloture_le": derniere.cloture_le} if derniere else None,
            "echeance": prochaine, **revue_periode.etat(prochaine, today, ouverte is not None, preavis_jours=preavis_eff), "revue_en_cours": en_cours,
            "date_limite_proposee": revue_periode.date_limite_proposee(prochaine, today, delai_jours=delai_limite),
            "applications": echeances_applications(session, scope, today)}


def etat_rappels(session: Session, today: date | None = None) -> dict:
    """Compteurs pour les rappels e-mail et le tableau de bord (nombres et dates seulement)."""
    today = today or jour_local()
    periode = periode_mois(session)
    preavis_eff = revue_periode.preavis_applique(preavis_jours(session), periode)
    delai_retrait = retrait_delai_jours(session)
    ouverte = revue_ouverte(session)
    a_traiter = len(session.exec(select(RevueLigne).where(RevueLigne.revue_id == ouverte.id, RevueLigne.decision == "a_traiter")).all()) if ouverte else 0
    echeance_proche = bool(ouverte and ouverte.echeance and a_traiter and today >= ouverte.echeance - timedelta(days=preavis_eff))
    prochaine = prochaine_echeance(session, periode)
    a_des_acces = session.exec(select(UserApplication.id).where(UserApplication.acces == True).limit(1)).first() is not None  # noqa: E712
    # Une revue en cours suspend le rappel periodique : son propre rappel d'echeance prend le relais.
    periodique = bool(not ouverte and a_des_acces and revue_periode.rappel_du(prochaine, today, preavis_jours=preavis_eff))
    limite = datetime.combine(today, datetime.min.time()) - timedelta(days=delai_retrait)
    retraits_attente = sum(1 for l, r in session.exec(select(RevueLigne, RevueAcces).join(RevueAcces, RevueAcces.id == RevueLigne.revue_id)
                                                       .where(RevueLigne.retrait == "a_faire")).all() if r.cloture_le and r.cloture_le < limite)
    return {"revue_ouverte": bool(ouverte), "a_traiter": a_traiter, "echeance_proche": echeance_proche, "periodique": periodique,
            "periode_mois": periode, "echeance_periodique": prochaine, "retraits_en_attente": retraits_attente,
            "applications_dues": applications_dues(session, today)}
