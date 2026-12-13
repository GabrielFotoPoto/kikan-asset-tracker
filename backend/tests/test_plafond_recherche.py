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

"""Lot 3a : plafond de recherches par compte (criteres C1 a C7 et C9 cote serveur). Fichier ASCII.

Le compteur est unique par compte et partage par les 5 routes de recherche de l'interface ; les imports ne le touchent pas."""
import asyncio
import json
import os
import secrets
import sys
import threading
from types import SimpleNamespace

os.environ.setdefault("KIKAN_SECRET_KEY", secrets.token_urlsafe(48))

import pytest  # noqa: E402
from fastapi import HTTPException  # noqa: E402

from app import anti_flood, plafond_recherche as pr  # noqa: E402
from app.codes_erreurs import code_pour_message  # noqa: E402

AGENT = SimpleNamespace(id=11, role="informatique")
RH = SimpleNamespace(id=12, role="rh")
ROUTES_PLAFONNEES = {
    ("POST", "/palette"),
    ("POST", "/tickets/recherche"),
    ("POST", "/revues/{revue_id}/lignes/recherche"),
    ("GET", "/assets/catalogue/marques"),
    ("GET", "/assets/catalogue/modeles"),
}


class Horloge:
    def __init__(self):
        self.t = 100000.0


@pytest.fixture(autouse=True)
def etat_propre(monkeypatch):
    horloge = Horloge()
    monkeypatch.setattr(pr, "_maintenant", lambda: horloge.t)
    monkeypatch.delenv("KIKAN_RECHERCHES_MAX_PAR_MINUTE", raising=False)
    monkeypatch.delenv("KIKAN_RECHERCHES_MAX_PAR_HEURE", raising=False)
    journal = []
    monkeypatch.setattr(anti_flood, "audit", lambda acteur, action, **kw: journal.append((acteur, action, kw)))
    anti_flood._TRACES.clear()
    pr.reinitialiser()
    yield SimpleNamespace(horloge=horloge, journal=journal)
    pr.reinitialiser()
    anti_flood._TRACES.clear()


def _refus(compte):
    with pytest.raises(HTTPException) as exc:
        pr.plafond_recherche(compte)
    return exc.value


def test_c1_trois_cents_recherches_en_une_minute_passent_toutes():
    for _ in range(300):
        pr.plafond_recherche(AGENT)


def test_c2_la_301e_recherche_est_refusee_429_avec_retry_after(etat_propre):
    for _ in range(300):
        pr.plafond_recherche(AGENT)
    refus = _refus(AGENT)
    assert refus.status_code == 429
    assert int(refus.headers["Retry-After"]) > 0


def test_c3_le_plafond_d_un_compte_ne_touche_pas_un_autre():
    for _ in range(300):
        pr.plafond_recherche(AGENT)
    _refus(AGENT)
    pr.plafond_recherche(RH)


def test_c4_la_fenetre_ecoulee_rend_la_main(etat_propre):
    for _ in range(300):
        pr.plafond_recherche(AGENT)
    _refus(AGENT)
    etat_propre.horloge.t += 61
    pr.plafond_recherche(AGENT)


def test_plafond_horaire_3000_puis_retry_after_long(etat_propre):
    for i in range(3000):
        etat_propre.horloge.t += 1.0  # 1 recherche par seconde : jamais 300 par minute
        pr.plafond_recherche(AGENT)
    etat_propre.horloge.t += 1.0
    refus = _refus(AGENT)
    assert refus.status_code == 429
    assert int(refus.headers["Retry-After"]) > 60


def test_reglages_par_variable_et_zero_desactive(monkeypatch):
    monkeypatch.setenv("KIKAN_RECHERCHES_MAX_PAR_MINUTE", "2")
    pr.plafond_recherche(AGENT)
    pr.plafond_recherche(AGENT)
    assert _refus(AGENT).status_code == 429
    monkeypatch.setenv("KIKAN_RECHERCHES_MAX_PAR_MINUTE", "0")
    monkeypatch.setenv("KIKAN_RECHERCHES_MAX_PAR_HEURE", "0")
    for _ in range(500):
        pr.plafond_recherche(AGENT)


def test_reglage_invalide_retombe_sur_le_defaut(monkeypatch):
    monkeypatch.setenv("KIKAN_RECHERCHES_MAX_PAR_MINUTE", "beaucoup")
    assert anti_flood.reglage("recherches_minute") == 300
    assert anti_flood.reglage("recherches_heure") == 3000


def test_c6_le_corps_du_refus_est_constant_et_a_un_code_stable():
    for _ in range(300):
        pr.plafond_recherche(AGENT)
    refus = _refus(AGENT)
    assert refus.detail == pr.TROP_DE_RECHERCHES
    assert "DEMO-0001" not in str(refus.detail)
    assert code_pour_message(pr.TROP_DE_RECHERCHES) == "recherches_trop_nombreuses"


def _lignes_journal(etat):
    return [j for j in etat.journal if j[1] == "recherche_plafond"]


def test_c7_une_ligne_de_journal_par_heure_et_par_compte_sans_terme(etat_propre):
    for compte in (AGENT, RH):
        for _ in range(300):
            pr.plafond_recherche(compte)
        for _ in range(5):
            _refus(compte)
    lignes = _lignes_journal(etat_propre)
    assert sorted(l[2]["target"] for l in lignes) == ["compte#11", "compte#12"]
    assert "DEMO" not in str(lignes)
    etat_propre.horloge.t += 3601  # monotonic de tracer_plafond : on rejoue apres une heure
    for cible in ("compte#11", "compte#12"):
        anti_flood._TRACES[("recherche_plafond", cible)] = (anti_flood._TRACES[("recherche_plafond", cible)][0] - 3601, 0)
    for compte in (AGENT, RH):
        for _ in range(300):
            pr.plafond_recherche(compte)
        _refus(compte)
    assert len(_lignes_journal(etat_propre)) == 4


def test_concurrence_jamais_plus_que_le_seuil_d_appels_acceptes(monkeypatch):
    """Verifier et compter sont une seule operation : N appels simultanes au seuil n'en laissent passer que `seuil`."""
    monkeypatch.setenv("KIKAN_RECHERCHES_MAX_PAR_MINUTE", "20")
    ancien = sys.getswitchinterval()
    sys.setswitchinterval(1e-6)
    try:
        for _ in range(5):
            pr.reinitialiser()
            barriere = threading.Barrier(120)
            acceptes, refuses = [], []

            def appel():
                barriere.wait()
                try:
                    pr.plafond_recherche(AGENT)
                    acceptes.append(1)
                except HTTPException:
                    refuses.append(1)

            fils = [threading.Thread(target=appel) for _ in range(120)]
            for f in fils:
                f.start()
            for f in fils:
                f.join()
            assert len(acceptes) == 20 and len(refuses) == 100
    finally:
        sys.setswitchinterval(ancien)


def test_memoire_bornee_les_comptes_inactifs_sont_purges(etat_propre):
    for ident in range(200):
        pr.plafond_recherche(SimpleNamespace(id=1000 + ident, role="informatique"))
    assert pr.nombre_comptes_suivis() == 200
    etat_propre.horloge.t += 3601  # au-dela de la fenetre d'une heure
    pr.plafond_recherche(AGENT)
    assert pr.nombre_comptes_suivis() == 1


def test_aucun_compteur_global_une_seule_entree_par_compte():
    for compte in (AGENT, RH):
        pr.plafond_recherche(compte)
    assert pr.nombre_comptes_suivis() == 2


# --- Comportement de bout en bout (application reelle, base en memoire) ---

@pytest.fixture
def client_asgi():
    from sqlalchemy.pool import StaticPool
    from sqlmodel import Session, SQLModel, create_engine
    from app.auth import get_current_account
    from app.db import get_session
    from app.main import app
    from app.models import Account

    moteur = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    SQLModel.metadata.create_all(moteur)
    comptes = {}

    def session():
        with Session(moteur) as ses:
            yield ses

    def compte_courant():
        return comptes["courant"]

    app.dependency_overrides[get_session] = session
    app.dependency_overrides[get_current_account] = compte_courant

    def appeler(compte_role, ident, methode, chemin, corps=None):
        comptes["courant"] = Account(id=ident, username=f"demo{ident}", role=compte_role, actif=True)
        return _appeler_asgi(app, methode, chemin, corps)

    yield appeler
    app.dependency_overrides.pop(get_session, None)
    app.dependency_overrides.pop(get_current_account, None)


def _appeler_asgi(app, methode, chemin, corps=None):
    brut = json.dumps(corps).encode() if corps is not None else b""
    chemin_seul, _, requete = chemin.partition("?")
    scope = {"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": methode, "scheme": "http",
             "path": chemin_seul, "raw_path": chemin_seul.encode(), "query_string": requete.encode(),
             "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(brut)).encode())],
             "server": ("testserver", 80), "client": ("127.0.0.1", 12345)}
    reponse = {"statut": 0, "corps": []}

    async def receive():
        return {"type": "http.request", "body": brut, "more_body": False}

    async def send(message):
        if message["type"] == "http.response.start":
            reponse["statut"] = message["status"]
        elif message["type"] == "http.response.body":
            reponse["corps"].append(message.get("body", b""))

    asyncio.run(app(scope, receive, send))
    return reponse["statut"], b"".join(reponse["corps"])


def _saturer(ident):
    compte = SimpleNamespace(id=ident, role="rh")
    for _ in range(300):
        pr.plafond_recherche(compte)


ROUTES_A_CONTROLE_DE_ROLE = [
    ("POST", "/palette", {"q": "demo", "limit": 5}),
    ("POST", "/tickets/recherche", {"q": "demo"}),
]


@pytest.mark.parametrize("methode,chemin,corps", ROUTES_A_CONTROLE_DE_ROLE)
def test_c5_compte_sans_droit_au_plafond_recoit_son_refus_de_role_jamais_429(client_asgi, methode, chemin, corps):
    _saturer(77)
    statut, _ = client_asgi("demandeur", 77, methode, chemin, corps)
    assert statut in (403, 404)


def test_c5_la_route_de_ligne_de_revue_hors_perimetre_donne_404_pas_429(client_asgi):
    """Le plafond s'applique apres la verification de portee : revue inexistante ou hors perimetre = 404 meme au plafond."""
    _saturer(78)
    statut, _ = client_asgi("informatique", 78, "POST", "/revues/999999/lignes/recherche", {"q": "demo"})
    assert statut == 404


def test_c5_revue_existante_hors_du_perimetre_du_compte_donne_404_pas_429(client_asgi):
    """Revue EXISTANTE mais sans ligne dans la portee d'un compte non global au plafond : 404, jamais 429."""
    from app.models import RevueAcces
    from app.db import get_session
    from app.main import app
    ses = next(app.dependency_overrides[get_session]())
    ses.add(RevueAcces(id=6, titre="DEMO revue hors portee"))
    ses.commit()
    _saturer(81)
    statut, _ = client_asgi("demandeur", 81, "POST", "/revues/6/lignes/recherche", {"q": "demo"})
    assert statut == 404


def test_la_route_de_ligne_de_revue_dans_le_perimetre_est_bien_plafonnee(client_asgi):
    from app.models import RevueAcces
    from app.db import get_session
    from app.main import app
    ses = next(app.dependency_overrides[get_session]())
    ses.add(RevueAcces(id=5, titre="DEMO revue"))
    ses.commit()
    _saturer(79)
    statut, _ = client_asgi("informatique", 79, "POST", "/revues/5/lignes/recherche", {"q": "demo"})
    assert statut == 429


def test_les_routes_catalogue_n_ont_pas_de_garde_de_role_mais_restent_plafonnees(client_asgi):
    """Pas de garde de role sur le catalogue (donnees du perimetre du compte) : un compte au plafond recoit 429."""
    _saturer(80)
    for chemin in ("/assets/catalogue/marques?q=de", "/assets/catalogue/modeles?q=de"):
        statut, _ = client_asgi("lecture", 80, "GET", chemin)
        assert statut == 429, chemin


def _routes_de(app):
    """Routes effectives (FastAPI recent : les routeurs inclus exposent leurs contextes de route)."""
    for route in app.routes:
        contextes = route.effective_route_contexts() if hasattr(route, "effective_route_contexts") else [route]
        for ctx in contextes:
            for methode in getattr(ctx, "methods", None) or ():
                yield methode, ctx


def _appels(dependant):
    for sous in dependant.dependencies:
        yield sous.call
        yield from _appels(sous)


def test_seules_les_cinq_routes_de_recherche_portent_le_plafond():
    """C9 : aucune route d'import (GLPI, CSV, XLSX, /v1) ne passe par le compteur."""
    from app.main import app
    portent = {(m, r.path) for m, r in _routes_de(app) if pr.plafond_recherche in set(_appels(r.dependant))}
    # la route de lignes de revue appelle appliquer_plafond apres la portee (couverte par les tests de comportement)
    assert portent == ROUTES_PLAFONNEES - {("POST", "/revues/{revue_id}/lignes/recherche")}
