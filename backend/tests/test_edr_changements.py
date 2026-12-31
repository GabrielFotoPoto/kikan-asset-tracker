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
"""Tests unitaires TDD du calcul en lecture seule des changements EDR (PR 1/10, criteres C1 a C10).
SQLite memoire, donnees fictives ZZ-TEST-* / DEMO-* uniquement, aucun appel reseau. ASCII strict."""
from datetime import datetime, timedelta
import os
import secrets

os.environ.setdefault("KIKAN_SECRET_KEY", secrets.token_urlsafe(48))
os.environ.setdefault("KIKAN_ENV", "development")

from fastapi import HTTPException  # noqa: E402
import pytest  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402
from sqlmodel import Session, SQLModel, create_engine, select  # noqa: E402

from app import appsettings, edr_changements, edr_connecteur_oauth_curseur, edr_import, edr_socle, edr_sync  # noqa: E402
from app.main import app  # noqa: E402
from app.models import (  # noqa: E402
    Account,
    Asset,
    AssetStatus,
    EdrDecision,
    EdrMachine,
    EdrSource,
    EdrSuivi,
    Entite,
    MachineVirtuelle,
    Role,
    VmSource,
)
from app.routers import edr_changements as router_edr_changements  # noqa: E402
from app.scope import Scope  # noqa: E402

_SCOPE_TOUT = Scope(globale=True)


@pytest.fixture
def env():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    SQLModel.metadata.create_all(engine)
    with Session(engine) as s:
        e1 = Entite(code="ZZ-TEST-EA", nom="ZZ-TEST-Entite-A")
        e2 = Entite(code="ZZ-TEST-EB", nom="ZZ-TEST-Entite-B")
        s.add(e1)
        s.add(e2)
        s.flush()
        e1_id, e2_id = int(e1.id), int(e2.id)

        comptes = {
            "it": Account(username="zz_test_it", password_hash="x", role=Role.informatique, actif=True),
            "rh": Account(username="zz_test_rh", password_hash="x", role=Role.rh, actif=True),
            "lect": Account(username="zz_test_lect", password_hash="x", role=Role.lecture, actif=True),
            "dem": Account(username="zz_test_dem", password_hash="x", role=Role.demandeur, actif=True),
        }
        for c in comptes.values():
            s.add(c)
        s.flush()
        it_id = int(comptes["it"].id)
        s.commit()

    return {"engine": engine, "e1_id": e1_id, "e2_id": e2_id, "it_id": it_id}


def _activer_source(
    session: Session,
    mode: str = "csv",
    *,
    statut: str = "ok",
    derniere_lecture: datetime | None = None,
) -> EdrSource:
    appsettings.put(session, edr_socle.CLE_ACTIF, "1")
    appsettings.put(session, edr_socle.CLE_MODE, mode)
    src = EdrSource(
        nom="ZZ-TEST-Source-EDR",
        mode=mode,
        derniere_lecture_le=derniere_lecture or datetime(2026, 12, 31, 6, 0, 0),
        dernier_statut=statut,
    )
    session.add(src)
    session.flush()
    return src


# --- C1 : Droits (rh, lecture, demandeur, jeton assistant -> 404 neutre) ---

def test_c1_roles_non_informatique_et_jeton_assistant_404(env):
    garde = router_edr_changements.INFORMATIQUE
    with Session(env["engine"]) as s:
        comptes = {c.role: c for c in s.exec(select(Account)).all()}
        for role_refuse in (Role.rh, Role.lecture, Role.demandeur):
            with pytest.raises(HTTPException) as exc:
                garde(comptes[role_refuse])
            assert exc.value.status_code == 404
        assert garde(comptes[Role.informatique]).role == Role.informatique

    # Aucune route /v1 pour les changements EDR dans cette PR (jeton assistant -> 404)
    chemins_v1 = {getattr(r, "path", "") for r in app.routes if getattr(r, "path", "").startswith("/v1/edr/")}
    assert "/v1/edr/changements" not in chemins_v1
    assert "/v1/edr/materiel/{asset_id}/vu-par-edr" not in chemins_v1


# --- C2 : Source desactivee ---

def test_c2_source_desactivee_sans_liste_ni_appel(env):
    with Session(env["engine"]) as s:
        src = EdrSource(
            nom="ZZ-TEST-Off",
            mode="csv",
            derniere_lecture_le=datetime(2026, 12, 30, 8, 0, 0),
            dernier_statut="ok",
        )
        s.add(src)
        s.flush()
        s.add(EdrMachine(
            source_id=src.id,
            id_edr="DEMO-OFF-1",
            nom_hote="ZZ-TEST-OFF-1",
            numero_serie="DEMO-SN-OFF1",
            os_type="desktop",
            os_nom="Windows 11",
        ))
        s.commit()
        it = s.exec(select(Account).where(Account.role == Role.informatique)).one()
        res = router_edr_changements.lister_changements_edr(
            genre=None,
            categorie=None,
            inclure_masquees=False,
            account=it,
            scope=_SCOPE_TOUT,
            session=s,
        )
        assert res.source_active is False
        assert res.propositions == []
        assert res.total_propositions == 0


# --- C3 : Source injoignable -> derniere copie + avertissement + aucune "Plus vue" due a la panne ---

def test_c3_source_injoignable_copie_et_pas_de_plus_vue_due_a_panne(env):
    lecture_avant_panne = datetime(2026, 12, 10, 6, 0, 0)
    maintenant = datetime(2026, 12, 31, 6, 0, 0)  # 21 jours apres (> seuil 7 jours)
    with Session(env["engine"]) as s:
        appsettings.put(s, edr_socle.CLE_SEUIL_OBSOLESCENCE_JOURS, "7")
        src = _activer_source(s, mode="api", statut="erreur", derniere_lecture=lecture_avant_panne)
        appsettings.put(
            s,
            edr_sync.CLE_API_ETAT,
            '{"dernier_statut":"erreur","dernier_motif":"Serveur injoignable","derniere_lecture_le":"2026-12-10T06:00:00Z"}',
        )
        asset = Asset(type="PC portable", identifiant_interne="ZZ-TEST-PC-010", numero_serie="DEMO-SN-0010", entite_id=env["e1_id"])
        s.add(asset)
        s.flush()
        s.add(EdrMachine(
            source_id=src.id,
            id_edr="DEMO-EDR-010",
            nom_hote="ZZ-TEST-PC-010",
            numero_serie="DEMO-SN-0010",
            os_type="desktop",
            os_nom="Windows 11",
            derniere_vue_le=lecture_avant_panne,
        ))
        s.add(EdrMachine(
            source_id=src.id,
            id_edr="DEMO-EDR-NEW",
            nom_hote="ZZ-TEST-NEW-01",
            numero_serie="DEMO-SN-NEW1",
            os_type="desktop",
            os_nom="Windows 11",
            derniere_vue_le=lecture_avant_panne,
        ))
        s.commit()

        res = edr_changements.calculer_changements(s, _SCOPE_TOUT, maintenant=maintenant)
        assert res.source_active is True
        assert res.source_injoignable is True
        assert res.derniere_lecture_le is not None
        assert res.avertissement
        genres = [p.genre for p in res.propositions]
        assert "nouvelle_machine" in genres
        assert "plus_vue" not in genres


# --- C4 : Synchronisation n'ecrit ni ne modifie aucune fiche Asset ---

def test_c4_synchronisation_ne_touche_pas_aux_fiches_materiel(env):
    with Session(env["engine"]) as s:
        asset = Asset(
            type="PC portable",
            identifiant_interne="ZZ-TEST-PC-001",
            numero_serie="DEMO-SN-0001",
            marque="DemoMarque",
            modele="DemoModele",
            statut=AssetStatus.stock,
            entite_id=env["e1_id"],
        )
        s.add(asset)
        s.commit()
        maj_avant = asset.maj_le
        aid = int(asset.id)

        csv_bytes = (
            "id_edr;nom_hote;numero_serie;os_type;os_nom;os_version;derniere_vue_le\n"
            "DEMO-1;ZZ-TEST-RENOMME;DEMO-SN-0001;desktop;Windows 11;10.0.22631;2026-12-31T06:00:00Z\n"
            "DEMO-2;ZZ-TEST-ABSENT;DEMO-SN-9999;desktop;Windows 11;10.0.22631;2026-12-31T06:00:00Z\n"
        ).encode("utf-8")
        demande = edr_import.DemandeImportEdr(source_nom="ZZ-TEST-CSV")
        ap = edr_import.apercu(s, csv_bytes, demande)
        demande.attendu = ap["empreinte"]
        edr_import.importer(s, csv_bytes, demande, "zz_test_it")

        appsettings.put(s, edr_socle.CLE_ACTIF, "1")
        appsettings.put(s, edr_socle.CLE_MODE, "csv")
        s.commit()

        edr_changements.calculer_changements(s, _SCOPE_TOUT, maintenant=datetime(2026, 12, 31, 7, 0, 0))

        tous = s.exec(select(Asset)).all()
        assert len(tous) == 1
        assert tous[0].id == aid
        assert tous[0].identifiant_interne == "ZZ-TEST-PC-001"
        assert tous[0].numero_serie == "DEMO-SN-0001"
        assert tous[0].statut == AssetStatus.stock
        assert tous[0].maj_le == maj_avant

        m1 = s.exec(select(EdrMachine).where(EdrMachine.id_edr == "DEMO-1")).one()
        assert m1.os_type == "desktop"
        assert m1.os_version == "10.0.22631"


# --- C5 : Premier passage -> nouvelles machines + mobiles sans serie a part jamais pre-coches ---

def test_c5_premier_passage_nouvelles_machines_et_mobiles_sans_serie(env):
    now = datetime(2026, 12, 31, 6, 0, 0)
    with Session(env["engine"]) as s:
        src = _activer_source(s, derniere_lecture=now)
        s.add(EdrMachine(source_id=src.id, id_edr="DEMO-PC-1", nom_hote="ZZ-TEST-PC-001", numero_serie="DEMO-SN-0001", os_type="desktop", os_nom="Windows 11", os_version="10.0.22631", derniere_vue_le=now))
        s.add(EdrMachine(source_id=src.id, id_edr="DEMO-SRV-1", nom_hote="ZZ-TEST-SRV-001", numero_serie="DEMO-SN-0101", os_type="server", os_nom="Windows Server 2022", derniere_vue_le=now))
        s.add(EdrMachine(source_id=src.id, id_edr="DEMO-MOB-1", nom_hote="ZZ-TEST-MOB-001", numero_serie=None, os_type="mobile", os_nom="Android 15", derniere_vue_le=now))
        s.add(EdrMachine(source_id=src.id, id_edr="DEMO-INC-1", nom_hote="ZZ-TEST-INC-001", numero_serie="DEMO-SN-0201", os_type=None, os_nom=None, derniere_vue_le=now))
        vm_src = VmSource(nom="ZZ-TEST-HV", genre="fichier")
        s.add(vm_src)
        s.flush()
        s.add(MachineVirtuelle(source_id=vm_src.id, id_externe="DEMO-VM-EXT-1", nom="ZZ-TEST-VM-001"))
        s.add(EdrMachine(source_id=src.id, id_edr="DEMO-VM-1", nom_hote="ZZ-TEST-VM-001", numero_serie="DEMO-SN-0301", os_type="server", os_nom="Windows Server 2025", derniere_vue_le=now))
        s.commit()

        res = edr_changements.calculer_changements(s, _SCOPE_TOUT, maintenant=now)
        par_id = {p.id_edr: p for p in res.propositions}
        assert set(par_id.keys()) == {"DEMO-PC-1", "DEMO-SRV-1", "DEMO-MOB-1", "DEMO-INC-1", "DEMO-VM-1"}
        assert all(p.genre == "nouvelle_machine" for p in par_id.values())

        assert par_id["DEMO-PC-1"].categorie == "poste"
        assert par_id["DEMO-PC-1"].etat == "absente"
        assert par_id["DEMO-PC-1"].preselectionnable is True
        assert par_id["DEMO-PC-1"].groupable is True

        assert par_id["DEMO-MOB-1"].categorie == "mobile"
        assert par_id["DEMO-MOB-1"].etat == "sans_serie"
        assert par_id["DEMO-MOB-1"].preselectionnable is False
        assert par_id["DEMO-MOB-1"].a_part is True

        assert par_id["DEMO-SRV-1"].categorie == "serveur"
        assert par_id["DEMO-SRV-1"].etat == "serveur"
        assert par_id["DEMO-SRV-1"].preselectionnable is False
        assert par_id["DEMO-VM-1"].etat == "vm"
        assert par_id["DEMO-VM-1"].preselectionnable is False
        assert par_id["DEMO-INC-1"].categorie == "a_classer"
        assert par_id["DEMO-INC-1"].preselectionnable is False


# --- C6 : Serie existante (casse ignoree) -> aucune Nouvelle machine, rattachee, fiche intacte ---

def test_c6_serie_existante_casse_ignoree_rattachee_sans_modification(env):
    now = datetime(2026, 12, 31, 6, 0, 0)
    with Session(env["engine"]) as s:
        src = _activer_source(s, derniere_lecture=now)
        asset = Asset(
            type="PC portable",
            identifiant_interne="ZZ-TEST-ETIQUETTE-01",
            numero_serie="DEMO-SN-0006",
            entite_id=env["e1_id"],
        )
        s.add(asset)
        s.flush()
        aid = int(asset.id)
        s.add(EdrMachine(
            source_id=src.id,
            id_edr="DEMO-EDR-006",
            nom_hote="ZZ-TEST-HOST-DIFFERENT",
            numero_serie="demo-sn-0006",
            os_type="desktop",
            os_nom="Windows 11",
            derniere_vue_le=now,
        ))
        s.commit()

        res = edr_changements.calculer_changements(s, _SCOPE_TOUT, maintenant=now)
        assert res.propositions == []
        assert len(res.rattachees) == 1
        assert res.rattachees[0].id_edr == "DEMO-EDR-006"
        assert res.rattachees[0].asset_id == aid

        s.refresh(asset)
        assert asset.identifiant_interne == "ZZ-TEST-ETIQUETTE-01"
        assert asset.numero_serie == "DEMO-SN-0006"


# --- C7 : Rattachement + nom d'hote qui change -> Nom change (avant/apres) ---

def test_c7_nom_change_apres_rattachement(env):
    now = datetime(2026, 12, 31, 6, 0, 0)
    with Session(env["engine"]) as s:
        src = _activer_source(s, derniere_lecture=now)
        asset = Asset(type="PC portable", identifiant_interne="ZZ-TEST-PC-020", numero_serie="DEMO-SN-0020", entite_id=env["e1_id"])
        mob_asset = Asset(type="Telephone", identifiant_interne="ZZ-TEST-MOB-020", numero_serie="DEMO-SN-M020", entite_id=env["e1_id"])
        s.add(asset)
        s.add(mob_asset)
        s.flush()
        s.add(EdrSuivi(source_id=src.id, id_edr="DEMO-EDR-020", asset_id=asset.id, nom_reference="ZZ-TEST-PC-020", serie_reference="DEMO-SN-0020"))
        s.add(EdrMachine(source_id=src.id, id_edr="DEMO-EDR-020", nom_hote="ZZ-TEST-PC-120", numero_serie="DEMO-SN-0020", os_type="desktop", os_nom="Windows 11", derniere_vue_le=now))
        s.add(EdrSuivi(source_id=src.id, id_edr="DEMO-EDR-M20", asset_id=mob_asset.id, nom_reference="ZZ-TEST-MOB-OLD", serie_reference="DEMO-SN-M020"))
        s.add(EdrMachine(source_id=src.id, id_edr="DEMO-EDR-M20", nom_hote="ZZ-TEST-MOB-NEW", numero_serie="DEMO-SN-M020", os_type="mobile", os_nom="Android 15", derniere_vue_le=now))
        s.commit()

        res = edr_changements.calculer_changements(s, _SCOPE_TOUT, maintenant=now)
        assert len(res.propositions) == 1
        p = res.propositions[0]
        assert p.genre == "nom_change"
        assert p.asset_id == asset.id
        assert p.avant == "ZZ-TEST-PC-020"
        assert p.apres == "ZZ-TEST-PC-120"
        assert p.groupable is True


# --- C8 : Systeme ou derniere vue qui change -> aucune proposition, Vu par l'EDR a jour ---

def test_c8_systeme_ou_derniere_vue_sans_proposition_et_vu_par_edr_a_jour(env):
    now = datetime(2026, 12, 31, 6, 0, 0)
    with Session(env["engine"]) as s:
        src = _activer_source(s, derniere_lecture=now)
        asset = Asset(type="PC portable", identifiant_interne="ZZ-TEST-PC-030", numero_serie="DEMO-SN-0030", entite_id=env["e1_id"])
        s.add(asset)
        s.flush()
        aid = int(asset.id)
        s.add(EdrSuivi(source_id=src.id, id_edr="DEMO-EDR-030", asset_id=aid, nom_reference="ZZ-TEST-PC-030", serie_reference="DEMO-SN-0030"))
        s.add(EdrMachine(
            source_id=src.id,
            id_edr="DEMO-EDR-030",
            nom_hote="ZZ-TEST-PC-030",
            numero_serie="DEMO-SN-0030",
            os_type="desktop",
            os_nom="Windows 11",
            os_version="10.0.26100",
            derniere_vue_le=now,
        ))
        s.commit()

        res = edr_changements.calculer_changements(s, _SCOPE_TOUT, maintenant=now)
        assert res.propositions == []

        it = s.exec(select(Account).where(Account.role == Role.informatique)).one()
        vu = router_edr_changements.lire_vu_par_edr(aid, account=it, scope=_SCOPE_TOUT, session=s)
        assert vu.vu is True
        assert vu.os_nom == "Windows 11"
        assert vu.os_type == "desktop"
        assert vu.os_version == "10.0.26100"
        assert vu.derniere_vue_le and vu.derniere_vue_le.startswith("2026-12-31T06:00:00")


# --- C9 : Deux fiches possibles ou deux machines de meme serie -> conflit non cochable en lot ---

def test_c9_conflits_non_cochables_en_lot(env):
    now = datetime(2026, 12, 31, 6, 0, 0)
    with Session(env["engine"]) as s:
        src = _activer_source(s, derniere_lecture=now)
        s.add(EdrMachine(source_id=src.id, id_edr="DEMO-DUP-1", nom_hote="ZZ-TEST-DUP-1", numero_serie="DEMO-SN-DUP", os_type="desktop", os_nom="Windows 11", derniere_vue_le=now))
        s.add(EdrMachine(source_id=src.id, id_edr="DEMO-DUP-2", nom_hote="ZZ-TEST-DUP-2", numero_serie="demo-sn-dup", os_type="desktop", os_nom="Windows 11", derniere_vue_le=now))
        a1 = Asset(type="PC portable", identifiant_interne="ZZ-TEST-AMB", numero_serie="DEMO-SN-A1", entite_id=env["e1_id"])
        a2 = Asset(type="PC fixe", identifiant_interne="ZZ-TEST-AMB.local", numero_serie="DEMO-SN-A2", entite_id=env["e1_id"])
        s.add(a1)
        s.add(a2)
        s.flush()
        s.add(EdrMachine(source_id=src.id, id_edr="DEMO-AMB-1", nom_hote="ZZ-TEST-AMB", numero_serie="DEMO-SN-AUTRE", os_type="desktop", os_nom="Windows 11", derniere_vue_le=now))
        s.commit()

        res = edr_changements.calculer_changements(s, _SCOPE_TOUT, maintenant=now)
        par_id = {p.id_edr: p for p in res.propositions}

        assert par_id["DEMO-DUP-1"].genre == "serie_double"
        assert par_id["DEMO-DUP-1"].groupable is False
        assert par_id["DEMO-DUP-1"].preselectionnable is False
        assert par_id["DEMO-DUP-2"].genre == "serie_double"
        assert par_id["DEMO-DUP-2"].groupable is False
        assert par_id["DEMO-DUP-2"].preselectionnable is False

        assert par_id["DEMO-AMB-1"].genre == "rattachement"
        assert par_id["DEMO-AMB-1"].groupable is False
        assert par_id["DEMO-AMB-1"].preselectionnable is False
        assert set(par_id["DEMO-AMB-1"].candidats_asset_ids) == {a1.id, a2.id}


# --- C10 : Machine non vue depuis plus de N jours -> Plus vue, fiche et statut inchanges ---

def test_c10_plus_vue_depuis_plus_de_n_jours(env):
    now = datetime(2026, 12, 31, 6, 0, 0)
    ancien = now - timedelta(days=20)
    with Session(env["engine"]) as s:
        appsettings.put(s, edr_socle.CLE_SEUIL_OBSOLESCENCE_JOURS, "7")
        src = _activer_source(s, derniere_lecture=now)
        asset = Asset(
            type="PC portable",
            identifiant_interne="ZZ-TEST-PC-050",
            numero_serie="DEMO-SN-0050",
            statut=AssetStatus.affecte,
            entite_id=env["e1_id"],
        )
        s.add(asset)
        s.flush()
        s.add(EdrMachine(
            source_id=src.id,
            id_edr="DEMO-EDR-050",
            nom_hote="ZZ-TEST-PC-050",
            numero_serie="DEMO-SN-0050",
            os_type="desktop",
            os_nom="Windows 11",
            derniere_vue_le=ancien,
        ))
        s.commit()

        res = edr_changements.calculer_changements(s, _SCOPE_TOUT, maintenant=now)
        assert len(res.propositions) == 1
        p = res.propositions[0]
        assert p.genre == "plus_vue"
        assert p.asset_id == asset.id
        assert p.groupable is False
        assert p.preselectionnable is False
        assert p.jours_absence == 20

        s.refresh(asset)
        assert asset.statut == AssetStatus.affecte
        assert asset.identifiant_interne == "ZZ-TEST-PC-050"


# --- Decisions (edr_decisions) respectees en lecture seule ---

def test_decisions_masquent_jusqua_changement_ou_expiration(env):
    now = datetime(2026, 12, 31, 6, 0, 0)
    with Session(env["engine"]) as s:
        src = _activer_source(s, derniere_lecture=now)
        s.add(EdrMachine(source_id=src.id, id_edr="DEMO-IGN-1", nom_hote="ZZ-TEST-IGN-1", numero_serie="DEMO-SN-IGN1", os_type="desktop", os_nom="Windows 11", derniere_vue_le=now))
        s.add(EdrMachine(source_id=src.id, id_edr="DEMO-TARD-1", nom_hote="ZZ-TEST-TARD-1", numero_serie="DEMO-SN-TARD1", os_type="desktop", os_nom="Windows 11", derniere_vue_le=now))
        s.commit()

        r1 = edr_changements.calculer_changements(s, _SCOPE_TOUT, maintenant=now)
        emp = {p.id_edr: p.empreinte for p in r1.propositions}

        s.add(EdrDecision(source_id=src.id, id_edr="DEMO-IGN-1", genre="nouvelle_machine", empreinte=emp["DEMO-IGN-1"], decision="ignore", auteur_account_id=env["it_id"], decide_le=now))
        s.add(EdrDecision(source_id=src.id, id_edr="DEMO-TARD-1", genre="nouvelle_machine", empreinte=emp["DEMO-TARD-1"], decision="plus_tard", jusqu_au=now + timedelta(days=7), auteur_account_id=env["it_id"], decide_le=now))
        s.commit()

        r2 = edr_changements.calculer_changements(s, _SCOPE_TOUT, maintenant=now)
        assert r2.propositions == []
        assert r2.nb_masquees == 2

        r3 = edr_changements.calculer_changements(s, _SCOPE_TOUT, maintenant=now + timedelta(days=8))
        assert [p.id_edr for p in r3.propositions] == ["DEMO-TARD-1"]
        assert r3.nb_masquees == 1


# --- Cloisonnement par entite (Scope) ---

def test_cloisonnement_entite_ne_fuit_pas_hors_perimetre(env):
    now = datetime(2026, 12, 31, 6, 0, 0)
    with Session(env["engine"]) as s:
        src = _activer_source(s, derniere_lecture=now)
        a1 = Asset(type="PC portable", identifiant_interne="ZZ-TEST-E1", numero_serie="DEMO-SN-E1", entite_id=env["e1_id"])
        a2 = Asset(type="PC portable", identifiant_interne="ZZ-TEST-E2", numero_serie="DEMO-SN-E2", entite_id=env["e2_id"])
        s.add(a1)
        s.add(a2)
        s.flush()
        s.add(EdrSuivi(source_id=src.id, id_edr="DEMO-E1", asset_id=a1.id, nom_reference="ZZ-TEST-E1", serie_reference="DEMO-SN-E1"))
        s.add(EdrSuivi(source_id=src.id, id_edr="DEMO-E2", asset_id=a2.id, nom_reference="ZZ-TEST-E2", serie_reference="DEMO-SN-E2"))
        s.add(EdrMachine(source_id=src.id, id_edr="DEMO-E1", nom_hote="ZZ-TEST-E1-NEW", numero_serie="DEMO-SN-E1", os_type="desktop", os_nom="Windows 11", derniere_vue_le=now))
        s.add(EdrMachine(source_id=src.id, id_edr="DEMO-E2", nom_hote="ZZ-TEST-E2-NEW", numero_serie="DEMO-SN-E2", os_type="desktop", os_nom="Windows 11", derniere_vue_le=now))
        s.add(EdrMachine(source_id=src.id, id_edr="DEMO-HORS", nom_hote="ZZ-TEST-HORS", numero_serie="DEMO-SN-HORS", os_type="desktop", os_nom="Windows 11", derniere_vue_le=now))
        s.commit()

        scope_e1 = Scope(globale=False, ids=frozenset({env["e1_id"]}))
        res = edr_changements.calculer_changements(s, scope_e1, maintenant=now)
        assert [p.id_edr for p in res.propositions] == ["DEMO-E1"]

        with pytest.raises(HTTPException) as exc:
            edr_changements.vu_par_edr(s, int(a2.id), scope_e1)
        assert exc.value.status_code == 404


# --- Connecteur API : capture os_type et os_version, jamais last_user ---

def test_connecteur_api_capture_os_type_et_os_version():
    class _FauxClient:
        def requete(self, methode, chemin, *, headers=None, body=None, partie="api"):
            if chemin == edr_connecteur_oauth_curseur.CHEMIN_TOKEN:
                return 200, b'{"access_token":"tok"}'
            if chemin == edr_connecteur_oauth_curseur.CHEMIN_ENDPOINTS:
                return 200, (
                    b'{"endpoints":[{"agent":{"machine_id":"DEMO-API-1","host_name":"ZZ-TEST-API-1",'
                    b'"serial_number":"DEMO-SN-API1","last_user":"EXEMPLE\\\\z.test",'
                    b'"os_info":{"os_type":"desktop","os_release_name":"Windows 11","os_version":"10.0.22631"}},'
                    b'"machine":{"last_day_seen":"2026-12-31T06:00:00Z"}}]}'
                )
            return 200, b'{"results":[],"assets":[]}'

    conn = edr_connecteur_oauth_curseur.ConnecteurOAuthCurseur()
    col = conn.collecter(
        _FauxClient(),
        client_id="cid",
        client_secret="csec",
        account_id="acc",
        lire_cves=False,
        lire_logiciels=False,
    )
    assert len(col.machines) == 1
    m = col.machines[0]
    assert m.os_type == "desktop"
    assert m.os_nom == "Windows 11"
    assert m.os_version == "10.0.22631"
    assert not hasattr(m, "last_user")
