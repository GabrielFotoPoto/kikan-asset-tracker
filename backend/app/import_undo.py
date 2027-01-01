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

"""Annulation d'un import (page Import).

L'import ne fait que CREER des lignes : annuler revient a supprimer ce que le lot a cree, tant que rien ne s'en sert.
Chaque import reel enregistre un lot (identifiants des lignes creees, via l'evenement after_flush de la session : seules les lignes
inserees par l'import sont rattachees au lot, meme si d'autres personnes travaillent en parallele). L'annulation est tout ou rien :
un seul element utilise ailleurs la refuse, avec la liste de ce qui bloque. Un compte limite a des entites n'annule qu'un lot dont
tous les elements sont dans son perimetre : sinon l'annulation est refusee en entier, sans detail sur ce qui est hors perimetre.
"""
from datetime import datetime

from sqlalchemy import event
from sqlmodel import Session, select

from . import acces_service, correctifs_appareils, integration, ordre_verrous, preparations_service, revue_acces
from .importer import Portee, contient_hors_perimetre
from .models import (
    AccountScope, ApiTokenScope, Application, Asset, AssetStatus, Assignment, AssignmentAsset, Besoin, Entite, ExternalLink,
    ImportLot, Policy, Signature, User, UserApplication,
)
from .resultats import SUPPRIME
from .rules import count

# type suivi -> modele ; l'ordre est celui de la suppression (dependants d'abord)
TRACKED = {
    "acces": UserApplication, "affectation_actif": AssignmentAsset, "affectation": Assignment,
    "actif": Asset, "salarie": User, "application": Application, "entite": Entite,
}
LABELS = {"acces": "accès applicatif(s)", "affectation": "affectation(s)", "actif": "actif(s)", "salarie": "salarié(s)",
          "application": "application(s)", "entite": "entité(s)"}


class Tracker:
    """Collecte les lignes inserees pendant l'import (a utiliser avant le premier flush de l'import)."""

    def __init__(self, session: Session):
        self.session = session
        self.ids: dict[str, list] = {k: [] for k in TRACKED}
        event.listen(session, "after_flush", self._grab)

    def _grab(self, session, _ctx):
        for obj in list(session.new):
            for key, model in TRACKED.items():
                if isinstance(obj, model):
                    if key == "affectation_actif":
                        self.ids[key].append([obj.assignment_id, obj.asset_id])
                    else:
                        self.ids[key].append(obj.id)

    def close(self):
        event.remove(self.session, "after_flush", self._grab)

    def total(self) -> int:
        return sum(len(v) for k, v in self.ids.items() if k != "affectation_actif")


def record(session: Session, kind: str, account: str, digest: str, tracker: Tracker, statuts: dict | None) -> ImportLot | None:
    if tracker.total() == 0:
        return None
    elements = {"ids": {k: v for k, v in tracker.ids.items() if v}}
    if statuts is not None:
        used = {str(aid) for _, aid in tracker.ids["affectation_actif"]}
        elements["statuts_actifs"] = {k: v for k, v in statuts.items() if k in used}
    lot = ImportLot(kind=kind, cree_par=account, sha256=digest, nb_creees=tracker.total(), elements=elements)
    session.add(lot)
    return lot


def _ids(lot: ImportLot, key: str) -> list:
    return (lot.elements or {}).get("ids", {}).get(key, [])


MOTIF_HORS_PERIMETRE = ("Annulation impossible : cet import contient des éléments hors de votre périmètre. "
                        "Seul un compte dont le périmètre couvre tout l'import peut l'annuler.")


def _entites_du_lot(session: Session, lot: ImportLot) -> list[int | None]:
    """Entite de chaque element du lot encore present (celle du salarie pour un acces ou une affectation)."""
    def present(model, key):
        return [o for o in (session.get(model, i) for i in _ids(lot, key)) if o is not None]

    def entite_salarie(user_id):
        user = session.get(User, user_id)
        return user.entite_id if user else None

    entites = [entite_salarie(x.user_id) for x in present(UserApplication, "acces")]
    entites += [entite_salarie(x.user_id) for x in present(Assignment, "affectation")]
    entites += [a.entite_id for a in (session.get(Asset, aid) for _, aid in _ids(lot, "affectation_actif")) if a is not None]
    entites += [a.entite_id for a in present(Asset, "actif")]
    entites += [u.entite_id for u in present(User, "salarie")]
    entites += [a.entite_id for a in present(Application, "application")]
    entites += [e.id for e in present(Entite, "entite")]
    return entites


def hors_perimetre(session: Session, lot: ImportLot, portee: Portee) -> bool:
    """Vrai si un element du lot est hors du perimetre du compte (jamais pour un compte global)."""
    return not portee.globale and contient_hors_perimetre(portee, _entites_du_lot(session, lot))


def analyser(session: Session, lot: ImportLot, portee: Portee) -> dict:
    """Ce qui serait supprime et ce qui bloque (aucune ecriture). Lot hors perimetre : rien n'est detaille."""
    if hors_perimetre(session, lot, portee):
        return {"annulable": False, "statut": lot.statut, "a_supprimer": {}, "deja_absents": 0, "bloquants": [MOTIF_HORS_PERIMETRE]}
    bloquants: list[str] = []
    a_supprimer: dict[str, int] = {}
    absents = 0

    def existing(model, key):
        nonlocal absents
        rows = [session.get(model, i) for i in _ids(lot, key)]
        found = [r for r in rows if r is not None]
        absents += len(rows) - len(found)
        return found

    def bloque(texte: str, n: int):
        if n:
            bloquants.append(f"{n} {texte}")

    acces = existing(UserApplication, "acces")
    a_supprimer["acces"] = len(acces)

    assignments = existing(Assignment, "affectation")
    a_supprimer["affectation"] = len(assignments)
    ids_aff = {a.id for a in assignments}
    bloque("affectation(s) déjà signée(s) (le PDF scellé existe)",
           sum(1 for a in assignments if count(session, Signature, Signature.assignment_id == a.id)))
    bloque("affectation(s) déjà restituée(s)", sum(1 for a in assignments if a.date_restitution is not None))
    bloque("affectation(s) avec constat de non-restitution",
           sum(1 for a in assignments if count(session, AssignmentAsset, AssignmentAsset.assignment_id == a.id, AssignmentAsset.non_restitue_le.is_not(None))))
    bloque("affectation(s) qui ont soldé un besoin de matériel",
           sum(1 for a in assignments if count(session, Besoin, Besoin.assignment_id == a.id)))

    actifs = existing(Asset, "actif")
    a_supprimer["actif"] = len(actifs)
    lies = lambda aid: [x for x in session.exec(select(AssignmentAsset).where(AssignmentAsset.asset_id == aid)).all()
                        if x.assignment_id not in ids_aff]
    bloque("actif(s) affecté(s) depuis l'import", sum(1 for a in actifs if lies(a.id)))
    bloque("actif(s) visé(s) par une préparation à signer",
           len(preparations_service.actifs_dans_preparation_active(session, [a.id for a in actifs])))
    bloque("actif(s) lié(s) à GLPI ou à un système externe",
           sum(1 for a in actifs if count(session, ExternalLink, ExternalLink.objet == "asset", ExternalLink.kikan_id == a.id)))

    salaries = existing(User, "salarie")
    a_supprimer["salarie"] = len(salaries)
    ids_acces = {x.id for x in acces}
    bloque("salarié(s) avec des affectations",
           sum(1 for u in salaries if any(x.id not in ids_aff for x in session.exec(select(Assignment).where(Assignment.user_id == u.id)).all())))
    bloque("salarié(s) avec des accès applicatifs",
           sum(1 for u in salaries if any(x.id not in ids_acces for x in session.exec(select(UserApplication).where(UserApplication.user_id == u.id)).all())))
    bloque("salarié(s) avec des besoins de matériel", sum(1 for u in salaries if count(session, Besoin, Besoin.user_id == u.id)))
    bloque("salarié(s) visé(s) par une préparation à signer",
           len(preparations_service.salaries_dans_preparation_active(session, [u.id for u in salaries])))
    bloque("salarié(s) lié(s) à GLPI ou à un système externe",
           sum(1 for u in salaries if count(session, ExternalLink, ExternalLink.objet == "user", ExternalLink.kikan_id == u.id)))

    applications = existing(Application, "application")
    a_supprimer["application"] = len(applications)
    bloque("application(s) avec des accès attribués",
           sum(1 for a in applications if any(x.id not in ids_acces for x in session.exec(select(UserApplication).where(UserApplication.application_id == a.id)).all())))

    entites = existing(Entite, "entite")
    a_supprimer["entite"] = len(entites)
    ids_ent, codes_ent = {e.id for e in entites}, {e.code for e in entites}
    ids_sal = {u.id for u in salaries}
    ids_act = {a.id for a in actifs}
    ids_app = {a.id for a in applications}
    for label, model, field, own in (("salarié(s)", User, User.entite_id, ids_sal), ("actif(s)", Asset, Asset.entite_id, ids_act),
                                     ("application(s)", Application, Application.entite_id, ids_app)):
        bloque(f"entité(s) utilisée(s) par des {label} hors de l'import",
               sum(1 for e in entites if any(x.id not in own for x in session.exec(select(model).where(field == e.id)).all())))
    bloque("entité(s) qui portent une charte", sum(1 for e in entites if count(session, Policy, Policy.entite_id == e.id)))
    bloque("entité(s) mère(s) d'entités créées ailleurs",
           sum(1 for e in entites if any(c.code not in codes_ent for c in session.exec(select(Entite).where(Entite.code_parent == e.code)).all())))
    bloque("entité(s) dans le périmètre d'un compte ou d'un jeton d'API",
           sum(1 for e in entites if count(session, AccountScope, AccountScope.entite_id == e.id)
               or count(session, ApiTokenScope, ApiTokenScope.entite_id == e.id)))
    del ids_ent

    return {"annulable": lot.statut == "actif" and not bloquants, "statut": lot.statut,
            "a_supprimer": {k: v for k, v in a_supprimer.items() if v}, "deja_absents": absents, "bloquants": bloquants}


def salaries_du_lot(session: Session, lot: ImportLot) -> list[int]:
    """Salaries crees par l'import et salaries de ses affectations."""
    affectations = [int(i) for i in _ids(lot, "affectation")]
    porteurs = session.exec(select(Assignment.user_id).where(Assignment.id.in_(affectations))).all() if affectations else []
    return sorted({int(i) for i in _ids(lot, "salarie")} | set(porteurs))


def verrouiller(session: Session, lot: ImportLot) -> None:
    """Ordre unique des verrous (app/ordre_verrous.py) : salaries (ceux crees par l'import et ceux de ses affectations) puis comptes
    des crees, avant les actifs (crees ou remis par l'import). Ce qui a ete lu avant est oublie : la suite relit la base."""
    ordre_verrous.verrouiller_salaries(session, User.id.in_(salaries_du_lot(session, lot)))
    ordre_verrous.verrouiller_salaries_et_comptes(session, [int(i) for i in _ids(lot, "salarie")])
    actifs = [int(i) for i in _ids(lot, "actif")] + [int(actif) for _, actif in _ids(lot, "affectation_actif")]
    correctifs_appareils.verrouiller_materiels(session, actifs)
    session.expire_all()


def verrouiller_tickets(session: Session, lot: ImportLot) -> list[int]:
    """Tickets des materiels et des salaries crees par l'import, avant les lignes de revue de ces salaries. Rend ces salaries,
    les seuls que l'annulation supprime (pas les porteurs d'affectations)."""
    salaries_ids = [int(i) for i in _ids(lot, "salarie")]
    correctifs_appareils.verrouiller_tickets(session, [int(i) for i in _ids(lot, "actif")], salaries_ids)
    return salaries_ids


def annuler(session: Session, lot: ImportLot, account: str, *, commit: bool = True, acteur: str | None = None,
            confirme_par: str | None = None) -> dict:
    """Supprime ce que le lot a cree (l'appelant a verifie `analyser`). Valide en une seule transaction. commit=False (clic
    d'une confirmation /v1) : rien n'est valide ici et le rangement des PDF en quarantaine revient a l'appelant, apres son
    commit (tickets_purges). acteur : jeton /v1, confirme_par : la personne qui a clique."""
    statuts = (lot.elements or {}).get("statuts_actifs", {})
    verrouiller(session, lot)
    actifs_ids = [int(i) for i in _ids(lot, "actif")]
    salaries_ids = verrouiller_tickets(session, lot)
    for aid, prev in statuts.items():  # les actifs remis par un import d'affectations reprennent leur statut d'avant
        asset = session.get(Asset, int(aid))
        if asset is not None and asset.statut == AssetStatus.affecte:
            asset.statut = AssetStatus(prev)
            session.add(asset)
    correctifs_appareils.verrouiller_avant_suppression(session, actifs_ids)
    preparations_service.retirer_actifs_non_actifs(session, actifs_ids)
    for uid in salaries_ids:
        preparations_service.supprimer_preparations_salarie(session, uid)
    acces = acces_service.verrouiller_lignes(session, _ids(lot, "acces"))   # etat trace : celui juste avant la suppression
    acces_supprimes = [(a.user_id, a.application_id, (a.acces, a.note), None) for a in acces.values()]
    supprimes = 0
    nb_tkt = 0
    revue_acces.effacer_lignes_salaries(session, salaries_ids)
    from . import edr_socle
    edr_socle.effacer_dernier_utilisateur_salaries(session, salaries_ids)
    for key, model in TRACKED.items():  # ordre : dependants d'abord
        for ref in _ids(lot, key):
            obj = acces.get(ref) if key == "acces" else session.get(model, tuple(ref) if key == "affectation_actif" else ref)
            if obj is not None:
                if key == "salarie":
                    from . import tickets as tickets_svc
                    from .auth import supprimer_compte_salarie
                    nb_tkt += tickets_svc.purger_tickets_salarie(session, obj.id)
                    supprimer_compte_salarie(session, obj.id)
                if key in ("actif", "salarie"):
                    integration.retirer_liens(session, "asset" if key == "actif" else "user", obj.id)
                session.delete(obj)
                supprimes += 1
        session.flush()
    lot.statut = "annule"
    lot.annule_le = datetime.utcnow()
    lot.annule_par = account
    session.add(lot)
    acces_service.tracer_en_masse(session, acteur or account, "acces_applicatif_retrait", SUPPRIME, acces_supprimes,
                                  target=f"imports/lot/{lot.id}", confirme_par=confirme_par)
    if not commit:
        session.flush()
        return {"supprimes": supprimes, "tickets_purges": nb_tkt}
    session.commit()
    if nb_tkt:
        from . import purge as purge_svc
        purge_svc.deplacer_en_attente(session, account)
    return {"supprimes": supprimes}
