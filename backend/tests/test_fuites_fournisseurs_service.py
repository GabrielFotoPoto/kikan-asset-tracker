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
"""Essais unitaires purs du lot FB.2 Partie A : service veille fuites fournisseurs.

Couvre criteres 3 (reglages par defaut / bornes / illisibles), 4 (ecarter / retablir / audit),
5 (purge 90j / 180j meme source desactivee + bandeau entrees manquees) et 6 (suggestions bornees).
SQLite memoire, donnees fictives ZZ-TEST-*, aucun appel reseau. ASCII strict.
"""
from datetime import datetime, timedelta
import json
import os
import secrets

os.environ.setdefault("KIKAN_SECRET_KEY", secrets.token_urlsafe(48))
os.environ.setdefault("KIKAN_ENV", "development")

from fastapi import HTTPException  # noqa: E402
import pytest  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402
from sqlmodel import Session, SQLModel, create_engine, select  # noqa: E402

from app import appsettings, fuites_fournisseurs_service as service  # noqa: E402
from app.audit import JournalOccupe  # noqa: E402
from app.models import (  # noqa: E402
    Account,
    Application,
    Asset,
    AssetStatus,
    AuditLog,
    EdrMachine,
    EdrMachineLogiciel,
    EdrSource,
    Entite,
    FuiteFournisseurSuivi,
    FuiteProposition,
    Role,
)
from app.scope import GLOBAL, Scope  # noqa: E402


NOW = datetime(2026, 12, 28, 10, 0, 0)


@pytest.fixture()
def session_memoire():
    moteur = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    SQLModel.metadata.create_all(moteur)
    with Session(moteur) as session:
        yield session


def _creer_compte(session: Session, username: str = "zz-test-it") -> Account:
    compte = Account(username=username, hashed_password="x", role=Role.informatique, actif=True, portee_globale=True)
    session.add(compte)
    session.commit()
    session.refresh(compte)
    return compte


def _creer_proposition(
    session: Session,
    empreinte: str,
    *,
    titre: str = "Incident ZZ-TEST",
    niveau: str = "confirmed",
    confirme: bool = True,
    publie_le: datetime = NOW,
    lu_le: datetime = NOW,
    fournisseur_touche: str = "Alpha ZZ-TEST",
    lien: str | None = "https://frenchbreaches.com/zz-test",
    statut: str = "a_valider",
    traite_le: datetime | None = None,
) -> FuiteProposition:
    prop = FuiteProposition(
        empreinte=empreinte,
        titre=titre,
        niveau=niveau,
        confirme=confirme,
        publie_le=publie_le,
        lu_le=lu_le,
        fournisseur_touche=fournisseur_touche,
        lien=lien,
        statut=statut,
        traite_le=traite_le,
    )
    session.add(prop)
    session.commit()
    session.refresh(prop)
    return prop


# --- Reglages ---

def test_reglages_defaut_source_desactivee(session_memoire: Session):
    reg = service.lire_reglages(session_memoire)
    assert reg["active"] is False
    assert reg["intervalle_heures"] == 6
    assert reg["alerte_heures"] == 48
    assert reg["conservation_decision_jours"] == 90
    assert reg["conservation_sans_decision_jours"] == 180
    assert reg["bandeau_manquees_jours"] == 7


def test_reglages_valeurs_illisibles_en_base_reviennent_au_defaut(session_memoire: Session):
    appsettings.put(session_memoire, service.CLE_ACTIVE, "nimporte_quoi")
    appsettings.put(session_memoire, service.CLE_INTERVALLE_HEURES, "abc")
    appsettings.put(session_memoire, service.CLE_ALERTE_HEURES, "-5")
    appsettings.put(session_memoire, service.CLE_CONSERVATION_DECISION_JOURS, "999999")
    appsettings.put(session_memoire, service.CLE_CONSERVATION_SANS_DECISION_JOURS, "")
    appsettings.put(session_memoire, service.CLE_BANDEAU_MANQUEES_JOURS, "0")
    appsettings.put(session_memoire, service.CLE_ETAT, "{json-casse")
    session_memoire.commit()

    reg = service.lire_reglages(session_memoire)
    assert reg["active"] is False
    assert reg["intervalle_heures"] == 6
    assert reg["alerte_heures"] == 48
    assert reg["conservation_decision_jours"] == 90
    assert reg["conservation_sans_decision_jours"] == 180
    assert reg["bandeau_manquees_jours"] == 7

    vue = service.lister_propositions(session_memoire, maintenant=NOW)
    assert vue["veille"]["active"] is False
    assert vue["veille"]["entrees_manquees"] is False


def test_reglages_enregistrement_bornes_et_atomicite(session_memoire: Session):
    mod = service.enregistrer_reglages(
        session_memoire,
        {
            "active": True,
            "intervalle_heures": 12,
            "alerte_heures": 72,
            "conservation_decision_jours": 60,
            "conservation_sans_decision_jours": 120,
            "bandeau_manquees_jours": 10,
        },
        acteur="zz-test-it",
    )
    session_memoire.commit()
    assert mod["active"] is True
    assert mod["intervalle_heures"] == 12
    assert mod["alerte_heures"] == 72
    assert mod["conservation_decision_jours"] == 60
    assert mod["conservation_sans_decision_jours"] == 120
    assert mod["bandeau_manquees_jours"] == 10

    # Validation atomique : un champ invalide ne doit modifier aucun autre champ
    with pytest.raises(HTTPException) as exc:
        service.enregistrer_reglages(
            session_memoire,
            {"intervalle_heures": 24, "bandeau_manquees_jours": 999},
            acteur="zz-test-it",
        )
    assert exc.value.status_code == 422
    assert service.lire_reglages(session_memoire)["intervalle_heures"] == 12

    # Champ inconnu -> 422
    with pytest.raises(HTTPException) as exc2:
        service.enregistrer_reglages(session_memoire, {"inconnu": 1}, acteur="zz-test-it")
    assert exc2.value.status_code == 422


# --- Fournisseurs suivis ---

def test_fournisseurs_crud_normalisation_et_unicite(session_memoire: Session):
    f = service.creer_fournisseur(
        session_memoire,
        nom="  LogiPaie   ZZ-TEST  ",
        alias=["Paie Alpha ZZ-TEST", "paie alpha zz-test", "LogiPaie ZZ-TEST", "Portail ZZ-TEST"],
        acteur="zz-test-it",
    )
    session_memoire.commit()
    assert f["nom"] == "LogiPaie ZZ-TEST"
    assert f["alias"] == ["Paie Alpha ZZ-TEST", "Portail ZZ-TEST"]

    # Doublon insensible a la casse et aux accents -> 409
    with pytest.raises(HTTPException) as exc_dup:
        service.creer_fournisseur(session_memoire, nom="logipaie zz-test", alias=[], acteur="zz-test-it")
    assert exc_dup.value.status_code == 409

    # Modification
    f_maj = service.modifier_fournisseur(
        session_memoire,
        f["id"],
        nom="LogiPaie V2 ZZ-TEST",
        alias=["Alias V2 ZZ-TEST"],
        acteur="zz-test-it",
    )
    session_memoire.commit()
    assert f_maj["nom"] == "LogiPaie V2 ZZ-TEST"
    assert f_maj["alias"] == ["Alias V2 ZZ-TEST"]

    # Liste
    liste = service.lister_fournisseurs(session_memoire)
    assert liste["total"] == 1
    assert liste["fournisseurs"][0]["nom"] == "LogiPaie V2 ZZ-TEST"

    # Suppression
    service.supprimer_fournisseur(session_memoire, f["id"], acteur="zz-test-it")
    session_memoire.commit()
    assert service.lister_fournisseurs(session_memoire)["total"] == 0

    # Suppression introuvable -> 404
    with pytest.raises(HTTPException) as exc_404:
        service.supprimer_fournisseur(session_memoire, 999999, acteur="zz-test-it")
    assert exc_404.value.status_code == 404


# --- Propositions, ecarter / retablir, rollback journal ---

def test_propositions_liste_filtres_bandeau_et_ecarter_retablir(session_memoire: Session):
    compte = _creer_compte(session_memoire)
    p1 = _creer_proposition(
        session_memoire,
        "zz-emp-1",
        titre="Alpha ZZ-TEST - fuite",
        niveau="confirmed",
        confirme=True,
        publie_le=NOW - timedelta(hours=2),
    )
    p2 = _creer_proposition(
        session_memoire,
        "zz-emp-2",
        titre="Client ZZ-TEST (via Beta ZZ-TEST)",
        niveau="credible",
        confirme=False,
        publie_le=NOW - timedelta(hours=1),
    )

    # Bandeau entrees manquees actif dans les 7 jours
    appsettings.put(
        session_memoire,
        service.CLE_ETAT,
        json.dumps({"trou_detecte_le": (NOW - timedelta(days=3)).isoformat(), "ignorees": 12}),
    )
    session_memoire.commit()

    vue = service.lister_propositions(session_memoire, statut="a_valider", maintenant=NOW)
    assert vue["total"] == 2
    assert vue["compteurs"]["a_valider"] == 2
    assert vue["veille"]["entrees_manquees"] is True
    assert vue["veille"]["ignorees"] == 12
    assert "trou_possible" not in vue["veille"]
    assert "ignores" not in vue["veille"]
    assert "activee_le" not in vue["veille"]
    # Plus recent en premier par defaut (p2 puis p1)
    assert [l["id"] for l in vue["lignes"]] == [p2.id, p1.id]
    assert vue["lignes"][0]["confirme"] is False
    assert "Revendication" in vue["lignes"][0]["mention_niveau"]

    # Bandeau expire apres 7 jours
    vue_plus_tard = service.lister_propositions(session_memoire, statut="a_valider", maintenant=NOW + timedelta(days=6))
    assert vue_plus_tard["veille"]["entrees_manquees"] is False

    # Ecarter p1
    nb_ec = service.ecarter_propositions(
        session_memoire, [p1.id], compte.id, acteur=compte.username, maintenant=NOW
    )
    session_memoire.commit()
    assert nb_ec == 1
    assert session_memoire.get(FuiteProposition, p1.id).statut == "ecarte"

    # Ecarter de nouveau -> 409
    with pytest.raises(HTTPException) as exc_409:
        service.ecarter_propositions(session_memoire, [p1.id], compte.id, acteur=compte.username, maintenant=NOW)
    assert exc_409.value.status_code == 409

    # Retablir p1
    nb_ret = service.retablir_propositions(session_memoire, [p1.id], acteur=compte.username)
    session_memoire.commit()
    assert nb_ret == 1
    p1_relue = session_memoire.get(FuiteProposition, p1.id)
    assert p1_relue.statut == "a_valider"
    assert p1_relue.traite_le is None
    assert p1_relue.traite_par_account_id is None

    # Traces dans le journal
    actions = [a.action for a in session_memoire.exec(select(AuditLog)).all()]
    assert "fuites_proposition_ecartee" in actions
    assert "fuites_proposition_retablie" in actions


def test_ecarter_rollback_si_journal_bloque(session_memoire: Session, monkeypatch):
    compte = _creer_compte(session_memoire)
    p1 = _creer_proposition(session_memoire, "zz-emp-rollback")

    def _journal_bloque(*args, **kwargs):
        raise JournalOccupe("verrou journal occupe")

    monkeypatch.setattr(service, "audit_scelle", _journal_bloque)
    with pytest.raises(JournalOccupe):
        service.ecarter_propositions(session_memoire, [p1.id], compte.id, acteur=compte.username, maintenant=NOW)
    session_memoire.rollback()
    assert session_memoire.get(FuiteProposition, p1.id).statut == "a_valider"


# --- Purge (critere 5) ---

def test_purge_propositions_90j_180j_meme_source_desactivee(session_memoire: Session):
    assert service.source_active(session_memoire) is False

    p_traitee_vieille = _creer_proposition(
        session_memoire,
        "zz-purge-1",
        statut="ecarte",
        lu_le=NOW - timedelta(days=100),
        traite_le=NOW - timedelta(days=91),
    )
    p_traitee_recente = _creer_proposition(
        session_memoire,
        "zz-purge-2",
        statut="ticket_cree",
        lu_le=NOW - timedelta(days=200),
        traite_le=NOW - timedelta(days=89),
    )
    p_attente_vieille = _creer_proposition(
        session_memoire,
        "zz-purge-3",
        statut="a_valider",
        lu_le=NOW - timedelta(days=181),
    )
    p_attente_recente = _creer_proposition(
        session_memoire,
        "zz-purge-4",
        statut="a_valider",
        lu_le=NOW - timedelta(days=179),
    )

    id_traitee_vieille = p_traitee_vieille.id
    id_traitee_recente = p_traitee_recente.id
    id_attente_vieille = p_attente_vieille.id
    id_attente_recente = p_attente_recente.id

    effacees = service.purger_propositions(session_memoire, maintenant=NOW)
    assert effacees == 2
    assert session_memoire.get(FuiteProposition, id_traitee_vieille) is None
    assert session_memoire.get(FuiteProposition, id_attente_vieille) is None
    assert session_memoire.get(FuiteProposition, id_traitee_recente) is not None
    assert session_memoire.get(FuiteProposition, id_attente_recente) is not None

    # 2e purge : 0 ligne
    assert service.purger_propositions(session_memoire, maintenant=NOW) == 0


# --- Suggestions d'inventaire bornees (critere 6) ---

def test_suggestions_inventaire_bornees_par_portee(session_memoire: Session):
    ent_a = Entite(code="ZZ-TEST-A", nom="Entite A ZZ-TEST")
    ent_b = Entite(code="ZZ-TEST-B", nom="Entite B ZZ-TEST")
    session_memoire.add(ent_a)
    session_memoire.add(ent_b)
    session_memoire.commit()
    session_memoire.refresh(ent_a)
    session_memoire.refresh(ent_b)

    session_memoire.add(Asset(marque="MarqueA ZZ-TEST", statut=AssetStatus.stock, entite_id=ent_a.id))
    session_memoire.add(Asset(marque="MarqueAReforme ZZ-TEST", statut=AssetStatus.reforme, entite_id=ent_a.id))
    session_memoire.add(Asset(marque="MarqueB ZZ-TEST", statut=AssetStatus.affecte, entite_id=ent_b.id))
    session_memoire.add(Application(nom="AppA ZZ-TEST", actif=True, entite_id=ent_a.id))
    session_memoire.add(Application(nom="AppB ZZ-TEST", actif=True, entite_id=ent_b.id))

    src = EdrSource(nom="ZZ-TEST-SRC", mode="csv")
    session_memoire.add(src)
    session_memoire.commit()
    session_memoire.refresh(src)
    mach = EdrMachine(source_id=src.id, id_edr="zz-m1", nom_hote="zz-h1", derniere_vue_le=NOW)
    session_memoire.add(mach)
    session_memoire.commit()
    session_memoire.refresh(mach)
    session_memoire.add(EdrMachineLogiciel(machine_id=mach.id, editeur="EditeurEdr ZZ-TEST", produit="Suite"))
    session_memoire.commit()

    # Deja suivi : doit etre exclu des suggestions
    service.creer_fournisseur(session_memoire, nom="DejaSuivi ZZ-TEST", alias=["AppA ZZ-TEST"], acteur="zz-test-it")
    session_memoire.commit()

    # Portee limitee a ZZ-TEST-A : uniquement MarqueA (AppA deja suivie via alias, ni B, ni EDR, ni reforme)
    scope_a = Scope(False, frozenset({ent_a.id}))
    sugg_a = service.lister_suggestions(session_memoire, scope_a)
    noms_a = {s["nom"] for s in sugg_a["suggestions"]}
    assert noms_a == {"MarqueA ZZ-TEST"}

    # Portee globale : voit A, B et EDR (hors deja suivi et hors reforme)
    sugg_glob = service.lister_suggestions(session_memoire, GLOBAL)
    noms_glob = {s["nom"] for s in sugg_glob["suggestions"]}
    assert noms_glob == {"MarqueA ZZ-TEST", "MarqueB ZZ-TEST", "AppB ZZ-TEST", "EditeurEdr ZZ-TEST"}

    # Aucun fournisseur ajoute automatiquement
    assert session_memoire.exec(select(FuiteFournisseurSuivi)).all()
    assert len(session_memoire.exec(select(FuiteFournisseurSuivi)).all()) == 1


# --- Partie B : lecture planifiee, dedoublonnage, trou, erreurs, logs ---

from contextlib import contextmanager


@contextmanager
def _faux_verrou_libre(_cle: int):
    yield True


def _xml_rss(items_xml: str) -> bytes:
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<rss version="2.0"><channel>'
        "<title>FrenchBreaches ZZ-TEST</title>"
        + items_xml
        + "</channel></rss>"
    ).encode("utf-8")


def test_partie_b_source_desactivee_aucun_appel_sortant_ni_ticket(session_memoire: Session, monkeypatch):
    from app.models import Ticket

    appels = []

    async def _faux_telecharger(**_kwargs):
        appels.append(1)
        return _xml_rss("")

    monkeypatch.setattr(service, "verrou_unique", _faux_verrou_libre)
    monkeypatch.setattr(service, "_ouvrir_session", lambda: session_memoire)
    monkeypatch.setattr(service, "_fermer_session", lambda _s: None)
    monkeypatch.setattr(service.fuites_flux, "telecharger_flux_async", _faux_telecharger)

    res = service.lire_si_due(maintenant=NOW)
    assert res is False
    assert appels == []
    assert session_memoire.exec(select(Ticket)).all() == []


def test_partie_b_dedoublonnage_mise_a_jour_niveau_et_ne_rouvre_pas_decidee(session_memoire: Session, monkeypatch):
    from app.models import Ticket

    compte = _creer_compte(session_memoire)
    service.enregistrer_reglages(session_memoire, {"active": True, "intervalle_heures": 1}, acteur="zz-test-it")
    service.creer_fournisseur(session_memoire, nom="Alpha ZZ-TEST", alias=["Beta ZZ-TEST"], acteur="zz-test-it")
    session_memoire.commit()

    xml_1 = _xml_rss(
        "<item>"
        "<title>Client ZZ-TEST (via Beta ZZ-TEST)</title>"
        "<category>credible</category>"
        "<pubDate>Mon, 28 Dec 2026 08:00:00 +0000</pubDate>"
        "<link>https://frenchbreaches.com/zz-test-article-1</link>"
        "</item>"
        "<item>"
        "<title>Alpha ZZ-TEST - autre alerte</title>"
        "<category>credible</category>"
        "<pubDate>Mon, 28 Dec 2026 08:10:00 +0000</pubDate>"
        "<link>https://frenchbreaches.com/zz-test-article-2</link>"
        "</item>"
    )
    xml_2 = _xml_rss(
        "<item>"
        "<title>Client ZZ-TEST (via Beta ZZ-TEST)</title>"
        "<category>confirmed</category>"
        "<pubDate>Mon, 28 Dec 2026 08:00:00 +0000</pubDate>"
        "<link>https://frenchbreaches.com/zz-test-article-1</link>"
        "</item>"
        "<item>"
        "<title>Alpha ZZ-TEST - autre alerte</title>"
        "<category>confirmed</category>"
        "<pubDate>Mon, 28 Dec 2026 08:10:00 +0000</pubDate>"
        "<link>https://frenchbreaches.com/zz-test-article-2</link>"
        "</item>"
    )
    flux_a_rendre = [xml_1, xml_2]

    async def _faux_telecharger(**_kwargs):
        return flux_a_rendre.pop(0)

    monkeypatch.setattr(service, "verrou_unique", _faux_verrou_libre)
    monkeypatch.setattr(service, "_ouvrir_session", lambda: session_memoire)
    monkeypatch.setattr(service, "_fermer_session", lambda _s: None)
    monkeypatch.setattr(service.fuites_flux, "telecharger_flux_async", _faux_telecharger)

    assert service.lire_si_due(maintenant=NOW) is True
    props = session_memoire.exec(select(FuiteProposition).order_by(FuiteProposition.id)).all()
    assert len(props) == 2
    assert all(p.niveau == "credible" and p.confirme is False for p in props)
    assert session_memoire.exec(select(Ticket)).all() == []

    # Ecarter la 2e proposition
    service.ecarter_propositions(session_memoire, [props[1].id], compte.id, acteur="zz-test-it", maintenant=NOW)
    session_memoire.commit()

    # Relecture 2h plus tard : meme articles, niveau passe a confirmed
    assert service.lire_si_due(maintenant=NOW + timedelta(hours=2)) is True
    props2 = session_memoire.exec(select(FuiteProposition).order_by(FuiteProposition.id)).all()
    assert len(props2) == 2  # aucun doublon
    # La 1re (a_valider) est mise a jour en confirmed
    assert props2[0].statut == "a_valider"
    assert props2[0].niveau == "confirmed"
    assert props2[0].confirme is True
    # La 2e (ecarte alors que non confirmee) repasse en a_valider une fois devenue confirmee
    assert props2[1].statut == "a_valider"
    assert props2[1].niveau == "confirmed"
    assert props2[1].confirme is True
    assert props2[1].traite_le is None
    assert props2[1].traite_par_account_id is None


def test_partie_b_lien_absent_dedoublonnage_titre_date(session_memoire: Session, monkeypatch):
    service.enregistrer_reglages(session_memoire, {"active": True, "intervalle_heures": 1}, acteur="zz-test-it")
    service.creer_fournisseur(session_memoire, nom="SansLien ZZ-TEST", alias=[], acteur="zz-test-it")
    session_memoire.commit()

    xml = _xml_rss(
        "<item>"
        "<title>SansLien ZZ-TEST - fuite sans lien</title>"
        "<category>confirmed</category>"
        "<pubDate>Mon, 28 Dec 2026 07:00:00 +0000</pubDate>"
        "<link>https://autre-site.exemple.test/interdit</link>"
        "</item>"
    )

    async def _faux_telecharger(**_kwargs):
        return xml

    monkeypatch.setattr(service, "verrou_unique", _faux_verrou_libre)
    monkeypatch.setattr(service, "_ouvrir_session", lambda: session_memoire)
    monkeypatch.setattr(service, "_fermer_session", lambda _s: None)
    monkeypatch.setattr(service.fuites_flux, "telecharger_flux_async", _faux_telecharger)

    assert service.lire_si_due(maintenant=NOW) is True
    assert service.lire_si_due(maintenant=NOW + timedelta(hours=2)) is True
    props = session_memoire.exec(select(FuiteProposition)).all()
    assert len(props) == 1
    assert props[0].lien is None


def test_partie_b_trou_possible_et_ignorees_visibles_dans_etat_api(session_memoire: Session, monkeypatch):
    from dataclasses import dataclass

    @dataclass(frozen=True)
    class _LectureAvecIgnorees:
        entrees: tuple
        tronque: bool = False
        flux_plein: bool = False
        ignorees: int = 3

    service.enregistrer_reglages(session_memoire, {"active": True, "intervalle_heures": 1}, acteur="zz-test-it")
    session_memoire.commit()

    # Premier succes il y a 7 jours
    appsettings.put(
        session_memoire,
        service.CLE_ETAT,
        json.dumps({"activee_le": (NOW - timedelta(days=10)).isoformat(), "dernier_succes": (NOW - timedelta(days=7)).isoformat()}),
    )
    session_memoire.commit()

    entree = service.fuites_flux.EntreeFlux(
        titre="Incident inconnu ZZ-TEST",
        niveau="confirmed",
        publie_le=NOW - timedelta(days=1),
        lien="https://frenchbreaches.com/zz-trou-1",
    )

    async def _faux_telecharger(**_kwargs):
        return b"<rss/>"

    monkeypatch.setattr(service, "verrou_unique", _faux_verrou_libre)
    monkeypatch.setattr(service, "_ouvrir_session", lambda: session_memoire)
    monkeypatch.setattr(service, "_fermer_session", lambda _s: None)
    monkeypatch.setattr(service.fuites_flux, "telecharger_flux_async", _faux_telecharger)
    monkeypatch.setattr(
        service.fuites_flux,
        "analyser_flux",
        lambda _octets: _LectureAvecIgnorees(entrees=(entree,), ignorees=3),
    )

    assert service.lire_si_due(maintenant=NOW) is True
    vue = service.lister_propositions(session_memoire, maintenant=NOW)
    assert vue["veille"]["entrees_manquees"] is True
    assert vue["veille"]["ignorees"] == 3
    assert "trou_possible" not in vue["veille"]
    assert "ignores" not in vue["veille"]


def test_partie_b_echec_lecture_garde_code_date_et_dernier_succes_et_logs_propres(
    session_memoire: Session, monkeypatch, caplog
):
    from app import certfr

    service.enregistrer_reglages(session_memoire, {"active": True, "intervalle_heures": 1}, acteur="zz-test-it")
    service.creer_fournisseur(session_memoire, nom="FournisseurSecret ZZ-TEST", alias=[], acteur="zz-test-it")
    succes_avant = NOW - timedelta(hours=3)
    appsettings.put(
        session_memoire,
        service.CLE_ETAT,
        json.dumps({"activee_le": (NOW - timedelta(days=1)).isoformat(), "dernier_succes": succes_avant.isoformat()}),
    )
    session_memoire.commit()

    async def _faux_echec(**_kwargs):
        raise service.fuites_flux.FormatFluxFuitesError()

    monkeypatch.setattr(service, "verrou_unique", _faux_verrou_libre)
    monkeypatch.setattr(service, "_ouvrir_session", lambda: session_memoire)
    monkeypatch.setattr(service, "_fermer_session", lambda _s: None)
    monkeypatch.setattr(service.fuites_flux, "telecharger_flux_async", _faux_echec)

    with caplog.at_level("DEBUG"):
        assert service.lire_si_due(maintenant=NOW) is True

    vue = service.lister_propositions(session_memoire, maintenant=NOW)
    assert vue["veille"]["erreur"] == "format_inattendu"
    assert vue["veille"]["derniere_erreur_le"] == NOW
    assert vue["veille"]["derniere_lecture"] == succes_avant

    # Pause 1 h apres echec : 30 min plus tard, pas de nouvel appel
    assert service.lire_si_due(maintenant=NOW + timedelta(minutes=30)) is False

    # Aucun titre ni nom de fournisseur dans les journaux
    texte_logs = "\n".join(r.getMessage() for r in caplog.records)
    assert "FournisseurSecret" not in texte_logs
    assert "ZZ-TEST" not in texte_logs


def test_partie_b_logs_propres_en_succes_avec_correspondance(session_memoire: Session, monkeypatch, caplog):
    service.enregistrer_reglages(session_memoire, {"active": True, "intervalle_heures": 1}, acteur="zz-test-it")
    service.creer_fournisseur(session_memoire, nom="PrestataireConfidentiel ZZ-TEST", alias=[], acteur="zz-test-it")
    session_memoire.commit()

    xml = _xml_rss(
        "<item>"
        "<title>TitreSensible ZZ-TEST (via PrestataireConfidentiel ZZ-TEST)</title>"
        "<category>confirmed</category>"
        "<pubDate>Mon, 28 Dec 2026 09:00:00 +0000</pubDate>"
        "<link>https://frenchbreaches.com/zz-test-log-1</link>"
        "</item>"
    )

    async def _faux_telecharger(**_kwargs):
        return xml

    monkeypatch.setattr(service, "verrou_unique", _faux_verrou_libre)
    monkeypatch.setattr(service, "_ouvrir_session", lambda: session_memoire)
    monkeypatch.setattr(service, "_fermer_session", lambda _s: None)
    monkeypatch.setattr(service.fuites_flux, "telecharger_flux_async", _faux_telecharger)

    with caplog.at_level("DEBUG"):
        assert service.lire_si_due(maintenant=NOW) is True

    texte_logs = "\n".join(r.getMessage() for r in caplog.records)
    assert "PrestataireConfidentiel" not in texte_logs
    assert "TitreSensible" not in texte_logs


# --- Retouches Codync (P1, P2, R1..R6) ---

def test_retouche_r1_portee_compte_suggestions_supprimee_et_route_informatique_portee_false(session_memoire: Session):
    from app.routers import fuites_fournisseurs as router_ff

    assert not hasattr(service, "portee_compte_suggestions")

    ent_a = Entite(code="ZZ-TEST-R1-A", nom="Entite R1 A")
    ent_b = Entite(code="ZZ-TEST-R1-B", nom="Entite R1 B")
    session_memoire.add(ent_a)
    session_memoire.add(ent_b)
    session_memoire.commit()
    session_memoire.refresh(ent_a)
    session_memoire.refresh(ent_b)

    session_memoire.add(Asset(marque="MarqueR1B ZZ-TEST", statut=AssetStatus.stock, entite_id=ent_b.id))
    compte_it = Account(
        username="zz-test-r1-it",
        hashed_password="x",
        role=Role.informatique,
        actif=True,
        portee_globale=False,
    )
    session_memoire.add(compte_it)
    session_memoire.commit()
    session_memoire.refresh(compte_it)

    from app.scope import compute_scope

    scope = compute_scope(session_memoire, compte_it)
    res = router_ff.lister_suggestions(account=compte_it, scope=scope, session=session_memoire)
    assert any(s["nom"] == "MarqueR1B ZZ-TEST" for s in res["suggestions"])


def test_retouche_r2_nom_et_alias_sans_lettre_ni_chiffre_refuses_422(session_memoire: Session):
    for nom_invalide in ("---", "!!!", "   - - -  "):
        with pytest.raises(HTTPException) as exc:
            service.creer_fournisseur(session_memoire, nom=nom_invalide, alias=[], acteur="zz-test-it")
        assert exc.value.status_code == 422

    with pytest.raises(HTTPException) as exc_alias:
        service.creer_fournisseur(session_memoire, nom="Valide ZZ-TEST", alias=["---"], acteur="zz-test-it")
    assert exc_alias.value.status_code == 422


def test_retouche_r3_nom_80_ligatures_oe_sans_erreur_500(session_memoire: Session):
    assert FuiteFournisseurSuivi.__table__.c.nom_cle.type.length == 160
    nom_80_oe = "\u0153" * 80  # 80 caracteres -> 160 caracteres apres translitteration ("oe" * 80)
    res = service.creer_fournisseur(session_memoire, nom=nom_80_oe, alias=[], acteur="zz-test-it")
    session_memoire.commit()
    assert res["nom"] == nom_80_oe
    row = session_memoire.get(FuiteFournisseurSuivi, res["id"])
    assert row is not None and len(row.nom_cle) == 160


def test_retouche_r4_alerte_panne_depuis_max_dernier_succes_et_activee_le(session_memoire: Session):
    # 1. Source activee jamais reussie : alerte apres 48h
    service.enregistrer_reglages(session_memoire, {"active": True, "alerte_heures": 48}, acteur="zz-test-it")
    appsettings.put(
        session_memoire,
        service.CLE_ETAT,
        json.dumps({"activee_le": (NOW - timedelta(hours=49)).isoformat()}),
    )
    session_memoire.commit()
    vue1 = service.lister_propositions(session_memoire, maintenant=NOW)
    assert vue1["veille"]["alerte_panne"] is True

    # 2. Reactivation apres longue pause (dernier_succes il y a 10 jours, activee_le il y a 1 heure) : pas d'alerte tout de suite
    appsettings.put(
        session_memoire,
        service.CLE_ETAT,
        json.dumps(
            {
                "dernier_succes": (NOW - timedelta(days=10)).isoformat(),
                "activee_le": (NOW - timedelta(hours=1)).isoformat(),
            }
        ),
    )
    session_memoire.commit()
    vue2 = service.lister_propositions(session_memoire, maintenant=NOW)
    assert vue2["veille"]["alerte_panne"] is False


def test_retouche_r5_suggestions_total_reel_avant_coupe_200(session_memoire: Session):
    for i in range(205):
        session_memoire.add(Application(nom=f"ZZ-TEST-APP-{i:03d}", actif=True))
    session_memoire.commit()

    res = service.lister_suggestions(session_memoire, GLOBAL)
    assert res["total"] == 205
    assert len(res["suggestions"]) == service.SUGGESTIONS_MAX == 200


def test_retouche_r6_un_article_deux_fournisseurs_cree_deux_propositions(session_memoire: Session, monkeypatch):
    service.enregistrer_reglages(session_memoire, {"active": True, "intervalle_heures": 1}, acteur="zz-test-it")
    service.creer_fournisseur(session_memoire, nom="FournisseurUn ZZ-TEST", alias=[], acteur="zz-test-it")
    service.creer_fournisseur(session_memoire, nom="FournisseurDeux ZZ-TEST", alias=[], acteur="zz-test-it")
    session_memoire.commit()

    xml = _xml_rss(
        "<item>"
        "<title>FournisseurUn ZZ-TEST touche (via FournisseurDeux ZZ-TEST)</title>"
        "<category>confirmed</category>"
        "<pubDate>Mon, 28 Dec 2026 09:00:00 +0000</pubDate>"
        "<link>https://frenchbreaches.com/zz-test-double</link>"
        "</item>"
    )

    async def _faux_telecharger(**_kwargs):
        return xml

    monkeypatch.setattr(service, "verrou_unique", _faux_verrou_libre)
    monkeypatch.setattr(service, "_ouvrir_session", lambda: session_memoire)
    monkeypatch.setattr(service, "_fermer_session", lambda _s: None)
    monkeypatch.setattr(service.fuites_flux, "telecharger_flux_async", _faux_telecharger)

    assert service.lire_si_due(maintenant=NOW) is True
    props = session_memoire.exec(select(FuiteProposition).order_by(FuiteProposition.id)).all()
    assert len(props) == 2
    assert {p.fournisseur_touche for p in props} == {"FournisseurUn ZZ-TEST", "FournisseurDeux ZZ-TEST"}


def test_precision_p1_p2_to_thread_et_empreintes_sha256_sans_url_en_clair(session_memoire: Session, monkeypatch):
    import asyncio

    service.enregistrer_reglages(session_memoire, {"active": True, "intervalle_heures": 1}, acteur="zz-test-it")
    session_memoire.commit()

    entrees_1 = tuple(
        service.fuites_flux.EntreeFlux(
            titre=f"Org Tierce ZZ-TEST {i}",
            niveau="confirmed",
            publie_le=NOW - timedelta(hours=1),
            lien=f"https://frenchbreaches.com/zz-tierce-url-1-{i}",
        )
        for i in range(100)
    )
    entrees_2 = tuple(
        service.fuites_flux.EntreeFlux(
            titre=f"Org Tierce ZZ-TEST B {i}",
            niveau="confirmed",
            publie_le=NOW - timedelta(minutes=30),
            lien=f"https://frenchbreaches.com/zz-tierce-url-2-{i}",
        )
        for i in range(100)
    )
    lectures = [
        service.fuites_flux.LectureFlux(entrees=entrees_1, tronque=False, flux_plein=True),
        service.fuites_flux.LectureFlux(entrees=entrees_2, tronque=False, flux_plein=True),
    ]

    appels_to_thread = []
    orig_to_thread = asyncio.to_thread

    async def _spy_to_thread(fn, *args, **kwargs):
        appels_to_thread.append(getattr(fn, "__name__", str(fn)))
        return await orig_to_thread(fn, *args, **kwargs)

    async def _faux_telecharger(**_kwargs):
        return b"<rss/>"

    monkeypatch.setattr(service, "verrou_unique", _faux_verrou_libre)
    monkeypatch.setattr(service, "_ouvrir_session", lambda: session_memoire)
    monkeypatch.setattr(service, "_fermer_session", lambda _s: None)
    monkeypatch.setattr(service.fuites_flux, "telecharger_flux_async", _faux_telecharger)
    monkeypatch.setattr(service.fuites_flux, "analyser_flux", lambda _o: lectures.pop(0))
    monkeypatch.setattr(asyncio, "to_thread", _spy_to_thread)

    assert service.lire_si_due(maintenant=NOW) is True
    # P1 : analyser_flux et calcul de correspondances executes via asyncio.to_thread
    assert len(appels_to_thread) >= 2

    # P2 : aucune URL tierce en clair dans CLE_ETAT, uniquement des empreintes SHA-256
    brut_etat = appsettings.get(session_memoire, service.CLE_ETAT) or ""
    assert "frenchbreaches.com" not in brut_etat
    assert "zz-tierce-url" not in brut_etat
    etat = json.loads(brut_etat)
    assert len(etat.get("liens_empreintes_precedents", [])) == 100
    assert "liens_precedents" not in etat

    # 2e lecture pleine sans chevauchement d'empreintes SHA-256 -> entrees_manquees=True
    assert service.lire_si_due(maintenant=NOW + timedelta(hours=2)) is True
    vue = service.lister_propositions(session_memoire, maintenant=NOW + timedelta(hours=2))
    assert vue["veille"]["entrees_manquees"] is True
    assert "trou_possible" not in vue["veille"]


# --- Retouches Helium-High-1 (H1..H5) ---

def test_retouche_h1_proposition_purgee_ne_revient_pas_mais_existante_maj(session_memoire: Session, monkeypatch):
    service.enregistrer_reglages(
        session_memoire,
        {
            "active": True,
            "intervalle_heures": 1,
            "conservation_decision_jours": 30,
            "conservation_sans_decision_jours": 90,
        },
        acteur="zz-test-it",
    )
    fourn = service.creer_fournisseur(session_memoire, nom="Ancien ZZ-TEST", alias=[], acteur="zz-test-it")
    session_memoire.commit()

    # Proposition deja existante mais publiee il y a 40 jours (doit quand meme etre mise a jour)
    entree_existante = service.fuites_flux.EntreeFlux(
        titre="Ancien ZZ-TEST - deja presente",
        niveau="confirmed",
        publie_le=NOW - timedelta(days=40),
        lien="https://frenchbreaches.com/zz-test-h1-exist",
    )
    emp_exist = service._empreinte_entree(entree_existante, fourn["id"])
    prop_exist = _creer_proposition(
        session_memoire,
        emp_exist,
        titre="Ancien ZZ-TEST - deja presente",
        niveau="credible",
        confirme=False,
        publie_le=NOW - timedelta(days=40),
        lu_le=NOW - timedelta(days=10),
        fournisseur_touche="Ancien ZZ-TEST",
        lien="https://frenchbreaches.com/zz-test-h1-exist",
        statut="a_valider",
    )

    entree_vieille_purgee = service.fuites_flux.EntreeFlux(
        titre="Ancien ZZ-TEST - article trop vieux",
        niveau="confirmed",
        publie_le=NOW - timedelta(days=31),
        lien="https://frenchbreaches.com/zz-test-h1-old",
    )
    entree_recente = service.fuites_flux.EntreeFlux(
        titre="Ancien ZZ-TEST - article recent",
        niveau="confirmed",
        publie_le=NOW - timedelta(days=5),
        lien="https://frenchbreaches.com/zz-test-h1-new",
    )
    lecture = service.fuites_flux.LectureFlux(
        entrees=(entree_existante, entree_vieille_purgee, entree_recente),
        tronque=False,
        flux_plein=False,
    )

    async def _faux_telecharger(**_kwargs):
        return b"<rss/>"

    monkeypatch.setattr(service, "verrou_unique", _faux_verrou_libre)
    monkeypatch.setattr(service, "_ouvrir_session", lambda: session_memoire)
    monkeypatch.setattr(service, "_fermer_session", lambda _s: None)
    monkeypatch.setattr(service.fuites_flux, "telecharger_flux_async", _faux_telecharger)
    monkeypatch.setattr(service.fuites_flux, "analyser_flux", lambda _o: lecture)

    assert service.lire_si_due(maintenant=NOW) is True

    props = session_memoire.exec(select(FuiteProposition).order_by(FuiteProposition.id)).all()
    titres = {p.titre for p in props}
    assert "Ancien ZZ-TEST - article trop vieux" not in titres
    assert "Ancien ZZ-TEST - article recent" in titres
    relue = session_memoire.get(FuiteProposition, prop_exist.id)
    assert relue is not None
    assert relue.niveau == "confirmed"
    assert relue.confirme is True


def test_retouche_h2_fournisseur_supprime_pendant_telechargement_aucune_proposition(session_memoire: Session, monkeypatch):
    service.enregistrer_reglages(session_memoire, {"active": True, "intervalle_heures": 1}, acteur="zz-test-it")
    f_suppr = service.creer_fournisseur(session_memoire, nom="Supprime ZZ-TEST", alias=[], acteur="zz-test-it")
    f_vivant = service.creer_fournisseur(session_memoire, nom="Vivant ZZ-TEST", alias=[], acteur="zz-test-it")
    session_memoire.commit()

    xml = _xml_rss(
        "<item>"
        "<title>Supprime ZZ-TEST - incident</title>"
        "<category>confirmed</category>"
        "<pubDate>Mon, 28 Dec 2026 09:00:00 +0000</pubDate>"
        "<link>https://frenchbreaches.com/zz-test-h2-suppr</link>"
        "</item>"
        "<item>"
        "<title>Vivant ZZ-TEST - incident</title>"
        "<category>confirmed</category>"
        "<pubDate>Mon, 28 Dec 2026 09:05:00 +0000</pubDate>"
        "<link>https://frenchbreaches.com/zz-test-h2-vivant</link>"
        "</item>"
    )

    async def _faux_telecharger(**_kwargs):
        # Suppression du fournisseur entre _reserver_la_lecture et _enregistrer_resultat
        service.supprimer_fournisseur(session_memoire, f_suppr["id"], acteur="zz-test-it")
        session_memoire.commit()
        return xml

    monkeypatch.setattr(service, "verrou_unique", _faux_verrou_libre)
    monkeypatch.setattr(service, "_ouvrir_session", lambda: session_memoire)
    monkeypatch.setattr(service, "_fermer_session", lambda _s: None)
    monkeypatch.setattr(service.fuites_flux, "telecharger_flux_async", _faux_telecharger)

    assert service.lire_si_due(maintenant=NOW) is True

    props = session_memoire.exec(select(FuiteProposition)).all()
    assert len(props) == 1
    assert props[0].fournisseur_id == f_vivant["id"]
    assert props[0].fournisseur_touche == "Vivant ZZ-TEST"
    assert all(p.fournisseur_id is not None for p in props)


def test_retouche_h3_ecartee_non_confirmee_rouverte_une_seule_fois_avec_audit_propre(session_memoire: Session, monkeypatch):
    compte = _creer_compte(session_memoire)
    service.enregistrer_reglages(session_memoire, {"active": True, "intervalle_heures": 1}, acteur="zz-test-it")
    service.creer_fournisseur(session_memoire, nom="FournisseurSensibleH3 ZZ-TEST", alias=[], acteur="zz-test-it")
    session_memoire.commit()

    xml_non_conf = _xml_rss(
        "<item>"
        "<title>TitreConfidentielH3 ZZ-TEST (via FournisseurSensibleH3 ZZ-TEST)</title>"
        "<category>potential_provider</category>"
        "<pubDate>Mon, 28 Dec 2026 08:00:00 +0000</pubDate>"
        "<link>https://frenchbreaches.com/zz-test-h3</link>"
        "</item>"
    )
    xml_conf = _xml_rss(
        "<item>"
        "<title>TitreConfidentielH3 ZZ-TEST (via FournisseurSensibleH3 ZZ-TEST)</title>"
        "<category>confirmed_provider</category>"
        "<pubDate>Mon, 28 Dec 2026 08:00:00 +0000</pubDate>"
        "<link>https://frenchbreaches.com/zz-test-h3</link>"
        "</item>"
    )
    flux = [xml_non_conf, xml_conf, xml_conf]

    async def _faux_telecharger(**_kwargs):
        return flux.pop(0)

    monkeypatch.setattr(service, "verrou_unique", _faux_verrou_libre)
    monkeypatch.setattr(service, "_ouvrir_session", lambda: session_memoire)
    monkeypatch.setattr(service, "_fermer_session", lambda _s: None)
    monkeypatch.setattr(service.fuites_flux, "telecharger_flux_async", _faux_telecharger)

    # 1. Lecture initiale non confirmee -> ecartee
    assert service.lire_si_due(maintenant=NOW) is True
    prop = session_memoire.exec(select(FuiteProposition)).one()
    service.ecarter_propositions(session_memoire, [prop.id], compte.id, acteur=compte.username, maintenant=NOW)
    session_memoire.commit()

    # 2. Devient confirmed_provider -> rouverte une seule fois avec trace audit systeme sans titre ni fournisseur
    assert service.lire_si_due(maintenant=NOW + timedelta(hours=2)) is True
    prop_relue = session_memoire.get(FuiteProposition, prop.id)
    assert prop_relue.statut == "a_valider"
    assert prop_relue.niveau == "confirmed_provider"
    assert prop_relue.confirme is True
    assert prop_relue.traite_le is None
    assert prop_relue.traite_par_account_id is None

    traces = session_memoire.exec(
        select(AuditLog).where(AuditLog.actor == "systeme", AuditLog.action == "fuites_proposition_reouverte")
    ).all()
    assert len(traces) == 1
    assert "TitreConfidentielH3" not in (traces[0].detail or "")
    assert "FournisseurSensibleH3" not in (traces[0].detail or "")
    assert "TitreConfidentielH3" not in (traces[0].target or "")
    assert "FournisseurSensibleH3" not in (traces[0].target or "")

    # 3. Ecartee a nouveau alors qu'elle est deja confirmee -> ne bouge plus jamais
    service.ecarter_propositions(
        session_memoire, [prop.id], compte.id, acteur=compte.username, maintenant=NOW + timedelta(hours=3)
    )
    session_memoire.commit()
    assert service.lire_si_due(maintenant=NOW + timedelta(hours=5)) is True
    prop_fin = session_memoire.get(FuiteProposition, prop.id)
    assert prop_fin.statut == "ecarte"
    assert prop_fin.traite_le == NOW + timedelta(hours=3)
    assert prop_fin.traite_par_account_id == compte.id


def test_retouche_h5_source_desactivee_pendant_telechargement_rien_ecrit(session_memoire: Session, monkeypatch):
    service.enregistrer_reglages(session_memoire, {"active": True, "intervalle_heures": 1}, acteur="zz-test-it")
    service.creer_fournisseur(session_memoire, nom="DesactiveH5 ZZ-TEST", alias=[], acteur="zz-test-it")
    session_memoire.commit()

    xml = _xml_rss(
        "<item>"
        "<title>DesactiveH5 ZZ-TEST - fuite</title>"
        "<category>confirmed</category>"
        "<pubDate>Mon, 28 Dec 2026 09:00:00 +0000</pubDate>"
        "<link>https://frenchbreaches.com/zz-test-h5-off</link>"
        "</item>"
    )

    async def _faux_telecharger(**_kwargs):
        # Desactivation pendant le telechargement
        service.enregistrer_reglages(session_memoire, {"active": False}, acteur="zz-test-it")
        session_memoire.commit()
        return xml

    monkeypatch.setattr(service, "verrou_unique", _faux_verrou_libre)
    monkeypatch.setattr(service, "_ouvrir_session", lambda: session_memoire)
    monkeypatch.setattr(service, "_fermer_session", lambda _s: None)
    monkeypatch.setattr(service.fuites_flux, "telecharger_flux_async", _faux_telecharger)

    assert service.lire_si_due(maintenant=NOW) is False
    assert session_memoire.exec(select(FuiteProposition)).all() == []
    vue = service.lister_propositions(session_memoire, maintenant=NOW)
    assert vue["veille"]["derniere_lecture"] is None


def test_retouche_h5_proposition_decidee_confirmee_ou_ticket_cree_jamais_rouverte(session_memoire: Session, monkeypatch):
    compte = _creer_compte(session_memoire)
    service.enregistrer_reglages(session_memoire, {"active": True, "intervalle_heures": 1}, acteur="zz-test-it")
    fourn = service.creer_fournisseur(session_memoire, nom="FigeeH5 ZZ-TEST", alias=[], acteur="zz-test-it")
    session_memoire.commit()

    e_ec = service.fuites_flux.EntreeFlux(
        titre="FigeeH5 ZZ-TEST - deja confirmee ecartee",
        niveau="confirmed",
        publie_le=NOW - timedelta(hours=1),
        lien="https://frenchbreaches.com/zz-test-h5-ec",
    )
    e_tk = service.fuites_flux.EntreeFlux(
        titre="FigeeH5 ZZ-TEST - ticket cree",
        niveau="confirmed",
        publie_le=NOW - timedelta(hours=1),
        lien="https://frenchbreaches.com/zz-test-h5-tk",
    )
    p_ec = _creer_proposition(
        session_memoire,
        service._empreinte_entree(e_ec, fourn["id"]),
        titre="FigeeH5 ZZ-TEST - deja confirmee ecartee",
        niveau="confirmed",
        confirme=True,
        publie_le=NOW - timedelta(hours=1),
        lu_le=NOW - timedelta(hours=1),
        fournisseur_touche="FigeeH5 ZZ-TEST",
        lien=e_ec.lien,
        statut="ecarte",
        traite_le=NOW - timedelta(minutes=30),
    )
    p_ec.traite_par_account_id = compte.id
    p_tk = _creer_proposition(
        session_memoire,
        service._empreinte_entree(e_tk, fourn["id"]),
        titre="FigeeH5 ZZ-TEST - ticket cree",
        niveau="credible",
        confirme=False,
        publie_le=NOW - timedelta(hours=1),
        lu_le=NOW - timedelta(hours=1),
        fournisseur_touche="FigeeH5 ZZ-TEST",
        lien=e_tk.lien,
        statut="ticket_cree",
        traite_le=NOW - timedelta(minutes=20),
    )
    p_tk.traite_par_account_id = compte.id
    session_memoire.add(p_ec)
    session_memoire.add(p_tk)
    session_memoire.commit()

    lecture = service.fuites_flux.LectureFlux(entrees=(e_ec, e_tk), tronque=False, flux_plein=False)

    async def _faux_telecharger(**_kwargs):
        return b"<rss/>"

    monkeypatch.setattr(service, "verrou_unique", _faux_verrou_libre)
    monkeypatch.setattr(service, "_ouvrir_session", lambda: session_memoire)
    monkeypatch.setattr(service, "_fermer_session", lambda _s: None)
    monkeypatch.setattr(service.fuites_flux, "telecharger_flux_async", _faux_telecharger)
    monkeypatch.setattr(service.fuites_flux, "analyser_flux", lambda _o: lecture)

    assert service.lire_si_due(maintenant=NOW) is True

    relue_ec = session_memoire.get(FuiteProposition, p_ec.id)
    relue_tk = session_memoire.get(FuiteProposition, p_tk.id)
    assert relue_ec.statut == "ecarte"
    assert relue_ec.traite_le == NOW - timedelta(minutes=30)
    assert relue_ec.traite_par_account_id == compte.id
    assert relue_tk.statut == "ticket_cree"
    assert relue_tk.niveau == "credible"
    assert relue_tk.confirme is False
    assert relue_tk.traite_le == NOW - timedelta(minutes=20)
    assert relue_tk.traite_par_account_id == compte.id




