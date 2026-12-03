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

"""Tests unitaires deterministes de revoquer_jeton (concurrence, purge bornee, verrous, non-enumeration).

Couvre les defauts de l'issue #374 :
- deux deconnexions simultanees du meme jeton (aucune IntegrityError) ;
- purge concurrente de jetons expires (une seule requete SQL DELETE bornee, zero SAWarning) ;
- ordre canonique des verrous (Account rang 4 -> Confirmation rang 6 -> revoked_tokens feuille) ;
- fermeture automatique des delegations actives sur le jti et absence d'enumeration sur POST /auth/logout.
"""
import datetime
import warnings
from types import SimpleNamespace

import pytest
from fastapi import Response
from sqlalchemy import event
from sqlalchemy.dialects import postgresql
from sqlalchemy.exc import SAWarning
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine, select

from app.models import Account, ApiDelegation, ApiToken, Confirmation, RevokedToken, Role


@pytest.fixture
def auth_mod(monkeypatch):
    monkeypatch.setenv("KIKAN_ENV", "development")
    from app import auth, confirmations
    from app.routers import auth as auth_router
    return auth, confirmations, auth_router


def _creer_base_fichier(tmp_path):
    moteur = create_engine(
        f"sqlite:///{tmp_path / 'revoquer.db'}",
        connect_args={"check_same_thread": False},
    )
    SQLModel.metadata.create_all(
        moteur,
        tables=[
            Account.__table__,
            ApiToken.__table__,
            ApiDelegation.__table__,
            Confirmation.__table__,
            RevokedToken.__table__,
        ],
    )
    return moteur


def _creer_base_memoire():
    moteur = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SQLModel.metadata.create_all(
        moteur,
        tables=[
            Account.__table__,
            ApiToken.__table__,
            ApiDelegation.__table__,
            Confirmation.__table__,
            RevokedToken.__table__,
        ],
    )
    return moteur


def _sql_pg(stmt) -> str:
    return str(stmt.compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}))


def test_revoquer_jeton_concurrence_meme_jti_sans_integrity_error(auth_mod):
    """Cas 1 deterministe : un autre appel insere le meme jti juste avant l'ecriture.

    Avant le correctif, session.get() retourne None puis session.commit() leve IntegrityError.
    Apres le correctif, INSERT ... ON CONFLICT DO NOTHING absorbe le conflit sans erreur.
    """
    auth, _, _ = auth_mod
    moteur = _creer_base_memoire()
    tok = auth.create_access_token("admin", "informatique", epoch=0)
    payload = auth.decoder_jeton(tok)
    jti = payload["jti"]
    expire = (datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)
              + datetime.timedelta(hours=1)).isoformat(" ")
    injecte = {"fait": False}

    def inserer_concurrent(_conn, cursor, statement, _parameters, _context, _executemany):
        # Declenche l'insertion concurrente juste avant l'INSERT (apres un eventuel session.get()).
        if injecte["fait"]:
            return
        if "insert into revoked_tokens" in statement.lower():
            injecte["fait"] = True
            cursor.execute("INSERT INTO revoked_tokens (jti, expire_le) VALUES (?, ?)", (jti, expire))

    event.listen(moteur, "before_cursor_execute", inserer_concurrent)
    try:
        with Session(moteur) as s:
            auth.revoquer_jeton(s, tok)
    finally:
        event.remove(moteur, "before_cursor_execute", inserer_concurrent)

    assert injecte["fait"] is True
    with Session(moteur) as s:
        lignes = s.exec(select(RevokedToken).where(RevokedToken.jti == jti)).all()
    assert len(lignes) == 1


def test_revoquer_jeton_purge_concurrente_une_requete_sans_avertissement(auth_mod, tmp_path):
    """Cas 2 deterministe : deux deconnexions de jetons differents pendant la purge d'expires.

    Avant le correctif, la purge ORM ligne par ligne charge les lignes expirees et emet N DELETE ;
    si un autre appel supprime entre-temps une ligne expiree, SQLAlchemy emet SAWarning.
    Apres le correctif : une seule requete SQL DELETE, zero SELECT ORM de purge, zero SAWarning.
    """
    auth, _, _ = auth_mod
    moteur = _creer_base_fichier(tmp_path)
    now = datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)
    exp_jtis = [f"zz-exp-{i}" for i in range(4)]
    with Session(moteur) as s:
        for i, ej in enumerate(exp_jtis):
            s.add(RevokedToken(jti=ej, expire_le=now - datetime.timedelta(minutes=10 + i)))
        s.add(RevokedToken(jti="zz-actif-1", expire_le=now + datetime.timedelta(hours=2)))
        s.commit()

    tok_a = auth.create_access_token("admin", "informatique", epoch=0)
    tok_b = auth.create_access_token("admin", "informatique", epoch=0)
    jti_a = auth.decoder_jeton(tok_a)["jti"]
    jti_b = auth.decoder_jeton(tok_b)["jti"]

    requetes_delete = []
    purge_concurrente = {"fait": False}

    def espion(_conn, _cursor, statement, _parameters, _context, _executemany):
        sql = statement.lower()
        if "delete from revoked_tokens" in sql:
            requetes_delete.append(statement)
            if not purge_concurrente["fait"]:
                purge_concurrente["fait"] = True
                # Une seconde deconnexion purge les expires en parallele juste avant ce DELETE.
                with Session(moteur) as s_autre:
                    auth.revoquer_jeton(s_autre, tok_b)

    event.listen(moteur, "before_cursor_execute", espion)
    try:
        with warnings.catch_warnings(record=True) as avertissements:
            warnings.simplefilter("always", SAWarning)
            with Session(moteur) as s:
                auth.revoquer_jeton(s, tok_a)
    finally:
        event.remove(moteur, "before_cursor_execute", espion)

    sa_warnings = [str(w.message) for w in avertissements if issubclass(w.category, SAWarning)]
    assert sa_warnings == [], f"Avertissements SQLAlchemy inattendus : {sa_warnings}"
    # 1 DELETE par appel de revoquer_jeton (tok_a + tok_b = 2 DELETE au total, jamais 4+ DELETE ORM).
    assert len(requetes_delete) == 2, f"Attendu 2 requetes DELETE SQL (1 par appel), eu {len(requetes_delete)}"

    with Session(moteur) as s:
        restants = {r.jti for r in s.exec(select(RevokedToken)).all()}
    assert not (set(exp_jtis) & restants)
    assert {"zz-actif-1", jti_a, jti_b}.issubset(restants)


def test_revoquer_jeton_purge_bornee_par_lot(auth_mod):
    """La purge des jetons expires est bornee par lot et supprime d'abord les plus anciens."""
    auth, _, _ = auth_mod
    moteur = _creer_base_memoire()
    now = datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)
    with Session(moteur) as s:
        for i in range(12):
            s.add(RevokedToken(jti=f"zz-lot-{i:02d}", expire_le=now - datetime.timedelta(minutes=100 - i)))
        s.add(RevokedToken(jti="zz-futur", expire_le=now + datetime.timedelta(hours=1)))
        s.commit()

    tok = auth.create_access_token("admin", "informatique", epoch=0)
    with Session(moteur) as s:
        auth.revoquer_jeton(s, tok, lot_purge=5)
    with Session(moteur) as s:
        expires_restants = [r.jti for r in s.exec(select(RevokedToken).where(RevokedToken.jti.like("zz-lot-%"))).all()]
        assert len(expires_restants) == 7
        # Les 5 plus anciens (00..04) ont ete purges en priorite.
        assert all(f"zz-lot-{i:02d}" not in expires_restants for i in range(5))
        assert s.get(RevokedToken, "zz-futur") is not None


def test_revoquer_jeton_ferme_delegation_active_et_idempotence(auth_mod):
    """La revocation d'un jeton ferme la delegation liee, annule ses confirmations et reste idempotente."""
    auth, confirmations, _ = auth_mod
    moteur = _creer_base_memoire()
    tok = auth.create_access_token("admin", "informatique", epoch=0)
    jti = auth.decoder_jeton(tok)["jti"]
    now = datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)

    with Session(moteur) as s:
        acc = Account(username="admin", role=Role.informatique, actif=True, hashed_password="x",
                      token_epoch=0, portee_globale=True)
        s.add(acc)
        api_tok = ApiToken(nom="Assistant", prefixe="kik_t", token_hash="h" * 64, source="test",
                           droits="users_ecriture", portee_globale=True, confirmation_requise=True,
                           roles_delegants="informatique",
                           expire_le=datetime.date.today() + datetime.timedelta(days=10), actif=True)
        s.add(api_tok)
        s.flush()
        deleg = ApiDelegation(secret_hash="s", token_id=api_tok.id, account_id=acc.id, jti=jti,
                              token_epoch=0, cree_le=now, expire_le=now + datetime.timedelta(minutes=20))
        s.add(deleg)
        s.flush()
        conf = Confirmation(id="c" * 32, token_id=api_tok.id, delegation_id=deleg.id, account_id=acc.id,
                            jti=jti, operation="users.creer", cible="sal-1", contenu={"nom": "FICTIF"},
                            empreinte="e" * 64, version_contrat="1.33.0", resultat="modifie",
                            statut="en_attente", cree_le=now, expire_le=now + datetime.timedelta(minutes=5))
        s.add(conf)
        s.commit()
        deleg_id = deleg.id

    audits = []
    old_audit = confirmations.audit
    confirmations.audit = lambda *a, **kw: audits.append((a, kw))
    try:
        with Session(moteur) as s:
            auth.revoquer_jeton(s, tok)
        with Session(moteur) as s:
            auth.revoquer_jeton(s, tok)
    finally:
        confirmations.audit = old_audit

    with Session(moteur) as s:
        d = s.get(ApiDelegation, deleg_id)
        c = s.get(Confirmation, "c" * 32)
        rt = s.get(RevokedToken, jti)
    assert rt is not None
    assert d.terminee_le is not None
    assert c.statut == "annulee" and c.motif == "session_fermee" and c.contenu is None
    assert [a[1] for a, _ in audits] == ["confirmation_annulee", "delegation_terminee"]


def test_revoquer_jeton_sql_postgresql_et_ordre_verrous(auth_mod):
    """Verifie l'ordre des verrous et la forme SQL PostgreSQL : Account -> Confirmation -> revoked_tokens feuille."""
    auth, _, _ = auth_mod
    tok = auth.create_access_token("admin", "informatique", epoch=0)
    jti = auth.decoder_jeton(tok)["jti"]
    now = datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)
    deleg = ApiDelegation(id=7, secret_hash="s", token_id=5, account_id=10, jti=jti, token_epoch=0,
                          cree_le=now, expire_le=now + datetime.timedelta(minutes=20))
    journal = []

    class _Res:
        def __init__(self, items):
            self._items = items

        def all(self):
            return list(self._items)

        def scalars(self):
            return self

    class _NoAutoflush:
        def __enter__(self):
            return None

        def __exit__(self, *_a):
            return False

    class _SessionEspion:
        info = {}
        no_autoflush = _NoAutoflush()

        def execute(self, stmt, _params=None):
            return self.exec(stmt)

        def exec(self, stmt):
            sql = _sql_pg(stmt)
            journal.append(sql)
            if "FROM api_delegations" in sql:
                return _Res([deleg])
            if "FROM accounts" in sql:
                return _Res([10])
            if "FROM confirmations" in sql:
                return _Res([])
            return _Res([])

        def add(self, _obj):
            pass

        def commit(self):
            journal.append("COMMIT")

    auth.revoquer_jeton(_SessionEspion(), tok)

    # Aucun verrou global / consultatif.
    assert not any("pg_advisory" in s for s in journal)
    idx_account = next(i for i, s in enumerate(journal) if "FROM accounts" in s and "FOR UPDATE" in s)
    idx_conf = next(i for i, s in enumerate(journal) if "FROM confirmations" in s and "FOR UPDATE" in s)
    idx_del = next(i for i, s in enumerate(journal) if "DELETE FROM revoked_tokens" in s)
    idx_ins = next(i for i, s in enumerate(journal) if "INSERT INTO revoked_tokens" in s)
    # Ordre canonique : Account (rang 4) -> Confirmation (rang 6) -> revoked_tokens (table feuille).
    assert idx_account < idx_conf < idx_del < idx_ins
    assert "ORDER BY accounts.id" in journal[idx_account]
    assert "ORDER BY confirmations.id" in journal[idx_conf]
    assert "FOR UPDATE SKIP LOCKED" in journal[idx_del] and "LIMIT" in journal[idx_del]
    assert "ON CONFLICT (jti) DO NOTHING" in journal[idx_ins]


def test_logout_reponse_uniforme_sans_enumeration(auth_mod):
    """POST /auth/logout efface le cookie de maniere identique pour jeton valide, deja revoque, invalide ou absent."""
    auth, _, auth_router = auth_mod
    moteur = _creer_base_memoire()
    tok = auth.create_access_token("admin", "informatique", epoch=0)

    def appeler(cookie_val):
        req = SimpleNamespace(cookies={auth.SESSION_COOKIE: cookie_val} if cookie_val is not None else {}, headers={})
        resp = Response(status_code=204)
        with Session(moteur) as s:
            auth_router.logout(req, resp, cred=None, session=s)
        set_cookies = [v.decode() for k, v in resp.raw_headers if k.lower() == b"set-cookie"]
        return resp.status_code, set_cookies

    r_valide = appeler(tok)
    r_deja = appeler(tok)
    r_invalide = appeler("pas-un-jeton")
    r_absent = appeler(None)

    for status, cookies in (r_valide, r_deja, r_invalide, r_absent):
        assert status == 204
        assert len(cookies) == 1
        c = cookies[0].lower()
        assert "kikan_session=\"\"" in c or "kikan_session=;" in c
        assert "max-age=0" in c and "httponly" in c and "samesite=strict" in c and "path=/api" in c
    # Meme structure d'en-tete (hors seconde courante de Expires).
    def normaliser(sc):
        return [p.strip().lower() for p in sc.split(";") if not p.strip().lower().startswith("expires=")]

    ref = normaliser(r_valide[1][0])
    assert normaliser(r_deja[1][0]) == ref
    assert normaliser(r_invalide[1][0]) == ref
    assert normaliser(r_absent[1][0]) == ref


def test_revoquer_jeton_sans_jeton_valide_ne_touche_pas_la_base(auth_mod):
    """La route est publique : un jeton absent, invalide ou expire ne declenche ni purge ni ecriture ni commit."""
    auth, _, _ = auth_mod

    class _SessionInterdite:
        def __getattr__(self, nom):
            raise AssertionError(f"acces a la base interdit ({nom})")

    valide = auth.create_access_token("admin", "informatique", epoch=0)
    import jwt as _jwt
    forge = _jwt.encode({"sub": "admin", "jti": "j", "exp": 1}, "x" * 32, algorithm="HS256")
    for jeton in (None, "", "pas-un-jeton", forge, valide[:-3] + "xyz"):
        auth.revoquer_jeton(_SessionInterdite(), jeton)


def _appeler_logout(auth, auth_router, moteur, tok):
    req = SimpleNamespace(cookies={auth.SESSION_COOKIE: tok}, headers={})
    resp = Response(status_code=204)
    with Session(moteur) as s:
        retour = auth_router.logout(req, resp, cred=None, session=s)
    return retour, resp


def test_logout_rejoue_une_erreur_de_base_puis_repond_204(auth_mod, monkeypatch):
    """Un interblocage detecte (40P01) ou un delai de verrou est rejoue une fois : 204 et cookie efface."""
    from sqlalchemy.exc import OperationalError
    auth, _, auth_router = auth_mod
    moteur = _creer_base_memoire()
    tok = auth.create_access_token("admin", "informatique", epoch=0)
    vrai = auth_router.revoquer_jeton
    appels = []

    def une_erreur_puis_reel(session, token):
        appels.append(token)
        if len(appels) == 1:
            raise OperationalError("DELETE", {}, Exception("deadlock detected"))
        vrai(session, token)

    monkeypatch.setattr(auth_router, "revoquer_jeton", une_erreur_puis_reel)
    retour, resp = _appeler_logout(auth, auth_router, moteur, tok)
    assert retour is None and resp.status_code == 204 and len(appels) == 2
    assert any(k.lower() == b"set-cookie" for k, _ in resp.raw_headers)
    with Session(moteur) as s:
        assert s.get(RevokedToken, auth.decoder_jeton(tok)["jti"]) is not None


def test_logout_erreur_de_base_persistante_503_avec_cookie_efface(auth_mod, monkeypatch):
    """Si la base echoue deux fois : reponse neutre 503 (pas de 500 brut) et cookie quand meme efface."""
    from sqlalchemy.exc import OperationalError
    auth, _, auth_router = auth_mod
    moteur = _creer_base_memoire()
    tok = auth.create_access_token("admin", "informatique", epoch=0)

    def toujours_en_erreur(_session, _token):
        raise OperationalError("DELETE", {}, Exception("lock timeout"))

    monkeypatch.setattr(auth_router, "revoquer_jeton", toujours_en_erreur)
    retour, _ = _appeler_logout(auth, auth_router, moteur, tok)
    assert retour.status_code == 503
    cookies = [v.decode().lower() for k, v in retour.raw_headers if k.lower() == b"set-cookie"]
    assert len(cookies) == 1 and "max-age=0" in cookies[0] and "httponly" in cookies[0]
    assert b"lock timeout" not in retour.body
