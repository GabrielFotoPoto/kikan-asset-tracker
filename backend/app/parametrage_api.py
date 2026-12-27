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

"""Adaptateur /v1 du parametrage et des catalogues (lot 1a, partie 1).

Partage par la route /v1 (routers/api_v1.py) et par le clic de confirmation (confirmations.py). Chaque resultat
provient de app/resultats.py (verifie statiquement par backend/tests/test_resultats.py) et porte une empreinte
"etat" de la situation relue sous verrou.
"""
from decimal import Decimal

from sqlmodel import Session

from . import parametrage_service as svc
from .confirmation_regles import empreinte_etat
from .resultats import CREE, INCHANGE, MODIFIE, SUPPRIME
from .scope import Scope


def _globale(scope: Scope) -> bool:
    return bool(scope.globale)


def creer_liste(session: Session, scope: Scope, kind: str, item: dict, *, profil: str) -> dict:
    res = svc.creer_liste(session, kind, item["nom"], item.get("actif", True), profil=profil, portee_globale=_globale(scope))
    return {"resultat": CREE, "id": res.item_id, "nom": res.nom, "actif": res.actif, "utilise": res.utilise,
            "etat": empreinte_etat(res.situation)}


def modifier_liste(session: Session, scope: Scope, kind: str, item_id: int, item: dict, *, profil: str) -> dict:
    res = svc.modifier_liste(session, kind, item_id, item["nom"], item.get("actif", True), profil=profil,
                             portee_globale=_globale(scope))
    return {"resultat": MODIFIE, "id": res.item_id, "nom": res.nom, "actif": res.actif, "utilise": res.utilise,
            "mis_a_jour": res.mis_a_jour, "nom_precedent": res.situation["nom"], "actif_precedent": res.situation["actif"],
            "etat": empreinte_etat(res.situation)}


def supprimer_liste(session: Session, scope: Scope, kind: str, item_id: int, *, profil: str) -> dict:
    res = svc.supprimer_liste(session, kind, item_id, profil=profil, portee_globale=_globale(scope))
    return {"resultat": SUPPRIME, "id": res["id"], "nom": res["nom"], "couts_supprimes": res["couts_supprimes"],
            "etat": empreinte_etat(res["situation"])}


def definir_gammes(session: Session, scope: Scope, item_id: int, gammes: list[str], *, profil: str) -> dict:
    res = svc.definir_gammes(session, item_id, gammes, profil=profil, portee_globale=_globale(scope))
    return {"resultat": MODIFIE, "id": res["id"], "nom": res["nom"], "gammes": res["gammes"],
            "gammes_precedentes": res["gammes_precedentes"], "etat": empreinte_etat(res["situation"])}


def enregistrer_cout(session: Session, scope: Scope, item: dict, *, profil: str, acteur: str) -> dict:
    montant = item["montant"] if isinstance(item["montant"], Decimal) else Decimal(str(item["montant"]))
    res = svc.enregistrer_cout(session, item["type"], item.get("marque"), item.get("modele"), montant,
                               profil=profil, acteur=acteur, portee_globale=_globale(scope))
    return {"resultat": CREE if res["cree"] else MODIFIE, "id": res["id"], "type": res["type"], "marque": res["marque"],
            "modele": res["modele"], "montant": res["montant"], "utilise": res["utilise"],
            "etat": empreinte_etat(res["situation"])}


def supprimer_cout(session: Session, scope: Scope, cout_id: int, *, profil: str) -> dict:
    res = svc.supprimer_cout(session, cout_id, profil=profil, portee_globale=_globale(scope))
    return {"resultat": SUPPRIME, "id": res["id"], "type": res["type"], "marque": res["marque"],
            "modele": res["modele"], "montant": res["montant"], "etat": empreinte_etat(res["situation"])}


def fusionner_catalogue(session: Session, scope: Scope, catalogue: str, item: dict, *, profil: str) -> dict:
    res = svc.fusionner_catalogue(session, catalogue, item["sources"], item["cible"], item.get("marque"),
                                  profil=profil, portee_globale=_globale(scope))
    return {"resultat": MODIFIE if res["materiels"] > 0 else INCHANGE, "id": 0, "catalogue": res["catalogue"],
            "marque": res["marque"], "sources": res["sources"], "cible": res["cible"], "materiels": res["materiels"],
            "etat": empreinte_etat(res["situation"])}


def creer_application(session: Session, scope: Scope, item: dict, *, profil: str) -> dict:
    res = svc.creer_application(session, item["nom"], item.get("description"), item.get("entite_code"),
                                item.get("actif", True), profil=profil, portee_globale=_globale(scope))
    return {"resultat": CREE, "id": res["id"], "nom": res["nom"], "description": res["description"],
            "entite_id": res["entite_id"], "entite_code": res["entite_code"], "actif": res["actif"],
            "etat": empreinte_etat(res["situation"])}


def modifier_application(session: Session, scope: Scope, application_id: int, item: dict, *, profil: str) -> dict:
    kwargs = {}
    for champ in ("description", "entite_code", "actif"):
        if champ in item:
            kwargs[champ] = item[champ]
    res = svc.modifier_application(session, application_id, item["nom"], **kwargs, profil=profil,
                                   portee_globale=_globale(scope))
    return {"resultat": MODIFIE, "id": res["id"], "nom": res["nom"], "description": res["description"],
            "entite_id": res["entite_id"], "entite_code": res["entite_code"], "actif": res["actif"],
            "nom_precedent": res["nom_precedent"], "description_precedente": res["description_precedente"],
            "entite_code_precedent": res["entite_code_precedent"], "actif_precedent": res["actif_precedent"],
            "etat": empreinte_etat(res["situation"])}


def supprimer_application(session: Session, scope: Scope, application_id: int, *, profil: str) -> dict:
    res = svc.supprimer_application(session, application_id, profil=profil, portee_globale=_globale(scope))
    return {"resultat": SUPPRIME, "id": res["id"], "nom": res["nom"], "entite_id": res["entite_id"],
            "entite_code": res["entite_code"], "etat": empreinte_etat(res["situation"])}


def creer_nature_ticket(session: Session, scope: Scope, item: dict, *, profil: str) -> dict:
    res = svc.creer_nature_ticket(session, item["code"], item["libelle"], item.get("signale_securite", False),
                                  item.get("actif", True), item.get("ordre", 100),
                                  suivi_correctif=item.get("suivi_correctif", False),
                                  profil=profil, portee_globale=_globale(scope))
    return {"resultat": CREE, "id": res["id"], "code": res["code"], "libelle": res["libelle"],
            "signale_securite": res["signale_securite"], "suivi_correctif": res["suivi_correctif"],
            "actif": res["actif"], "ordre": res["ordre"], "etat": empreinte_etat(res["situation"])}


def modifier_nature_ticket(session: Session, scope: Scope, nature_id: int, item: dict, *, profil: str) -> dict:
    res = svc.modifier_nature_ticket(session, nature_id, item.get("libelle"), item.get("signale_securite"),
                                     item.get("actif"), item.get("ordre"),
                                     suivi_correctif=item.get("suivi_correctif"),
                                     profil=profil, portee_globale=_globale(scope))
    return {"resultat": MODIFIE, "id": res["id"], "code": res["code"], "libelle": res["libelle"],
            "signale_securite": res["signale_securite"], "suivi_correctif": res["suivi_correctif"],
            "suivi_correctif_precedent": res["suivi_correctif_precedent"],
            "actif": res["actif"], "ordre": res["ordre"],
            "libelle_precedent": res["libelle_precedent"], "etat": empreinte_etat(res["situation"])}


def modifier_parametres_tickets(session: Session, scope: Scope, item: dict, *, profil: str) -> dict:
    res = svc.modifier_parametres_tickets(
        session, item.get("cloture_auto_jours"), item.get("delais_cibles_heures"),
        item.get("pj_taille_max_mio"), item.get("pj_plafond_global_mio"),
        pj_max_par_ticket=item.get("pj_max_par_ticket"),
        correctif_delai_court_jours=item.get("correctif_delai_court_jours"),
        correctif_delai_long_jours=item.get("correctif_delai_long_jours"),
        correctif_alerte_avant_jours=item.get("correctif_alerte_avant_jours"),
        correctif_import_certfr=item.get("correctif_import_certfr"),
        correctif_certfr_hote=item.get("correctif_certfr_hote"),
        correctif_veille_certfr=item.get("correctif_veille_certfr"),
        correctif_veille_mots=item.get("correctif_veille_mots"),
        correctif_veille_intervalle_heures=item.get("correctif_veille_intervalle_heures"),
        correctif_veille_alerte_heures=item.get("correctif_veille_alerte_heures"),
        correctif_veille_conservation_jours=item.get("correctif_veille_conservation_jours"),
        profil=profil, portee_globale=_globale(scope),
    )
    return {"resultat": MODIFIE, "id": 0, "cloture_auto_jours": res["cloture_auto_jours"],
            "delais_cibles_heures": res["delais_cibles_heures"], "pj_taille_max_mio": res["pj_taille_max_mio"],
            "pj_plafond_global_mio": res["pj_plafond_global_mio"],
            "pj_max_par_ticket": res["pj_max_par_ticket"],
            "correctif_delai_court_jours": res["correctif_delai_court_jours"],
            "correctif_delai_long_jours": res["correctif_delai_long_jours"],
            "correctif_alerte_avant_jours": res["correctif_alerte_avant_jours"],
            "correctif_import_certfr": res["correctif_import_certfr"],
            "correctif_certfr_hote": res["correctif_certfr_hote"],
            "correctif_veille_certfr": res["correctif_veille_certfr"],
            "correctif_veille_mots": res["correctif_veille_mots"],
            **{cle: res[cle] for cle in svc.tickets_svc.CLES_DUREES_VEILLE},
            "diffs": res.get("diffs", ""),
            "etat": empreinte_etat(res["situation"])}


def modifier_parametres_previsions(session: Session, scope: Scope, item: dict, *, profil: str) -> dict:
    res = svc.enregistrer_durees_previsions(
        session, item["previsions_max_mois"], item["fenetre_defaut_mois"],
        profil=profil, portee_globale=_globale(scope),
    )
    return {"resultat": MODIFIE, "id": 0, "previsions_max_mois": res["previsions_max_mois"],
            "fenetre_defaut_mois": res["fenetre_defaut_mois"], "diffs": " ; ".join(res["diffs"]),
            "etat": empreinte_etat(res["situation"])}


def modifier_parametres_renouvellements(session: Session, scope: Scope, item: dict, *, profil: str) -> dict:
    res = svc.enregistrer_durees_renouvellements(
        session, item["echeance_max_mois"], item["horizon_defaut_mois"], item["horizon_max_mois"],
        profil=profil, portee_globale=_globale(scope),
    )
    return {"resultat": MODIFIE, "id": 0, "echeance_max_mois": res["echeance_max_mois"],
            "horizon_defaut_mois": res["horizon_defaut_mois"], "horizon_max_mois": res["horizon_max_mois"],
            "diffs": " ; ".join(res["diffs"]), "etat": empreinte_etat(res["situation"])}


def modifier_parametres_accueil(session: Session, scope: Scope, item: dict, *, profil: str) -> dict:
    res = svc.enregistrer_jours_sortis_recents(
        session, item.get("jours_sortis_recents"), profil=profil, portee_globale=_globale(scope),
    )
    return {"resultat": MODIFIE, "id": 0, "jours_sortis_recents": res["jours_sortis_recents"],
            "diffs": res.get("diffs") or "", "etat": empreinte_etat(res["situation"])}
