# Kikan - suivi des actifs et remise de materiel signee
# Copyright (C) 2026 Gabriel Chollet
# Developpe avec l'assistance d'une IA (Claude, Anthropic).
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

"""Tests unitaires du pool de connexions (app/db.py) et du journal d'audit (app/audit.py) : reglages bornes, pool annexe
separe et sans debordement, places de requete (attente sans fil d'execution, 503 a l'expiration, place toujours rendue), audit ecrit dans sa propre transaction (conserve quand la requete est annulee), contrat /v1
(503 et Retry-After). Sans PostgreSQL : SQLite en memoire ; la concurrence reelle est couverte par tests/pool_check.py."""
import os

import pytest
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, create_engine, select

from app import audit as audit_module
from app import db
from app.models import AuditLog


@pytest.mark.parametrize("brut, attendu", [
    (None, 5), ("", 5), ("  ", 5), ("abc", 5), ("7.5", 5),   # absent ou illisible : la valeur par defaut
    ("8", 8), (" 12 ", 12),
    ("0", 1), ("-3", 1), ("1000", 50),                       # borne a [1, 50]
])
def test_entier_env_borne_et_valeur_par_defaut(monkeypatch, brut, attendu):
    if brut is None:
        monkeypatch.delenv("KIKAN_TEST_ENTIER", raising=False)
    else:
        monkeypatch.setenv("KIKAN_TEST_ENTIER", brut)
    assert db.entier_env("KIKAN_TEST_ENTIER", 5, 1, 50) == attendu


def test_valeurs_par_defaut_inchangees():
    """Sans variable d'environnement : 5 + 10 connexions et 30 s d'attente, comme avant ; pool annexe de 3."""
    if any(os.environ.get(v) for v in ("KIKAN_DB_POOL_SIZE", "KIKAN_DB_MAX_OVERFLOW", "KIKAN_DB_POOL_TIMEOUT",
                                       "KIKAN_DB_ANNEXE_POOL_SIZE")):
        pytest.skip("pool regle par l'environnement")
    assert (db.POOL_SIZE, db.POOL_MAX_OVERFLOW, db.POOL_TIMEOUT_SEC, db.ANNEXE_POOL_SIZE) == (5, 10, 30, 3)
    assert db.engine.pool.size() == db.POOL_SIZE
    assert db.engine.pool.timeout() == db.POOL_TIMEOUT_SEC


def test_pool_annexe_separe_et_borne():
    """Le pool annexe ne partage rien avec le pool principal et ne deborde jamais : il reste borne."""
    assert db.engine_annexe is not db.engine
    assert db.engine_annexe.pool is not db.engine.pool
    assert db.engine_annexe.pool.size() == db.ANNEXE_POOL_SIZE
    assert db.engine_annexe.pool._max_overflow == 0


def test_audit_ecrit_sur_le_pool_annexe():
    """Le journal d'audit n'emprunte jamais au pool principal (sinon interblocage quand la requete tient une connexion)."""
    assert audit_module.engine_annexe is db.engine_annexe
    assert not hasattr(audit_module, "engine")


@pytest.fixture
def base_audit(monkeypatch):
    moteur = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    AuditLog.__table__.create(moteur)
    monkeypatch.setattr(audit_module, "engine_annexe", moteur)
    return moteur


def lignes(moteur):
    with Session(moteur) as s:
        return s.exec(select(AuditLog)).all()


def test_audit_ecrit_une_ligne(base_audit):
    audit_module.audit("api:ZZ test", "PUT /v1/users/{id_externe}", status=200, ip="192.0.2.1", detail="cree=1")
    (ligne,) = lignes(base_audit)
    assert (ligne.actor, ligne.action, ligne.status, ligne.detail) == ("api:ZZ test", "PUT /v1/users/{id_externe}", 200, "cree=1")


def test_audit_conserve_si_la_requete_est_annulee(monkeypatch, tmp_path):
    """Refus ou simulation : la transaction de la requete est annulee, la ligne d'audit (transaction propre) reste. Meme base
    pour la requete et le journal : une ligne ecrite dans la transaction de la requete disparaitrait avec elle."""
    moteur = create_engine(f"sqlite:///{tmp_path / 'kikan.db'}")
    AuditLog.__table__.create(moteur)
    monkeypatch.setattr(audit_module, "engine_annexe", moteur)
    with Session(moteur) as requete:
        requete.exec(select(AuditLog)).all()       # la requete a commence sa transaction
        audit_module.audit("api", "PUT /v1/users/{id_externe}", status=403)
        requete.rollback()
    assert [(l.action, l.status) for l in lignes(moteur)] == [("PUT /v1/users/{id_externe}", 403)]


def test_audit_ne_fait_jamais_echouer_la_requete(monkeypatch, caplog):
    """Base du journal indisponible : la requete continue, l'echec est journalise (sans donnee de la requete)."""
    monkeypatch.setattr(audit_module, "engine_annexe", create_engine("sqlite:///:memory:"))   # table absente
    audit_module.audit("api", "PUT /v1/users/{id_externe}", status=500)
    assert "Echec d'ecriture du journal d'audit" in caplog.text


@pytest.fixture
def app_main(monkeypatch):
    """app.main exige une cle de session en production : mode developpement (cle aleatoire) le temps de l'import."""
    monkeypatch.setenv("KIKAN_ENV", "development")
    from app import main
    return main


def test_pool_epuise_renvoie_503_avec_retry_after(app_main, caplog):
    import asyncio
    from types import SimpleNamespace

    from sqlalchemy.exc import TimeoutError as PoolTimeoutError
    from starlette.requests import Request

    requete = Request({"type": "http", "method": "PUT", "path": "/v1/users/alice@example.invalid", "headers": [],
                       "route": SimpleNamespace(path="/v1/users/{id_externe}")})
    reponse = asyncio.run(app_main.pool_timeout_handler(requete, PoolTimeoutError("QueuePool limit reached")))
    assert reponse.status_code == 503
    assert reponse.headers["Retry-After"] == str(app_main.SURCHARGE_RETRY_AFTER_SEC)
    assert b"surcharge" in reponse.body
    # Journal du conteneur : gabarit de la route, jamais le chemin reel (identifiant externe nominatif possible)
    assert "/v1/users/{id_externe}" in caplog.text and "alice" not in caplog.text


def test_handler_503_enregistre_pour_le_timeout_du_pool(app_main):
    from sqlalchemy.exc import TimeoutError as PoolTimeoutError
    assert app_main.app.exception_handlers[PoolTimeoutError] is app_main.pool_timeout_handler


def test_contrat_v1_documente_503_et_429_avec_retry_after(app_main):
    from app.routers.api_v1 import _erreurs
    reponses = _erreurs({404: "Introuvable"})
    assert set(reponses) == {401, 404, 429, 503}
    for code in (429, 503):
        assert "Retry-After" in reponses[code]["headers"]
    assert "headers" not in reponses[401]


def test_places_de_requete_egales_au_pool_principal():
    assert db.PLACES_REQUETES == db.POOL_SIZE + db.POOL_MAX_OVERFLOW


def test_get_session_attend_une_place_puis_expire_et_rend_toujours_sa_place(monkeypatch):
    """Toutes les places prises : la requete suivante attend (dans la boucle d'evenements), puis 503 a l'expiration ; une
    place rendue sert la suivante, et aucune n'est perdue (meme quand la requete leve une exception)."""
    import asyncio

    from sqlalchemy.exc import TimeoutError as PoolTimeoutError

    async def scenario():
        monkeypatch.setattr(db, "_places", asyncio.Semaphore(1))
        monkeypatch.setattr(db, "POOL_TIMEOUT_SEC", 0.2)
        premiere = db.get_session()
        await premiere.__anext__()
        with pytest.raises(PoolTimeoutError):
            await db.get_session().__anext__()
        await premiere.aclose()
        seconde = db.get_session()
        await seconde.__anext__()
        with pytest.raises(RuntimeError):
            await seconde.athrow(RuntimeError("erreur dans la route"))
        assert db._places._value == 1
        troisieme = db.get_session()
        await troisieme.__anext__()
        await troisieme.aclose()
        assert db._places._value == 1

    asyncio.run(scenario())
