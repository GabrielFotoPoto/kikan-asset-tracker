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
from app.models import Account, ApiDelegation, ApiToken, Asset, AssetStatus, AssetType, Confirmation, Entite, Role, utcnow
from app.routers import api_v1
from app.scope import Scope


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
    assert tuple(int(p) for p in api_v1.API_V1_VERSION.split(".")) >= (1, 87, 0)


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
    assert recap_carte[0] == {
        "champ": "materiel",
        "libelle": "Mat\u00e9riel",
        "valeur": "#42, identifiant interne ZZ-TEST-042, n\u00b0 de s\u00e9rie ZZ-TEST-SN01",
        "contexte": True,
    }
    par_champ = {l["champ"]: l for l in recap_carte}
    assert "notes" not in par_champ
    assert par_champ["asset_id"] == {"champ": "asset_id", "libelle": "Num\u00e9ro du mat\u00e9riel", "valeur": "42", "avant": "42"}
    assert par_champ["modele"] == {"champ": "modele", "libelle": "Mod\u00e8le", "valeur": "Latitude 5450", "avant": "Latitude 5440"}
    assert par_champ["marque"] == {"champ": "marque", "libelle": "Marque", "valeur": None, "avant": "Dell"}
    assert par_champ["statut"] == {"champ": "statut", "libelle": "Statut", "valeur": "stock", "avant": "rendu"}
    assert par_champ["numero_serie"] == {
        "champ": "numero_serie", "libelle": "Num\u00e9ro de s\u00e9rie", "valeur": "ZZ-TEST-SN01", "avant": "ZZ-TEST-SN01",
    }

    # Non-fuite cote assistant : aucune ligne materiel ni aucune valeur existante (avant) dans le recapitulatif sans avant
    assert all(l["champ"] != "materiel" for l in recap_assistant)
    brut_assistant = str(recap_assistant)
    for secret_existant in ("Latitude 5440", "ZZ-TEST-SN01", "ZZ-TEST-042", "ENT1", "2025-01-10", "rendu", "Dell"):
        assert secret_existant not in brut_assistant


def test_ecrit_egal_valide_changement_catalogue_refuse_409_situation_modifiee():
    from fastapi import HTTPException
    from app import materiel_correction_api

    engine = create_engine("sqlite:///:memory:")
    SQLModel.metadata.create_all(engine)
    maintenant = utcnow()
    with Session(engine) as session:
        session.add(AssetType(nom="PC portable", actif=True))
        acc = Account(username="it_cat", password_hash="x", role=Role.informatique, active=True)
        session.add(acc)
        session.flush()
        tok = ApiToken(
            nom="assistant_cat", source="assistant", token_hash="c" * 64, prefixe="kik_cat",
            droits="materiel_correction", expire_le=date.today() + timedelta(days=30),
            actif=True, confirmation_requise=True, roles_delegants="informatique",
            portee_globale=True, cree_par="it_cat",
        )
        session.add(tok)
        session.flush()
        deleg = ApiDelegation(
            token_id=tok.id, account_id=acc.id, jti="jti-cat",
            secret_hash="d" * 64, expire_le=maintenant + timedelta(minutes=30),
        )
        session.add(deleg)
        asset = Asset(
            type="PC portable", marque="HP", modele="EliteBook",
            numero_serie="ZZ-TEST-CAT0", identifiant_interne="ZZ-TEST-IDCAT0",
            statut=AssetStatus.stock,
        )
        session.add(asset)
        session.flush()

        # Carte preparee avec la graphie "Dell" (avant changement du catalogue)
        etat = materiel_correction_api.etat_materiel(asset)
        contenu = {"asset_id": asset.id, "marque": "Dell", confirmations.ETAT_ATTENDU: etat}
        cible = r.cible_de("materiel_correction", contenu)
        op = "materiel_correction.modifier"
        emp = r.empreinte(op, cible, contenu, api_v1.API_V1_VERSION)
        conf = Confirmation(
            id="confcattest", token_id=tok.id, delegation_id=deleg.id,
            account_id=acc.id, jti="jti-cat", operation=op, cible=cible,
            contenu=contenu, empreinte=emp, version_contrat=api_v1.API_V1_VERSION,
            resultat="modifie", objet_id=asset.id, statut="en_attente",
            expire_le=maintenant + timedelta(minutes=5),
        )
        session.add(conf)
        # Entre la carte et le clic, le catalogue adopte la graphie majoritaire "DELL"
        session.add(Asset(type="PC portable", marque="DELL", modele="X1", numero_serie="ZZ-TEST-CAT1", statut=AssetStatus.stock))
        session.add(Asset(type="PC portable", marque="DELL", modele="X2", numero_serie="ZZ-TEST-CAT2", statut=AssetStatus.stock))
        session.commit()

        clic = confirmations.Clic(account=acc, jti="jti-cat", empreinte=emp, ip="127.0.0.1")
        with pytest.raises(HTTPException) as exc_info:
            confirmations.valider(session, conf.id, clic)
        assert exc_info.value.status_code == 409

        session.expire_all()
        asset_apres = session.get(Asset, asset.id)
        conf_apres = session.get(Confirmation, conf.id)
        assert asset_apres.marque == "HP"
        assert conf_apres.statut == "annulee"
        assert conf_apres.motif == "situation_modifiee"


def test_ecrit_egal_valide_changement_type_et_modele_refuse_409():
    from fastapi import HTTPException
    from app import materiel_correction_api

    engine = create_engine("sqlite:///:memory:")
    SQLModel.metadata.create_all(engine)
    maintenant = utcnow()
    with Session(engine) as session:
        at = AssetType(nom="PC portable", actif=True)
        session.add(at)
        acc = Account(username="it_tm", password_hash="x", role=Role.informatique, active=True)
        session.add(acc)
        session.flush()
        tok = ApiToken(
            nom="assistant_tm", source="assistant", token_hash="e" * 64, prefixe="kik_tm",
            droits="materiel_correction", expire_le=date.today() + timedelta(days=30),
            actif=True, confirmation_requise=True, roles_delegants="informatique",
            portee_globale=True, cree_par="it_tm",
        )
        session.add(tok)
        session.flush()
        deleg = ApiDelegation(
            token_id=tok.id, account_id=acc.id, jti="jti-tm",
            secret_hash="f" * 64, expire_le=maintenant + timedelta(minutes=30),
        )
        session.add(deleg)
        asset = Asset(
            type="Ecran", marque="Dell", modele="P24",
            numero_serie="ZZ-TEST-TM0", identifiant_interne="ZZ-TEST-IDTM0",
            statut=AssetStatus.stock,
        )
        session.add(asset)
        session.flush()

        etat = materiel_correction_api.etat_materiel(asset)
        contenu = {"asset_id": asset.id, "type": "PC portable", confirmations.ETAT_ATTENDU: etat}
        cible = r.cible_de("materiel_correction", contenu)
        op = "materiel_correction.modifier"
        emp = r.empreinte(op, cible, contenu, api_v1.API_V1_VERSION)
        conf = Confirmation(
            id="conftmtest", token_id=tok.id, delegation_id=deleg.id,
            account_id=acc.id, jti="jti-tm", operation=op, cible=cible,
            contenu=contenu, empreinte=emp, version_contrat=api_v1.API_V1_VERSION,
            resultat="modifie", objet_id=asset.id, statut="en_attente",
            expire_le=maintenant + timedelta(minutes=5),
        )
        session.add(conf)
        # Entre carte et clic, le referentiel change la casse du type ("PC Portable")
        at.nom = "PC Portable"
        session.add(at)
        session.commit()

        clic = confirmations.Clic(account=acc, jti="jti-tm", empreinte=emp, ip="127.0.0.1")
        with pytest.raises(HTTPException) as exc_info:
            confirmations.valider(session, conf.id, clic)
        assert exc_info.value.status_code == 409

        session.expire_all()
        assert session.get(Asset, asset.id).type == "Ecran"
        assert session.get(Confirmation, conf.id).statut == "annulee"
        assert session.get(Confirmation, conf.id).motif == "situation_modifiee"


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


def test_ecrit_egal_valide_code_entite_reattribue_refuse_409_situation_modifiee():
    from fastapi import HTTPException
    from app import materiel_correction_api

    engine = create_engine("sqlite:///:memory:")
    SQLModel.metadata.create_all(engine)
    maintenant = utcnow()
    with Session(engine) as session:
        ent_init = Entite(code="ZZ-ENT-INIT", nom="Entite Init")
        ent_cible = Entite(code="ZZ-ENT-CIBLE", nom="Entite Cible")
        session.add(ent_init)
        session.add(ent_cible)
        session.flush()

        acc = Account(username="it_ent", password_hash="x", role=Role.informatique, active=True)
        session.add(acc)
        session.flush()
        tok = ApiToken(
            nom="assistant_ent", source="assistant", token_hash="a" * 64, prefixe="kik_ent",
            droits="materiel_correction", expire_le=date.today() + timedelta(days=30),
            actif=True, confirmation_requise=True, roles_delegants="informatique",
            portee_globale=True, cree_par="it_ent",
        )
        session.add(tok)
        session.flush()
        deleg = ApiDelegation(
            token_id=tok.id, account_id=acc.id, jti="jti-ent",
            secret_hash="b" * 64, expire_le=maintenant + timedelta(minutes=30),
        )
        session.add(deleg)
        asset = Asset(
            type="PC portable", marque="Dell", modele="Latitude 5440",
            numero_serie="ZZ-TEST-ENT0", identifiant_interne="ZZ-TEST-IDENT0",
            statut=AssetStatus.stock, entite_id=ent_init.id,
        )
        session.add(asset)
        session.commit()

        # Simulation (dans un savepoint annule comme _appliquer(..., dry_run=True))
        sp = session.begin_nested()
        sim = materiel_correction_api.corriger_materiel(
            session, Scope(True), asset.id, {"entite_code": "ZZ-ENT-CIBLE"}, strict=True,
        )
        sp.rollback()

        stocke = {"asset_id": asset.id, "entite_code": "ZZ-ENT-CIBLE"}
        conf = confirmations.proposer(
            session, token=tok, delegation=deleg, account=acc, genre="materiel_correction",
            contenu=stocke, resultat_simule="modifie", objet_id=asset.id,
            version_contrat=api_v1.API_V1_VERSION, etat_attendu=sim["etat"],
        )

        # Entre la carte et le clic, le code ZZ-ENT-CIBLE est reattribue a une autre entite
        ent_cible_db = session.get(Entite, ent_cible.id)
        ent_cible_db.code = "ZZ-ENT-ANCIENNE"
        session.add(ent_cible_db)
        session.flush()
        ent_autre = Entite(code="ZZ-ENT-CIBLE", nom="Autre Entite")
        session.add(ent_autre)
        session.commit()

        clic = confirmations.Clic(account=acc, jti="jti-ent", empreinte=conf.empreinte, ip="127.0.0.1")
        with pytest.raises(HTTPException) as exc_info:
            confirmations.valider(session, conf.id, clic)
        assert exc_info.value.status_code == 409

        session.expire_all()
        assert session.get(Asset, asset.id).entite_id == ent_init.id
        conf_apres = session.get(Confirmation, conf.id)
        assert conf_apres.statut == "annulee"
        assert conf_apres.motif == "situation_modifiee"


def test_carte_legitime_entite_code_validee_et_sans_fuite_id_interne():
    from app import materiel_correction_api

    engine = create_engine("sqlite:///:memory:")
    SQLModel.metadata.create_all(engine)
    maintenant = utcnow()
    with Session(engine) as session:
        ent_init = Entite(id=777100, code="ZZ-ENT-A", nom="Entite Alpha")
        ent_cible = Entite(id=777123, code="ZZ-ENT-B", nom="Entite Beta")
        session.add(ent_init)
        session.add(ent_cible)
        session.flush()

        acc = Account(username="it_ent_ok", password_hash="x", role=Role.informatique, active=True)
        session.add(acc)
        session.flush()
        tok = ApiToken(
            nom="assistant_ent_ok", source="assistant", token_hash="1" * 64, prefixe="kik_eok",
            droits="materiel_correction", expire_le=date.today() + timedelta(days=30),
            actif=True, confirmation_requise=True, roles_delegants="informatique",
            portee_globale=True, cree_par="it_ent_ok",
        )
        session.add(tok)
        session.flush()
        deleg = ApiDelegation(
            token_id=tok.id, account_id=acc.id, jti="jti-eok",
            secret_hash="2" * 64, expire_le=maintenant + timedelta(minutes=30),
        )
        session.add(deleg)
        asset = Asset(
            type="PC portable", marque="Dell", modele="Latitude 5440",
            numero_serie="ZZ-TEST-EOK0", identifiant_interne="ZZ-TEST-IDEOK0",
            statut=AssetStatus.stock, entite_id=ent_init.id,
        )
        session.add(asset)
        session.commit()

        sp = session.begin_nested()
        sim = materiel_correction_api.corriger_materiel(
            session, Scope(True), asset.id, {"entite_code": "ZZ-ENT-B"}, strict=True,
        )
        sp.rollback()

        stocke = {"asset_id": asset.id, "entite_code": "ZZ-ENT-B"}
        conf = confirmations.proposer(
            session, token=tok, delegation=deleg, account=acc, genre="materiel_correction",
            contenu=stocke, resultat_simule="modifie", objet_id=asset.id,
            version_contrat=api_v1.API_V1_VERSION, etat_attendu=sim["etat"],
        )

        # Carte (GET /confirmations/{id}) : aucun id interne d'entite
        carte = confirmations.vue_carte(session, conf.id, acc)
        assert "777123" not in str(carte)
        assert "777100" not in str(carte)
        par_champ = {l["champ"]: l for l in carte["recapitulatif"]}
        assert par_champ["entite_code"]["avant"] == "ZZ-ENT-A"
        assert par_champ["entite_code"]["valeur"] == "ZZ-ENT-B"

        # Reponse assistant (recapitulatif + vue_assistant) : aucun id interne d'entite
        recap_assistant = r.recapitulatif(conf.operation, stocke)
        vue_asst = confirmations.vue_assistant(session, conf.id, tok, deleg)
        assert "777123" not in str(recap_assistant)
        assert "777100" not in str(recap_assistant)
        assert "777123" not in str(vue_asst)
        assert "777100" not in str(vue_asst)

        # Clic legitime : passe et applique entite_id=777123
        clic = confirmations.Clic(account=acc, jti="jti-eok", empreinte=conf.empreinte, ip="127.0.0.1")
        res = confirmations.valider(session, conf.id, clic)
        assert res["statut"] == "validee"
        session.expire_all()
        assert session.get(Asset, asset.id).entite_id == 777123


def test_normaliser_modele_seul_passe_par_portee_et_404_identique():
    from app import arrivees, materiel_correction_api

    engine = create_engine("sqlite:///:memory:")
    SQLModel.metadata.create_all(engine)
    with Session(engine) as session:
        ent_in = Entite(code="ZZ-ENT-IN", nom="Entite In")
        ent_out = Entite(code="ZZ-ENT-OUT", nom="Entite Out")
        session.add(ent_in)
        session.add(ent_out)
        session.flush()

        # Catalogue contenant le modele "Latitude 5450" sous la marque "Dell"
        session.add(Asset(
            type="PC portable", marque="Dell", modele="Latitude 5450",
            numero_serie="ZZ-CAT-D1", statut=AssetStatus.stock, entite_id=ent_in.id,
        ))
        session.add(Asset(
            type="PC portable", marque="Dell", modele="Latitude 5450",
            numero_serie="ZZ-CAT-D2", statut=AssetStatus.stock, entite_id=ent_in.id,
        ))
        asset_in = Asset(
            type="PC portable", marque="Dell", modele="Latitude 5440",
            numero_serie="ZZ-TEST-IN", statut=AssetStatus.stock, entite_id=ent_in.id,
        )
        asset_out = Asset(
            type="PC portable", marque="Dell", modele="Latitude 5440",
            numero_serie="ZZ-TEST-OUT", statut=AssetStatus.stock, entite_id=ent_out.id,
        )
        session.add(asset_in)
        session.add(asset_out)
        session.commit()

        scope_in = Scope(False, frozenset({ent_in.id}))

        # Dans la portee : la marque de asset_in est lue, "latitude 5450" est canonise en "Latitude 5450"
        c_in, refus_in = confirmations.normaliser(
            session, "materiel_correction", {"asset_id": asset_in.id, "modele": "latitude 5450"}, scope=scope_in,
        )
        assert refus_in is None
        assert c_in["modele"] == "Latitude 5450"

        # Hors portee vs inexistant : normaliser ne lit pas la marque hors portee (comportement strictement identique)
        c_out, refus_out = confirmations.normaliser(
            session, "materiel_correction", {"asset_id": asset_out.id, "modele": "latitude 5450"}, scope=scope_in,
        )
        c_abs, refus_abs = confirmations.normaliser(
            session, "materiel_correction", {"asset_id": 999999, "modele": "latitude 5450"}, scope=scope_in,
        )
        assert refus_out is None and refus_abs is None
        assert c_out["modele"] == "latitude 5450"
        assert c_out["modele"] == c_abs["modele"]

        # 404 strictement identique entre hors portee et inexistant
        with pytest.raises(arrivees.Refus) as exc_out:
            materiel_correction_api.corriger_materiel(session, scope_in, asset_out.id, {"modele": c_out["modele"]})
        with pytest.raises(arrivees.Refus) as exc_abs:
            materiel_correction_api.corriger_materiel(session, scope_in, 999999, {"modele": c_abs["modele"]})
        assert exc_out.value.code == 404
        assert exc_abs.value.code == 404
        assert exc_out.value.message == exc_abs.value.message
