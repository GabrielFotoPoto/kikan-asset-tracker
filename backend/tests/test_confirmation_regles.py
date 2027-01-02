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

"""Tests unitaires des regles de la confirmation prouvee (app/confirmation_regles.py, lot 0c-1) : droits effectifs, portee
commune, empreinte, recapitulatif, verdict du clic et de l'execution. Sans base de donnees ; le parcours complet (simulation,
clic, rejeu, concurrence, autre compte, CSRF, audit) est dans tests/confirmation_check.py."""
from dataclasses import dataclass
from datetime import date, datetime, timedelta
import os
from pathlib import Path
import re
import secrets

import pytest

os.environ.setdefault("KIKAN_SECRET_KEY", secrets.token_urlsafe(48))

from app import confirmation_regles as r, confirmations

T0 = datetime(2026, 11, 29, 14, 0, 0)
EMP = "a" * 64
TOUS = ",".join(sorted(r.ROLE_DROITS["informatique"]))


@dataclass(frozen=True)
class Portee:   # meme forme que scope.Scope (globale, ids, ancestors), sans importer le module (secret exige)
    globale: bool
    ids: frozenset = frozenset()
    ancestors: frozenset = frozenset()


def clic(**kw):
    base = dict(statut="en_attente", expire_le=T0 + timedelta(minutes=5), maintenant=T0, jti_confirmation="j1", jti_session="j1",
                delegation_active=True, empreinte_stockee=EMP, empreinte_envoyee=EMP, empreinte_recalculee=EMP, droit_present=True)
    return r.verdict_clic(**{**base, **kw})


# --- Droits effectifs : jeton inter role, et le role doit etre autorise a deleguer ---

def test_rh_n_obtient_jamais_l_ecriture_du_materiel_ni_les_tickets():
    effectifs = r.droits_effectifs(TOUS, "rh", "rh")
    assert "assets_ecriture" not in effectifs
    assert not {d for d in effectifs if d.startswith("tickets")}
    assert {"users_lecture", "users_ecriture", "referentiels_lecture"} <= effectifs


def test_droits_effectifs_jamais_plus_que_le_jeton():
    assert r.droits_effectifs("users_lecture", "informatique", "informatique") == {"users_lecture"}


def test_role_non_autorise_a_deleguer_aucun_droit():
    assert r.droits_effectifs(TOUS, "informatique", "rh") == frozenset()
    assert r.droits_effectifs(TOUS, "rh", "informatique") == frozenset()


@pytest.mark.parametrize("role", ["demandeur", None, ""])
def test_roles_hors_liste_aucun_droit_meme_si_declares(role):
    assert r.droits_effectifs(TOUS, role, "rh,informatique,lecture,demandeur") == frozenset()


def test_droits_effectifs_acceptent_un_ensemble():
    assert r.droits_effectifs({"users_ecriture", "assets_ecriture"}, "rh", "rh") == {"users_ecriture"}


def test_roles_de_ignore_les_vides():
    assert r.roles_de(None) == frozenset()
    assert r.roles_de("rh,,informatique") == {"rh", "informatique"}


# --- Droits reserves a l'assistant (lot S1) : refus par defaut pour un jeton outil ---

_DROITS_ASSISTANT_ATTENDUS = frozenset({
    "applications_ecriture", "remises_ecriture", "chartes_ecriture",
    "tickets_securite_ecriture", "postes_validation", "postes_code_ecriture",
    "parametrage_ecriture", "parametrage_suppression", "parametrage_fusion",
    "exploitation_action", "emails_action", "import_action", "connecteurs_action",
    "revues_action", "rgpd_action", "entites_action", "jetons_action", "comptes_action",
    "salaries_suppression", "materiel_suppression", "materiel_reforme", "materiel_correction", "materiel_duplication",
    "pieces_jointes_tickets_suppression", "tickets_suivi_ecriture", "tickets_edition", "correctifs_appareils_ecriture", "correctifs_deploiement_ecriture", "correctifs_creation",
    "edr_propositions_lecture",
})

_DROITS_OUTIL_ECRITURE = frozenset({
    "assets_ecriture", "users_ecriture", "tickets_ecriture", "tickets_creation", "tickets_proposition", "tickets_interne",
    "postes_demande", "arrivees_ecriture", "users_correction",
    "besoins_ecriture", "besoins_statut", "depart_ecriture", "correctifs_ecriture",
})


def test_droits_reserves_assistant_complet_et_coherent():
    assert r.DROITS_RESERVES_ASSISTANT == _DROITS_ASSISTANT_ATTENDUS
    assert len(r.DROITS_RESERVES_ASSISTANT) == 30
    assert r.DROITS_RESERVES_ASSISTANT < r.ROLE_DROITS["informatique"]
    assert r.DROITS_RESERVES_ASSISTANT.isdisjoint(_DROITS_OUTIL_ECRITURE)
    assert {d for d in r.DROITS_RESERVES_ASSISTANT if d.endswith("_lecture")} == {"edr_propositions_lecture"}


@pytest.mark.parametrize("droit", sorted(_DROITS_ASSISTANT_ATTENDUS))
def test_droits_outil_effectifs_retire_chaque_droit_reserve_assistant(droit):
    assert r.droits_outil_effectifs(f"assets_lecture,{droit}") == frozenset({"assets_lecture"})
    assert r.droits_outil_effectifs({droit}) == frozenset()


def test_droits_outil_effectifs_conserve_lectures_et_ecritures_outil():
    lectures = {d for d in r.ROLE_DROITS["informatique"] if d.endswith("_lecture")} - r.DROITS_RESERVES_ASSISTANT
    permis = lectures | _DROITS_OUTIL_ECRITURE
    assert r.droits_outil_effectifs(TOUS) == permis
    assert r.droits_outil_effectifs("assets_lecture,,users_lecture") == frozenset({"assets_lecture", "users_lecture"})


# --- Droit reserve a un jeton outil (issue #483) : refus par defaut pour un jeton assistant ---

def test_droits_reserves_outil_sont_la_creation_et_la_proposition():
    assert r.DROITS_RESERVES_OUTIL == frozenset({"tickets_creation", "tickets_proposition", "edr_changements_lecture"})
    assert r.DROITS_RESERVES_OUTIL.isdisjoint(r.DROITS_RESERVES_ASSISTANT)


def test_tickets_creation_dans_role_droits_informatique_jamais_rh_ni_lecture():
    assert "tickets_creation" in r.ROLE_DROITS["informatique"]
    assert "tickets_creation" not in r.ROLE_DROITS["rh"]
    assert "tickets_creation" not in r.ROLE_DROITS["lecture"]


# --- Portee commune ---

def test_portee_commune_globale_et_limitee():
    limitee = Portee(False, frozenset({1, 2}), frozenset({9}))
    assert r.intersection_portee(Portee(True), limitee) is limitee
    assert r.intersection_portee(limitee, Portee(True)) is limitee


def test_portee_commune_intersection_des_entites():
    a = Portee(False, frozenset({1, 2, 3}), frozenset({9, 8}))
    b = Portee(False, frozenset({2, 3, 4}), frozenset({9}))
    commune = r.intersection_portee(a, b)
    assert commune.ids == {2, 3} and commune.ancestors == {9} and not commune.globale


def test_portee_commune_garde_la_parente_choisie_d_un_cote():
    # Jeton : entite 1 et sa fille 2 ; compte : la fille 2 seule (1 est sa parente). La parente 1 reste une parente commune
    # (sa charte s'applique a 2) ; l'ancienne intersection des seules parentes la perdait.
    jeton = Portee(False, frozenset({1, 2}), frozenset())
    compte = Portee(False, frozenset({2}), frozenset({1}))
    for a, b in ((jeton, compte), (compte, jeton)):
        commune = r.intersection_portee(a, b)
        assert commune.ids == {2} and commune.ancestors == {1}


def test_portee_commune_sans_parente_d_un_seul_cote():
    commune = r.intersection_portee(Portee(False, frozenset({1, 2}), frozenset({7})), Portee(False, frozenset({2}), frozenset({8})))
    assert commune.ids == {2} and commune.ancestors == frozenset()


def test_portee_commune_garde_le_type_de_portee():
    assert isinstance(r.intersection_portee(Portee(False, frozenset({1})), Portee(False, frozenset({1}))), Portee)


def test_portee_disjointe_vide():
    assert r.intersection_portee(Portee(False, frozenset({1})), Portee(False, frozenset({2}))).ids == frozenset()


def test_portee_disjointe_sans_parente_commune():
    # Aucune entite commune : aucune charte de parente ne s'applique (une parente seule ne donne acces a rien).
    commune = r.intersection_portee(Portee(False, frozenset({1}), frozenset({7})), Portee(False, frozenset({2}), frozenset({7})))
    assert commune.ids == frozenset() and commune.ancestors == frozenset()


# --- Parametre dry_run : refus par defaut ---

@pytest.mark.parametrize("valeur", ["1", "true", "TRUE", "on", "yes", " y ", "t"])
def test_dry_run_vrai(valeur):
    assert r.est_vrai(valeur)


@pytest.mark.parametrize("valeur", [None, "", "0", "false", "non", "2", "truee"])
def test_dry_run_faux_ou_inconnu(valeur):
    assert not r.est_vrai(valeur)


def test_seules_les_ecritures_unitaires_sont_confirmables():
    assert set(r.CONFIRMABLES) == {("PUT", "/v1/users/{id_externe}"), ("PUT", "/v1/assets/{id_externe}"),
                                   ("POST", "/v1/arrivees"), ("PATCH", "/v1/users/{id_externe}"),
                                   ("PATCH", "/v1/materiel/{asset_id}"),
                                   ("POST", "/v1/besoins"), ("PUT", "/v1/besoins/{besoin_id}"), ("POST", "/v1/besoins/{besoin_id}/statut"),
                                   ("POST", "/v1/users/{id_externe}/depart"), ("POST", "/v1/users/{id_externe}/depart/cloture"),
                                   ("POST", "/v1/remises"), ("POST", "/v1/remises/{remise_id}/non-restitution"),
                                   ("POST", "/v1/echanges/preparations"), ("POST", "/v1/restitutions/preparations"),
                                   ("POST", "/v1/users/{id_externe}/applications"),
                                   ("DELETE", "/v1/acces-applicatifs/{acces_id}"),
                                   ("POST", "/v1/assets/{id_externe}/report-echeance"),
                                   ("POST", "/v1/applications"), ("PUT", "/v1/applications/{application_id}"),
                                   ("DELETE", "/v1/applications/{application_id}"),
                                   ("POST", "/v1/tickets/natures"),
                                   ("PUT", "/v1/tickets/natures/{nature_id}"),
                                   ("PUT", "/v1/parametres/tickets"),
                                   ("PUT", "/v1/parametres/previsions"),
                                   ("PUT", "/v1/parametres/renouvellements"),
                                   ("PUT", "/v1/parametres/accueil"),
                                   ("POST", "/v1/parametres/types"), ("PUT", "/v1/parametres/types/{item_id}"),
                                   ("DELETE", "/v1/parametres/types/{item_id}"),
                                   ("POST", "/v1/parametres/services"), ("PUT", "/v1/parametres/services/{item_id}"),
                                   ("DELETE", "/v1/parametres/services/{item_id}"),
                                   ("POST", "/v1/parametres/categories-besoin"),
                                   ("PUT", "/v1/parametres/categories-besoin/{item_id}"),
                                   ("DELETE", "/v1/parametres/categories-besoin/{item_id}"),
                                   ("PUT", "/v1/parametres/categories-besoin/{item_id}/gammes"),
                                   ("POST", "/v1/parametres/marques/fusion"),
                                   ("POST", "/v1/parametres/modeles/fusion"),
                                   ("PUT", "/v1/parametres/couts"),
                                   ("DELETE", "/v1/parametres/couts/{cout_id}"),
                                   ("POST", "/v1/parametres/postes/demandes/{demande_id}/accepter"),
                                   ("POST", "/v1/parametres/postes/demandes/{demande_id}/refuser"),
                                   ("POST", "/v1/parametres/postes"),
                                   ("PUT", "/v1/parametres/postes/reglages"),
                                   ("PUT", "/v1/parametres/postes/{poste_id}"),
                                   ("PUT", "/v1/parametres/postes/{poste_id}/code"),
                                   ("POST", "/v1/parametres/postes/import"),
                                   ("POST", "/v1/stockage/test"), ("POST", "/v1/stockage/pieces-jointes/test"),
                                   ("POST", "/v1/parametres/horodatage/essai"),
                                   ("POST", "/v1/stockage/sync"), ("POST", "/v1/stockage/pieces-jointes/sync"),
                                   ("PUT", "/v1/emails/config"), ("POST", "/v1/emails/test"),
                                   ("POST", "/v1/emails/executer"),
                                   ("POST", "/v1/import/{kind}"), ("POST", "/v1/import/lots/{lot_id}/annuler"),
                                   ("PUT", "/v1/glpi/config"), ("POST", "/v1/glpi/tester"),
                                   ("POST", "/v1/glpi/import/appliquer"), ("POST", "/v1/glpi/export/appliquer"),
                                   ("POST", "/v1/ldap/test"), ("POST", "/v1/sso/tester-config"),
                                   ("POST", "/v1/webhooks/test"),
                                   ("PUT", "/v1/parametres/icone"),
                                   ("DELETE", "/v1/parametres/icone"),
                                   ("PUT", "/v1/parametres/langue"),
                                   ("PUT", "/v1/parametres/pdf"),
                                   ("POST", "/v1/parametres/pdf/logo"),
                                   ("DELETE", "/v1/parametres/pdf/logo"),
                                   ("POST", "/v1/chartes"),
                                   ("POST", "/v1/chartes/{policy_id}/archiver"),
                                   ("PUT", "/v1/tickets/{reference}/securite"),
                                   ("PUT", "/v1/tickets/{reference}/correctif"),
                                   ("PUT", "/v1/correctifs/{id_externe}"),
                                   ("POST", "/v1/revues"), ("POST", "/v1/revues/anomalies/retirer"),
                                   ("PUT", "/v1/parametres/revue-acces"),
                                   ("PUT", "/v1/parametres/revue-acces/applications/{application_id}"),
                                   ("PUT", "/v1/rgpd/retention"), ("POST", "/v1/entites"),
                                   ("POST", "/v1/tickets/{reference}/securite/niveau"), ("POST", "/v1/tickets/{reference}/statut"),
                                   ("DELETE", "/v1/tickets/{reference}/securite/suspicion"),
                                   ("POST", "/v1/tickets/{reference}/correctif/actualisation"),
                                   ("POST", "/v1/tickets/{reference}/commentaires"),
                                   ("PATCH", "/v1/tickets/{reference}"),
                                   ("POST", "/v1/tickets/{reference}/correctif/appareils"),
                                   ("POST", "/v1/materiel/{asset_id}/duplication"),
                                   ("PUT", "/v1/tickets/{reference}/correctif/appareils/{ligne_id}"),
                                   ("POST", "/v1/tickets/{reference}/correctif/deploiement"),
                                   ("DELETE", "/v1/salaries/{user_id}"),
                                   ("POST", "/v1/salaries/suppression-lot"),
                                   ("DELETE", "/v1/materiel/{asset_id}"),
                                   ("POST", "/v1/materiel/suppression-lot"),
                                   ("POST", "/v1/materiel/reforme-lot"),
                                   ("DELETE", "/v1/tickets/{reference}/pieces-jointes/{pj_id}"),
                                   ("PATCH", "/v1/entites/{entite_id}"), ("POST", "/v1/jetons/{token_id}/revoquer"),
                                   ("POST", "/v1/comptes/{account_id}/desactiver")}
    assert not any("_batch" in chemin or chemin in ("/v1/tickets", "/v1/tickets/{ticket_id}") for _, chemin in r.CONFIRMABLES)


# --- Empreinte ---

def test_empreinte_deterministe_et_independante_de_l_ordre_des_cles():
    a = r.empreinte("users.creer", "E1", {"nom": "FICTIF", "prenom": "Lea"}, "1.5.0")
    b = r.empreinte("users.creer", "E1", {"prenom": "Lea", "nom": "FICTIF"}, "1.5.0")
    assert a == b and len(a) == 64 and int(a, 16) >= 0


@pytest.mark.parametrize("change", [
    dict(operation="users.completer"), dict(cible="E2"), dict(contenu={"nom": "FICTIF", "prenom": "Leo"}), dict(version="1.6.0"),
    dict(contenu={"nom": "FICTIF", "prenom": "Lea", "email": None}),
])
def test_empreinte_change_si_un_element_change(change):
    base = dict(operation="users.creer", cible="E1", contenu={"nom": "FICTIF", "prenom": "Lea"}, version="1.5.0")
    autre = {**base, **change}
    assert r.empreinte(base["operation"], base["cible"], base["contenu"], base["version"]) != \
        r.empreinte(autre["operation"], autre["cible"], autre["contenu"], autre["version"])


def test_forme_courte_et_numero():
    emp = "3f9a1c427be0" + "0" * 48 + "d815"
    assert r.forme_courte(emp) == "3f9a 1c42 ... d815"
    assert r.numero("8f2c" + "0" * 28) == "CNF-8F2C"


# --- Operations et recapitulatif ---

def test_operation_selon_le_resultat_simule():
    assert r.operation_de("users", "cree") == "users.creer"
    assert r.operation_de("users", "lie") == "users.lier"
    assert r.operation_de("users", "modifie") == "users.completer"
    assert r.operation_de("assets", "cree") == "assets.creer"
    assert r.operation_de("assets", "lie") == "assets.lier"
    assert r.operation_de("assets", "modifie") == "assets.modifier"


def test_chaque_operation_a_un_libelle():
    for genre in ("users", "assets"):
        for resultat in ("cree", "lie", "modifie"):
            assert r.operation_de(genre, resultat) in r.OPERATIONS
    assert set(r.OPERATIONS) == {"users.creer", "users.completer", "users.lier", "assets.creer", "assets.modifier", "assets.lier",
                                 "arrivees.creer", "corrections.salarie", "besoins.creer", "besoins_correction.besoin", "statuts.besoin", "departs.declarer",
                                 "clotures.depart", "remises.creer", "non_restitutions.constater",
                                 "echanges_preparations.creer", "restitutions_preparations.creer", "acces.attribuer",
                                 "retraits_acces.retirer", "echeances.reporter",
                                 "application_creation.creer", "application_modification.modifier",
                                 "application_suppression.supprimer",
                                 "nature_creation.creer", "nature_modification.modifier", "parametres_tickets.modifier",
                                 "parametres_previsions.modifier", "parametres_renouvellements.modifier",
                                 "parametres_accueil.modifier",
                                 "liste_creation.creer", "liste_modification.modifier", "liste_suppression.supprimer",
                                 "categorie_gammes.modifier", "fusion_catalogue.fusionner",
                                 "cout_remplacement.enregistrer", "cout_suppression.supprimer",
                                 "poste_demande_acceptation.accepter", "poste_demande_refus.refuser",
                                 "poste_creation.creer", "poste_modification.modifier",
                                 "poste_code.changer", "postes_import.importer", "postes_reglages.modifier",
                                 "icone_modification.modifier", "icone_suppression.supprimer",
                                 "langue_modification.modifier",
                                 "pdf_modele.modifier", "pdf_logo_modification.modifier",
                                 "pdf_logo_suppression.supprimer", "charte_depot.deposer",
                                 "charte_archivage.archiver",
                                 "ticket_securite_niveau.qualifier", "ticket_securite_dossier.modifier", "ticket_correctif.modifier",
                                 "ticket_correctif_creation.creer",
                                 "ticket_securite_suspicion.ecarter", "ticket_correctif_avis.actualiser",
                                 "ticket_statut.modifier", "ticket_commentaire.ajouter", "ticket_edition.modifier",
                                 "ticket_correctif_appareils_ajout.ajouter", "ticket_correctif_appareil_maj.modifier",
                                 "ticket_correctif_deploiement.deployer",
                                 "stockage_test.tester", "horodatage_test.lancer", "stockage_pj_test.tester", "stockage_sync.lancer",
                                 "stockage_pj_sync.lancer", "emails_reglages.modifier", "emails_test.envoyer",
                                 "emails_cycle.lancer", "import_fichier.importer", "import_annulation.annuler",
                                 "glpi_reglages.modifier", "glpi_test.tester", "glpi_import.lancer", "glpi_export.lancer",
                                 "ldap_test.tester", "sso_test.tester", "webhooks_test.tester",
                                 "revue_creation.lancer", "retrait_anomalies.retirer", "revue_periode.modifier", "revue_periode_application.modifier",
                                 "rgpd_conservation.allonger", "entite_creation.creer",
                                 "salarie_suppression.supprimer", "salaries_suppression_lot.supprimer",
                                 "materiel_suppression.supprimer", "materiel_suppression_lot.supprimer",
                                 "materiel_reforme_lot.reformer", "materiel_correction.modifier", "materiel_duplication.creer", "piece_jointe_suppression.supprimer",
                                 "entite_modification.modifier", "jeton_revocation.revoquer", "compte_desactivation.desactiver"}
    assert r.genre_de("assets.modifier") == "assets"


def test_recapitulatif_montre_tous_les_champs_meme_vides():
    lignes = r.recapitulatif("users.creer", {"id_externe": "E1", "nom": "FICTIF", "prenom": "Lea", "email": ""})
    assert [l["champ"] for l in lignes] == [c for c, _ in r.CHAMPS["users"]]
    par_champ = {l["champ"]: l for l in lignes}
    assert par_champ["nom"]["valeur"] == "FICTIF"
    assert par_champ["email"]["valeur"] is None and par_champ["matricule"]["valeur"] is None
    assert all("avant" not in l for l in lignes)   # jamais les valeurs actuelles dans la reponse a l'assistant


def test_recapitulatif_avant_apres_pour_la_carte():
    lignes = r.recapitulatif("assets.modifier", {"id_externe": "A1", "type": "PC", "marque": "Fictive"},
                             avant={"type": "PC", "marque": None})
    par_champ = {l["champ"]: l for l in lignes}
    assert par_champ["marque"] == {"champ": "marque", "libelle": "Marque", "valeur": "Fictive", "avant": None}
    assert par_champ["type"]["avant"] == "PC"


# --- Recapitulatif d'une modification : l'effet REEL de l'ecriture (integration.upsert_user / upsert_asset) ---

def _par_champ(lignes):
    return {l["champ"]: l for l in lignes}


def _changes(lignes):
    return [l["champ"] for l in lignes if l["valeur"] != l["avant"]]


MATERIEL_ACTUEL = {"id_externe": None, "type": "PC", "marque": "Fictive", "modele": None, "numero_serie": "SN-1",
                   "identifiant_interne": None, "entite_code": "ZZA", "notes": "ancienne note"}


def test_lier_un_materiel_seul_l_identifiant_externe_change():
    # upsert_asset lie un materiel retrouve (meme numero de serie) sans modifier aucun de ses champs.
    contenu = {"id_externe": "A1", "type": "PC", "marque": "Autre", "modele": "M2", "numero_serie": "SN-1", "notes": None,
               "entite_code": "ZZB"}
    lignes = r.recapitulatif("assets.lier", contenu, avant=MATERIEL_ACTUEL)
    p = _par_champ(lignes)
    assert _changes(lignes) == ["id_externe"]
    assert p["id_externe"]["valeur"] == "A1" and p["id_externe"]["avant"] is None
    assert p["marque"]["valeur"] == "Fictive" and p["marque"]["ignoree"] is True and p["marque"]["propose"] == "Autre"
    assert p["modele"]["valeur"] is None and p["modele"]["ignoree"] is True and p["modele"]["propose"] == "M2"
    assert p["entite_code"]["valeur"] == "ZZA" and p["entite_code"]["ignoree"] is True
    assert "ignoree" not in p["type"] and "ignoree" not in p["numero_serie"]   # meme valeur : rien d'ignore
    assert p["notes"]["valeur"] == "ancienne note" and "ignoree" not in p["notes"]   # rien de propose


SALARIE_ACTUEL = {"id_externe": None, "nom": "FICTIF", "prenom": "Lea", "matricule": "M1", "email": "lea@exemple.test",
                  "service": None, "code_poste": None, "entite_code": None, "date_arrivee": None, "homonyme": None}
SALARIE_PROPOSE = {"id_externe": "E1", "nom": "fictif", "prenom": "Lea", "matricule": "M1", "email": "autre@exemple.test",
                   "service": "Paie", "code_poste": None, "entite_code": "ZZA", "date_arrivee": "2027-01-04", "homonyme": None}


def test_lier_un_salarie_remplit_les_champs_vides_sans_ecraser():
    # _fill_user : un champ vide est rempli, un champ deja renseigne n'est jamais ecrase (casse ignoree pour la comparaison).
    lignes = r.recapitulatif("users.lier", SALARIE_PROPOSE, avant=SALARIE_ACTUEL)
    p = _par_champ(lignes)
    assert _changes(lignes) == ["id_externe", "service", "entite_code", "date_arrivee"]
    assert p["email"]["valeur"] == "lea@exemple.test" and p["email"]["ignoree"] is True
    assert p["email"]["propose"] == "autre@exemple.test"
    assert p["nom"]["valeur"] == "FICTIF" and "ignoree" not in p["nom"]   # meme valeur a la casse pres : rien d'ignore
    assert p["service"]["valeur"] == "Paie" and p["service"]["avant"] is None


def test_completer_un_salarie_meme_regle_que_lier():
    actuel = {**SALARIE_ACTUEL, "id_externe": "E1"}
    lignes = r.recapitulatif("users.completer", SALARIE_PROPOSE, avant=actuel)
    p = _par_champ(lignes)
    assert _changes(lignes) == ["service", "entite_code", "date_arrivee"]
    assert p["email"]["ignoree"] is True and p["email"]["valeur"] == "lea@exemple.test"


def test_email_pris_par_une_autre_fiche_n_est_pas_annonce_rempli():
    # _fill_user (#280) : un e-mail vide n'est jamais rempli avec un e-mail deja porte par une autre fiche. Motif neutre.
    actuel = {**SALARIE_ACTUEL, "email": None}
    propose = {**SALARIE_PROPOSE, "service": None, "entite_code": None, "date_arrivee": None}
    lignes = r.recapitulatif("users.lier", propose, avant=actuel, pris={"email": "E-mail d\u00e9j\u00e0 utilis\u00e9"})
    p = _par_champ(lignes)
    assert _changes(lignes) == ["id_externe"]
    assert p["email"]["valeur"] is None and p["email"]["avant"] is None and p["email"]["ignoree"] is True
    assert p["email"]["propose"] == "autre@exemple.test" and p["email"]["motif"] == "E-mail d\u00e9j\u00e0 utilis\u00e9"
    assert r.libelle("users.lier", lignes) == "Lier une fiche salari\u00e9 existante, sans la modifier"
    libre = _par_champ(r.recapitulatif("users.lier", propose, avant=actuel))
    assert libre["email"]["valeur"] == "autre@exemple.test" and "ignoree" not in libre["email"]   # libre : rempli
    deja = _par_champ(r.recapitulatif("users.lier", propose, avant=SALARIE_ACTUEL, pris={"email": "E-mail d\u00e9j\u00e0 utilis\u00e9"}))
    assert deja["email"]["ignoree"] is True and "motif" not in deja["email"]   # deja renseigne : motif habituel


def test_modifier_un_materiel_champ_absent_garde_sa_valeur():
    # upsert_asset ne met a jour que les valeurs proposees non vides.
    lignes = r.recapitulatif("assets.modifier", {"id_externe": "A1", "type": "PC", "marque": "Autre", "notes": None},
                             avant={**MATERIEL_ACTUEL, "id_externe": "A1"})
    p = _par_champ(lignes)
    assert _changes(lignes) == ["marque"]
    assert p["notes"]["valeur"] == "ancienne note" and p["entite_code"]["valeur"] == "ZZA"
    assert not any(l.get("ignoree") for l in lignes)


def test_homonyme_est_une_consigne_jamais_un_champ_change():
    lignes = r.recapitulatif("users.lier", {**SALARIE_PROPOSE, "homonyme": "lier"}, avant=SALARIE_ACTUEL)
    p = _par_champ(lignes)
    assert p["homonyme"]["valeur"] == p["homonyme"]["avant"] == "lier"
    assert "homonyme" not in _changes(lignes)


def test_libelle_de_la_carte_selon_l_effet_reel():
    remplit = r.recapitulatif("users.lier", SALARIE_PROPOSE, avant=SALARIE_ACTUEL)
    assert r.libelle("users.lier", remplit) == "Lier une fiche salari\u00e9 existante et compl\u00e9ter les champs vides"
    rien = r.recapitulatif("users.lier", {**SALARIE_PROPOSE, "service": None, "entite_code": None, "date_arrivee": None},
                           avant=SALARIE_ACTUEL)
    assert r.libelle("users.lier", rien) == "Lier une fiche salari\u00e9 existante, sans la modifier"
    assert r.libelle("assets.lier", None) == "Lier un mat\u00e9riel existant, sans le modifier"
    assert r.libelle("users.creer", None) == r.OPERATIONS["users.creer"]
    assert r.libelle("inconnue", None) == "inconnue"


# --- Verdict du clic ---

def test_clic_nominal():
    assert clic() == r.OK


def test_rejeu_apres_validation_409_sans_changement():
    assert clic(statut="validee") == r.Verdict(409)


@pytest.mark.parametrize("statut", ["refusee", "annulee"])
def test_clic_sur_une_confirmation_terminee_409(statut):
    assert clic(statut=statut) == r.Verdict(409)


def test_expiration_410_et_passage_a_expiree():
    assert clic(maintenant=T0 + timedelta(minutes=5)) == r.Verdict(410, "expiree")
    assert clic(statut="expiree") == r.Verdict(410)


def test_autre_session_annule():
    assert clic(jti_session="j2") == r.Verdict(409, "annulee", "session_fermee")
    assert clic(jti_session=None) == r.Verdict(409, "annulee", "session_fermee")


def test_delegation_terminee_annule():
    assert clic(delegation_active=False) == r.Verdict(409, "annulee", "delegation_terminee")


def test_empreinte_envoyee_differente_annule():
    assert clic(empreinte_envoyee="b" * 64) == r.Verdict(409, "annulee", "empreinte_differente")


def test_contenu_stocke_altere_annule():
    assert clic(empreinte_recalculee="c" * 64) == r.Verdict(409, "annulee", "empreinte_differente")


def test_droit_retire_403():
    assert clic(droit_present=False) == r.Verdict(403, "annulee", "droit_retire")


def test_ordre_des_controles_expiration_avant_le_reste():
    assert clic(maintenant=T0 + timedelta(hours=1), jti_session="x", droit_present=False).code == 410


# --- Verdict de l'execution ---

def test_execution_identique_a_la_simulation():
    assert r.verdict_execution("cree", "cree", None) == r.OK


def test_execution_hors_perimetre_404():
    assert r.verdict_execution("cree", "refuse", "Entit\u00e9 hors p\u00e9rim\u00e8tre") == r.Verdict(404, "annulee", "perimetre_retire")
    assert r.verdict_execution("modifie", "refuse", "\u00c9l\u00e9ment hors p\u00e9rim\u00e8tre") == r.Verdict(404, "annulee", "perimetre_retire")


@pytest.mark.parametrize("reel,message", [("lie", None), ("refuse", "Matricule d\u00e9j\u00e0 utilis\u00e9"), ("conflit", "x"), ("inchange", None)])
def test_execution_differente_annule_sans_ecrire(reel, message):
    assert r.verdict_execution("cree", reel, message) == r.Verdict(409, "annulee", "situation_modifiee")


def test_statut_lu():
    assert r.statut_lu("en_attente", T0, T0) == "expiree"
    assert r.statut_lu("en_attente", T0 + timedelta(seconds=1), T0) == "en_attente"
    assert r.statut_lu("validee", T0, T0 + timedelta(days=1)) == "validee"


def test_durees_du_cadrage():
    from app import durees_jetons_assistant as dja

    assert dja.BORNES["confirmation_validite_min"][0] == 5
    assert dja.BORNES["delegation_duree_max_min"][0] == 30
    assert dja.BORNES["delegation_fin_visible_min"][0] == 10
    assert dja.BORNES["conservation_technique_heures"][0] == 24
    assert set(r.STATUTS) == {"en_attente", "validee", "refusee", "expiree", "annulee"}


def test_execution_sur_un_autre_element_existant_annule():
    """Simulation : completer la fiche 12 ; au clic, la correspondance designe la fiche 13 : rien n'est ecrit."""
    assert r.verdict_execution("lie", "lie", None, id_attendu=12, id_reel=13) == r.Verdict(409, "annulee", "situation_modifiee")
    assert r.verdict_execution("lie", "lie", None, id_attendu=12, id_reel=12) == r.OK
    assert r.verdict_execution("cree", "cree", None, id_attendu=None, id_reel=99) == r.OK


# --- Contenu affiche : caracteres invisibles ---

@pytest.mark.parametrize("code", [0x202A, 0x202B, 0x202C, 0x202D, 0x202E, 0x2066, 0x2067, 0x2068, 0x2069, 0x200B, 0x200E, 0x200F,
                                  0xFEFF, 0x00AD, 0x0085, 0x009B, 0x0000, 0x001B, 0xE000, 0x3164, 0x2028, 0x2029,
                                  0x115F, 0x1160, 0xFFA0, 0x2800, 0x034F, 0x17B4, 0x17B5,
                                  0xFE00, 0xFE01, 0xFE0D, 0xE0100, 0xE0155, 0xE01EF])
def test_caractere_invisible_ou_de_controle_detecte(code):
    assert r.invisible("Dupont" + chr(code) + "Jean")


@pytest.mark.parametrize("code", [0x3164, 0x2028, 0x2029, 0x00AD, 0x115F, 0x2800, 0x034F, 0x17B4, 0xFE00, 0xE0100])
def test_normaliser_carte_refuse_invisibles_comme_les_autres(code):
    _, motif_ref = confirmations.normaliser(None, "ticket_commentaire", {"contenu": "Note \u200b test"})
    _, motif = confirmations.normaliser(None, "ticket_commentaire", {"contenu": "Note " + chr(code) + " test"})
    assert motif is not None and motif == motif_ref


@pytest.mark.parametrize("texte", [
    "Dupont", "Jean-Francois", "O'Neil", "l\u2019utilisateur",
    "Eleonore " + chr(0xE9) + chr(0xE8) + chr(0xE0) + chr(0xE7) + chr(0x153),
    "Muller " + chr(0x00FC),
    "100\u00A0EUR", "10\u202F000", "5\u2009km",
    "OK \U0001F600 \u2705 \u26A0\uFE0F \u2764\uFE0E",
    "Alerte \u26A0\uFE0F : 10\u202F000\u00A0EUR et 5\u2009km",
    "zzgn.jean@exemple.test", "SN-123 / 45", "",
])
def test_texte_ordinaire_accepte(texte):
    assert not r.invisible(texte)


def test_fe0e_fe0f_et_espaces_typographiques_jamais_refuses():
    texte = "Alerte \u26A0\uFE0F \u2764\uFE0E : 10\u202F000\u00A0EUR (5\u2009km)"
    assert not r.invisible(texte)
    assert "\uFE0E" not in r.INVISIBLES_HORS_C
    assert "\uFE0F" not in r.INVISIBLES_HORS_C
    contenu, motif = confirmations.normaliser(None, "ticket_commentaire", {"contenu": texte})
    assert motif is None
    assert contenu["contenu"] == texte


def test_normaliser_carte_accepte_texte_francais_et_sauts_de_ligne():
    texte = "Bonjour l\u2019\u00e9quipe\u00A0!\nCo\u00fbt : 10\u202F000\u00A0EUR \u2705 \U0001F600"
    contenu, motif = confirmations.normaliser(None, "ticket_commentaire", {"contenu": texte})
    assert motif is None
    assert contenu["contenu"] == texte


_RE_JETON_JS = re.compile(
    r"(?:\\u\{([0-9A-Fa-f]+)\}|\\u([0-9A-Fa-f]{4}))"
    r"(?:-(?:\\u\{([0-9A-Fa-f]+)\}|\\u([0-9A-Fa-f]{4})))?"
)


def _extraire_invisibles_ecran(source_js: str) -> set[str]:
    m = re.search(r"const\s+INVISIBLES\s*=\s*/\[\\p\{C\}([^\]]+)\]/gu;", source_js)
    assert m is not None, "frontend/src/confirmations.js doit definir INVISIBLES = /[\\p{C}...]/gu"
    brut = m.group(1)
    resultat: set[str] = set()
    pos = 0
    for jm in _RE_JETON_JS.finditer(brut):
        assert jm.start() == pos, f"syntaxe inattendue dans INVISIBLES a l'offset {pos}: {brut[pos:]!r}"
        pos = jm.end()
        debut = int(jm.group(1) or jm.group(2), 16)
        fin_str = jm.group(3) or jm.group(4)
        if fin_str is not None:
            fin = int(fin_str, 16)
            assert debut <= fin, f"plage inversee U+{debut:04X}-U+{fin:04X}"
            resultat.update(chr(c) for c in range(debut, fin + 1))
        else:
            resultat.add(chr(debut))
    assert pos == len(brut), f"fin inattendue dans INVISIBLES: {brut[pos:]!r}"
    return resultat


def test_parite_invisibles_serveur_ecran():
    """Serveur (confirmation_regles.py) et ecran (frontend/src/confirmations.js) partagent C* + INVISIBLES_HORS_C."""
    fichier_js = Path(__file__).resolve().parents[2] / "frontend" / "src" / "confirmations.js"
    if not fichier_js.exists():
        pytest.skip("frontend absent")
    ecran = _extraire_invisibles_ecran(fichier_js.read_text(encoding="utf-8"))
    assert hasattr(r, "INVISIBLES_HORS_C"), "confirmation_regles.py doit exposer INVISIBLES_HORS_C"
    assert ecran == set(r.INVISIBLES_HORS_C)
    for c in r.INVISIBLES_HORS_C:
        assert r.invisible(c)


def test_parite_detecte_derive_d_un_bord_de_plage():
    """Si un seul bord d'une plage differe cote ecran, l'ensemble extrait ne correspond plus au serveur."""
    fichier_js = Path(__file__).resolve().parents[2] / "frontend" / "src" / "confirmations.js"
    if not fichier_js.exists():
        pytest.skip("frontend absent")
    source = fichier_js.read_text(encoding="utf-8")
    assert "\\uFE00-\\uFE0D" in source
    mute = source.replace("\\uFE00-\\uFE0D", "\\uFE00-\\uFE0C", 1)
    assert _extraire_invisibles_ecran(mute) != set(r.INVISIBLES_HORS_C)


# --- Espace des identifiants externes d'un assistant ---

def test_espace_liens_propre_a_chaque_compte_et_distinct_de_la_source():
    assert r.espace_liens("rh-ia", 12) == "rh-ia#12"
    assert r.espace_liens("rh-ia", 12) != r.espace_liens("rh-ia", 13)
    assert r.espace_liens("rh-ia", 12) != "rh-ia"


# --- Lot 0d-1 : arrivee et correction ---

def test_chaque_genre_confirmable_a_son_droit_d_ecriture_et_ses_champs():
    for genre in set(r.CONFIRMABLES.values()):
        assert genre in r.DROIT_ECRITURE and genre in r.CHAMPS


def test_operations_de_l_arrivee_et_de_la_correction():
    assert r.operation_de("arrivees", "cree") == "arrivees.creer"
    assert r.operation_de("corrections", "modifie") == "corrections.salarie"
    assert r.genre_de("corrections.salarie") == "corrections"


def test_role_rh_declare_les_arrivees_et_corrige_sans_ecrire_le_materiel():
    rh = r.droits_effectifs("arrivees_ecriture,users_correction,assets_ecriture", "rh", "rh")
    assert rh == {"arrivees_ecriture", "users_correction"}
    assert r.droits_effectifs("arrivees_ecriture", "lecture", "rh") == frozenset()


def test_recapitulatif_de_l_arrivee_une_ligne_par_besoin():
    contenu = {"id_externe": "E1", "nom": "FICTIF", "prenom": "Lea", "besoins": [
        {"categorie": "Portable", "gamme": "Pro", "quantite": 2, "date_souhaitee": "2026-12-01", "commentaire": "clavier"},
        {"categorie": "Ecran"}]}
    lignes = r.recapitulatif("arrivees.creer", contenu)
    besoins = [l for l in lignes if l["champ"].startswith("besoins")]
    assert [l["libelle"] for l in besoins] == ["Besoin 1", "Besoin 2"]
    assert besoins[0]["valeur"] == "Portable, gamme Pro, quantit\u00e9 2, souhait\u00e9 le 2026-12-01, commentaire : clavier"
    assert besoins[1]["valeur"] == "Ecran, quantit\u00e9 1"
    assert [l["champ"] for l in lignes[:len(r.CHAMPS["arrivees"])]] == [c for c, _ in r.CHAMPS["arrivees"]]


def test_recapitulatif_de_l_arrivee_montre_le_statut_a_la_creation():
    def statut(date_arrivee):
        lignes = r.recapitulatif("arrivees.creer", {"id_externe": "E1", "date_arrivee": date_arrivee}, aujourd_hui=date(2026, 12, 1))
        return next(l["valeur"] for l in lignes if l["champ"] == "statut")
    assert statut("2026-12-02") == "prevu"
    assert statut("2026-12-01") == "actif" and statut("2026-11-15") == "actif"


def test_recapitulatif_de_l_arrivee_sans_besoin():
    lignes = r.recapitulatif("arrivees.creer", {"id_externe": "E1", "nom": "FICTIF", "prenom": "Lea"})
    assert lignes[-1] == {"champ": "besoins", "libelle": "Besoins de mat\u00e9riel", "valeur": None}


def test_recapitulatif_de_la_correction_pour_l_assistant_seulement_les_champs_envoyes():
    lignes = r.recapitulatif("corrections.salarie", {"id_externe": "E1", "nom": "NOUVEAU", "email": None})
    assert [(l["champ"], l["valeur"]) for l in lignes] == [("id_externe", "E1"), ("nom", "NOUVEAU"), ("email", None)]


def test_recapitulatif_de_la_correction_sur_la_carte_valeur_apres_ecriture():
    avant = {"nom": "ANCIEN", "prenom": "Lea", "email": "lea@exemple.test", "statut": "prevu"}
    lignes = {l["champ"]: l for l in r.recapitulatif("corrections.salarie",
                                                     {"id_externe": "E1", "nom": "NOUVEAU", "email": None}, avant)}
    assert (lignes["nom"]["avant"], lignes["nom"]["valeur"]) == ("ANCIEN", "NOUVEAU")
    assert (lignes["email"]["avant"], lignes["email"]["valeur"]) == ("lea@exemple.test", None)   # null efface
    assert (lignes["prenom"]["avant"], lignes["prenom"]["valeur"]) == ("Lea", "Lea")             # absent : inchange
    assert lignes["statut"]["valeur"] == "prevu"
    assert not any(l.get("ignoree") for l in lignes.values())


# --- Situation vue a la simulation, revue au clic (relecture de la PR #276) ---

def test_execution_sur_une_fiche_changee_depuis_la_simulation_annule_sans_ecrire():
    vue = r.empreinte_etat({"nom": "FICTIF", "statut": "actif"})
    changee = r.empreinte_etat({"nom": "AUTRE", "statut": "actif"})
    assert r.verdict_execution("modifie", "modifie", None, id_attendu=7, id_reel=7, etat_attendu=vue,
                               etat_reel=changee) == r.Verdict(409, "annulee", "situation_modifiee")
    assert r.verdict_execution("modifie", "modifie", None, id_attendu=7, id_reel=7, etat_attendu=vue, etat_reel=vue) == r.OK


def test_execution_sans_situation_memorisee_reste_acceptee():
    # confirmation preparee avant ce controle : rien a comparer
    assert r.verdict_execution("cree", "cree", None, etat_attendu=None, etat_reel="x") == r.OK


def test_empreinte_etat_independante_de_l_ordre_et_sensible_a_chaque_valeur():
    assert r.empreinte_etat({"a": 1, "b": "x"}) == r.empreinte_etat({"b": "x", "a": 1})
    assert r.empreinte_etat({"a": 1, "b": "x"}) != r.empreinte_etat({"a": 1, "b": "X"})
    assert r.empreinte_etat({"d": date(2026, 12, 1)}) != r.empreinte_etat({"d": date(2026, 12, 2)})
    assert len(r.empreinte_etat({})) == 64


def test_recapitulatif_de_l_arrivee_compte_les_jours_dans_le_fuseau_de_l_organisation(monkeypatch):
    monkeypatch.setattr(r, "jour_local", lambda: date(2026, 12, 1))   # minuit passe a Paris, pas encore en UTC

    def statut(date_arrivee):
        lignes = r.recapitulatif("arrivees.creer", {"id_externe": "E1", "date_arrivee": date_arrivee})
        return next(l["valeur"] for l in lignes if l["champ"] == "statut")
    assert statut("2026-12-02") == "prevu"
    assert statut("2026-12-01") == "actif"


# --- Lot 0d-2 : besoins ---

def test_droits_des_besoins_pour_rh_et_informatique_jamais_pour_lecture():
    besoins = "besoins_lecture,besoins_ecriture,besoins_statut"
    assert r.droits_effectifs(besoins, "rh", "rh") == {"besoins_lecture", "besoins_ecriture", "besoins_statut"}
    assert r.droits_effectifs(besoins, "informatique", "informatique") == {"besoins_lecture", "besoins_ecriture", "besoins_statut"}
    assert r.droits_effectifs(besoins, "lecture", "rh,lecture") == frozenset()


def test_creation_et_statut_d_un_besoin_exigent_deux_droits_distincts():
    assert r.DROIT_ECRITURE["besoins"] == "besoins_ecriture"
    assert r.DROIT_ECRITURE["statuts"] == "besoins_statut"
    assert r.CONFIRMABLES[("POST", "/v1/besoins")] == "besoins"
    assert r.CONFIRMABLES[("POST", "/v1/besoins/{besoin_id}/statut")] == "statuts"


def test_operations_et_cibles_des_besoins():
    assert r.operation_de("besoins", "cree") == "besoins.creer"
    assert r.operation_de("statuts", "modifie") == "statuts.besoin"
    assert r.genre_de("statuts.besoin") == "statuts"
    assert r.cible_de("besoins", {"id_externe": "B1", "salarie_id_externe": "E1"}) == "B1"
    assert r.cible_de("statuts", {"besoin_id": 12, "statut": "annule"}) == "besoins/12"
    assert r.cible_de("users", {"id_externe": "E1"}) == "E1"


def test_recapitulatif_d_un_besoin_pour_l_assistant_sans_donnee_du_salarie():
    contenu = {"id_externe": "B1", "salarie_id_externe": "E1", "categorie": "Portable", "gamme": None, "quantite": 2,
               "date_souhaitee": "2026-12-01", "commentaire": None}
    lignes = r.recapitulatif("besoins.creer", contenu)
    assert [l["champ"] for l in lignes] == [c for c, _ in r.CHAMPS["besoins"]]
    par_champ = {l["champ"]: l["valeur"] for l in lignes}
    assert par_champ["quantite"] == "2" and par_champ["gamme"] is None and par_champ["salarie_id_externe"] == "E1"
    assert not any("avant" in l for l in lignes)


def test_carte_d_un_besoin_montre_d_abord_le_salarie():
    lignes = r.recapitulatif("besoins.creer", {"id_externe": "B1", "salarie_id_externe": "E1", "categorie": "Portable"},
                             contexte={"salarie": "Lea FICTIF"})
    assert lignes[0]["champ"] == "salarie" and lignes[0]["valeur"] == "Lea FICTIF"
    assert [l["champ"] for l in lignes[1:]] == [c for c, _ in r.CHAMPS["besoins"]]


def test_carte_d_un_statut_montre_le_besoin_et_le_statut_de_depart_fige():
    contenu = {"besoin_id": 12, "statut_precedent": "demande", "statut": "annule"}
    lignes = r.recapitulatif("statuts.besoin", contenu, contexte={"salarie": "Lea FICTIF", "besoin": "Portable, gamme Pro"})
    assert [(l["champ"], l["valeur"]) for l in lignes] == [
        ("salarie", "Lea FICTIF"), ("besoin", "Portable, gamme Pro"), ("besoin_id", "12"), ("statut_precedent", "demande"),
        ("statut", "annule")]
    assert [l["champ"] for l in r.recapitulatif("statuts.besoin", contenu)] == ["besoin_id", "statut_precedent", "statut"]


def test_le_statut_de_depart_entre_dans_l_empreinte():
    a = r.empreinte("statuts.besoin", "besoins/12", {"besoin_id": 12, "statut_precedent": "demande", "statut": "annule"}, "1.9.0")
    b = r.empreinte("statuts.besoin", "besoins/12", {"besoin_id": 12, "statut_precedent": "en_preparation", "statut": "annule"},
                    "1.9.0")
    assert a != b


def test_carte_d_un_besoin_hors_perimetre_sans_nom():
    lignes = r.recapitulatif("statuts.besoin", {"besoin_id": 12, "statut": "annule"}, contexte={"salarie": None})
    assert lignes[0] == {"champ": "salarie", "libelle": r.CHAMPS_CONTEXTE["salarie"], "valeur": None}
    assert lignes[1] == {"champ": "besoin", "libelle": r.CHAMPS_CONTEXTE["besoin"], "valeur": None}


def test_creation_et_statut_d_un_besoin_dans_deux_espaces_de_cibles():
    # Un id_externe libre "besoins/12" a la meme cible que le statut du besoin 12 : seuls les espaces les separent.
    assert r.cible_de("besoins", {"id_externe": "besoins/12"}) == r.cible_de("statuts", {"besoin_id": 12})
    assert not r.meme_espace("besoins", "statuts")
    assert r.meme_espace("statuts", "statuts") and r.meme_espace("besoins", "besoins")


def test_une_fiche_salarie_reste_un_seul_espace_quelle_que_soit_la_route():
    assert r.meme_espace("users", "arrivees") and r.meme_espace("users", "corrections")
    assert not r.meme_espace("users", "assets") and not r.meme_espace("users", "besoins")
    assert set(r.ESPACE_CIBLE) == set(r.DROIT_ECRITURE)


def test_action_d_audit_du_clic():
    assert r.action_clic("statuts") == "api_besoin_statut"
    assert r.action_clic("besoins") == "api_besoins_import"
    assert r.action_clic("users") == "api_users_import"


# --- Lot 0d-3 : depart ---

def test_depart_ecriture_pour_rh_et_informatique_jamais_pour_lecture():
    assert r.droits_effectifs("depart_ecriture", "rh", "rh") == {"depart_ecriture"}
    assert r.droits_effectifs("depart_ecriture", "informatique", "informatique") == {"depart_ecriture"}
    assert r.droits_effectifs("depart_ecriture", "lecture", "rh,lecture") == frozenset()


def test_declaration_et_cloture_confirmables_avec_le_meme_droit():
    assert r.CONFIRMABLES[("POST", "/v1/users/{id_externe}/depart")] == "departs"
    assert r.CONFIRMABLES[("POST", "/v1/users/{id_externe}/depart/cloture")] == "clotures"
    assert r.DROIT_ECRITURE["departs"] == r.DROIT_ECRITURE["clotures"] == "depart_ecriture"


def test_operations_cibles_et_audit_du_depart():
    assert r.operation_de("departs", "modifie") == "departs.declarer"
    assert r.operation_de("clotures", "modifie") == "clotures.depart"
    assert r.genre_de("clotures.depart") == "clotures"
    assert r.cible_de("departs", {"id_externe": "E1", "date_sortie": "2026-12-31"}) == "E1"
    assert r.cible_de("clotures", {"id_externe": "E1"}) == "E1"
    assert r.action_clic("departs") == "api_depart" and r.action_clic("clotures") == "api_depart_cloture"


def test_le_depart_est_un_objet_metier_distinct_de_la_fiche():
    # Une nouvelle date remplace la cloture en attente (meme depart) ; une correction de la fiche, non.
    assert r.meme_espace("departs", "clotures")
    assert not r.meme_espace("departs", "corrections") and not r.meme_espace("clotures", "users")
    assert set(r.ESPACE_CIBLE) == set(r.DROIT_ECRITURE) == set(r.CONFIRMABLES.values())


def test_carte_d_un_depart_nomme_le_salarie_puis_la_situation_actuelle():
    contenu = {"id_externe": "E1", "statut_precedent": "actif", "date_sortie_precedente": None, "date_sortie": "2026-12-31"}
    lignes = r.recapitulatif("departs.declarer", contenu, contexte={"salarie": "Lea FICTIF"})
    assert [(l["champ"], l["valeur"]) for l in lignes] == [
        ("salarie", "Lea FICTIF"), ("id_externe", "E1"), ("statut_precedent", "actif"), ("date_sortie_precedente", None),
        ("date_sortie", "2026-12-31")]
    assert "salarie" not in [l["champ"] for l in r.recapitulatif("departs.declarer", contenu)]


def test_carte_d_une_cloture():
    contenu = {"id_externe": "E1", "date_sortie": "2026-12-31", "statut_precedent": "en_depart", "statut": "sorti"}
    lignes = r.recapitulatif("clotures.depart", contenu, contexte={"salarie": None})
    assert lignes[0] == {"champ": "salarie", "libelle": r.CHAMPS_CONTEXTE["salarie"], "valeur": None}
    assert [l["champ"] for l in lignes[1:]] == [c for c, _ in r.CHAMPS["clotures"]]


def test_la_situation_de_depart_entre_dans_l_empreinte():
    a = r.empreinte("departs.declarer", "E1", {"id_externe": "E1", "statut_precedent": "actif", "date_sortie": "2026-12-31"}, "1.10.0")
    b = r.empreinte("departs.declarer", "E1", {"id_externe": "E1", "statut_precedent": "en_depart", "date_sortie": "2026-12-31"},
                    "1.10.0")
    assert a != b


# --- Lot 0d-4 : remise et non-restitution ---

def test_remises_ecriture_pour_l_informatique_seulement_lectures_pour_rh():
    droits = "remises_lecture,remises_ecriture,documents_lecture"
    assert r.droits_effectifs(droits, "informatique", "informatique") == {"remises_lecture", "remises_ecriture",
                                                                         "documents_lecture"}
    assert r.droits_effectifs(droits, "rh", "rh") == {"remises_lecture", "documents_lecture"}
    assert r.droits_effectifs(droits, "lecture", "rh,lecture") == frozenset()


def test_remise_et_non_restitution_confirmables_sous_remises_ecriture():
    assert r.CONFIRMABLES[("POST", "/v1/remises")] == "remises"
    assert r.CONFIRMABLES[("POST", "/v1/remises/{remise_id}/non-restitution")] == "non_restitutions"
    assert r.DROIT_ECRITURE["remises"] == r.DROIT_ECRITURE["non_restitutions"] == "remises_ecriture"
    assert not any("/document" in chemin for _, chemin in r.CONFIRMABLES)


def test_operations_cibles_et_audit_de_la_remise():
    assert r.operation_de("remises", "cree") == "remises.creer"
    assert r.operation_de("non_restitutions", "modifie") == "non_restitutions.constater"
    assert r.cible_de("remises", {"id_externe": "R1"}) == "R1"
    assert r.cible_de("non_restitutions", {"remise_id": 42}) == "remises/42"
    assert r.action_clic("remises") == "api_remise" and r.action_clic("non_restitutions") == "api_non_restitution"


def test_remise_et_constat_ont_chacun_leur_espace_de_cibles():
    # Un id_externe "remises/42" ne remplace pas le constat en attente sur la remise 42, ni une fiche ou un depart.
    assert r.cible_de("remises", {"id_externe": "remises/42"}) == r.cible_de("non_restitutions", {"remise_id": 42})
    assert not r.meme_espace("remises", "non_restitutions")
    for autre in ("users", "assets", "besoins", "statuts", "departs", "clotures"):
        assert not r.meme_espace("remises", autre) and not r.meme_espace("non_restitutions", autre)


def test_entite_d_une_remise_fournie_par_la_route():
    assert set(r.GENRES_ENTITE_DU_SALARIE) == {"besoins", "statuts", "besoins_correction",
                                               "remises", "non_restitutions",
                                               "echanges_preparations", "restitutions_preparations",
                                               "acces", "retraits_acces"}


def test_correction_besoin_regles_et_carte_avant_apres():
    assert r.CONFIRMABLES[("PUT", "/v1/besoins/{besoin_id}")] == "besoins_correction"
    assert r.DROIT_ECRITURE["besoins_correction"] == "besoins_ecriture"
    assert r.operation_de("besoins_correction", "modifie") == "besoins_correction.besoin"
    assert r.genre_de("besoins_correction.besoin") == "besoins_correction"
    assert r.cible_de("besoins_correction", {"besoin_id": 12, "gamme": "Pro"}) == "besoins/12"
    assert r.action_clic("besoins_correction") == "api_besoin_correction"
    assert not r.meme_espace("besoins_correction", "statuts")

    contenu = {"besoin_id": 12, "gamme": "Performance", "date_souhaitee": "2026-02-15"}
    lignes_assist = r.recapitulatif("besoins_correction.besoin", contenu)
    assert [l["champ"] for l in lignes_assist] == ["gamme", "date_souhaitee"]
    assert all("avant" not in l for l in lignes_assist)

    avant = {"categorie": "Portable", "gamme": "Standard", "quantite": 1, "commentaire": None, "date_souhaitee": "2026-02-01"}
    lignes_carte = r.recapitulatif("besoins_correction.besoin", contenu, avant=avant, contexte={"salarie": "Alex FICTIF"})
    assert lignes_carte[0] == {"champ": "salarie", "libelle": "Salari\u00e9", "valeur": "Alex FICTIF"}
    par_champ = {l["champ"]: l for l in lignes_carte[1:]}
    assert set(par_champ) == {"gamme", "date_souhaitee"}
    assert par_champ["gamme"] == {"champ": "gamme", "libelle": "Gamme", "avant": "Standard", "valeur": "Performance"}
    assert par_champ["date_souhaitee"] == {"champ": "date_souhaitee", "libelle": "Date souhait\u00e9e",
                                           "avant": "2026-02-01", "valeur": "2026-02-15"}


def test_carte_d_une_remise_nomme_le_salarie_le_materiel_et_les_besoins():
    contenu = {"id_externe": "R1", "salarie_id_externe": "E1", "materiel_ids": [12, 13], "besoin_ids": [], "charte_jointe": True}
    contexte = {"salarie": "Lea FICTIF", "materiel": "12 : portable", "besoins": None}
    lignes = r.recapitulatif("remises.creer", contenu, contexte=contexte)
    assert [l["champ"] for l in lignes[:3]] == ["salarie", "materiel", "besoins"]
    valeurs = {l["champ"]: l["valeur"] for l in lignes}
    assert valeurs["materiel_ids"] == "12, 13" and valeurs["besoin_ids"] is None and valeurs["charte_jointe"] == "oui"
    sans_contexte = r.recapitulatif("remises.creer", contenu)
    assert [l["champ"] for l in sans_contexte] == [c for c, _ in r.CHAMPS["remises"]]


def test_carte_d_un_constat_annonce_la_cloture_du_depart():
    contenu = {"remise_id": 42, "materiel_ids": [12], "motif": "perte", "statut_salarie_precedent": "en_depart",
               "cloture_du_depart": False}
    lignes = r.recapitulatif("non_restitutions.constater", contenu, contexte={"salarie": None, "materiel": None})
    assert [l["champ"] for l in lignes[:2]] == ["salarie", "materiel"]
    assert {l["champ"]: l["valeur"] for l in lignes}["cloture_du_depart"] == "non"


def test_la_cloture_annoncee_entre_dans_l_empreinte():
    base = {"remise_id": 42, "materiel_ids": [12], "motif": "perte", "statut_salarie_precedent": "en_depart"}
    a = r.empreinte("non_restitutions.constater", "remises/42", {**base, "cloture_du_depart": False}, "1.11.0")
    b = r.empreinte("non_restitutions.constater", "remises/42", {**base, "cloture_du_depart": True}, "1.11.0")
    assert a != b


# --- Lot 0d-5 : acces applicatifs et report d'echeance ---

def test_acces_applicatifs_pour_rh_et_informatique_echeance_pour_l_informatique():
    droits = "applications_lecture,applications_ecriture,assets_ecriture"
    assert r.droits_effectifs(droits, "informatique", "informatique") == {"applications_lecture", "applications_ecriture",
                                                                         "assets_ecriture"}
    assert r.droits_effectifs(droits, "rh", "rh") == {"applications_lecture", "applications_ecriture"}
    assert r.droits_effectifs(droits, "lecture", "rh,lecture") == frozenset()


def test_acces_et_echeance_confirmables_sous_leur_droit():
    assert r.CONFIRMABLES[("POST", "/v1/users/{id_externe}/applications")] == "acces"
    assert r.CONFIRMABLES[("DELETE", "/v1/acces-applicatifs/{acces_id}")] == "retraits_acces"
    assert r.CONFIRMABLES[("POST", "/v1/assets/{id_externe}/report-echeance")] == "echeances"
    assert r.DROIT_ECRITURE["acces"] == r.DROIT_ECRITURE["retraits_acces"] == "applications_ecriture"
    assert r.DROIT_ECRITURE["echeances"] == "assets_ecriture"


def test_operations_cibles_et_audit_des_acces_et_de_l_echeance():
    assert r.operation_de("acces", "cree") == r.operation_de("acces", "modifie") == "acces.attribuer"
    assert r.operation_de("retraits_acces", "supprime") == "retraits_acces.retirer"
    assert r.operation_de("echeances", "modifie") == "echeances.reporter"
    assert r.cible_de("acces", {"salarie_id_externe": "E1", "application_id": 7}) == "E1/applications/7"
    assert r.cible_de("retraits_acces", {"acces_id": 42}) == "acces/42"
    assert r.cible_de("echeances", {"id_externe": "M1"}) == "M1"
    assert r.action_clic("acces") == "api_acces_applicatif"
    assert r.action_clic("retraits_acces") == "api_acces_applicatif_retrait"
    assert r.action_clic("echeances") == "api_echeance_report"


def test_acces_retrait_et_echeance_ont_chacun_leur_espace_de_cibles():
    # Le report d'une echeance ne remplace pas une modification du materiel en attente (meme id_externe), ni l'inverse.
    assert r.cible_de("echeances", {"id_externe": "M1"}) == r.cible_de("assets", {"id_externe": "M1"})
    assert not r.meme_espace("echeances", "assets")
    assert not r.meme_espace("acces", "retraits_acces")
    for autre in ("users", "assets", "besoins", "statuts", "departs", "clotures", "remises", "non_restitutions"):
        for genre in ("acces", "retraits_acces", "echeances"):
            assert not r.meme_espace(genre, autre)


def test_carte_d_un_acces_nomme_le_salarie_et_l_application():
    contenu = {"salarie_id_externe": "E1", "application_id": 7, "acces_precedent": None, "note_precedente": None,
               "acces": True, "note": "profil fictif"}
    lignes = r.recapitulatif("acces.attribuer", contenu, contexte={"salarie": "Lea FICTIF", "application": "ZZ App"})
    assert [l["champ"] for l in lignes[:2]] == ["salarie", "application"]
    valeurs = {l["champ"]: l["valeur"] for l in lignes}
    assert valeurs["acces"] == "oui" and valeurs["acces_precedent"] is None and valeurs["note"] == "profil fictif"
    sans_contexte = r.recapitulatif("acces.attribuer", contenu)
    assert [l["champ"] for l in sans_contexte] == [c for c, _ in r.CHAMPS["acces"]]


def test_carte_d_un_report_decrit_le_materiel_et_les_deux_echeances():
    contenu = {"id_externe": "M1", "echeance_precedente": "2027-01-31", "echeance": "2028-01-31", "motif": None}
    lignes = r.recapitulatif("echeances.reporter", contenu, contexte={"materiel": "12 : portable"})
    assert lignes[0]["champ"] == "materiel"
    valeurs = {l["champ"]: l["valeur"] for l in lignes}
    assert valeurs["echeance_precedente"] == "2027-01-31" and valeurs["echeance"] == "2028-01-31"


def test_l_etat_actuel_de_l_acces_entre_dans_l_empreinte():
    base = {"salarie_id_externe": "E1", "application_id": 7, "acces": True, "note": None}
    a = r.empreinte("acces.attribuer", "E1/applications/7", {**base, "acces_precedent": None}, "1.12.0")
    b = r.empreinte("acces.attribuer", "E1/applications/7", {**base, "acces_precedent": False}, "1.12.0")
    assert a != b


# --- Carte d'une modification de materiel : l'echeance n'est jamais ecrite (integration.upsert_asset) ---

def test_echeance_d_un_materiel_existant_jamais_ecrite_par_une_modification():
    contenu = {"id_externe": "A1", "type": "PC", "marque": "Fictive", "echeance_renouvellement": "2031-01-01"}
    lignes = r.recapitulatif("assets.modifier", contenu, avant={**MATERIEL_ACTUEL, "echeance_renouvellement": "2027-06-30"})
    ligne = _par_champ(lignes)["echeance_renouvellement"]
    assert ligne["valeur"] == "2027-06-30" and ligne["avant"] == "2027-06-30"
    assert ligne["ignoree"] is True and ligne["propose"] == "2031-01-01"
    assert ligne["motif"] == r.FIGES["assets.modifier"]["echeance_renouvellement"]


def test_echeance_identique_ou_absente_n_est_pas_signalee():
    for propose in ("2027-06-30", None):
        contenu = {"id_externe": "A1", "type": "PC", "echeance_renouvellement": propose}
        ligne = _par_champ(r.recapitulatif("assets.modifier", contenu,
                                           avant={**MATERIEL_ACTUEL, "echeance_renouvellement": "2027-06-30"}))[
            "echeance_renouvellement"]
        assert ligne["valeur"] == "2027-06-30" and "ignoree" not in ligne and "motif" not in ligne


def test_echeance_d_une_creation_reste_ecrite():
    ligne = _par_champ(r.recapitulatif("assets.creer", {"id_externe": "A1", "type": "PC",
                                                        "echeance_renouvellement": "2028-01-01"}))["echeance_renouvellement"]
    assert ligne["valeur"] == "2028-01-01" and "ignoree" not in ligne


def test_assistant_lecture_vm_informatique_seulement():
    # Issue #757 : vm_lecture autorisee pour l'informatique, vm_ecriture reste refusee.
    assert r.droits_effectifs("vm_lecture,vm_ecriture,assets_lecture", "informatique", "informatique") == {
        "vm_lecture", "assets_lecture",
    }
    assert r.droits_effectifs("vm_lecture,vm_ecriture", "rh", "rh,informatique") == set()
    assert r.droits_effectifs("vm_lecture,vm_ecriture", "lecture", "lecture,informatique") == set()
    assert r.droits_outil_effectifs("vm_lecture,vm_ecriture") == {"vm_lecture", "vm_ecriture"}


def test_carte_maj_appareil_les_etats_se_suivent():
    champs = [l["champ"] for l in r.recapitulatif("ticket_correctif_appareil_maj.modifier", {}, contexte={})]
    debut = champs.index("etat_avant")
    assert champs[debut:debut + 4] == ["etat_avant", "pilote_avant", "etat", "pilote"]
    assert champs[-2:] == ["reference", "ligne_id"]


def test_carte_echange_preparation_libelles_distincts():
    lignes = r.recapitulatif(
        "echanges_preparations.creer",
        {"anciens": [{"asset_id": 1, "destination": "stock"}]},
        contexte={"anciens_materiels": "DEMO-PC-011 -> stock"},
    )
    libelles = [l["libelle"] for l in lignes]
    assert len(libelles) == len(set(libelles))
    par_champ = _par_champ(lignes)
    assert par_champ["anciens"]["libelle"] == "Num\u00e9ros des anciens mat\u00e9riels"
    assert par_champ["anciens_materiels"]["libelle"] == "Anciens mat\u00e9riels repris"

