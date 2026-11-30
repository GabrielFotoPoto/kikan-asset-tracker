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

"""Parcours d'arrivee d'un salarie (lecture, tous roles authentifies) : fiche, besoins, preparation, remise, acces.

Une seule vue pour les RH (qui saisissent et corrigent les besoins depuis la page Besoins) et pour l'informatique : l'avancement est
calcule ici a partir des donnees existantes, sans rien ecrire. La portee par entite s'applique (hors portee : 404).
Sont renvoyes l'etat de chaque etape, les besoins (type, gamme, quantite, statut) et un journal sans nom de compte ni
numero de serie ; jamais le materiel precis choisi par l'informatique.
"""
from datetime import datetime

from fastapi import APIRouter, Depends
from sqlmodel import Session, select

from ..auth import get_current_account
from ..db import get_session
from ..lecture_minimisee import refuser_sans_detail
from ..models import Account, Application, Assignment, Besoin, Signature, User, UserApplication
from ..parcours import _etape, _iso
from ..scope import Scope, scope_dep, visible_user

router = APIRouter(prefix="/arrivee", tags=["arrivee"], dependencies=[Depends(get_current_account)])

FAIT, EN_COURS, A_FAIRE = "fait", "en_cours", "a_faire"


@router.get("/{user_id}")
def parcours(user_id: int, session: Session = Depends(get_session), scope: Scope = Depends(scope_dep),
             account: Account = Depends(get_current_account)):
    # Role lecture : 404 comme un salarie inexistant (aucun lien n'y mene ; le parcours porte le service et la date
    # d'arrivee). Le contrat /v1 (parcours_arrivee) n'est pas concerne.
    refuser_sans_detail(account.role, "Utilisateur introuvable")
    return parcours_arrivee(session, visible_user(session, scope, user_id))


def parcours_arrivee(session: Session, user: User) -> dict:
    """Avancement de l'arrivee d'un salarie deja controle dans la portee (interface et GET /v1/users/{id_externe}/arrivee)."""
    user_id = user.id
    besoins = session.exec(select(Besoin).where(Besoin.user_id == user_id).order_by(Besoin.id)).all()
    suivis = [b for b in besoins if b.statut != "annule"]
    remises = [a for a in session.exec(select(Assignment).where(Assignment.user_id == user_id)).all()
               if (a.type or "remise") == "remise"]
    signatures: dict[int, datetime] = {}
    if remises:
        for sig in session.exec(select(Signature).where(Signature.assignment_id.in_([a.id for a in remises]))):
            if (sig.audit_json or {}).get("type") != "restitution" and sig.horodatage:
                signatures[sig.assignment_id] = min(sig.horodatage, signatures.get(sig.assignment_id, sig.horodatage))
    apps = {a.id: a.nom for a in session.exec(select(Application)).all()}
    acces = [r for r in session.exec(select(UserApplication).where(UserApplication.user_id == user_id)).all() if r.acces]

    prets = sum(1 for b in suivis if b.statut == "satisfait")
    en_prep = sum(1 for b in suivis if b.statut == "en_preparation")
    signees = [a for a in remises if a.id in signatures]
    non_signees = [a for a in remises if a.id not in signatures]

    if not suivis:
        # Remise creee directement par l'informatique, sans besoin saisi : les deux premieres etapes sont sans objet.
        if remises:
            besoins_e = _etape("besoins", "Besoins saisis", "RH", FAIT, "Remise directe, sans besoin saisi")
            prep_e = _etape("preparation", "Préparation", "Informatique", FAIT, "Matériel remis")
        else:
            besoins_e = _etape("besoins", "Besoins saisis", "RH", A_FAIRE, "Aucun besoin saisi")
            prep_e = _etape("preparation", "Préparation", "Informatique", A_FAIRE, "En attente des besoins")
    else:
        besoins_e = _etape("besoins", "Besoins saisis", "RH", FAIT, f"{len(suivis)} besoin(s)")
        if prets == len(suivis):
            prep_e = _etape("preparation", "Préparation", "Informatique", FAIT, f"{prets} sur {len(suivis)} prêt(s)")
        elif prets or en_prep:
            prep_e = _etape("preparation", "Préparation", "Informatique", EN_COURS, f"{prets} sur {len(suivis)} prêt(s)")
        else:
            prep_e = _etape("preparation", "Préparation", "Informatique", A_FAIRE, f"{len(suivis)} en attente")
    if signees:
        remise_e = _etape("remise", "Remise signée", "Informatique", FAIT, f"{len(signees)} remise(s) signée(s)")
    elif non_signees:
        remise_e = _etape("remise", "Remise signée", "Informatique", EN_COURS, "Remise créée, à faire signer")
    else:
        remise_e = _etape("remise", "Remise signée", "Informatique", A_FAIRE, "Pas encore de remise")
    acces_e = _etape("acces", "Accès accordés", "RH ou Informatique", FAIT if acces else A_FAIRE,
                     f"{len(acces)} accès" if acces else "Aucun accès accordé")
    etapes = [_etape("fiche", "Fiche créée", "RH", FAIT, user.statut.value if hasattr(user.statut, "value") else str(user.statut)),
              besoins_e, prep_e, remise_e, acces_e]

    courante = next((e for e in etapes if e["etat"] != FAIT), None)
    prochaine = _prochaine_action(courante["cle"], user_id, non_signees[0].id if non_signees else None) if courante else None

    journal = []
    for b in besoins:
        journal.append({"quand": _iso(b.cree_le), "texte": f"Besoin saisi : {b.type}"})
        if b.statut != "demande" and b.maj_le and b.maj_le != b.cree_le:
            libelle = {"en_preparation": "en préparation", "satisfait": "satisfait", "annule": "annulé"}.get(b.statut, b.statut)
            journal.append({"quand": _iso(b.maj_le), "texte": f"Besoin {libelle} : {b.type}"})
    for a in remises:
        journal.append({"quand": _iso(a.date_remise), "texte": "Remise créée"})
        if a.id in signatures:
            journal.append({"quand": _iso(signatures[a.id]), "texte": "Remise signée et scellée"})
    for r in acces:
        journal.append({"quand": _iso(r.date_maj), "texte": f"Accès accordé : {apps.get(r.application_id, '?')}"})
    journal = sorted((j for j in journal if j["quand"]), key=lambda j: j["quand"], reverse=True)[:12]

    return {
        "salarie": {"id": user.id, "nom": user.nom, "prenom": user.prenom, "matricule": user.matricule, "service": user.service,
                    "entite_id": user.entite_id, "statut": user.statut, "date_arrivee": user.date_arrivee},
        "etapes": etapes,
        "etape_courante": courante["cle"] if courante else None,
        "prochaine_action": prochaine,
        "besoins": [{"id": b.id, "type": b.type, "gamme": b.gamme, "quantite": b.quantite, "statut": b.statut} for b in besoins],
        "journal": journal,
    }


def _prochaine_action(cle: str, user_id: int, remise_a_signer: int | None) -> dict:
    """Prochaine action de l'etape courante ; "vers" porte l'identifiant technique du salarie, jamais son nom."""
    if cle == "besoins":
        return {"etape": cle, "qui": "rh", "texte": "Saisir les besoins de matériel du salarié.", "vers": f"/besoins?user={user_id}"}
    if cle == "preparation":
        return {"etape": cle, "qui": "informatique", "texte": "Préparer le matériel demandé.", "vers": f"/besoins?user={user_id}"}
    if cle == "remise" and remise_a_signer is not None:
        return {"etape": cle, "qui": "informatique", "texte": "Faire signer la remise.", "vers": f"/signer/remise/{remise_a_signer}"}
    if cle == "remise":
        return {"etape": cle, "qui": "informatique", "texte": "Créer la remise du matériel.", "vers": f"/remises?user={user_id}"}
    return {"etape": cle, "qui": "rh_ou_informatique", "texte": "Accorder les accès applicatifs.", "vers": "/acces"}
