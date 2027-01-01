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
"""Tests unitaires TDD des gestes changements EDR et purges associees (PR 2/10).
Couvre purge sources coupees, conservation suivi/decisions, ecriture edr_suivi par serie,
acceptation nouvelles machines (C11, C12, C15-C18), Ignorer/Plus tard (C13, C14),
droits et cloisonnement (C1), et regle mobile sans nom d'hote. SQLite memoire, ASCII strict."""
from datetime import datetime, timedelta
import inspect
import os
import secrets

os.environ.setdefault("KIKAN_SECRET_KEY", secrets.token_urlsafe(48))
os.environ.setdefault("KIKAN_ENV", "development")

from fastapi import HTTPException  # noqa: E402
import pytest  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402
from sqlmodel import Session, SQLModel, create_engine, select  # noqa: E402

from app import (  # noqa: E402
    appsettings,
    edr_changements,
    edr_import,
    edr_socle,
    reminders,
)
from app.main import app  # noqa: E402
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
from app.routers import edr_changements as router_edr_changements  # noqa: E402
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

        t_pc = AssetType(nom="PC portable", actif=True)
        t_tel = AssetType(nom="Smartphone", actif=True)
        t_inactif = AssetType(nom="Ancien type", actif=False)
        s.add_all([t_pc, t_tel, t_inactif])

        it = Account(username="zz_test_it", password_hash="x", role=Role.informatique, actif=True)
        rh = Account(username="zz_test_rh", password_hash="x", role=Role.rh, actif=True)
        lect = Account(username="zz_test_lect", password_hash="x", role=Role.lecture, actif=True)
        dem = Account(username="zz_test_dem", password_hash="x", role=Role.demandeur, actif=True)
        s.add_all([it, rh, lect, dem])
        s.flush()
        it_id = int(it.id)
        s.commit()

    return {"engine": engine, "e1_id": e1_id, "e2_id": e2_id, "it_id": it_id}


def _activer_source(
    session: Session,
    mode: str = "csv",
    *,
    nom: str = "ZZ-TEST-Source-EDR",
    derniere_lecture: datetime | None = None,
) -> EdrSource:
    appsettings.put(session, edr_socle.CLE_ACTIF, "1")
    appsettings.put(session, edr_socle.CLE_MODE, mode)
    src = EdrSource(
        nom=nom,
        mode=mode,
        derniere_lecture_le=derniere_lecture or _NOW,
        dernier_statut="ok",
    )
    session.add(src)
    session.flush()
    return src


# --- 1. Purge d'une source coupee (edr_suivi + edr_decisions) ---

def test_purge_source_coupee_efface_suivi_et_decisions(env):
    with Session(env["engine"]) as s:
        src = EdrSource(
            nom="ZZ-TEST-Coupee",
            mode="csv",
            derniere_lecture_le=_NOW - timedelta(days=35),
            dernier_statut="ok",
        )
        s.add(src)
        s.flush()
        m = EdrMachine(
            source_id=src.id,
            id_edr="DEMO-CUT-1",
            nom_hote="ZZ-TEST-CUT-1",
            derniere_vue_le=_NOW - timedelta(days=35),
        )
        s.add(m)
        s.add(EdrSuivi(source_id=src.id, id_edr="DEMO-CUT-1", nom_reference="ZZ-TEST-CUT-1"))
        s.add(
            EdrDecision(
                source_id=src.id,
                id_edr="DEMO-CUT-1",
                genre="nouvelle_machine",
                empreinte="a" * 64,
                decision="ignore",
            )
        )
        s.commit()

        # Source desactivee par defaut -> purgee au-dela de 30 jours
        n = edr_import.purger_sources_non_lues(s, _NOW)
        assert n >= 1
        assert s.exec(select(EdrMachine)).all() == []
        assert s.exec(select(EdrSuivi)).all() == []
        assert s.exec(select(EdrDecision)).all() == []


def test_purge_source_coupee_efface_suivi_et_decisions_sans_machine_restante(env):
    with Session(env["engine"]) as s:
        src = EdrSource(
            nom="ZZ-TEST-Coupee-Vide",
            mode="api",
            derniere_lecture_le=_NOW - timedelta(days=40),
            dernier_statut="ok",
        )
        s.add(src)
        s.flush()
        # Plus aucune EdrMachine, mais encore des lignes edr_suivi et edr_decisions
        s.add(EdrSuivi(source_id=src.id, id_edr="DEMO-ORPH-1", nom_reference="ZZ-TEST-ORPH-1"))
        s.add(
            EdrDecision(
                source_id=src.id,
                id_edr="DEMO-ORPH-1",
                genre="nouvelle_machine",
                empreinte="b" * 64,
                decision="ignore",
            )
        )
        s.commit()

        n = edr_import.purger_sources_non_lues(s, _NOW)
        assert n >= 1
        assert s.exec(select(EdrSuivi)).all() == []
        assert s.exec(select(EdrDecision)).all() == []
        traces = s.exec(select(AuditLog).where(AuditLog.action == "edr_purge")).all()
        assert len(traces) == 1
        assert "DEMO-ORPH-1" not in (traces[0].detail or "")


# --- 2. Conservation reglable de edr_suivi et edr_decisions + purge ---

def test_reglage_conservation_suivi_defaut_et_contrainte_disparues(env):
    with Session(env["engine"]) as s:
        reg = edr_socle.lire_reglages(s)
        assert reg["conservation_suivi_jours"] == 90
        assert reg["delai_plus_tard_jours"] == 7
        assert edr_socle.conservation_suivi_jours(s) == 90

        # Refus 422 si conservation_suivi_jours < conservation_jours (30 par defaut)
        with pytest.raises(HTTPException) as exc:
            edr_socle.enregistrer_reglages(s, {"conservation_suivi_jours": 20})
        assert exc.value.status_code == 422

        # Si conservation_jours passe a 120, conservation_suivi_jours ne descend jamais en dessous
        edr_socle.enregistrer_reglages(s, {"conservation_jours": 120})
        assert edr_socle.conservation_suivi_jours(s) == 120
        assert edr_socle.lire_reglages(s)["conservation_suivi_jours"] == 120

        # Reglage valide >= conservation_jours
        edr_socle.enregistrer_reglages(s, {"conservation_suivi_jours": 180})
        assert edr_socle.conservation_suivi_jours(s) == 180

        # Baisse de conservation_suivi_jours dans DUREES_CONSERVATION
        assert "conservation_suivi_jours" in edr_socle.DUREES_CONSERVATION


def test_purge_suivi_et_decisions_survit_purge_machine_puis_efface_a_90_jours(env):
    with Session(env["engine"]) as s:
        src = _activer_source(s, derniere_lecture=_NOW)
        vue_il_y_a_35j = _NOW - timedelta(days=35)
        m = EdrMachine(
            source_id=src.id,
            id_edr="DEMO-SURV-1",
            nom_hote="ZZ-TEST-SURV-1",
            derniere_vue_le=vue_il_y_a_35j,
            disparue_le=vue_il_y_a_35j,
        )
        s.add(m)
        s.add(
            EdrSuivi(
                source_id=src.id,
                id_edr="DEMO-SURV-1",
                nom_reference="ZZ-TEST-SURV-1",
                derniere_vue_edr_le=vue_il_y_a_35j,
                maj_le=vue_il_y_a_35j,
            )
        )
        s.add(
            EdrDecision(
                source_id=src.id,
                id_edr="DEMO-SURV-1",
                genre="nouvelle_machine",
                empreinte="c" * 64,
                decision="ignore",
                decide_le=_NOW - timedelta(days=200),
                derniere_vue_edr_le=vue_il_y_a_35j,
            )
        )
        s.commit()

        # A J+35 : la machine disparue est purgee (conservation_jours = 30), mais suivi et decision survivent
        assert edr_socle.purger_disparues(s, _NOW) == 1
        assert s.exec(select(EdrMachine)).all() == []
        assert len(s.exec(select(EdrSuivi)).all()) == 1
        assert len(s.exec(select(EdrDecision)).all()) == 1

        # A J+89 depuis la derniere vue : toujours conserves
        assert edr_socle.purger_suivi_et_decisions(s, vue_il_y_a_35j + timedelta(days=89)) == 0
        assert len(s.exec(select(EdrSuivi)).all()) == 1
        assert len(s.exec(select(EdrDecision)).all()) == 1

        # A J+91 depuis la derniere vue : purges avec trace audit
        purges = edr_socle.purger_suivi_et_decisions(s, vue_il_y_a_35j + timedelta(days=91))
        assert purges == 2
        assert s.exec(select(EdrSuivi)).all() == []
        assert s.exec(select(EdrDecision)).all() == []
        assert "edr_socle.purger_suivi_et_decisions" in inspect.getsource(reminders.tick)


def test_purge_suivi_ne_touche_pas_machine_active(env):
    with Session(env["engine"]) as s:
        src = _activer_source(s, derniere_lecture=_NOW)
        # Machine active vue recemment, decision prise il y a 150 jours -> ne doit PAS etre purgee
        s.add(
            EdrMachine(
                source_id=src.id,
                id_edr="DEMO-ACT-1",
                nom_hote="ZZ-TEST-ACT-1",
                derniere_vue_le=_NOW - timedelta(days=1),
            )
        )
        s.add(
            EdrDecision(
                source_id=src.id,
                id_edr="DEMO-ACT-1",
                genre="nom_change",
                empreinte="d" * 64,
                decision="ignore",
                decide_le=_NOW - timedelta(days=150),
                derniere_vue_edr_le=_NOW - timedelta(days=150),
            )
        )
        s.commit()

        assert edr_socle.purger_suivi_et_decisions(s, _NOW) == 0
        assert len(s.exec(select(EdrDecision)).all()) == 1


# --- 3. Ecriture edr_suivi au rattachement par serie unique + C4 ---

def test_import_csv_ecrit_edr_suivi_sans_ecraser_nom_reference_ni_modifier_fiche(env):
    with Session(env["engine"]) as s:
        appsettings.put(s, edr_socle.CLE_ACTIF, "1")
        appsettings.put(s, edr_socle.CLE_MODE, "csv")
        asset = Asset(
            type="PC portable",
            identifiant_interne="ZZ-TEST-PC-ORIG",
            numero_serie="DEMO-SN-UNIQ1",
            statut=AssetStatus.affecte,
            entite_id=env["e1_id"],
        )
        s.add(asset)
        s.commit()
        asset_id = int(asset.id)

        csv1 = (
            "id_edr;nom_hote;numero_serie;os_type;os_nom\n"
            "DEMO-ID-1;ZZ-TEST-NOM-1;demo-sn-uniq1;desktop;Windows 11\n"
        ).encode("utf-8")
        dem1 = edr_import.DemandeImportEdr(source_nom="ZZ-TEST-SRC-CSV")
        ap1 = edr_import.apercu(s, csv1, dem1)
        dem1.attendu = ap1["empreinte"]
        res1 = edr_import.importer(s, csv1, dem1, "zz_test_it")
        src_id = res1["source"]["id"]

        # edr_suivi cree avec nom_reference = ZZ-TEST-NOM-1
        suivi = s.exec(select(EdrSuivi).where(EdrSuivi.source_id == src_id)).one()
        assert suivi.asset_id == asset_id
        assert suivi.nom_reference == "ZZ-TEST-NOM-1"
        assert suivi.serie_reference == "DEMO-SN-UNIQ1"

        # C4 : la fiche Asset est intacte
        s.expire_all()
        fiche = s.get(Asset, asset_id)
        assert fiche.identifiant_interne == "ZZ-TEST-PC-ORIG"
        assert fiche.numero_serie == "DEMO-SN-UNIQ1"

        # Second import : le nom d'hote change -> nom_reference ne doit PAS etre ecrase
        csv2 = (
            "id_edr;nom_hote;numero_serie;os_type;os_nom\n"
            "DEMO-ID-1;ZZ-TEST-NOM-2;demo-sn-uniq1;desktop;Windows 11\n"
        ).encode("utf-8")
        dem2 = edr_import.DemandeImportEdr(source_id=src_id)
        ap2 = edr_import.apercu(s, csv2, dem2)
        dem2.attendu = ap2["empreinte"]
        edr_import.importer(s, csv2, dem2, "zz_test_it")

        s.expire_all()
        suivi2 = s.exec(select(EdrSuivi).where(EdrSuivi.source_id == src_id)).one()
        assert suivi2.nom_reference == "ZZ-TEST-NOM-1"

        # Et donc "nom_change" apparait bien dans les propositions !
        ch = edr_changements.calculer_changements(s, _SCOPE_TOUT)
        assert any(p.genre == "nom_change" and p.avant == "ZZ-TEST-NOM-1" and p.apres == "ZZ-TEST-NOM-2" for p in ch.propositions)


def test_synchro_api_ecrit_edr_suivi_par_serie_unique_et_ignore_doublons(env):
    with Session(env["engine"]) as s:
        appsettings.put(s, edr_socle.CLE_ACTIF, "1")
        appsettings.put(s, edr_socle.CLE_MODE, "api")
        a1 = Asset(type="PC portable", identifiant_interne="ZZ-TEST-API-1", numero_serie="DEMO-SN-API1", entite_id=env["e1_id"])
        s.add(a1)
        s.commit()
        a1_id = int(a1.id)

        machines = [
            edr_import.MachineLue(
                id_edr="DEMO-API-1",
                nom_hote="ZZ-TEST-HOST-API1",
                numero_serie="DEMO-SN-API1",
                uuid_materiel=None,
                os_nom="Windows 11",
                derniere_vue_le=_NOW,
                cves=(),
                logiciels=(),
                os_type="desktop",
                os_version="23H2",
            ),
            edr_import.MachineLue(
                id_edr="DEMO-API-DUP1",
                nom_hote="ZZ-TEST-DUP1",
                numero_serie="DEMO-SN-DUP",
                uuid_materiel=None,
                os_nom="Windows 11",
                derniere_vue_le=_NOW,
                cves=(),
                logiciels=(),
                os_type="desktop",
            ),
            edr_import.MachineLue(
                id_edr="DEMO-API-DUP2",
                nom_hote="ZZ-TEST-DUP2",
                numero_serie="DEMO-SN-DUP",
                uuid_materiel=None,
                os_nom="Windows 11",
                derniere_vue_le=_NOW,
                cves=(),
                logiciels=(),
                os_type="desktop",
            ),
        ]
        statut, _compte, _alerte = edr_import.enregistrer_cliche_api(
            s,
            machines,
            nom_source="API EDR",
            cves_total=0,
            cves_ignorees=0,
            logiciels_total=0,
            sans_date=0,
            confirmer_disparitions=False,
            acteur="systeme",
        )
        s.commit()
        assert statut == "ok"

        suivis = s.exec(select(EdrSuivi)).all()
        assert len(suivis) == 1
        assert suivis[0].id_edr == "DEMO-API-1"
        assert suivis[0].asset_id == a1_id
        assert suivis[0].nom_reference == "ZZ-TEST-HOST-API1"


# --- 4. Acceptation nouvelles machines (C11, C12, C15, C16, C17, C18, regle mobile) ---

def test_c11_c17_accepter_nouvelles_machines_et_journal(env):
    with Session(env["engine"]) as s:
        src = _activer_source(s)
        s.add_all([
            EdrMachine(
                source_id=src.id,
                id_edr="DEMO-NEW-1",
                nom_hote="ZZ-TEST-POSTE-01",
                numero_serie="DEMO-SN-NEW1",
                os_type="desktop",
                os_nom="Windows 11",
                derniere_vue_le=_NOW,
            ),
            EdrMachine(
                source_id=src.id,
                id_edr="DEMO-NEW-2",
                nom_hote="ZZ-TEST-POSTE-02",
                numero_serie="DEMO-SN-NEW2",
                os_type="desktop",
                os_nom="Windows 11",
                derniere_vue_le=_NOW,
            ),
        ])
        s.commit()

        ch = edr_changements.calculer_changements(s, _SCOPE_TOUT)
        assert len(ch.propositions) == 2

        demande = edr_changements.AccepterChangementsEdrIn(
            lignes=[
                edr_changements.LigneAcceptationEdrIn(
                    source_id=p.source_id,
                    id_edr=p.id_edr,
                    genre=p.genre,
                    empreinte=p.empreinte_acceptation,
                )
                for p in ch.propositions
            ],
            type_defaut="PC portable",
            entite_id_defaut=env["e1_id"],
        )
        code, bilan = edr_changements.accepter_changements(
            s,
            demande,
            _SCOPE_TOUT,
            acteur="zz_test_it",
            account_id=env["it_id"],
            ip="127.0.0.1",
        )
        assert code == 200
        assert bilan.nb_crees == 2
        assert bilan.nb_conflits == 0
        assert len(bilan.resultats) == 2
        assert all(r.statut == "cree" and r.asset_id is not None for r in bilan.resultats)

        assets = s.exec(select(Asset).order_by(Asset.id)).all()
        assert len(assets) == 2
        assert {a.numero_serie for a in assets} == {"DEMO-SN-NEW1", "DEMO-SN-NEW2"}
        assert {a.identifiant_interne for a in assets} == {"ZZ-TEST-POSTE-01", "ZZ-TEST-POSTE-02"}
        assert all(a.statut == AssetStatus.stock and a.entite_id == env["e1_id"] for a in assets)

        # C17 : journal scelle contient auteur, date, materiel (assets/{id}), champ, avant et apres
        traces = s.exec(select(AuditLog).where(AuditLog.action == "edr_changement_accepte")).all()
        assert len(traces) == 2
        for tr in traces:
            assert tr.actor == "zz_test_it"
            assert tr.ts is not None
            assert tr.target is not None and tr.target.startswith("assets/")
            assert "type:" in (tr.detail or "")
            assert "->" in (tr.detail or "")


def test_regle7_mobile_nom_hote_jamais_dans_identifiant_ni_journal(env):
    with Session(env["engine"]) as s:
        src = _activer_source(s)
        nom_sensible = "iPhone de Camille Exemple"
        s.add(
            EdrMachine(
                source_id=src.id,
                id_edr="DEMO-MOB-1",
                nom_hote=nom_sensible,
                numero_serie="DEMO-SN-MOB1",
                os_type="mobile",
                os_nom="iOS 18",
                derniere_vue_le=_NOW,
            )
        )
        s.commit()

        ch = edr_changements.calculer_changements(s, _SCOPE_TOUT)
        p = ch.propositions[0]
        assert p.categorie == "mobile"

        demande = edr_changements.AccepterChangementsEdrIn(
            lignes=[
                edr_changements.LigneAcceptationEdrIn(
                    source_id=p.source_id,
                    id_edr=p.id_edr,
                    genre=p.genre,
                    empreinte=p.empreinte_acceptation,
                    type="Smartphone",
                    entite_id=env["e1_id"],
                )
            ]
        )
        code, bilan = edr_changements.accepter_changements(
            s, demande, _SCOPE_TOUT, acteur="zz_test_it", account_id=env["it_id"]
        )
        assert code == 200
        asset = s.get(Asset, bilan.resultats[0].asset_id)
        assert asset.identifiant_interne is None
        suivi = s.exec(select(EdrSuivi).where(EdrSuivi.id_edr == "DEMO-MOB-1")).one()
        assert suivi.nom_reference is None

        trace = s.exec(select(AuditLog).where(AuditLog.action == "edr_changement_accepte")).one()
        assert trace.target == f"assets/{asset.id}"
        assert "Camille" not in (trace.detail or "")
        assert nom_sensible not in (trace.detail or "")


def test_c12_valeur_modifiee_depuis_affichage_409_sans_ecriture(env):
    with Session(env["engine"]) as s:
        src = _activer_source(s)
        m = EdrMachine(
            source_id=src.id,
            id_edr="DEMO-C12-1",
            nom_hote="ZZ-TEST-C12-A",
            numero_serie="DEMO-SN-C12",
            os_type="desktop",
            os_nom="Windows 11",
            derniere_vue_le=_NOW,
        )
        s.add(m)
        s.commit()

        ch = edr_changements.calculer_changements(s, _SCOPE_TOUT)
        p = ch.propositions[0]

        # La machine change de nom entre l'affichage et le clic
        m.nom_hote = "ZZ-TEST-C12-B"
        s.add(m)
        s.commit()

        demande = edr_changements.AccepterChangementsEdrIn(
            lignes=[
                edr_changements.LigneAcceptationEdrIn(
                    source_id=p.source_id,
                    id_edr=p.id_edr,
                    genre=p.genre,
                    empreinte=p.empreinte_acceptation,
                )
            ],
            type_defaut="PC portable",
            entite_id_defaut=env["e1_id"],
        )
        code, bilan = edr_changements.accepter_changements(
            s, demande, _SCOPE_TOUT, acteur="zz_test_it", account_id=env["it_id"]
        )
        assert code == 409
        assert bilan.nb_crees == 0
        assert bilan.nb_conflits == 1
        assert bilan.resultats[0].statut == "conflit"
        assert bilan.resultats[0].proposition_actuelle is not None
        assert bilan.resultats[0].proposition_actuelle.nom_hote == "ZZ-TEST-C12-B"
        assert s.exec(select(Asset)).all() == []


def test_c15_autre_genre_ou_conflit_422_sans_rien_ecrire(env):
    with Session(env["engine"]) as s:
        src = _activer_source(s)
        # Une nouvelle machine valide + une machine en conflit serie_double
        s.add_all([
            EdrMachine(
                source_id=src.id,
                id_edr="DEMO-OK-1",
                nom_hote="ZZ-TEST-OK-1",
                numero_serie="DEMO-SN-OK1",
                os_type="desktop",
                os_nom="Windows 11",
                derniere_vue_le=_NOW,
            ),
            EdrMachine(
                source_id=src.id,
                id_edr="DEMO-CONF-1",
                nom_hote="ZZ-TEST-CONF-1",
                numero_serie="DEMO-SN-CONF",
                os_type="desktop",
                os_nom="Windows 11",
                derniere_vue_le=_NOW,
            ),
            EdrMachine(
                source_id=src.id,
                id_edr="DEMO-CONF-2",
                nom_hote="ZZ-TEST-CONF-2",
                numero_serie="DEMO-SN-CONF",
                os_type="desktop",
                os_nom="Windows 11",
                derniere_vue_le=_NOW,
            ),
        ])
        s.commit()

        ch = edr_changements.calculer_changements(s, _SCOPE_TOUT)
        p_ok = next(p for p in ch.propositions if p.id_edr == "DEMO-OK-1")
        p_conf = next(p for p in ch.propositions if p.id_edr == "DEMO-CONF-1")
        assert p_conf.genre == "serie_double"

        # 1. Genre autre que nouvelle_machine -> 422 sans rien ecrire
        demande = edr_changements.AccepterChangementsEdrIn(
            lignes=[
                edr_changements.LigneAcceptationEdrIn(
                    source_id=p_ok.source_id, id_edr=p_ok.id_edr, genre="nouvelle_machine", empreinte=p_ok.empreinte
                ),
                edr_changements.LigneAcceptationEdrIn(
                    source_id=p_conf.source_id, id_edr=p_conf.id_edr, genre="serie_double", empreinte=p_conf.empreinte
                ),
            ],
            type_defaut="PC portable",
            entite_id_defaut=env["e1_id"],
        )
        with pytest.raises(HTTPException) as exc:
            edr_changements.accepter_changements(s, demande, _SCOPE_TOUT, acteur="zz_test_it", account_id=env["it_id"])
        assert exc.value.status_code == 422
        assert s.exec(select(Asset)).all() == []

        # 2. Ligne declaree 'nouvelle_machine' mais qui est en fait un conflit au recalcul -> 422 sans rien ecrire
        demande2 = edr_changements.AccepterChangementsEdrIn(
            lignes=[
                edr_changements.LigneAcceptationEdrIn(
                    source_id=p_ok.source_id, id_edr=p_ok.id_edr, genre="nouvelle_machine", empreinte=p_ok.empreinte
                ),
                edr_changements.LigneAcceptationEdrIn(
                    source_id=p_conf.source_id, id_edr=p_conf.id_edr, genre="nouvelle_machine", empreinte=p_conf.empreinte
                ),
            ],
            type_defaut="PC portable",
            entite_id_defaut=env["e1_id"],
        )
        with pytest.raises(HTTPException) as exc2:
            edr_changements.accepter_changements(s, demande2, _SCOPE_TOUT, acteur="zz_test_it", account_id=env["it_id"])
        assert exc2.value.status_code == 422
        assert s.exec(select(Asset)).all() == []


def test_c16_plus_de_200_lignes_422_sans_rien_ecrire(env):
    with Session(env["engine"]) as s:
        src = _activer_source(s)
        s.commit()
        lignes = [
            edr_changements.LigneAcceptationEdrIn(
                source_id=src.id,
                id_edr=f"DEMO-LOT-{i}",
                genre="nouvelle_machine",
                empreinte="e" * 64,
            )
            for i in range(201)
        ]
        demande = edr_changements.AccepterChangementsEdrIn(
            lignes=lignes,
            type_defaut="PC portable",
            entite_id_defaut=env["e1_id"],
        )
        with pytest.raises(HTTPException) as exc:
            edr_changements.accepter_changements(s, demande, _SCOPE_TOUT, acteur="zz_test_it", account_id=env["it_id"])
        assert exc.value.status_code == 422
        assert s.exec(select(Asset)).all() == []


def test_c18_type_inactif_ou_entite_inconnue_422_sans_creation(env):
    with Session(env["engine"]) as s:
        src = _activer_source(s)
        s.add(
            EdrMachine(
                source_id=src.id,
                id_edr="DEMO-C18-1",
                nom_hote="ZZ-TEST-C18-1",
                numero_serie="DEMO-SN-C18",
                os_type="desktop",
                os_nom="Windows 11",
                derniere_vue_le=_NOW,
            )
        )
        s.commit()
        p = edr_changements.calculer_changements(s, _SCOPE_TOUT).propositions[0]

        # Type inactif
        dem_inactif = edr_changements.AccepterChangementsEdrIn(
            lignes=[edr_changements.LigneAcceptationEdrIn(source_id=p.source_id, id_edr=p.id_edr, genre=p.genre, empreinte=p.empreinte)],
            type_defaut="Ancien type",
            entite_id_defaut=env["e1_id"],
        )
        with pytest.raises(HTTPException) as exc1:
            edr_changements.accepter_changements(s, dem_inactif, _SCOPE_TOUT, acteur="zz_test_it", account_id=env["it_id"])
        assert exc1.value.status_code == 422
        assert s.exec(select(Asset)).all() == []

        # Entite inconnue
        dem_ent = edr_changements.AccepterChangementsEdrIn(
            lignes=[edr_changements.LigneAcceptationEdrIn(source_id=p.source_id, id_edr=p.id_edr, genre=p.genre, empreinte=p.empreinte)],
            type_defaut="PC portable",
            entite_id_defaut=999999,
        )
        with pytest.raises(HTTPException) as exc2:
            edr_changements.accepter_changements(s, dem_ent, _SCOPE_TOUT, acteur="zz_test_it", account_id=env["it_id"])
        assert exc2.value.status_code == 422
        assert s.exec(select(Asset)).all() == []


# --- 5. Ignorer, Plus tard, consultation et retablissement (C13, C14) ---

def test_c13_ignorer_masque_meme_empreinte_et_revient_si_valeur_change(env):
    with Session(env["engine"]) as s:
        src = _activer_source(s)
        m = EdrMachine(
            source_id=src.id,
            id_edr="DEMO-IGN-1",
            nom_hote="ZZ-TEST-IGN-A",
            numero_serie="DEMO-SN-IGN1",
            os_type="desktop",
            os_nom="Windows 11",
            derniere_vue_le=_NOW,
        )
        s.add(m)
        s.commit()

        p1 = edr_changements.calculer_changements(s, _SCOPE_TOUT, maintenant=_NOW).propositions[0]
        edr_changements.enregistrer_decisions(
            s,
            edr_changements.DecisionChangementsEdrIn(
                lignes=[
                    edr_changements.LigneDecisionEdrIn(
                        source_id=p1.source_id, id_edr=p1.id_edr, genre=p1.genre, empreinte=p1.empreinte
                    )
                ]
            ),
            "ignore",
            _SCOPE_TOUT,
            acteur="zz_test_it",
            account_id=env["it_id"],
            maintenant=_NOW,
        )

        # Meme valeur relue -> masquee
        ch2 = edr_changements.calculer_changements(s, _SCOPE_TOUT, maintenant=_NOW)
        assert ch2.total_propositions == 0
        assert ch2.nb_masquees == 1

        # Consultable dans la liste des decisions et retablissable
        decs = edr_changements.lister_decisions(s, _SCOPE_TOUT, maintenant=_NOW)
        assert len(decs) == 1
        assert decs[0].decision == "ignore"
        assert decs[0].active is True

        # Valeur change -> la proposition revient toute seule
        m.nom_hote = "ZZ-TEST-IGN-B"
        s.add(m)
        s.commit()
        ch3 = edr_changements.calculer_changements(s, _SCOPE_TOUT, maintenant=_NOW)
        assert ch3.total_propositions == 1
        assert ch3.propositions[0].nom_hote == "ZZ-TEST-IGN-B"


def test_c14_plus_tard_delai_reglable_et_retablissement(env):
    with Session(env["engine"]) as s:
        src = _activer_source(s)
        s.add(
            EdrMachine(
                source_id=src.id,
                id_edr="DEMO-PT-1",
                nom_hote="ZZ-TEST-PT-1",
                numero_serie="DEMO-SN-PT1",
                os_type="desktop",
                os_nom="Windows 11",
                derniere_vue_le=_NOW,
            )
        )
        s.commit()

        p1 = edr_changements.calculer_changements(s, _SCOPE_TOUT, maintenant=_NOW).propositions[0]
        edr_changements.enregistrer_decisions(
            s,
            edr_changements.DecisionChangementsEdrIn(
                lignes=[
                    edr_changements.LigneDecisionEdrIn(
                        source_id=p1.source_id, id_edr=p1.id_edr, genre=p1.genre, empreinte=p1.empreinte
                    )
                ]
            ),
            "plus_tard",
            _SCOPE_TOUT,
            acteur="zz_test_it",
            account_id=env["it_id"],
            maintenant=_NOW,
        )

        # A J+6 -> masquee
        ch_j6 = edr_changements.calculer_changements(s, _SCOPE_TOUT, maintenant=_NOW + timedelta(days=6))
        assert ch_j6.total_propositions == 0
        assert ch_j6.nb_masquees == 1

        # A J+7 + 1 min -> revient
        ch_j7 = edr_changements.calculer_changements(s, _SCOPE_TOUT, maintenant=_NOW + timedelta(days=7, minutes=1))
        assert ch_j7.total_propositions == 1

        # Retablissement explicite avant l'echeance
        decs = edr_changements.lister_decisions(s, _SCOPE_TOUT, maintenant=_NOW)
        assert len(decs) == 1
        nb = edr_changements.retablir_decisions(
            s, [decs[0].id], _SCOPE_TOUT, acteur="zz_test_it"
        )
        assert nb == 1
        ch_retabli = edr_changements.calculer_changements(s, _SCOPE_TOUT, maintenant=_NOW + timedelta(days=1))
        assert ch_retabli.total_propositions == 1


# --- 6. Droits C1 et cloisonnement par entite ---

def test_c1_droits_et_cloisonnement_entite_gestes(env):
    # Aucune route /v1 pour les gestes
    chemins_v1 = {getattr(r, "path", "") for r in app.routes if getattr(r, "path", "").startswith("/v1/edr/")}
    for interdit in (
        "/v1/edr/changements/accepter",
        "/v1/edr/changements/ignorer",
        "/v1/edr/changements/plus-tard",
        "/v1/edr/changements/decisions",
        "/v1/edr/changements/decisions/retablir",
    ):
        assert interdit not in chemins_v1

    # Toutes les routes du router edr_changements exigent INFORMATIQUE
    with Session(env["engine"]) as s:
        comptes = {c.role: c for c in s.exec(select(Account)).all()}
        for role_refuse in (Role.rh, Role.lecture, Role.demandeur):
            with pytest.raises(HTTPException) as exc:
                router_edr_changements.INFORMATIQUE(comptes[role_refuse])
            assert exc.value.status_code == 404

        src = _activer_source(s)
        a_e2 = Asset(type="PC portable", identifiant_interne="ZZ-TEST-E2", numero_serie="DEMO-SN-E2", entite_id=env["e2_id"])
        s.add(a_e2)
        s.flush()
        s.add(
            EdrMachine(
                source_id=src.id,
                id_edr="DEMO-E2-1",
                nom_hote="ZZ-TEST-E2-NEW",
                numero_serie="DEMO-SN-E2",
                os_type="desktop",
                os_nom="Windows 11",
                derniere_vue_le=_NOW,
            )
        )
        s.add(
            EdrMachine(
                source_id=src.id,
                id_edr="DEMO-NEW-SCOPE",
                nom_hote="ZZ-TEST-SCOPE-NEW",
                numero_serie="DEMO-SN-SC1",
                os_type="desktop",
                os_nom="Windows 11",
                derniere_vue_le=_NOW,
            )
        )
        s.add(EdrSuivi(source_id=src.id, id_edr="DEMO-E2-1", asset_id=a_e2.id, nom_reference="ZZ-TEST-E2"))
        dec_e2 = EdrDecision(
            source_id=src.id,
            id_edr="DEMO-E2-1",
            genre="nom_change",
            empreinte="f" * 64,
            decision="ignore",
        )
        s.add(dec_e2)
        s.commit()

        scope_e1 = Scope(globale=False, ids=frozenset({env["e1_id"]}))

        # Portee restreinte E1 ne voit pas la decision de E2 et recoit 404 si elle tente de la retablir
        assert edr_changements.lister_decisions(s, scope_e1, maintenant=_NOW) == []
        with pytest.raises(HTTPException) as exc_ret:
            edr_changements.retablir_decisions(s, [dec_e2.id], scope_e1, acteur="zz_test_it")
        assert exc_ret.value.status_code == 404

        # Portee restreinte E1 qui tente d'accepter une nouvelle machine sur E2 -> 404 neutre
        p_new = next(
            p for p in edr_changements.calculer_changements(s, _SCOPE_TOUT).propositions if p.id_edr == "DEMO-NEW-SCOPE"
        )
        dem_e2 = edr_changements.AccepterChangementsEdrIn(
            lignes=[edr_changements.LigneAcceptationEdrIn(source_id=p_new.source_id, id_edr=p_new.id_edr, genre="nouvelle_machine", empreinte=p_new.empreinte)],
            type_defaut="PC portable",
            entite_id_defaut=env["e2_id"],
        )
        with pytest.raises(HTTPException) as exc_acc:
            edr_changements.accepter_changements(s, dem_e2, scope_e1, acteur="zz_test_it", account_id=env["it_id"])
        assert exc_acc.value.status_code == 404
        assert len(s.exec(select(Asset)).all()) == 1


# --- 7. Corrections PR #881 (TDD) ---

def test_c13_ignorer_machine_absente_depuis_100j_survit_tant_que_dans_edr_machines(env):
    with Session(env["engine"]) as s:
        src = _activer_source(s, derniere_lecture=_NOW)
        vue_100j = _NOW - timedelta(days=100)
        a = Asset(type="PC portable", identifiant_interne="ZZ-TEST-ABS100", numero_serie="DEMO-SN-ABS100", entite_id=env["e1_id"])
        s.add(a)
        s.flush()
        m = EdrMachine(
            source_id=src.id,
            id_edr="DEMO-ABS-100",
            nom_hote="ZZ-TEST-ABS100-NEW",
            numero_serie="DEMO-SN-ABS100",
            os_type="desktop",
            os_nom="Windows 11",
            derniere_vue_le=vue_100j,
            disparue_le=vue_100j,
        )
        s.add(m)
        s.add(
            EdrSuivi(
                source_id=src.id,
                id_edr="DEMO-ABS-100",
                asset_id=a.id,
                nom_reference="ZZ-TEST-ABS100-ORIG",
                serie_reference="DEMO-SN-ABS100",
                derniere_vue_edr_le=vue_100j,
                maj_le=vue_100j,
            )
        )
        s.commit()

        props = edr_changements.calculer_changements(s, _SCOPE_TOUT, maintenant=_NOW).propositions
        p_pv = next(p for p in props if p.genre == "plus_vue" and p.id_edr == "DEMO-ABS-100")
        edr_changements.enregistrer_decisions(
            s,
            edr_changements.DecisionChangementsEdrIn(
                lignes=[
                    edr_changements.LigneDecisionEdrIn(
                        source_id=p_pv.source_id, id_edr=p_pv.id_edr, genre=p_pv.genre, empreinte=p_pv.empreinte
                    )
                ]
            ),
            "ignore",
            _SCOPE_TOUT,
            acteur="zz_test_it",
            account_id=env["it_id"],
            maintenant=_NOW,
        )

        # Tant que la machine existe dans edr_machines (meme disparue depuis 100j), suivi et decision survivent
        assert edr_socle.purger_suivi_et_decisions(s, _NOW + timedelta(minutes=5)) == 0
        assert len(s.exec(select(EdrSuivi)).all()) == 1
        assert len(s.exec(select(EdrDecision)).all()) == 1

        # Une fois la machine purgee d'edr_machines :
        # - decision : 90j apres max(derniere_vue_edr_le, decide_le) -> decide_le = _NOW
        # - suivi : 90j apres max(derniere_vue_edr_le, maj_le) -> maj_le = vue_100j (deja > 90j)
        s.delete(s.exec(select(EdrMachine).where(EdrMachine.id_edr == "DEMO-ABS-100")).one())
        s.commit()

        # A _NOW + 89j : la decision (decide_le = _NOW) est conservee, le suivi (maj_le = _NOW - 100j) est purge
        assert edr_socle.purger_suivi_et_decisions(s, _NOW + timedelta(days=89)) == 1
        assert s.exec(select(EdrSuivi)).all() == []
        assert len(s.exec(select(EdrDecision)).all()) == 1

        # A _NOW + 91j : la decision est purgee
        assert edr_socle.purger_suivi_et_decisions(s, _NOW + timedelta(days=91)) == 1
        assert s.exec(select(EdrDecision)).all() == []


def test_accepter_portee_non_globale_refuse_404_empreinte_fausse_et_juste(env):
    with Session(env["engine"]) as s:
        src = _activer_source(s)
        s.add(
            EdrMachine(
                source_id=src.id,
                id_edr="DEMO-SC-LEAK",
                nom_hote="ZZ-TEST-SC-LEAK",
                numero_serie="DEMO-SN-LEAK1",
                os_type="desktop",
                os_nom="Windows 11",
                derniere_vue_le=_NOW,
            )
        )
        s.commit()

        p = edr_changements.calculer_changements(s, _SCOPE_TOUT, maintenant=_NOW).propositions[0]
        scope_e1 = Scope(globale=False, ids=frozenset({env["e1_id"]}))

        # Empreinte fausse sur sa propre entite E1 -> 404 neutre (pas 409 avec proposition_actuelle)
        dem_fausse = edr_changements.AccepterChangementsEdrIn(
            lignes=[
                edr_changements.LigneAcceptationEdrIn(
                    source_id=p.source_id, id_edr=p.id_edr, genre="nouvelle_machine", empreinte="0" * 64
                )
            ],
            type_defaut="PC portable",
            entite_id_defaut=env["e1_id"],
        )
        with pytest.raises(HTTPException) as exc1:
            edr_changements.accepter_changements(s, dem_fausse, scope_e1, acteur="zz_test_it", account_id=env["it_id"])
        assert exc1.value.status_code == 404

        # Empreinte juste sur sa propre entite E1 -> 404 neutre, aucune ecriture
        dem_juste = edr_changements.AccepterChangementsEdrIn(
            lignes=[
                edr_changements.LigneAcceptationEdrIn(
                    source_id=p.source_id, id_edr=p.id_edr, genre="nouvelle_machine", empreinte=p.empreinte_acceptation
                )
            ],
            type_defaut="PC portable",
            entite_id_defaut=env["e1_id"],
        )
        with pytest.raises(HTTPException) as exc2:
            edr_changements.accepter_changements(s, dem_juste, scope_e1, acteur="zz_test_it", account_id=env["it_id"])
        assert exc2.value.status_code == 404
        assert s.exec(select(Asset)).all() == []


def test_mobile_nom_reference_jamais_ecrit_ni_acceptation_ni_synchro_serie(env):
    with Session(env["engine"]) as s:
        src = _activer_source(s)
        # Cas A : mobile accepte puis synchronise par serie
        s.add(
            EdrMachine(
                source_id=src.id,
                id_edr="DEMO-MOB-A",
                nom_hote="iPhone de ZZ-TEST-PERSONNE",
                numero_serie="DEMO-SN-MOBA",
                os_type="iOS",
                os_nom="iOS 18",
                derniere_vue_le=_NOW,
            )
        )
        # Cas B : mobile deja en base Asset sans suivi prealable
        asset_b = Asset(type="Smartphone", numero_serie="DEMO-SN-MOBB", entite_id=env["e1_id"])
        s.add(asset_b)
        s.flush()
        s.add(
            EdrMachine(
                source_id=src.id,
                id_edr="DEMO-MOB-B",
                nom_hote="Pixel de ZZ-TEST-AUTRE",
                numero_serie="DEMO-SN-MOBB",
                os_type="Android",
                os_nom="Android 15",
                derniere_vue_le=_NOW,
            )
        )
        s.commit()

        p_a = next(p for p in edr_changements.calculer_changements(s, _SCOPE_TOUT, maintenant=_NOW).propositions if p.id_edr == "DEMO-MOB-A")
        code, bilan = edr_changements.accepter_changements(
            s,
            edr_changements.AccepterChangementsEdrIn(
                lignes=[
                    edr_changements.LigneAcceptationEdrIn(
                        source_id=p_a.source_id, id_edr=p_a.id_edr, genre="nouvelle_machine", empreinte=p_a.empreinte_acceptation
                    )
                ],
                type_defaut="Smartphone",
                entite_id_defaut=env["e1_id"],
            ),
            _SCOPE_TOUT,
            acteur="zz_test_it",
            account_id=env["it_id"],
            maintenant=_NOW,
        )
        assert code == 200
        assert bilan.nb_crees == 1

        edr_import._synchroniser_suivis_par_serie(s, src.id, _NOW)
        s.commit()

        sv_a = s.exec(select(EdrSuivi).where(EdrSuivi.id_edr == "DEMO-MOB-A")).one()
        sv_b = s.exec(select(EdrSuivi).where(EdrSuivi.id_edr == "DEMO-MOB-B")).one()
        assert sv_a.nom_reference is None
        assert sv_b.asset_id == asset_b.id
        assert sv_b.nom_reference is None


def test_nouveau_rattachement_remplace_references_sauf_mobile(env):
    with Session(env["engine"]) as s:
        src = _activer_source(s)
        # Cas A : synchro par serie apres suppression d'une ancienne fiche (asset_id=None)
        asset_pc = Asset(type="PC portable", numero_serie="DEMO-SN-RATT1", entite_id=env["e1_id"])
        s.add(asset_pc)
        s.flush()
        s.add(
            EdrMachine(
                source_id=src.id,
                id_edr="DEMO-RATT-PC",
                nom_hote="ZZ-TEST-PC-NEUF",
                numero_serie="DEMO-SN-RATT1",
                os_type="desktop",
                os_nom="Windows 11",
                derniere_vue_le=_NOW,
            )
        )
        s.add(
            EdrSuivi(
                source_id=src.id,
                id_edr="DEMO-RATT-PC",
                asset_id=None,
                nom_reference="ZZ-TEST-PC-ANCIEN",
                serie_reference="DEMO-SN-ANCIEN",
            )
        )
        # Cas B : acceptation d'un poste dont le suivi existait avec asset_id=None
        s.add(
            EdrMachine(
                source_id=src.id,
                id_edr="DEMO-RATT-ACC",
                nom_hote="ZZ-TEST-ACC-NEUF",
                numero_serie="DEMO-SN-RATT2",
                os_type="desktop",
                os_nom="Windows 11",
                derniere_vue_le=_NOW,
            )
        )
        s.add(
            EdrSuivi(
                source_id=src.id,
                id_edr="DEMO-RATT-ACC",
                asset_id=None,
                nom_reference="ZZ-TEST-ACC-ANCIEN",
                serie_reference="DEMO-SN-ACC-OLD",
            )
        )
        # Cas C : mobile dont le suivi avait asset_id=None et un ancien nom_reference
        asset_mob = Asset(type="Smartphone", numero_serie="DEMO-SN-RATTMOB", entite_id=env["e1_id"])
        s.add(asset_mob)
        s.flush()
        s.add(
            EdrMachine(
                source_id=src.id,
                id_edr="DEMO-RATT-MOB",
                nom_hote="iPhone de ZZ-TEST-NEUF",
                numero_serie="DEMO-SN-RATTMOB",
                os_type="iOS",
                os_nom="iOS 18",
                derniere_vue_le=_NOW,
            )
        )
        s.add(
            EdrSuivi(
                source_id=src.id,
                id_edr="DEMO-RATT-MOB",
                asset_id=None,
                nom_reference="ZZ-TEST-MOB-OLD",
                serie_reference="DEMO-SN-MOB-OLD",
            )
        )
        s.commit()

        edr_import._synchroniser_suivis_par_serie(s, src.id, _NOW)
        s.commit()

        sv_pc = s.exec(select(EdrSuivi).where(EdrSuivi.id_edr == "DEMO-RATT-PC")).one()
        assert sv_pc.asset_id == asset_pc.id
        assert sv_pc.nom_reference == "ZZ-TEST-PC-NEUF"
        assert sv_pc.serie_reference == "DEMO-SN-RATT1"

        sv_mob = s.exec(select(EdrSuivi).where(EdrSuivi.id_edr == "DEMO-RATT-MOB")).one()
        assert sv_mob.asset_id == asset_mob.id
        assert sv_mob.nom_reference is None
        assert sv_mob.serie_reference == "DEMO-SN-RATTMOB"

        p_acc = next(
            p for p in edr_changements.calculer_changements(s, _SCOPE_TOUT, maintenant=_NOW).propositions
            if p.id_edr == "DEMO-RATT-ACC"
        )
        code, _bilan = edr_changements.accepter_changements(
            s,
            edr_changements.AccepterChangementsEdrIn(
                lignes=[
                    edr_changements.LigneAcceptationEdrIn(
                        source_id=p_acc.source_id, id_edr=p_acc.id_edr, genre="nouvelle_machine", empreinte=p_acc.empreinte_acceptation
                    )
                ],
                type_defaut="PC portable",
                entite_id_defaut=env["e1_id"],
            ),
            _SCOPE_TOUT,
            acteur="zz_test_it",
            account_id=env["it_id"],
            maintenant=_NOW,
        )
        assert code == 200
        sv_acc = s.exec(select(EdrSuivi).where(EdrSuivi.id_edr == "DEMO-RATT-ACC")).one()
        assert sv_acc.nom_reference == "ZZ-TEST-ACC-NEUF"
        assert sv_acc.serie_reference == "DEMO-SN-RATT2"
        # Aucun nom_change immediat apres rattachement
        ch = edr_changements.calculer_changements(s, _SCOPE_TOUT, maintenant=_NOW)
        assert not any(p.genre == "nom_change" for p in ch.propositions)


def test_accepter_serie_plus_de_100_caracteres_en_conflit_sans_creation(env):
    with Session(env["engine"]) as s:
        src = _activer_source(s)
        serie_longue = "DEMO-" + ("X" * 105)
        s.add(
            EdrMachine(
                source_id=src.id,
                id_edr="DEMO-LONG-SN",
                nom_hote="ZZ-TEST-LONG-SN",
                numero_serie=serie_longue,
                os_type="desktop",
                os_nom="Windows 11",
                derniere_vue_le=_NOW,
            )
        )
        s.commit()

        p = edr_changements.calculer_changements(s, _SCOPE_TOUT, maintenant=_NOW).propositions[0]
        code, bilan = edr_changements.accepter_changements(
            s,
            edr_changements.AccepterChangementsEdrIn(
                lignes=[
                    edr_changements.LigneAcceptationEdrIn(
                        source_id=p.source_id, id_edr=p.id_edr, genre="nouvelle_machine", empreinte=p.empreinte_acceptation
                    )
                ],
                type_defaut="PC portable",
                entite_id_defaut=env["e1_id"],
            ),
            _SCOPE_TOUT,
            acteur="zz_test_it",
            account_id=env["it_id"],
            maintenant=_NOW,
        )
        assert code == 409
        assert bilan.nb_crees == 0
        assert bilan.nb_conflits == 1
        assert bilan.resultats[0].statut == "conflit"
        assert s.exec(select(Asset)).all() == []


def test_purge_suivi_par_lot_borne_sous_verrou_brique(env, monkeypatch):
    with Session(env["engine"]) as s:
        src = _activer_source(s, derniere_lecture=_NOW)
        vieux = _NOW - timedelta(days=120)
        for i in range(3):
            s.add(
                EdrSuivi(
                    source_id=src.id,
                    id_edr=f"DEMO-LOT-{i}",
                    nom_reference=f"ZZ-TEST-LOT-{i}",
                    derniere_vue_edr_le=vieux,
                    maj_le=vieux,
                )
            )
        s.commit()

        appels_verrou = []
        original_verrou = getattr(edr_socle, "verrouiller_brique", None)
        assert original_verrou is not None, "edr_socle.verrouiller_brique doit exister"
        assert edr_socle.VERROU_BRIQUE == edr_import.VERROU

        def _spy_verrou(sess):
            appels_verrou.append(True)
            return original_verrou(sess)

        monkeypatch.setattr(edr_socle, "verrouiller_brique", _spy_verrou)
        monkeypatch.setattr(edr_socle, "PURGE_LOT_MAX", 2)

        assert edr_socle.purger_suivi_et_decisions(s, _NOW) == 2
        assert len(appels_verrou) == 1
        assert len(s.exec(select(EdrSuivi)).all()) == 1

        assert edr_socle.purger_suivi_et_decisions(s, _NOW) == 1
        assert len(appels_verrou) == 2
        assert s.exec(select(EdrSuivi)).all() == []


def test_journal_audit_decisions_contient_ids_techniques_sans_nom_hote_et_borne(env):
    with Session(env["engine"]) as s:
        src = _activer_source(s)
        a = Asset(type="PC portable", identifiant_interne="ZZ-TEST-AUD-1", numero_serie="DEMO-SN-AUD1", entite_id=env["e1_id"])
        s.add(a)
        s.flush()
        asset_id = int(a.id)
        s.add(
            EdrMachine(
                source_id=src.id,
                id_edr="DEMO-AUD-RATT",
                nom_hote="ZZ-TEST-HOTE-SECRET-RATT",
                numero_serie="DEMO-SN-AUD1",
                os_type="desktop",
                os_nom="Windows 11",
                derniere_vue_le=_NOW,
            )
        )
        s.add(
            EdrSuivi(
                source_id=src.id,
                id_edr="DEMO-AUD-RATT",
                asset_id=asset_id,
                nom_reference="ZZ-TEST-AUD-ORIG",
                serie_reference="DEMO-SN-AUD1",
            )
        )
        s.add(
            EdrMachine(
                source_id=src.id,
                id_edr="DEMO-AUD-NEW",
                nom_hote="ZZ-TEST-HOTE-SECRET-NEW",
                numero_serie="DEMO-SN-AUD2",
                os_type="desktop",
                os_nom="Windows 11",
                derniere_vue_le=_NOW,
            )
        )
        s.commit()

        props = edr_changements.calculer_changements(s, _SCOPE_TOUT, maintenant=_NOW).propositions
        p_ratt = next(p for p in props if p.id_edr == "DEMO-AUD-RATT")
        p_new = next(p for p in props if p.id_edr == "DEMO-AUD-NEW")

        decs_ign = edr_changements.enregistrer_decisions(
            s,
            edr_changements.DecisionChangementsEdrIn(
                lignes=[
                    edr_changements.LigneDecisionEdrIn(
                        source_id=p_ratt.source_id, id_edr=p_ratt.id_edr, genre=p_ratt.genre, empreinte=p_ratt.empreinte
                    ),
                    edr_changements.LigneDecisionEdrIn(
                        source_id=p_new.source_id, id_edr=p_new.id_edr, genre=p_new.genre, empreinte=p_new.empreinte
                    ),
                ]
            ),
            "ignore",
            _SCOPE_TOUT,
            acteur="zz_test_it",
            account_id=env["it_id"],
            maintenant=_NOW,
        )
        log_ign = s.exec(
            select(AuditLog).where(AuditLog.action == "edr_changement_ignore").order_by(AuditLog.id.desc())
        ).first()
        assert log_ign is not None and log_ign.detail
        assert f"decision={decs_ign[0].id}(asset={asset_id})" in log_ign.detail
        assert f"decision={decs_ign[1].id}" in log_ign.detail
        assert "ZZ-TEST-HOTE-SECRET" not in log_ign.detail
        assert len(log_ign.detail) <= 500

        # Plus tard
        decs_pt = edr_changements.enregistrer_decisions(
            s,
            edr_changements.DecisionChangementsEdrIn(
                lignes=[
                    edr_changements.LigneDecisionEdrIn(
                        source_id=p_ratt.source_id, id_edr=p_ratt.id_edr, genre=p_ratt.genre, empreinte=p_ratt.empreinte
                    )
                ]
            ),
            "plus_tard",
            _SCOPE_TOUT,
            acteur="zz_test_it",
            account_id=env["it_id"],
            maintenant=_NOW,
        )
        log_pt = s.exec(
            select(AuditLog).where(AuditLog.action == "edr_changement_plus_tard").order_by(AuditLog.id.desc())
        ).first()
        assert log_pt is not None and log_pt.detail
        assert f"decision={decs_pt[0].id}(asset={asset_id})" in log_pt.detail
        assert "ZZ-TEST-HOTE-SECRET" not in log_pt.detail

        # Retablir
        edr_changements.retablir_decisions(
            s, [decs_ign[0].id, decs_ign[1].id], _SCOPE_TOUT, acteur="zz_test_it"
        )
        log_ret = s.exec(
            select(AuditLog).where(AuditLog.action == "edr_changement_retabli").order_by(AuditLog.id.desc())
        ).first()
        assert log_ret is not None and log_ret.detail
        assert f"decision={decs_ign[0].id}(asset={asset_id})" in log_ret.detail
        assert f"decision={decs_ign[1].id}" in log_ret.detail
        assert "ZZ-TEST-HOTE-SECRET" not in log_ret.detail

        # Bornage sur un lot volumineux (50 decisions)
        for i in range(50):
            s.add(
                EdrMachine(
                    source_id=src.id,
                    id_edr=f"DEMO-BULK-{i}",
                    nom_hote=f"ZZ-TEST-BULK-SECRET-{i}",
                    numero_serie=f"DEMO-SN-BULK-{i}",
                    os_type="desktop",
                    os_nom="Windows 11",
                    derniere_vue_le=_NOW,
                )
            )
        s.commit()
        props_bulk = [
            p for p in edr_changements.calculer_changements(s, _SCOPE_TOUT, maintenant=_NOW).propositions
            if p.id_edr.startswith("DEMO-BULK-")
        ]
        edr_changements.enregistrer_decisions(
            s,
            edr_changements.DecisionChangementsEdrIn(
                lignes=[
                    edr_changements.LigneDecisionEdrIn(
                        source_id=p.source_id, id_edr=p.id_edr, genre=p.genre, empreinte=p.empreinte
                    )
                    for p in props_bulk
                ]
            ),
            "ignore",
            _SCOPE_TOUT,
            acteur="zz_test_it",
            account_id=env["it_id"],
            maintenant=_NOW,
        )
        log_bulk = s.exec(
            select(AuditLog).where(AuditLog.action == "edr_changement_ignore").order_by(AuditLog.id.desc())
        ).first()
        assert log_bulk is not None and log_bulk.detail
        assert len(log_bulk.detail) <= 500
        assert "ZZ-TEST-BULK-SECRET" not in log_bulk.detail


# --- 13. Second avis T2 : empreinte nouvelle_machine (serie + categorie) ---

def test_empreinte_nouvelle_machine_conflit_si_serie_ou_categorie_changee(env):
    with Session(env["engine"]) as s:
        src = _activer_source(s)
        m = EdrMachine(
            source_id=src.id,
            id_edr="DEMO-NM-EMP-1",
            nom_hote="DEMO-PC-EMP-1",
            numero_serie="DEMO-SN-EMP-A",
            os_type="desktop",
            os_nom="Windows 11",
            derniere_vue_le=_NOW,
        )
        s.add(m)
        s.commit()

        prop1 = edr_changements.calculer_changements(s, _SCOPE_TOUT, maintenant=_NOW).propositions[0]
        assert prop1.genre == "nouvelle_machine"
        assert prop1.etat == "absente"
        assert prop1.categorie == "poste"

        # 1) Serie changee avant acceptation -> conflit, rien d'ecrit
        m.numero_serie = "DEMO-SN-EMP-B"
        s.add(m)
        s.commit()
        _code, res_serie = edr_changements.accepter_changements(
            s,
            edr_changements.AccepterChangementsEdrIn(
                lignes=[
                    edr_changements.LigneAcceptationEdrIn(
                        source_id=prop1.source_id,
                        id_edr=prop1.id_edr,
                        genre=prop1.genre,
                        empreinte=prop1.empreinte,
                        type="PC portable",
                        entite_id=env["e1_id"],
                    )
                ]
            ),
            _SCOPE_TOUT,
            acteur="zz_test_it",
            account_id=env["it_id"],
            maintenant=_NOW,
        )
        assert res_serie.nb_conflits == 1
        assert res_serie.nb_crees == 0
        assert res_serie.resultats[0].statut == "conflit"
        assert s.exec(select(Asset)).all() == []
        assert s.exec(select(EdrSuivi)).all() == []

        # 2) Categorie changee avec meme etat ("absente") -> conflit, rien d'ecrit
        prop2 = edr_changements.calculer_changements(s, _SCOPE_TOUT, maintenant=_NOW).propositions[0]
        assert prop2.etat == "absente"
        assert prop2.categorie == "poste"
        m.os_type = "mobile"
        m.os_nom = "iOS 18"
        s.add(m)
        s.commit()
        prop3 = edr_changements.calculer_changements(s, _SCOPE_TOUT, maintenant=_NOW).propositions[0]
        assert prop3.etat == "absente"
        assert prop3.categorie == "mobile"

        _code, res_cat = edr_changements.accepter_changements(
            s,
            edr_changements.AccepterChangementsEdrIn(
                lignes=[
                    edr_changements.LigneAcceptationEdrIn(
                        source_id=prop2.source_id,
                        id_edr=prop2.id_edr,
                        genre=prop2.genre,
                        empreinte=prop2.empreinte,
                        type="PC portable",
                        entite_id=env["e1_id"],
                    )
                ]
            ),
            _SCOPE_TOUT,
            acteur="zz_test_it",
            account_id=env["it_id"],
            maintenant=_NOW,
        )
        assert res_cat.nb_conflits == 1
        assert res_cat.nb_crees == 0
        assert res_cat.resultats[0].statut == "conflit"
        assert s.exec(select(Asset)).all() == []
        assert s.exec(select(EdrSuivi)).all() == []

        # 3) Les autres genres ne changent pas d'empreinte
        e_a = edr_changements.calculer_empreinte_proposition(
            genre="nom_change",
            id_edr="DEMO-1",
            asset_id=10,
            avant="A",
            apres="B",
            etat=None,
            candidats_asset_ids=[],
        )
        e_b = edr_changements.calculer_empreinte_proposition(
            genre="nom_change",
            id_edr="DEMO-1",
            asset_id=10,
            avant="A",
            apres="B",
            etat=None,
            candidats_asset_ids=[],
            numero_serie_norm="SN1",
            categorie="mobile",
        )
        assert e_a == e_b


def test_ignorer_nouvelle_machine_revient_si_serie_changee(env):
    with Session(env["engine"]) as s:
        src = _activer_source(s)
        m = EdrMachine(
            source_id=src.id,
            id_edr="DEMO-NM-IGN-1",
            nom_hote="DEMO-PC-IGN-1",
            numero_serie="DEMO-SN-IGN-A",
            os_type="desktop",
            os_nom="Windows 11",
            derniere_vue_le=_NOW,
        )
        s.add(m)
        s.commit()

        prop1 = edr_changements.calculer_changements(s, _SCOPE_TOUT, maintenant=_NOW).propositions[0]
        edr_changements.enregistrer_decisions(
            s,
            edr_changements.DecisionChangementsEdrIn(
                lignes=[
                    edr_changements.LigneDecisionEdrIn(
                        source_id=prop1.source_id,
                        id_edr=prop1.id_edr,
                        genre=prop1.genre,
                        empreinte=prop1.empreinte,
                    )
                ]
            ),
            "ignore",
            _SCOPE_TOUT,
            acteur="zz_test_it",
            account_id=env["it_id"],
            maintenant=_NOW,
        )
        assert edr_changements.calculer_changements(s, _SCOPE_TOUT, maintenant=_NOW).propositions == []

        # Serie changee -> la proposition revient
        m.numero_serie = "DEMO-SN-IGN-B"
        s.add(m)
        s.commit()
        props_apres = edr_changements.calculer_changements(s, _SCOPE_TOUT, maintenant=_NOW).propositions
        assert len(props_apres) == 1
        assert props_apres[0].id_edr == "DEMO-NM-IGN-1"
        assert props_apres[0].masquee is False


# --- 14. Second avis T2 : verrou de brique 4_100_881 en premier ---

def test_verrou_brique_en_premier_dans_retablir_et_purger_disparues(env, monkeypatch):
    from sqlalchemy import event

    with Session(env["engine"]) as s:
        src = _activer_source(s)
        m = EdrMachine(
            source_id=src.id,
            id_edr="DEMO-LOCK-1",
            nom_hote="DEMO-PC-LOCK-1",
            numero_serie="DEMO-SN-LOCK-1",
            os_type="desktop",
            os_nom="Windows 11",
            derniere_vue_le=_NOW - timedelta(days=40),
            disparue_le=_NOW - timedelta(days=40),
        )
        s.add(m)
        dec = EdrDecision(
            source_id=src.id,
            id_edr="DEMO-LOCK-1",
            genre="nouvelle_machine",
            empreinte="a" * 64,
            decision="ignore",
            decide_le=_NOW,
        )
        s.add(dec)
        s.commit()
        dec_id = int(dec.id)

        evenements: list[str] = []
        original_verrou = edr_socle.verrouiller_brique

        def _trace_verrou(sess):
            evenements.append("verrou_brique")
            return original_verrou(sess)

        def _trace_sql(conn, cursor, statement, parameters, context, executemany):
            evenements.append(f"sql:{statement.strip().split()[0].upper()}")

        monkeypatch.setattr(edr_socle, "verrouiller_brique", _trace_verrou)
        event.listen(env["engine"], "before_cursor_execute", _trace_sql)
        try:
            # 1) retablir_decisions : verrou de brique avant toute lecture / verrou de ligne
            evenements.clear()
            sup = edr_changements.retablir_decisions(s, [dec_id], _SCOPE_TOUT, acteur="zz_test_it")
            assert sup == 1
            assert evenements and evenements[0] == "verrou_brique"

            # 2) purger_disparues : verrou de brique avant toute lecture / verrou de ligne
            evenements.clear()
            nb = edr_socle.purger_disparues(s, _NOW)
            assert nb == 1
            assert evenements and evenements[0] == "verrou_brique"
        finally:
            event.remove(env["engine"], "before_cursor_execute", _trace_sql)


# --- 15. Second avis T2 : annulation decision rattachement en portee restreinte ---

def test_decision_rattachement_portee_restreinte_lister_et_retablir(env):
    with Session(env["engine"]) as s:
        src = _activer_source(s)
        asset_e1 = Asset(
            type="PC portable",
            identifiant_interne="DEMO-RAT-E1",
            numero_serie="DEMO-SN-ASSET-E1",
            statut=AssetStatus.stock,
            entite_id=env["e1_id"],
            cree_le=_NOW,
            maj_le=_NOW,
        )
        s.add(asset_e1)
        s.flush()
        aid_e1 = int(asset_e1.id)

        # Machine EDR sans suivi et sans serie correspondante, mais meme nom d'hote -> rattachement unique
        m = EdrMachine(
            source_id=src.id,
            id_edr="DEMO-RAT-EDR-1",
            nom_hote="DEMO-RAT-E1",
            numero_serie=None,
            os_type="desktop",
            os_nom="Windows 11",
            derniere_vue_le=_NOW,
        )
        s.add(m)
        s.commit()

        scope_e1 = Scope(globale=False, ids=frozenset({env["e1_id"]}))
        scope_e2 = Scope(globale=False, ids=frozenset({env["e2_id"]}))

        props_e1 = edr_changements.calculer_changements(s, scope_e1, maintenant=_NOW).propositions
        assert len(props_e1) == 1
        assert props_e1[0].genre == "rattachement"
        assert props_e1[0].asset_id == aid_e1

        # Portee E1 : ignorer
        decs = edr_changements.enregistrer_decisions(
            s,
            edr_changements.DecisionChangementsEdrIn(
                lignes=[
                    edr_changements.LigneDecisionEdrIn(
                        source_id=props_e1[0].source_id,
                        id_edr=props_e1[0].id_edr,
                        genre=props_e1[0].genre,
                        empreinte=props_e1[0].empreinte,
                    )
                ]
            ),
            "ignore",
            scope_e1,
            acteur="zz_test_it",
            account_id=env["it_id"],
            maintenant=_NOW,
        )
        assert len(decs) == 1
        dec_id = decs[0].id

        # Portee E2 : absente de la liste et 404 au retablissement
        assert edr_changements.lister_decisions(s, scope_e2, maintenant=_NOW) == []
        with pytest.raises(HTTPException) as exc_e2:
            edr_changements.retablir_decisions(s, [dec_id], scope_e2, acteur="zz_test_it")
        assert exc_e2.value.status_code == 404

        # Portee E1 : visible dans la liste puis retablissable
        liste_e1 = edr_changements.lister_decisions(s, scope_e1, maintenant=_NOW)
        assert len(liste_e1) == 1
        assert liste_e1[0].id == dec_id
        assert liste_e1[0].asset_id == aid_e1

        sup = edr_changements.retablir_decisions(s, [dec_id], scope_e1, acteur="zz_test_it")
        assert sup == 1
        assert edr_changements.lister_decisions(s, scope_e1, maintenant=_NOW) == []
        props_ret = edr_changements.calculer_changements(s, scope_e1, maintenant=_NOW).propositions
        assert len(props_ret) == 1
        assert props_ret[0].masquee is False


# --- 16. Second avis T2 : creation concurrente hors EDR (IntegrityError) ---

def test_acceptation_conflit_unicite_serie_n_interrompt_pas_le_lot(env, monkeypatch):
    from app import glpi

    with Session(env["engine"]) as s:
        src = _activer_source(s)
        m1 = EdrMachine(
            source_id=src.id,
            id_edr="DEMO-CONC-SN-1",
            nom_hote="DEMO-PC-CONC-1",
            numero_serie="DEMO-SN-CONC-1",
            os_type="desktop",
            os_nom="Windows 11",
            derniere_vue_le=_NOW,
        )
        m2 = EdrMachine(
            source_id=src.id,
            id_edr="DEMO-CONC-SN-2",
            nom_hote="DEMO-PC-CONC-2",
            numero_serie="DEMO-SN-CONC-2",
            os_type="desktop",
            os_nom="Windows 11",
            derniere_vue_le=_NOW,
        )
        s.add_all([m1, m2])
        s.commit()

        props = edr_changements.calculer_changements(s, _SCOPE_TOUT, maintenant=_NOW).propositions
        assert len(props) == 2

        orig_interne_libre = glpi.interne_libre

        def _injecter_serie_concurrente(sess, nom_court):
            # Simule une creation hors EDR entre le controle applicatif et l'INSERT
            if nom_court == "DEMO-PC-CONC-1":
                with Session(env["engine"]) as s_conc:
                    s_conc.add(
                        Asset(
                            type="PC portable",
                            identifiant_interne="DEMO-HORS-EDR-SN",
                            numero_serie="DEMO-SN-CONC-1",
                            statut=AssetStatus.stock,
                            entite_id=env["e1_id"],
                            cree_le=_NOW,
                            maj_le=_NOW,
                        )
                    )
                    s_conc.commit()
            return orig_interne_libre(sess, nom_court)

        monkeypatch.setattr(glpi, "interne_libre", _injecter_serie_concurrente)

        code, bilan = edr_changements.accepter_changements(
            s,
            edr_changements.AccepterChangementsEdrIn(
                lignes=[
                    edr_changements.LigneAcceptationEdrIn(
                        source_id=p.source_id,
                        id_edr=p.id_edr,
                        genre=p.genre,
                        empreinte=p.empreinte_acceptation,
                        type="PC portable",
                        entite_id=env["e1_id"],
                    )
                    for p in props
                ]
            ),
            _SCOPE_TOUT,
            acteur="zz_test_it",
            account_id=env["it_id"],
            maintenant=_NOW,
        )
        assert code == 409
        assert bilan.nb_conflits == 1
        assert bilan.nb_crees == 1
        par_id = {r.id_edr: r for r in bilan.resultats}
        assert par_id["DEMO-CONC-SN-1"].statut == "conflit"
        assert par_id["DEMO-CONC-SN-2"].statut == "cree"
        assert s.exec(select(Asset).where(Asset.numero_serie == "DEMO-SN-CONC-2")).first() is not None


def test_acceptation_conflit_unicite_identifiant_interne(env, monkeypatch):
    from app import glpi

    with Session(env["engine"]) as s:
        src = _activer_source(s)
        s.add(
            Asset(
                type="PC portable",
                identifiant_interne="DEMO-ID-DEJA-PRIS",
                numero_serie="DEMO-SN-EXISTANT-ID",
                statut=AssetStatus.stock,
                entite_id=env["e1_id"],
                cree_le=_NOW,
                maj_le=_NOW,
            )
        )
        m = EdrMachine(
            source_id=src.id,
            id_edr="DEMO-CONC-ID-1",
            nom_hote="DEMO-PC-CONC-ID",
            numero_serie="DEMO-SN-CONC-ID-1",
            os_type="desktop",
            os_nom="Windows 11",
            derniere_vue_le=_NOW,
        )
        s.add(m)
        s.commit()

        prop = edr_changements.calculer_changements(s, _SCOPE_TOUT, maintenant=_NOW).propositions[0]
        # Simule un identifiant pris au meme instant hors EDR
        monkeypatch.setattr(glpi, "interne_libre", lambda sess, nom: "DEMO-ID-DEJA-PRIS")

        code, bilan = edr_changements.accepter_changements(
            s,
            edr_changements.AccepterChangementsEdrIn(
                lignes=[
                    edr_changements.LigneAcceptationEdrIn(
                        source_id=prop.source_id,
                        id_edr=prop.id_edr,
                        genre=prop.genre,
                        empreinte=prop.empreinte,
                        type="PC portable",
                        entite_id=env["e1_id"],
                    )
                ]
            ),
            _SCOPE_TOUT,
            acteur="zz_test_it",
            account_id=env["it_id"],
            maintenant=_NOW,
        )
        assert code == 409
        assert bilan.nb_conflits == 1
        assert bilan.nb_crees == 0
        assert bilan.resultats[0].statut == "conflit"


def test_acceptation_autre_integrity_error_remonte(env, monkeypatch):
    from types import SimpleNamespace
    from sqlalchemy.exc import IntegrityError

    with Session(env["engine"]) as s:
        src = _activer_source(s)
        m = EdrMachine(
            source_id=src.id,
            id_edr="DEMO-CONC-ERR-1",
            nom_hote="DEMO-PC-ERR-1",
            numero_serie="DEMO-SN-ERR-1",
            os_type="desktop",
            os_nom="Windows 11",
            derniere_vue_le=_NOW,
        )
        s.add(m)
        s.commit()

        prop = edr_changements.calculer_changements(s, _SCOPE_TOUT, maintenant=_NOW).propositions[0]

        def _flush_autre_erreur(*args, **kwargs):
            orig = SimpleNamespace(
                pgcode="23505",
                diag=SimpleNamespace(constraint_name="uq_autre_contrainte"),
            )
            raise IntegrityError("INSERT", {}, orig)

        monkeypatch.setattr(s, "flush", _flush_autre_erreur)

        with pytest.raises(IntegrityError):
            edr_changements.accepter_changements(
                s,
                edr_changements.AccepterChangementsEdrIn(
                    lignes=[
                        edr_changements.LigneAcceptationEdrIn(
                            source_id=prop.source_id,
                            id_edr=prop.id_edr,
                            genre=prop.genre,
                            empreinte=prop.empreinte,
                            type="PC portable",
                            entite_id=env["e1_id"],
                        )
                    ]
                ),
                _SCOPE_TOUT,
                acteur="zz_test_it",
                account_id=env["it_id"],
                maintenant=_NOW,
            )





