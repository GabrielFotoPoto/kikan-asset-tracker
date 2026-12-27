# Kikan - suivi des actifs et remise de materiel signee
# Copyright (C) 2026 Gabriel Chollet
# Developpe avec l'assistance d'une IA (Gemini, Google DeepMind).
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

"""Services transactionnels du parametrage et des catalogues (lot 1a), sans commit.

Partages par l'API /v1 (parametrage_api.py) et la validation 0c (confirmations.py). Chaque operation d'ecriture
verrouille la cible (with_for_update + populate_existing) et retourne une "situation" (champs affiches sur la carte
de confirmation + etat qui decide de l'ecriture) pour garantir l'absence de course (TOCTOU) au clic.
"""
from dataclasses import dataclass
from decimal import Decimal

from fastapi import HTTPException
from sqlalchemy import func, text, update
from sqlmodel import Session, select

from . import (
    accueil_service, appsettings, attachments as att_svc, certfr, certfr_veille_service, durees_reglages,
    ordre_verrous, tickets as tickets_svc,
)
from .arrivees import Refus, lever
from .catalogs import homonyme
from .models import (Application, Asset, AssetType, Besoin, BesoinCategorie, CoutRemplacement, Entite, Service,
                     TicketNature, User, UserApplication, utcnow)
from .parametrage_regles import (LISTE_INCONNUE, nettoyer_gammes, nettoyer_nom, refus_admin, valider_cout,
                                 valider_fusion)
from .rules import count

_INCHANGE = object()
_VERROU_PARAMETRES_TICKETS = tickets_svc.VERROU_PARAMETRES_TICKETS

_MODELES_LISTES = {
    "types": (AssetType, "actif(s)"),
    "services": (Service, "salarié(s)"),
    "categories-besoin": (BesoinCategorie, "besoin(s)"),
}


def _modele_liste(kind: str):
    entree = _MODELES_LISTES.get(kind)
    if entree is None:
        raise Refus(422, LISTE_INCONNUE)
    return entree


def usage_liste(session: Session, kind: str, nom: str) -> int:
    if kind == "types":
        return count(session, Asset, func.lower(Asset.type) == nom.lower())
    if kind == "categories-besoin":
        return count(session, Besoin, func.lower(Besoin.type) == nom.lower())
    return count(session, User, func.lower(User.service) == nom.lower())


def usages_liste(session: Session, kind: str) -> dict[str, int]:
    """Comptage groupe en une requete par liste (cle : nom.lower()), identique a usage_liste."""
    col = {"types": Asset.type, "categories-besoin": Besoin.type}.get(kind, User.service)
    rows = session.exec(select(func.lower(col), func.count()).where(col.is_not(None)).group_by(func.lower(col))).all()
    return {cle: n for cle, n in rows if cle}


def cout_sortie(session: Session, c: CoutRemplacement) -> dict:
    conditions = [func.lower(Asset.type) == c.type.lower()]
    if c.modele:
        conditions += [func.lower(Asset.marque) == (c.marque or "").lower(), func.lower(Asset.modele) == c.modele.lower()]
    return {"id": c.id, "type": c.type, "marque": c.marque, "modele": c.modele,
            "montant": float(Decimal(c.montant_centimes) / 100), "utilise": count(session, Asset, *conditions)}


def groupes_catalogue(session: Session, column, *conditions) -> list[dict]:
    stmt = select(column, func.count()).where(column.is_not(None), *conditions).group_by(column)
    rows = session.exec(stmt).all()
    return sorted(({"nom": nom, "count": n} for nom, n in rows if nom and nom.strip()), key=lambda r: r["nom"].lower())


# --- Listes souples (types, services, categories-besoin) ---

@dataclass(frozen=True)
class ListeResultat:
    item_id: int
    nom: str
    actif: bool
    utilise: int
    mis_a_jour: int
    situation: dict


def creer_liste(session: Session, kind: str, nom_brut: str, actif: bool, *, profil: str,
                portee_globale: bool = True) -> ListeResultat:
    lever(refus_admin(profil, portee_globale=portee_globale))
    model, _ = _modele_liste(kind)
    nom, err = nettoyer_nom(nom_brut)
    lever(err)
    existant = homonyme(session, model, nom)
    if existant:
        raise Refus(409, f"Déjà présent : {existant.nom}")
    obj = model(nom=nom, actif=actif)
    session.add(obj)
    session.flush()
    return ListeResultat(obj.id, obj.nom, obj.actif, 0, 0, {"kind": kind, "existant": None})


def modifier_liste(session: Session, kind: str, item_id: int, nom_brut: str, actif: bool, *, profil: str,
                   portee_globale: bool = True) -> ListeResultat:
    lever(refus_admin(profil, portee_globale=portee_globale))
    model, _ = _modele_liste(kind)
    nom, err = nettoyer_nom(nom_brut)
    lever(err)
    obj = session.exec(select(model).where(model.id == item_id).with_for_update()
                       .execution_options(populate_existing=True)).first()
    if obj is None:
        raise Refus(404, "Élément introuvable")
    other = homonyme(session, model, nom, obj)
    if other:
        raise Refus(409, f"Déjà présent : {other.nom}")
    old, actif_avant = obj.nom, obj.actif
    if kind == "services" and nom != old and (n := ordre_verrous.verrouiller_service(session, old)):
        raise Refus(409, f"Le nombre de salariés du service a changé ({n}) : confirmez de nouveau")
    obj.nom, obj.actif = nom, actif
    session.add(obj)
    renamed, couts_renamed = 0, 0
    if nom != old:
        if kind == "types":
            ordre_verrous.verrouiller_materiels_vises(session, func.lower(Asset.type) == old.lower())
            res = session.exec(update(Asset).where(func.lower(Asset.type) == old.lower()).values(type=nom))
            res_c = session.exec(update(CoutRemplacement).where(func.lower(CoutRemplacement.type) == old.lower()).values(type=nom))
            couts_renamed = res_c.rowcount or 0
        elif kind == "categories-besoin":
            res = session.exec(update(Besoin).where(func.lower(Besoin.type) == old.lower()).values(type=nom))
        else:
            res = session.exec(update(User).where(func.lower(User.service) == old.lower()).values(service=nom))
        renamed = res.rowcount or 0
    situation = {"kind": kind, "id": obj.id, "nom": old, "actif": actif_avant,
                 "mis_a_jour": renamed, "couts_mis_a_jour": couts_renamed}
    session.flush()
    return ListeResultat(obj.id, obj.nom, obj.actif, usage_liste(session, kind, obj.nom), renamed, situation)


def supprimer_liste(session: Session, kind: str, item_id: int, *, profil: str, portee_globale: bool = True) -> dict:
    lever(refus_admin(profil, portee_globale=portee_globale))
    model, label = _modele_liste(kind)
    obj = session.exec(select(model).where(model.id == item_id).with_for_update()
                       .execution_options(populate_existing=True)).first()
    if obj is None:
        raise Refus(404, "Élément introuvable")
    utilise = usage_liste(session, kind, obj.nom)
    if utilise > 0:
        raise Refus(409, f"Suppression impossible : {utilise} {label} utilisent encore cet élément. "
                         "Désactivez-le plutôt que de le supprimer.")
    nom = obj.nom
    couts_supprimes = 0
    if kind == "types":
        couts = session.exec(
            select(CoutRemplacement).where(func.lower(CoutRemplacement.type) == nom.lower())
            .order_by(CoutRemplacement.id).with_for_update().execution_options(populate_existing=True)
        ).all()
        couts_supprimes = len(couts)
        for cout in couts:
            session.delete(cout)
    situation = {"kind": kind, "id": obj.id, "nom": nom, "actif": obj.actif, "utilise": 0,
                 "couts_supprimes": couts_supprimes}
    session.delete(obj)
    session.flush()
    return {"id": item_id, "nom": nom, "couts_supprimes": couts_supprimes, "situation": situation}


def definir_gammes(session: Session, item_id: int, gammes: list[str], *, profil: str, portee_globale: bool = True) -> dict:
    lever(refus_admin(profil, portee_globale=portee_globale))
    propres, err = nettoyer_gammes(gammes)
    lever(err)
    cat = session.exec(select(BesoinCategorie).where(BesoinCategorie.id == item_id).with_for_update()
                       .execution_options(populate_existing=True)).first()
    if cat is None:
        raise Refus(404, "Catégorie introuvable")
    situation = {"id": cat.id, "nom": cat.nom, "gammes": list(cat.gammes or [])}
    cat.gammes = propres
    session.add(cat)
    session.flush()
    return {"id": cat.id, "nom": cat.nom, "gammes": propres, "gammes_precedentes": situation["gammes"], "situation": situation}


# --- Couts de remplacement ---

def enregistrer_cout(session: Session, type_brut: str, marque: str | None, modele: str | None, montant: Decimal, *,
                     profil: str, acteur: str, portee_globale: bool = True) -> dict:
    lever(refus_admin(profil, portee_globale=portee_globale))
    type_nom, err = nettoyer_nom(type_brut)
    lever(err)
    valide, err = valider_cout(marque, modele, montant)
    lever(err)
    marque_p, modele_p, centimes = valide
    type_ = session.exec(select(AssetType).where(func.lower(AssetType.nom) == type_nom.lower()).with_for_update()
                         .execution_options(populate_existing=True)).first()
    if type_ is None:
        raise Refus(422, "Type inconnu : ajoutez-le d'abord dans les types de matériel")
    cle = (func.lower(CoutRemplacement.type) == type_.nom.lower(),
           func.lower(func.coalesce(CoutRemplacement.marque, "")) == (marque_p or "").lower(),
           func.lower(func.coalesce(CoutRemplacement.modele, "")) == (modele_p or "").lower())
    cout = session.exec(select(CoutRemplacement).where(*cle).with_for_update()
                        .execution_options(populate_existing=True)).first()
    if cout is not None:
        situation = {"id": cout.id, "type": cout.type, "marque": cout.marque, "modele": cout.modele,
                     "montant_centimes": cout.montant_centimes}
        cout.montant_centimes, cout.maj_le, cout.maj_par = centimes, utcnow(), acteur
        cree = False
    else:
        situation = {"id": None, "type": type_.nom, "marque": marque_p, "modele": modele_p, "montant_centimes": None}
        cout = CoutRemplacement(type=type_.nom, marque=marque_p, modele=modele_p, montant_centimes=centimes, maj_par=acteur)
        cree = True
    session.add(cout)
    session.flush()
    vue = cout_sortie(session, cout)
    return {**vue, "cree": cree, "situation": situation}


def supprimer_cout(session: Session, cout_id: int, *, profil: str, portee_globale: bool = True) -> dict:
    lever(refus_admin(profil, portee_globale=portee_globale))
    cout = session.exec(select(CoutRemplacement).where(CoutRemplacement.id == cout_id).with_for_update()
                        .execution_options(populate_existing=True)).first()
    if cout is None:
        raise Refus(404, "Coût introuvable")
    situation = {"id": cout.id, "type": cout.type, "marque": cout.marque, "modele": cout.modele,
                 "montant_centimes": cout.montant_centimes}
    session.delete(cout)
    session.flush()
    return {"id": cout_id, "type": situation["type"], "marque": situation["marque"], "modele": situation["modele"],
            "montant": float(Decimal(situation["montant_centimes"]) / 100), "situation": situation}


# --- Fusion marques / modeles ---

def fusionner_catalogue(session: Session, catalogue: str, sources: list[str], cible: str, marque: str | None = None, *,
                        profil: str, portee_globale: bool = True) -> dict:
    lever(refus_admin(profil, portee_globale=portee_globale))
    valide, err = valider_fusion(catalogue, sources, cible, marque)
    lever(err)
    sources_p, cible_p, marque_p = valide
    col = Asset.marque if catalogue == "marques" else Asset.modele
    extra = (Asset.marque == marque_p,) if catalogue == "modeles" else ()
    where = (col.in_(sources_p), *extra)
    ids = list(session.exec(select(Asset.id).where(*where).order_by(Asset.id).with_for_update()).all())
    n = len(ids)
    situation = {"catalogue": catalogue, "marque": marque_p, "sources": sources_p, "cible": cible_p, "materiels": n}
    if n > 0:
        session.exec(update(Asset).where(Asset.id.in_(ids)).values({col.key: cible_p, "maj_le": utcnow()}))
        session.flush()
    return {"catalogue": catalogue, "marque": marque_p, "sources": sources_p, "cible": cible_p, "materiels": n,
            "situation": situation}


# --- Applications ---

def _resoudre_entite(session: Session, entite_code: str | None) -> Entite | None:
    if entite_code is None:
        return None
    entite = session.exec(select(Entite).where(Entite.code == entite_code)).first()
    if entite is None:
        raise Refus(422, "Entité inconnue")
    return entite


def _verifier_unicite_app(session: Session, nom: str, entite_id: int | None, own_id: int | None) -> None:
    same_scope = (Application.entite_id == entite_id) if entite_id is not None else Application.entite_id.is_(None)
    stmt = select(Application).where(func.lower(Application.nom) == nom.lower(), same_scope)
    if own_id is not None:
        stmt = stmt.where(Application.id != own_id)
    if session.exec(stmt).first():
        raise Refus(409, f"Application déjà présente : {nom}")


def creer_application(session: Session, nom_brut: str, description: str | None, entite_code: str | None, actif: bool, *,
                      profil: str, portee_globale: bool = True) -> dict:
    lever(refus_admin(profil, portee_globale=portee_globale))
    nom, err = nettoyer_nom(nom_brut, limite=200)
    lever(err)
    entite = _resoudre_entite(session, entite_code)
    entite_id = entite.id if entite else None
    _verifier_unicite_app(session, nom, entite_id, None)
    obj = Application(nom=nom, description=description, entite_id=entite_id, actif=actif)
    session.add(obj)
    session.flush()
    return {"id": obj.id, "nom": obj.nom, "description": obj.description, "entite_id": entite_id,
            "entite_code": entite.code if entite else None, "actif": obj.actif,
            "situation": {"existant": None, "nom": nom.lower(), "entite_id": entite_id}}


def modifier_application(session: Session, application_id: int, nom_brut: str, description=_INCHANGE,
                         entite_code=_INCHANGE, actif=_INCHANGE, *, profil: str, portee_globale: bool = True) -> dict:
    lever(refus_admin(profil, portee_globale=portee_globale))
    nom, err = nettoyer_nom(nom_brut, limite=200)
    lever(err)
    obj = session.exec(select(Application).where(Application.id == application_id).with_for_update()
                       .execution_options(populate_existing=True)).first()
    if obj is None:
        raise Refus(404, "Application introuvable")
    anc_entite = session.get(Entite, obj.entite_id) if obj.entite_id else None
    nouvelle_desc = obj.description if description is _INCHANGE else description
    if entite_code is _INCHANGE:
        entite = anc_entite
        entite_id = obj.entite_id
    else:
        entite = _resoudre_entite(session, entite_code)
        entite_id = entite.id if entite else None
    nouvel_actif = obj.actif if actif is _INCHANGE or actif is None else bool(actif)
    _verifier_unicite_app(session, nom, entite_id, obj.id)
    situation = {"id": obj.id, "nom": obj.nom, "description": obj.description, "entite_id": obj.entite_id, "actif": obj.actif}
    obj.nom, obj.description, obj.entite_id, obj.actif = nom, nouvelle_desc, entite_id, nouvel_actif
    session.add(obj)
    session.flush()
    return {"id": obj.id, "nom": obj.nom, "description": obj.description, "entite_id": entite_id,
            "entite_code": entite.code if entite else None, "actif": obj.actif,
            "nom_precedent": situation["nom"], "description_precedente": situation["description"],
            "entite_code_precedent": anc_entite.code if anc_entite else None,
            "actif_precedent": situation["actif"], "situation": situation}


def supprimer_application(session: Session, application_id: int, *, profil: str, portee_globale: bool = True) -> dict:
    lever(refus_admin(profil, portee_globale=portee_globale))
    obj = session.exec(select(Application).where(Application.id == application_id).with_for_update()
                       .execution_options(populate_existing=True)).first()
    if obj is None:
        raise Refus(404, "Application introuvable")
    acces = count(session, UserApplication, UserApplication.application_id == obj.id)
    if acces > 0:
        raise Refus(409, f"Suppression impossible : {acces} accès attribué(s) utilisent encore cette application. "
                         "Désactivez l'application (actif = non) plutôt que de la supprimer.")
    entite = session.get(Entite, obj.entite_id) if obj.entite_id else None
    situation = {"id": obj.id, "nom": obj.nom, "entite_id": obj.entite_id, "actif": obj.actif, "acces": 0}
    session.delete(obj)
    session.flush()
    return {"id": application_id, "nom": situation["nom"], "entite_id": situation["entite_id"],
            "entite_code": entite.code if entite else None, "situation": situation}


# --- Natures et parametres de tickets ---

def _valider_code_nature(code: str) -> str:
    try:
        return tickets_svc.valider_code_nature(code)
    except HTTPException as exc:
        raise Refus(422, "Code nature invalide (snake_case, 2 à 40 caractères)") from exc


def _nettoyer_libelle_nature(libelle: str) -> str:
    try:
        return tickets_svc.nettoyer_texte(libelle, 100, requis=True, champ="libelle")
    except HTTPException as exc:
        if exc.detail == "libelle obligatoire":
            raise Refus(422, "libelle obligatoire") from exc
        raise Refus(422, "libelle trop long (max 100 caractères)") from exc


def creer_nature_ticket(session: Session, code: str, libelle: str, signale_securite: bool, actif: bool, ordre: int, *,
                        suivi_correctif: bool = False, profil: str, portee_globale: bool = True) -> dict:
    lever(refus_admin(profil, portee_globale=portee_globale))
    if signale_securite and suivi_correctif:
        raise Refus(422, "Une nature ne peut pas cumuler signalement de sécurité et suivi de correctif")
    code_p = _valider_code_nature(code)
    lib_p = _nettoyer_libelle_nature(libelle)
    if session.exec(select(TicketNature).where(TicketNature.code == code_p)).first():
        raise Refus(409, "Une nature avec ce code existe déjà")
    n = TicketNature(
        code=code_p, libelle=lib_p, signale_securite=bool(signale_securite),
        suivi_correctif=bool(suivi_correctif), actif=bool(actif), ordre=int(ordre),
    )
    session.add(n)
    session.flush()
    return {"id": n.id, "code": n.code, "libelle": n.libelle, "signale_securite": n.signale_securite,
            "suivi_correctif": n.suivi_correctif, "actif": n.actif, "ordre": n.ordre,
            "situation": {"existant": None, "code": n.code}}


def modifier_nature_ticket(session: Session, nature_id: int, libelle: str | None, signale_securite: bool | None,
                           actif: bool | None, ordre: int | None, *,
                           suivi_correctif: bool | None = None, profil: str, portee_globale: bool = True) -> dict:
    lever(refus_admin(profil, portee_globale=portee_globale))
    n = session.exec(select(TicketNature).where(TicketNature.id == nature_id).with_for_update()
                     .execution_options(populate_existing=True)).first()
    if n is None:
        raise Refus(404, "Nature introuvable")
    nouv_sec = n.signale_securite if signale_securite is None else bool(signale_securite)
    nouv_cor = n.suivi_correctif if suivi_correctif is None else bool(suivi_correctif)
    if nouv_sec and nouv_cor:
        raise Refus(422, "Une nature ne peut pas cumuler signalement de sécurité et suivi de correctif")
    situation = {"id": n.id, "code": n.code, "libelle": n.libelle, "signale_securite": n.signale_securite,
                 "suivi_correctif": n.suivi_correctif, "actif": n.actif, "ordre": n.ordre}
    if libelle is not None:
        n.libelle = _nettoyer_libelle_nature(libelle)
    if signale_securite is not None:
        n.signale_securite = bool(signale_securite)
    if suivi_correctif is not None:
        n.suivi_correctif = bool(suivi_correctif)
    if actif is not None:
        n.actif = bool(actif)
    if ordre is not None:
        n.ordre = int(ordre)
    session.add(n)
    session.flush()
    return {"id": n.id, "code": n.code, "libelle": n.libelle, "signale_securite": n.signale_securite,
            "suivi_correctif": n.suivi_correctif, "suivi_correctif_precedent": situation["suivi_correctif"],
            "actif": n.actif, "ordre": n.ordre,
            "libelle_precedent": situation["libelle"], "situation": situation}


def modifier_parametres_tickets(session: Session, cloture_auto_jours: int | None, delais_cibles_heures: dict[str, int] | None,
                                pj_taille_max_mio: int | None, pj_plafond_global_mio: int | None, *,
                                pj_max_par_ticket: int | None = None,
                                correctif_delai_court_jours: int | None = None,
                                correctif_delai_long_jours: int | None = None,
                                correctif_alerte_avant_jours: int | None = None,
                                correctif_import_certfr: bool | None = None,
                                correctif_certfr_hote: str | None = None,
                                correctif_veille_certfr: bool | None = None,
                                correctif_veille_mots: list[str] | None = None,
                                correctif_veille_intervalle_heures: int | None = None,
                                correctif_veille_alerte_heures: int | None = None,
                                correctif_veille_conservation_jours: int | None = None,
                                profil: str, portee_globale: bool = True) -> dict:
    lever(refus_admin(profil, portee_globale=portee_globale))
    if cloture_auto_jours is not None and not (0 <= cloture_auto_jours <= tickets_svc.CLOTURE_AUTO_MAX):
        raise Refus(422, f"Délai de clôture auto hors bornes (0 à {tickets_svc.CLOTURE_AUTO_MAX} jours)")
    hote = None
    if correctif_certfr_hote is not None:
        try:
            hote = certfr.valider_hote_certfr(correctif_certfr_hote)
        except certfr.HoteCertFrInvalideError as exc:
            raise Refus(422, tickets_svc.HOTE_CERTFR_REFUSE) from exc
    try:
        mots = tickets_svc.mots_veille_a_ecrire(correctif_veille_mots)
    except ValueError as exc:
        raise Refus(422, tickets_svc.MOTS_VEILLE_REFUSES) from exc
    valides: dict[str, int] = {}
    if delais_cibles_heures is not None:
        for crit in tickets_svc.CRITICITES:
            if crit in delais_cibles_heures:
                h = int(delais_cibles_heures[crit])
                if not (1 <= h <= 720):
                    raise Refus(422, f"Délai cible '{crit}' hors bornes (1 à 720 h)")
                valides[crit] = h
    if pj_taille_max_mio is not None and not (att_svc.TAILLE_MAX_MIN_MIO <= pj_taille_max_mio <= att_svc.TAILLE_MAX_MAX_MIO):
        raise Refus(422, f"Taille max PJ hors bornes ({att_svc.TAILLE_MAX_MIN_MIO} à {att_svc.TAILLE_MAX_MAX_MIO} Mio)")
    if pj_plafond_global_mio is not None and not (
            att_svc.PLAFOND_GLOBAL_MIN_MIO <= pj_plafond_global_mio <= att_svc.PLAFOND_GLOBAL_MAX_MIO):
        raise Refus(422, f"Plafond global PJ hors bornes ({att_svc.PLAFOND_GLOBAL_MIN_MIO} à {att_svc.PLAFOND_GLOBAL_MAX_MIO} Mio)")
    if pj_max_par_ticket is not None and (
            isinstance(pj_max_par_ticket, bool) or not isinstance(pj_max_par_ticket, int)
            or not (att_svc.MAX_FICHIERS_MIN <= pj_max_par_ticket <= att_svc.MAX_FICHIERS_MAX)):
        raise Refus(422, f"Nombre max de pièces jointes par ticket hors bornes ({att_svc.MAX_FICHIERS_MIN} à {att_svc.MAX_FICHIERS_MAX})")
    cles = sorted([
        tickets_svc.CLOTURE_AUTO_KEY,
        *(f"tickets_delai_{c}_h" for c in tickets_svc.CRITICITES),
        att_svc.TAILLE_MAX_KEY,
        att_svc.PLAFOND_GLOBAL_KEY,
        att_svc.MAX_FICHIERS_KEY,
        tickets_svc.CORRECTIF_DELAI_COURT_KEY,
        tickets_svc.CORRECTIF_DELAI_LONG_KEY,
        tickets_svc.CORRECTIF_ALERTE_AVANT_KEY,
        tickets_svc.CORRECTIF_IMPORT_KEY,
        tickets_svc.CORRECTIF_HOTE_KEY,
        tickets_svc.CORRECTIF_VEILLE_KEY,
        tickets_svc.CORRECTIF_VEILLE_MOTS_KEY,
        *tickets_svc.CLES_DUREES_VEILLE,
        certfr_veille_service.CLE_ETAT,
    ])
    if session.get_bind().dialect.name == "postgresql":
        session.execute(text("SELECT pg_advisory_xact_lock(:cle)"), {"cle": _VERROU_PARAMETRES_TICKETS})
    appsettings.verrouiller(session, cles)
    maj_correctifs = any(
        v is not None for v in (correctif_delai_court_jours, correctif_delai_long_jours, correctif_alerte_avant_jours)
    )
    if maj_correctifs:
        for nom, val in (
            ("correctif_delai_court_jours", correctif_delai_court_jours),
            ("correctif_delai_long_jours", correctif_delai_long_jours),
            ("correctif_alerte_avant_jours", correctif_alerte_avant_jours),
        ):
            if val is not None and (isinstance(val, bool) or not isinstance(val, int)):
                raise Refus(422, f"{nom} doit être un entier")
        eff_court = (
            correctif_delai_court_jours
            if correctif_delai_court_jours is not None
            else tickets_svc.correctif_delai_court_jours(session)
        )
        eff_long = (
            correctif_delai_long_jours
            if correctif_delai_long_jours is not None
            else tickets_svc.correctif_delai_long_jours(session)
        )
        eff_alerte = (
            correctif_alerte_avant_jours
            if correctif_alerte_avant_jours is not None
            else tickets_svc.correctif_alerte_avant_jours(session)
        )
        if not (tickets_svc.CORRECTIF_DELAI_COURT_MIN <= eff_court <= tickets_svc.CORRECTIF_DELAI_COURT_MAX):
            raise Refus(
                422,
                f"Délai court de correctif hors bornes ({tickets_svc.CORRECTIF_DELAI_COURT_MIN} à {tickets_svc.CORRECTIF_DELAI_COURT_MAX} jours)",
            )
        if not (eff_court <= eff_long <= tickets_svc.CORRECTIF_DELAI_LONG_MAX):
            raise Refus(
                422,
                f"Délai long de correctif hors bornes (du délai court {eff_court} à {tickets_svc.CORRECTIF_DELAI_LONG_MAX} jours)",
            )
        if not (0 <= eff_alerte < eff_court):
            raise Refus(
                422,
                f"Marge d'alerte hors bornes (0 à {eff_court - 1} jours, strictement inférieure au délai court)",
            )
    try:
        durees = tickets_svc.durees_veille_a_ecrire(session, correctif_veille_intervalle_heures,
                                                    correctif_veille_alerte_heures, correctif_veille_conservation_jours)
    except ValueError as exc:
        raise Refus(422, tickets_svc.DUREES_VEILLE_REFUSEES) from exc
    # Cette voie est celle de /v1 (demande et clic de validation) : elle n'efface jamais, comme PUT /v1/rgpd/retention.
    demandee = durees.get(tickets_svc.VEILLE_CONSERVATION_KEY)
    if demandee is not None and demandee < tickets_svc.veille_conservation_jours(session):
        raise Refus(422, tickets_svc.BAISSE_VEILLE_A_L_ECRAN)
    avant = tickets_svc.charger_parametres(session)
    import_apres = avant["correctif_import_certfr"] if correctif_import_certfr is None else correctif_import_certfr
    if correctif_veille_certfr and not import_apres:
        raise Refus(422, tickets_svc.IMPORT_DESACTIVE)
    certfr_veille_service.regler_veille(session, correctif_veille_certfr, import_apres=import_apres)
    if cloture_auto_jours is not None:
        appsettings.put(session, tickets_svc.CLOTURE_AUTO_KEY, str(cloture_auto_jours))
    for crit, h in valides.items():
        appsettings.put(session, f"tickets_delai_{crit}_h", str(h))
    if pj_taille_max_mio is not None:
        appsettings.put(session, att_svc.TAILLE_MAX_KEY, str(pj_taille_max_mio))
    if pj_plafond_global_mio is not None:
        appsettings.put(session, att_svc.PLAFOND_GLOBAL_KEY, str(pj_plafond_global_mio))
    if pj_max_par_ticket is not None:
        appsettings.put(session, att_svc.MAX_FICHIERS_KEY, str(pj_max_par_ticket))
    if maj_correctifs:
        if correctif_delai_court_jours is not None:
            appsettings.put(session, tickets_svc.CORRECTIF_DELAI_COURT_KEY, str(eff_court))
        if correctif_delai_long_jours is not None:
            appsettings.put(session, tickets_svc.CORRECTIF_DELAI_LONG_KEY, str(eff_long))
        if correctif_alerte_avant_jours is not None:
            appsettings.put(session, tickets_svc.CORRECTIF_ALERTE_AVANT_KEY, str(eff_alerte))
    if correctif_import_certfr is not None:
        appsettings.put(session, tickets_svc.CORRECTIF_IMPORT_KEY, "1" if correctif_import_certfr else "0")
    if hote is not None:
        appsettings.put(session, tickets_svc.CORRECTIF_HOTE_KEY, hote)
    if mots is not None:
        appsettings.put(session, tickets_svc.CORRECTIF_VEILLE_MOTS_KEY, mots)
    for cle, valeur in durees.items():
        appsettings.put(session, cle, str(valeur))
    session.flush()
    apres = tickets_svc.charger_parametres(session)
    diffs = [
        f"{cle}={avant.get(cle)}->{apres.get(cle)}"
        for cle in (
            "cloture_auto_jours", "pj_taille_max_mio", "pj_plafond_global_mio", "pj_max_par_ticket",
            "correctif_delai_court_jours", "correctif_delai_long_jours", "correctif_alerte_avant_jours",
            "correctif_import_certfr", "correctif_certfr_hote", "correctif_veille_certfr",
            *tickets_svc.CLES_DUREES_VEILLE,
        )
        if avant.get(cle) != apres.get(cle)
    ] + tickets_svc.trace_mots_veille(avant, apres)
    return {**apres, "diffs": " ".join(diffs), "situation": avant}


def enregistrer_durees_previsions(session: Session, previsions_max_mois: int, fenetre_defaut_mois: int, *,
                                  profil: str, portee_globale: bool = True) -> dict:
    lever(refus_admin(profil, portee_globale=portee_globale))
    appsettings.verrouiller(session, [durees_reglages.PREVISIONS_MAX_KEY, durees_reglages.FENETRE_DEFAUT_KEY])
    avant = durees_reglages.reglages_previsions(session)
    maximum, fenetre = durees_reglages.valider_previsions(previsions_max_mois, fenetre_defaut_mois)
    if maximum != avant["previsions_max_mois"]:
        appsettings.put(session, durees_reglages.PREVISIONS_MAX_KEY, str(maximum))
    if fenetre != avant["fenetre_defaut_mois"]:
        appsettings.put(session, durees_reglages.FENETRE_DEFAUT_KEY, str(fenetre))
    session.flush()
    apres = {"previsions_max_mois": maximum, "fenetre_defaut_mois": fenetre}
    diffs = [f"{cle}={avant[cle]}->{apres[cle]}" for cle in apres if avant[cle] != apres[cle]]
    return {**apres, "diffs": diffs, "situation": {"previsions_max_mois": avant["previsions_max_mois"],
                                                   "fenetre_defaut_mois": avant["fenetre_defaut_mois"]}}


def enregistrer_durees_renouvellements(session: Session, echeance_max_mois: int, horizon_defaut_mois: int,
                                       horizon_max_mois: int, *, profil: str, portee_globale: bool = True) -> dict:
    lever(refus_admin(profil, portee_globale=portee_globale))
    appsettings.verrouiller(session, [durees_reglages.ECHEANCE_MAX_KEY, durees_reglages.HORIZON_DEFAUT_KEY,
                                      durees_reglages.HORIZON_MAX_KEY])
    avant = durees_reglages.reglages_renouvellements(session)
    echeance, defaut, maximum = durees_reglages.valider_renouvellements(
        echeance_max_mois, horizon_defaut_mois, horizon_max_mois,
    )
    if echeance != avant["echeance_max_mois"]:
        appsettings.put(session, durees_reglages.ECHEANCE_MAX_KEY, str(echeance))
    if defaut != avant["horizon_defaut_mois"]:
        appsettings.put(session, durees_reglages.HORIZON_DEFAUT_KEY, str(defaut))
    if maximum != avant["horizon_max_mois"]:
        appsettings.put(session, durees_reglages.HORIZON_MAX_KEY, str(maximum))
    session.flush()
    apres = {"echeance_max_mois": echeance, "horizon_defaut_mois": defaut, "horizon_max_mois": maximum}
    diffs = [f"{cle}={avant[cle]}->{apres[cle]}" for cle in apres if avant[cle] != apres[cle]]
    return {**apres, "diffs": diffs, "situation": {cle: avant[cle] for cle in apres}}


def reglage_accueil(session: Session) -> dict:
    """Reglage du tableau de bord : duree des sortis recents et bornes affichees par la carte."""
    return {
        "jours_sortis_recents": accueil_service.lire_jours_sortis_recents(session),
        "min": accueil_service.JOURS_SORTIS_RECENTS_MIN,
        "max": accueil_service.JOURS_SORTIS_RECENTS_MAX,
        "defaut": accueil_service.JOURS_SORTIS_RECENTS,
    }


def enregistrer_jours_sortis_recents(session: Session, jours: int, *, profil: str,
                                      portee_globale: bool = True) -> dict:
    """Controle et enregistre la duree des sortis recents (sans commit ni trace) : ecran Parametrage."""
    refus = refus_admin(profil, portee_globale=portee_globale)
    if refus:
        raise HTTPException(*refus)
    if isinstance(jours, bool) or not isinstance(jours, int) or not (
            accueil_service.JOURS_SORTIS_RECENTS_MIN <= jours <= accueil_service.JOURS_SORTIS_RECENTS_MAX):
        raise HTTPException(
            422,
            f"Nombre de jours pour les sortis récents hors bornes "
            f"({accueil_service.JOURS_SORTIS_RECENTS_MIN} à {accueil_service.JOURS_SORTIS_RECENTS_MAX} jours)",
        )
    appsettings.verrouiller(session, (accueil_service.JOURS_SORTIS_RECENTS_KEY,))
    avant = accueil_service.lire_jours_sortis_recents(session)
    diffs = None
    if jours != avant:
        appsettings.put(session, accueil_service.JOURS_SORTIS_RECENTS_KEY, str(jours))
        session.flush()
        diffs = f"jours_sortis_recents : {avant} -> {jours}"
    return {"jours_sortis_recents": jours, "diffs": diffs,
            "situation": {"jours_sortis_recents": avant}}
