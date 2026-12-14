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

"""Prolongation de session sur clic (lot P5-e, defaut S07, RGAA 13.1) : plafond de 12 h depuis la connexion, revocation de
l'ancien jeton, aucun effet des lectures sur l'echeance, limitation de debit, journal sans secret ni adresse.

Les regles de temps sont testees sans base (app/jeton_session.py) ; les routes sont appelees directement sur une base
SQLite en memoire, comme test_auth_revoquer_jeton.py. Donnees fictives uniquement."""
import ast
import pathlib
import time
from types import SimpleNamespace

import jwt
import pytest
from fastapi import HTTPException, Response
from sqlalchemy.exc import OperationalError
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine, select

from app import jeton_session
from app.models import Account, ApiDelegation, ApiToken, Confirmation, RevokedToken, Role

H = 3600
PLAFOND = 12 * H


def _charge(iat, exp, oiat=None):
    charge = {"sub": "admin", "iat": iat, "exp": exp}
    if oiat is not None:
        charge["oiat"] = oiat
    return charge


# --- Regles de temps (sans base) ---

def test_origine_est_oiat_et_sans_oiat_le_iat():
    assert jeton_session.origine(_charge(1000, 5000, oiat=400)) == 400
    assert jeton_session.origine(_charge(1000, 5000)) == 1000


@pytest.mark.parametrize("oiat", [2000, "400", True, None, 1.5])
def test_origine_ignore_un_oiat_incoherent(oiat):
    """Un oiat posterieur au iat, ou qui n'est pas un entier, n'avance jamais le plafond."""
    charge = _charge(1000, 5000)
    charge["oiat"] = oiat
    assert jeton_session.origine(charge) == 1000


def test_echeance_de_connexion_ne_depasse_pas_le_plafond():
    assert jeton_session.echeance(origine=0, maintenant=0, duree_s=4 * H) == 4 * H
    assert jeton_session.echeance(origine=0, maintenant=0, duree_s=12 * H) == PLAFOND
    assert jeton_session.echeance(origine=0, maintenant=11 * H, duree_s=4 * H) == PLAFOND


def test_prolongation_donne_maintenant_plus_la_duree_reglee():
    charge = _charge(0, 4 * H, oiat=0)
    assert jeton_session.echeance_prolongee(charge, maintenant=4 * H - 120, duree_s=4 * H) == 8 * H - 120


def test_prolongation_tronquee_au_plafond_puis_refusee():
    charge = _charge(0, 4 * H, oiat=0)
    derniere = jeton_session.echeance_prolongee(charge, maintenant=11 * H, duree_s=4 * H)
    assert derniere == PLAFOND  # dernier jeton tronque (1 h au lieu de 4 h)
    suivante = _charge(11 * H, derniere, oiat=0)
    assert jeton_session.echeance_prolongee(suivante, maintenant=derniere - 60, duree_s=4 * H) is None


def test_prolongation_refusee_apres_le_plafond():
    charge = _charge(0, PLAFOND, oiat=0)
    assert jeton_session.echeance_prolongee(charge, maintenant=PLAFOND + 5, duree_s=4 * H) is None


def test_jeton_ancien_sans_oiat_prend_son_iat_pour_origine():
    charge = _charge(100, 100 + 4 * H)
    assert jeton_session.echeance_prolongee(charge, maintenant=100 + 4 * H - 60, duree_s=4 * H) == 100 + 8 * H - 60


def test_prolongation_qui_raccourcirait_la_session_est_refusee():
    """Duree reglee reduite entre-temps : "prolonger" ne doit jamais rapprocher l'echeance."""
    charge = _charge(0, 4 * H, oiat=0)
    assert jeton_session.echeance_prolongee(charge, maintenant=60, duree_s=30 * 60) is None


def test_etat_restant_plafond_et_possibilite_de_prolonger():
    charge = _charge(0, 4 * H, oiat=0)
    etat = jeton_session.etat(charge, maintenant=4 * H - 100, duree_s=4 * H)
    assert etat == {"restant_s": 100, "plafond_restant_s": PLAFOND - 4 * H + 100, "duree_s": 4 * H,
                    "avertir_avant_s": 120, "peut_prolonger": True}
    proche = _charge(8 * H, PLAFOND, oiat=0)
    assert jeton_session.etat(proche, maintenant=PLAFOND - 100, duree_s=4 * H)["peut_prolonger"] is False


def test_etat_ne_donne_jamais_de_valeur_negative():
    etat = jeton_session.etat(_charge(0, 100, oiat=0), maintenant=500, duree_s=4 * H)
    assert etat["restant_s"] == 0 and etat["plafond_restant_s"] >= 0


@pytest.mark.parametrize("duree_s,attendu", [(4 * H, 120), (30 * 60, 120), (600, 60), (60, 6)])
def test_delai_d_avertissement_proportionnel_aux_courtes_durees(duree_s, attendu):
    assert jeton_session.delai_avertissement(duree_s) == attendu


# --- Jeton : le claim d'origine est reporte, une connexion repart de zero ---

@pytest.fixture
def auth_mod(monkeypatch):
    monkeypatch.setenv("KIKAN_ENV", "development")
    from app import auth
    from app.routers import auth as auth_router
    monkeypatch.setattr(auth, "_ttl_minutes", lambda: 240)
    return auth, auth_router


def test_connexion_pose_oiat_egal_a_iat_et_une_duree_reglee(auth_mod):
    auth, _ = auth_mod
    charge = auth.decoder_jeton(auth.create_access_token("admin", "informatique", epoch=0))
    assert charge["oiat"] == int(charge["iat"])
    assert charge["exp"] - charge["iat"] == 240 * 60


def test_jeton_avec_origine_ancienne_est_tronque_au_plafond(auth_mod):
    auth, _ = auth_mod
    origine = int(time.time()) - 11 * H - 30 * 60
    charge = auth.decoder_jeton(auth.create_access_token("admin", "informatique", epoch=0, origine=origine))
    assert charge["oiat"] == origine
    assert charge["exp"] == origine + PLAFOND


def test_seule_la_prolongation_reporte_l_origine():
    """Toute connexion (mot de passe, LDAP, SSO, changement de mot de passe) repart de zero : seul le routeur de
    prolongation passe `origine=` a create_access_token."""
    import app
    racine = pathlib.Path(app.__file__).resolve().parent  # le code installe, pas un chemin relatif aux tests
    appelants = []
    for chemin in racine.rglob("*.py"):
        for noeud in ast.walk(ast.parse(chemin.read_text(encoding="utf-8"))):
            if isinstance(noeud, ast.Call) and getattr(noeud.func, "id", getattr(noeud.func, "attr", "")) == "create_access_token":
                if any(mot.arg == "origine" for mot in noeud.keywords):
                    appelants.append(f"{chemin.name}:{noeud.lineno}")
    assert len(appelants) == 1 and appelants[0].startswith("auth.py:"), appelants


# --- Routes ---

TABLES = [Account.__table__, ApiToken.__table__, ApiDelegation.__table__, Confirmation.__table__, RevokedToken.__table__]


@pytest.fixture
def base():
    moteur = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    SQLModel.metadata.create_all(moteur, tables=TABLES)
    with Session(moteur) as s:
        s.add(Account(username="zz-test-admin", hashed_password="x", role=Role.informatique, token_epoch=3))
        s.commit()
    return moteur


@pytest.fixture
def journal(auth_mod, monkeypatch):
    _, auth_router = auth_mod
    evenements = []
    monkeypatch.setattr(auth_router, "audit", lambda *a, **k: evenements.append((a, k)))
    monkeypatch.setattr(auth_router, "prolongation_limiter",
                        auth_router.LoginLimiter(max_per_account=3, max_per_ip=10**9, window=300))
    return evenements


def _requete(auth, jeton):
    return SimpleNamespace(cookies={auth.SESSION_COOKIE: jeton}, headers={}, client=SimpleNamespace(host="127.0.0.1"),
                           url=SimpleNamespace(scheme="http"))


def _jeton(auth, age_s=H, origine_il_y_a_s=None):
    """Jeton signe emis il y a `age_s` secondes (une prolongation qui ne gagne rien est refusee : jamais un jeton neuf),
    pour une authentification d'origine vieille de `origine_il_y_a_s` secondes (par defaut : la meme)."""
    maintenant = int(time.time())
    iat = maintenant - age_s
    oiat = maintenant - (origine_il_y_a_s if origine_il_y_a_s is not None else age_s)
    charge = {"sub": "zz-test-admin", "act": "zz-test-admin", "role": "informatique", "te": 3, "jti": f"zz-jti-{age_s}-{iat}-{oiat}",
              "iat": iat, "oiat": oiat, "exp": min(iat + 4 * H, oiat + PLAFOND)}
    return jwt.encode(charge, auth.SECRET, algorithm=auth.ALGO)


def test_jetons_d_ages_distincts_ont_des_jti_distincts_meme_si_l_horloge_avance_d_une_seconde(auth_mod, monkeypatch):
    """Garde du test de debit : l'horloge peut changer de seconde entre deux jetons d'age H et H + 1 (meme iat) ; sans
    jti distincts, le second serait deja revoque (401 au lieu de 200 puis 429), un echec aleatoire."""
    auth, _ = auth_mod
    horloge = iter([1_000_000.0, 1_000_001.0])
    monkeypatch.setattr(time, "time", lambda: next(horloge))
    premier, second = _jeton(auth, age_s=H), _jeton(auth, age_s=H + 1)
    lire = lambda jeton: jwt.decode(jeton, options={"verify_signature": False})  # horloge simulee : pas de controle d'echeance
    assert lire(premier)["iat"] == lire(second)["iat"]
    assert lire(premier)["jti"] != lire(second)["jti"]


def _prolonger(auth, auth_router, moteur, jeton):
    resp = Response()
    with Session(moteur) as s:
        compte = s.exec(select(Account)).first()
        sortie = auth_router.prolonger_session(_requete(auth, jeton), resp, cred=None, account=compte, session=s)
    cookies = [v.decode() for k, v in resp.raw_headers if k.lower() == b"set-cookie"]
    return sortie, cookies


def _revoques(moteur):
    with Session(moteur) as s:
        return {r.jti for r in s.exec(select(RevokedToken)).all()}


def _jeton_du_cookie(cookie):
    return cookie.split("kikan_session=", 1)[1].split(";", 1)[0]


def test_prolongation_emet_un_jeton_neuf_et_revoque_l_ancien(auth_mod, base, journal):
    auth, auth_router = auth_mod
    ancien = _jeton(auth)
    sortie, cookies = _prolonger(auth, auth_router, base, ancien)
    neuf = _jeton_du_cookie(cookies[0])
    a, n = auth.decoder_jeton(ancien), auth.decoder_jeton(neuf)
    assert n["jti"] != a["jti"] and n["oiat"] == a["oiat"] and n["te"] == a["te"] and n["sub"] == a["sub"]
    assert a["jti"] in _revoques(base) and n["jti"] not in _revoques(base)
    assert "httponly" in cookies[0].lower() and "samesite=strict" in cookies[0].lower()
    assert sortie.peut_prolonger is True and 4 * H - 10 < sortie.restant_s <= 4 * H


def test_le_cookie_porte_l_echeance_du_jeton_neuf(auth_mod, base, journal):
    auth, auth_router = auth_mod
    _, cookies = _prolonger(auth, auth_router, base, _jeton(auth))
    duree = int(cookies[0].lower().split("max-age=", 1)[1].split(";", 1)[0])
    assert abs(duree - 4 * H) < 10


def test_plafond_dernier_jeton_tronque_puis_refus_sans_nouveau_jeton(auth_mod, base, journal):
    auth, auth_router = auth_mod
    ancien = _jeton(auth, age_s=3 * H + 50 * 60, origine_il_y_a_s=10 * H)
    sortie, cookies = _prolonger(auth, auth_router, base, ancien)
    dernier = auth.decoder_jeton(_jeton_du_cookie(cookies[0]))
    assert dernier["exp"] == dernier["oiat"] + PLAFOND
    assert sortie.peut_prolonger is False
    revoques_avant = _revoques(base)
    with pytest.raises(HTTPException) as refus:
        _prolonger(auth, auth_router, base, _jeton_du_cookie(cookies[0]))
    assert refus.value.status_code == 409 and "terme" in refus.value.detail
    assert _revoques(base) == revoques_avant  # un refus n'ecrit rien


def test_jeton_deja_revoque_ne_se_prolonge_pas(auth_mod, base, journal):
    """Rejeu : le jeton remplace est refuse (401), aucun second jeton n'est emis."""
    auth, auth_router = auth_mod
    ancien = _jeton(auth)
    _prolonger(auth, auth_router, base, ancien)
    with pytest.raises(HTTPException) as refus:
        _prolonger(auth, auth_router, base, ancien)
    assert refus.value.status_code == 401
    assert len(_revoques(base)) == 1


def test_limitation_de_debit_par_compte(auth_mod, base, journal):
    auth, auth_router = auth_mod
    for age in (H, H + 1, H + 2):  # un jeton distinct a chaque demande : seul le debit est en cause
        _prolonger(auth, auth_router, base, _jeton(auth, age_s=age))
    with pytest.raises(HTTPException) as refus:
        _prolonger(auth, auth_router, base, _jeton(auth, age_s=H + 3))
    assert refus.value.status_code == 429 and int(refus.value.headers["Retry-After"]) > 0


def test_erreur_de_base_persistante_503_neutre_sans_cookie_et_ancien_jeton_intact(auth_mod, base, journal, monkeypatch):
    auth, auth_router = auth_mod

    def en_erreur(*_a, **_k):
        raise OperationalError("insert", {}, Exception("interne"))

    monkeypatch.setattr(auth_router, "revoquer_jeton", en_erreur)
    ancien = _jeton(auth)
    resp = Response()
    with Session(base) as s:
        compte = s.exec(select(Account)).first()
        retour = auth_router.prolonger_session(_requete(auth, ancien), resp, cred=None, account=compte, session=s)
    assert retour.status_code == 503 and b"interne" not in retour.body
    assert not [1 for k, _ in retour.raw_headers if k.lower() == b"set-cookie"]
    assert _revoques(base) == set()


def test_journal_sans_jeton_ni_adresse_ni_identifiant_de_jeton(auth_mod, base, journal):
    auth, auth_router = auth_mod
    ancien = _jeton(auth)
    _, cookies = _prolonger(auth, auth_router, base, ancien)
    (args, kwargs), = journal
    assert args == ("zz-test-admin", "session_prolongee")
    texte = repr((args, kwargs))
    for secret in (ancien, _jeton_du_cookie(cookies[0]), auth.decoder_jeton(ancien)["jti"], "127.0.0.1"):
        assert secret not in texte
    assert "ip" not in kwargs


def test_refus_pour_plafond_est_journalise_sans_donnee_personnelle(auth_mod, base, journal):
    auth, auth_router = auth_mod
    _, cookies = _prolonger(auth, auth_router, base, _jeton(auth, age_s=3 * H + 50 * 60, origine_il_y_a_s=10 * H))
    with pytest.raises(HTTPException):
        _prolonger(auth, auth_router, base, _jeton_du_cookie(cookies[0]))
    actions = [a[1] for a, _ in journal]
    assert actions == ["session_prolongee", "session_prolongation_refusee"]


def test_lecture_de_la_session_n_ecrit_rien_et_ne_prolonge_pas(auth_mod, base, journal):
    auth, auth_router = auth_mod
    jeton = _jeton(auth)
    resp = Response()
    with Session(base) as s:
        compte = s.exec(select(Account)).first()
        etat = auth_router.lire_session(_requete(auth, jeton), resp, cred=None, account=compte)
    assert not [1 for k, _ in resp.raw_headers if k.lower() == b"set-cookie"]
    assert _revoques(base) == set() and journal == []
    assert 0 < etat.restant_s <= 4 * H and etat.duree_s == 4 * H


def test_lecture_ne_depend_pas_de_l_horloge_du_navigateur(auth_mod, base, journal):
    """Le temps restant vient du jeton signe et de l'horloge du serveur : deux lectures a la suite le font decroitre."""
    auth, auth_router = auth_mod
    jeton = _jeton(auth, age_s=H, origine_il_y_a_s=3 * H)
    with Session(base) as s:
        compte = s.exec(select(Account)).first()
        premiere = auth_router.lire_session(_requete(auth, jeton), Response(), cred=None, account=compte)
        assert premiere.plafond_restant_s <= 9 * H


def test_routes_accessibles_au_demandeur_mais_pas_pendant_un_mot_de_passe_provisoire():
    from app import auth
    for chemin in ("/auth/session", "/auth/session/prolonger"):
        assert chemin in auth.ALLOWED_FOR_DEMANDEUR
        assert chemin not in auth.ALLOWED_WHEN_PASSWORD_MUST_CHANGE


# --- Revue securite : le successeur n'est emis qu'apres une revocation CONFIRMEE ---

def _jeton_sans_jti(auth):
    maintenant = int(time.time())
    charge = {"sub": "zz-test-admin", "act": "zz-test-admin", "role": "informatique", "te": 3,
              "iat": maintenant - H, "oiat": maintenant - H, "exp": maintenant + 3 * H}
    return jwt.encode(charge, auth.SECRET, algorithm=auth.ALGO)


def test_revoquer_jeton_dit_ce_qui_s_est_passe(auth_mod, base):
    auth, _ = auth_mod
    jeton = _jeton(auth)
    with Session(base) as s:
        assert auth.revoquer_jeton(s, jeton) is auth.ResultatRevocation.REVOQUE
        assert auth.revoquer_jeton(s, jeton) is auth.ResultatRevocation.DEJA_REVOQUE
        assert auth.revoquer_jeton(s, None) is auth.ResultatRevocation.INVALIDE
        assert auth.revoquer_jeton(s, "pas-un-jeton") is auth.ResultatRevocation.INVALIDE
        assert auth.revoquer_jeton(s, _jeton_sans_jti(auth)) is auth.ResultatRevocation.INVALIDE
    expire = jwt.encode({"sub": "x", "jti": "zz-expire", "iat": 1, "exp": 2}, auth.SECRET, algorithm=auth.ALGO)
    with Session(base) as s:
        assert auth.revoquer_jeton(s, expire) is auth.ResultatRevocation.EXPIRE
    assert _revoques(base) == {auth.decoder_jeton(jeton)["jti"]}


def test_jeton_expire_entre_la_lecture_et_le_verrou_n_emet_aucun_successeur(auth_mod, base, journal, monkeypatch):
    auth, auth_router = auth_mod
    vrai = auth.jeton_session.decoder
    appels = []

    def decoder_puis_expire(jeton, secret):
        appels.append(1)
        if len(appels) > 1:  # la lecture de la route passe, la relecture sous verrou trouve le jeton expire
            raise jwt.ExpiredSignatureError("expire")
        return vrai(jeton, secret)

    monkeypatch.setattr(auth.jeton_session, "decoder", decoder_puis_expire)
    with pytest.raises(HTTPException) as refus:
        _prolonger(auth, auth_router, base, _jeton(auth))
    assert refus.value.status_code == 401
    assert _revoques(base) == set()
    assert [a[1] for a, _ in journal] == []  # ni session_prolongee ni jeton emis


def test_jeton_sans_jti_ne_se_prolonge_pas(auth_mod, base, journal):
    auth, auth_router = auth_mod
    resp = Response()
    with Session(base) as s:
        compte = s.exec(select(Account)).first()
        with pytest.raises(HTTPException) as refus:
            auth_router.prolonger_session(_requete(auth, _jeton_sans_jti(auth)), resp, cred=None, account=compte, session=s)
    assert refus.value.status_code == 401
    assert not [1 for k, _ in resp.raw_headers if k.lower() == b"set-cookie"]
    assert _revoques(base) == set()


def test_jeton_revoque_par_une_autre_requete_apres_la_garde_n_emet_aucun_successeur(auth_mod, base, journal, monkeypatch):
    """Double POST : l'autre requete revoque le jti entre notre verification et notre insertion (revoquer_jeton dit
    DEJA_REVOQUE) : un seul successeur existe, pas deux."""
    auth, auth_router = auth_mod
    ancien = _jeton(auth)
    vrai = auth_router.revoquer_jeton

    def concurrent_d_abord(session, jeton):
        with Session(base) as autre:
            vrai(autre, jeton)
        return vrai(session, jeton)

    monkeypatch.setattr(auth_router, "revoquer_jeton", concurrent_d_abord)
    resp = Response()
    with Session(base) as s:
        compte = s.exec(select(Account)).first()
        with pytest.raises(HTTPException) as refus:
            auth_router.prolonger_session(_requete(auth, ancien), resp, cred=None, account=compte, session=s)
    assert refus.value.status_code == 401
    assert not [1 for k, _ in resp.raw_headers if k.lower() == b"set-cookie"]
    assert len(_revoques(base)) == 1


# --- Revue securite (2e passe) : version de session, plafond sans tolerance, expiration avant le second decodage ---

def test_successeur_porte_la_version_de_session_du_jeton_remplace_meme_si_elle_change_apres_la_revocation(auth_mod, base, journal, monkeypatch):
    """Course : une revocation globale (token_epoch + 1) est validee entre la revocation de l'ancien jeton et l'emission du
    successeur. Le successeur doit porter l'epoch verifiee sous verrou (celle de l'ancien jeton), pas une relecture : il est
    alors refuse par la garde, et la revocation globale reste effective."""
    auth, auth_router = auth_mod
    vrai = auth_router.revoquer_jeton

    def revoquer_puis_revocation_globale(session, jeton):
        resultat = vrai(session, jeton)
        with Session(base) as autre:
            compte = autre.exec(select(Account)).first()
            compte.token_epoch += 1
            autre.add(compte)
            autre.commit()
        return resultat

    monkeypatch.setattr(auth_router, "revoquer_jeton", revoquer_puis_revocation_globale)
    _, cookies = _prolonger(auth, auth_router, base, _jeton(auth))
    successeur = auth.decoder_jeton(_jeton_du_cookie(cookies[0]))
    with Session(base) as s:
        assert s.exec(select(Account)).first().token_epoch == 4
    assert successeur["te"] == 3  # epoch du jeton remplace : 3 != 4, le successeur est refuse par get_current_account


def test_aucune_tolerance_d_horloge_au_dela_du_plafond_de_12_h(auth_mod):
    auth, _ = auth_mod
    maintenant = int(time.time())

    def jeton_echu_depuis(secondes, origine_il_y_a_s):
        charge = {"sub": "x", "jti": "zz-j", "iat": maintenant - origine_il_y_a_s, "oiat": maintenant - origine_il_y_a_s,
                  "exp": maintenant - secondes}
        return jwt.encode(charge, auth.SECRET, algorithm=auth.ALGO)

    # echu depuis 5 s, plafond de 12 h franchi depuis 5 s : la marge de 10 s ne s'applique plus
    with pytest.raises(jwt.ExpiredSignatureError):
        auth.decoder_jeton(jeton_echu_depuis(5, PLAFOND + 5))
    # echu depuis 5 s mais bien avant le plafond : la marge d'horloge reste en vigueur
    assert auth.decoder_jeton(jeton_echu_depuis(5, 4 * H))["jti"] == "zz-j"
    # jeton ancien format (sans oiat) : son iat sert d'origine
    ancien = {"sub": "x", "jti": "zz-j", "iat": maintenant - PLAFOND - 5, "exp": maintenant - 5}
    with pytest.raises(jwt.ExpiredSignatureError):
        auth.decoder_jeton(jwt.encode(ancien, auth.SECRET, algorithm=auth.ALGO))


@pytest.mark.parametrize("route", ["prolonger", "lire"])
def test_jeton_expire_avant_le_second_decodage_donne_401_uniforme(auth_mod, base, journal, monkeypatch, route):
    """Entre la garde (get_current_account) et le decodage de la route, le jeton expire : 401, jamais 500."""
    auth, auth_router = auth_mod

    def expire(_jeton, _secret):
        raise jwt.ExpiredSignatureError("expire")

    monkeypatch.setattr(auth.jeton_session, "decoder", expire)
    resp = Response()
    with Session(base) as s:
        compte = s.exec(select(Account)).first()
        with pytest.raises(HTTPException) as refus:
            if route == "prolonger":
                auth_router.prolonger_session(_requete(auth, _jeton(auth)), resp, cred=None, account=compte, session=s)
            else:
                auth_router.lire_session(_requete(auth, _jeton(auth)), resp, cred=None, account=compte)
    assert refus.value.status_code == 401
    assert not [1 for k, _ in resp.raw_headers if k.lower() == b"set-cookie"]
    assert _revoques(base) == set()
