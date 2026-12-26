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
"""Essais unitaires purs du lot E1 : socle source d'inventaire et de vulnerabilites.

Couvre E1-01 a E1-08, reglages illisibles, atomicite et isolation de la purge planifiee.
SQLite memoire, donnees fictives ZZ-TEST-*, aucun appel reseau. ASCII strict.
"""
from datetime import datetime, timedelta
import os
import secrets

os.environ.setdefault("KIKAN_SECRET_KEY", secrets.token_urlsafe(48))
os.environ.setdefault("KIKAN_ENV", "development")

from fastapi import HTTPException  # noqa: E402
import pytest  # noqa: E402
from sqlalchemy.dialects import postgresql  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402
from sqlmodel import Session, SQLModel, create_engine, select  # noqa: E402

from app import appsettings, edr_moteur, edr_socle, reminders  # noqa: E402
from app.edr_moteur import (  # noqa: E402
    CandidatKikan,
    LogicielEdrDonnee,
    MachineEdrDonnee,
    NIVEAU_CVE,
    NIVEAU_PRODUIT,
    NIVEAU_SANS,
    STATUT_AMBIGUITE,
    STATUT_HORS_INVENTAIRE,
    STATUT_RAPPROCHEE,
    rapprocher_avis,
    rapprocher_machine,
    rapprocher_machines,
)
from app.models import AssetType, AuditLog, EdrMachine, EdrMachineCve, EdrMachineLogiciel, EdrSource  # noqa: E402


NOW = datetime(2026, 12, 26, 8, 0, 0)


@pytest.fixture()
def session_memoire():
    moteur = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    SQLModel.metadata.create_all(moteur)
    with Session(moteur) as session:
        yield session


# --- E1-01 : desactive par defaut, zero appel reseau au passage du planificateur ---

def test_e1_01_source_desactivee_par_defaut(session_memoire):
    assert edr_socle.source_active(session_memoire) is False
    reglages = edr_socle.lire_reglages(session_memoire)
    assert reglages["actif"] is False
    assert reglages["mode"] == "csv"
    assert reglages["frequence_heures"] == 6
    assert reglages["delai_nouvel_essai_minutes"] == 60
    assert reglages["seuil_obsolescence_jours"] == 7
    assert reglages["seuil_alerte_heures"] == 48
    assert reglages["conservation_jours"] == 30


# --- E1-02 : passe 1 CVE commune ---

def test_e1_02_rapprochement_cve_commune():
    machine = MachineEdrDonnee(
        id_edr="ZZ-TEST-EDR-01",
        nom_hote="ZZ-TEST-PC-01",
        cves=("cve-2026-90001", "CVE-2026-99999"),
    )
    res = rapprocher_avis(machine, cves_avis=("CVE-2026-90001",), produits_avis=("Autre Produit",))
    assert res.niveau == NIVEAU_CVE
    assert res.cves_trouvees == ("CVE-2026-90001",)
    assert res.logiciels_trouves == ()


# --- E1-03 : passe 2 produit / version ---

def test_e1_03_rapprochement_produit_sans_cve():
    machine = MachineEdrDonnee(
        id_edr="ZZ-TEST-EDR-02",
        nom_hote="ZZ-TEST-PC-02",
        cves=(),
        logiciels=(LogicielEdrDonnee(produit="Navigateur Demo", version="12.0"),),
    )
    res = rapprocher_avis(machine, cves_avis=("CVE-2026-90002",), produits_avis=("Navigateur Demo",))
    assert res.niveau == NIVEAU_PRODUIT
    assert res.cves_trouvees == ()
    assert res.logiciels_trouves == ("Navigateur Demo 12.0",)


def test_e1_03_sans_correspondance():
    machine = MachineEdrDonnee(
        id_edr="ZZ-TEST-EDR-03",
        nom_hote="ZZ-TEST-PC-03",
        cves=("CVE-2026-11111",),
        logiciels=(LogicielEdrDonnee(produit="Outil Autre", version="1.0"),),
    )
    res = rapprocher_avis(machine, cves_avis=("CVE-2026-90002",), produits_avis=("Navigateur Demo",))
    assert res.niveau == NIVEAU_SANS
    assert res.cves_trouvees == ()
    assert res.logiciels_trouves == ()


# --- E1-04 : rapprochement par numero de serie malgre renommage ---

def test_e1_04_rapprochement_serie_apres_renommage():
    actif = CandidatKikan(
        type_objet="asset",
        objet_id=10,
        nom="ZZ-TEST-PC-01",
        numero_serie="ZZ-TEST-SN-001",
        identifiant_interne="ZZ-TEST-PC-01",
    )
    machine = MachineEdrDonnee(
        id_edr="ZZ-TEST-EDR-04",
        nom_hote="ZZ-TEST-PC-99",
        numero_serie="  zz-test-sn-001 ",
    )
    res = rapprocher_machine(machine, [actif])
    assert res.statut == STATUT_RAPPROCHEE
    assert res.cle == "numero_serie"
    assert res.candidat == actif


# --- E1-05 : numero de serie generique ignore, repli UUID puis nom d'hote ---

def test_e1_05_serie_generique_repli_uuid_puis_nom_hote():
    vm = CandidatKikan(
        type_objet="machine_virtuelle",
        objet_id=20,
        nom="ZZ-TEST-VM-01",
        uuid_materiel="11111111-2222-3333-4444-555555555555",
    )
    actif_nom = CandidatKikan(
        type_objet="asset",
        objet_id=21,
        nom="ZZ-TEST-PC-05",
        numero_serie="To Be Filled By O.E.M.",
        identifiant_interne="ZZ-TEST-PC-05",
    )
    m_uuid = MachineEdrDonnee(
        id_edr="ZZ-TEST-EDR-05A",
        nom_hote="zz-test-autre.exemple.test",
        numero_serie="To Be Filled By O.E.M.",
        uuid_materiel="11111111-2222-3333-4444-555555555555",
    )
    res_uuid = rapprocher_machine(m_uuid, [vm, actif_nom])
    assert res_uuid.statut == STATUT_RAPPROCHEE
    assert res_uuid.cle == "uuid_materiel"
    assert res_uuid.candidat == vm

    m_nom = MachineEdrDonnee(
        id_edr="ZZ-TEST-EDR-05B",
        nom_hote="ZZ-TEST-PC-05.domaine.exemple.test",
        numero_serie="To Be Filled By O.E.M.",
        uuid_materiel="00000000-0000-0000-0000-000000000000",
    )
    res_nom = rapprocher_machine(m_nom, [vm, actif_nom])
    assert res_nom.statut == STATUT_RAPPROCHEE
    assert res_nom.cle == "nom_hote"
    assert res_nom.candidat == actif_nom


# --- E1-06 : deux candidats possibles = jamais de choix automatique ---

def test_e1_06_ambiguite_deux_candidats_meme_nom_hote():
    c1 = CandidatKikan(type_objet="asset", objet_id=30, nom="ZZ-TEST-DUP", identifiant_interne="ZZ-TEST-DUP")
    c2 = CandidatKikan(type_objet="machine_virtuelle", objet_id=31, nom="ZZ-TEST-DUP")
    machine = MachineEdrDonnee(id_edr="ZZ-TEST-EDR-06", nom_hote="zz-test-dup.exemple.test")
    res = rapprocher_machine(machine, [c1, c2])
    assert res.statut == STATUT_AMBIGUITE
    assert res.candidat is None
    assert set(res.candidats_ambigus) == {c1, c2}


def test_e1_06_ambiguite_deux_machines_edr_meme_serie():
    actif = CandidatKikan(type_objet="asset", objet_id=32, nom="ZZ-TEST-A", numero_serie="ZZ-TEST-SN-999")
    m1 = MachineEdrDonnee(id_edr="ZZ-TEST-EDR-06A", nom_hote="ZZ-TEST-A1", numero_serie="ZZ-TEST-SN-999")
    m2 = MachineEdrDonnee(id_edr="ZZ-TEST-EDR-06B", nom_hote="ZZ-TEST-A2", numero_serie="ZZ-TEST-SN-999")
    res = rapprocher_machines([m1, m2], [actif])
    assert res["ZZ-TEST-EDR-06A"].statut == STATUT_AMBIGUITE
    assert res["ZZ-TEST-EDR-06B"].statut == STATUT_AMBIGUITE
    assert res["ZZ-TEST-EDR-06A"].candidat is None


def test_e1_06_id_edr_repete_ne_cree_pas_ambiguite():
    actif = CandidatKikan(type_objet="asset", objet_id=33, nom="ZZ-TEST-DUP-ID", numero_serie="ZZ-TEST-SN-333")
    m = MachineEdrDonnee(id_edr="ZZ-TEST-EDR-33", nom_hote="ZZ-TEST-DUP-ID", numero_serie="ZZ-TEST-SN-333")
    res = rapprocher_machines([m, m], [actif])
    assert res["ZZ-TEST-EDR-33"].statut == STATUT_RAPPROCHEE
    assert res["ZZ-TEST-EDR-33"].candidat == actif
    assert res["ZZ-TEST-EDR-33"].cle == "numero_serie"


def test_e1_06_serie_ambigue_arret_immediat_sans_uuid_ni_nom():
    a1 = CandidatKikan(
        type_objet="asset",
        objet_id=34,
        nom="ZZ-TEST-SN-DUP-1",
        numero_serie="ZZ-TEST-SN-DUP",
        uuid_materiel="aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
        identifiant_interne="ZZ-TEST-SN-DUP-1",
    )
    a2 = CandidatKikan(
        type_objet="asset",
        objet_id=35,
        nom="ZZ-TEST-SN-DUP-2",
        numero_serie="ZZ-TEST-SN-DUP",
        uuid_materiel=None,
        identifiant_interne="ZZ-TEST-SN-DUP-2",
    )
    machine = MachineEdrDonnee(
        id_edr="ZZ-TEST-EDR-34",
        nom_hote="ZZ-TEST-SN-DUP-1",
        numero_serie="ZZ-TEST-SN-DUP",
        uuid_materiel="aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
    )
    res = rapprocher_machine(machine, [a1, a2])
    assert res.statut == STATUT_AMBIGUITE
    assert res.cle == "numero_serie"
    assert res.candidat is None
    assert set(res.candidats_ambigus) == {a1, a2}


def test_machine_inconnue_hors_inventaire():
    machine = MachineEdrDonnee(id_edr="ZZ-TEST-EDR-99", nom_hote="ZZ-TEST-INCONNU")
    res = rapprocher_machine(machine, [])
    assert res.statut == STATUT_HORS_INVENTAIRE
    assert res.candidat is None


# --- E1-07 : purge planifiee des machines absentes + trace + atomicite + isolation ---

def test_e1_07_purge_machines_absentes_et_trace_minimale(session_memoire, monkeypatch):
    traces = []

    def _faux_scelle(session, actor, action, target=None, detail=None):
        traces.append((actor, action, detail))
        session.add(AuditLog(actor=actor, action=action, target=target, detail=detail))

    monkeypatch.setattr(edr_socle, "audit_scelle", _faux_scelle)
    src = EdrSource(nom="ZZ-TEST-SOURCE", mode="csv")
    session_memoire.add(src)
    session_memoire.flush()

    m_ancienne = EdrMachine(
        source_id=src.id,
        id_edr="ZZ-TEST-OLD",
        nom_hote="ZZ-TEST-PC-OLD",
        derniere_vue_le=NOW - timedelta(days=40),
        disparue_le=NOW - timedelta(days=31),
    )
    m_recente = EdrMachine(
        source_id=src.id,
        id_edr="ZZ-TEST-NEW",
        nom_hote="ZZ-TEST-PC-NEW",
        derniere_vue_le=NOW - timedelta(days=5),
        disparue_le=NOW - timedelta(days=10),
    )
    m_active = EdrMachine(
        source_id=src.id,
        id_edr="ZZ-TEST-ACT",
        nom_hote="ZZ-TEST-PC-ACT",
        derniere_vue_le=NOW - timedelta(hours=2),
        disparue_le=None,
    )
    session_memoire.add_all([m_ancienne, m_recente, m_active])
    session_memoire.flush()
    session_memoire.add(EdrMachineCve(machine_id=m_ancienne.id, cve_id="CVE-2026-90001"))
    session_memoire.add(EdrMachineLogiciel(machine_id=m_ancienne.id, produit="Navigateur Demo", version="12.0"))
    session_memoire.add(EdrMachineCve(machine_id=m_recente.id, cve_id="CVE-2026-90002"))
    session_memoire.commit()

    effacees = edr_socle.purger_disparues(session_memoire, NOW)
    assert effacees == 1
    restantes = {m.id_edr for m in session_memoire.exec(select(EdrMachine)).all()}
    assert restantes == {"ZZ-TEST-NEW", "ZZ-TEST-ACT"}
    cves_restantes = [c.cve_id for c in session_memoire.exec(select(EdrMachineCve)).all()]
    assert cves_restantes == ["CVE-2026-90002"]
    assert session_memoire.exec(select(EdrMachineLogiciel)).all() == []
    assert len(traces) == 1
    assert traces[0][0] == "systeme"
    assert traces[0][1] == "edr_purge"
    assert "ZZ-TEST" not in (traces[0][2] or "")
    assert "CVE-" not in (traces[0][2] or "")


def test_e1_07_purge_atomique_si_trace_echoue(session_memoire, monkeypatch):
    def _echec_scelle(*args, **kwargs):
        raise RuntimeError("echec trace simule")

    monkeypatch.setattr(edr_socle, "audit_scelle", _echec_scelle)
    src = EdrSource(nom="ZZ-TEST-SOURCE-ERR", mode="csv")
    session_memoire.add(src)
    session_memoire.flush()
    m = EdrMachine(
        source_id=src.id,
        id_edr="ZZ-TEST-ROLLBACK",
        nom_hote="ZZ-TEST-PC-RB",
        derniere_vue_le=NOW - timedelta(days=40),
        disparue_le=NOW - timedelta(days=31),
    )
    session_memoire.add(m)
    session_memoire.commit()

    with pytest.raises(RuntimeError):
        edr_socle.purger_disparues(session_memoire, NOW)
    session_memoire.rollback()
    assert len(session_memoire.exec(select(EdrMachine)).all()) == 1


def test_e1_07_purge_plafond_par_passage_et_requete_verrou(session_memoire, monkeypatch):
    traces = []
    requetes_sql = []

    def _faux_scelle(session, actor, action, target=None, detail=None):
        traces.append((actor, action, detail))

    orig_exec = session_memoire.exec

    def _espion_exec(stmt, *args, **kwargs):
        requetes_sql.append(str(stmt.compile(dialect=postgresql.dialect())))
        return orig_exec(stmt, *args, **kwargs)

    monkeypatch.setattr(edr_socle, "audit_scelle", _faux_scelle)
    monkeypatch.setattr(edr_socle, "PURGE_LOT_MAX", 2)
    monkeypatch.setattr(session_memoire, "exec", _espion_exec)

    src = EdrSource(nom="ZZ-TEST-SOURCE-LOT", mode="csv")
    session_memoire.add(src)
    session_memoire.flush()
    for i in range(5):
        m = EdrMachine(
            source_id=src.id,
            id_edr=f"ZZ-TEST-LOT-{i}",
            nom_hote=f"ZZ-TEST-PC-LOT-{i}",
            derniere_vue_le=NOW - timedelta(days=45),
            disparue_le=NOW - timedelta(days=35),
        )
        session_memoire.add(m)
        session_memoire.flush()
        session_memoire.add(EdrMachineCve(machine_id=m.id, cve_id=f"CVE-2026-9100{i}"))
        session_memoire.add(EdrMachineLogiciel(machine_id=m.id, produit="Outil Demo", version=f"{i}.0"))
    session_memoire.commit()

    assert edr_socle.purger_disparues(session_memoire, NOW) == 2
    assert edr_socle.purger_disparues(session_memoire, NOW) == 2
    assert edr_socle.purger_disparues(session_memoire, NOW) == 1
    assert edr_socle.purger_disparues(session_memoire, NOW) == 0
    assert orig_exec(select(EdrMachine)).all() == []
    assert orig_exec(select(EdrMachineCve)).all() == []
    assert orig_exec(select(EdrMachineLogiciel)).all() == []
    assert len(traces) == 3

    selects_edr = [q for q in requetes_sql if "FROM edr_machines" in q and q.startswith("SELECT")]
    assert selects_edr
    for sql in selects_edr:
        assert "disparue_le IS NOT NULL" in sql
        assert "disparue_le <" in sql
        assert "ORDER BY edr_machines.id" in sql
        assert "LIMIT" in sql
        assert "FOR UPDATE SKIP LOCKED" in sql


def test_e1_07_conservation_illisible_garde_maximum(session_memoire):
    appsettings.put(session_memoire, edr_socle.CLE_CONSERVATION_JOURS, "corrompu")
    appsettings.put(session_memoire, edr_socle.CLE_FREQUENCE_HEURES, "abc")
    appsettings.put(session_memoire, edr_socle.CLE_DELAI_NOUVEL_ESSAI_MIN, "-5")
    appsettings.put(session_memoire, edr_socle.CLE_SEUIL_OBSOLESCENCE_JOURS, "9999")
    appsettings.put(session_memoire, edr_socle.CLE_SEUIL_ALERTE_HEURES, "")
    session_memoire.commit()
    reglages = edr_socle.lire_reglages(session_memoire)
    assert reglages["conservation_jours"] == 365
    assert reglages["frequence_heures"] == 24
    assert reglages["delai_nouvel_essai_minutes"] == 360
    assert reglages["seuil_obsolescence_jours"] == 7
    assert reglages["seuil_alerte_heures"] == 48


def test_e1_01_et_e1_07_planificateur_isole_echec_purge_et_sans_reseau(monkeypatch):
    from contextlib import contextmanager
    import socket
    from app import confirmations, postes_demandes, purge, tickets as tickets_svc, vm_service

    moteur = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    SQLModel.metadata.create_all(moteur)

    @contextmanager
    def _verrou_ok():
        yield True

    appels = []

    def _bloque_reseau(*args, **kwargs):
        raise AssertionError("Aucun appel reseau autorise")

    monkeypatch.setattr(socket, "create_connection", _bloque_reseau)
    monkeypatch.setattr(reminders, "engine", moteur)
    monkeypatch.setattr(reminders, "single_runner", _verrou_ok)
    monkeypatch.setattr(purge, "purger_audit_planifie", lambda s, n: 0)
    monkeypatch.setattr(vm_service, "purger_disparues", lambda s, n: 0)
    monkeypatch.setattr(edr_socle, "purger_disparues", lambda s, n: (_ for _ in ()).throw(RuntimeError("panne edr")))
    monkeypatch.setattr(confirmations, "purger", lambda s: appels.append("confirmations") or 0)
    monkeypatch.setattr(tickets_svc, "cloturer_tickets_resolus_echus", lambda s: appels.append("tickets") or 0)
    monkeypatch.setattr(postes_demandes, "purger", lambda s: appels.append("postes") or 0)
    monkeypatch.setattr(purge, "purger_chartes_orphelines", lambda s: appels.append("chartes") or 0)

    assert reminders.tick(NOW) is None
    assert appels == ["confirmations", "tickets", "postes", "chartes"]


# --- E1-08 : reglages hors bornes -> 422, rien ne change ---

@pytest.mark.parametrize(
    "champ,valeur",
    [
        ("frequence_heures", 0),
        ("frequence_heures", 25),
        ("delai_nouvel_essai_minutes", 5),
        ("delai_nouvel_essai_minutes", 361),
        ("seuil_obsolescence_jours", 0),
        ("seuil_obsolescence_jours", 91),
        ("seuil_alerte_heures", 5),
        ("seuil_alerte_heures", 169),
        ("conservation_jours", 6),
        ("conservation_jours", 1000),
        ("mode", "inconnu"),
        ("frequence_heures", True),
    ],
)
def test_e1_08_reglage_hors_bornes_422_sans_modification(session_memoire, champ, valeur):
    avant = edr_socle.lire_reglages(session_memoire)
    with pytest.raises(HTTPException) as exc:
        edr_socle.enregistrer_reglages(session_memoire, {champ: valeur, "actif": True})
    assert exc.value.status_code == 422
    assert edr_socle.lire_reglages(session_memoire) == avant


def test_e1_08_reglages_valides_enregistres(session_memoire):
    apres = edr_socle.enregistrer_reglages(
        session_memoire,
        {
            "actif": True,
            "mode": "csv",
            "frequence_heures": 12,
            "delai_nouvel_essai_minutes": 30,
            "seuil_obsolescence_jours": 14,
            "seuil_alerte_heures": 24,
            "conservation_jours": 60,
        },
    )
    session_memoire.commit()
    assert apres == edr_socle.lire_reglages(session_memoire)
    assert apres["actif"] is True
    assert apres["conservation_jours"] == 60


# --- Relecture T2 : points 1 a 5 et mineurs ---

@pytest.mark.parametrize(
    "serie_generique",
    [
        "To Be Filled By O.E.M",
        "To_Be_Filled_By_O.E.M.",
        "Default_String",
        "NULL",
        "NOT AVAILABLE",
        "Not-Available",
        "SERIAL",
        "SERIAL NUMBER",
        "Serial_Number",
        "0123456789",
        "123456789",
    ],
)
def test_t2_point1_series_generiques_ponctuation_et_ajouts(serie_generique):
    actif_nom = CandidatKikan(
        type_objet="asset",
        objet_id=101,
        nom="ZZ-TEST-PC-GEN",
        numero_serie=serie_generique,
        identifiant_interne="ZZ-TEST-PC-GEN",
    )
    machine = MachineEdrDonnee(
        id_edr="ZZ-TEST-EDR-GEN",
        nom_hote="ZZ-TEST-PC-GEN",
        numero_serie=serie_generique,
    )
    res = rapprocher_machine(machine, [actif_nom])
    assert res.statut == STATUT_RAPPROCHEE
    assert res.cle == "nom_hote"
    assert res.candidat == actif_nom


def test_t2_point2_nom_hote_domaines_differents_et_ip():
    c_site_b = CandidatKikan(
        type_objet="asset",
        objet_id=201,
        nom="pc-01.siteb.exemple.test",
        identifiant_interne="pc-01.siteb.exemple.test",
    )
    c_site_a = CandidatKikan(
        type_objet="machine_virtuelle",
        objet_id=202,
        nom="pc-01.sitea.exemple.test",
    )
    c_court = CandidatKikan(
        type_objet="asset",
        objet_id=203,
        nom="pc-02",
        identifiant_interne="pc-02",
    )

    # Domaines differents : pas de rapprochement
    m_diff = MachineEdrDonnee(id_edr="ZZ-TEST-DOM-1", nom_hote="pc-01.sitea.exemple.test")
    assert rapprocher_machine(m_diff, [c_site_b]).statut == STATUT_HORS_INVENTAIRE

    # Meme domaine : rapprochee
    res_meme = rapprocher_machine(m_diff, [c_site_a, c_site_b])
    assert res_meme.statut == STATUT_RAPPROCHEE
    assert res_meme.candidat == c_site_a

    # Un des deux sans domaine : comparaison sur le nom court
    m_sans_dom = MachineEdrDonnee(id_edr="ZZ-TEST-DOM-2", nom_hote="pc-01")
    res_amb = rapprocher_machine(m_sans_dom, [c_site_a, c_site_b])
    assert res_amb.statut == STATUT_AMBIGUITE
    assert set(res_amb.candidats_ambigus) == {c_site_a, c_site_b}

    m_avec_dom = MachineEdrDonnee(id_edr="ZZ-TEST-DOM-3", nom_hote="pc-02.sitea.exemple.test")
    res_court = rapprocher_machine(m_avec_dom, [c_court])
    assert res_court.statut == STATUT_RAPPROCHEE
    assert res_court.candidat == c_court

    # Adresse IPv4 ou IPv6 comme nom d'hote : cle ignoree
    for ip_nom in ("192.0.2.10", "2001:db8::1", "[2001:db8::1]"):
        c_ip = CandidatKikan(type_objet="asset", objet_id=204, nom=ip_nom, identifiant_interne=ip_nom)
        m_ip = MachineEdrDonnee(id_edr="ZZ-TEST-IP", nom_hote=ip_nom)
        assert rapprocher_machine(m_ip, [c_ip]).statut == STATUT_HORS_INVENTAIRE


def test_t2_point3_id_edr_repete_cibles_differentes_ambiguite_sans_ordre():
    c1 = CandidatKikan(type_objet="asset", objet_id=301, nom="ZZ-TEST-C1", numero_serie="ZZ-TEST-SN-C1")
    c2 = CandidatKikan(type_objet="asset", objet_id=302, nom="ZZ-TEST-C2", numero_serie="ZZ-TEST-SN-C2")
    m1 = MachineEdrDonnee(id_edr="ZZ-TEST-SAME-ID", nom_hote="ZZ-TEST-C1", numero_serie="ZZ-TEST-SN-C1")
    m2 = MachineEdrDonnee(id_edr="ZZ-TEST-SAME-ID", nom_hote="ZZ-TEST-C2", numero_serie="ZZ-TEST-SN-C2")

    res_12 = rapprocher_machines([m1, m2], [c1, c2])["ZZ-TEST-SAME-ID"]
    res_21 = rapprocher_machines([m2, m1], [c1, c2])["ZZ-TEST-SAME-ID"]
    assert res_12.statut == STATUT_AMBIGUITE
    assert res_12.candidat is None
    assert set(res_12.candidats_ambigus) == {c1, c2}
    assert res_12 == res_21


def test_t2_point4_rapprocher_avis_equivalence_et_nombre_evaluations(monkeypatch):
    def _reference_rapprocher_avis(machine, cves_avis, produits_avis):
        cves_cible = {c for raw in cves_avis if (c := edr_moteur.normaliser_cve(raw))}
        cves_machine = {c for raw in machine.cves if (c := edr_moteur.normaliser_cve(raw))}
        communes = tuple(sorted(cves_cible & cves_machine))
        if communes:
            return edr_moteur.ResultatRapprochementAvis(
                machine.id_edr, machine.nom_hote, NIVEAU_CVE, cves_trouvees=communes
            )
        produits_norm = [p for raw in produits_avis if (p := edr_moteur.normaliser_texte_produit(raw))]
        trouves = []
        if produits_norm and machine.logiciels:
            for log in machine.logiciels:
                prod_norm = edr_moteur.normaliser_texte_produit(log.produit)
                lib = edr_moteur._libelle_logiciel(log)
                complet_norm = edr_moteur.normaliser_texte_produit(lib)
                if any(
                    edr_moteur._contient_sequence_mots(adv, prod_norm)
                    or edr_moteur._contient_sequence_mots(complet_norm, adv)
                    for adv in produits_norm
                ):
                    if lib and lib not in trouves:
                        trouves.append(lib)
        if trouves:
            return edr_moteur.ResultatRapprochementAvis(
                machine.id_edr, machine.nom_hote, NIVEAU_PRODUIT, logiciels_trouves=tuple(trouves)
            )
        return edr_moteur.ResultatRapprochementAvis(machine.id_edr, machine.nom_hote, NIVEAU_SANS)

    cves_avis = ("CVE-2026-90001", "cve-2026-90002", "invalide")
    produits_avis = (
        "Navigateur Demo",
        "Serveur Web Alpha 2.4",
        "Suite Bureautique Pro",
        "1234",
        "ab",
    )
    logiciels_communs = (
        LogicielEdrDonnee(produit="Navigateur Demo", version="12.0"),
        LogicielEdrDonnee(produit="Serveur Web Alpha", version="2.4.1"),
        LogicielEdrDonnee(produit="Outil Neutre", version="1.0"),
        LogicielEdrDonnee(produit="Suite Bureautique", version="2026"),
    )
    machines = [
        MachineEdrDonnee(id_edr="ZZ-TEST-AV-1", nom_hote="pc-1", cves=("CVE-2026-90001",), logiciels=logiciels_communs),
        MachineEdrDonnee(id_edr="ZZ-TEST-AV-2", nom_hote="pc-2", logiciels=logiciels_communs),
        MachineEdrDonnee(id_edr="ZZ-TEST-AV-3", nom_hote="pc-3", logiciels=(logiciels_communs[2],)),
        MachineEdrDonnee(
            id_edr="ZZ-TEST-AV-4",
            nom_hote="pc-4",
            logiciels=(logiciels_communs[0], logiciels_communs[0], logiciels_communs[1]),
        ),
    ]
    avis = edr_moteur.preparer_avis(cves_avis, produits_avis)
    for m in machines:
        attendu = _reference_rapprocher_avis(m, cves_avis, produits_avis)
        assert rapprocher_avis(m, cves_avis, produits_avis) == attendu
        assert rapprocher_avis(m, avis) == attendu

    # Compte le nombre d'evaluations distinctes : 30 machines partageant 4 logiciels -> 4 evaluations max
    nb_evals = [0]
    orig_eval = edr_moteur._evaluer_logiciel_avis

    def _compter_eval(*args, **kwargs):
        nb_evals[0] += 1
        return orig_eval(*args, **kwargs)

    monkeypatch.setattr(edr_moteur, "_evaluer_logiciel_avis", _compter_eval)
    lot = [
        MachineEdrDonnee(id_edr=f"ZZ-TEST-LOT-AV-{i}", nom_hote=f"pc-{i}", logiciels=logiciels_communs)
        for i in range(30)
    ]
    res_lot = edr_moteur.rapprocher_machines_avis(lot, cves_avis, produits_avis)
    assert len(res_lot) == 30
    assert nb_evals[0] == len(logiciels_communs)


def test_t2_point5_verrouiller_edr_machines_commun_et_alignement(session_memoire, monkeypatch):
    from app import ordre_verrous

    appels_verrou = []
    orig_verrou = ordre_verrous.verrouiller_edr_machines

    def _espion_verrou(session, filtre, *, limite=None, sans_attente=False):
        appels_verrou.append((limite, sans_attente))
        return orig_verrou(session, filtre, limite=limite, sans_attente=sans_attente)

    monkeypatch.setattr(edr_socle, "verrouiller_edr_machines", _espion_verrou)
    monkeypatch.setattr(edr_socle, "audit_scelle", lambda *a, **kw: None)

    src = EdrSource(nom="ZZ-TEST-SRC-V", mode="csv")
    session_memoire.add(src)
    session_memoire.flush()
    m = EdrMachine(
        source_id=src.id,
        id_edr="ZZ-TEST-V1",
        nom_hote="ZZ-TEST-PC-V1",
        derniere_vue_le=NOW - timedelta(days=40),
        disparue_le=NOW - timedelta(days=35),
    )
    session_memoire.add(m)
    session_memoire.commit()

    assert edr_socle.purger_disparues(session_memoire, NOW) == 1
    assert appels_verrou == [(edr_socle.PURGE_LOT_MAX, True)]


def test_t2_mineur_purge_zero_ferme_transaction(session_memoire):
    assert edr_socle.purger_disparues(session_memoire, NOW) == 0
    assert session_memoire.in_transaction() is False


def test_t2_mineurs_invisibles_cve_uuid_et_candidat_duplique():
    # Caracteres de controle, bidirectionnels et de largeur nulle retires
    assert edr_moteur.normaliser_numero_serie("ZZ\u200b-TEST-\u202eSN01\x00") == "ZZ-TEST-SN01"
    assert edr_moteur.normaliser_nom_hote("pc\u200b-01\u200f.sitea\x07.exemple.test") == "pc-01.sitea.exemple.test"
    assert edr_moteur.normaliser_texte_produit("Nav\u200bigateur \ufeffDemo\x00") == "navigateur demo"

    # CVE : chiffres ASCII [0-9] uniquement
    assert edr_moteur.normaliser_cve("CVE-2026-90001") == "CVE-2026-90001"
    assert edr_moteur.normaliser_cve("CVE-\u0662\u0660\u0662\u0666-90001") is None

    # UUID : format 8-4-4-4-12 ou 32 hex, generiques filtres
    assert edr_moteur.normaliser_uuid("11111111222233334444555555555555") == "11111111-2222-3333-4444-555555555555"
    assert edr_moteur.normaliser_uuid("11111111-22223333-4444-555555555555") is None
    assert edr_moteur.normaliser_uuid("03000200-0400-0500-0006-000700080009") is None
    assert edr_moteur.normaliser_uuid("11111111-1111-1111-1111-111111111111") is None
    assert edr_moteur.normaliser_uuid("aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa") is None

    # Meme candidat (type, id) fourni deux fois : pas de fausse ambiguite
    c = CandidatKikan(type_objet="asset", objet_id=401, nom="ZZ-TEST-UNIQ", numero_serie="ZZ-TEST-SN-UNIQ")
    m = MachineEdrDonnee(id_edr="ZZ-TEST-UNIQ-M", nom_hote="ZZ-TEST-UNIQ", numero_serie="ZZ-TEST-SN-UNIQ")
    res = rapprocher_machine(m, [c, c])
    assert res.statut == STATUT_RAPPROCHEE
    assert res.candidat == c


def test_uuid_generique_0001_ignore():
    uuid_0001 = "00000000-0000-0000-0000-000000000001"
    assert edr_moteur.normaliser_uuid(uuid_0001) is None
    assert edr_moteur.normaliser_uuid("00000000000000000000000000000001") is None

    vm = CandidatKikan(
        type_objet="machine_virtuelle",
        objet_id=402,
        nom="ZZ-TEST-VM-0001",
        uuid_materiel=uuid_0001,
    )
    machine = MachineEdrDonnee(
        id_edr="ZZ-TEST-EDR-0001",
        nom_hote="ZZ-TEST-AUTRE-0001",
        uuid_materiel=uuid_0001,
    )
    assert rapprocher_machine(machine, [vm]).statut == STATUT_HORS_INVENTAIRE


def test_e3b_types_suivis_reglages_defaut_validation_et_cycle_de_vie(session_memoire):
    assert edr_socle.lire_reglages(session_memoire)["types_materiel_suivis_ids"] == []
    assert edr_socle.CLE_TYPES_SUIVIS in edr_socle.CLES_REGLAGES

    t_pc = AssetType(nom="Ordinateur portable", actif=True)
    t_srv = AssetType(nom="Serveur", actif=True)
    t_ecran = AssetType(nom="Ecran", actif=True)
    session_memoire.add_all([t_pc, t_srv, t_ecran])
    session_memoire.commit()
    session_memoire.refresh(t_pc)
    session_memoire.refresh(t_srv)
    session_memoire.refresh(t_ecran)

    # Enregistrement deduplique et trie
    apres = edr_socle.enregistrer_reglages(
        session_memoire,
        {"types_materiel_suivis_ids": [t_srv.id, t_pc.id, t_srv.id]},
    )
    session_memoire.commit()
    assert apres["types_materiel_suivis_ids"] == sorted([t_pc.id, t_srv.id])
    assert edr_socle.types_materiel_suivis_noms(session_memoire) == {"ordinateur portable", "serveur"}

    # Renommage d'un AssetType : l'ID reste suivi, le nom suit automatiquement
    t_pc.nom = "PC Portable"
    session_memoire.add(t_pc)
    session_memoire.commit()
    assert edr_socle.lire_reglages(session_memoire)["types_materiel_suivis_ids"] == sorted([t_pc.id, t_srv.id])
    assert edr_socle.types_materiel_suivis_noms(session_memoire) == {"pc portable", "serveur"}

    # Desactivation d'un AssetType : reste suivi pour les actifs existants
    t_srv.actif = False
    session_memoire.add(t_srv)
    session_memoire.commit()
    assert edr_socle.lire_reglages(session_memoire)["types_materiel_suivis_ids"] == sorted([t_pc.id, t_srv.id])
    assert "serveur" in edr_socle.types_materiel_suivis_noms(session_memoire)

    # Suppression d'un AssetType : ignore proprement a la lecture
    session_memoire.delete(t_srv)
    session_memoire.commit()
    assert edr_socle.lire_reglages(session_memoire)["types_materiel_suivis_ids"] == [t_pc.id]
    assert edr_socle.types_materiel_suivis_noms(session_memoire) == {"pc portable"}

    # Valeurs invalides -> 422 sans rien modifier
    avant = edr_socle.lire_reglages(session_memoire)
    for invalide in ("1", [True], [0], [-3], [999999], [t_pc.id, 999999]):
        with pytest.raises(HTTPException) as exc:
            edr_socle.enregistrer_reglages(session_memoire, {"types_materiel_suivis_ids": invalide})
        assert exc.value.status_code == 422
    assert edr_socle.lire_reglages(session_memoire) == avant

    # Valeur corrompue en base -> liste vide sans erreur
    appsettings.put(session_memoire, edr_socle.CLE_TYPES_SUIVIS, "pas-du-json")
    session_memoire.commit()
    assert edr_socle.lire_reglages(session_memoire)["types_materiel_suivis_ids"] == []

