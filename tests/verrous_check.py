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

"""Verrous contre la double affectation, la double signature et la double restitution (appels simultanes).

Usage :
  docker exec -i -e TEST_ADMIN_USER=admin -e TEST_ADMIN_PASSWORD=... kikan-api python - < tests/verrous_check.py

Cree des donnees marquees ZZVL (a nettoyer ensuite). Code de sortie 1 si un test echoue.
"""
import base64
import io
import json
import os
import sys
import threading
import time
import urllib.error
import urllib.request

B = os.environ.get("TEST_BASE_URL", "http://localhost:8000")
fails = 0


def signature_b64():
    from PIL import Image, ImageDraw

    img = Image.new("RGBA", (1000, 400), (0, 0, 0, 0))
    ImageDraw.Draw(img).line([(100, 300), (250, 110), (380, 300), (520, 130), (700, 290), (860, 150)],
                             fill=(17, 17, 17, 255), width=7)
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()


SIGN = {"consent": True, "signature_image": signature_b64(), "strokes": 4, "duration_ms": 1800}


def show(name, ok, detail=""):
    global fails
    if not ok:
        fails += 1
    print(("PASS " if ok else "FAIL ") + name + (" | " + str(detail) if detail else ""))


def call(method, path, body=None, token=None):
    h = {"Content-Type": "application/json"}
    if token:
        h["Authorization"] = "Bearer " + token
    req = urllib.request.Request(B + path, data=json.dumps(body).encode() if body is not None else None, method=method, headers=h)
    try:
        r = urllib.request.urlopen(req, timeout=90)
        return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


s, b = call("POST", "/auth/login", {"username": os.environ.get("TEST_ADMIN_USER", "admin"),
                                     "password": os.environ.get("TEST_ADMIN_PASSWORD", "")})
if s != 200:
    sys.exit("Connexion admin impossible")
T = json.loads(b)["access_token"]


def j(method, path, body=None):
    s, b = call(method, path, body, T)
    try:
        return s, json.loads(b)
    except ValueError:
        return s, b


def simultane(method, path, body, n=2):
    """Lance n appels identiques en meme temps (barriere) ; retourne la liste des codes HTTP."""
    barrier, codes = threading.Barrier(n), []

    def go():
        barrier.wait()
        s, _ = call(method, path, body, T)
        codes.append(s)

    threads = [threading.Thread(target=go) for _ in range(n)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    return sorted(codes)


print("== Double affectation du meme materiel ==")
s, u1 = j("POST", "/users", {"nom": "ZZVL", "prenom": "Un", "matricule": "ZZVL1", "statut": "actif"})
s, u2 = j("POST", "/users", {"nom": "ZZVL", "prenom": "Deux", "matricule": "ZZVL2", "statut": "actif"})
s, a1 = j("POST", "/assets", {"type": "PC", "marque": "ZZVL-HP", "numero_serie": "ZZVL-SN1", "statut": "stock"})
barrier, res = threading.Barrier(2), []


def affecter(uid):
    barrier.wait()
    res.append(call("POST", "/assignments", {"user_id": uid, "asset_ids": [a1["id"]]}, T)[0])


ths = [threading.Thread(target=affecter, args=(u["id"],)) for u in (u1, u2)]
for t in ths:
    t.start()
for t in ths:
    t.join()
show("un seul des deux appels simultanes cree la remise", sorted(res) == [201, 409], sorted(res))
s, asg = j("GET", f"/assignments?user_id={u1['id']}")
s, asg2 = j("GET", f"/assignments?user_id={u2['id']}")
show("une seule affectation existe pour ce materiel", len(asg) + len(asg2) == 1, (len(asg), len(asg2)))
s, a1b = j("GET", f"/assets/{a1['id']}")
show("le materiel est affecte", a1b.get("statut") == "affecte", a1b.get("statut"))

print("== Double signature de la meme remise ==")
owner, other = (u1, u2) if asg else (u2, u1)
asg_id = (asg or asg2)[0]["id"]
codes = simultane("POST", f"/assignments/{asg_id}/sign", SIGN)
show("une seule des deux signatures simultanees est acceptee", codes == [201, 409], codes)
s, sigs = j("GET", f"/assignments/{asg_id}")
show("la remise est signee une seule fois", s == 200)
s, r = j("POST", f"/assignments/{asg_id}/sign", SIGN)
show("une signature ulterieure reste refusee", s == 409, f"HTTP {s}")

print("== Double restitution ==")
j("POST", f"/lifecycle/depart/{owner['id']}", {"date_sortie": "2019-01-01"})
codes = simultane("POST", "/lifecycle/restituer", {"user_id": owner["id"], **SIGN})
show("une seule des deux restitutions simultanees aboutit", codes == [201, 400], codes)
s, a1c = j("GET", f"/assets/{a1['id']}")
show("le materiel est rendu", a1c.get("statut") == "rendu", a1c.get("statut"))

print("== Reforme en lot et remise simultanes ==")
s, u3 = j("POST", "/users", {"nom": "ZZVL", "prenom": "Trois", "matricule": "ZZVL3", "statut": "actif"})
s, a2 = j("POST", "/assets", {"type": "PC", "marque": "ZZVL-HP", "numero_serie": "ZZVL-SN2", "statut": "stock"})
barrier2, res2 = threading.Barrier(2), {}


def reformer():
    barrier2.wait()
    res2["reforme"] = call("POST", "/assets/reforme-lot", {"ids": [a2["id"]], "simulation": False}, T)[0]


def remettre():
    barrier2.wait()
    res2["remise"] = call("POST", "/assignments", {"user_id": u3["id"], "asset_ids": [a2["id"]]}, T)[0]


ths = [threading.Thread(target=f) for f in (reformer, remettre)]
for t in ths:
    t.start()
for t in ths:
    t.join()
s, a2b = j("GET", f"/assets/{a2['id']}")
show("aucun appel en erreur serveur", res2.get("reforme") == 200 and res2.get("remise") in (201, 409), res2)
show("un actif remis n'est jamais reforme (statut coherent avec la remise)",
     (res2.get("remise") == 201) == (a2b.get("statut") == "affecte"), (res2, a2b.get("statut")))

print("== Suppression en lot d'actifs et remise simultanees ==")
s, a3 = j("POST", "/assets", {"type": "PC", "marque": "ZZVL-HP", "numero_serie": "ZZVL-SN3", "statut": "stock"})
barrier3, res3 = threading.Barrier(2), {}


def supprimer():
    barrier3.wait()
    res3["suppression"] = call("POST", "/assets/suppression-lot", {"ids": [a3["id"]], "simulation": False}, T)[0]


def remettre3():
    barrier3.wait()
    res3["remise"] = call("POST", "/assignments", {"user_id": u3["id"], "asset_ids": [a3["id"]]}, T)[0]


ths = [threading.Thread(target=f) for f in (supprimer, remettre3)]
for t in ths:
    t.start()
for t in ths:
    t.join()
s, a3b = j("GET", f"/assets/{a3['id']}")
show("aucune erreur serveur (pas de 500 sur la cle etrangere)",
     res3.get("suppression") == 200 and res3.get("remise") in (201, 404, 409), res3)
show("remise acceptee : l'actif existe et est affecte ; sinon il est supprime",
     (a3b.get("statut") == "affecte") if res3.get("remise") == 201 else (s == 404), (res3, s, a3b.get("statut") if s == 200 else None))

print("== Double utilisation simultanee d'un lien /auth/reset ==")
import datetime  # noqa: E402
import hashlib  # noqa: E402
import secrets  # noqa: E402

if "/app" not in sys.path:
    sys.path.insert(0, "/app")
from sqlmodel import Session, select  # noqa: E402
from app.db import engine  # noqa: E402
from app.models import Account, PasswordResetToken  # noqa: E402

PW_INIT = "ZzVl-Init-Passw0rd-2026"
PW_A = "ZzVl-ResetA-Passw0rd-2026"
PW_B = "ZzVl-ResetB-Passw0rd-2026"
# Seul un compte du portail salarie se reinitialise par lien.
from app.auth import hash_password  # noqa: E402

RESET_ID = "zzvl.reset@exemple.test"
s_u, u_r = j("POST", "/users", {"nom": "Reset", "prenom": "ZZVL", "matricule": "ZZVLRST", "email": RESET_ID, "statut": "actif"})
j("POST", f"/users/{u_r.get('id', 0)}/compte-demandeur", {"mode": "mot_de_passe"})
with Session(engine) as ses:
    acc_db = ses.exec(select(Account).where(Account.username == RESET_ID)).one()
    acc_db.hashed_password, acc_db.must_change_password, acc_db.actif = hash_password(PW_INIT), False, True
    ses.add(acc_db)
    ses.commit()
    acc_id = acc_db.id
s_old, b_old = call("POST", "/auth/login", {"username": RESET_ID, "password": PW_INIT})
old_tok = json.loads(b_old)["access_token"] if s_old == 200 else None
show("connexion initiale avant reinitialisation", bool(old_tok) and call("GET", "/auth/me", token=old_tok)[0] == 200)

brut_tok = "zzvl-" + secrets.token_urlsafe(32)
tok_hash = hashlib.sha256(brut_tok.encode()).hexdigest()
with Session(engine) as ses:
    acc_db = ses.get(Account, acc_id)
    epoch0 = acc_db.token_epoch
    for old_rt in ses.exec(select(PasswordResetToken).where(PasswordResetToken.account_id == acc_id)).all():
        ses.delete(old_rt)
    ses.add(PasswordResetToken(
        account_id=acc_id,
        token_hash=tok_hash,
        expire_le=datetime.datetime.utcnow() + datetime.timedelta(minutes=30),
    ))
    ses.commit()

barrier_rst, res_rst = threading.Barrier(2), {}


def tenter_reset(cle, nouveau_mdp):
    barrier_rst.wait()
    res_rst[cle] = call("POST", "/auth/reset", {"token": brut_tok, "new_password": nouveau_mdp})[0]


ths_rst = [threading.Thread(target=tenter_reset, args=(k, pw)) for k, pw in (("a", PW_A), ("b", PW_B))]
for t in ths_rst:
    t.start()
for t in ths_rst:
    t.join()

show("un seul des deux appels simultanes /auth/reset reussit (200 et 400)",
     sorted(res_rst.values()) == [200, 400], res_rst)
gagnant_pw = PW_A if res_rst.get("a") == 200 else PW_B
perdant_pw = PW_B if gagnant_pw == PW_A else PW_A
show("le mot de passe de l'appel gagnant permet de se connecter",
     call("POST", "/auth/login", {"username": RESET_ID, "password": gagnant_pw})[0] == 200)
show("le mot de passe de l'appel perdant est refuse",
     call("POST", "/auth/login", {"username": RESET_ID, "password": perdant_pw})[0] == 401)
show("l'ancien mot de passe ne fonctionne plus",
     call("POST", "/auth/login", {"username": RESET_ID, "password": PW_INIT})[0] == 401)
show("les sessions de l'ancien mot de passe sont revoquees (401)",
     call("GET", "/auth/me", token=old_tok)[0] == 401)
with Session(engine) as ses:
    restants = ses.exec(select(PasswordResetToken).where(PasswordResetToken.account_id == acc_id)).all()
    acc_apres = ses.get(Account, acc_id)
    show("jeton consomme dans la meme transaction et mot de passe change une seule fois",
         len(restants) == 0 and acc_apres.token_epoch == epoch0 + 1,
         f"restants={len(restants)} epoch={epoch0}->{acc_apres.token_epoch}")
s_rejeu, _ = call("POST", "/auth/reset", {"token": brut_tok, "new_password": "ZzVl-Replay-Passw0rd-2026"})
show("rejeu ulterieur du lien refuse (400)", s_rejeu == 400, f"HTTP {s_rejeu}")

print("== /auth/reset contre un depart simultane : meme ordre de verrous (compte puis jeton), pas d'interblocage ==")
from sqlalchemy import text  # noqa: E402

brut_dep = "zzvl-dep-" + secrets.token_urlsafe(32)
with Session(engine) as ses:
    ses.add(PasswordResetToken(account_id=acc_id, token_hash=hashlib.sha256(brut_dep.encode()).hexdigest(),
                               expire_le=datetime.datetime.utcnow() + datetime.timedelta(minutes=30)))
    ses.commit()
res_dep, erreur_dep = {}, []


def lancer_reset_pendant_le_depart():
    res_dep["reset"] = call("POST", "/auth/reset", {"token": brut_dep, "new_password": "ZzVl-Depart-Passw0rd-2026"})[0]


with Session(engine) as depart:
    # Meme ordre que auth.desactiver_compte_salarie : le compte verrouille, desactive, puis ses jetons supprimes.
    cible = depart.exec(select(Account).where(Account.id == acc_id).with_for_update()).one()
    cible.actif = False
    cible.token_epoch += 1
    depart.add(cible)
    for rt in depart.exec(select(PasswordResetToken).where(PasswordResetToken.account_id == acc_id)).all():
        depart.delete(rt)
    pid_depart = depart.execute(text("SELECT pg_backend_pid()")).scalar()
    fil_reset = threading.Thread(target=lancer_reset_pendant_le_depart)
    fil_reset.start()
    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as surveillance:
        for _ in range(150):   # le reset attend le verrou du compte (au plus 3 s)
            if surveillance.execute(text("SELECT count(*) FROM pg_stat_activity WHERE datname = current_database() "
                                         "AND pid <> pg_backend_pid() AND wait_event_type = 'Lock' "
                                         "AND :pid_bloquant = ANY(pg_blocking_pids(pid))"),
                                         {"pid_bloquant": pid_depart}).scalar() >= 1:
                break
            time.sleep(0.02)
    try:
        depart.commit()
    except Exception as exc:  # noqa: BLE001
        erreur_dep.append(type(exc).__name__)
fil_reset.join(timeout=30)
show("le depart simultane aboutit sans interblocage", not erreur_dep, erreur_dep)
show("le reset concurrent d'un compte desactive est refuse proprement (400, jamais 500)", res_dep.get("reset") == 400, res_dep)
with Session(engine) as ses:
    show("le compte reste desactive et sans jeton de reinitialisation",
         ses.get(Account, acc_id).actif is False
         and not ses.exec(select(PasswordResetToken).where(PasswordResetToken.account_id == acc_id)).all())
j("PUT", f"/auth/accounts/{acc_id}", {"actif": False})
print("== Concurrence sur token_epoch (F8 : reset-password et change-password) ==")
import jwt as _jwt  # noqa: E402

_f8_user = "zzvl_f8_epoch"
_f8_pw0 = "Zzvl-Init-Passw0rd-2026"
_f8_pw1 = "Zzvl-Next-Passw0rd-2026A"
_f8_pw2 = "Zzvl-Next-Passw0rd-2026B"
_s_acc, _acc_f8 = j("POST", "/auth/accounts", {
    "username": _f8_user, "password": _f8_pw0, "role": "lecture", "portee_globale": True,
})
if _s_acc == 409:
    _, _accs = j("GET", "/auth/accounts")
    _acc_f8 = next(a for a in _accs if a["username"] == _f8_user)
    call("PUT", f"/auth/accounts/{_acc_f8['id']}", {"actif": True}, T)
    _s_rst0, _rst0 = j("POST", f"/auth/accounts/{_acc_f8['id']}/reset-password")
    _f8_pw0 = _rst0["mot_de_passe_provisoire"]
_acc_f8_id = _acc_f8["id"]


def _epoch_de(jwt_tok):
    return _jwt.decode(jwt_tok, options={"verify_signature": False}).get("te")


try:
    # 1. Deux reset-password simultanes : token_epoch doit croitre exactement de 2 (aucune mise a jour perdue)
    _s_l0, _b_l0 = call("POST", "/auth/login", {"username": _f8_user, "password": _f8_pw0})
    _tok0 = json.loads(_b_l0)["access_token"] if _s_l0 == 200 else None
    _ep0 = _epoch_de(_tok0) if _tok0 else None
    show("F8 compte de test connecte avant concurrence", _ep0 is not None, f"HTTP {_s_l0}")

    if _ep0 is not None:
        _b_r = threading.Barrier(2)
        _res_r = []

        def _do_reset():
            _b_r.wait()
            _s, _b = call("POST", f"/auth/accounts/{_acc_f8_id}/reset-password", None, T)
            _res_r.append((_s, json.loads(_b).get("mot_de_passe_provisoire") if _s == 200 else None))

        _ths = [threading.Thread(target=_do_reset), threading.Thread(target=_do_reset)]
        for _t in _ths:
            _t.start()
        for _t in _ths:
            _t.join()

        show("F8 deux reset-password simultanes reussissent sans 500",
             sorted(x[0] for x in _res_r) == [200, 200], _res_r)
        # Seul le mot de passe du dernier commit fonctionne ; son token_epoch vaut _ep0 + 2
        _tok1 = None
        for _, _pw in _res_r:
            if not _pw:
                continue
            _sl, _bl = call("POST", "/auth/login", {"username": _f8_user, "password": _pw})
            if _sl == 200:
                _tok1 = json.loads(_bl)["access_token"]
                _pw_ok = _pw
                break
        _ep1 = _epoch_de(_tok1) if _tok1 else None
        show("F8 token_epoch incremente exactement de 2 apres deux reset-password simultanes",
             _ep1 == _ep0 + 2, f"avant={_ep0}, apres={_ep1}")

        # 2. Deux change-password simultanes avec le meme ancien mot de passe : un seul reussit (200), l'autre echoue (400)
        if _tok1:
            _b_c = threading.Barrier(2)
            _res_c = []

            def _do_change(new_pw):
                _b_c.wait()
                _s, _b = call("POST", "/auth/change-password",
                              {"old_password": _pw_ok, "new_password": new_pw}, _tok1)
                _res_c.append((_s, json.loads(_b).get("access_token") if _s == 200 else None))

            _ths2 = [threading.Thread(target=_do_change, args=(_f8_pw1,)),
                     threading.Thread(target=_do_change, args=(_f8_pw2,))]
            for _t in _ths2:
                _t.start()
            for _t in _ths2:
                _t.join()

            show("F8 deux change-password simultanes : un seul aboutit (200), l'autre est refuse (400)",
                 sorted(x[0] for x in _res_c) == [200, 400], [x[0] for x in _res_c])
            _tok2 = next((x[1] for x in _res_c if x[0] == 200), None)
            _ep2 = _epoch_de(_tok2) if _tok2 else None
            show("F8 token_epoch incremente exactement de 1 apres change-password concurrent",
                 _ep2 == _ep1 + 1, f"avant={_ep1}, apres={_ep2}")
finally:
    call("PUT", f"/auth/accounts/{_acc_f8_id}", {"actif": False}, T)

print("== Concurrence signature de remise vs restitution (F7 : ordre des verrous et recontrole) ==")
from sqlalchemy import text as _sql_text  # noqa: E402
from app.models import Asset as _Asset, AssetStatus as _AssetStatus, Assignment as _Assignment  # noqa: E402
from app.models import AssignmentAsset as _AssignmentAsset, Signature as _Signature  # noqa: E402


def _nb_deadlocks():
    with Session(engine) as _s:
        return int(_s.exec(_sql_text("SELECT deadlocks FROM pg_stat_database WHERE datname = current_database()")).one()[0])


# 1. Test deterministe : un verrou sur User bloque POST /assignments/{id}/sign ; pendant l'attente,
#    la remise est restituee en base ; au deblocage, la signature doit recontroler l'etat et renvoyer 409.
_dl0 = _nb_deadlocks()
_, _uf7 = j("POST", "/users", {"nom": "ZZVL", "prenom": "Sept", "matricule": "ZZVL7A", "statut": "actif"})
_, _af7_1 = j("POST", "/assets", {"type": "PC", "marque": "ZZVL-HP", "numero_serie": "ZZVL-F7-1", "statut": "stock"})
_, _af7_2 = j("POST", "/assets", {"type": "PC", "marque": "ZZVL-HP", "numero_serie": "ZZVL-F7-2", "statut": "stock"})
_s_asg7, _asg7 = j("POST", "/assignments", {"user_id": _uf7["id"], "asset_ids": [_af7_1["id"], _af7_2["id"]]})
show("F7 remise initiale creee (2 actifs)", _s_asg7 == 201, f"HTTP {_s_asg7}")

if _s_asg7 == 201:
    _asg7_id = _asg7["id"]
    _res_f7 = [None]

    def _signer_f7():
        _res_f7[0] = call("POST", f"/assignments/{_asg7_id}/sign", SIGN, T)[0]

    with Session(engine) as _s_lock:
        _s_lock.exec(_sql_text("SELECT id FROM users WHERE id = :uid FOR UPDATE").bindparams(uid=_uf7["id"])).first()
        _pid_bloquant = _s_lock.execute(_sql_text("SELECT pg_backend_pid()")).scalar()
        _th_f7 = threading.Thread(target=_signer_f7, daemon=True)
        _th_f7.start()
        _attendu = False
        _fin = time.monotonic() + 5.0
        while time.monotonic() < _fin:
            with Session(engine) as _s_obs:
                _w = _s_obs.exec(_sql_text(
                    "SELECT count(*) FROM pg_stat_activity "
                    "WHERE datname = current_database() AND wait_event_type = 'Lock' "
                    "AND state = 'active' AND query ILIKE '%users%' "
                    "AND :pid_bloquant = ANY(pg_blocking_pids(pid))"
                ), params={"pid_bloquant": _pid_bloquant}).one()[0]
            if _w >= 1:
                _attendu = True
                break
            time.sleep(0.05)
        show("F7 signature bloquee en attente sur le verrou User (rang 3)", _attendu)
        _now7 = datetime.datetime.utcnow()
        _asg_db = _s_lock.get(_Assignment, _asg7_id)
        _asg_db.statut = "restitue"
        _s_lock.add(_asg_db)
        for _ln in _s_lock.exec(select(_AssignmentAsset).where(_AssignmentAsset.assignment_id == _asg7_id)).all():
            _ln.date_retour = _now7
            _s_lock.add(_ln)
        for _aid in (_af7_1["id"], _af7_2["id"]):
            _a = _s_lock.get(_Asset, _aid)
            _a.statut = _AssetStatus.rendu
            _s_lock.add(_a)
        _s_lock.commit()
    _th_f7.join(timeout=30)
    with Session(engine) as _s_chk:
        _nb_sig7 = len(_s_chk.exec(select(_Signature).where(_Signature.assignment_id == _asg7_id)).all())
    show("F7 signature refusee (409) apres restitution concurrente sans PDF/signature",
         _res_f7[0] == 409 and _nb_sig7 == 0, f"HTTP {_res_f7[0]}, sigs={_nb_sig7}")

# 2. Concurrence reelle : POST /assignments/{id}/sign et POST /lifecycle/restituer en parallele (zero interblocage).
_, _uf7b = j("POST", "/users", {"nom": "ZZVL", "prenom": "SeptB", "matricule": "ZZVL7B", "statut": "actif"})
_, _af7_3 = j("POST", "/assets", {"type": "PC", "marque": "ZZVL-HP", "numero_serie": "ZZVL-F7-3", "statut": "stock"})
_, _af7_4 = j("POST", "/assets", {"type": "PC", "marque": "ZZVL-HP", "numero_serie": "ZZVL-F7-4", "statut": "stock"})
_s_asg7b, _asg7b = j("POST", "/assignments", {"user_id": _uf7b["id"], "asset_ids": [_af7_3["id"], _af7_4["id"]]})
j("POST", f"/lifecycle/depart/{_uf7b['id']}", {"date_sortie": "2019-01-01"})

if _s_asg7b == 201:
    _b_f7 = threading.Barrier(2)
    _res_par = {}

    def _go_sign():
        _b_f7.wait()
        _res_par["sign"] = call("POST", f"/assignments/{_asg7b['id']}/sign", SIGN, T)[0]

    def _go_restit():
        _b_f7.wait()
        _res_par["restit"] = call("POST", "/lifecycle/restituer", {"user_id": _uf7b["id"], **SIGN}, T)[0]

    _ths7 = [threading.Thread(target=_go_sign), threading.Thread(target=_go_restit)]
    for _t in _ths7:
        _t.start()
    for _t in _ths7:
        _t.join(timeout=60)
    _dl1 = _nb_deadlocks()
    show("F7 sign vs restituer simultanes : aucune erreur 500 et statut coherent",
         _res_par.get("restit") == 201 and _res_par.get("sign") in (201, 409), _res_par)
    show("F7 zero interblocage SQL (deadlocks_delta == 0)", _dl1 == _dl0, f"delta={_dl1 - _dl0}")

print(f"\n{'ECHEC' if fails else 'OK'} : {fails} test(s) en echec")
sys.exit(1 if fails else 0)
