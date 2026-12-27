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
"""Etape 4 du lot T2 : appareils d'un ticket de correctif (ajout, pilote, deploiement general, portee, anonymisation).
SQLite memoire, donnees fictives uniquement. ASCII strict.
"""
import os
import secrets
from datetime import date, datetime, timedelta

os.environ.setdefault("KIKAN_SECRET_KEY", secrets.token_urlsafe(48))
os.environ.setdefault("KIKAN_ENV", "development")

import pytest  # noqa: E402
from fastapi import HTTPException  # noqa: E402
from sqlmodel import select  # noqa: E402

from app import correctifs, correctifs_appareils as appareils, tickets as svc  # noqa: E402
from app.docname import jour_local  # noqa: E402
from app.models import Asset, Entite, TicketCorrectif, TicketCorrectifAppareil  # noqa: E402
from app.routers.correctifs_appareils import get_appareils  # noqa: E402
from app.scope import GLOBAL, Scope  # noqa: E402
from tests.test_correctifs_nature_delais import doubler_file_du_correctif, session_db as base_correctifs  # noqa: E402,F401

OUVERTURE = datetime(2026, 12, 18, 10, 0, 0)
JOUR = date(2026, 12, 20)


@pytest.fixture()
def parc(base_correctifs, monkeypatch):  # noqa: F811
    s, acc, audits = base_correctifs
    monkeypatch.setattr(svc, "utcnow", lambda: OUVERTURE)
    monkeypatch.setattr(appareils, "jour_local", lambda instant=None: jour_local(instant) if instant else JOUR)
    doubler_file_du_correctif(monkeypatch, correctifs, svc.audit)
    s.add(Entite(id=1, nom="ZZ A", code="ZZA"))
    s.add(Entite(id=2, nom="ZZ B", code="ZZB"))
    actifs = [Asset(identifiant_interne=f"DEMO-PC-{n:02d}", numero_serie=f"ZZSN{n:03d}", type="Ordinateur", entite_id=1)
              for n in range(1, 25)]
    actifs.append(Asset(identifiant_interne="DEMO-AUTRE", entite_id=2))
    for actif in actifs:
        s.add(actif)
    s.commit()
    ticket = svc.creer_ticket(s, acc, nature_code="correctif_securite", titre="ZZ Faille")
    audits.clear()
    return s, acc, audits, ticket, [a.id for a in actifs]


def ajouter(parc, **demande):
    s, acc, _, ticket, _ = parc
    scope = demande.pop("scope", GLOBAL)
    resultat, traces = appareils.ajouter(s, acc, ticket.id, scope=scope, **demande)
    correctifs.tracer(s, acc.username, traces)
    s.commit()
    return resultat


def deployer(parc, echecs=(), attendus=None, jour=JOUR, outil="ZZ Outil", scope=GLOBAL):
    s, acc, _, ticket, _ = parc
    if attendus is None:
        attendus = len([l for l in lignes(parc) if l.etat == "a_faire" and l.id not in echecs])
    resultat, traces = appareils.deployer(s, acc, ticket.id, scope=scope, echecs=list(echecs), date_deploiement=jour,
                                          outil=outil, corriges_attendus=attendus)
    correctifs.tracer(s, acc.username, traces)
    s.commit()
    return resultat


def modifier(parc, ligne_id, scope=GLOBAL, **champs):
    s, acc, _, ticket, _ = parc
    resultat, traces = appareils.modifier_ligne(s, acc, ticket.id, ligne_id, scope=scope, **champs)
    correctifs.tracer(s, acc.username, traces)
    s.commit()
    return resultat


def lignes(parc):
    s, _, _, ticket, _ = parc
    return list(s.exec(select(TicketCorrectifAppareil).where(TicketCorrectifAppareil.ticket_id == ticket.id)
                       .order_by(TicketCorrectifAppareil.id)).all())


def _refus(appel, *args, **kwargs):
    with pytest.raises(HTTPException) as exc:
        appel(*args, **kwargs)
    parc_s = args[0][0]
    parc_s.rollback()
    return exc.value.status_code, str(exc.value.detail)


def test_ajout_par_ids_identifiants_colles_et_ligne_libre(parc):
    s, _, audits, ticket, ids = parc
    assert ajouter(parc, asset_ids=[ids[0]], pilote=True)["ajoutes"] == 1
    resultat = ajouter(parc, identifiants="demo-pc-02, zzsn003\nDEMO-PC-01;DEMO-PC-02")
    assert (resultat["ajoutes"], resultat["deja_presents"]) == (2, 1)
    assert ajouter(parc, libelle="  Serveur DEMO-SRV  ")["ajoutes"] == 1
    assert ajouter(parc, libelle="serveur demo-srv")["deja_presents"] == 1
    lus = appareils.lister(s, ticket.id, GLOBAL)
    assert [(l["asset_id"], l["libelle"], l["pilote"], l["etat"]) for l in lus["appareils"]] == [
        (ids[0], None, True, "a_faire"), (ids[1], None, False, "a_faire"), (ids[2], None, False, "a_faire"),
        (None, "Serveur DEMO-SRV", False, "a_faire")]
    assert lus["appareils"][0]["materiel"]["identifiant_interne"] == "DEMO-PC-01"
    assert (lus["total"], lus["a_faire"], lus["pilotes"]) == (4, 4, 1)
    traces = [a for a in audits if a["action"] == "ticket_correctif_appareils_ajout"]
    assert traces and all(a["target"] == ticket.reference and a["detail"].startswith("lignes=") for a in traces)
    assert "DEMO" not in str(audits) and "ZZSN" not in str(audits) and "serveur" not in str(audits).lower()


def test_aucune_colonne_de_salarie_sur_les_lignes():
    assert {c.name for c in TicketCorrectifAppareil.__table__.columns} == {
        "id", "ticket_id", "asset_id", "libelle", "pilote", "etat", "technicien_account_id", "resultat_le",
        "relance_le", "cause", "action", "motif", "date_revue", "antecedent"}


@pytest.mark.parametrize("demande, attendu", [
    ({"identifiants": "DEMO-PC-01, ZZ-INCONNU"}, "ZZ-INCONNU"),
    ({"asset_ids": [1, 999999]}, "999999"),
    ({}, "Aucun appareil"),
    ({"libelle": "a\x00"}, "nul"),
    ({"identifiants": " \n , "}, "Aucun appareil"),
])
def test_ajout_refuse_sans_rien_modifier(parc, demande, attendu):
    code, detail = _refus(ajouter, parc, **demande)
    assert code == 422 and attendu in detail
    assert lignes(parc) == []


def test_identifiant_interne_l_emporte_sur_un_numero_de_serie(parc):
    s, ids = parc[0], parc[4]
    s.add(Asset(identifiant_interne="ZZSN001", entite_id=1))
    s.commit()
    ajouter(parc, identifiants="zzsn001")
    assert [l.asset_id for l in lignes(parc)] != [ids[0]] and len(lignes(parc)) == 1


def test_deploiement_24_appareils_5_echecs(parc):
    s, acc, audits, ticket, ids = parc
    ajouter(parc, asset_ids=ids[:24])
    echecs = [l.id for l in lignes(parc)[:5]]
    resultat = deployer(parc, echecs=echecs)
    assert (resultat["corriges"], resultat["en_echec"]) == (19, 5)
    for ligne in lignes(parc):
        attendu = "en_echec" if ligne.id in echecs else "corrige"
        assert (ligne.etat, ligne.resultat_le, ligne.technicien_account_id) == (attendu, JOUR, acc.id)
    assert s.get(TicketCorrectif, ticket.id).outil == "ZZ Outil"
    trace = [a for a in audits if a["action"] == "ticket_correctif_deploiement"][0]
    assert trace["detail"] == f"date=2026-12-20 corriges=19 echecs={','.join(str(i) for i in echecs)}"


def test_pilote_en_echec_reste_dans_la_file_et_le_deploiement_passe(parc):
    ids = parc[4]
    ajouter(parc, asset_ids=ids[:2], pilote=True)
    ajouter(parc, asset_ids=ids[2:4])
    pilote_ko, pilote_ok = [l.id for l in lignes(parc)[:2]]
    modifier(parc, pilote_ko, etat="en_echec")
    modifier(parc, pilote_ok, etat="corrige")
    assert deployer(parc)["corriges"] == 2
    assert [l.etat for l in lignes(parc)] == ["en_echec", "corrige", "corrige", "corrige"]


def test_regression_et_exception_restent_apres_deploiement(parc):
    s, ids = parc[0], parc[4]
    ajouter(parc, asset_ids=ids[:3])
    regression, exception, _ = lignes(parc)
    regression.etat, exception.etat = "regression", "exception"
    s.add(regression)
    s.add(exception)
    s.commit()
    assert deployer(parc)["corriges"] == 1
    assert [l.etat for l in lignes(parc)] == ["regression", "exception", "corrige"]
    assert _refus(modifier, parc, lignes(parc)[0].id, etat="corrige")[0] == 422   # cause et action exigees
    assert _refus(modifier, parc, lignes(parc)[1].id, etat="corrige")[0] == 409   # soldee : d'abord a faire


def test_liste_bornes_de_la_date_dans_le_fuseau_de_l_organisation(parc, monkeypatch):
    s, ticket = parc[0], parc[3]
    monkeypatch.setenv("KIKAN_TIMEZONE", "Pacific/Noumea")
    monkeypatch.setattr(appareils, "jour_local", jour_local)   # jour reel du fuseau, pas le jour fige
    ticket.cree_le = OUVERTURE.replace(hour=14)   # le 18 a Paris, deja le 19 a Noumea
    s.add(ticket)
    s.commit()
    vue = get_appareils(ticket.id, session=s, scope=GLOBAL)
    assert (vue["deploiement_min"], vue["deploiement_max"]) == (date(2026, 12, 19), jour_local())


def test_deploiement_refuse_sans_rien_modifier(parc):
    ids = parc[4]
    assert _refus(deployer, parc, attendus=0)[0] == 422   # aucun appareil
    ajouter(parc, asset_ids=ids[:3])
    for kwargs, code in (({"attendus": 2}, 409), ({"echecs": [999999]}, 422), ({"jour": JOUR + timedelta(days=1)}, 422),
                         ({"outil": "  "}, 422)):
        assert _refus(deployer, parc, **kwargs)[0] == code, kwargs
    assert [l.etat for l in lignes(parc)] == ["a_faire"] * 3


def test_resultat_ligne_a_ligne_et_retrait(parc):
    s, acc, _, ticket, ids = parc
    ajouter(parc, asset_ids=ids[:1])
    ligne = lignes(parc)[0].id
    modifier(parc, ligne, etat="en_echec")
    assert _refus(modifier, parc, ligne, etat="corrige")[0] == 422   # sorti de la file : cause et action
    modifier(parc, ligne, etat="a_faire")
    assert (lignes(parc)[0].resultat_le, lignes(parc)[0].technicien_account_id) == (None, None)
    modifier(parc, ligne, pilote=True)
    assert lignes(parc)[0].pilote is True
    assert _refus(modifier, parc, ligne, etat="a_la_main")[0] == 409   # rien a prendre en charge sur un appareil a faire
    assert _refus(modifier, parc, 999999, pilote=False)[0] == 404
    ajouter(parc, libelle="ZZ saisie par erreur")   # la premiere a echoue : elle ne se retire plus
    erreur = lignes(parc)[1].id
    _, traces = appareils.retirer_ligne(s, acc, ticket.id, erreur, scope=GLOBAL)
    s.commit()
    assert [x.id for x in lignes(parc)] == [ligne]
    assert traces == [("ticket_correctif_appareil_retrait", ticket.reference, f"ligne={erreur}")]


def test_ticket_ferme_ou_sorti_du_suivi(parc):
    s, acc, _, ticket, ids = parc
    ajouter(parc, asset_ids=ids[:5])
    svc.modifier_ticket(s, acc, ticket.id, nature_code="incident_logiciel")
    with pytest.raises(HTTPException) as exc:
        appareils.lister(s, ticket.id, GLOBAL)
    assert exc.value.status_code == 404 and len(lignes(parc)) == 5
    svc.modifier_ticket(s, acc, ticket.id, nature_code="correctif_securite")
    assert appareils.lister(s, ticket.id, GLOBAL)["total"] == 5
    ticket = s.get(type(ticket), ticket.id)
    ticket.statut = "ferme"
    s.add(ticket)
    s.commit()
    assert appareils.lister(s, ticket.id, GLOBAL)["total"] == 5
    assert _refus(ajouter, parc, libelle="ZZ tardif")[0] == 409
    assert _refus(deployer, parc)[0] == 409


def test_portee_limitee_ne_voit_ni_ne_touche_les_autres_entites(parc):
    s, _, _, ticket, ids = parc
    limite = Scope(globale=False, ids=frozenset({1}))
    ajouter(parc, asset_ids=[ids[0], ids[24]])
    assert [l["asset_id"] for l in appareils.lister(s, ticket.id, limite)["appareils"]] == [ids[0]]
    autre = lignes(parc)[1].id
    for demande in ({"asset_ids": [ids[24]]}, {"identifiants": "DEMO-AUTRE"}):
        assert _refus(ajouter, parc, scope=limite, **demande)[0] == 422
    assert _refus(modifier, parc, autre, scope=limite, pilote=True)[0] == 404
    assert _refus(deployer, parc, echecs=[autre], attendus=1, scope=limite)[0] == 422
    assert deployer(parc, attendus=1, scope=limite)["corriges"] == 1
    assert [l.etat for l in lignes(parc)] == ["corrige", "a_faire"]


def test_anonymisation_efface_les_lignes_et_garde_les_nombres(parc):
    s, acc, _, ticket, ids = parc
    ajouter(parc, asset_ids=ids[:4])
    ajouter(parc, libelle="ZZ Serveur")
    deployer(parc, echecs=[lignes(parc)[0].id])
    exclu, tardif = lignes(parc)[1], lignes(parc)[2]
    exclu.etat = "non_concerne"
    tardif.resultat_le = date(2027, 3, 1)
    s.add(exclu)
    s.add(tardif)
    s.commit()
    svc.anonymiser_ticket(s, s.get(type(ticket), ticket.id))
    s.commit()
    cor = s.get(TicketCorrectif, ticket.id)
    assert lignes(parc) == []
    assert (cor.nb_appareils, cor.nb_corriges, cor.nb_corriges_a_temps, cor.outil) == (4, 3, 2, None)


def test_plafond_d_appareils_par_ticket(parc):
    s, _, _, ticket, ids = parc
    s.add_all([TicketCorrectifAppareil(ticket_id=ticket.id, libelle=f"ZZ L{n}") for n in range(appareils.TICKET_MAX - 1)])
    s.commit()
    code, detail = _refus(ajouter, parc, asset_ids=ids[:2])
    assert code == 422 and str(appareils.TICKET_MAX) in detail and len(lignes(parc)) == appareils.TICKET_MAX - 1
    assert ajouter(parc, asset_ids=ids[:1])["ajoutes"] == 1


def test_date_de_deploiement_pas_avant_l_ouverture_du_ticket(parc):
    ajouter(parc, libelle="ZZ Serveur")
    for jour in (date(1, 1, 1), OUVERTURE.date() - timedelta(days=1)):
        assert _refus(deployer, parc, jour=jour)[0] == 422
    assert [l.etat for l in lignes(parc)] == ["a_faire"]
    assert deployer(parc, jour=OUVERTURE.date())["corriges"] == 1


def test_deploiement_echecs_colles(parc):
    s, acc, _, ticket, ids = parc
    ajouter(parc, asset_ids=ids[:4])
    ajouter(parc, libelle="ZZ Serveur")

    def coller(texte, attendus):
        resultat, _ = appareils.deployer(s, acc, ticket.id, scope=GLOBAL, echecs=[], echecs_identifiants=texte,
                                         date_deploiement=JOUR, outil="ZZ Outil", corriges_attendus=attendus)
        s.commit()
        return resultat

    code, detail = _refus(deployer_colle, parc, "DEMO-PC-01, ZZ-INCONNU")
    assert code == 422 and "ZZ-INCONNU" in detail and [l.etat for l in lignes(parc)] == ["a_faire"] * 5
    rendu = coller("demo-pc-01\nZZSN002; zz serveur", 2)
    assert (rendu["corriges"], rendu["en_echec"]) == (2, 3)
    assert [l.etat for l in lignes(parc)] == ["en_echec", "en_echec", "corrige", "corrige", "en_echec"]


def test_refuser_reformes_voie_edr_sans_toucher_ajout_manuel(parc):
    from app.models import AssetStatus

    s, acc, _, ticket, ids = parc
    actif_reforme = s.get(Asset, ids[0])
    actif_reforme.statut = AssetStatus.reforme
    s.add(actif_reforme)
    s.commit()

    # Voie EDR (refuser_reformes=True) : refuse en MaterielInconnu (422), 0 ligne ecrite
    with pytest.raises(appareils.MaterielInconnu) as exc:
        appareils.ajouter(s, acc, ticket.id, scope=GLOBAL, asset_ids=[ids[0]], refuser_reformes=True)
    assert exc.value.status_code == 422
    assert "Mat\u00e9riel inconnu" in str(exc.value.detail)
    s.rollback()
    assert lignes(parc) == []

    # Ajout manuel / v1 (refuser_reformes=False par defaut) : reste accepte
    res, _ = appareils.ajouter(s, acc, ticket.id, scope=GLOBAL, asset_ids=[ids[0]])
    s.commit()
    assert res["ajoutes"] == 1
    assert [l.asset_id for l in lignes(parc)] == [ids[0]]


def test_clic_assistant_entite_changee_entre_carte_et_verrou_et_reforme_conserve(parc):
    from app import arrivees, correctifs_appareils_api as api_cor
    from app.models import AssetStatus

    s, acc, _, ticket, ids = parc
    scope_a = Scope(False, frozenset({1}))
    ticket.entite_id = 1
    s.add(ticket)
    s.commit()

    # Simulation de la carte quand le materiel ids[0] est dans l'entite 1
    contenu, _, a_ajouter = api_cor.simuler_ajout(
        s,
        ticket.id,
        {"asset_ids": [ids[0]], "identifiants": None, "libelle": None, "pilote": False},
        scope_a,
    )
    assert a_ajouter is True
    s.rollback()

    # Entre la carte et le verrou du clic : le materiel passe dans l'entite 2 (hors portee)
    actif = s.get(Asset, ids[0])
    actif.entite_id = 2
    s.add(actif)
    s.commit()

    # retenir_materiels relit l'entite sous verrou et leve MaterielInconnu (hors_perimetre=True)
    with pytest.raises(appareils.MaterielInconnu) as exc_verrou:
        appareils.retenir_materiels(s, [ids[0]], scope_a)
    assert exc_verrou.value.hors_perimetre is True
    s.rollback()

    # Le clic de l'assistant refuse en 404 et n'ecrit aucune ligne
    with pytest.raises(arrivees.Refus) as exc_clic:
        api_cor.ecrire(s, api_cor.AJOUT, contenu, scope_a, acc)
    assert exc_clic.value.code == 404
    s.rollback()
    assert lignes(parc) == []

    # Retour dans l'entite 1 et statut reforme : le clic assistant garde son comportement actuel (accepte)
    actif = s.get(Asset, ids[0])
    actif.entite_id = 1
    actif.statut = AssetStatus.reforme
    s.add(actif)
    s.commit()

    res_clic = api_cor.ecrire(s, api_cor.AJOUT, contenu, scope_a, acc)
    s.commit()
    assert res_clic["id"] == ticket.id
    assert [l.asset_id for l in lignes(parc)] == [ids[0]]


def deployer_colle(parc, texte):
    s, acc, _, ticket, _ = parc
    return appareils.deployer(s, acc, ticket.id, scope=GLOBAL, echecs=[], echecs_identifiants=texte, date_deploiement=JOUR,
                              outil="ZZ Outil", corriges_attendus=4)
