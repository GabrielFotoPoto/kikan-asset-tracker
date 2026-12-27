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
"""Essais unitaires du lot E3a : moteur EDR borne et propositions sur ticket de correctif.

Couvre :
- Equivalence stricte du moteur optimise contre l'algorithme simple de reference sur >= 500 lots.
- Performance deterministe par nombre de comparaisons (jamais par duree horloge).
- Passe CVE complete avec >= 2 000 CVE, jamais tronquee par le budget produits.
- Bornes deterministes, troncature explicite (comptes_exacts=False) et accroche CERT-FR.
- Criteres E3-01 a E3-07, droits 404 neutre, portee d'entite, audit fail-closed 503,
  reevaluation directe a l'ajout, effet reel de edr_actif et edr_seuil_obsolescence_jours.
Donnees fictives ZZ-TEST-* uniquement. ASCII strict.
"""
from datetime import date, datetime, timedelta
import json
import os
import random
import secrets
import subprocess
import sys
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

os.environ.setdefault("KIKAN_SECRET_KEY", secrets.token_urlsafe(48))
os.environ.setdefault("KIKAN_ENV", "development")

from fastapi import HTTPException  # noqa: E402
import pytest  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402
from sqlmodel import Session, SQLModel, create_engine, select  # noqa: E402

from app import appsettings, audit as audit_mod, edr_moteur, edr_propositions, edr_socle  # noqa: E402
from app.edr_moteur import (  # noqa: E402
    LogicielEdrDonnee,
    MachineEdrDonnee,
    NIVEAU_CVE,
    NIVEAU_PRODUIT,
    NIVEAU_SANS,
)
from app.models import (  # noqa: E402
    Account,
    Asset,
    AssetStatus,
    AssetType,
    AuditLog,
    EdrMachine,
    EdrMachineCve,
    EdrMachineLogiciel,
    EdrSource,
    Entite,
    MachineVirtuelle,
    Role,
    Ticket,
    TicketCorrectif,
    TicketCorrectifAppareil,
    TicketNature,
    VmSource,
)
from app.routers import edr_propositions as edr_prop_router  # noqa: E402
from app.scope import GLOBAL, Scope  # noqa: E402


NOW = datetime(2026, 12, 26, 12, 0, 0)


# --- Reference simple (ancien algorithme, dans les tests uniquement) ---

def _ref_contient_sequence_mots(texte: str, motif: str) -> bool:
    if len(motif) < 3 or motif.isdigit():
        return False
    mots = motif.split()
    if not any(len(mot) >= 3 and not mot.isdigit() for mot in mots):
        return False
    return f" {motif} " in f" {texte} "


def _ref_evaluer_logiciel(produits_norm: list[str], log: LogicielEdrDonnee) -> tuple[bool, str]:
    lib = f"{log.produit.strip()} {log.version.strip()}".strip() if log.version else log.produit.strip()
    if not lib:
        return False, ""
    complet_norm = edr_moteur.normaliser_texte_produit(lib)
    prod_norm = edr_moteur.normaliser_texte_produit(log.produit)
    for adv in produits_norm:
        if _ref_contient_sequence_mots(adv, prod_norm) or _ref_contient_sequence_mots(complet_norm, adv):
            return True, lib
    return False, ""


def _ref_rapprocher_machines_avis(
    machines: list[MachineEdrDonnee],
    cves_avis: list[str],
    produits_avis: list[str],
) -> list[edr_moteur.ResultatRapprochementAvis]:
    cves_set = {c for raw in cves_avis if (c := edr_moteur.normaliser_cve(raw))}
    produits_norm: list[str] = []
    deja: set[str] = set()
    for raw in produits_avis:
        p = edr_moteur.normaliser_texte_produit(raw)
        if p and p not in deja:
            deja.add(p)
            produits_norm.append(p)
    sortie = []
    for m in machines:
        if cves_set and m.cves:
            communes = tuple(sorted(cves_set & {c for raw in m.cves if (c := edr_moteur.normaliser_cve(raw))}))
            if communes:
                sortie.append(edr_moteur.ResultatRapprochementAvis(m.id_edr, m.nom_hote, NIVEAU_CVE, cves_trouvees=communes))
                continue
        trouves: list[str] = []
        for log in m.logiciels:
            ok, lib = _ref_evaluer_logiciel(produits_norm, log)
            if ok and lib and lib not in trouves:
                trouves.append(lib)
        if trouves:
            sortie.append(edr_moteur.ResultatRapprochementAvis(m.id_edr, m.nom_hote, NIVEAU_PRODUIT, logiciels_trouves=tuple(trouves)))
        else:
            sortie.append(edr_moteur.ResultatRapprochementAvis(m.id_edr, m.nom_hote, NIVEAU_SANS))
    return sortie


# --- A. Tests du moteur EDR borne ---

def test_moteur_equivalence_reference_600_lots():
    """Compare le moteur optimise a la reference simple sur 600 lots deterministes : 0 ecart tolere."""
    rng = random.Random(20261226)
    vocab = [
        "navigateur", "serveur", "client", "messagerie", "demo", "module", "noyau",
        "securite", "reseau", "edition", "pro", "lts", "web", "base", "donnee",
        "editeur", "systeme", "a", "b", "io", "v2", "12", "2026", "3", "0",
        "Securite", "Reseau-Alpha", "Outil_Beta", "Cafe", "Ete", "", "   ",
    ]
    accents = ["securite", "reseau", "systeme", "cafe", "ete", "edition", "module"]
    accents_variantes = ["s\u00e9curit\u00e9", "r\u00e9seau", "syst\u00e8me", "caf\u00e9", "\u00e9t\u00e9", "\u00e9dition", "m\u00f4dule"]

    def _phrase(min_m: int, max_m: int) -> str:
        n = rng.randint(min_m, max_m)
        mots = []
        for _ in range(n):
            if rng.random() < 0.15:
                mots.append(rng.choice(accents_variantes))
            else:
                mots.append(rng.choice(vocab))
        sep = rng.choice([" ", "-", "_", ".", " / "])
        return sep.join(mots)

    for lot_idx in range(600):
        nb_prod_avis = rng.randint(0, 12)
        produits_avis = [_phrase(0, 5) for _ in range(nb_prod_avis)]
        if lot_idx % 20 == 0:
            produits_avis.extend(["", "   ", "12 34", "a b", "demo demo", "navigateur demo 12"])
        cves_avis = [f"CVE-2026-{90000 + rng.randint(0, 15)}" for _ in range(rng.randint(0, 4))]

        machines = []
        for m_idx in range(rng.randint(1, 5)):
            logs = []
            for _ in range(rng.randint(0, 6)):
                if rng.random() < 0.25 and produits_avis:
                    base = rng.choice(produits_avis)
                    if rng.random() < 0.5:
                        prod = base
                    else:
                        morceaux = base.split()
                        prod = " ".join(morceaux[:max(1, len(morceaux) - 1)]) if morceaux else base
                else:
                    prod = _phrase(0, 4)
                ver = rng.choice([None, "", "1.0", "12.0", "2026.1", "lts", "demo", "3"])
                logs.append(LogicielEdrDonnee(produit=prod, version=ver))
            cves_m = tuple(f"CVE-2026-{90000 + rng.randint(0, 30)}" for _ in range(rng.randint(0, 3)))
            machines.append(MachineEdrDonnee(
                id_edr=f"ZZ-TEST-EQ-{lot_idx}-{m_idx}",
                nom_hote=f"ZZ-TEST-PC-{m_idx}",
                cves=cves_m,
                logiciels=tuple(logs),
            ))

        attendu = _ref_rapprocher_machines_avis(machines, cves_avis, produits_avis)
        obtenu = edr_moteur.evaluer_machines_avis(machines, cves_avis, produits_avis)
        assert not obtenu.tronque, f"Lot {lot_idx} tronque de facon inattendue"
        assert obtenu.resultats == attendu, f"Ecart detecte au lot {lot_idx}: {obtenu.resultats} != {attendu}"


def test_moteur_performance_nombre_comparaisons_deterministe():
    """Le nombre de comparaisons produits est deterministe et tres inferieur au produit cartesien."""
    produits_avis = [f"Serveur Commun Module{i:03d} Edition" for i in range(200)]
    logiciels = tuple(
        LogicielEdrDonnee(produit=f"Serveur Commun Autre{j:03d}", version="1.0")
        for j in range(100)
    )
    machines = [
        MachineEdrDonnee(id_edr=f"ZZ-TEST-PERF-{k}", nom_hote=f"ZZ-TEST-PC-{k}", logiciels=logiciels)
        for k in range(5)
    ]
    eval1 = edr_moteur.evaluer_machines_avis(machines, (), produits_avis)
    eval2 = edr_moteur.evaluer_machines_avis(machines, (), produits_avis)
    assert eval1.comparaisons_produits == eval2.comparaisons_produits
    # Produit cartesien naif : 100 logiciels distincts * 200 produits = 20 000 comparaisons.
    # Grace a l'intersection par mot rare + ancrage, on attend un nombre tres faible (< 500).
    assert eval1.comparaisons_produits < 500
    assert eval1.logiciels_distincts == 100
    assert not eval1.tronque


def test_moteur_passe_cve_complete_2000_cves_jamais_tronquee():
    """Passe CVE d'abord, 2 000 CVE acceptees sans plafond a 200, jamais tronquee par le budget produits."""
    cves_avis = [f"CVE-2026-{10000 + i}" for i in range(2_000)]
    produits_avis = [f"Produit Demo {i}" for i in range(20)]
    machines = [
        MachineEdrDonnee(
            id_edr="ZZ-TEST-CVE-1",
            nom_hote="ZZ-TEST-PC-1",
            cves=("CVE-2026-11999",),
            logiciels=(LogicielEdrDonnee("Produit Demo 1", "1.0"),),
        ),
        MachineEdrDonnee(
            id_edr="ZZ-TEST-PROD-2",
            nom_hote="ZZ-TEST-PC-2",
            logiciels=(
                LogicielEdrDonnee("Autre Log A", "1.0"),
                LogicielEdrDonnee("Autre Log B", "1.0"),
                LogicielEdrDonnee("Produit Demo 2", "1.0"),
            ),
        ),
    ]
    # Budget produits minimal (1 logiciel distinct max) : la passe CVE reste 100% complete.
    ev = edr_moteur.evaluer_machines_avis(
        machines,
        cves_avis,
        produits_avis,
        max_logiciels_distincts=1,
    )
    assert len(edr_moteur.preparer_avis(cves_avis, ()).cves) == 2_000
    assert ev.resultats[0].niveau == NIVEAU_CVE
    assert ev.resultats[0].cves_trouvees == ("CVE-2026-11999",)
    assert ev.tronque is True
    assert "logiciels_distincts" in ev.motifs_troncature


def test_moteur_bornes_deterministes_et_accroche_certfr():
    """Bornes techniques (produits avis, comparaisons) et accroche avis_tronque CERT-FR."""
    assert edr_moteur.MAX_PRODUITS_AVIS >= 100
    assert edr_moteur.MAX_CARACTERES_PRODUIT_AVIS >= 100
    assert edr_moteur.MAX_LOGICIELS_DISTINCTS >= 1_000
    assert edr_moteur.MAX_COMPARAISONS_PRODUITS >= 10_000
    assert edr_moteur.MAX_DUREE_EVALUATION_SEC == 2.0

    # Trop de produits d'avis -> tronque
    trop_produits = [f"Logiciel Unique{i}" for i in range(edr_moteur.MAX_PRODUITS_AVIS + 5)]
    ev_p = edr_moteur.evaluer_machines_avis([], (), trop_produits)
    assert ev_p.tronque is True
    assert "produits_avis" in ev_p.motifs_troncature

    # Accroche CERT-FR avis_tronque=True
    ev_c = edr_moteur.evaluer_machines_avis([], ("CVE-2026-90001",), (), avis_tronque=True)
    assert ev_c.tronque is True
    assert "avis_certfr_tronque" in ev_c.motifs_troncature

    # Extraction depuis avis_copie JSON avec marque future de troncature
    cves, prods, tronque = edr_moteur.extraire_avis_copie({"cves": ["CVE-2026-90001"], "produits": ["Demo"], "tronque": True})
    assert cves == ("CVE-2026-90001",)
    assert prods == ("Demo",)
    assert tronque is True


def test_extraire_avis_copie_totaux_certfr():
    """cves_total / produits_total > nb gardes marque avis_tronque ; ==, None et mauvais types ignores."""
    from types import SimpleNamespace

    # Depassement sur dict JSON
    _, _, t_cve = edr_moteur.extraire_avis_copie(
        {"cves": ["CVE-2026-90001"], "produits": ["Demo"], "cves_total": 2, "produits_total": 1}
    )
    assert t_cve is True
    _, _, t_prod = edr_moteur.extraire_avis_copie(
        {"cves": ["CVE-2026-90001"], "produits": ["Demo"], "cves_total": 1, "produits_total": 3}
    )
    assert t_prod is True

    # Depassement sur objet avis CERT-FR
    obj_cve = SimpleNamespace(cves=("CVE-2026-90001",), produits=("Demo",), cves_total=5, produits_total=1)
    assert edr_moteur.extraire_avis_copie(obj_cve)[2] is True
    obj_prod = SimpleNamespace(cves=("CVE-2026-90001",), produits=("Demo",), cves_total=1, produits_total=4)
    assert edr_moteur.extraire_avis_copie(obj_prod)[2] is True

    # Egalite exacte -> non tronque
    _, _, t_egal = edr_moteur.extraire_avis_copie(
        {"cves": ["CVE-2026-90001", "CVE-2026-90002"], "produits": ["Demo"], "cves_total": 2, "produits_total": 1}
    )
    assert t_egal is False

    # Ancienne copie avec null ou champs absents -> non tronque
    assert edr_moteur.extraire_avis_copie({"cves": ["CVE-2026-90001"], "produits": ["Demo"]})[2] is False
    assert edr_moteur.extraire_avis_copie(
        {"cves": ["CVE-2026-90001"], "produits": ["Demo"], "cves_total": None, "produits_total": None}
    )[2] is False

    # Valeurs de mauvais type (str, bool avec liste vide, float, negatif, dict) -> ignorees proprement
    for mauvais in ("10", True, False, 10.5, -1, {"n": 10}):
        _, _, t_m_cve = edr_moteur.extraire_avis_copie({"cves": [], "produits": [], "cves_total": mauvais})
        assert t_m_cve is False, f"cves_total={mauvais!r} ne doit pas marquer tronque"
        _, _, t_m_prod = edr_moteur.extraire_avis_copie({"cves": [], "produits": [], "produits_total": mauvais})
        assert t_m_prod is False, f"produits_total={mauvais!r} ne doit pas marquer tronque"


# --- Fixtures base en memoire pour la partie B (propositions serveur + routes) ---

@pytest.fixture()
def session_memoire():
    moteur = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    SQLModel.metadata.create_all(moteur)
    with Session(moteur) as session:
        yield session


def _creer_contexte_base(
    session: Session,
    *,
    cves: list[str] | None = None,
    produits: list[str] | None = None,
    avis_tronque: bool = False,
    actif: bool = True,
    seuil_obsolescence_jours: int = 7,
    seuil_alerte_heures: int = 48,
    derniere_lecture_le: datetime | None = None,
):
    e_a = Entite(code="ZZ-ENT-A", nom="Entite A Test")
    e_b = Entite(code="ZZ-ENT-B", nom="Entite B Test")
    session.add_all([e_a, e_b])
    session.flush()

    acc_info = Account(username="zz-test-info", password_hash="x", nom_affiche="Tech Test", role=Role.informatique)
    acc_rh = Account(username="zz-test-rh", password_hash="x", nom_affiche="RH Test", role=Role.rh)
    acc_lec = Account(username="zz-test-lec", password_hash="x", nom_affiche="Lec Test", role=Role.lecture)
    acc_dem = Account(username="zz-test-dem", password_hash="x", nom_affiche="Dem Test", role=Role.demandeur)
    session.add_all([acc_info, acc_rh, acc_lec, acc_dem])
    session.flush()

    nature = TicketNature(code="zz_correctif", libelle="Correctif Test", suivi_correctif=True, actif=True)
    session.add(nature)
    session.flush()

    ticket = Ticket(
        reference="ZZ-TEST-TKT-001",
        nature_code=nature.code,
        titre="Correctif test",
        description="Test",
        statut="ouvert",
        criticite="haute",
        cree_le=NOW - timedelta(days=1),
        maj_le=NOW - timedelta(days=1),
    )
    session.add(ticket)
    session.flush()

    copie = {"cves": cves or [], "produits": produits or []}
    if avis_tronque:
        copie["tronque"] = True
    cor = TicketCorrectif(
        ticket_id=ticket.id,
        actif=True,
        delai_court_jours=7,
        delai_long_jours=30,
        alerte_avant_jours=3,
        echeance_le=date(2027, 1, 15),
        reference_certfr="CERTFR-2026-AVI-9999",
        avis_copie=json.dumps(copie),
        avis_copie_le=NOW - timedelta(hours=2),
    )
    session.add(cor)

    t_pc = AssetType(nom="Ordinateur portable", actif=True)
    session.add(t_pc)
    session.flush()

    edr_socle.enregistrer_reglages(
        session,
        {
            "actif": actif,
            "seuil_obsolescence_jours": seuil_obsolescence_jours,
            "seuil_alerte_heures": seuil_alerte_heures,
            "types_materiel_suivis_ids": [t_pc.id],
        },
    )

    src = EdrSource(
        nom="ZZ-TEST-SRC",
        mode="csv",
        derniere_lecture_le=derniere_lecture_le if derniere_lecture_le is not None else (NOW - timedelta(hours=1)),
        dernier_statut="ok",
    )
    session.add(src)
    session.commit()
    return {
        "entite_a": e_a,
        "entite_b": e_b,
        "info": acc_info,
        "rh": acc_rh,
        "lecture": acc_lec,
        "demandeur": acc_dem,
        "ticket": ticket,
        "source": src,
    }


class _ReponseDirecte:
    def __init__(self, status_code: int, payload: dict):
        self.status_code = status_code
        self._payload = payload
        self.text = json.dumps(payload)

    def json(self) -> dict:
        return self._payload


class _ClientDirect:
    """Appelle directement les gestionnaires FastAPI sans httpx/TestClient (absent de l'image API)."""

    def __init__(self, session: Session, account: Account, scope: Scope | None = None):
        self._session = session
        self._account = account
        self._scope = scope if scope is not None else GLOBAL
        self._req = SimpleNamespace(headers={}, client=SimpleNamespace(host="127.0.0.1"))

    def _verifier_role(self) -> Account:
        return edr_prop_router._informatique(self._account)

    def get(self, url: str) -> _ReponseDirecte:
        parts = urlsplit(url)
        ticket_id = int(parts.path.split("/")[2])
        qs = parse_qs(parts.query)
        page = int(qs["page"][0]) if "page" in qs else 1
        par_page = int(qs["par_page"][0]) if "par_page" in qs else edr_propositions.PAR_PAGE_DEFAUT
        niveau = qs["niveau"][0] if "niveau" in qs else None
        try:
            admin = self._verifier_role()
            out = edr_prop_router.get_propositions_edr(
                request=self._req,
                ticket_id=ticket_id,
                page=page,
                par_page=par_page,
                niveau=niveau,
                session=self._session,
                scope=self._scope,
                admin=admin,
            )
            return _ReponseDirecte(200, out.model_dump())
        except HTTPException as exc:
            return _ReponseDirecte(exc.status_code, {"detail": exc.detail})

    def post(self, url: str, *, json: dict) -> _ReponseDirecte:
        ticket_id = int(urlsplit(url).path.split("/")[2])
        try:
            admin = self._verifier_role()
            data = edr_propositions.AjoutPropositionsEdrIn(**json)
            out = edr_prop_router.post_propositions_edr_ajouter(
                request=self._req,
                ticket_id=ticket_id,
                data=data,
                session=self._session,
                scope=self._scope,
                admin=admin,
            )
            return _ReponseDirecte(200, out.model_dump())
        except HTTPException as exc:
            return _ReponseDirecte(exc.status_code, {"detail": exc.detail})


def _client_pour(session: Session, account: Account, scope: Scope | None = None) -> _ClientDirect:
    return _ClientDirect(session, account, scope=scope)


# --- E3-01 : 4 propositions (3 Kikan + 1 hors inventaire) sur 42 couvertes et 6 hors couverture ---

def test_e3_01_propositions_et_compteurs_couverture(session_memoire, monkeypatch):
    ctx = _creer_contexte_base(session_memoire, cves=["CVE-2026-90001"], produits=["Navigateur Demo"])
    monkeypatch.setattr(edr_propositions, "_maintenant", lambda: NOW)

    # 48 materiels Kikan dans l'entite A
    assets = []
    for i in range(48):
        a = Asset(
            identifiant_interne=f"ZZ-TEST-PC-{i:03d}",
            numero_serie=f"ZZ-TEST-SN-{i:04d}",
            type="Ordinateur portable",
            statut=AssetStatus.affecte,
            entite_id=ctx["entite_a"].id,
        )
        session_memoire.add(a)
        assets.append(a)
    session_memoire.flush()

    # 42 machines EDR couvertes correspondant aux 42 premiers materiels + 1 machine hors inventaire
    machines_edr = []
    for i in range(42):
        m = EdrMachine(
            source_id=ctx["source"].id,
            id_edr=f"ZZ-TEST-EDR-{i:03d}",
            nom_hote=f"ZZ-TEST-PC-{i:03d}",
            numero_serie=f"ZZ-TEST-SN-{i:04d}",
            derniere_vue_le=NOW - timedelta(hours=2),
        )
        session_memoire.add(m)
        machines_edr.append(m)
    m_hors = EdrMachine(
        source_id=ctx["source"].id,
        id_edr="ZZ-TEST-EDR-HORS",
        nom_hote="ZZ-TEST-HORS-INV",
        numero_serie="ZZ-TEST-SN-9999",
        derniere_vue_le=NOW - timedelta(hours=2),
    )
    session_memoire.add(m_hors)
    session_memoire.flush()

    # 2 machines Kikan + 1 hors inventaire en passe 1 (CVE) ; 1 machine Kikan en passe 2 (produit)
    session_memoire.add_all([
        EdrMachineCve(machine_id=machines_edr[0].id, cve_id="CVE-2026-90001"),
        EdrMachineCve(machine_id=machines_edr[1].id, cve_id="CVE-2026-90001"),
        EdrMachineCve(machine_id=m_hors.id, cve_id="CVE-2026-90001"),
        EdrMachineLogiciel(machine_id=machines_edr[2].id, produit="Navigateur Demo", version="12.0"),
    ])
    session_memoire.commit()

    client = _client_pour(session_memoire, ctx["info"])
    r = client.get(f"/tickets/{ctx['ticket'].id}/correctif/propositions-edr")
    assert r.status_code == 200, r.text
    corps = r.json()

    assert corps["source_active"] is True
    assert corps["total_propositions"] == 4
    assert corps["nb_concerne_cve"] == 3
    assert corps["nb_a_verifier_produit"] == 1
    assert corps["machines_kikan_total"] == 48
    assert corps["machines_kikan_couvertes"] == 42
    assert corps["nb_sans_correspondance"] == 39
    assert corps["nb_hors_couverture"] == 6
    assert corps["tronque"] is False
    assert corps["comptes_exacts"] is True
    assert len(corps["propositions"]) == 4

    # Aucun appareil ajoute automatiquement au ticket
    lignes = session_memoire.exec(select(TicketCorrectifAppareil)).all()
    assert lignes == []


# --- E3-02 : ajout d'une selection de 2 machines sur 4 ---

def test_e3_02_ajouter_selection_uniquement_cochees(session_memoire, monkeypatch):
    ctx = _creer_contexte_base(session_memoire, cves=["CVE-2026-90001"])
    monkeypatch.setattr(edr_propositions, "_maintenant", lambda: NOW)

    a1 = Asset(identifiant_interne="ZZ-TEST-PC-01", numero_serie="ZZ-TEST-SN-0001", entite_id=ctx["entite_a"].id)
    a2 = Asset(identifiant_interne="ZZ-TEST-PC-02", numero_serie="ZZ-TEST-SN-0002", entite_id=ctx["entite_a"].id)
    session_memoire.add_all([a1, a2])
    session_memoire.flush()

    m1 = EdrMachine(source_id=ctx["source"].id, id_edr="ZZ-TEST-1", nom_hote="ZZ-TEST-PC-01", numero_serie="ZZ-TEST-SN-0001", derniere_vue_le=NOW)
    m2 = EdrMachine(source_id=ctx["source"].id, id_edr="ZZ-TEST-2", nom_hote="ZZ-TEST-PC-02", numero_serie="ZZ-TEST-SN-0002", derniere_vue_le=NOW)
    m3 = EdrMachine(source_id=ctx["source"].id, id_edr="ZZ-TEST-3", nom_hote="ZZ-TEST-HORS-03", derniere_vue_le=NOW)
    m4 = EdrMachine(source_id=ctx["source"].id, id_edr="ZZ-TEST-4", nom_hote="ZZ-TEST-HORS-04", derniere_vue_le=NOW)
    session_memoire.add_all([m1, m2, m3, m4])
    session_memoire.flush()
    for m in (m1, m2, m3, m4):
        session_memoire.add(EdrMachineCve(machine_id=m.id, cve_id="CVE-2026-90001"))
    session_memoire.commit()

    client = _client_pour(session_memoire, ctx["info"])
    # On coche uniquement m1 (Asset Kikan) et m3 (hors inventaire -> libelle libre)
    r = client.post(
        f"/tickets/{ctx['ticket'].id}/correctif/propositions-edr/ajouter",
        json={"machine_edr_ids": [m1.id, m3.id]},
    )
    assert r.status_code == 200, r.text
    res = r.json()
    assert res["ajoutes"] == 2
    assert res["deja_presents"] == 0
    assert res["ignores"] == []

    lignes = session_memoire.exec(select(TicketCorrectifAppareil).where(TicketCorrectifAppareil.ticket_id == ctx["ticket"].id)).all()
    assert len(lignes) == 2
    assert all(l.etat == "a_faire" for l in lignes)
    assert {l.asset_id for l in lignes} == {a1.id, None}
    assert {l.libelle for l in lignes} == {None, "ZZ-TEST-HORS-03"}


# --- E3-03 : cloisonnement par entite (SQL + totaux + refus ajout hors portee) ---

def test_e3_03_portee_entite_filtre_propositions_totaux_et_ajout(session_memoire, monkeypatch):
    ctx = _creer_contexte_base(session_memoire, cves=["CVE-2026-90001"])
    monkeypatch.setattr(edr_propositions, "_maintenant", lambda: NOW)

    a_a = Asset(identifiant_interne="ZZ-TEST-ENT-A", numero_serie="ZZ-TEST-SN-A001", type="Ordinateur portable", entite_id=ctx["entite_a"].id)
    a_b = Asset(identifiant_interne="ZZ-TEST-ENT-B", numero_serie="ZZ-TEST-SN-B001", type="Ordinateur portable", entite_id=ctx["entite_b"].id)
    session_memoire.add_all([a_a, a_b])
    session_memoire.flush()

    m_a = EdrMachine(source_id=ctx["source"].id, id_edr="ZZ-TEST-MA", nom_hote="ZZ-TEST-ENT-A", numero_serie="ZZ-TEST-SN-A001", derniere_vue_le=NOW)
    m_b = EdrMachine(source_id=ctx["source"].id, id_edr="ZZ-TEST-MB", nom_hote="ZZ-TEST-ENT-B", numero_serie="ZZ-TEST-SN-B001", derniere_vue_le=NOW)
    m_hors = EdrMachine(source_id=ctx["source"].id, id_edr="ZZ-TEST-MH", nom_hote="ZZ-TEST-HORS", derniere_vue_le=NOW)
    session_memoire.add_all([m_a, m_b, m_hors])
    session_memoire.flush()
    for m in (m_a, m_b, m_hors):
        session_memoire.add(EdrMachineCve(machine_id=m.id, cve_id="CVE-2026-90001"))
    session_memoire.commit()

    scope_a = Scope(False, frozenset({ctx["entite_a"].id}))
    client = _client_pour(session_memoire, ctx["info"], scope=scope_a)

    r = client.get(f"/tickets/{ctx['ticket'].id}/correctif/propositions-edr")
    assert r.status_code == 200
    corps = r.json()
    # Seule la machine de l'entite A apparait : ni entite B ni hors inventaire (portee globale seule)
    assert corps["total_propositions"] == 1
    assert corps["machines_kikan_total"] == 1
    assert corps["machines_kikan_couvertes"] == 1
    assert [p["machine_edr_id"] for p in corps["propositions"]] == [m_a.id]

    # Tentative d'ajout de m_b (entite B) : refusee/sautee avec motif uniforme, 0 ajout
    r2 = client.post(
        f"/tickets/{ctx['ticket'].id}/correctif/propositions-edr/ajouter",
        json={"machine_edr_ids": [m_b.id]},
    )
    assert r2.status_code == 200
    res2 = r2.json()
    assert res2["ajoutes"] == 0
    assert res2["ignores"] == [{"machine_edr_id": m_b.id, "motif": "non_disponible"}]


# --- E3-04 : donnees anciennes au-dela de edr_seuil_alerte_heures ---

def test_e3_04_alerte_donnees_anciennes(session_memoire, monkeypatch):
    ctx = _creer_contexte_base(
        session_memoire,
        cves=["CVE-2026-90001"],
        seuil_alerte_heures=48,
        derniere_lecture_le=NOW - timedelta(hours=50),
    )
    monkeypatch.setattr(edr_propositions, "_maintenant", lambda: NOW)
    client = _client_pour(session_memoire, ctx["info"])
    r = client.get(f"/tickets/{ctx['ticket'].id}/correctif/propositions-edr")
    assert r.status_code == 200
    assert r.json()["donnees_anciennes"] is True


# --- E3-05 : audit fail-closed 503 et trace minimale (reference + nombres uniquement) ---

def test_e3_05_audit_fail_closed_503_et_trace_minimale(session_memoire, monkeypatch):
    ctx = _creer_contexte_base(session_memoire, cves=["CVE-2026-90001"])
    monkeypatch.setattr(edr_propositions, "_maintenant", lambda: NOW)

    m = EdrMachine(source_id=ctx["source"].id, id_edr="ZZ-TEST-SENSIBLE-01", nom_hote="ZZ-TEST-PC-SECRET", derniere_vue_le=NOW)
    session_memoire.add(m)
    session_memoire.flush()
    session_memoire.add(EdrMachineCve(machine_id=m.id, cve_id="CVE-2026-90001"))
    session_memoire.commit()

    client = _client_pour(session_memoire, ctx["info"])

    # 1. Lecture normale : trace scellee presente, uniquement reference + nombres (jamais de nom ni CVE)
    r_ok = client.get(f"/tickets/{ctx['ticket'].id}/correctif/propositions-edr")
    assert r_ok.status_code == 200
    traces = session_memoire.exec(select(AuditLog).where(AuditLog.action == "edr_propositions_lecture")).all()
    assert len(traces) == 1
    assert traces[0].target == "ZZ-TEST-TKT-001"
    assert "ZZ-TEST-PC-SECRET" not in (traces[0].detail or "")
    assert "ZZ-TEST-SENSIBLE-01" not in (traces[0].detail or "")
    assert "CVE-2026-90001" not in (traces[0].detail or "")
    assert "cve=1" in (traces[0].detail or "")

    # 2. Journal occupe : 503 sans aucune donnee renvoyee
    def _refuser(*args, **kwargs):
        raise audit_mod.JournalOccupe()

    monkeypatch.setattr(edr_propositions, "audit_scelle", _refuser)
    monkeypatch.setattr(edr_propositions, "sceller", _refuser)
    r_503 = client.get(f"/tickets/{ctx['ticket'].id}/correctif/propositions-edr")
    assert r_503.status_code == 503
    assert "propositions" not in r_503.json()

    r_post_503 = client.post(
        f"/tickets/{ctx['ticket'].id}/correctif/propositions-edr/ajouter",
        json={"machine_edr_ids": [m.id]},
    )
    assert r_post_503.status_code == 503
    assert session_memoire.exec(select(TicketCorrectifAppareil)).all() == []


# --- E3-06 : disparition d'une CVE ne modifie jamais un appareil deja sur le ticket ---

def test_e3_06_disparition_cve_ne_change_pas_appareil_ticket(session_memoire, monkeypatch):
    ctx = _creer_contexte_base(session_memoire, cves=["CVE-2026-90001"])
    monkeypatch.setattr(edr_propositions, "_maintenant", lambda: NOW)

    a = Asset(identifiant_interne="ZZ-TEST-PC-FIX", numero_serie="ZZ-TEST-SN-FIX1", type="Ordinateur portable", entite_id=ctx["entite_a"].id)
    session_memoire.add(a)
    session_memoire.flush()

    m = EdrMachine(source_id=ctx["source"].id, id_edr="ZZ-TEST-FIX", nom_hote="ZZ-TEST-PC-FIX", numero_serie="ZZ-TEST-SN-FIX1", derniere_vue_le=NOW)
    session_memoire.add(m)
    session_memoire.flush()
    cve_row = EdrMachineCve(machine_id=m.id, cve_id="CVE-2026-90001")
    session_memoire.add(cve_row)
    session_memoire.commit()

    client = _client_pour(session_memoire, ctx["info"])
    assert client.post(f"/tickets/{ctx['ticket'].id}/correctif/propositions-edr/ajouter", json={"machine_edr_ids": [m.id]}).status_code == 200

    # La CVE disparait du cliche EDR suivant
    session_memoire.delete(cve_row)
    session_memoire.commit()

    r = client.get(f"/tickets/{ctx['ticket'].id}/correctif/propositions-edr")
    assert r.status_code == 200
    assert r.json()["total_propositions"] == 0
    assert r.json()["nb_sans_correspondance"] == 1

    # L'appareil sur le ticket reste en etat a_faire
    ligne = session_memoire.exec(select(TicketCorrectifAppareil).where(TicketCorrectifAppareil.asset_id == a.id)).one()
    assert ligne.etat == "a_faire"


# --- E3-07 : 120 machines proposees, tri (CVE puis produit puis nom), pagination 50/page ---

def test_e3_07_tri_et_pagination_120_machines(session_memoire, monkeypatch):
    ctx = _creer_contexte_base(session_memoire, cves=["CVE-2026-90001"], produits=["Navigateur Demo"])
    monkeypatch.setattr(edr_propositions, "_maintenant", lambda: NOW)

    # 60 machines en produit, 60 en CVE, noms melanges
    for i in range(60):
        mp = EdrMachine(source_id=ctx["source"].id, id_edr=f"ZZ-TEST-P-{i:03d}", nom_hote=f"ZZ-TEST-PROD-{59 - i:03d}", derniere_vue_le=NOW)
        mc = EdrMachine(source_id=ctx["source"].id, id_edr=f"ZZ-TEST-C-{i:03d}", nom_hote=f"ZZ-TEST-CVE-{59 - i:03d}", derniere_vue_le=NOW)
        session_memoire.add_all([mp, mc])
        session_memoire.flush()
        session_memoire.add(EdrMachineLogiciel(machine_id=mp.id, produit="Navigateur Demo", version="1.0"))
        session_memoire.add(EdrMachineCve(machine_id=mc.id, cve_id="CVE-2026-90001"))
    session_memoire.commit()

    client = _client_pour(session_memoire, ctx["info"])
    r1 = client.get(f"/tickets/{ctx['ticket'].id}/correctif/propositions-edr?page=1")
    r2 = client.get(f"/tickets/{ctx['ticket'].id}/correctif/propositions-edr?page=2")
    r3 = client.get(f"/tickets/{ctx['ticket'].id}/correctif/propositions-edr?page=3")
    assert r1.status_code == r2.status_code == r3.status_code == 200

    p1, p2, p3 = r1.json(), r2.json(), r3.json()
    assert p1["total_propositions"] == 120
    assert p1["par_page"] == 50
    assert p1["total_pages"] == 3
    assert len(p1["propositions"]) == 50
    assert len(p2["propositions"]) == 50
    assert len(p3["propositions"]) == 20

    # Page 1 : uniquement concerne_cve, trie par nom croissant
    assert all(x["niveau"] == NIVEAU_CVE for x in p1["propositions"])
    noms_p1 = [x["nom"] for x in p1["propositions"]]
    assert noms_p1 == sorted(noms_p1)

    # Page 2 : 10 derniers CVE puis 40 premiers produit
    assert [x["niveau"] for x in p2["propositions"][:10]] == [NIVEAU_CVE] * 10
    assert [x["niveau"] for x in p2["propositions"][10:]] == [NIVEAU_PRODUIT] * 40


# --- Droits 404 neutre ---

def test_droits_404_neutre_roles_non_autorises(session_memoire):
    ctx = _creer_contexte_base(session_memoire, cves=["CVE-2026-90001"])
    for role_cle in ("rh", "lecture", "demandeur"):
        client = _client_pour(session_memoire, ctx[role_cle])
        r_get = client.get(f"/tickets/{ctx['ticket'].id}/correctif/propositions-edr")
        r_post = client.post(
            f"/tickets/{ctx['ticket'].id}/correctif/propositions-edr/ajouter",
            json={"machine_edr_ids": [1]},
        )
        assert r_get.status_code == 404
        assert r_post.status_code == 404

    # Ticket inexistant pour informatique -> 404 identique
    client_info = _client_pour(session_memoire, ctx["info"])
    assert client_info.get("/tickets/999999/correctif/propositions-edr").status_code == 404


# --- Effet reel de edr_actif et edr_seuil_obsolescence_jours ---

def test_effet_reel_edr_actif_et_seuil_obsolescence(session_memoire, monkeypatch):
    ctx = _creer_contexte_base(session_memoire, cves=["CVE-2026-90001"], actif=False, seuil_obsolescence_jours=7)
    monkeypatch.setattr(edr_propositions, "_maintenant", lambda: NOW)

    a_frais = Asset(identifiant_interne="ZZ-TEST-FRAIS", numero_serie="ZZ-TEST-SN-FR01", type="Ordinateur portable", entite_id=ctx["entite_a"].id)
    a_vieux = Asset(identifiant_interne="ZZ-TEST-VIEUX", numero_serie="ZZ-TEST-SN-VI01", type="Ordinateur portable", entite_id=ctx["entite_a"].id)
    session_memoire.add_all([a_frais, a_vieux])
    session_memoire.flush()

    m_frais = EdrMachine(
        source_id=ctx["source"].id,
        id_edr="ZZ-TEST-F",
        nom_hote="ZZ-TEST-FRAIS",
        numero_serie="ZZ-TEST-SN-FR01",
        derniere_vue_le=NOW - timedelta(days=2),
    )
    m_vieux = EdrMachine(
        source_id=ctx["source"].id,
        id_edr="ZZ-TEST-V",
        nom_hote="ZZ-TEST-VIEUX",
        numero_serie="ZZ-TEST-SN-VI01",
        derniere_vue_le=NOW - timedelta(days=10),
    )
    session_memoire.add_all([m_frais, m_vieux])
    session_memoire.flush()
    session_memoire.add_all([
        EdrMachineCve(machine_id=m_frais.id, cve_id="CVE-2026-90001"),
        EdrMachineCve(machine_id=m_vieux.id, cve_id="CVE-2026-90001"),
    ])
    session_memoire.commit()

    client = _client_pour(session_memoire, ctx["info"])

    # 1. Source desactivee : aucune proposition, ajout refuse 409
    r_off = client.get(f"/tickets/{ctx['ticket'].id}/correctif/propositions-edr")
    assert r_off.status_code == 200
    assert r_off.json()["source_active"] is False
    assert r_off.json()["total_propositions"] == 0
    assert r_off.json()["propositions"] == []
    assert client.post(
        f"/tickets/{ctx['ticket'].id}/correctif/propositions-edr/ajouter",
        json={"machine_edr_ids": [m_frais.id]},
    ).status_code == 409

    # 2. Source activee : m_vieux (> 7 jours) est hors couverture, seule m_frais est proposee
    edr_socle.enregistrer_reglages(session_memoire, {"actif": True})
    session_memoire.commit()
    r_on = client.get(f"/tickets/{ctx['ticket'].id}/correctif/propositions-edr")
    assert r_on.status_code == 200
    corps = r_on.json()
    assert corps["source_active"] is True
    assert corps["total_propositions"] == 1
    assert corps["machines_kikan_couvertes"] == 1
    assert corps["nb_hors_couverture"] == 1
    assert [p["machine_edr_id"] for p in corps["propositions"]] == [m_frais.id]


# --- Troncature explicite (comptes_exacts=False) + reevaluation directe a l'ajout ---

def test_troncature_comptes_non_exacts_et_reevaluation_directe(session_memoire, monkeypatch):
    ctx = _creer_contexte_base(session_memoire, produits=["Navigateur Demo"], avis_tronque=True)
    monkeypatch.setattr(edr_propositions, "_maintenant", lambda: NOW)

    m1 = EdrMachine(source_id=ctx["source"].id, id_edr="ZZ-TEST-TR-1", nom_hote="ZZ-TEST-PC-TR1", derniere_vue_le=NOW)
    m2 = EdrMachine(source_id=ctx["source"].id, id_edr="ZZ-TEST-TR-2", nom_hote="ZZ-TEST-PC-TR2", derniere_vue_le=NOW)
    session_memoire.add_all([m1, m2])
    session_memoire.flush()
    session_memoire.add(EdrMachineLogiciel(machine_id=m1.id, produit="Navigateur Demo", version="1.0"))
    session_memoire.add(EdrMachineLogiciel(machine_id=m2.id, produit="Autre Outil", version="1.0"))
    session_memoire.commit()

    client = _client_pour(session_memoire, ctx["info"])
    r = client.get(f"/tickets/{ctx['ticket'].id}/correctif/propositions-edr")
    assert r.status_code == 200
    corps = r.json()
    assert corps["tronque"] is True
    assert corps["comptes_exacts"] is False
    assert corps["motif_troncature"] == "avis_certfr_tronque"
    assert "mention_troncature" not in corps

    # Reevaluation directe : m1 est ajoutee, m2 n'est pas proposee -> sautee avec motif uniforme
    r_add = client.post(
        f"/tickets/{ctx['ticket'].id}/correctif/propositions-edr/ajouter",
        json={"machine_edr_ids": [m1.id, m2.id]},
    )
    assert r_add.status_code == 200
    res = r_add.json()
    assert res["ajoutes"] == 1
    assert res["ignores"] == [{"machine_edr_id": m2.id, "motif": "non_disponible"}]

    # Deuxieme ajout de m1 : deja sur le ticket -> sautee explicitement
    r_dup = client.post(
        f"/tickets/{ctx['ticket'].id}/correctif/propositions-edr/ajouter",
        json={"machine_edr_ids": [m1.id]},
    )
    assert r_dup.status_code == 200
    res_dup = r_dup.json()
    assert res_dup["ajoutes"] == 0
    assert res_dup["deja_presents"] == 1
    assert res_dup["ignores"] == [{"machine_edr_id": m1.id, "motif": "deja_sur_ticket"}]


def test_moyen_4_acces_ticket_exiger_ticket_portee_sur_machines(session_memoire, monkeypatch):
    """Point 4 : reutilisation de _exiger_ticket (la portee s'applique aux machines, pas au ticket)."""
    ctx = _creer_contexte_base(session_memoire, cves=["CVE-2026-90001"])
    monkeypatch.setattr(edr_propositions, "_maintenant", lambda: NOW)
    ctx["ticket"].entite_id = ctx["entite_b"].id
    session_memoire.add(ctx["ticket"])

    a_a = Asset(identifiant_interne="ZZ-TEST-P4-A", numero_serie="ZZ-TEST-SN-P4A1", entite_id=ctx["entite_a"].id)
    a_b = Asset(identifiant_interne="ZZ-TEST-P4-B", numero_serie="ZZ-TEST-SN-P4B1", entite_id=ctx["entite_b"].id)
    session_memoire.add_all([a_a, a_b])
    session_memoire.flush()

    m_a = EdrMachine(source_id=ctx["source"].id, id_edr="ZZ-TEST-P4-MA", nom_hote="ZZ-TEST-P4-A", numero_serie="ZZ-TEST-SN-P4A1", derniere_vue_le=NOW)
    m_b = EdrMachine(source_id=ctx["source"].id, id_edr="ZZ-TEST-P4-MB", nom_hote="ZZ-TEST-P4-B", numero_serie="ZZ-TEST-SN-P4B1", derniere_vue_le=NOW)
    session_memoire.add_all([m_a, m_b])
    session_memoire.flush()
    session_memoire.add_all([
        EdrMachineCve(machine_id=m_a.id, cve_id="CVE-2026-90001"),
        EdrMachineCve(machine_id=m_b.id, cve_id="CVE-2026-90001"),
    ])
    session_memoire.commit()

    scope_a = Scope(False, frozenset({ctx["entite_a"].id}))
    client = _client_pour(session_memoire, ctx["info"], scope=scope_a)
    r_get = client.get(f"/tickets/{ctx['ticket'].id}/correctif/propositions-edr")
    assert r_get.status_code == 200
    assert [p["machine_edr_id"] for p in r_get.json()["propositions"]] == [m_a.id]

    r_post = client.post(
        f"/tickets/{ctx['ticket'].id}/correctif/propositions-edr/ajouter",
        json={"machine_edr_ids": [m_a.id, m_b.id]},
    )
    assert r_post.status_code == 200
    assert r_post.json()["ajoutes"] == 1
    assert r_post.json()["ignores"] == [{"machine_edr_id": m_b.id, "motif": "non_disponible"}]

    # Ticket anonymise -> 404 neutre
    ctx["ticket"].anonymise_le = NOW
    session_memoire.add(ctx["ticket"])
    session_memoire.commit()
    assert client.get(f"/tickets/{ctx['ticket'].id}/correctif/propositions-edr").status_code == 404


def test_majeur_1_fuite_entite_serie_b_nom_hote_a_et_ambiguite_ab(session_memoire, monkeypatch):
    """Point 1 : rapprochement sur inventaire complet puis filtrage par portee."""
    ctx = _creer_contexte_base(session_memoire, cves=["CVE-2026-90001"])
    monkeypatch.setattr(edr_propositions, "_maintenant", lambda: NOW)

    # Cas 1 : serie d'entite B + nom d'hote proche d'entite A
    a_a = Asset(identifiant_interne="ZZ-TEST-HOST-A", numero_serie="ZZ-TEST-SN-A101", type="Ordinateur portable", entite_id=ctx["entite_a"].id)
    a_b = Asset(identifiant_interne="ZZ-TEST-HOST-B", numero_serie="ZZ-TEST-SN-B202", type="Ordinateur portable", entite_id=ctx["entite_b"].id)
    # Cas 2 : ambiguite entre entite A et entite B sur meme nom court (domaines differents)
    a_amb_a = Asset(identifiant_interne="ZZ-TEST-DUP-AB.ent-a.exemple.test", type="Ordinateur portable", entite_id=ctx["entite_a"].id)
    a_amb_b = Asset(identifiant_interne="ZZ-TEST-DUP-AB.ent-b.exemple.test", type="Ordinateur portable", entite_id=ctx["entite_b"].id)
    session_memoire.add_all([a_a, a_b, a_amb_a, a_amb_b])
    session_memoire.flush()

    m_piege = EdrMachine(
        source_id=ctx["source"].id,
        id_edr="ZZ-TEST-PIEGE",
        nom_hote="ZZ-TEST-HOST-A",
        numero_serie="ZZ-TEST-SN-B202",
        derniere_vue_le=NOW,
    )
    m_amb = EdrMachine(
        source_id=ctx["source"].id,
        id_edr="ZZ-TEST-AMB-AB",
        nom_hote="ZZ-TEST-DUP-AB",
        derniere_vue_le=NOW,
    )
    session_memoire.add_all([m_piege, m_amb])
    session_memoire.flush()
    session_memoire.add_all([
        EdrMachineCve(machine_id=m_piege.id, cve_id="CVE-2026-90001"),
        EdrMachineCve(machine_id=m_amb.id, cve_id="CVE-2026-90001"),
    ])
    session_memoire.commit()

    # Compte limite a l'entite A : aucune des deux machines ne doit fuiter
    scope_a = Scope(False, frozenset({ctx["entite_a"].id}))
    client_a = _client_pour(session_memoire, ctx["info"], scope=scope_a)
    r_a = client_a.get(f"/tickets/{ctx['ticket'].id}/correctif/propositions-edr")
    assert r_a.status_code == 200
    corps_a = r_a.json()
    assert corps_a["total_propositions"] == 0
    assert corps_a["machines_kikan_couvertes"] == 0
    assert corps_a["propositions"] == []

    r_add_a = client_a.post(
        f"/tickets/{ctx['ticket'].id}/correctif/propositions-edr/ajouter",
        json={"machine_edr_ids": [m_piege.id, m_amb.id]},
    )
    assert r_add_a.status_code == 200
    assert r_add_a.json()["ajoutes"] == 0
    assert r_add_a.json()["ignores"] == [
        {"machine_edr_id": m_piege.id, "motif": "non_disponible"},
        {"machine_edr_id": m_amb.id, "motif": "non_disponible"},
    ]

    # Portee globale : m_piege est rapprochee a a_b, m_amb reste ambigue
    client_g = _client_pour(session_memoire, ctx["info"])
    r_g = client_g.get(f"/tickets/{ctx['ticket'].id}/correctif/propositions-edr")
    assert r_g.status_code == 200
    par_id = {p["machine_edr_id"]: p for p in r_g.json()["propositions"]}
    assert par_id[m_piege.id]["statut_kikan"] == "rapprochee"
    assert par_id[m_piege.id]["objet_id"] == a_b.id
    assert par_id[m_amb.id]["statut_kikan"] == "ambiguite"
    assert par_id[m_amb.id]["objet_id"] is None


def test_majeur_2_ajout_voit_ambiguite_toutes_machines_actives(session_memoire, monkeypatch):
    """Point 2 : 2 machines EDR visant le meme appareil -> cocher une seule ne l'ajoute pas."""
    ctx = _creer_contexte_base(session_memoire, cves=["CVE-2026-90001"])
    monkeypatch.setattr(edr_propositions, "_maintenant", lambda: NOW)

    a1 = Asset(identifiant_interne="ZZ-TEST-PC-CIBLE", numero_serie="ZZ-TEST-SN-CIBLE1", entite_id=ctx["entite_a"].id)
    session_memoire.add(a1)
    session_memoire.flush()

    m1 = EdrMachine(source_id=ctx["source"].id, id_edr="ZZ-TEST-DUP-1", nom_hote="ZZ-TEST-PC-CIBLE", numero_serie="ZZ-TEST-SN-CIBLE1", derniere_vue_le=NOW)
    m2 = EdrMachine(source_id=ctx["source"].id, id_edr="ZZ-TEST-DUP-2", nom_hote="ZZ-TEST-PC-CIBLE", numero_serie="ZZ-TEST-SN-CIBLE1", derniere_vue_le=NOW)
    session_memoire.add_all([m1, m2])
    session_memoire.flush()
    session_memoire.add_all([
        EdrMachineCve(machine_id=m1.id, cve_id="CVE-2026-90001"),
        EdrMachineCve(machine_id=m2.id, cve_id="CVE-2026-90001"),
    ])
    session_memoire.commit()

    # Compte global : la liste montre ambiguite, cocher m1 seule ne l'ajoute pas
    client_g = _client_pour(session_memoire, ctx["info"])
    r_g = client_g.post(
        f"/tickets/{ctx['ticket'].id}/correctif/propositions-edr/ajouter",
        json={"machine_edr_ids": [m1.id]},
    )
    assert r_g.status_code == 200
    assert r_g.json()["ajoutes"] == 0
    assert r_g.json()["ignores"] == [{"machine_edr_id": m1.id, "motif": "ambiguite"}]

    # Compte limite a l'entite A : cachee par la liste, impossible a ajouter (motif uniforme)
    scope_a = Scope(False, frozenset({ctx["entite_a"].id}))
    client_a = _client_pour(session_memoire, ctx["info"], scope=scope_a)
    assert client_a.get(f"/tickets/{ctx['ticket'].id}/correctif/propositions-edr").json()["total_propositions"] == 0
    r_a = client_a.post(
        f"/tickets/{ctx['ticket'].id}/correctif/propositions-edr/ajouter",
        json={"machine_edr_ids": [m1.id]},
    )
    assert r_a.status_code == 200
    assert r_a.json()["ajoutes"] == 0
    assert r_a.json()["ignores"] == [{"machine_edr_id": m1.id, "motif": "non_disponible"}]
    assert session_memoire.exec(select(TicketCorrectifAppareil)).all() == []


def test_moyen_3_motif_uniforme_non_disponible(session_memoire, monkeypatch):
    """Point 3 : inconnu, perimee, hors portee et non proposee renvoient le meme motif uniforme."""
    ctx = _creer_contexte_base(session_memoire, cves=["CVE-2026-90001"], seuil_obsolescence_jours=7)
    monkeypatch.setattr(edr_propositions, "_maintenant", lambda: NOW)

    a_a = Asset(identifiant_interne="ZZ-TEST-M3-A", numero_serie="ZZ-TEST-SN-M3A1", entite_id=ctx["entite_a"].id)
    a_b = Asset(identifiant_interne="ZZ-TEST-M3-B", numero_serie="ZZ-TEST-SN-M3B1", entite_id=ctx["entite_b"].id)
    session_memoire.add_all([a_a, a_b])
    session_memoire.flush()

    m_perimee = EdrMachine(source_id=ctx["source"].id, id_edr="ZZ-TEST-M3-OLD", nom_hote="ZZ-TEST-M3-A", numero_serie="ZZ-TEST-SN-M3A1", derniere_vue_le=NOW - timedelta(days=10))
    m_hors = EdrMachine(source_id=ctx["source"].id, id_edr="ZZ-TEST-M3-HB", nom_hote="ZZ-TEST-M3-B", numero_serie="ZZ-TEST-SN-M3B1", derniere_vue_le=NOW)
    m_non_prop = EdrMachine(source_id=ctx["source"].id, id_edr="ZZ-TEST-M3-NP", nom_hote="ZZ-TEST-M3-A", numero_serie="ZZ-TEST-SN-M3A1", derniere_vue_le=NOW)
    session_memoire.add_all([m_perimee, m_hors, m_non_prop])
    session_memoire.flush()
    session_memoire.add_all([
        EdrMachineCve(machine_id=m_perimee.id, cve_id="CVE-2026-90001"),
        EdrMachineCve(machine_id=m_hors.id, cve_id="CVE-2026-90001"),
    ])
    session_memoire.commit()

    scope_a = Scope(False, frozenset({ctx["entite_a"].id}))
    client = _client_pour(session_memoire, ctx["info"], scope=scope_a)
    r = client.post(
        f"/tickets/{ctx['ticket'].id}/correctif/propositions-edr/ajouter",
        json={"machine_edr_ids": [999999, m_perimee.id, m_hors.id, m_non_prop.id]},
    )
    assert r.status_code == 200
    motifs = {item["machine_edr_id"]: item["motif"] for item in r.json()["ignores"]}
    assert motifs == {
        999999: "non_disponible",
        m_perimee.id: "non_disponible",
        m_hors.id: "non_disponible",
        m_non_prop.id: "non_disponible",
    }


def test_moyen_6_source_ancienne_non_masquee_par_source_recente(session_memoire, monkeypatch):
    """Point 6 : toute source ancienne est signalee par son nom, meme si une autre source est recente."""
    ctx = _creer_contexte_base(
        session_memoire,
        cves=["CVE-2026-90001"],
        seuil_alerte_heures=48,
        derniere_lecture_le=NOW - timedelta(hours=1),
    )
    monkeypatch.setattr(edr_propositions, "_maintenant", lambda: NOW)

    src_vieille = EdrSource(
        nom="ZZ-TEST-SRC-VIEILLE",
        mode="csv",
        derniere_lecture_le=NOW - timedelta(hours=72),
        dernier_statut="ok",
    )
    src_jamais = EdrSource(
        nom="ZZ-TEST-SRC-JAMAIS",
        mode="csv",
        derniere_lecture_le=None,
        dernier_statut=None,
    )
    session_memoire.add_all([src_vieille, src_jamais])
    session_memoire.commit()

    client = _client_pour(session_memoire, ctx["info"])
    r = client.get(f"/tickets/{ctx['ticket'].id}/correctif/propositions-edr")
    assert r.status_code == 200
    corps = r.json()
    assert corps["donnees_anciennes"] is True
    assert corps["sources_anciennes"] == ["ZZ-TEST-SRC-JAMAIS", "ZZ-TEST-SRC-VIEILLE"]


def test_moyen_7_ajout_borne_atteinte_motif_non_evaluee(session_memoire, monkeypatch):
    """Point 7 : si une borne moteur est atteinte pendant l'ajout, motif = non_evaluee."""
    ctx = _creer_contexte_base(session_memoire, produits=["Navigateur Demo"])
    monkeypatch.setattr(edr_propositions, "_maintenant", lambda: NOW)
    monkeypatch.setattr(edr_moteur, "MAX_LOGICIELS_DISTINCTS", 1)

    m1 = EdrMachine(source_id=ctx["source"].id, id_edr="ZZ-TEST-B-1", nom_hote="ZZ-TEST-PC-B1", derniere_vue_le=NOW)
    m2 = EdrMachine(source_id=ctx["source"].id, id_edr="ZZ-TEST-B-2", nom_hote="ZZ-TEST-PC-B2", derniere_vue_le=NOW)
    session_memoire.add_all([m1, m2])
    session_memoire.flush()
    session_memoire.add_all([
        EdrMachineLogiciel(machine_id=m1.id, produit="Outil Sans Rapport", version="1.0"),
        EdrMachineLogiciel(machine_id=m2.id, produit="Navigateur Demo", version="12.0"),
    ])
    session_memoire.commit()

    client = _client_pour(session_memoire, ctx["info"])
    r = client.post(
        f"/tickets/{ctx['ticket'].id}/correctif/propositions-edr/ajouter",
        json={"machine_edr_ids": [m1.id, m2.id]},
    )
    assert r.status_code == 200
    res = r.json()
    assert res["ajoutes"] == 0
    assert res["ignores"] == [
        {"machine_edr_id": m1.id, "motif": "non_disponible"},
        {"machine_edr_id": m2.id, "motif": "non_evaluee"},
    ]


def test_mineur_8_determinisme_evaluer_logiciel_avis_apres_redemarrage():
    """Point 8 : resultat tronque identique entre deux demarrages (PYTHONHASHSEED differents)."""
    script = (
        "import json; "
        "from app import edr_moteur as m; "
        "avis = m.preparer_avis((), ['alpha beta', 'gamma delta', 'epsilon zeta', 'eta theta', 'iota kappa']); "
        "mach = [m.MachineEdrDonnee(id_edr='M1', nom_hote='PC1', logiciels=("
        "m.LogicielEdrDonnee('alpha gamma epsilon eta iota kappa', '1.0'),))]; "
        "ev = m.evaluer_machines_avis(mach, avis, max_comparaisons=2); "
        "print(json.dumps({'niveau': ev.resultats[0].niveau, 'logs': ev.resultats[0].logiciels_trouves, "
        "'cmp': ev.comparaisons_produits, 'motifs': ev.motifs_troncature}))"
    )
    sorties = []
    for graine in ("1", "42", "99999"):
        env = dict(os.environ)
        env["PYTHONHASHSEED"] = graine
        racine = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
        existant = env.get("PYTHONPATH", "")
        env["PYTHONPATH"] = os.pathsep.join(p for p in (racine, existant) if p)
        proc = subprocess.run([sys.executable, "-c", script], env=env, capture_output=True, text=True, check=True)
        sorties.append(proc.stdout.strip())
    assert len(set(sorties)) == 1, f"Resultats non deterministes selon PYTHONHASHSEED: {sorties}"


def test_t2_majeur_1_relecture_entite_sous_verrou_et_message_neutre_edr(session_memoire, monkeypatch):
    """Majeur 1 : si l'entite change entre le controle initial et le verrou FOR KEY SHARE, 0 ecriture."""
    from app import correctifs_appareils

    ctx = _creer_contexte_base(session_memoire, cves=["CVE-2026-90001"])
    monkeypatch.setattr(edr_propositions, "_maintenant", lambda: NOW)

    a = Asset(
        identifiant_interne="ZZ-TEST-MOVE-01",
        numero_serie="ZZ-TEST-SN-MV01",
        statut=AssetStatus.affecte,
        entite_id=ctx["entite_a"].id,
    )
    session_memoire.add(a)
    session_memoire.flush()
    m = EdrMachine(
        source_id=ctx["source"].id,
        id_edr="ZZ-TEST-EDR-MV01",
        nom_hote="ZZ-TEST-MOVE-01",
        numero_serie="ZZ-TEST-SN-MV01",
        derniere_vue_le=NOW,
    )
    session_memoire.add(m)
    session_memoire.flush()
    session_memoire.add(EdrMachineCve(machine_id=m.id, cve_id="CVE-2026-90001"))
    session_memoire.commit()

    scope_a = Scope(False, frozenset({ctx["entite_a"].id}))
    orig_par_ids = correctifs_appareils._actifs_par_ids

    def _par_ids_puis_deplace(session, ids, scope):
        res = orig_par_ids(session, ids, scope)
        # Simule un changement d'entite commite entre le controle initial et le verrou FOR KEY SHARE.
        actif = session.get(Asset, a.id)
        actif.entite_id = ctx["entite_b"].id
        session.add(actif)
        session.flush()
        return res

    monkeypatch.setattr(correctifs_appareils, "_actifs_par_ids", _par_ids_puis_deplace)

    # 1. Appel direct correctifs_appareils.ajouter -> 422 Materiel inconnu, 0 ligne ecrite
    with pytest.raises(HTTPException) as exc:
        correctifs_appareils.ajouter(
            session_memoire, ctx["info"], ctx["ticket"].id, scope=scope_a, asset_ids=[a.id]
        )
    assert exc.value.status_code == 422
    assert "Mat\u00e9riel inconnu" in str(exc.value.detail)
    session_memoire.rollback()
    assert session_memoire.exec(select(TicketCorrectifAppareil)).all() == []

    # 2. Appel via edr_propositions.ajouter_propositions -> 409 neutre (sans ID materiel), 0 ligne ecrite
    a_db = session_memoire.get(Asset, a.id)
    a_db.entite_id = ctx["entite_a"].id
    session_memoire.add(a_db)
    session_memoire.commit()

    client_a = _client_pour(session_memoire, ctx["info"], scope=scope_a)
    r = client_a.post(
        f"/tickets/{ctx['ticket'].id}/correctif/propositions-edr/ajouter",
        json={"machine_edr_ids": [m.id]},
    )
    assert r.status_code == 409, r.text
    assert "rechargez" in r.json()["detail"].lower()
    assert str(a.id) not in r.json()["detail"]
    assert session_memoire.exec(select(TicketCorrectifAppareil)).all() == []


@pytest.mark.parametrize("champ", ["cves", "produits"])
@pytest.mark.parametrize("mauvais", [42, True, "CVE-2026-90001", {"x": 1}])
def test_extraire_avis_copie_champ_non_liste_vide_et_incomplet(champ, mauvais):
    autre = "produits" if champ == "cves" else "cves"
    valeur_autre = "Navigateur Demo" if autre == "produits" else "CVE-2026-90001"
    cves, prods, tronque = edr_moteur.extraire_avis_copie({champ: mauvais, autre: [valeur_autre]})
    assert tronque is True
    if champ == "cves":
        assert cves == ()
        assert prods == ("Navigateur Demo",)
    else:
        assert prods == ()
        assert cves == ("CVE-2026-90001",)


def test_extraire_avis_copie_elements_non_textuels_ignores_et_incomplet():
    cves, prods, tronque = edr_moteur.extraire_avis_copie(
        {"cves": ["CVE-2026-90001", 42, None, {"x": 1}], "produits": ["Navigateur Demo", False, 7]}
    )
    assert cves == ("CVE-2026-90001",)
    assert prods == ("Navigateur Demo",)
    assert tronque is True


def test_extraire_avis_copie_cas_normaux_inchanges():
    assert edr_moteur.extraire_avis_copie(
        {"cves": ["CVE-2026-90001"], "produits": ["Navigateur Demo"]}
    ) == (("CVE-2026-90001",), ("Navigateur Demo",), False)
    assert edr_moteur.extraire_avis_copie({"produits": ["Navigateur Demo"]}) == ((), ("Navigateur Demo",), False)
    assert edr_moteur.extraire_avis_copie({}) == ((), (), False)


@pytest.mark.parametrize("texte", ["{casse", '{"cves": [}', "[]", '"texte"', "42", "true", "null"])
def test_extraire_avis_json_illisible_ou_non_objet_marque_incomplet(texte):
    assert edr_propositions._extraire_avis(SimpleNamespace(avis_copie=texte)) == ((), (), True)
    assert edr_propositions._extraire_avis(SimpleNamespace(avis_copie=None)) == ((), (), False)
    assert edr_propositions._extraire_avis(SimpleNamespace(avis_copie="")) == ((), (), False)


def _maj_avis_copie(session, ticket_id, valeur):
    cor = session.exec(select(TicketCorrectif).where(TicketCorrectif.ticket_id == ticket_id)).one()
    cor.avis_copie = valeur
    session.add(cor)
    session.commit()


def _ajouter_machine_copie(session, ctx, suffix, *, cve=False, logiciel=False):
    a = Asset(
        identifiant_interne=f"ZZ-TEST-COPIE-{suffix}",
        numero_serie=f"ZZ-TEST-SN-COPIE-{suffix}",
        type="Ordinateur portable",
        statut=AssetStatus.affecte,
        entite_id=ctx["entite_a"].id,
    )
    session.add(a)
    session.flush()
    m = EdrMachine(
        source_id=ctx["source"].id,
        id_edr=f"ZZ-TEST-EDR-COPIE-{suffix}",
        nom_hote=f"ZZ-TEST-PC-COPIE-{suffix}",
        numero_serie=a.numero_serie,
        derniere_vue_le=NOW,
    )
    session.add(m)
    session.flush()
    if cve:
        session.add(EdrMachineCve(machine_id=m.id, cve_id="CVE-2026-90001"))
    if logiciel:
        session.add(EdrMachineLogiciel(machine_id=m.id, produit="Navigateur Demo", version="1.0"))
    session.commit()
    return a, m


@pytest.mark.parametrize("champ", ["cves", "produits"])
@pytest.mark.parametrize("mauvais", [42, True, "CVE-2026-90001", {"x": 1}])
def test_propositions_copie_champ_non_liste_200_incomplet(session_memoire, monkeypatch, champ, mauvais):
    ctx = _creer_contexte_base(session_memoire)
    monkeypatch.setattr(edr_propositions, "_maintenant", lambda: NOW)
    autre = "produits" if champ == "cves" else "cves"
    copie = {
        autre: ["Navigateur Demo"] if autre == "produits" else ["CVE-2026-90001"],
        champ: mauvais,
    }
    _maj_avis_copie(session_memoire, ctx["ticket"].id, json.dumps(copie))
    _ajouter_machine_copie(session_memoire, ctx, "1", cve=True, logiciel=True)
    client = _client_pour(session_memoire, ctx["info"])
    r = client.get(f"/tickets/{ctx['ticket'].id}/correctif/propositions-edr")
    assert r.status_code == 200, r.text
    corps = r.json()
    assert corps["tronque"] is True
    assert corps["comptes_exacts"] is False
    assert corps["motif_troncature"] == "avis_certfr_tronque"
    assert corps["total_propositions"] == 1
    assert [p["niveau"] for p in corps["propositions"]] == [
        NIVEAU_PRODUIT if champ == "cves" else NIVEAU_CVE
    ]


@pytest.mark.parametrize("avis_copie", ["{casse", '{"cves": [}', "[]", '"texte"', "42", "true", "null"])
def test_propositions_copie_illisible_200_incomplet_sans_proposition(session_memoire, monkeypatch, avis_copie):
    ctx = _creer_contexte_base(session_memoire)
    monkeypatch.setattr(edr_propositions, "_maintenant", lambda: NOW)
    _maj_avis_copie(session_memoire, ctx["ticket"].id, avis_copie)
    _ajouter_machine_copie(session_memoire, ctx, "2", cve=True, logiciel=True)
    client = _client_pour(session_memoire, ctx["info"])
    r = client.get(f"/tickets/{ctx['ticket'].id}/correctif/propositions-edr")
    assert r.status_code == 200, r.text
    corps = r.json()
    assert corps["tronque"] is True
    assert corps["comptes_exacts"] is False
    assert corps["motif_troncature"] == "avis_certfr_tronque"
    assert corps["total_propositions"] == 0
    assert corps["propositions"] == []


def test_propositions_liste_elements_non_textuels_ignores_et_incomplet(session_memoire, monkeypatch):
    ctx = _creer_contexte_base(session_memoire)
    monkeypatch.setattr(edr_propositions, "_maintenant", lambda: NOW)
    _maj_avis_copie(
        session_memoire,
        ctx["ticket"].id,
        json.dumps({
            "cves": ["CVE-2026-90001", 42, None, {"x": 1}],
            "produits": ["Navigateur Demo", False, 7],
        }),
    )
    _ajouter_machine_copie(session_memoire, ctx, "3", cve=True)
    _ajouter_machine_copie(session_memoire, ctx, "4", logiciel=True)
    client = _client_pour(session_memoire, ctx["info"])
    r = client.get(f"/tickets/{ctx['ticket'].id}/correctif/propositions-edr")
    assert r.status_code == 200, r.text
    corps = r.json()
    assert corps["tronque"] is True
    assert corps["comptes_exacts"] is False
    assert corps["motif_troncature"] == "avis_certfr_tronque"
    assert corps["total_propositions"] == 2
    assert {p["niveau"] for p in corps["propositions"]} == {NIVEAU_CVE, NIVEAU_PRODUIT}


def test_propositions_copie_sans_cves_ni_produits_reste_complete(session_memoire, monkeypatch):
    ctx = _creer_contexte_base(session_memoire)
    monkeypatch.setattr(edr_propositions, "_maintenant", lambda: NOW)
    _maj_avis_copie(session_memoire, ctx["ticket"].id, json.dumps({}))
    _ajouter_machine_copie(session_memoire, ctx, "5", cve=True, logiciel=True)
    client = _client_pour(session_memoire, ctx["info"])
    r = client.get(f"/tickets/{ctx['ticket'].id}/correctif/propositions-edr")
    assert r.status_code == 200, r.text
    corps = r.json()
    assert corps["avis_importe"] is True
    assert corps["tronque"] is False
    assert corps["comptes_exacts"] is True
    assert corps["motif_troncature"] is None
    assert corps["total_propositions"] == 0


@pytest.mark.parametrize(
    "avis_copie,cve,logiciel",
    [
        (json.dumps({"cves": 42, "produits": ["Navigateur Demo"]}), True, False),
        (json.dumps({"cves": ["CVE-2026-90001"], "produits": "Navigateur Demo"}), False, True),
        (json.dumps({"cves": 42, "produits": "Navigateur Demo"}), True, True),
        ("{casse", True, True),
        ("[]", True, True),
    ],
)
def test_ajouter_copie_illisible_ou_champ_non_liste_200_sans_appareil(
    session_memoire, monkeypatch, avis_copie, cve, logiciel
):
    ctx = _creer_contexte_base(session_memoire)
    monkeypatch.setattr(edr_propositions, "_maintenant", lambda: NOW)
    _maj_avis_copie(session_memoire, ctx["ticket"].id, avis_copie)
    _, m = _ajouter_machine_copie(session_memoire, ctx, "6", cve=cve, logiciel=logiciel)
    client = _client_pour(session_memoire, ctx["info"])
    r = client.post(
        f"/tickets/{ctx['ticket'].id}/correctif/propositions-edr/ajouter",
        json={"machine_edr_ids": [m.id]},
    )
    assert r.status_code == 200, r.text
    assert r.json()["ajoutes"] == 0
    assert session_memoire.exec(select(TicketCorrectifAppareil)).all() == []


def test_t2_mineur_2_erreur_base_scellement_ajout_donne_503_sans_masquer_409_422(session_memoire, monkeypatch):
    """Mineur 2 : toute erreur au scellement de l'ajout -> 503 + rollback ; 409/422 metier conserves."""
    from app import correctifs_appareils

    ctx = _creer_contexte_base(session_memoire, cves=["CVE-2026-90001"])
    monkeypatch.setattr(edr_propositions, "_maintenant", lambda: NOW)

    a = Asset(
        identifiant_interne="ZZ-TEST-SCEL-01",
        numero_serie="ZZ-TEST-SN-SC01",
        statut=AssetStatus.affecte,
        entite_id=ctx["entite_a"].id,
    )
    session_memoire.add(a)
    session_memoire.flush()
    m = EdrMachine(
        source_id=ctx["source"].id,
        id_edr="ZZ-TEST-EDR-SC01",
        nom_hote="ZZ-TEST-SCEL-01",
        numero_serie="ZZ-TEST-SN-SC01",
        derniere_vue_le=NOW,
    )
    session_memoire.add(m)
    session_memoire.flush()
    session_memoire.add(EdrMachineCve(machine_id=m.id, cve_id="CVE-2026-90001"))
    session_memoire.commit()

    client = _client_pour(session_memoire, ctx["info"])

    # Cas 1 : panne base pendant sceller() avec ajout d'appareil -> 503 et 0 ligne ecrite
    monkeypatch.setattr(edr_propositions, "sceller", lambda *_a, **_kw: (_ for _ in ()).throw(RuntimeError("panne")))
    r1 = client.post(
        f"/tickets/{ctx['ticket'].id}/correctif/propositions-edr/ajouter",
        json={"machine_edr_ids": [m.id]},
    )
    assert r1.status_code == 503, r1.text
    assert session_memoire.exec(select(TicketCorrectifAppareil)).all() == []

    # Cas 2 : panne base pendant audit_scelle() quand rien a ajouter -> 503
    monkeypatch.setattr(edr_propositions, "audit_scelle", lambda *_a, **_kw: (_ for _ in ()).throw(RuntimeError("panne")))
    r2 = client.post(
        f"/tickets/{ctx['ticket'].id}/correctif/propositions-edr/ajouter",
        json={"machine_edr_ids": [999999]},
    )
    assert r2.status_code == 503, r2.text

    # Cas 3 : erreur metier 422 de correctifs_appareils.ajouter reste 422 (pas transformee en 503)
    monkeypatch.setattr(
        correctifs_appareils,
        "ajouter",
        lambda *_a, **_kw: (_ for _ in ()).throw(HTTPException(422, "Trop d'appareils sur ce ticket (max 500)")),
    )
    r3 = client.post(
        f"/tickets/{ctx['ticket'].id}/correctif/propositions-edr/ajouter",
        json={"machine_edr_ids": [m.id]},
    )
    assert r3.status_code == 422, r3.text


def test_t2_mineur_3_deja_sur_ticket_meme_regle_liste_et_ajout(session_memoire, monkeypatch):
    """Mineur 3 : une VM deja presente sur le ticket via son nom_hote est reconnue en liste ET a l'ajout."""
    ctx = _creer_contexte_base(session_memoire, cves=["CVE-2026-90001"])
    monkeypatch.setattr(edr_propositions, "_maintenant", lambda: NOW)

    vsrc = VmSource(nom="ZZ-TEST-VMSRC", genre="fichier")
    session_memoire.add(vsrc)
    session_memoire.flush()
    uuid_vm = "11111111-2222-3333-4444-555555555501"
    vm = MachineVirtuelle(
        source_id=vsrc.id,
        id_externe="ZZ-TEST-VM-ID1",
        nom="ZZ-TEST-VM-01",
        uuid_materiel=uuid_vm,
    )
    m = EdrMachine(
        source_id=ctx["source"].id,
        id_edr="ZZ-TEST-EDR-VM01",
        nom_hote="zz-test-vm-01.domaine.exemple.test",
        uuid_materiel=uuid_vm,
        derniere_vue_le=NOW,
    )
    session_memoire.add_all([vm, m])
    session_memoire.flush()
    session_memoire.add_all([
        EdrMachineCve(machine_id=m.id, cve_id="CVE-2026-90001"),
        TicketCorrectifAppareil(ticket_id=ctx["ticket"].id, libelle="zz-test-vm-01.domaine.exemple.test"),
    ])
    session_memoire.commit()

    client = _client_pour(session_memoire, ctx["info"])
    r_get = client.get(f"/tickets/{ctx['ticket'].id}/correctif/propositions-edr")
    assert r_get.status_code == 200
    assert r_get.json()["propositions"][0]["deja_sur_ticket"] is True

    r_post = client.post(
        f"/tickets/{ctx['ticket'].id}/correctif/propositions-edr/ajouter",
        json={"machine_edr_ids": [m.id]},
    )
    assert r_post.status_code == 200
    res = r_post.json()
    assert res["ajoutes"] == 0
    assert res["deja_presents"] == 1
    assert res["ignores"] == [{"machine_edr_id": m.id, "motif": "deja_sur_ticket"}]
    lignes = session_memoire.exec(select(TicketCorrectifAppareil).where(TicketCorrectifAppareil.ticket_id == ctx["ticket"].id)).all()
    assert len(lignes) == 1


@pytest.mark.parametrize("statut_final", ["ferme", "annule"])
def test_t2_mineur_4_ticket_ferme_ou_annule_refuse_409_sans_ecriture(session_memoire, monkeypatch, statut_final):
    """Mineur 4 : un ticket ferme ou annule refuse l'ajout (409) sans rien ecrire."""
    ctx = _creer_contexte_base(session_memoire, cves=["CVE-2026-90001"])
    monkeypatch.setattr(edr_propositions, "_maintenant", lambda: NOW)

    m = EdrMachine(
        source_id=ctx["source"].id,
        id_edr="ZZ-TEST-EDR-CLOS",
        nom_hote="ZZ-TEST-PC-CLOS",
        derniere_vue_le=NOW,
    )
    session_memoire.add(m)
    session_memoire.flush()
    session_memoire.add(EdrMachineCve(machine_id=m.id, cve_id="CVE-2026-90001"))
    tkt = session_memoire.get(Ticket, ctx["ticket"].id)
    tkt.statut = statut_final
    session_memoire.add(tkt)
    session_memoire.commit()

    client = _client_pour(session_memoire, ctx["info"])
    r = client.post(
        f"/tickets/{ctx['ticket'].id}/correctif/propositions-edr/ajouter",
        json={"machine_edr_ids": [m.id]},
    )
    assert r.status_code == 409, r.text
    assert session_memoire.exec(select(TicketCorrectifAppareil)).all() == []


def test_e3b_couverture_non_configuree_aucun_type_choisi(session_memoire, monkeypatch):
    ctx = _creer_contexte_base(session_memoire, cves=["CVE-2026-90001"])
    monkeypatch.setattr(edr_propositions, "_maintenant", lambda: NOW)
    edr_socle.enregistrer_reglages(session_memoire, {"types_materiel_suivis_ids": []})
    vsrc = VmSource(nom="ZZ-TEST-VMSRC-NC", genre="fichier")
    session_memoire.add(vsrc)
    session_memoire.flush()
    a = Asset(
        identifiant_interne="ZZ-TEST-PC-NC1",
        numero_serie="ZZ-TEST-SN-NC1",
        type="Ordinateur portable",
        statut=AssetStatus.affecte,
        entite_id=ctx["entite_a"].id,
    )
    vm = MachineVirtuelle(
        source_id=vsrc.id,
        id_externe="ZZ-TEST-VM-NC1",
        nom="ZZ-TEST-VM-NC1",
        uuid_materiel="11111111-2222-3333-4444-555555555551",
    )
    m = EdrMachine(
        source_id=ctx["source"].id,
        id_edr="ZZ-TEST-EDR-NC1",
        nom_hote="ZZ-TEST-PC-NC1",
        numero_serie="ZZ-TEST-SN-NC1",
        derniere_vue_le=NOW - timedelta(hours=1),
    )
    session_memoire.add_all([a, vm, m])
    session_memoire.flush()
    session_memoire.add(EdrMachineCve(machine_id=m.id, cve_id="CVE-2026-90001"))
    session_memoire.commit()

    client = _client_pour(session_memoire, ctx["info"])
    r = client.get(f"/tickets/{ctx['ticket'].id}/correctif/propositions-edr")
    assert r.status_code == 200, r.text
    corps = r.json()
    assert corps["couverture_configuree"] is False
    assert corps["machines_kikan_total"] is None
    assert corps["machines_kikan_couvertes"] is None
    assert corps["nb_hors_couverture"] is None
    assert corps["total_propositions"] == 1
    assert corps["propositions"][0]["nom"] == "ZZ-TEST-PC-NC1"


def test_e3b_couverture_filtree_par_types_suivis_et_vms_toujours_comptees(session_memoire, monkeypatch):
    ctx = _creer_contexte_base(session_memoire, cves=["CVE-2026-90001"])
    monkeypatch.setattr(edr_propositions, "_maintenant", lambda: NOW)

    t_ecran = AssetType(nom="Ecran", actif=True)
    t_tel = AssetType(nom="Telephone", actif=True)
    vsrc = VmSource(nom="ZZ-TEST-VMSRC-FIL", genre="fichier")
    session_memoire.add_all([t_ecran, t_tel, vsrc])
    session_memoire.flush()

    pc1 = Asset(identifiant_interne="ZZ-TEST-PC-01", numero_serie="ZZ-TEST-SN-P1", type="Ordinateur portable", statut=AssetStatus.affecte, entite_id=ctx["entite_a"].id)
    pc2 = Asset(identifiant_interne="ZZ-TEST-PC-02", numero_serie="ZZ-TEST-SN-P2", type="Ordinateur portable", statut=AssetStatus.affecte, entite_id=ctx["entite_a"].id)
    ecr1 = Asset(identifiant_interne="ZZ-TEST-ECR-01", numero_serie="ZZ-TEST-SN-E1", type="Ecran", statut=AssetStatus.affecte, entite_id=ctx["entite_a"].id)
    ecr2 = Asset(identifiant_interne="ZZ-TEST-ECR-02", numero_serie="ZZ-TEST-SN-E2", type="Ecran", statut=AssetStatus.affecte, entite_id=ctx["entite_a"].id)
    tel1 = Asset(identifiant_interne="ZZ-TEST-TEL-01", numero_serie="ZZ-TEST-SN-T1", type="Telephone", statut=AssetStatus.affecte, entite_id=ctx["entite_a"].id)
    vm1 = MachineVirtuelle(source_id=vsrc.id, id_externe="ZZ-TEST-VM-01", nom="ZZ-TEST-VM-01", uuid_materiel="11111111-2222-3333-4444-555555555552")
    m1 = EdrMachine(source_id=ctx["source"].id, id_edr="ZZ-TEST-EDR-P1", nom_hote="ZZ-TEST-PC-01", numero_serie="ZZ-TEST-SN-P1", derniere_vue_le=NOW - timedelta(hours=1))
    session_memoire.add_all([pc1, pc2, ecr1, ecr2, tel1, vm1, m1])
    session_memoire.commit()

    r_glob = _client_pour(session_memoire, ctx["info"], scope=GLOBAL).get(f"/tickets/{ctx['ticket'].id}/correctif/propositions-edr")
    assert r_glob.status_code == 200
    corps = r_glob.json()
    assert corps["couverture_configuree"] is True
    assert corps["machines_kikan_total"] == 3
    assert corps["machines_kikan_couvertes"] == 1
    assert corps["nb_hors_couverture"] == 2
    assert corps["nb_sans_correspondance"] == 1

    scope_a = Scope(False, frozenset({ctx["entite_a"].id}))
    r_a = _client_pour(session_memoire, ctx["info"], scope=scope_a).get(f"/tickets/{ctx['ticket'].id}/correctif/propositions-edr")
    assert r_a.status_code == 200
    corps_a = r_a.json()
    assert corps_a["couverture_configuree"] is True
    assert corps_a["machines_kikan_total"] == 2
    assert corps_a["machines_kikan_couvertes"] == 1
    assert corps_a["nb_hors_couverture"] == 1


def test_e3b_type_renomme_desactive_et_retire_couverture(session_memoire, monkeypatch):
    ctx = _creer_contexte_base(session_memoire, cves=["CVE-2026-90001"])
    monkeypatch.setattr(edr_propositions, "_maintenant", lambda: NOW)

    t_pc = session_memoire.exec(select(AssetType).where(AssetType.nom == "Ordinateur portable")).first()
    pc = Asset(identifiant_interne="ZZ-TEST-PC-REN", numero_serie="ZZ-TEST-SN-REN", type="Ordinateur portable", statut=AssetStatus.affecte, entite_id=ctx["entite_a"].id)
    session_memoire.add(pc)
    session_memoire.commit()

    # 1. Renommage du type
    t_pc.nom = "PC Portable"
    pc.type = "PC Portable"
    session_memoire.add_all([t_pc, pc])
    session_memoire.commit()
    client = _client_pour(session_memoire, ctx["info"])
    r1 = client.get(f"/tickets/{ctx['ticket'].id}/correctif/propositions-edr").json()
    assert r1["couverture_configuree"] is True
    assert r1["machines_kikan_total"] == 1
    assert r1["nb_hors_couverture"] == 1

    # 2. Desactivation du type : actif existant toujours compte
    t_pc.actif = False
    session_memoire.add(t_pc)
    session_memoire.commit()
    r2 = client.get(f"/tickets/{ctx['ticket'].id}/correctif/propositions-edr").json()
    assert r2["couverture_configuree"] is True
    assert r2["machines_kikan_total"] == 1

    # 3. Suppression du type : plus aucun type suivi valide -> couverture non configuree
    session_memoire.delete(t_pc)
    session_memoire.commit()
    r3 = client.get(f"/tickets/{ctx['ticket'].id}/correctif/propositions-edr").json()
    assert r3["couverture_configuree"] is False
    assert r3["machines_kikan_total"] is None
    assert r3["nb_hors_couverture"] is None


def test_ticket_sans_avis_certfr_ignore_titre_et_analyse(session_memoire, monkeypatch):
    """Point 1 : sans avis CERT-FR importe, ne jamais lire les CVE dans titre/analyse."""
    ctx = _creer_contexte_base(session_memoire, cves=["CVE-2026-98001"])
    monkeypatch.setattr(edr_propositions, "_maintenant", lambda: NOW)
    cor = session_memoire.exec(select(TicketCorrectif).where(TicketCorrectif.ticket_id == ctx["ticket"].id)).one()
    cor.avis_copie = None
    cor.avis_copie_le = None
    cor.titre = "Correctif manuel CVE-2026-98001"
    cor.analyse = "Analyse mentionnant CVE-2026-98001"
    session_memoire.add(cor)
    m = EdrMachine(
        source_id=ctx["source"].id,
        id_edr="M-SA-1",
        nom_hote="ZZ-TEST-PC01",
        derniere_vue_le=NOW - timedelta(hours=1),
    )
    session_memoire.add(m)
    session_memoire.flush()
    session_memoire.add(EdrMachineCve(machine_id=m.id, cve_id="CVE-2026-98001"))
    session_memoire.commit()

    client = _client_pour(session_memoire, ctx["info"])
    r = client.get(f"/tickets/{ctx['ticket'].id}/correctif/propositions-edr")
    assert r.status_code == 200
    body = r.json()
    assert body["avis_importe"] is False
    assert body["total_propositions"] == 0
    assert body["propositions"] == []

    r_add = client.post(
        f"/tickets/{ctx['ticket'].id}/correctif/propositions-edr/ajouter",
        json={"machine_edr_ids": [m.id]},
    )
    assert r_add.status_code == 200
    assert r_add.json()["ajoutes"] == 0
    assert r_add.json()["ignores"] == [{"machine_edr_id": m.id, "motif": "non_disponible"}]


def test_reforme_sous_verrou_voie_edr_donne_409_neutre_zero_ecriture(session_memoire, monkeypatch):
    """Avis T2 point 1 : materiel passe a reforme entre calcul EDR et verrou FOR KEY SHARE -> 409 neutre, 0 ligne."""
    from app import correctifs_appareils

    ctx = _creer_contexte_base(session_memoire, cves=["CVE-2026-90001"])
    monkeypatch.setattr(edr_propositions, "_maintenant", lambda: NOW)

    a = Asset(
        identifiant_interne="ZZ-TEST-REF-01",
        numero_serie="ZZ-TEST-SN-RF01",
        statut=AssetStatus.affecte,
        entite_id=ctx["entite_a"].id,
    )
    session_memoire.add(a)
    session_memoire.flush()
    m = EdrMachine(
        source_id=ctx["source"].id,
        id_edr="ZZ-TEST-EDR-RF01",
        nom_hote="ZZ-TEST-REF-01",
        numero_serie="ZZ-TEST-SN-RF01",
        derniere_vue_le=NOW,
    )
    session_memoire.add(m)
    session_memoire.flush()
    session_memoire.add(EdrMachineCve(machine_id=m.id, cve_id="CVE-2026-90001"))
    session_memoire.commit()

    orig_par_ids = correctifs_appareils._actifs_par_ids

    def _par_ids_puis_reforme(session, ids, scope):
        res = orig_par_ids(session, ids, scope)
        actif = session.get(Asset, a.id)
        actif.statut = AssetStatus.reforme
        session.add(actif)
        session.flush()
        return res

    monkeypatch.setattr(correctifs_appareils, "_actifs_par_ids", _par_ids_puis_reforme)

    client = _client_pour(session_memoire, ctx["info"])
    r = client.post(
        f"/tickets/{ctx['ticket'].id}/correctif/propositions-edr/ajouter",
        json={"machine_edr_ids": [m.id]},
    )
    assert r.status_code == 409, r.text
    assert "rechargez" in r.json()["detail"].lower()
    assert str(a.id) not in r.json()["detail"]
    assert session_memoire.exec(select(TicketCorrectifAppareil)).all() == []

