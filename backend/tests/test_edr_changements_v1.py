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
"""GET /v1/edr/changements (lot Changements EDR, PR 8) : lecture seule, droit edr_changements_lecture, portee globale.
SQLite memoire, donnees fictives ZZ-TEST-* / DEMO-* uniquement, aucun appel reseau. ASCII strict."""
from datetime import date, datetime, timedelta
import os
import secrets

os.environ.setdefault("KIKAN_SECRET_KEY", secrets.token_urlsafe(48))
os.environ.setdefault("KIKAN_ENV", "development")

from fastapi import HTTPException  # noqa: E402
import pytest  # noqa: E402
from sqlmodel import Session, select  # noqa: E402

from app import apitoken, appsettings, confirmation_regles, edr_changements, edr_socle  # noqa: E402
from app.apitoken import ApiAuth  # noqa: E402
from app.models import (Account, ApiDelegation, ApiToken, Asset, AssetStatus, Assignment, AssignmentAsset, AuditLog, EdrDecision, EdrMachine, EdrSource,
                        EdrSuivi, Entite, Role, User, utcnow)
from app.routers import api_v1, api_v1_edr_changements  # noqa: E402,F401  (api_v1 enregistre les routes)
from app.routers.api_v1_edr_changements import get_changements_edr_v1  # noqa: E402
from app.scope import GLOBAL  # noqa: E402

from tests.test_edr_import import _creer_jeton, env_test  # noqa: F401  (fixture partagee)

CHEMIN = "/v1/edr/changements"
DROIT = "edr_changements_lecture"
ACTION = "api_edr_changements_lecture"
CHAMPS_LIGNE = {
    "genre", "categorie", "etat", "nom_hote", "numero_serie", "os_nom", "os_type", "os_version", "asset_id",
    "identifiant_interne_actuel", "candidats_asset_ids", "avant", "apres", "derniere_vue_le", "jours_absence",
    "masquee", "decision", "jusqu_au",
}


def _semer(engine) -> None:
    """Trois postes absents de Kikan, un serveur absent, un nom change sur une fiche rattachee."""
    with Session(engine) as s:
        appsettings.put(s, edr_socle.CLE_ACTIF, "1")
        appsettings.put(s, edr_socle.CLE_MODE, "csv")
        entite = Entite(code="ZZ-TEST-E", nom="ZZ-TEST-Entite")
        source = EdrSource(nom="ZZ-TEST-Source", mode="csv", derniere_lecture_le=datetime(2026, 12, 31, 6),
                           dernier_statut="ok")
        s.add(entite)
        s.add(source)
        s.flush()
        for n in (1, 2, 3):
            s.add(EdrMachine(source_id=source.id, id_edr=f"DEMO-EDR-{n}", nom_hote=f"ZZ-TEST-PC-{n}",
                             numero_serie=f"DEMO-SN-{n}", os_type="desktop", os_nom="Windows 11"))
        s.add(EdrMachine(source_id=source.id, id_edr="DEMO-EDR-SRV", nom_hote="ZZ-TEST-SRV-1",
                         numero_serie="DEMO-SN-SRV", os_type="server", os_nom="Linux Demo"))
        fiche = Asset(type="PC portable", identifiant_interne="ZZ-TEST-ANCIEN", numero_serie="DEMO-SN-R",
                      entite_id=entite.id)
        s.add(fiche)
        s.flush()
        s.add(EdrMachine(source_id=source.id, id_edr="DEMO-EDR-R", nom_hote="ZZ-TEST-NOUVEAU",
                         numero_serie="DEMO-SN-R", os_type="desktop", os_nom="Windows 11"))
        s.add(EdrSuivi(source_id=source.id, id_edr="DEMO-EDR-R", asset_id=fiche.id, nom_reference="ZZ-TEST-ANCIEN"))
        s.commit()


NOMS_SALARIES = ("DEMO-Camille", "DEMO-Attributaire", "DEMO-Sacha", "DEMO-Reconnu")


def _semer_utilisateur_different(engine) -> None:
    """La fiche rattachee est attribuee a une personne et l'EDR en observe une autre depuis neuf jours."""
    with Session(engine) as s:
        appsettings.put(s, edr_socle.CLE_SUIVRE_DERNIER_UTILISATEUR, "1")
        fiche = s.exec(select(Asset).where(Asset.identifiant_interne == "ZZ-TEST-ANCIEN")).one()
        attributaire, reconnu = (
            User(prenom=prenom, nom=nom, email=f"{prenom.lower()}@exemple.test", statut="actif",
                 entite_id=fiche.entite_id)
            for prenom, nom in (NOMS_SALARIES[:2], NOMS_SALARIES[2:])
        )
        s.add(attributaire)
        s.add(reconnu)
        s.flush()
        fiche.statut = AssetStatus.affecte
        remise = Assignment(user_id=attributaire.id, statut="en_cours")
        s.add(remise)
        s.flush()
        s.add(AssignmentAsset(assignment_id=remise.id, asset_id=fiche.id))
        suivi = s.exec(select(EdrSuivi).where(EdrSuivi.asset_id == fiche.id)).one()
        suivi.dernier_utilisateur_id = reconnu.id
        suivi.dernier_utilisateur_premiere_vue_le = utcnow() - timedelta(days=10)
        suivi.dernier_utilisateur_derniere_vue_le = utcnow() - timedelta(days=1)
        s.commit()


def _ignorer(engine, genre: str) -> None:
    with Session(engine) as s:
        masquee = next(p for p in edr_changements.calculer_changements(s, GLOBAL).propositions if p.genre == genre)
        s.add(EdrDecision(source_id=masquee.source_id, id_edr=masquee.id_edr, genre=masquee.genre,
                          empreinte=masquee.empreinte, decision="ignore"))
        s.commit()


def _lire(env, jeton: str | None, requete: str = ""):
    entetes = {"Authorization": f"Bearer {jeton}"} if jeton else {}
    return env["client"].get(CHEMIN + requete, headers=entetes)


def test_c1_memes_changements_que_l_ecran_avec_nombres(env_test):
    _semer(env_test["engine"])
    reponse = _lire(env_test, _creer_jeton(env_test["engine"], [DROIT]))
    assert reponse.status_code == 200
    corps = reponse.json()
    with Session(env_test["engine"]) as s:
        ecran = edr_changements.calculer_changements(s, GLOBAL)
    assert corps["total"] == ecran.total_propositions == 5
    assert [(p["genre"], p["nom_hote"]) for p in corps["propositions"]] == [
        (p.genre, p.nom_hote) for p in ecran.propositions]
    assert corps["compteurs_par_genre"] == ecran.compteurs_par_genre == {"nouvelle_machine": 4, "nom_change": 1}
    assert corps["compteurs_par_categorie"] == {"poste": 4, "serveur": 1}


def test_c1_pagination_sans_changer_les_nombres(env_test):
    _semer(env_test["engine"])
    jeton = _creer_jeton(env_test["engine"], [DROIT])
    tout = _lire(env_test, jeton).json()["propositions"]
    page = _lire(env_test, jeton, "?limit=2&offset=2").json()
    assert page["propositions"] == tout[2:4]
    assert (page["total"], page["limit"], page["offset"]) == (5, 2, 2)
    assert page["compteurs_par_categorie"] == {"poste": 4, "serveur": 1}
    assert _lire(env_test, jeton, "?offset=50").json()["propositions"] == []


def test_c1_filtres_et_lignes_masquees(env_test):
    _semer(env_test["engine"])
    jeton = _creer_jeton(env_test["engine"], [DROIT])
    assert _lire(env_test, jeton, "?genre=nom_change").json()["total"] == 1
    assert _lire(env_test, jeton, "?categorie=serveur").json()["total"] == 1
    _ignorer(env_test["engine"], "nom_change")
    corps = _lire(env_test, jeton).json()
    assert (corps["total"], corps["nb_masquees"]) == (4, 1)
    assert _lire(env_test, jeton, "?inclure_masquees=true").json()["total"] == 5


def test_c1_source_desactivee_liste_vide(env_test):
    corps = _lire(env_test, _creer_jeton(env_test["engine"], [DROIT])).json()
    assert corps["source_active"] is False
    assert corps["propositions"] == [] and corps["total"] == 0


@pytest.mark.parametrize("droits,globale", [
    (["assets_lecture"], True),
    (["edr_ecriture"], True),
    (["edr_propositions_lecture"], True),
    (["edr_lecture"], True),
    (["edr_lecture", "edr_ecriture"], True),
    ([DROIT], False),
])
def test_c2_refus_403_sans_rien_reveler(env_test, droits, globale):
    _semer(env_test["engine"])
    reponse = _lire(env_test, _creer_jeton(env_test["engine"], droits, globale=globale))
    assert reponse.status_code == 403
    assert "ZZ-TEST" not in reponse.text and "DEMO-" not in reponse.text
    with Session(env_test["engine"]) as s:
        assert s.exec(select(AuditLog).where(AuditLog.action == ACTION)).all() == []


def test_c2_sans_jeton_401(env_test):
    assert _lire(env_test, None).status_code == 401


@pytest.mark.parametrize("role", [Role.informatique, Role.rh, Role.lecture])
def test_c2_jeton_assistant_403_meme_avec_le_droit_ecrit(env_test, role):
    _semer(env_test["engine"])
    with Session(env_test["engine"]) as s:
        compte = Account(username="zz_test_delegant", password_hash="x", role=role, actif=True)
        s.add(compte)
        s.flush()
        jeton = ApiToken(nom="ZZ-TEST-Assistant", token_hash=secrets.token_hex(8), prefixe="zz", source="zz",
                         droits=DROIT, portee_globale=True, confirmation_requise=True,
                         expire_le=date.today() + timedelta(days=1), roles_delegants=role.value)
        s.add(jeton)
        s.flush()
        delegation = ApiDelegation(secret_hash=secrets.token_hex(16), token_id=jeton.id, account_id=compte.id,
                                   jti="zz-jti", expire_le=utcnow() + timedelta(hours=1))
        s.add(delegation)
        s.commit()
        auth = ApiAuth(token=jeton, scope=GLOBAL,
                       droits=confirmation_regles.droits_effectifs(jeton.droits, role.value, jeton.roles_delegants),
                       delegation=delegation, account=compte)
        with pytest.raises(HTTPException) as refus:
            get_changements_edr_v1(genre=None, categorie=None, inclure_masquees=False, limit=100, offset=0,
                                   auth=auth, session=s)
        assert refus.value.status_code == 403


def test_c3_lecture_tracee_sans_donnee_et_sans_autre_ecriture(env_test):
    _semer(env_test["engine"])
    modeles = (Asset, EdrMachine, EdrSuivi, EdrDecision, EdrSource)

    def photo():
        with Session(env_test["engine"]) as s:
            return [[ligne.model_dump() for ligne in s.exec(select(m).order_by(m.id)).all()] for m in modeles]

    avant = photo()
    jeton = _creer_jeton(env_test["engine"], [DROIT])
    assert _lire(env_test, jeton).status_code == 200
    assert photo() == avant
    with Session(env_test["engine"]) as s:
        traces = s.exec(select(AuditLog)).all()
    assert [t.action for t in traces] == [ACTION]
    texte = f"{traces[0].target} {traces[0].detail}"
    assert "jeton=" in texte and "lignes=5 total=5" in texte
    assert "ZZ-TEST-PC" not in texte and "DEMO-" not in texte and jeton not in texte


def test_c4_champs_rendus_exactement(env_test):
    _semer(env_test["engine"])
    corps = _lire(env_test, _creer_jeton(env_test["engine"], [DROIT])).json()
    assert corps["propositions"]
    for ligne in corps["propositions"]:
        assert set(ligne) == CHAMPS_LIGNE
    assert "rattachees" not in corps


@pytest.mark.parametrize("requete", [
    "?limit=0", "?limit=501", "?offset=-1", "?offset=1000001", "?genre=zz", "?categorie=zz", "?inclure_masquees=zz",
])
def test_c5_parametres_invalides_422(env_test, requete):
    assert _lire(env_test, _creer_jeton(env_test["engine"], [DROIT]), requete).status_code == 422


def test_c2_droit_jamais_delegable_a_un_assistant():
    assert DROIT in apitoken.DROITS
    assert all(DROIT not in droits for droits in confirmation_regles.ROLE_DROITS.values())


def test_genres_v1_liste_fermee_de_six():
    assert api_v1_edr_changements.GENRES_V1 == {
        "nouvelle_machine", "nom_change", "serie_changee", "rattachement", "serie_double", "plus_vue"}


@pytest.mark.parametrize("masquer", [False, True])
def test_genre_hors_liste_ni_ligne_ni_nombre(env_test, monkeypatch, masquer):
    """Un genre ajoute a l'ecran n'apparait pas sur /v1 tant qu'il n'est pas declare : nom_change joue ce role."""
    _semer(env_test["engine"])
    if masquer:
        _ignorer(env_test["engine"], "nom_change")
    monkeypatch.setattr(api_v1_edr_changements, "GENRES_V1", api_v1_edr_changements.GENRES_V1 - {"nom_change"})
    jeton = _creer_jeton(env_test["engine"], [DROIT])
    for requete in ("", "?inclure_masquees=true"):
        reponse = _lire(env_test, jeton, requete)
        corps = reponse.json()
        assert (corps["total"], corps["nb_masquees"]) == (4, 0)
        assert corps["compteurs_par_genre"] == {"nouvelle_machine": 4}
        assert corps["compteurs_par_categorie"] == {"poste": 3, "serveur": 1}
        assert "ZZ-TEST-ANCIEN" not in reponse.text and "ZZ-TEST-NOUVEAU" not in reponse.text


def test_genre_hors_liste_demande_en_filtre_422(env_test):
    assert _lire(env_test, _creer_jeton(env_test["engine"], [DROIT]), "?genre=utilisateur_different").status_code == 422


@pytest.mark.parametrize("masquer", [False, True])
def test_utilisateur_different_reel_ni_ligne_ni_nombre_ni_nom(env_test, masquer):
    _semer(env_test["engine"])
    jeton = _creer_jeton(env_test["engine"], [DROIT])
    requetes = ("", "?inclure_masquees=true", "?categorie=poste")
    sans_observation = [_lire(env_test, jeton, r).json() for r in requetes]
    _semer_utilisateur_different(env_test["engine"])
    if masquer:
        _ignorer(env_test["engine"], "utilisateur_different")
    with Session(env_test["engine"]) as s:
        ecran = edr_changements.calculer_changements(s, GLOBAL, inclure_masquees=True)
    proposition = next(p for p in ecran.propositions if p.genre == "utilisateur_different")
    assert (proposition.masquee, ecran.nb_masquees) == (masquer, int(masquer))
    assert proposition.utilisateur_reconnu_nom == "DEMO-Sacha DEMO-Reconnu"
    assert proposition.attributaire_actuel_nom == "DEMO-Camille DEMO-Attributaire"
    for requete, attendu in zip(requetes, sans_observation):
        reponse = _lire(env_test, jeton, requete)
        assert reponse.json() == attendu
        assert not any(nom in reponse.text for nom in NOMS_SALARIES)
    assert _lire(env_test, jeton, "?genre=utilisateur_different").status_code == 422
