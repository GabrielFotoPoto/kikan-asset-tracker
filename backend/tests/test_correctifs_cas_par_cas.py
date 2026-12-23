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
"""Etape 5 du lot T2 : traitement cas par cas des appareils et cloture du ticket. SQLite memoire, donnees fictives. ASCII strict.
"""
import os
import secrets
from datetime import timedelta

os.environ.setdefault("KIKAN_SECRET_KEY", secrets.token_urlsafe(48))
os.environ.setdefault("KIKAN_ENV", "development")

import pytest  # noqa: E402
from fastapi import HTTPException  # noqa: E402

from app import correctifs_appareils as appareils, tickets as svc  # noqa: E402
from app.models import Account, Role, TicketCorrectif  # noqa: E402
from app.scope import GLOBAL, Scope  # noqa: E402
from tests.test_correctifs_appareils import (JOUR, OUVERTURE, _refus, ajouter, base_correctifs, deployer,  # noqa: F401
                                             lignes, modifier, parc)

REVUE = JOUR + timedelta(days=30)
TRAITE = {"cause": "erreur_installation", "action": "ZZ paquet installe a la main"}


def preparer(parc, etats):
    """Une ligne libre par etat demande, rendue dans l'ordre."""
    for n, etat in enumerate(etats):
        ajouter(parc, libelle=f"ZZ App {n}")
        if etat != "a_faire":
            modifier(parc, lignes(parc)[-1].id, etat=etat)
    return [ligne.id for ligne in lignes(parc)]


def ligne(parc, ligne_id):
    return next(x for x in lignes(parc) if x.id == ligne_id)


def resoudre(parc, **options):
    s, acc, _, ticket, _ = parc
    if s.get(type(ticket), ticket.id).statut == "nouveau":
        svc.changer_statut(s, acc, ticket.id, "en_cours")
    return svc.changer_statut(s, acc, ticket.id, "resolu", **options)


def autre_technicien(parc, role=Role.informatique):
    s = parc[0]
    compte = Account(username="tech.b", nom_affiche="Tech B", password_hash="x", role=role, actif=True)
    s.add(compte)
    s.commit()
    s.refresh(compte)
    return compte


def test_relance_d_un_poste_eteint_reste_dans_la_file(parc):
    (a,) = preparer(parc, ["en_echec"])
    modifier(parc, a, etat="relance", cause="poste_eteint")
    lu = ligne(parc, a)
    assert (lu.etat, lu.cause, lu.relance_le) == ("relance", "poste_eteint", JOUR)
    vue = appareils.lister(parc[0], parc[3].id, GLOBAL)
    assert (vue["a_traiter"], vue["restants"]) == (1, 1)


def test_seconde_relance_409_meme_apres_remise_a_faire(parc):
    (a,) = preparer(parc, ["en_echec"])
    modifier(parc, a, etat="relance", cause="agent_hors_ligne")
    assert _refus(modifier, parc, a, etat="relance", cause="agent_hors_ligne")[0] == 409
    modifier(parc, a, etat="a_faire")
    modifier(parc, a, etat="en_echec")
    assert _refus(modifier, parc, a, etat="relance", cause="poste_eteint")[0] == 409


@pytest.mark.parametrize("cause", [None, "erreur_installation", "non_pris_en_charge", "autre"])
def test_relance_refusee_hors_poste_eteint_ou_hors_ligne(parc, cause):
    (a,) = preparer(parc, ["en_echec"])
    assert _refus(modifier, parc, a, etat="relance", cause=cause)[0] == 422
    assert (ligne(parc, a).etat, ligne(parc, a).relance_le) == ("en_echec", None)


def test_regression_reste_apres_deploiement_et_echec_declare(parc):
    a, b = preparer(parc, ["regression", "a_faire"])
    deployer(parc, echecs=[a], attendus=1)
    assert [x.etat for x in lignes(parc)] == ["regression", "corrige"]
    assert ligne(parc, a).cause == "regression" and ligne(parc, b).cause is None


def test_regression_quitte_la_file_par_exception(parc):
    (a,) = preparer(parc, ["regression"])
    modifier(parc, a, etat="exception", motif="ZZ pas de correctif stable", date_revue=REVUE)
    lu = ligne(parc, a)
    assert (lu.etat, lu.cause, lu.motif, lu.date_revue) == ("exception", "regression", "ZZ pas de correctif stable", REVUE)
    assert appareils.lister(parc[0], parc[3].id, GLOBAL)["restants"] == 0


def test_regression_ni_relance_ni_non_concerne_ni_echec(parc):
    (a,) = preparer(parc, ["regression"])
    assert _refus(modifier, parc, a, etat="relance", cause="poste_eteint")[0] == 422
    for etat in ("non_concerne", "en_echec"):
        assert _refus(modifier, parc, a, etat=etat, motif="ZZ", action="ZZ")[0] == 409
    modifier(parc, a, etat="a_la_main")
    assert _refus(modifier, parc, a, etat="relance", cause="poste_eteint")[0] == 422
    assert _refus(modifier, parc, a, etat="corrige")[0] == 422
    modifier(parc, a, etat="corrige", action="ZZ desinstalle puis nouveau correctif")
    assert (ligne(parc, a).etat, ligne(parc, a).cause) == ("corrige", "regression")


@pytest.mark.parametrize("champs", [
    {"etat": "corrige"}, {"etat": "corrige", "cause": "autre"}, {"etat": "corrige", "action": "ZZ"},
    {"etat": "corrige", "cause": "autre", "action": "   "},
    {"etat": "en_echec", "cause": "autre"},
    {"etat": "exception", "cause": "autre", "date_revue": REVUE},
    {"etat": "exception", "cause": "autre", "motif": "ZZ"},
    {"etat": "exception", "cause": "autre", "motif": "ZZ", "date_revue": JOUR - timedelta(days=1)},
    {"etat": "exception", "motif": "ZZ", "date_revue": REVUE},
    {"etat": "non_concerne", "cause": "autre"},
    {"etat": "corrige", "cause": "inconnue", "action": "ZZ"},
    {"etat": "corrige", "cause": "autre", "action": "a\x00"},
    {"etat": "corrige", "cause": "autre", "action": "ZZ", "date_resultat": JOUR + timedelta(days=1)},
    {"etat": "corrige", "cause": "autre", "action": "ZZ", "date_resultat": OUVERTURE.date() - timedelta(days=1)},
    {"cause": "autre"}, {"motif": "ZZ"}, {"pilote": True, "action": "ZZ"},
])
def test_resultat_incomplet_422_sans_rien_modifier(parc, champs):
    (a,) = preparer(parc, ["en_echec"])
    avant = ligne(parc, a).model_dump()
    assert _refus(modifier, parc, a, **champs)[0] == 422
    assert ligne(parc, a).model_dump() == avant


def test_corrige_a_la_main_quitte_la_file_avec_technicien_et_date(parc):
    (a,) = preparer(parc, ["en_echec"])
    b = autre_technicien(parc)
    modifier(parc, a, etat="a_la_main")
    assert appareils.lister(parc[0], parc[3].id, GLOBAL)["a_traiter"] == 1
    modifier(parc, a, etat="corrige", technicien_id=b.id, date_resultat=JOUR - timedelta(days=1), **TRAITE)
    lu = ligne(parc, a)
    assert (lu.etat, lu.technicien_account_id, lu.resultat_le, lu.action) == (
        "corrige", b.id, JOUR - timedelta(days=1), TRAITE["action"])
    assert appareils.lister(parc[0], parc[3].id, GLOBAL)["a_traiter"] == 0


def test_technicien_non_informatique_ou_absent_refuse(parc):
    (a,) = preparer(parc, ["en_echec"])
    rh = autre_technicien(parc, Role.rh)
    for compte in (rh.id, 999999):
        assert _refus(modifier, parc, a, etat="corrige", technicien_id=compte, **TRAITE)[0] == 422
    s, _, _, ticket, _ = parc
    with pytest.raises(HTTPException) as exc:   # jeton sans compte : il faut nommer le technicien
        appareils.modifier_ligne(s, None, ticket.id, a, scope=GLOBAL, etat="a_la_main")
    assert exc.value.status_code == 422


def test_prise_en_charge_reste_au_premier(parc):
    s, acc, _, ticket, _ = parc
    (a,) = preparer(parc, ["en_echec"])
    b = autre_technicien(parc)
    modifier(parc, a, etat="a_la_main")
    modifier(parc, a, etat="a_la_main")   # repris par le meme : sans effet
    with pytest.raises(HTTPException) as exc:
        appareils.modifier_ligne(s, b, ticket.id, a, scope=GLOBAL, etat="a_la_main")
    s.rollback()
    assert exc.value.status_code == 409 and ligne(parc, a).technicien_account_id == acc.id


def test_resoudre_avec_un_appareil_restant_409_avec_le_nombre(parc):
    a, b, c = preparer(parc, ["en_echec", "a_faire", "corrige"])
    with pytest.raises(HTTPException) as exc:
        resoudre(parc, scope_appareils=GLOBAL)
    parc[0].rollback()
    assert exc.value.status_code == 409 and ": 2." in exc.value.detail
    assert parc[0].get(type(parc[3]), parc[3].id).statut == "en_cours"
    modifier(parc, a, etat="corrige", **TRAITE)
    modifier(parc, b, etat="non_concerne", motif="ZZ service desinstalle")
    assert resoudre(parc).statut == "resolu"


def test_resoudre_sans_droit_de_lecture_ne_donne_aucun_nombre(parc):
    ids = parc[4]
    ajouter(parc, asset_ids=[ids[24]])   # entite 2
    for portee in (None, Scope(globale=False, ids=frozenset({1}))):
        with pytest.raises(HTTPException) as exc:
            resoudre(parc, scope_appareils=portee)
        parc[0].rollback()
        assert exc.value.status_code == 409 and not any(car.isdigit() for car in exc.value.detail)


def test_ticket_resolu_refuse_tout_appareil_a_traiter(parc):
    (a,) = preparer(parc, ["corrige"])
    resoudre(parc)
    assert _refus(ajouter, parc, libelle="ZZ tardif")[0] == 409
    assert _refus(modifier, parc, a, etat="a_faire")[0] == 409
    assert _refus(modifier, parc, a, etat="regression")[0] == 409
    modifier(parc, a, pilote=True)
    assert (len(lignes(parc)), ligne(parc, a).etat) == (1, "corrige")


def test_retour_en_suivi_d_un_ticket_resolu_avec_restants_409(parc):
    s, acc, _, ticket, _ = parc
    preparer(parc, ["a_faire"])
    svc.modifier_ticket(s, acc, ticket.id, nature_code="incident_logiciel")
    resoudre(parc)
    with pytest.raises(HTTPException) as exc:
        svc.modifier_ticket(s, acc, ticket.id, nature_code="correctif_securite")
    s.rollback()
    assert exc.value.status_code == 409 and s.get(TicketCorrectif, ticket.id).actif is False


def test_audit_numero_etat_et_cause_sans_texte_libre(parc):
    audits, ticket = parc[2], parc[3]
    a, b = preparer(parc, ["en_echec", "en_echec"])
    audits.clear()
    modifier(parc, a, etat="corrige", cause="poste_eteint", action="ZZ SECRET action")
    modifier(parc, b, etat="exception", cause="autre", motif="ZZ SECRET motif", date_revue=REVUE)
    assert [(x["target"], x["detail"]) for x in audits] == [
        (ticket.reference, f"ligne={a} etat=corrige cause=poste_eteint"),
        (ticket.reference, f"ligne={b} etat=exception cause=autre")]
    assert "SECRET" not in str(audits)


def test_remise_a_faire_efface_la_saisie(parc):
    (a,) = preparer(parc, ["en_echec"])
    modifier(parc, a, etat="exception", cause="autre", motif="ZZ", date_revue=REVUE)
    assert _refus(modifier, parc, a, etat="corrige", **TRAITE)[0] == 409   # soldee : d'abord a faire
    modifier(parc, a, etat="a_faire")
    lu = ligne(parc, a)
    assert (lu.cause, lu.action, lu.motif, lu.date_revue, lu.resultat_le, lu.technicien_account_id) == (None,) * 6


def test_compteurs_et_anonymisation_avec_exception(parc):
    s, _, _, ticket, _ = parc
    a, b, c = preparer(parc, ["en_echec", "en_echec", "corrige"])
    modifier(parc, a, etat="exception", cause="autre", motif="ZZ", date_revue=REVUE)
    modifier(parc, b, etat="non_concerne", cause="autre", motif="ZZ")
    vue = appareils.lister(s, ticket.id, GLOBAL)
    assert (vue["total"], vue["corriges"], vue["corriges_a_temps"], vue["exceptions"], vue["non_concernes"],
            vue["restants"]) == (2, 1, 1, 1, 1, 0)
    svc.anonymiser_ticket(s, s.get(type(ticket), ticket.id))
    s.commit()
    cor = s.get(TicketCorrectif, ticket.id)
    assert lignes(parc) == [] and (cor.nb_appareils, cor.nb_corriges, cor.nb_corriges_a_temps) == (2, 1, 1)
