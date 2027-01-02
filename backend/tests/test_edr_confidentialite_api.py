# Kikan - suivi des actifs et remise de materiel signee
# Copyright (C) 2026 Gabriel Chollet
# Developpe avec l'assistance d'une IA (Gemini).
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
"""Confidentialite EDR dans l'API /v1 : comptes_ignores omis sur /v1 et edr_changements_lecture reserve aux outils.

Couvre les 6 criteres du lot fix/edr-confidentialite-api.
SQLite memoire, donnees fictives ZZ-TEST-* / zz.test.* uniquement, aucun appel reseau. ASCII strict.
"""
from datetime import date, timedelta
import os
import secrets

os.environ.setdefault("KIKAN_SECRET_KEY", secrets.token_urlsafe(48))
os.environ.setdefault("KIKAN_ENV", "development")

import pytest  # noqa: E402
from sqlmodel import Session, select  # noqa: E402

from app import apitoken, confirmation_regles, edr_socle  # noqa: E402
from app.models import Account, ApiDelegation, ApiToken, Role, utcnow  # noqa: E402
from app.routers import api_v1_edr_changements, integrations  # noqa: E402,F401
from tests.test_edr_import import _creer_jeton, env_test  # noqa: F401


COMPTE_FICTIF = "zz.test.camille"
COMPTE_FICTIF_2 = "zz.test.sacha"


@pytest.fixture()
def env_complet(env_test):
    """Etend env_test avec le routeur interne /integrations pour tester la creation et conversion de jetons."""
    env_test["app"].include_router(integrations.router)
    return env_test


def _ajouter_compte_ignore(engine, motif: str = COMPTE_FICTIF) -> list[str]:
    with Session(engine) as s:
        courant = edr_socle.lire_reglages(s)["comptes_ignores"]
        nouveau = sorted(set(courant) | {motif})
        edr_socle.enregistrer_reglages(s, {"comptes_ignores": nouveau})
        s.commit()
        return edr_socle.lire_reglages(s)["comptes_ignores"]


def test_c1_get_v1_edr_reglages_omet_comptes_ignores(env_complet):
    _ajouter_compte_ignore(env_complet["engine"])
    tok = _creer_jeton(env_complet["engine"], ["edr_lecture"])

    rep = env_complet["client"].get("/v1/edr/reglages", headers={"Authorization": f"Bearer {tok}"})
    assert rep.status_code == 200
    corps = rep.json()
    assert "comptes_ignores" not in corps
    assert COMPTE_FICTIF not in rep.text
    assert "conservation_jours" in corps


def test_c2_put_v1_edr_reglages_omet_comptes_ignores_et_preserve_liste(env_complet):
    attendus = _ajouter_compte_ignore(env_complet["engine"])
    tok = _creer_jeton(env_complet["engine"], ["edr_ecriture"])
    entetes = {"Authorization": f"Bearer {tok}"}

    # Simulation sans comptes_ignores
    rep_dry = env_complet["client"].put(
        "/v1/edr/reglages?dry_run=true",
        headers=entetes,
        json={"conservation_jours": 60},
    )
    assert rep_dry.status_code == 200
    corps_dry = rep_dry.json()
    assert corps_dry["simulation"] is True
    assert "comptes_ignores" not in corps_dry
    assert COMPTE_FICTIF not in rep_dry.text

    # Ecriture reelle sans comptes_ignores : liste inchangee en base, absente de la reponse
    rep_put = env_complet["client"].put(
        "/v1/edr/reglages",
        headers=entetes,
        json={"conservation_jours": 60},
    )
    assert rep_put.status_code == 200
    corps_put = rep_put.json()
    assert corps_put["simulation"] is False
    assert corps_put["conservation_jours"] == 60
    assert "comptes_ignores" not in corps_put
    assert COMPTE_FICTIF not in rep_put.text
    with Session(env_complet["engine"]) as s:
        assert edr_socle.lire_reglages(s)["comptes_ignores"] == attendus

    # Ecriture reelle AVEC comptes_ignores : acceptee en entree, mise a jour en base, toujours absente en sortie
    nouvelle_liste = sorted(set(attendus) | {COMPTE_FICTIF_2})
    rep_maj = env_complet["client"].put(
        "/v1/edr/reglages",
        headers=entetes,
        json={"comptes_ignores": nouvelle_liste},
    )
    assert rep_maj.status_code == 200
    assert "comptes_ignores" not in rep_maj.json()
    assert COMPTE_FICTIF not in rep_maj.text
    assert COMPTE_FICTIF_2 not in rep_maj.text
    with Session(env_complet["engine"]) as s:
        assert edr_socle.lire_reglages(s)["comptes_ignores"] == nouvelle_liste


def test_c3_ecran_admin_lit_et_modifie_comptes_ignores(env_complet):
    _ajouter_compte_ignore(env_complet["engine"])

    rep_get = env_complet["client"].get("/edr/reglages")
    assert rep_get.status_code == 200
    assert COMPTE_FICTIF in rep_get.json()["comptes_ignores"]

    nouvelle_liste = [COMPTE_FICTIF, COMPTE_FICTIF_2]
    rep_put = env_complet["client"].put("/edr/reglages", json={"comptes_ignores": nouvelle_liste})
    assert rep_put.status_code == 200
    assert sorted(rep_put.json()["comptes_ignores"]) == sorted(nouvelle_liste)

    rep_rel = env_complet["client"].get("/edr/reglages")
    assert rep_rel.status_code == 200
    assert sorted(rep_rel.json()["comptes_ignores"]) == sorted(nouvelle_liste)


def test_c4_assistant_avec_edr_changements_lecture_refuse_422_creation_et_conversion(env_complet):
    assert "edr_changements_lecture" in confirmation_regles.DROITS_RESERVES_OUTIL

    # 1. Creation directe d'un jeton assistant avec edr_changements_lecture -> 422, rien en base
    rep_crea = env_complet["client"].post(
        "/integrations/tokens",
        json={
            "nom": "ZZ-TEST-Assistant-EDR",
            "source": "zz-test",
            "droits": ["assets_lecture", "edr_changements_lecture"],
            "portee_globale": True,
            "mode_strict": True,
            "usage": "assistant",
            "roles_delegants": ["informatique"],
        },
    )
    assert rep_crea.status_code == 422
    assert "edr_changements_lecture" in rep_crea.text
    with Session(env_complet["engine"]) as s:
        assert s.exec(select(ApiToken)).all() == []

    # 2. Creation d'un jeton outil avec ce droit (permis), puis tentative de conversion en assistant -> 422
    rep_outil = env_complet["client"].post(
        "/integrations/tokens",
        json={
            "nom": "ZZ-TEST-Outil-EDR",
            "source": "zz-test",
            "droits": ["assets_lecture", "edr_changements_lecture"],
            "portee_globale": True,
            "mode_strict": True,
            "usage": "outil",
            "roles_delegants": [],
        },
    )
    assert rep_outil.status_code == 201
    token_id = rep_outil.json()["id"]

    rep_conv = env_complet["client"].put(
        f"/integrations/tokens/{token_id}/usage",
        json={"usage": "assistant", "roles_delegants": ["informatique"]},
    )
    assert rep_conv.status_code == 422
    assert "edr_changements_lecture" in rep_conv.text
    with Session(env_complet["engine"]) as s:
        jeton = s.get(ApiToken, token_id)
        assert jeton is not None
        assert jeton.confirmation_requise is False


def test_c5_jeton_assistant_legacy_garde_autres_droits_et_403_changements(env_complet):
    brut_jeton = apitoken.new_token()
    brut_delegation = "kdg_" + secrets.token_urlsafe(24)
    with Session(env_complet["engine"]) as s:
        compte = Account(
            username="zz-test-delegant",
            password_hash="x",
            role=Role.informatique,
            actif=True,
            portee_globale=True,
        )
        s.add(compte)
        s.flush()
        jeton = ApiToken(
            nom="ZZ-TEST-Assistant-Legacy",
            token_hash=apitoken.digest(brut_jeton),
            prefixe=brut_jeton[:8],
            source="zz-test",
            droits="assets_lecture,edr_changements_lecture",
            portee_globale=True,
            mode_strict=True,
            expire_le=date.today() + timedelta(days=30),
            actif=True,
            confirmation_requise=True,
            roles_delegants="informatique",
        )
        s.add(jeton)
        s.flush()
        delegation = ApiDelegation(
            secret_hash=apitoken.digest(brut_delegation),
            token_id=jeton.id,
            account_id=compte.id,
            jti="zz-test-jti",
            token_epoch=compte.token_epoch,
            expire_le=utcnow() + timedelta(minutes=20),
        )
        s.add(delegation)
        s.commit()

    # Jeton toujours lisible dans la liste interne
    rep_liste = env_complet["client"].get("/integrations/tokens")
    assert rep_liste.status_code == 200
    assert any(j["nom"] == "ZZ-TEST-Assistant-Legacy" for j in rep_liste.json())

    # Ses autres droits fonctionnent (/v1/me) et edr_changements_lecture n'est pas effectif
    entetes = {
        "Authorization": f"Bearer {brut_jeton}",
        "X-Kikan-Delegation": brut_delegation,
    }
    rep_me = env_complet["client"].get("/v1/me", headers=entetes)
    assert rep_me.status_code == 200
    droits_me = rep_me.json()["droits"]
    assert "assets_lecture" in droits_me
    assert "edr_changements_lecture" not in droits_me

    # La route des changements repond 403 comme aujourd'hui
    rep_chg = env_complet["client"].get("/v1/edr/changements", headers=entetes)
    assert rep_chg.status_code == 403


def test_c6_jeton_sans_droit_edr_refuse_403_sur_reglages(env_complet):
    _ajouter_compte_ignore(env_complet["engine"])
    tok_sans = _creer_jeton(env_complet["engine"], ["assets_lecture"])
    tok_restreint = _creer_jeton(env_complet["engine"], ["edr_lecture"], globale=False)
    tok_lecture = _creer_jeton(env_complet["engine"], ["edr_lecture"])

    for tok in (tok_sans, tok_restreint):
        rep = env_complet["client"].get("/v1/edr/reglages", headers={"Authorization": f"Bearer {tok}"})
        assert rep.status_code == 403
        assert "comptes_ignores" not in rep.text
        assert COMPTE_FICTIF not in rep.text

    rep_put = env_complet["client"].put(
        "/v1/edr/reglages",
        headers={"Authorization": f"Bearer {tok_lecture}"},
        json={"conservation_jours": 60},
    )
    assert rep_put.status_code == 403
    assert COMPTE_FICTIF not in rep_put.text
