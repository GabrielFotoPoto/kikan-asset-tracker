# Kikan - suivi des actifs et remise de materiel signee
# Copyright (C) 2026 Gabriel Chollet
# Developpe avec l'assistance d'une IA (Gemini, Google).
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

"""Tests unitaires de PATCH /v1/materiel/{asset_id} (droit materiel_correction, issue #758 ligne 4)."""
from datetime import date, datetime, timedelta
import os
import secrets

from pydantic import ValidationError
import pytest
from sqlalchemy import event
from sqlmodel import Session, SQLModel, create_engine

os.environ.setdefault("KIKAN_SECRET_KEY", secrets.token_urlsafe(48))

from app import apitoken, confirmation_regles as r, confirmations
from app.audit import JournalOccupe
from app.models import Account, ApiDelegation, ApiToken, Asset, AssetStatus, AssetType, Confirmation, Role, utcnow
from app.routers import api_v1


def test_droit_materiel_correction_reserve_assistant_informatique():
    assert "materiel_correction" in apitoken.DROITS
    assert "materiel_correction" in r.ROLE_DROITS["informatique"]
    assert "materiel_correction" not in r.ROLE_DROITS["rh"]
    assert "materiel_correction" not in r.ROLE_DROITS["lecture"]
    assert "materiel_correction" in r.DROITS_RESERVES_ASSISTANT
    assert "materiel_correction" not in r.droits_outil_effectifs("assets_ecriture,materiel_correction")
    assert r.CONFIRMABLES[("PATCH", "/v1/materiel/{asset_id}")] == "materiel_correction"
    assert r.DROIT_ECRITURE["materiel_correction"] == "materiel_correction"
    assert r.operation_de("materiel_correction", "modifie") == "materiel_correction.modifier"
    assert r.cible_de("materiel_correction", {"asset_id": 42}) == "materiel/42"
    assert r.action_clic("materiel_correction") == "api_materiel_correction"


def test_contrat_v1_version_1_87_0():
    assert api_v1.API_V1_VERSION == "1.87.0"


def test_schema_correction_materiel_in_champs_autorises_et_refuses():
    valide = api_v1.CorrectionMaterielIn(
        type="PC portable",
        marque="Dell",
        modele="Latitude 5450",
        numero_serie="ZZ-TEST-SN01",
        identifiant_interne="ZZ-TEST-042",
        date_achat=date(2026, 1, 15),
        fin_garantie=date(2029, 1, 15),
        entite_code="ENT1",
        statut="stock",
    )
    assert valide.statut == "stock"
    assert valide.modele == "Latitude 5450"

    # Champ notes exclu (section 7), echeance/source/id_externe et champs inconnus refuses (422)
    for interdit in (
        {"notes": "note interdite"},
        {"echeance_renouvellement": "2028-01-01"},
        {"source": "manuel"},
        {"id_externe": "EXT-1"},
        {"inconnu": "x"},
    ):
        with pytest.raises(ValidationError):
            api_v1.CorrectionMaterielIn(**interdit)

    # Statuts autres que stock refuses au schema (422)
    for statut_interdit in ("reforme", "affecte", "rendu", "non_restitue"):
        with pytest.raises(ValidationError):
            api_v1.CorrectionMaterielIn(statut=statut_interdit)


def test_recapitulatif_materiel_correction_avant_apres_sans_notes():
    contenu = {"asset_id": 42, "modele": "Latitude 5450", "marque": None, "statut": "stock"}
    # Cote assistant (avant=None) : seulement les champs envoyes, jamais les valeurs actuelles
    recap_assistant = r.recapitulatif("materiel_correction.modifier", contenu)
    assert [l["champ"] for l in recap_assistant] == ["asset_id", "marque", "modele", "statut"]
    assert all("avant" not in l for l in recap_assistant)
    assert all(l["champ"] != "notes" for l in recap_assistant)

    # Cote carte (avant fourni) : avant -> apres, null efface, rendu -> stock, notes absent
    avant = {
        "type": "PC portable",
        "marque": "Dell",
        "modele": "Latitude 5440",
        "numero_serie": "ZZ-TEST-SN01",
        "identifiant_interne": "ZZ-TEST-042",
        "entite_code": "ENT1",
        "date_achat": "2025-01-10",
        "fin_garantie": None,
        "statut": "rendu",
    }
    recap_carte = r.recapitulatif("materiel_correction.modifier", contenu, avant=avant)
    par_champ = {l["champ"]: l for l in recap_carte}
    assert "notes" not in par_champ
    assert par_champ["asset_id"] == {"champ": "asset_id", "libelle": "Num\u00e9ro du mat\u00e9riel", "valeur": "42", "avant": "42"}
    assert par_champ["modele"] == {"champ": "modele", "libelle": "Mod\u00e8le", "valeur": "Latitude 5450", "avant": "Latitude 5440"}
    assert par_champ["marque"] == {"champ": "marque", "libelle": "Marque", "valeur": None, "avant": "Dell"}
    assert par_champ["statut"] == {"champ": "statut", "libelle": "Statut", "valeur": "stock", "avant": "rendu"}
    assert par_champ["numero_serie"] == {
        "champ": "numero_serie", "libelle": "Num\u00e9ro de s\u00e9rie", "valeur": "ZZ-TEST-SN01", "avant": "ZZ-TEST-SN01",
    }

    # Non-fuite cote assistant : aucune valeur existante (avant) n'apparait dans le recapitulatif sans avant
    brut_assistant = str(recap_assistant)
    for secret_existant in ("Latitude 5440", "ZZ-TEST-SN01", "ZZ-TEST-042", "ENT1", "2025-01-10", "rendu", "Dell"):
        assert secret_existant not in brut_assistant


def test_etat_materiel_couvre_tous_les_champs_dont_notes():
    from app import materiel_correction_api

    a = Asset(
        id=1, type="PC portable", marque="Dell", modele="5440",
        numero_serie="ZZ-TEST-1", identifiant_interne="ZZ-TEST-ID1",
        statut=AssetStatus.stock, notes="note initiale",
    )
    e1 = materiel_correction_api.etat_materiel(a)
    a.notes = "note modifiee"
    e2 = materiel_correction_api.etat_materiel(a)
    assert e1 != e2
    assert "note" not in e1 and "note" not in e2


def test_503_journal_occupe_annule_ecriture_et_garde_carte_en_attente(monkeypatch):
    engine = create_engine("sqlite:///:memory:")

    @event.listens_for(engine, "connect")
    def _sqlite_connect(dbapi_conn, _rec):
        dbapi_conn.isolation_level = None

    @event.listens_for(engine, "begin")
    def _sqlite_begin(conn):
        conn.exec_driver_sql("BEGIN")

    SQLModel.metadata.create_all(engine)
    maintenant = utcnow()
    with Session(engine) as session:
        session.add(AssetType(nom="PC portable", actif=True))
        acc = Account(username="it_test", password_hash="x", role=Role.informatique, active=True)
        session.add(acc)
        session.flush()
        tok = ApiToken(
            nom="assistant_test", source="assistant", token_hash="h" * 64, prefixe="kik_test",
            droits="materiel_correction", expire_le=date.today() + timedelta(days=30),
            actif=True, confirmation_requise=True, roles_delegants="informatique",
            portee_globale=True, cree_par="it_test",
        )
        session.add(tok)
        session.flush()
        deleg = ApiDelegation(
            token_id=tok.id, account_id=acc.id, jti="jti-test",
            secret_hash="s" * 64, expire_le=maintenant + timedelta(minutes=30),
        )
        session.add(deleg)
        asset = Asset(
            type="PC portable", marque="Dell", modele="Latitude 5440",
            numero_serie="ZZ-TEST-503", identifiant_interne="ZZ-TEST-ID503",
            statut=AssetStatus.rendu,
        )
        session.add(asset)
        session.flush()

        from app import materiel_correction_api

        etat = materiel_correction_api.etat_materiel(asset)
        contenu = {"asset_id": asset.id, "statut": "stock", confirmations.ETAT_ATTENDU: etat}
        cible = r.cible_de("materiel_correction", contenu)
        op = "materiel_correction.modifier"
        emp = r.empreinte(op, cible, contenu, api_v1.API_V1_VERSION)
        conf = Confirmation(
            id="conf503test", token_id=tok.id, delegation_id=deleg.id,
            account_id=acc.id, jti="jti-test", operation=op, cible=cible,
            contenu=contenu, empreinte=emp, version_contrat=api_v1.API_V1_VERSION,
            resultat="modifie", objet_id=asset.id, statut="en_attente",
            expire_le=maintenant + timedelta(minutes=5),
        )
        session.add(conf)
        session.commit()

        def bloquer_journal(*_args, **_kwargs):
            raise JournalOccupe()

        monkeypatch.setattr(confirmations, "sceller", bloquer_journal)
        clic = confirmations.Clic(account=acc, jti="jti-test", empreinte=emp, ip="127.0.0.1")
        with pytest.raises(JournalOccupe):
            confirmations.valider(session, conf.id, clic)

        session.expire_all()
        asset_apres = session.get(Asset, asset.id)
        conf_apres = session.get(Confirmation, conf.id)
        assert asset_apres.statut == AssetStatus.rendu
        assert conf_apres.statut == "en_attente"
