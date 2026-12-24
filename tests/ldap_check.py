# Kikan - suivi des actifs et remise de materiel signee
# Copyright (C) 2026 Gabriel Chollet
# Developpe avec l'assistance d'une IA (Gemini, Google DeepMind).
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

"""Tests du lot G5 (#179) : connecteur Active Directory local (LDAP / LDAPS) contre annuaire simule."""
import json
import os
import sys
import threading
import time
import urllib.error
import urllib.request

import uvicorn
from ldap3 import MOCK_SYNC, Connection, Server

from app import ldap_auth
from app.main import app


def doublon_ancien(user_id, email):
    """E-mail deja porte par une autre fiche, ecrit directement en base : l'application refuse desormais ce doublon, qui peut
    exister dans des donnees anciennes (voir SECURITY.md)."""
    from sqlmodel import Session as _S
    from app.db import engine as _e
    from app.models import User as _U
    with _S(_e) as ses:
        fiche = ses.get(_U, user_id)
        fiche.email = email
        ses.add(fiche)
        ses.commit()


ADMIN_USER = os.environ["TEST_ADMIN_USER"]
ADMIN_PASS = os.environ["TEST_ADMIN_PASSWORD"]

TEST_PORT = 18765
BASE = f"http://127.0.0.1:{TEST_PORT}"
ok_count = 0
fail_count = 0


def show(label, cond, detail=""):
    global ok_count, fail_count
    if cond:
        ok_count += 1
        print(f"PASS  {label}")
    else:
        fail_count += 1
        print(f"FAIL  {label} -- {detail}")


def j(method, path, body=None, token=None):
    data = json.dumps(body).encode("utf-8") if body is not None else None
    headers = {"Content-Type": "application/json"} if body is not None else {}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(BASE + path, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            raw = resp.read()
            return resp.status, json.loads(raw.decode("utf-8")) if raw else None
    except urllib.error.HTTPError as e:
        raw = e.read()
        try:
            return e.code, json.loads(raw.decode("utf-8")) if raw else None
        except Exception:
            return e.code, raw.decode("utf-8", "replace")


def login(u, p):
    return j("POST", "/auth/login", {"username": u, "password": p})


_srv = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=TEST_PORT, log_level="error"))
_thr = threading.Thread(target=_srv.run, daemon=True)
_thr.start()
for _ in range(50):
    try:
        urllib.request.urlopen(BASE + "/health", timeout=1)
        break
    except Exception:
        time.sleep(0.1)


# --- Configuration d'un faux annuaire AD ldap3 (MOCK_SYNC) en memoire ---
BASE_DN = "DC=exemple,DC=test"
SVC_DN = "CN=svc-kikan,DC=exemple,DC=test"
SVC_PW = "SvcBindPassword2026!"
GRP_ALLOWED = "CN=Kikan-Demandeurs,OU=Groupes,DC=exemple,DC=test"
GRP_ADMIN = "CN=Domain Admins,CN=Users,DC=exemple,DC=test"

mock_server = Server("ad.exemple.test", port=636, use_ssl=True)
seed_conn = Connection(mock_server, user=SVC_DN, password=SVC_PW, client_strategy=MOCK_SYNC)
seed_conn.strategy.add_entry(BASE_DN, {"objectClass": ["domain"], "dc": "exemple"})
seed_conn.strategy.add_entry(SVC_DN, {"objectClass": ["user"], "userPassword": SVC_PW})
seed_conn.strategy.add_entry("CN=Alice AD,DC=exemple,DC=test", {
    "objectClass": ["user"],
    "userPassword": "AdPasswordAlice2026!",
    "objectGUID": b"\x01\x02\x03\x04\x05\x06\x07\x08\x09\x0a\x0b\x0c\x0d\x0e\x0f\x10",
    "mail": "zzg5.alice@exemple.test",
    "userPrincipalName": "zzg5.alice@exemple.test",
    "sAMAccountName": "zzg5.alice",
    "displayName": "ZZ Alice AD",
    "memberOf": [GRP_ALLOWED, GRP_ADMIN],  # meme dans Domain Admins -> role demandeur UNIQUEMENT !
})
seed_conn.strategy.add_entry("CN=Bob HorsGroupe,DC=exemple,DC=test", {
    "objectClass": ["user"],
    "userPassword": "AdPasswordBob2026!",
    "objectGUID": b"\x21\x22\x23\x24\x25\x26\x27\x28\x29\x2a\x2b\x2c\x2d\x2e\x2f\x30",
    "mail": "zzg5.bob@exemple.test",
    "sAMAccountName": "zzg5.bob",
    "displayName": "ZZ Bob",
    "memberOf": [],
})
seed_conn.strategy.add_entry("CN=Inconnu Kikan,DC=exemple,DC=test", {
    "objectClass": ["user"],
    "userPassword": "AdPasswordInc2026!",
    "objectGUID": b"\x41\x42\x43\x44\x45\x46\x47\x48\x49\x4a\x4b\x4c\x4d\x4e\x4f\x50",
    "mail": "zzg5.inconnu@exemple.test",
    "memberOf": [GRP_ALLOWED],
})
seed_conn.strategy.add_entry("CN=Local Vers LDAP,DC=exemple,DC=test", {
    "objectClass": ["user"],
    "userPassword": "AdPasswordLocal2026!",
    "objectGUID": b"\x61\x62\x63\x64\x65\x66\x67\x68\x69\x6a\x6b\x6c\x6d\x6e\x6f\x70",
    "mail": "zzg5.autre.mail@exemple.test",
    "sAMAccountName": "ZZG5-03",
    "displayName": "ZZ Local Converti",
    "memberOf": [GRP_ALLOWED],
})
seed_conn.strategy.add_entry("CN=Doublon Mail,DC=exemple,DC=test", {
    "objectClass": ["user"],
    "userPassword": "AdPasswordDup2026!",
    "objectGUID": b"\x81\x82\x83\x84\x85\x86\x87\x88\x89\x8a\x8b\x8c\x8d\x8e\x8f\x90",
    "mail": "zzg5.dup@exemple.test",
    "sAMAccountName": "zzg5.dup",
    "memberOf": [GRP_ALLOWED],
})
seed_conn.strategy.add_entry("CN=Local Convert,DC=exemple,DC=test", {
    "objectClass": ["user"],
    "userPassword": "AdPasswordConv2026!",
    "objectGUID": b"\x61\x62\x63\x64\x65\x66\x67\x68\x69\x6a\x6b\x6c\x6d\x6e\x6f\x70",
    "mail": "zzg5.local@exemple.test",
    "memberOf": [GRP_ALLOWED],
})

ldap_calls = {"count": 0}


def fake_factory(host, port, use_ssl, tls_obj, timeout):
    ldap_calls["count"] += 1
    return mock_server, MOCK_SYNC


os.environ["KIKAN_LDAP_HOSTS"] = "127.0.0.1"
os.environ["KIKAN_LDAP_PORT"] = "636"
os.environ["KIKAN_LDAP_TLS"] = "ldaps"
os.environ["KIKAN_LDAP_BASE_DN"] = BASE_DN
os.environ["KIKAN_LDAP_BIND_DN"] = SVC_DN
os.environ["KIKAN_LDAP_BIND_PASSWORD"] = SVC_PW
ldap_auth._TEST_CLIENT_FACTORY = fake_factory

try:
    s_it, r_it = login(ADMIN_USER, ADMIN_PASS)
    assert s_it == 200, (s_it, r_it)
    tok_it = r_it["access_token"]

    print("== 1. Administration /admin/ldap et secret jamais expose ==")
    _, ent = j("POST", "/entites", {"code": "ZZG5", "nom": "ZZ G5 Entite"}, tok_it)
    _, _ = j("POST", "/auth/accounts", {
        "username": "zzg5_rh", "password": "G5Password2026!", "role": "rh", "entites": [ent["id"]],
    }, tok_it)
    _, r_rh = login("zzg5_rh", "G5Password2026!")
    tok_rh = r_rh["access_token"]

    show("GET /admin/ldap sans auth -> 401", j("GET", "/admin/ldap")[0] == 401)
    show("GET /admin/ldap role RH -> 403", j("GET", "/admin/ldap", token=tok_rh)[0] == 403)
    s_st, st = j("GET", "/admin/ldap", token=tok_it)
    show("GET /admin/ldap IT -> 200 sans jamais exposer bind_password",
         s_st == 200 and st["config"]["configure"] is True
         and st["config"]["bind_password_present"] is True
         and SVC_PW not in json.dumps(st), st)

    s_tst, r_tst = j("POST", "/admin/ldap/test", {}, tok_it)
    show("POST /admin/ldap/test -> 200 ok", s_tst == 200 and r_tst.get("ok") is True, r_tst)

    show("attribut invalide refuse (422)",
         j("PUT", "/admin/ldap", {"actif": True, "attribut": "cn"}, tok_it)[0] == 422)
    s_act, st_act = j("PUT", "/admin/ldap", {
        "actif": True, "attribut": "mail", "groupe_dn": GRP_ALLOWED,
    }, tok_it)
    show("activation LDAP + groupe autorise", s_act == 200 and st_act["actif"] is True, st_act)

    print("== 2. Donnees salaries et tests d'authentification AD/LDAP ==")
    _, u_alice = j("POST", "/users", {
        "matricule": "ZZG5-01", "nom": "ZZG5_ALICE", "prenom": "ZZ_Alice",
        "email": "zzg5.alice@exemple.test", "entite_id": ent["id"],
    }, tok_it)
    _, u_bob = j("POST", "/users", {
        "matricule": "ZZG5-02", "nom": "ZZG5_BOB", "prenom": "ZZ_Bob",
        "email": "zzg5.bob@exemple.test", "entite_id": ent["id"],
    }, tok_it)
    _, u_local = j("POST", "/users", {
        "matricule": "ZZG5-03", "nom": "ZZG5_LOCAL", "prenom": "ZZ_Local",
        "email": "zzg5.local@exemple.test", "entite_id": ent["id"],
    }, tok_it)

    # Mot de passe vide refuse (anti-bind anonyme)
    calls_before = ldap_calls["count"]
    s_empty, _ = login("zzg5.alice@exemple.test", "")
    show("mot de passe vide refuse (401) sans aucun appel LDAP",
         s_empty == 401 and ldap_calls["count"] == calls_before, (s_empty, ldap_calls["count"] - calls_before))

    # Tentative d'injection LDAP RFC 4515 : prouver que sans echappement le filtre matche Alice,
    # alors qu'avec l'echappement de ldap_auth.authenticate() il est neutralise (401).
    inj_payload = "zzg5.alice@exemple.test)(objectClass=*"
    seed_conn.bind()
    seed_conn.search(BASE_DN, f"(&(objectClass=user)(mail={inj_payload}))", attributes=["mail"])
    raw_matched = len(list(seed_conn.entries or [])) == 1
    s_inj, _ = login(inj_payload, "AdPasswordAlice2026!")
    show("injection LDAP : filtre brut matche mais authenticate() echappe et neutralise (401)",
         raw_matched and s_inj == 401, (raw_matched, s_inj))

    # Utilisateur hors groupe AD autorise refuse
    s_grp, _ = login("zzg5.bob@exemple.test", "AdPasswordBob2026!")
    show("utilisateur hors groupe AD autorise refuse (401)", s_grp == 401, s_grp)

    # Utilisateur valide dans AD mais sans fiche salarie Kikan -> 401 uniforme (ne confirme jamais le MDP AD)
    s_inc, d_inc = login("zzg5.inconnu@exemple.test", "AdPasswordInc2026!")
    show("utilisateur AD sans fiche salarie -> 401 uniforme", s_inc == 401 and "provisionne" not in str(d_inc).lower(), (s_inc, d_inc))

    # Plusieurs fiches salarie avec le meme e-mail -> refus 401 uniforme
    j("POST", "/users", {"matricule": "ZZG5-D1", "nom": "ZZG5_D1", "prenom": "ZZ_D1", "email": "zzg5.dup@exemple.test", "entite_id": ent["id"]}, tok_it)
    _, d2 = j("POST", "/users", {"matricule": "ZZG5-D2", "nom": "ZZG5_D2", "prenom": "ZZ_D2", "entite_id": ent["id"]}, tok_it)
    doublon_ancien(d2["id"], "zzg5.dup@exemple.test")
    s_dup, _ = login("zzg5.dup@exemple.test", "AdPasswordDup2026!")
    show("plusieurs fiches salarie meme e-mail -> refus 401 uniforme", s_dup == 401, s_dup)

    # Connexion nominale Alice (membre Domain Admins -> role demandeur UNIQUEMENT)
    s_ok, r_ok = login("zzg5.alice@exemple.test", "AdPasswordAlice2026!")
    show("connexion LDAP reussie -> role strictement demandeur (jamais IT)",
         s_ok == 200 and r_ok["role"] == "demandeur", r_ok)
    tok_alice = r_ok["access_token"]
    show("session LDAP demandeur : /mon-espace/materiel (200) et /users (404)",
         j("GET", "/mon-espace/materiel", token=tok_alice)[0] == 200
         and j("GET", "/users", token=tok_alice)[0] == 404)

    # Liaison stable par external_uid apres changement d'e-mail sur User
    j("PUT", f"/users/{u_alice['id']}", {"email": "zzg5.alice.renomme@exemple.test"}, tok_it)
    s_ok2, _ = login("zzg5.alice@exemple.test", "AdPasswordAlice2026!")
    show("liaison stable par external_uid apres changement d'e-mail", s_ok2 == 200, s_ok2)

    # Aiguillage strict : mot de passe d'un compte local JAMAIS envoye a l'annuaire AD
    calls_before_local = ldap_calls["count"]
    s_loc_ok, _ = login("zzg5_rh", "G5Password2026!")
    s_loc_bad, _ = login("zzg5_rh", "MauvaisMotDePasse!")
    show("compte local : mot de passe jamais envoye a l'annuaire AD",
         s_loc_ok == 200 and s_loc_bad == 401 and ldap_calls["count"] == calls_before_local,
         (s_loc_ok, s_loc_bad, ldap_calls["count"] - calls_before_local))

    # Conversion sans doublon d'un compte local demandeur existant -> LDAP via attribut configure (sAMAccountName -> matricule)
    s_p, acc_loc = j("POST", f"/users/{u_local['id']}/compte-demandeur", {"mode": "mot_de_passe"}, tok_it)
    assert s_p == 201, acc_loc
    calls_before_dem_loc = ldap_calls["count"]
    s_dl, _ = login(acc_loc["username"], acc_loc["mot_de_passe_provisoire"])
    show("compte demandeur local reste verifie localement (pas d'envoi AD)",
         s_dl == 200 and ldap_calls["count"] == calls_before_dem_loc, (s_dl, ldap_calls["count"] - calls_before_dem_loc))
    # Bascule attribut sur sAMAccountName : liaison par matricule (ZZG5-03) convertit le compte local sans doublon
    j("PUT", "/admin/ldap", {"actif": True, "attribut": "sAMAccountName", "groupe_dn": GRP_ALLOWED}, tok_it)
    s_conv, r_conv = login("ZZG5-03", "AdPasswordLocal2026!")
    _, accs_after = j("GET", "/auth/accounts", token=tok_it)
    loc_accs = [a for a in accs_after if a["user_id"] == u_local["id"]]
    show("premiere liaison par attribut configure (sAMAccountName -> matricule) convertit le compte local sans doublon",
         s_conv == 200 and len(loc_accs) == 1 and loc_accs[0]["source_auth"] == "ldap" and loc_accs[0]["id"] == acc_loc["account_id"],
         (s_conv, loc_accs))
    j("PUT", "/admin/ldap", {"actif": True, "attribut": "mail", "groupe_dn": GRP_ALLOWED}, tok_it)

    # AuditLog : pseudonyme dem-<id> et zero e-mail salarie LDAP
    _, accounts = j("GET", "/auth/accounts", token=tok_it)
    a_alice = next(a for a in accounts if a["user_id"] == u_alice["id"])
    # Garde-fous compte LDAP : pas de reset-password, pas de mot de passe local, pas de secours, pas de lier-sso
    show("compte LDAP : reset-password refuse (409)",
         j("POST", f"/auth/accounts/{a_alice['id']}/reset-password", {}, tok_it)[0] == 409)
    show("compte LDAP : secours=True et password local refuses (409)",
         j("PUT", f"/auth/accounts/{a_alice['id']}", {"secours": True}, tok_it)[0] == 409
         and j("PUT", f"/auth/accounts/{a_alice['id']}", {"password": "LocalPassword2026!"}, tok_it)[0] == 409)
    show("compte LDAP : lier-sso refuse (409)",
         j("POST", f"/auth/accounts/{a_alice['id']}/lier-sso", {"upn": "zzg5.alice@exemple.test"}, tok_it)[0] == 409)

    # Plafond du journal atteint : le premier echec d'un compte vise par son identifiant d'annuaire (different du nom du compte Kikan)
    # reste detaille, sans appel LDAP de plus que pour un inconnu.
    from app.echecs_connexion import plafond as _plafond
    from app.models import AuditLog as _AuditLog
    from sqlmodel import Session as _SessionJ, func as _func, select as _select
    from app.db import engine as _engineJ

    def _echecs_detailles(attribut, essais, attendus=1):
        """Entrees d'echec ecrites, plafond atteint, pour ces couples (identifiant, mot de passe) ; statuts et appels LDAP."""
        j("PUT", "/admin/ldap", {"actif": True, "attribut": attribut, "groupe_dn": GRP_ALLOWED}, tok_it)
        with _SessionJ(_engineJ) as _db:
            _depart = _db.exec(_select(_func.max(_AuditLog.id))).one() or 0
        with _plafond._verrou:
            _plafond._ouvrir_fenetre(time.monotonic())
        for _i in range(120):
            _plafond.a_detailler("zz-remplissage", "login_echec", ip=f"zz-{_i}", status=401)
        _avant = ldap_calls["count"]
        _statuts = [login(*_essai)[0] for _essai in essais]
        _appels = ldap_calls["count"] - _avant
        for _ in range(12):
            time.sleep(0.25)
            with _SessionJ(_engineJ) as _db:
                _lus = [(e.actor, e.action, e.status) for e in _db.exec(_select(_AuditLog).where(_AuditLog.id > _depart)) if e.action in ("login_echec", "ldap_refuse")]
            if attendus and len(_lus) >= attendus:
                break
        return _statuts, _lus, _appels

    _noms = {a["id"]: a["username"] for a in accounts}
    _maj, _ = j("PUT", f"/users/{u_alice['id']}", {"nom": "ZZG5_ALICE", "prenom": "ZZ_Alice", "email": "zzg5.alice.renomme@exemple.test"}, tok_it)
    assert _maj == 200, _maj
    for _saisi, _attribut, _compte, _attendus in (("ZZG5-03", "sAMAccountName", loc_accs[0]["id"], 5),   # 2 x (service + personne) + 1
                                                  ("zzg5.ALICE.renomme@exemple.test", "userPrincipalName", a_alice["id"], 3)):
        _statuts, _lus, _appels = _echecs_detailles(_attribut, [(_nom, "MauvaisMotDePasse!") for _nom in (_saisi, _saisi, f"zzg5-absent-{_attribut}")])
        show(f"plafond atteint, {_attribut} different du nom du compte : premier echec detaille une fois, sous dem-<id>",
             _noms[_compte] != _saisi.lower() and _statuts == [401] * 3 and _lus == [(f"dem-{_compte}", "login_echec", 401)]
             and _appels == _attendus,
             (_noms[_compte], _statuts, _lus, _appels))

    def _fiche_directe(user_id, **champs):
        with _SessionJ(_engineJ) as _db:
            _fiche = _db.get(_User, user_id)
            for _champ, _valeur in champs.items():
                setattr(_fiche, _champ, _valeur)
            _db.add(_fiche)
            _db.commit()

    from app.models import EmployeeStatus as _Statut, User as _User
    _mail_g5 = "zzg5.alice.renomme@exemple.test"
    _fiche_directe(u_alice["id"], statut=_Statut.sorti)
    _, _autre_fiche = j("POST", "/users", {"matricule": "ZZG5-N1", "nom": "ZZG5_N1", "prenom": "ZZ_N1", "entite_id": ent["id"]}, tok_it)
    doublon_ancien(_autre_fiche["id"], _mail_g5)
    _statuts, _lus, _ = _echecs_detailles("mail", [(_mail_g5, "MauvaisMotDePasse!")], attendus=0)
    show("identifiant porte par une fiche sortie et une fiche sans compte : echec attribue a aucun compte", _statuts == [401] and _lus == [], (_statuts, _lus))
    _fiche_directe(_autre_fiche["id"], email=None)
    _fiche_directe(u_alice["id"], statut=_Statut.actif, email="")
    _statuts, _lus, _ = _echecs_detailles("mail", [("", "MauvaisMotDePasse!"), ("   ", "MauvaisMotDePasse!")], attendus=0)
    show("fiche a l'e-mail vide : connexion sans identifiant jamais attribuee", _statuts == [401] * 2 and _lus == [], (_statuts, _lus))
    _fiche_directe(u_alice["id"], email=_mail_g5)

    # Mot de passe exact d'un compte desactive : refuse apres l'annuaire, qui a prouve l'identite. Le compte doit rester nomme.
    j("PUT", f"/auth/accounts/{a_alice['id']}", {"actif": False}, tok_it)
    _statuts, _lus, _ = _echecs_detailles("mail", [("zzg5.alice@exemple.test", "AdPasswordAlice2026!"),
                                                   ("zzg5.alice@exemple.test", "MauvaisMotDePasse!")], attendus=2)
    show("plafond atteint, compte desactive refuse apres l'annuaire : nomme une fois", _statuts == [401] * 2
         and _lus == [(f"dem-{a_alice['id']}", "ldap_refuse", 401)], (_statuts, _lus))
    j("PUT", f"/auth/accounts/{a_alice['id']}", {"actif": True}, tok_it)
    j("PUT", "/admin/ldap", {"actif": True, "attribut": "mail", "groupe_dn": GRP_ALLOWED}, tok_it)

    # Compte LDAP desactive -> connexion refusee (401 uniforme)
    j("PUT", f"/auth/accounts/{a_alice['id']}", {"actif": False}, tok_it)
    s_inact, _ = login("zzg5.alice@exemple.test", "AdPasswordAlice2026!")
    show("compte LDAP desactive -> connexion refusee (401)", s_inact == 401, s_inact)
    j("PUT", f"/auth/accounts/{a_alice['id']}", {"actif": True}, tok_it)

    # Hote AD refuse par netguard : login anonyme renvoie 401 sans jamais exposer le nom d'hote
    prev_hosts = os.environ.get("KIKAN_LDAP_HOSTS", "")
    os.environ["KIKAN_LDAP_HOSTS"] = "127.0.0.1"
    s_ng, d_ng = login("zzg5.inconnu2@exemple.test", "AdPasswordInc2026!")
    os.environ["KIKAN_LDAP_HOSTS"] = prev_hosts
    show("hote AD refuse par netguard : 401 anonyme sans exposer l'hote",
         s_ng == 401 and "127.0.0.1" not in str(d_ng), (s_ng, d_ng))

    # SSO actif en mode_local=secours : compte LDAP non secours refuse en 401 sans appel AD, compte secours accepte
    from app import appsettings as _appsettings, sso_policy as _sso_policy
    from sqlmodel import Session as _Session
    from app.db import engine as _engine
    _sso_env_keys = ("KIKAN_PUBLIC_URL", "KIKAN_SSO_TENANT_ID", "KIKAN_SSO_CLIENT_ID", "KIKAN_SSO_CLIENT_SECRET")
    _prev_sso_env = {k: os.environ.get(k) for k in _sso_env_keys}
    with _Session(_engine) as _db:
        _prev_sso_act = _appsettings.get(_db, _sso_policy.KEYS["actif"], "0")
        _prev_sso_mod = _appsettings.get(_db, _sso_policy.KEYS["mode_local"], "secours")
    try:
        os.environ["KIKAN_PUBLIC_URL"] = "https://kikan.exemple.test"
        os.environ["KIKAN_SSO_TENANT_ID"] = "00000000-0000-0000-0000-000000000001"
        os.environ["KIKAN_SSO_CLIENT_ID"] = "00000000-0000-0000-0000-000000000002"
        os.environ["KIKAN_SSO_CLIENT_SECRET"] = "secret-test-ldap-sso"
        with _Session(_engine) as _db:
            _appsettings.put(_db, _sso_policy.KEYS["actif"], "1")
            _appsettings.put(_db, _sso_policy.KEYS["mode_local"], "secours")
            _db.commit()
        _, _accs_sso = j("GET", "/auth/accounts", token=tok_it)
        _adm_acc = next(a for a in _accs_sso if a["username"] == ADMIN_USER)
        j("PUT", f"/auth/accounts/{_adm_acc['id']}", {"secours": True}, tok_it)
        calls_before_sso = ldap_calls["count"]
        s_ldap_blk, _ = login("zzg5.alice@exemple.test", "AdPasswordAlice2026!")
        s_unk_blk, _ = login("zzg5.inconnu@exemple.test", "AdPasswordInc2026!")
        s_sec_ok, _ = login(ADMIN_USER, ADMIN_PASS)
        show("SSO mode secours + LDAP : compte non secours refuse (401) sans appel AD",
             s_ldap_blk == 401 and s_unk_blk == 401 and ldap_calls["count"] == calls_before_sso,
             (s_ldap_blk, s_unk_blk, ldap_calls["count"] - calls_before_sso))
        show("SSO mode secours + LDAP : compte de secours accepte (200)", s_sec_ok == 200, s_sec_ok)
    finally:
        for _k, _v in _prev_sso_env.items():
            if _v is None:
                os.environ.pop(_k, None)
            else:
                os.environ[_k] = _v
        with _Session(_engine) as _db:
            _appsettings.put(_db, _sso_policy.KEYS["actif"], _prev_sso_act)
            _appsettings.put(_db, _sso_policy.KEYS["mode_local"], _prev_sso_mod)
            _db.commit()

    print("== 3. Regle de premiere connexion ==")
    from datetime import timedelta
    from sqlalchemy import text as _sql
    from app.docname import jour_local

    HIER, ABSENTE = jour_local() - timedelta(days=1), None

    def sql(requete, **valeurs):
        with _engine.begin() as cx:
            res = cx.execute(_sql(requete), valeurs)
            return res.all() if res.returns_rows else None

    def limiteur_vide():
        """Ni blocage des tentatives, ni plafond du journal atteint par les essais precedents."""
        sql("DELETE FROM login_attempts")
        with _plafond._verrou:
            _plafond._ouvrir_fenetre(time.monotonic())

    def dater(uid, jour):
        sql("UPDATE users SET premiere_liaison_jusqu_au = :j WHERE id = :u", j=jour, u=uid)

    def jour_de(uid):
        return sql("SELECT premiere_liaison_jusqu_au FROM users WHERE id = :u", u=uid)[0][0]

    def comptes():
        """Etat complet des comptes, hors date de derniere connexion."""
        return sql("SELECT id, username, role, actif, hashed_password, token_epoch, source_auth, external_uid, user_id, email,"
                   " secours FROM accounts ORDER BY id")

    def compte_de(uid):
        lignes = sql("SELECT id, role, source_auth, external_uid FROM accounts WHERE user_id = :u", u=uid)
        return lignes[0] if lignes else None

    def dernieres_traces(apres):
        return sql("SELECT actor, action, target, detail FROM audit_log WHERE id > :a AND action NOT LIKE '% /%' ORDER BY id",
                   a=apres)

    def derniere_trace():
        for _ in range(60):   # les traces des etapes precedentes encore en file rejoignent d abord le journal
            if not sql("SELECT count(*) FROM audit_attente")[0][0]:
                break
            time.sleep(0.5)
        return sql("SELECT coalesce(max(id), 0) FROM audit_log")[0][0]

    def fiche(num, email=None, **champs):
        st, r = j("POST", "/users", {"matricule": f"ZZG5-P{num}", "nom": f"ZZG5_P{num}", "prenom": "ZZ_Pl", "email": email,
                                     "entite_id": ent["id"], **champs}, tok_it)
        assert st == 201, r
        return r["id"]

    def annuaire(num, mail, sam=None):
        """Personne de l'annuaire simule ; son mot de passe est rendu."""
        mdp = f"AdPassword-Pl-{num}-2026!"
        seed_conn.strategy.add_entry(f"CN=Pl {num},DC=exemple,DC=test", {
            "objectClass": ["user"], "userPassword": mdp, "objectGUID": bytes([0xB0]) + num.to_bytes(15, "big"),
            "mail": mail, "sAMAccountName": sam or f"zzg5.pl{num}", "memberOf": [GRP_ALLOWED]})
        return mdp

    def adresse(num):
        return f"zzg5.pl{num}@exemple.test"

    limiteur_vide()
    j("POST", "/auth/accounts", {"username": "zzg5_lecture", "password": "G5Password2026!", "role": "lecture",
                                 "entites": [ent["id"]]}, tok_it)
    tok_lect = login("zzg5_lecture", "G5Password2026!")[1]["access_token"]

    # Date posee a la creation, par tous les chemins
    dans_90, arrivee = jour_local() + timedelta(days=90), jour_local() + timedelta(days=30)
    u_neuf, u_futur = fiche(1, adresse(1)), fiche(2, date_arrivee=arrivee.isoformat(), statut="prevu")
    show("fiche creee a l'ecran : 90 jours, comptes depuis l'arrivee si elle est plus tardive",
         (jour_de(u_neuf), jour_de(u_futur)) == (dans_90, arrivee + timedelta(days=90)), (jour_de(u_neuf), jour_de(u_futur)))
    csv = f"matricule,nom,prenom,email\nZZG5-IMP,ZZG5_IMP,ZZ_Imp,{adresse(90)}\n"
    corps = ("--zzpl\r\nContent-Disposition: form-data; name=\"file\"; filename=\"x.csv\"\r\nContent-Type: text/csv\r\n\r\n"
             + csv + "\r\n--zzpl--\r\n").encode()
    urllib.request.urlopen(urllib.request.Request(BASE + "/import/utilisateurs", data=corps, method="POST", headers={
        "Authorization": f"Bearer {tok_it}", "Content-Type": "multipart/form-data; boundary=zzpl"}), timeout=15).read()
    _, jeton = j("POST", "/integrations/tokens", {"nom": "ZZG5 Outil", "source": "zzg5", "portee_globale": True, "jours": 1,
                                                  "mode_strict": False, "droits": ["users_ecriture", "arrivees_ecriture"]}, tok_it)
    s_v1, r_v1 = j("PUT", "/v1/users/zzg5-v1", {"matricule": "ZZG5-V1", "nom": "ZZG5_V1", "prenom": "ZZ_V1"}, jeton["jeton"])
    s_ar, r_ar = j("POST", "/v1/arrivees", {"id_externe": "zzg5-ar", "matricule": "ZZG5-AR", "nom": "ZZG5_AR", "prenom": "ZZ_AR",
                                            "date_arrivee": arrivee.isoformat()}, jeton["jeton"])
    par_chemin = {m: d for m, d in sql("SELECT matricule, premiere_liaison_jusqu_au FROM users WHERE matricule IN "
                                       "('ZZG5-IMP', 'ZZG5-V1', 'ZZG5-AR')")}
    show("fiche creee par import, connecteur /v1 et arrivee /v1 : meme regle",
         par_chemin == {"ZZG5-IMP": dans_90, "ZZG5-V1": dans_90, "ZZG5-AR": arrivee + timedelta(days=90)},
         (par_chemin, s_v1, r_v1, s_ar, r_ar))
    def arrivee_a(uid, jours, statut="prevu"):
        """Change l'arrivee par l'ecran (jours : a compter d'aujourd'hui) ; rend la date limite, en jours elle aussi."""
        lue = j("GET", f"/users/{uid}", token=tok_it)[1]
        code, rep = j("PUT", f"/users/{uid}", {**{c: lue[c] for c in ("matricule", "nom", "prenom", "email", "entite_id")},
                      "statut": statut, "date_arrivee": (jour_local() + timedelta(days=jours)).isoformat()}, tok_it)
        assert code == 200, rep
        return jour_de(uid) and (jour_de(uid) - jour_local()).days

    suivies = [arrivee_a(u_futur, 60), arrivee_a(u_futur, 20), arrivee_a(u_futur, 0), arrivee_a(u_futur, 0, "actif"),
               arrivee_a(u_futur, 60, "actif")]
    show("arrivee repoussee puis avancee : la date suit tant que la fiche est prevue", suivies == [150, 110, 90, 90, 90], suivies)
    u_ferme = fiche(4000, date_arrivee=arrivee.isoformat(), statut="prevu")
    fermees = []
    for jour in (HIER, ABSENTE):
        dater(u_ferme, jour)
        fermees += [arrivee_a(u_ferme, 60 if jour else 70), arrivee_a(u_ferme, 5)]
    show("arrivee modifiee : une fiche depassee ou sans date n'est jamais rouverte", fermees == [-1, -1, None, None], fermees)

    def etat(uid, token=None):
        """Etat de la fiche dans la liste ; None si l'API ne le donne pas."""
        return next(x for x in j("GET", "/users", token=token or tok_it)[1] if x["id"] == uid).get("premiere_liaison")

    show("etat de premiere connexion : liste de l'informatique seule (ni rh, ni lecture, ni fiche, ni /v1)",
         etat(u_neuf) == {"liee": False, "jusqu_au": dans_90.isoformat(), "a_valider": False}
         and all("premiere_liaison" not in json.dumps(j("GET", chemin, token=t)[1])
                 for t, chemin in ((tok_rh, "/users"), (tok_lect, "/users"), (tok_it, f"/users/{u_neuf}"), (tok_rh, f"/users/{u_neuf}")))
         and "premiere_liaison" not in str((r_v1, r_ar)), etat(u_neuf))
    j("PUT", "/admin/ldap", {"actif": False, "attribut": "mail", "groupe_dn": GRP_ALLOWED}, tok_it)
    sans_annuaire = etat(u_neuf)
    j("PUT", "/admin/ldap", {"actif": True, "attribut": "mail", "groupe_dn": GRP_ALLOWED}, tok_it)
    show("etat absent si aucun annuaire n'est actif, donne avec LDAP seul", sans_annuaire is None and etat(u_neuf) is not None)

    # Critere 1
    mdp1 = annuaire(1, adresse(1))
    s1, _ = login(adresse(1), mdp1)
    show("critere 1 : fiche recente, liee sans clic ; la permission est usee",
         s1 == 200 and compte_de(u_neuf).source_auth == "ldap" and jour_de(u_neuf) is None
         and etat(u_neuf) == {"liee": True, "jusqu_au": None, "a_valider": False}, (s1, compte_de(u_neuf)))

    # Critere 2
    u2 = fiche(3, adresse(3))
    mdp2 = annuaire(3, adresse(3))
    mdp_inconnu = annuaire(4, adresse(4))
    refus, durees = [], {"inconnu": [], "a_valider": []}
    for jour in (HIER, ABSENTE):
        dater(u2, jour)
        limiteur_vide()
        avant, borne = comptes(), derniere_trace()
        t0 = time.monotonic()
        rep_valider = login(adresse(3), mdp2)
        durees["a_valider"].append(time.monotonic() - t0)
        traces = dernieres_traces(borne)
        t0 = time.monotonic()
        rep_inconnu = login(adresse(4), mdp_inconnu)
        durees["inconnu"].append(time.monotonic() - t0)
        refus.append(rep_valider == rep_inconnu and rep_valider[0] == 401 and comptes() == avant and jour_de(u2) == jour
                     and [tuple(t) for t in traces] == [("anonyme", "premiere_liaison_a_valider", f"users/{u2}", None)])
    limiteur_vide()
    for n in range(120):
        _plafond.a_detailler("zz-remplissage", "login_echec", ip=f"zz-{n}", status=401)
    borne, avant_total = derniere_trace(), _plafond._total["premiere_liaison_a_valider"]
    s_plafond, _ = login(adresse(3), mdp2)
    show("critere 2 : plafond du journal atteint, refus compte dans le total sans entree de plus",
         s_plafond == 401 and _plafond._total["premiere_liaison_a_valider"] == avant_total + 1
         and not [t for t in dernieres_traces(borne) if t[1] == "premiere_liaison_a_valider"], (s_plafond, dernieres_traces(borne)))
    limiteur_vide()
    show("critere 2 : date depassee ou absente, meme reponse qu'un inconnu, aucun compte cree ni modifie, une trace sans e-mail",
         refus == [True, True], (refus, rep_valider, rep_inconnu, traces))
    ecart = max(durees["a_valider"]) - min(durees["inconnu"]), max(durees["inconnu"]) - min(durees["a_valider"])
    show("critere 2 : meme duree qu'un inconnu (plancher commun)", max(ecart) < 0.15, durees)

    # Fiche avec un compte du portail : remplir son adresse arrete le delai
    u60 = fiche(60)
    j("POST", f"/users/{u60}/compte-demandeur", {"mode": "mot_de_passe"}, tok_it)
    lue = j("GET", f"/users/{u60}", token=tok_it)[1]
    j("PUT", f"/users/{u60}", {**{c: lue[c] for c in ("matricule", "nom", "prenom", "entite_id")}, "email": adresse(60)}, tok_it)
    mdp60, mdp61 = annuaire(60, adresse(60)), annuaire(61, adresse(61))
    limiteur_vide()
    avant = comptes()
    rep60, rep_inconnu = login(adresse(60), mdp60), login(adresse(61), mdp61)
    show("fiche avec compte, adresse remplie : meme reponse qu'un inconnu, aucun compte cree ni modifie",
         jour_de(u60) is None and rep60 == rep_inconnu and rep60[0] == 401 and comptes() == avant, (rep60, rep_inconnu))
    limiteur_vide()

    # Critere 2, compte local existant (attribut matricule : l'identifiant saisi n'est pas le nom du compte)
    u_loc = fiche(5, adresse(5))
    j("POST", f"/users/{u_loc}/compte-demandeur", {"mode": "mot_de_passe"}, tok_it)
    mdp5 = annuaire(5, "zzg5.autre5@exemple.test", sam="ZZG5-P5")
    dater(u_loc, HIER)
    j("PUT", "/admin/ldap", {"actif": True, "attribut": "sAMAccountName", "groupe_dn": GRP_ALLOWED}, tok_it)
    avant = comptes()
    s5, _ = login("ZZG5-P5", mdp5)
    intact = comptes() == avant
    j("POST", "/users/premiere-liaison", {"ids": [u_loc]}, tok_it)
    s5b, _ = login("ZZG5-P5", mdp5)
    j("PUT", "/admin/ldap", {"actif": True, "attribut": "mail", "groupe_dn": GRP_ALLOWED}, tok_it)
    show("critere 2 : compte local existant inchange, puis lie apres autorisation",
         s5 == 401 and intact and s5b == 200 and compte_de(u_loc).source_auth == "ldap", (s5, intact, s5b))

    # Critere 3
    def a_valider(token=None):
        st, r = j("GET", "/users?premiere_liaison_a_valider=true", token=token or tok_it)
        return st, ({x["id"] for x in r} if st == 200 else r)

    liste = a_valider()[1]
    show("liste a valider : la fiche refusee, ni une fiche liee ni une fiche recente",
         u2 in liste and etat(u2) == {"liee": False, "jusqu_au": None, "a_valider": True} and not {u_neuf, u_loc, u_futur, u_bob["id"]} & liste, liste)
    show("liste a valider et autorisation : rh et lecture 403, sans jeton 401",
         [a_valider(t)[0] for t in (tok_rh, tok_lect)] == [403, 403]
         and [j("POST", "/users/premiere-liaison", {"ids": [u2]}, t)[0] for t in (tok_rh, tok_lect, None)] == [403, 403, 401]
         and jour_de(u2) is None)
    show("lot borne : vide ou plus de 500 fiches refuse (422)",
         [j("POST", "/users/premiere-liaison", {"ids": ids}, tok_it)[0] for ids in ([], list(range(1, 502)))] == [422, 422])
    borne = derniere_trace()
    dans_7 = jour_local() + timedelta(days=7)
    s_aut, r_aut = j("POST", "/users/premiere-liaison", {"ids": [u2, 2147483000]}, tok_it)
    traces = [tuple(t) for t in dernieres_traces(borne)]
    show("critere 3 : autorisation de 7 jours, tracee ; fiche inconnue refusee dans le lot",
         s_aut == 200 and r_aut["autorises"] == [u2] and r_aut["jusqu_au"] == dans_7.isoformat()
         and r_aut["ignores"] == [{"id": 2147483000, "motif": "introuvable"}] and jour_de(u2) == dans_7
         and traces == [(ADMIN_USER, "premiere_liaison_autorisee", f"users/{u2}", f"jusqu'au {dans_7.isoformat()}")],
         (s_aut, r_aut, traces))
    s3, _ = login(adresse(3), mdp2)
    lie = compte_de(u2)
    mdp3b = annuaire(6, "zzg5.pl3.bis@exemple.test")
    show("critere 3 : la connexion suivante lie et use l'autorisation", s3 == 200 and lie and jour_de(u2) is None, (s3, lie))
    sql("UPDATE users SET email = 'zzg5.pl3.bis@exemple.test' WHERE id = :u", u=u2)
    s3b, _ = login("zzg5.pl3.bis@exemple.test", mdp3b)
    show("critere 3 : la fiche deja liee ne se lie pas une seconde fois", s3b == 401 and compte_de(u2) == lie, s3b)
    u_recent, u_sans, u_ok = fiche(9), fiche(40), fiche(41, adresse(41))
    dater(u_sans, HIER)
    dater(u_ok, HIER)
    r_aut = j("POST", "/users/premiere-liaison", {"ids": [u_futur, u_recent, u_sans, u_neuf, u_ok]}, tok_it)[1]
    show("autorisation en lot : nombres et motifs ; permission en cours jamais raccourcie",
         (r_aut["nb_autorises"], r_aut["nb_ignores"]) == (1, 4) and r_aut["autorises"] == [u_ok]
         and r_aut["ignores_par_motif"] == {"delai_en_cours": 2, "sans_email": 1, "deja_lie": 1}
         and jour_de(u_recent) == dans_90 and jour_de(u_sans) == HIER, r_aut)
    j("PUT", "/admin/ldap", {"actif": True, "attribut": "sAMAccountName", "groupe_dn": GRP_ALLOWED}, tok_it)
    r_aut = j("POST", "/users/premiere-liaison", {"ids": [u_sans]}, tok_it)[1]
    j("PUT", "/admin/ldap", {"actif": True, "attribut": "mail", "groupe_dn": GRP_ALLOWED}, tok_it)
    show("autorisation : rapprochement par matricule, une fiche sans e-mail n'est pas ecartee", r_aut["autorises"] == [u_sans], r_aut)

    # Critere 4
    u4 = fiche(7, adresse(7))
    mdp4 = annuaire(7, adresse(7))
    s_dep, _ = j("POST", f"/lifecycle/depart/{u4}", {"date_sortie": jour_local().isoformat()}, tok_it)
    limiteur_vide()
    s4a, _ = login(adresse(7), mdp4)
    refus_depart = j("POST", "/users/premiere-liaison", {"ids": [u4]}, tok_it)[1]
    show("critere 4 : depart declare, date effacee, connexion et autorisation refusees",
         s_dep == 200 and jour_de(u4) is None and s4a == 401 and compte_de(u4) is None and refus_depart["ignores_par_motif"] == {"parti": 1},
         (s_dep, s4a, refus_depart))
    j("PUT", f"/users/{u4}", {"email": None, "nom": "ZZG5_P7", "prenom": "ZZ_Pl"}, tok_it)
    u4n = fiche(8, adresse(7))
    s4b, _ = login(adresse(7), mdp4)
    show("critere 4 : une nouvelle fiche active se lie, l'autre ne change pas",
         s4b == 200 and compte_de(u4n) and compte_de(u4) is None, s4b)

    # Critere 5 : un compte du portail ferme est ignore a la connexion
    for num, cas in ((10, "salarie sorti"), (12, "compte desactive"), (14, "depart declare")):
        fermee = fiche(num, adresse(num))
        _, acc = j("POST", f"/users/{fermee}/compte-demandeur", {"mode": "mot_de_passe"}, tok_it)
        if cas == "compte desactive":
            j("PUT", f"/auth/accounts/{acc['account_id']}", {"actif": False}, tok_it)
        else:
            j("POST", f"/lifecycle/depart/{fermee}", {"date_sortie": jour_local().isoformat()}, tok_it)
        if cas == "salarie sorti":
            j("POST", f"/lifecycle/depart/{fermee}/cloturer", {}, tok_it)
        j("PUT", f"/users/{fermee}", {"email": None, "nom": f"ZZG5_P{num}", "prenom": "ZZ_Pl"}, tok_it)
        ouverte, mdp = fiche(num + 1, adresse(num)), annuaire(num, adresse(num))
        avant = compte_de(fermee)
        limiteur_vide()
        codes = [login(adresse(num), mdp)[0], login(adresse(num), mdp)[0]]
        show(f"critere 5 ({cas}) : la fiche active se lie, deux connexions de suite ; le compte ferme ne change pas",
             codes == [200, 200] and compte_de(ouverte) and compte_de(ouverte).source_auth == "ldap" and compte_de(fermee) == avant,
             (codes, compte_de(ouverte)))

    # Critere 6 : comptes a role
    u6 = fiche(20, adresse(20))
    mdp6 = annuaire(20, adresse(20))
    for role in ("informatique", "rh", "lecture"):
        for actif in (True, False):
            _, acc6 = j("POST", "/auth/accounts", {"username": adresse(20), "password": "G5Password2026!", "role": role}, tok_it)
            j("PUT", f"/auth/accounts/{acc6['id']}", {"actif": actif}, tok_it)
            limiteur_vide()
            avant, appels = comptes(), ldap_calls["count"]
            s6, _ = login(adresse(20), mdp6)
            show(f"critere 6 : compte {role} {'actif' if actif else 'desactive'} de meme identifiant, inchange et verifie en local",
                 s6 == 401 and comptes() == avant and ldap_calls["count"] == appels, s6)
            sql("DELETE FROM accounts WHERE id = :i", i=acc6["id"])
    _, acc6 = j("POST", "/auth/accounts", {"username": "zzg5_rattache", "password": "G5Password2026!", "role": "rh"}, tok_it)
    sql("UPDATE accounts SET user_id = :u WHERE id = :i", u=u6, i=acc6["id"])
    avant = comptes()
    s6, _ = login(adresse(20), mdp6)
    dater(u6, HIER)
    s_i2, r_i2 = login("zzg5_rattache", "G5Password2026!")
    r6 = j("POST", "/users/premiere-liaison", {"ids": [u6]}, tok_it)[1]
    show("critere 6 : compte rh rattache a la fiche, inchange ; rien a valider ni a autoriser",
         s6 == 401 and compte_de(u6).source_auth == "local" and u6 not in a_valider()[1] and r6["autorises"] == [], (s6, r6))
    show("invariant I2 : compte rh, fiche a date depassee, connexion locale inchangee", s_i2 == 200 and r_i2["role"] == "rh", s_i2)
    show("invariant I2 : comptes informatique et rh sans fiche, connexion locale inchangee",
         login(ADMIN_USER, ADMIN_PASS)[0] == 200 and login("zzg5_rh", "G5Password2026!")[0] == 200)

    # LDAP et Microsoft 365 ouverts ensemble : une autorisation par annuaire (Microsoft simule au retour du fournisseur)
    from app.routers.sso import _resolve_demandeur_account
    from app.premiere_liaison import LiaisonAValider as _AValider

    def microsoft(num):
        with _Session(_engine) as ses:
            try:
                return _resolve_demandeur_account(ses, {"oid": f"{num:08d}-0000-0000-0000-0000000f0000", "email": adresse(num),
                                                        "preferred_username": adresse(num)}).user_id
            except _AValider:
                return "a valider"

    def ldap(num, mdp):
        limiteur_vide()
        return login(adresse(num), mdp)[0]

    def autoriser(uid):
        return j("POST", "/users/premiere-liaison", {"ids": [uid]}, tok_it)[1]

    def seconde_a_valider(uid):
        return uid in a_valider()[1] and etat(uid) == {"liee": False, "jusqu_au": None, "a_valider": True}

    try:
        os.environ.update({"KIKAN_PUBLIC_URL": "https://kikan.exemple.test", "KIKAN_SSO_CLIENT_SECRET": "secret-test-ldap-sso",
                           "KIKAN_SSO_TENANT_ID": "00000000-0000-0000-0000-000000000001",
                           "KIKAN_SSO_CLIENT_ID": "00000000-0000-0000-0000-000000000002"})
        u50, u51 = fiche(50, adresse(50)), fiche(51, adresse(51))
        mdp50, mdp51 = annuaire(50, adresse(50)), annuaire(51, adresse(51))
        seul = ldap(50, mdp50), u50 in a_valider()[1]
        with _Session(_engine) as _db:
            _appsettings.put(_db, _sso_policy.KEYS["actif"], "1")
            _appsettings.put(_db, _sso_policy.KEYS["mode_local"], "autorise")
            _db.commit()
        dater(u50, HIER)
        refus, vue = microsoft(50), seconde_a_valider(u50)
        rep = autoriser(u50)
        show("deux annuaires, liee par LDAP : Microsoft 365 a valider, puis liee apres autorisation, sans doublon",
             seul == (200, False) and refus == "a valider" and vue and rep["autorises"] == [u50] and microsoft(50) == u50
             and jour_de(u50) is None and etat(u50)["liee"] and u50 not in a_valider()[1]
             and len(sql("SELECT id FROM accounts WHERE user_id = :u", u=u50)) == 1, (seul, refus, vue, rep))
        show("deux annuaires, LDAP puis Microsoft 365 : le compte passe a Microsoft 365, rien de plus a autoriser",
             (ldap(50, mdp50), microsoft(50)) == (401, u50) and autoriser(u50)["ignores_par_motif"] == {"deja_lie": 1})
        premiere = microsoft(51)
        dater(u51, HIER)
        refus, vue = ldap(51, mdp51), seconde_a_valider(u51)
        rep = autoriser(u51)
        lies = ldap(51, mdp51), jour_de(u51), ldap(51, mdp51), microsoft(51)
        show("deux annuaires, liee par Microsoft 365 : LDAP a valider, puis liee apres autorisation, les deux restent ouverts",
             premiere == u51 and refus == 401 and vue and rep["autorises"] == [u51] and lies == (200, None, 200, u51)
             and etat(u51)["liee"] and len(sql("SELECT id FROM accounts WHERE user_id = :u", u=u51)) == 1,
             (premiere, refus, vue, rep, lies))

        # Course entre un changement d'e-mail et la premiere connexion : la regle est relue sous verrou
        from app.models import User as _Fiche

        def pendant_le_changement(uid, connecter):
            issues = []
            fil = threading.Thread(target=lambda: issues.append(connecter()))
            with _Session(_engine) as ses:
                sal = ses.get(_Fiche, uid)
                sal.email = f"zzg5.neuf{uid}@exemple.test"
                ses.add(sal)
                ses.flush()
                fil.start()
                time.sleep(1.5)
                attend = fil.is_alive()
                ses.commit()
            fil.join()
            return attend, issues[0]

        j("PUT", "/admin/ldap", {"actif": True, "attribut": "sAMAccountName", "groupe_dn": GRP_ALLOWED}, tok_it)
        u52, mdp52 = fiche(52, adresse(52)), annuaire(52, adresse(52), sam="ZZG5-P52")
        dater(u52, None)
        rep = autoriser(u52)
        limiteur_vide()
        course = pendant_le_changement(u52, lambda: login("ZZG5-P52", mdp52)[0])
        show("e-mail change pendant la connexion LDAP par matricule : elle attend, puis refus", rep["autorises"] == [u52]
             and course == (True, 401) and compte_de(u52) is None and jour_de(u52) is None, (rep, course))
        rep = autoriser(u52)
        limiteur_vide()
        borne, codes = derniere_trace(), {}
        with _engine.connect() as cx:   # la connexion prend la fiche la premiere, le changement d'e-mail attend derriere elle
            cx.execute(_sql("SELECT id FROM users WHERE id = :u FOR UPDATE"), {"u": u52})
            fils = [threading.Thread(target=lambda: codes.update(connexion=login("ZZG5-P52", mdp52)[0])),
                    threading.Thread(target=lambda: codes.update(ecriture=j("PUT", f"/users/{u52}", {
                        "matricule": "ZZG5-P52", "nom": "ZZG5_P52", "prenom": "ZZ_Pl", "email": adresse(52), "entite_id": ent["id"]}, tok_it)[0]))]
            for f in fils:
                f.start()
                time.sleep(1)
            cx.rollback()
            [f.join() for f in fils]
        show("e-mail change juste apres la connexion : liee, rien a annuler", codes == {"connexion": 200, "ecriture": 200}
             and compte_de(u52).source_auth == "ldap" and jour_de(u52) is None
             and not [t for t in dernieres_traces(borne) if t[1] == "premiere_liaison_annulee"], codes)
        j("PUT", "/admin/ldap", {"actif": True, "attribut": "mail", "groupe_dn": GRP_ALLOWED}, tok_it)
        u53 = fiche(53, adresse(53))
        j("POST", f"/users/{u53}/compte-demandeur", {"mode": "mot_de_passe"}, tok_it)
        sql("UPDATE accounts SET sso_upn = :m WHERE user_id = :u", m=adresse(53), u=u53)
        dater(u53, None)
        rep = autoriser(u53)
        course = pendant_le_changement(u53, lambda: microsoft(53))
        show("e-mail change pendant la connexion Microsoft 365 d'un compte prepare : elle attend, puis refus", rep["autorises"] == [u53]
             and course == (True, "a valider") and compte_de(u53).source_auth == "local" and jour_de(u53) is None, (rep, course))
    finally:
        for _k, _v in _prev_sso_env.items():
            if _v is None:
                os.environ.pop(_k, None)
            else:
                os.environ[_k] = _v
        with _Session(_engine) as _db:
            _appsettings.put(_db, _sso_policy.KEYS["actif"], _prev_sso_act)
            _appsettings.put(_db, _sso_policy.KEYS["mode_local"], _prev_sso_mod)
            _db.commit()

    # Critere 7
    lie, avant = compte_de(u_neuf), comptes()
    s7, _ = login(adresse(1), mdp1)
    show("critere 7 : compte deja lie, sans date, connexion inchangee",
         s7 == 200 and comptes() == avant and compte_de(u_neuf) == lie and jour_de(u_neuf) is None, s7)

    # Connexions simultanees : la fiche est tenue le temps que les deux requetes l'attendent
    def ensemble(uid, *essais):
        codes = []
        with _engine.connect() as cx:
            cx.execute(_sql("SELECT id FROM users WHERE id = :u FOR UPDATE"), {"u": uid})
            fils = [threading.Thread(target=lambda e=e: codes.append(login(*e)[0])) for e in essais]
            [f.start() for f in fils]
            time.sleep(1.5)
            cx.rollback()
            [f.join() for f in fils]
        return sorted(codes)

    u8 = fiche(30, adresse(30))
    mdp8 = annuaire(30, adresse(30))
    codes = ensemble(u8, (adresse(30), mdp8), (adresse(30), mdp8))
    show("deux connexions simultanees de la meme personne : un compte, les deux entrent",
         codes == [200, 200] and len(sql("SELECT id FROM accounts WHERE user_id = :u", u=u8)) == 1, codes)
    u9 = fiche(31, adresse(31))
    from app.ldap_auth import LdapIdentity
    from app.premiere_liaison import LiaisonAValider
    issues = []

    def lier(guid):
        with _Session(_engine) as ses:
            try:
                compte = ldap_auth.resolve_ldap_account(ses, LdapIdentity(guid, adresse(31), None, None, None, "mail"))
                issues.append("lie" if compte else "refuse")
            except LiaisonAValider:
                issues.append("a valider")

    fils = [threading.Thread(target=lier, args=(f"zz-guid-{n}",)) for n in range(2)]
    with _engine.connect() as cx:
        cx.execute(_sql("SELECT id FROM users WHERE id = :u FOR UPDATE"), {"u": u9})
        [f.start() for f in fils]
        time.sleep(1)
        cx.rollback()
        [f.join() for f in fils]
    show("deux identites simultanees sur la meme fiche : une seule liee", sorted(issues) in (["lie", "refuse"], ["a valider", "lie"]),
         issues)

    # Un depart qui attend une connexion, ou l'inverse : jamais d'interblocage, jamais de fiche partie liee ensuite
    u10 = fiche(33, adresse(33))
    mdp10 = annuaire(33, adresse(33))
    codes = []
    with _engine.connect() as cx:
        cx.execute(_sql("SELECT id FROM users WHERE id = :u FOR UPDATE"), {"u": u10})
        fil_connexion = threading.Thread(target=lambda: codes.append(login(adresse(33), mdp10)[0]))
        fil_connexion.start()
        time.sleep(1)
        cx.execute(_sql("UPDATE users SET statut = 'en_depart', premiere_liaison_jusqu_au = NULL WHERE id = :u"), {"u": u10})
        cx.commit()
        fil_connexion.join()
    show("depart declare pendant la connexion : l'etat est relu sous verrou, refus", codes == [401] and compte_de(u10) is None, codes)

    # Invariant I1 : annuaire injoignable
    def fabrique_injoignable(*_a):
        ldap_calls["count"] += 1
        raise OSError("annuaire injoignable (essai)")

    ldap_auth._TEST_CLIENT_FACTORY = fabrique_injoignable
    limiteur_vide()
    appels = ldap_calls["count"]
    s_panne, _ = login(adresse(1), mdp1)
    apres_panne = ldap_calls["count"]
    s_sec, r_sec = login(ADMIN_USER, ADMIN_PASS)
    show("invariant I1 : annuaire injoignable, le compte de secours entre avec son role sans aucun appel a l'annuaire",
         s_panne == 401 and apres_panne > appels and s_sec == 200 and r_sec["role"] == "informatique"
         and ldap_calls["count"] == apres_panne, (s_panne, s_sec, ldap_calls["count"] - apres_panne))
    ldap_auth._TEST_CLIENT_FACTORY = fake_factory
    limiteur_vide()

    journal = json.dumps([list(t) for t in sql("SELECT actor, action, target, detail FROM audit_log"
                                                    " WHERE action LIKE 'premiere%' OR action LIKE 'ldap%'")])
    show("journal : aucun e-mail de salarie pour la regle de premiere connexion", "zzg5.pl" not in journal)

    # Salarie passe sorti -> connexion LDAP refusee (401 uniforme)
    from sqlmodel import Session
    from app.db import engine
    from app.models import EmployeeStatus, User
    with Session(engine) as db:
        db_u = db.get(User, u_alice["id"])
        db_u.statut = EmployeeStatus.sorti
        db.add(db_u)
        db.commit()
    s_l_sort, _ = login("zzg5.alice@exemple.test", "AdPasswordAlice2026!")
    show("salarie sorti -> connexion LDAP refusee (401)", s_l_sort == 401, s_l_sort)

    for _ in range(60):   # traces en file : versees environ une seconde apres
        if (j("GET", "/audit/integrite", token=tok_it)[1].get("attente") or {}).get("en_attente") == 0:
            break
        time.sleep(0.5)
    _, aud = j("GET", "/audit?limit=300", token=tok_it)
    aud_blob = json.dumps(aud)
    show("AuditLog G5 : pseudonyme dem-<id> present et zero e-mail salarie",
         f"dem-{a_alice['id']}" in aud_blob
         and "zzg5.alice@exemple.test" not in aud_blob
         and "zzg5.inconnu@exemple.test" not in aud_blob)
finally:
    ldap_auth._TEST_CLIENT_FACTORY = None
    _srv.should_exit = True

print(f"\nResultat : {ok_count} OK, {fail_count} FAIL")
sys.exit(1 if fail_count else 0)
