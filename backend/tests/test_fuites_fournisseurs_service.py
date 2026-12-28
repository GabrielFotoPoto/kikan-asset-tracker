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
        json.dumps({"trou_detecte_le": (NOW - timedelta(days=3)).isoformat(), "ignores": 12}),
    )
    session_memoire.commit()

    vue = service.lister_propositions(session_memoire, statut="a_valider", maintenant=NOW)
    assert vue["total"] == 2
    assert vue["compteurs"]["a_valider"] == 2
    assert vue["veille"]["entrees_manquees"] is True
    assert vue["veille"]["ignores"] == 12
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
    # La 2e (ecarte) n'est PAS rouverte
    assert props2[1].statut == "ecarte"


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
    assert vue["veille"]["trou_possible"] is True
    assert vue["veille"]["entrees_manquees"] is True
    assert vue["veille"]["ignorees"] == 3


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


