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
"""Tests unitaires TDD d'acceptation des evolutions EDR (PR 4/10).
Couvre nom_change (unitaire/lot/interne_libre/mobile), serie_changee (unitaire/unicite),
rattachement (unitaire/sans modifier fiche), serie_double (choix explicite sans defaut),
lot interdit (C15), multi-propositions par machine, securite (scope, extra forbid,
verrous, C12 409, IntegrityError -> conflit, audit C17). SQLite memoire, ASCII strict."""
from datetime import datetime, timedelta
import os
import secrets

os.environ.setdefault("KIKAN_SECRET_KEY", secrets.token_urlsafe(48))
os.environ.setdefault("KIKAN_ENV", "development")

from fastapi import HTTPException  # noqa: E402
from pydantic import ValidationError  # noqa: E402
import pytest  # noqa: E402
from sqlalchemy import text  # noqa: E402
from sqlalchemy.exc import IntegrityError  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402
from sqlmodel import Session, SQLModel, create_engine, select  # noqa: E402

from app import appsettings, edr_changements, edr_socle  # noqa: E402
from app.models import (  # noqa: E402
    Account,
    Asset,
    AssetStatus,
    AssetType,
    AuditLog,
    EdrDecision,
    EdrMachine,
    EdrSource,
    EdrSuivi,
    Entite,
    Role,
)
from app.scope import Scope  # noqa: E402

_SCOPE_TOUT = Scope(globale=True)
_NOW = datetime(2026, 12, 31, 12, 0, 0)


@pytest.fixture
def env():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    SQLModel.metadata.create_all(engine)
    with Session(engine) as s:
        e1 = Entite(code="ZZ-TEST-EA", nom="ZZ-TEST-Entite-A")
        e2 = Entite(code="ZZ-TEST-EB", nom="ZZ-TEST-Entite-B")
        s.add_all([e1, e2])
        s.flush()
        e1_id, e2_id = int(e1.id), int(e2.id)

        s.add_all([
            AssetType(nom="PC portable", actif=True),
            AssetType(nom="Smartphone", actif=True),
        ])

        it = Account(username="zz_test_it", password_hash="x", role=Role.informatique, actif=True)
        s.add(it)
        s.flush()
        it_id = int(it.id)
        s.commit()

    return {"engine": engine, "e1_id": e1_id, "e2_id": e2_id, "it_id": it_id}


def _activer_source(session: Session, *, derniere_lecture: datetime | None = None) -> EdrSource:
    appsettings.put(session, edr_socle.CLE_ACTIF, "1")
    appsettings.put(session, edr_socle.CLE_MODE, "api")
    src = EdrSource(
        nom="ZZ-TEST-Source-EDR",
        mode="api",
        derniere_lecture_le=derniere_lecture or _NOW,
        dernier_statut="ok",
    )
    session.add(src)
    session.flush()
    return src


# --- 1. Nom change : unitaire, lot, interne_libre, jamais mobile ---

def test_nom_change_unitaire_ecrit_identifiant_maj_suivi_et_audit(env):
    with Session(env["engine"]) as s:
        src = _activer_source(s)
        asset = Asset(
            type="PC portable",
            identifiant_interne="ZZ-TEST-PC-020",
            numero_serie="DEMO-SN-0020",
            statut=AssetStatus.affecte,
            entite_id=env["e1_id"],
        )
        s.add(asset)
        s.flush()
        s.add(
            EdrSuivi(
                source_id=src.id,
                id_edr="DEMO-NOM-1",
                asset_id=asset.id,
                nom_reference="ZZ-TEST-PC-020",
                serie_reference="DEMO-SN-0020",
            )
        )
        s.add(
            EdrMachine(
                source_id=src.id,
                id_edr="DEMO-NOM-1",
                nom_hote="ZZ-TEST-PC-120",
                numero_serie="DEMO-SN-0020",
                os_type="desktop",
                os_nom="Windows 11",
                derniere_vue_le=_NOW,
            )
        )
        s.commit()

        ch = edr_changements.calculer_changements(s, _SCOPE_TOUT, maintenant=_NOW)
        p = next(x for x in ch.propositions if x.genre == "nom_change")

        demande = edr_changements.AccepterChangementsEdrIn(
            lignes=[
                edr_changements.LigneAcceptationEdrIn(
                    source_id=p.source_id,
                    id_edr=p.id_edr,
                    genre="nom_change",
                    empreinte=p.empreinte_acceptation,
                )
            ]
        )
        code, bilan = edr_changements.accepter_changements(
            s, demande, _SCOPE_TOUT, acteur="zz_test_it", account_id=env["it_id"], ip="127.0.0.1", maintenant=_NOW
        )
        assert code == 200
        assert bilan.nb_crees == 0
        assert bilan.nb_appliques == 1
        assert bilan.nb_conflits == 0
        assert bilan.resultats[0].statut == "applique"
        assert bilan.resultats[0].asset_id == asset.id
        assert bilan.resultats[0].identifiant_interne == "ZZ-TEST-PC-120"

        s.expire_all()
        fiche = s.get(Asset, asset.id)
        assert fiche.identifiant_interne == "ZZ-TEST-PC-120"
        suivi = s.exec(select(EdrSuivi).where(EdrSuivi.id_edr == "DEMO-NOM-1")).one()
        assert suivi.nom_reference == "ZZ-TEST-PC-120"

        # La proposition ne revient plus
        ch2 = edr_changements.calculer_changements(s, _SCOPE_TOUT, maintenant=_NOW)
        assert not any(x.genre == "nom_change" for x in ch2.propositions)

        # C17 : audit avec materiel, champ, avant et apres
        tr = s.exec(select(AuditLog).where(AuditLog.action == "edr_changement_accepte")).one()
        assert tr.actor == "zz_test_it"
        assert tr.target == f"assets/{asset.id}"
        assert "identifiant_interne" in (tr.detail or "")
        assert "ZZ-TEST-PC-020" in (tr.detail or "")
        assert "ZZ-TEST-PC-120" in (tr.detail or "")


def test_nom_change_en_lot_et_interne_libre_collision(env):
    with Session(env["engine"]) as s:
        src = _activer_source(s)
        a_existant = Asset(
            type="PC portable",
            identifiant_interne="ZZ-TEST-OCCUPE",
            numero_serie="DEMO-SN-OCC",
            entite_id=env["e1_id"],
        )
        a1 = Asset(
            type="PC portable",
            identifiant_interne="ZZ-TEST-LOT-1",
            numero_serie="DEMO-SN-L1",
            entite_id=env["e1_id"],
        )
        a2 = Asset(
            type="PC portable",
            identifiant_interne="ZZ-TEST-LOT-2",
            numero_serie="DEMO-SN-L2",
            entite_id=env["e1_id"],
        )
        s.add_all([a_existant, a1, a2])
        s.flush()
        s.add_all([
            EdrSuivi(source_id=src.id, id_edr="DEMO-L1", asset_id=a1.id, nom_reference="ZZ-TEST-LOT-1", serie_reference="DEMO-SN-L1"),
            EdrSuivi(source_id=src.id, id_edr="DEMO-L2", asset_id=a2.id, nom_reference="ZZ-TEST-LOT-2", serie_reference="DEMO-SN-L2"),
            EdrMachine(source_id=src.id, id_edr="DEMO-L1", nom_hote="ZZ-TEST-OCCUPE", numero_serie="DEMO-SN-L1", os_type="desktop", os_nom="Windows 11", derniere_vue_le=_NOW),
            EdrMachine(source_id=src.id, id_edr="DEMO-L2", nom_hote="ZZ-TEST-LIBRE", numero_serie="DEMO-SN-L2", os_type="desktop", os_nom="Windows 11", derniere_vue_le=_NOW),
        ])
        s.commit()

        ch = edr_changements.calculer_changements(s, _SCOPE_TOUT, maintenant=_NOW)
        props = [p for p in ch.propositions if p.genre == "nom_change"]
        assert len(props) == 2

        demande = edr_changements.AccepterChangementsEdrIn(
            lignes=[
                edr_changements.LigneAcceptationEdrIn(
                    source_id=p.source_id, id_edr=p.id_edr, genre="nom_change", empreinte=p.empreinte_acceptation
                )
                for p in props
            ]
        )
        code, bilan = edr_changements.accepter_changements(
            s, demande, _SCOPE_TOUT, acteur="zz_test_it", account_id=env["it_id"], maintenant=_NOW
        )
        assert code == 200
        assert bilan.nb_appliques == 2
        assert bilan.nb_conflits == 0

        s.expire_all()
        f1 = s.get(Asset, a1.id)
        f2 = s.get(Asset, a2.id)
        assert f1.identifiant_interne.startswith("ZZ-TEST-OCCUPE-")
        assert f2.identifiant_interne == "ZZ-TEST-LIBRE"


def test_nom_change_jamais_accepte_pour_mobile(env):
    with Session(env["engine"]) as s:
        src = _activer_source(s)
        a_mob = Asset(
            type="Smartphone",
            identifiant_interne=None,
            numero_serie="DEMO-SN-MOB9",
            entite_id=env["e1_id"],
        )
        s.add(a_mob)
        s.flush()
        s.add(
            EdrSuivi(
                source_id=src.id,
                id_edr="DEMO-MOB-9",
                asset_id=a_mob.id,
                nom_reference="iPhone de Ancien",
                serie_reference="DEMO-SN-MOB9",
            )
        )
        s.add(
            EdrMachine(
                source_id=src.id,
                id_edr="DEMO-MOB-9",
                nom_hote="iPhone de Camille Exemple",
                numero_serie="DEMO-SN-MOB9",
                os_type="mobile",
                os_nom="iOS 18",
                derniere_vue_le=_NOW,
            )
        )
        s.commit()

        ch = edr_changements.calculer_changements(s, _SCOPE_TOUT, maintenant=_NOW)
        assert not any(p.genre == "nom_change" for p in ch.propositions)

        demande = edr_changements.AccepterChangementsEdrIn(
            lignes=[
                edr_changements.LigneAcceptationEdrIn(
                    source_id=src.id,
                    id_edr="DEMO-MOB-9",
                    genre="nom_change",
                    empreinte="a" * 64,
                )
            ]
        )
        code, bilan = edr_changements.accepter_changements(
            s, demande, _SCOPE_TOUT, acteur="zz_test_it", account_id=env["it_id"], maintenant=_NOW
        )
        assert code == 409
        assert bilan.nb_appliques == 0
        s.expire_all()
        assert s.get(Asset, a_mob.id).identifiant_interne is None


# --- 2. Serie apparue ou changee : unitaire seulement, refus si deja prise ---

def test_serie_changee_unitaire_ecrit_serie_maj_suivi_et_audit(env):
    with Session(env["engine"]) as s:
        src = _activer_source(s)
        asset = Asset(
            type="PC portable",
            identifiant_interne="ZZ-TEST-SER-1",
            numero_serie="DEMO-SN-OLD",
            entite_id=env["e1_id"],
        )
        s.add(asset)
        s.flush()
        s.add(
            EdrSuivi(
                source_id=src.id,
                id_edr="DEMO-SER-1",
                asset_id=asset.id,
                nom_reference="ZZ-TEST-SER-1",
                serie_reference="DEMO-SN-OLD",
            )
        )
        s.add(
            EdrMachine(
                source_id=src.id,
                id_edr="DEMO-SER-1",
                nom_hote="ZZ-TEST-SER-1",
                numero_serie="DEMO-SN-NEW",
                os_type="desktop",
                os_nom="Windows 11",
                derniere_vue_le=_NOW,
            )
        )
        s.commit()

        ch = edr_changements.calculer_changements(s, _SCOPE_TOUT, maintenant=_NOW)
        p = next(x for x in ch.propositions if x.genre == "serie_changee")
        assert p.avant == "DEMO-SN-OLD"
        assert p.apres == "DEMO-SN-NEW"

        demande = edr_changements.AccepterChangementsEdrIn(
            lignes=[
                edr_changements.LigneAcceptationEdrIn(
                    source_id=p.source_id,
                    id_edr=p.id_edr,
                    genre="serie_changee",
                    empreinte=p.empreinte_acceptation,
                )
            ]
        )
        code, bilan = edr_changements.accepter_changements(
            s, demande, _SCOPE_TOUT, acteur="zz_test_it", account_id=env["it_id"], maintenant=_NOW
        )
        assert code == 200
        assert bilan.nb_appliques == 1
        assert bilan.nb_conflits == 0
        assert bilan.resultats[0].statut == "applique"

        s.expire_all()
        assert s.get(Asset, asset.id).numero_serie == "DEMO-SN-NEW"
        suivi = s.exec(select(EdrSuivi).where(EdrSuivi.id_edr == "DEMO-SER-1")).one()
        assert suivi.serie_reference == "DEMO-SN-NEW"

        # Ne revient plus
        ch2 = edr_changements.calculer_changements(s, _SCOPE_TOUT, maintenant=_NOW)
        assert not any(x.genre == "serie_changee" for x in ch2.propositions)

        # C17 audit
        tr = s.exec(select(AuditLog).where(AuditLog.action == "edr_changement_accepte")).one()
        assert tr.target == f"assets/{asset.id}"
        assert "numero_serie" in (tr.detail or "")
        assert "DEMO-SN-OLD" in (tr.detail or "")
        assert "DEMO-SN-NEW" in (tr.detail or "")


def test_serie_changee_deja_prise_refus_clair_409_sans_ecriture(env):
    with Session(env["engine"]) as s:
        src = _activer_source(s)
        a_autre = Asset(
            type="PC portable",
            identifiant_interne="ZZ-TEST-AUTRE",
            numero_serie="DEMO-SN-PRIS",
            entite_id=env["e1_id"],
        )
        asset = Asset(
            type="PC portable",
            identifiant_interne="ZZ-TEST-CIBLE",
            numero_serie=None,
            entite_id=env["e1_id"],
        )
        s.add_all([a_autre, asset])
        s.flush()
        s.add(
            EdrSuivi(
                source_id=src.id,
                id_edr="DEMO-SER-DUP",
                asset_id=asset.id,
                nom_reference="ZZ-TEST-CIBLE",
                serie_reference=None,
            )
        )
        s.add(
            EdrMachine(
                source_id=src.id,
                id_edr="DEMO-SER-DUP",
                nom_hote="ZZ-TEST-CIBLE",
                numero_serie="demo-sn-pris",
                os_type="desktop",
                os_nom="Windows 11",
                derniere_vue_le=_NOW,
            )
        )
        s.commit()

        p = next(
            x for x in edr_changements.calculer_changements(s, _SCOPE_TOUT, maintenant=_NOW).propositions
            if x.genre == "serie_changee"
        )
        demande = edr_changements.AccepterChangementsEdrIn(
            lignes=[
                edr_changements.LigneAcceptationEdrIn(
                    source_id=p.source_id, id_edr=p.id_edr, genre="serie_changee", empreinte=p.empreinte_acceptation
                )
            ]
        )
        code, bilan = edr_changements.accepter_changements(
            s, demande, _SCOPE_TOUT, acteur="zz_test_it", account_id=env["it_id"], maintenant=_NOW
        )
        assert code == 409
        assert bilan.nb_appliques == 0
        assert bilan.nb_conflits == 1
        assert "d\xe9j\xe0 utilis\xe9" in (bilan.resultats[0].message or "")
        s.expire_all()
        assert s.get(Asset, asset.id).numero_serie is None


# --- 3. Rattachement a confirmer : unitaire, ne modifie aucun champ de la fiche ---

def test_rattachement_unitaire_enregistre_lien_sans_modifier_fiche(env):
    with Session(env["engine"]) as s:
        src = _activer_source(s)
        avant_maj = _NOW - timedelta(days=5)
        asset = Asset(
            type="PC portable",
            identifiant_interne="ZZ-TEST-RAT-01",
            numero_serie="DEMO-SN-KIKAN",
            statut=AssetStatus.affecte,
            entite_id=env["e1_id"],
            cree_le=avant_maj,
            maj_le=avant_maj,
        )
        s.add(asset)
        s.flush()
        s.add(
            EdrMachine(
                source_id=src.id,
                id_edr="DEMO-RAT-1",
                nom_hote="ZZ-TEST-RAT-01",
                numero_serie="DEMO-SN-EDR",
                os_type="desktop",
                os_nom="Windows 11",
                derniere_vue_le=_NOW,
            )
        )
        s.commit()

        p = next(
            x for x in edr_changements.calculer_changements(s, _SCOPE_TOUT, maintenant=_NOW).propositions
            if x.genre == "rattachement"
        )
        assert p.asset_id == asset.id

        demande = edr_changements.AccepterChangementsEdrIn(
            lignes=[
                edr_changements.LigneAcceptationEdrIn(
                    source_id=p.source_id, id_edr=p.id_edr, genre="rattachement", empreinte=p.empreinte_acceptation
                )
            ]
        )
        code, bilan = edr_changements.accepter_changements(
            s, demande, _SCOPE_TOUT, acteur="zz_test_it", account_id=env["it_id"], maintenant=_NOW
        )
        assert code == 200
        assert bilan.nb_appliques == 1
        assert bilan.resultats[0].statut == "applique"
        assert bilan.resultats[0].asset_id == asset.id

        # Aucun champ de la fiche modifie
        s.expire_all()
        fiche = s.get(Asset, asset.id)
        assert fiche.identifiant_interne == "ZZ-TEST-RAT-01"
        assert fiche.numero_serie == "DEMO-SN-KIKAN"
        assert fiche.maj_le == avant_maj

        # EdrSuivi cree -> rattachement ne revient plus
        suivi = s.exec(select(EdrSuivi).where(EdrSuivi.id_edr == "DEMO-RAT-1")).one()
        assert suivi.asset_id == asset.id
        ch2 = edr_changements.calculer_changements(s, _SCOPE_TOUT, maintenant=_NOW)
        assert not any(x.genre == "rattachement" for x in ch2.propositions)

        tr = s.exec(select(AuditLog).where(AuditLog.action == "edr_changement_accepte")).one()
        assert tr.target == f"assets/{asset.id}"
        assert "rattachement" in (tr.detail or "")


# --- 4. Serie en double (conflit) : choix explicite parmi candidats recalcules ---

def test_serie_double_sans_choix_ou_hors_candidats_refuse_422_puis_accepte(env):
    with Session(env["engine"]) as s:
        src = _activer_source(s)
        a1 = Asset(type="PC fixe", identifiant_interne="ZZ-TEST-D1", numero_serie="DEMO-SN-D1", entite_id=env["e1_id"])
        a2 = Asset(type="PC fixe", identifiant_interne="ZZ-TEST-D2", numero_serie="DEMO-SN-AUTRE", entite_id=env["e1_id"])
        s.add_all([a1, a2])
        s.flush()
        # Deux machines EDR avec la meme serie correspondant a a1
        s.add_all([
            EdrMachine(source_id=src.id, id_edr="DEMO-DBL-1", nom_hote="ZZ-TEST-M1", numero_serie="DEMO-SN-D1", os_type="desktop", os_nom="Windows 11", derniere_vue_le=_NOW),
            EdrMachine(source_id=src.id, id_edr="DEMO-DBL-2", nom_hote="ZZ-TEST-M2", numero_serie="DEMO-SN-D1", os_type="desktop", os_nom="Windows 11", derniere_vue_le=_NOW),
        ])
        s.commit()

        p = next(
            x for x in edr_changements.calculer_changements(s, _SCOPE_TOUT, maintenant=_NOW).propositions
            if x.id_edr == "DEMO-DBL-1"
        )
        assert p.genre == "serie_double"
        assert p.candidats_asset_ids == [a1.id]

        # Aucun choix par defaut -> 422
        dem_sans = edr_changements.AccepterChangementsEdrIn(
            lignes=[
                edr_changements.LigneAcceptationEdrIn(
                    source_id=p.source_id, id_edr=p.id_edr, genre="serie_double", empreinte=p.empreinte
                )
            ]
        )
        with pytest.raises(HTTPException) as exc1:
            edr_changements.accepter_changements(s, dem_sans, _SCOPE_TOUT, acteur="zz_test_it", account_id=env["it_id"], maintenant=_NOW)
        assert exc1.value.status_code == 422

        # Fiche hors candidats -> 422
        dem_hors = edr_changements.AccepterChangementsEdrIn(
            lignes=[
                edr_changements.LigneAcceptationEdrIn(
                    source_id=p.source_id, id_edr=p.id_edr, genre="serie_double", empreinte=p.empreinte_acceptation, asset_id=a2.id
                )
            ]
        )
        with pytest.raises(HTTPException) as exc2:
            edr_changements.accepter_changements(s, dem_hors, _SCOPE_TOUT, acteur="zz_test_it", account_id=env["it_id"], maintenant=_NOW)
        assert exc2.value.status_code == 422

        # Choix valide parmi les candidats -> 200 et edr_suivi cree
        dem_ok = edr_changements.AccepterChangementsEdrIn(
            lignes=[
                edr_changements.LigneAcceptationEdrIn(
                    source_id=p.source_id, id_edr=p.id_edr, genre="serie_double", empreinte=p.empreinte_acceptation, asset_id=a1.id
                )
            ]
        )
        code, bilan = edr_changements.accepter_changements(
            s, dem_ok, _SCOPE_TOUT, acteur="zz_test_it", account_id=env["it_id"], maintenant=_NOW
        )
        assert code == 200
        assert bilan.nb_appliques == 1
        assert bilan.resultats[0].asset_id == a1.id

        suivi = s.exec(select(EdrSuivi).where(EdrSuivi.id_edr == "DEMO-DBL-1")).one()
        assert suivi.asset_id == a1.id
        ch2 = edr_changements.calculer_changements(s, _SCOPE_TOUT, maintenant=_NOW)
        assert not any(x.id_edr == "DEMO-DBL-1" and x.genre == "serie_double" for x in ch2.propositions)


# --- 5. Lot interdit (C15) : serie, rattachement, conflit en lot -> 422, rien ecrit ---

@pytest.mark.parametrize("genre_interdit", ["serie_changee", "rattachement", "serie_double"])
def test_c15_lot_avec_genre_unitaire_422_rien_ecrit(env, genre_interdit):
    with Session(env["engine"]) as s:
        src = _activer_source(s)
        a1 = Asset(type="PC portable", identifiant_interne="ZZ-TEST-LOT-OK", numero_serie="DEMO-SN-OK", entite_id=env["e1_id"])
        s.add(a1)
        s.flush()
        s.add(EdrSuivi(source_id=src.id, id_edr="DEMO-OK", asset_id=a1.id, nom_reference="ZZ-TEST-LOT-OK", serie_reference="DEMO-SN-OK"))
        s.add(EdrMachine(source_id=src.id, id_edr="DEMO-OK", nom_hote="ZZ-TEST-LOT-NEW", numero_serie="DEMO-SN-OK", os_type="desktop", os_nom="Windows 11", derniere_vue_le=_NOW))
        s.commit()

        p_ok = next(x for x in edr_changements.calculer_changements(s, _SCOPE_TOUT, maintenant=_NOW).propositions if x.genre == "nom_change")
        demande = edr_changements.AccepterChangementsEdrIn(
            lignes=[
                edr_changements.LigneAcceptationEdrIn(source_id=p_ok.source_id, id_edr=p_ok.id_edr, genre="nom_change", empreinte=p_ok.empreinte),
                edr_changements.LigneAcceptationEdrIn(source_id=src.id, id_edr="DEMO-AUTRE", genre=genre_interdit, empreinte="b" * 64, asset_id=a1.id),
            ]
        )
        with pytest.raises(HTTPException) as exc:
            edr_changements.accepter_changements(s, demande, _SCOPE_TOUT, acteur="zz_test_it", account_id=env["it_id"], maintenant=_NOW)
        assert exc.value.status_code == 422

        s.expire_all()
        assert s.get(Asset, a1.id).identifiant_interne == "ZZ-TEST-LOT-OK"


# --- 6. Multi-propositions par machine (props_par_machine corrige) ---

def test_multi_propositions_meme_machine_nom_et_serie_et_proposition_actuelle(env):
    with Session(env["engine"]) as s:
        src = _activer_source(s)
        asset = Asset(
            type="PC portable",
            identifiant_interne="ZZ-TEST-MULTI-OLD",
            numero_serie="DEMO-SN-M-OLD",
            entite_id=env["e1_id"],
        )
        s.add(asset)
        s.flush()
        s.add(
            EdrSuivi(
                source_id=src.id,
                id_edr="DEMO-MULTI-1",
                asset_id=asset.id,
                nom_reference="ZZ-TEST-MULTI-OLD",
                serie_reference="DEMO-SN-M-OLD",
            )
        )
        # Machine qui a a la fois nom_change, serie_changee ET plus_vue !
        s.add(
            EdrMachine(
                source_id=src.id,
                id_edr="DEMO-MULTI-1",
                nom_hote="ZZ-TEST-MULTI-NEW",
                numero_serie="DEMO-SN-M-NEW",
                os_type="desktop",
                os_nom="Windows 11",
                derniere_vue_le=_NOW - timedelta(days=20),
            )
        )
        s.commit()

        ch = edr_changements.calculer_changements(s, _SCOPE_TOUT, maintenant=_NOW)
        genres = {p.genre: p for p in ch.propositions if p.id_edr == "DEMO-MULTI-1"}
        assert {"nom_change", "serie_changee", "plus_vue"} <= set(genres.keys())

        # 409 sur nom_change avec mauvaise empreinte : proposition_actuelle doit etre nom_change (pas plus_vue !)
        dem_409 = edr_changements.AccepterChangementsEdrIn(
            lignes=[
                edr_changements.LigneAcceptationEdrIn(
                    source_id=src.id, id_edr="DEMO-MULTI-1", genre="nom_change", empreinte="0" * 64
                )
            ]
        )
        code409, bilan409 = edr_changements.accepter_changements(
            s, dem_409, _SCOPE_TOUT, acteur="zz_test_it", account_id=env["it_id"], maintenant=_NOW
        )
        assert code409 == 409
        assert bilan409.resultats[0].proposition_actuelle is not None
        assert bilan409.resultats[0].proposition_actuelle.genre == "nom_change"

        # Accepter nom_change reussit meme si serie_changee et plus_vue existent sur la meme machine
        dem_nom = edr_changements.AccepterChangementsEdrIn(
            lignes=[
                edr_changements.LigneAcceptationEdrIn(
                    source_id=src.id, id_edr="DEMO-MULTI-1", genre="nom_change", empreinte=genres["nom_change"].empreinte_acceptation
                )
            ]
        )
        code1, bilan1 = edr_changements.accepter_changements(
            s, dem_nom, _SCOPE_TOUT, acteur="zz_test_it", account_id=env["it_id"], maintenant=_NOW
        )
        assert code1 == 200
        assert bilan1.nb_appliques == 1

        # Puis accepter serie_changee reussit aussi
        ch2 = edr_changements.calculer_changements(s, _SCOPE_TOUT, maintenant=_NOW)
        p_ser = next(p for p in ch2.propositions if p.id_edr == "DEMO-MULTI-1" and p.genre == "serie_changee")
        dem_ser = edr_changements.AccepterChangementsEdrIn(
            lignes=[
                edr_changements.LigneAcceptationEdrIn(
                    source_id=src.id, id_edr="DEMO-MULTI-1", genre="serie_changee", empreinte=p_ser.empreinte_acceptation
                )
            ]
        )
        code2, bilan2 = edr_changements.accepter_changements(
            s, dem_ser, _SCOPE_TOUT, acteur="zz_test_it", account_id=env["it_id"], maintenant=_NOW
        )
        assert code2 == 200
        assert bilan2.nb_appliques == 1
        s.expire_all()
        fiche = s.get(Asset, asset.id)
        assert fiche.identifiant_interne == "ZZ-TEST-MULTI-NEW"
        assert fiche.numero_serie == "DEMO-SN-M-NEW"


# --- 7. Securite : portee, extra forbid, C12 409, IntegrityError -> conflit ---

def test_securite_portee_hors_entite_404_neutre_sans_fuite(env):
    with Session(env["engine"]) as s:
        src = _activer_source(s)
        a_e1 = Asset(type="PC portable", identifiant_interne="ZZ-TEST-E1", numero_serie="DEMO-SN-E1", entite_id=env["e1_id"])
        a_e2 = Asset(type="PC portable", identifiant_interne="ZZ-TEST-E2", numero_serie="DEMO-SN-E2", entite_id=env["e2_id"])
        s.add_all([a_e1, a_e2])
        s.flush()
        s.add_all([
            EdrSuivi(source_id=src.id, id_edr="DEMO-E1", asset_id=a_e1.id, nom_reference="ZZ-TEST-E1", serie_reference="DEMO-SN-E1"),
            EdrSuivi(source_id=src.id, id_edr="DEMO-E2", asset_id=a_e2.id, nom_reference="ZZ-TEST-E2", serie_reference="DEMO-SN-E2"),
            EdrMachine(source_id=src.id, id_edr="DEMO-E1", nom_hote="ZZ-TEST-E1-NEW", numero_serie="DEMO-SN-E1", os_type="desktop", os_nom="Windows 11", derniere_vue_le=_NOW),
            EdrMachine(source_id=src.id, id_edr="DEMO-E2", nom_hote="ZZ-TEST-E2-SECRET", numero_serie="DEMO-SN-E2-SECRET", os_type="desktop", os_nom="Windows 11", derniere_vue_le=_NOW),
        ])
        s.commit()

        scope_e1 = Scope(globale=False, ids=frozenset({env["e1_id"]}))
        p_e1 = next(x for x in edr_changements.calculer_changements(s, scope_e1, maintenant=_NOW).propositions if x.id_edr == "DEMO-E1")
        p_e2 = next(x for x in edr_changements.calculer_changements(s, _SCOPE_TOUT, maintenant=_NOW).propositions if x.id_edr == "DEMO-E2")

        # E1 dans sa portee -> OK
        code, bilan = edr_changements.accepter_changements(
            s,
            edr_changements.AccepterChangementsEdrIn(
                lignes=[edr_changements.LigneAcceptationEdrIn(source_id=src.id, id_edr="DEMO-E1", genre="nom_change", empreinte=p_e1.empreinte_acceptation)]
            ),
            scope_e1,
            acteur="zz_test_it",
            account_id=env["it_id"],
            maintenant=_NOW,
        )
        assert code == 200
        assert bilan.nb_appliques == 1

        # E2 hors portee -> 404 neutre sans nom ni serie
        with pytest.raises(HTTPException) as exc:
            edr_changements.accepter_changements(
                s,
                edr_changements.AccepterChangementsEdrIn(
                    lignes=[edr_changements.LigneAcceptationEdrIn(source_id=src.id, id_edr="DEMO-E2", genre="nom_change", empreinte=p_e2.empreinte)]
                ),
                scope_e1,
                acteur="zz_test_it",
                account_id=env["it_id"],
                maintenant=_NOW,
            )
        assert exc.value.status_code == 404
        assert "SECRET" not in str(exc.value.detail)
        assert "DEMO-SN" not in str(exc.value.detail)


def test_securite_navigateur_ne_peut_pas_envoyer_valeur_a_ecrire():
    with pytest.raises(ValidationError):
        edr_changements.LigneAcceptationEdrIn(
            source_id=1,
            id_edr="DEMO-1",
            genre="nom_change",
            empreinte="a" * 64,
            identifiant_interne="FORGED",
        )
    with pytest.raises(ValidationError):
        edr_changements.LigneAcceptationEdrIn(
            source_id=1,
            id_edr="DEMO-1",
            genre="serie_changee",
            empreinte="a" * 64,
            numero_serie="FORGED",
        )


def test_c12_fiche_modifiee_entre_affichage_et_clic_409(env):
    with Session(env["engine"]) as s:
        src = _activer_source(s)
        asset = Asset(
            type="PC portable",
            identifiant_interne="ZZ-TEST-C12-ORIG",
            numero_serie="DEMO-SN-C12",
            entite_id=env["e1_id"],
        )
        s.add(asset)
        s.flush()
        s.add(EdrSuivi(source_id=src.id, id_edr="DEMO-C12", asset_id=asset.id, nom_reference="ZZ-TEST-C12-ORIG", serie_reference="DEMO-SN-C12"))
        s.add(EdrMachine(source_id=src.id, id_edr="DEMO-C12", nom_hote="ZZ-TEST-C12-EDR", numero_serie="DEMO-SN-C12", os_type="desktop", os_nom="Windows 11", derniere_vue_le=_NOW))
        s.commit()

        p = next(x for x in edr_changements.calculer_changements(s, _SCOPE_TOUT, maintenant=_NOW).propositions if x.genre == "nom_change")

        # Quelqu'un modifie identifiant_interne de la fiche entre-temps
        asset.identifiant_interne = "ZZ-TEST-C12-MANUEL"
        s.add(asset)
        s.commit()

        code, bilan = edr_changements.accepter_changements(
            s,
            edr_changements.AccepterChangementsEdrIn(
                lignes=[edr_changements.LigneAcceptationEdrIn(source_id=src.id, id_edr="DEMO-C12", genre="nom_change", empreinte=p.empreinte_acceptation)]
            ),
            _SCOPE_TOUT,
            acteur="zz_test_it",
            account_id=env["it_id"],
            maintenant=_NOW,
        )
        assert code == 409
        assert bilan.nb_appliques == 0
        assert bilan.nb_conflits == 1
        s.expire_all()
        assert s.get(Asset, asset.id).identifiant_interne == "ZZ-TEST-C12-MANUEL"


def test_concurrence_integrity_error_devient_conflit_pas_500(env, monkeypatch):
    with Session(env["engine"]) as s:
        src = _activer_source(s)
        asset = Asset(
            type="PC portable",
            identifiant_interne="ZZ-TEST-RACE",
            numero_serie="DEMO-SN-OLD",
            entite_id=env["e1_id"],
        )
        s.add(asset)
        s.flush()
        s.add(EdrSuivi(source_id=src.id, id_edr="DEMO-RACE", asset_id=asset.id, nom_reference="ZZ-TEST-RACE", serie_reference="DEMO-SN-OLD"))
        s.add(EdrMachine(source_id=src.id, id_edr="DEMO-RACE", nom_hote="ZZ-TEST-RACE", numero_serie="DEMO-SN-RACE", os_type="desktop", os_nom="Windows 11", derniere_vue_le=_NOW))
        s.commit()

        p = next(x for x in edr_changements.calculer_changements(s, _SCOPE_TOUT, maintenant=_NOW).propositions if x.genre == "serie_changee")

        orig_flush = s.flush

        def _flush_conflit(*args, **kwargs):
            if s.dirty or s.new:
                raise IntegrityError("UPDATE assets", {}, Exception("UNIQUE constraint failed: assets.numero_serie"))
            return orig_flush(*args, **kwargs)

        monkeypatch.setattr(s, "flush", _flush_conflit)
        code, bilan = edr_changements.accepter_changements(
            s,
            edr_changements.AccepterChangementsEdrIn(
                lignes=[edr_changements.LigneAcceptationEdrIn(source_id=src.id, id_edr="DEMO-RACE", genre="serie_changee", empreinte=p.empreinte_acceptation)]
            ),
            _SCOPE_TOUT,
            acteur="zz_test_it",
            account_id=env["it_id"],
            maintenant=_NOW,
        )
        monkeypatch.setattr(s, "flush", orig_flush)
        assert code == 409
        assert bilan.nb_appliques == 0
        assert bilan.nb_conflits == 1
        assert bilan.resultats[0].statut == "conflit"


def test_securite_serie_double_candidat_hors_portee_404_neutre(env):
    with Session(env["engine"]) as s:
        src = _activer_source(s)
        a_e1 = Asset(type="PC fixe", identifiant_interne="ZZ-TEST-CE1", numero_serie="DEMO-SN-CROSS", entite_id=env["e1_id"])
        a_e2 = Asset(type="PC fixe", identifiant_interne="ZZ-TEST-CE2", numero_serie="DEMO-SN-CROSS2", entite_id=env["e2_id"])
        s.add_all([a_e1, a_e2])
        s.flush()
        # Deux machines EDR avec la meme serie correspondant a a_e2 (hors portee E1)
        s.add_all([
            EdrMachine(source_id=src.id, id_edr="DEMO-CR-1", nom_hote="ZZ-TEST-CR1", numero_serie="DEMO-SN-CROSS2", os_type="desktop", os_nom="Windows 11", derniere_vue_le=_NOW),
            EdrMachine(source_id=src.id, id_edr="DEMO-CR-2", nom_hote="ZZ-TEST-CR2", numero_serie="DEMO-SN-CROSS2", os_type="desktop", os_nom="Windows 11", derniere_vue_le=_NOW),
        ])
        s.commit()

        p = next(x for x in edr_changements.calculer_changements(s, _SCOPE_TOUT, maintenant=_NOW).propositions if x.id_edr == "DEMO-CR-1")
        scope_e1 = Scope(globale=False, ids=frozenset({env["e1_id"]}))

        # Tenter d'accepter avec a_e2 (hors portee) -> 404 neutre
        with pytest.raises(HTTPException) as exc1:
            edr_changements.accepter_changements(
                s,
                edr_changements.AccepterChangementsEdrIn(
                    lignes=[edr_changements.LigneAcceptationEdrIn(source_id=src.id, id_edr="DEMO-CR-1", genre="serie_double", empreinte=p.empreinte, asset_id=a_e2.id)]
                ),
                scope_e1,
                acteur="zz_test_it",
                account_id=env["it_id"],
                maintenant=_NOW,
            )
        assert exc1.value.status_code == 404

        # Tenter d'accepter avec a_e1 (dans sa portee mais machine hors portee) -> 404 neutre
        with pytest.raises(HTTPException) as exc2:
            edr_changements.accepter_changements(
                s,
                edr_changements.AccepterChangementsEdrIn(
                    lignes=[edr_changements.LigneAcceptationEdrIn(source_id=src.id, id_edr="DEMO-CR-1", genre="serie_double", empreinte=p.empreinte, asset_id=a_e1.id)]
                ),
                scope_e1,
                acteur="zz_test_it",
                account_id=env["it_id"],
                maintenant=_NOW,
            )
        assert exc2.value.status_code == 404


def test_ordre_verrous_accepter_changements(env, monkeypatch):
    appels: list[str] = []
    orig_brique = edr_socle.verrouiller_brique
    orig_machines = edr_changements.verrouiller_edr_machines
    orig_materiels = edr_changements.verrouiller_materiels_vises
    orig_sceller = edr_changements.sceller

    monkeypatch.setattr(edr_socle, "verrouiller_brique", lambda s: (appels.append("brique"), orig_brique(s))[1])
    monkeypatch.setattr(edr_changements, "verrouiller_edr_machines", lambda *a, **kw: (appels.append("edr_machines"), orig_machines(*a, **kw))[1])
    monkeypatch.setattr(edr_changements, "verrouiller_materiels_vises", lambda *a, **kw: (appels.append("materiels"), orig_materiels(*a, **kw))[1])
    monkeypatch.setattr(edr_changements, "sceller", lambda *a, **kw: (appels.append("sceller"), orig_sceller(*a, **kw))[1])

    with Session(env["engine"]) as s:
        src = _activer_source(s)
        asset = Asset(type="PC portable", identifiant_interne="ZZ-TEST-LK-1", numero_serie="DEMO-SN-LK1", entite_id=env["e1_id"])
        s.add(asset)
        s.flush()
        s.add(EdrSuivi(source_id=src.id, id_edr="DEMO-LK-1", asset_id=asset.id, nom_reference="ZZ-TEST-LK-1", serie_reference="DEMO-SN-LK1"))
        s.add(EdrMachine(source_id=src.id, id_edr="DEMO-LK-1", nom_hote="ZZ-TEST-LK-2", numero_serie="DEMO-SN-LK1", os_type="desktop", os_nom="Windows 11", derniere_vue_le=_NOW))
        s.commit()

        p = next(x for x in edr_changements.calculer_changements(s, _SCOPE_TOUT, maintenant=_NOW).propositions if x.genre == "nom_change")
        code, _ = edr_changements.accepter_changements(
            s,
            edr_changements.AccepterChangementsEdrIn(
                lignes=[edr_changements.LigneAcceptationEdrIn(source_id=src.id, id_edr="DEMO-LK-1", genre="nom_change", empreinte=p.empreinte_acceptation)]
            ),
            _SCOPE_TOUT,
            acteur="zz_test_it",
            account_id=env["it_id"],
            maintenant=_NOW,
        )
        assert code == 200
        assert appels == ["brique", "edr_machines", "materiels", "sceller"]


def test_plus_vue_unitaire_et_nom_change_plus_de_200_lignes_422(env):
    with Session(env["engine"]) as s:
        src = _activer_source(s)
        s.commit()
        with pytest.raises(HTTPException) as exc1:
            edr_changements.accepter_changements(
                s,
                edr_changements.AccepterChangementsEdrIn(
                    lignes=[edr_changements.LigneAcceptationEdrIn(source_id=src.id, id_edr="DEMO-PV", genre="plus_vue", empreinte="a" * 64)]
                ),
                _SCOPE_TOUT,
                acteur="zz_test_it",
                account_id=env["it_id"],
                maintenant=_NOW,
            )
        assert exc1.value.status_code == 422

        lignes_201 = [
            edr_changements.LigneAcceptationEdrIn(source_id=src.id, id_edr=f"DEMO-N-{i}", genre="nom_change", empreinte="a" * 64)
            for i in range(201)
        ]
        with pytest.raises(HTTPException) as exc2:
            edr_changements.accepter_changements(
                s,
                edr_changements.AccepterChangementsEdrIn(lignes=lignes_201),
                _SCOPE_TOUT,
                acteur="zz_test_it",
                account_id=env["it_id"],
                maintenant=_NOW,
            )
        assert exc2.value.status_code == 422


# --- Corrections revue Codync (verrou/expire SQLite et empreinte_acceptation) ---

def test_c12_verrou_modif_sql_concurrente_nom_change_409(env, monkeypatch):
    with Session(env["engine"], expire_on_commit=False) as s:
        src = _activer_source(s)
        asset = Asset(
            type="PC portable",
            identifiant_interne="DEMO-ETIQ-100",
            numero_serie="DEMO-SN-V100",
            entite_id=env["e1_id"],
        )
        s.add(asset)
        s.flush()
        s.add(EdrSuivi(source_id=src.id, id_edr="DEMO-V100", asset_id=asset.id, nom_reference="DEMO-PC-100", serie_reference="DEMO-SN-V100"))
        s.add(EdrMachine(source_id=src.id, id_edr="DEMO-V100", nom_hote="DEMO-PC-NEW-100", numero_serie="DEMO-SN-V100", os_type="desktop", os_nom="Windows 11", derniere_vue_le=_NOW))
        s.commit()

        p = next(x for x in edr_changements.calculer_changements(s, _SCOPE_TOUT, maintenant=_NOW).propositions if x.genre == "nom_change")

        orig_lock = edr_changements.verrouiller_materiels_vises

        def _lock_et_modif_sql(session_arg, *args, **kwargs):
            session_arg.execute(
                text("UPDATE assets SET identifiant_interne = :nouv WHERE id = :aid"),
                {"nouv": "DEMO-ETIQ-CONCURRENT", "aid": asset.id},
            )
            session_arg.commit()
            return orig_lock(session_arg, *args, **kwargs)

        monkeypatch.setattr(edr_changements, "verrouiller_materiels_vises", _lock_et_modif_sql)
        code, bilan = edr_changements.accepter_changements(
            s,
            edr_changements.AccepterChangementsEdrIn(
                lignes=[edr_changements.LigneAcceptationEdrIn(source_id=src.id, id_edr="DEMO-V100", genre="nom_change", empreinte=p.empreinte_acceptation)]
            ),
            _SCOPE_TOUT,
            acteur="zz_test_it",
            account_id=env["it_id"],
            maintenant=_NOW,
        )
        assert code == 409
        assert bilan.nb_appliques == 0
        assert bilan.nb_conflits == 1
        s.expire_all()
        assert s.get(Asset, asset.id).identifiant_interne == "DEMO-ETIQ-CONCURRENT"


def test_c12_verrou_modif_sql_concurrente_serie_changee_409(env, monkeypatch):
    with Session(env["engine"], expire_on_commit=False) as s:
        src = _activer_source(s)
        asset = Asset(
            type="PC portable",
            identifiant_interne="DEMO-ETIQ-101",
            numero_serie=None,
            entite_id=env["e1_id"],
        )
        s.add(asset)
        s.flush()
        s.add(EdrSuivi(source_id=src.id, id_edr="DEMO-V101", asset_id=asset.id, nom_reference="DEMO-PC-101", serie_reference=None))
        s.add(EdrMachine(source_id=src.id, id_edr="DEMO-V101", nom_hote="DEMO-PC-101", numero_serie="DEMO-SN-EDR-101", os_type="desktop", os_nom="Windows 11", derniere_vue_le=_NOW))
        s.commit()

        p = next(x for x in edr_changements.calculer_changements(s, _SCOPE_TOUT, maintenant=_NOW).propositions if x.genre == "serie_changee")

        orig_lock = edr_changements.verrouiller_materiels_vises

        def _lock_et_modif_sql(session_arg, *args, **kwargs):
            session_arg.execute(
                text("UPDATE assets SET numero_serie = :nouv WHERE id = :aid"),
                {"nouv": "DEMO-SN-MANUEL-101", "aid": asset.id},
            )
            session_arg.commit()
            return orig_lock(session_arg, *args, **kwargs)

        monkeypatch.setattr(edr_changements, "verrouiller_materiels_vises", _lock_et_modif_sql)
        code, bilan = edr_changements.accepter_changements(
            s,
            edr_changements.AccepterChangementsEdrIn(
                lignes=[edr_changements.LigneAcceptationEdrIn(source_id=src.id, id_edr="DEMO-V101", genre="serie_changee", empreinte=p.empreinte_acceptation)]
            ),
            _SCOPE_TOUT,
            acteur="zz_test_it",
            account_id=env["it_id"],
            maintenant=_NOW,
        )
        assert code == 409
        assert bilan.nb_appliques == 0
        assert bilan.nb_conflits == 1
        s.expire_all()
        assert s.get(Asset, asset.id).numero_serie == "DEMO-SN-MANUEL-101"


def test_c13_serie_ignoree_reste_masquee_apres_acceptation_nom(env):
    with Session(env["engine"]) as s:
        src = _activer_source(s)
        asset = Asset(
            type="PC portable",
            identifiant_interne="ZZ-TEST-C13-OLD",
            numero_serie="DEMO-SN-C13-1",
            entite_id=env["e1_id"],
        )
        s.add(asset)
        s.flush()
        s.add(EdrSuivi(source_id=src.id, id_edr="DEMO-C13-1", asset_id=asset.id, nom_reference="ZZ-TEST-C13-OLD", serie_reference="DEMO-SN-C13-1"))
        s.add(EdrMachine(source_id=src.id, id_edr="DEMO-C13-1", nom_hote="ZZ-TEST-C13-NEW", numero_serie="DEMO-SN-C13-2", os_type="desktop", os_nom="Windows 11", derniere_vue_le=_NOW))
        s.commit()

        ch1 = edr_changements.calculer_changements(s, _SCOPE_TOUT, maintenant=_NOW)
        p_nom = next(x for x in ch1.propositions if x.genre == "nom_change")
        p_ser = next(x for x in ch1.propositions if x.genre == "serie_changee")

        # Ignorer la serie changee (utilise empreinte)
        edr_changements.enregistrer_decisions(
            s,
            edr_changements.DecisionChangementsEdrIn(
                lignes=[edr_changements.LigneDecisionEdrIn(source_id=src.id, id_edr="DEMO-C13-1", genre="serie_changee", empreinte=p_ser.empreinte)]
            ),
            "ignore",
            _SCOPE_TOUT,
            acteur="zz_test_it",
            account_id=env["it_id"],
            maintenant=_NOW,
        )

        # Accepter le nom change (utilise empreinte_acceptation)
        code, bilan = edr_changements.accepter_changements(
            s,
            edr_changements.AccepterChangementsEdrIn(
                lignes=[edr_changements.LigneAcceptationEdrIn(source_id=src.id, id_edr="DEMO-C13-1", genre="nom_change", empreinte=p_nom.empreinte_acceptation)]
            ),
            _SCOPE_TOUT,
            acteur="zz_test_it",
            account_id=env["it_id"],
            maintenant=_NOW,
        )
        assert code == 200
        assert bilan.nb_appliques == 1

        # La serie ignoree doit rester masquee
        ch2 = edr_changements.calculer_changements(s, _SCOPE_TOUT, maintenant=_NOW, inclure_masquees=False)
        assert not any(x.genre == "serie_changee" for x in ch2.propositions)
        ch2_toutes = edr_changements.calculer_changements(s, _SCOPE_TOUT, maintenant=_NOW, inclure_masquees=True)
        p_ser_apres = next(x for x in ch2_toutes.propositions if x.genre == "serie_changee")
        assert p_ser_apres.masquee is True
        assert p_ser_apres.decision == "ignore"


def test_c13_rattachement_ignore_reste_masque_apres_renommage_fiche_candidate_et_409_acceptation(env):
    with Session(env["engine"]) as s:
        src = _activer_source(s)
        asset = Asset(
            type="PC portable",
            identifiant_interne="ZZ-TEST-RAT-IGN",
            numero_serie=None,
            entite_id=env["e1_id"],
        )
        s.add(asset)
        s.flush()
        s.add(EdrMachine(source_id=src.id, id_edr="DEMO-RAT-IGN", nom_hote="ZZ-TEST-RAT-IGN", numero_serie="DEMO-SN-RIGN", os_type="desktop", os_nom="Windows 11", derniere_vue_le=_NOW))
        s.commit()

        ch1 = edr_changements.calculer_changements(s, _SCOPE_TOUT, maintenant=_NOW)
        p_rat = next(x for x in ch1.propositions if x.genre == "rattachement")

        edr_changements.enregistrer_decisions(
            s,
            edr_changements.DecisionChangementsEdrIn(
                lignes=[edr_changements.LigneDecisionEdrIn(source_id=src.id, id_edr="DEMO-RAT-IGN", genre="rattachement", empreinte=p_rat.empreinte)]
            ),
            "ignore",
            _SCOPE_TOUT,
            acteur="zz_test_it",
            account_id=env["it_id"],
            maintenant=_NOW,
        )

        # Renommage de la fiche candidate (meme nom court, domaine ajoute)
        asset.identifiant_interne = "ZZ-TEST-RAT-IGN.exemple.test"
        s.add(asset)
        s.commit()

        # Le rattachement ignore reste masque
        ch2 = edr_changements.calculer_changements(s, _SCOPE_TOUT, maintenant=_NOW, inclure_masquees=False)
        assert not any(x.genre == "rattachement" for x in ch2.propositions)
        ch2_toutes = edr_changements.calculer_changements(s, _SCOPE_TOUT, maintenant=_NOW, inclure_masquees=True)
        p_rat_apres = next(x for x in ch2_toutes.propositions if x.genre == "rattachement")
        assert p_rat_apres.masquee is True
        assert p_rat_apres.empreinte == p_rat.empreinte
        assert p_rat_apres.empreinte_acceptation != p_rat.empreinte_acceptation

        # Accepter avec l'ancienne empreinte_acceptation renvoie toujours 409
        code, bilan = edr_changements.accepter_changements(
            s,
            edr_changements.AccepterChangementsEdrIn(
                lignes=[edr_changements.LigneAcceptationEdrIn(source_id=src.id, id_edr="DEMO-RAT-IGN", genre="rattachement", empreinte=p_rat.empreinte_acceptation)]
            ),
            _SCOPE_TOUT,
            acteur="zz_test_it",
            account_id=env["it_id"],
            maintenant=_NOW,
        )
        assert code == 409
        assert bilan.nb_appliques == 0
        assert bilan.nb_conflits == 1


