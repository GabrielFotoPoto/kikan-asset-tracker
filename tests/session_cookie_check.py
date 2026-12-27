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

"""Tests de la session par cookie HttpOnly : attributs du cookie, protection CSRF, jeton Bearer, deconnexion.

Usage (API sans planificateur : tests/planificateur-off.override.yml ; tests/run_all.sh session_cookie_check le fait) :
  docker compose -f docker-compose.yml -f tests/planificateur-off.override.yml up -d --force-recreate api
  docker exec -i -e TEST_ADMIN_USER=admin -e TEST_ADMIN_PASSWORD=... kikan-api python - < tests/session_cookie_check.py

Ne cree aucune donnee. Fichier ASCII uniquement. Code de sortie 1 si un test echoue.
"""
import json
import os
import sys
import urllib.error
import urllib.request

B = os.environ.get("TEST_BASE_URL", "http://localhost:8000")
ADMIN = os.environ.get("TEST_ADMIN_USER", "admin")
ADMIN_PW = os.environ.get("TEST_ADMIN_PASSWORD", "")
fails = 0


def show(name, ok, detail=""):
    global fails
    if not ok:
        fails += 1
    print(("PASS " if ok else "FAIL ") + name + (" | " + str(detail)[:150] if detail else ""))


def call(method, path, body=None, headers=None):
    h = {"Content-Type": "application/json", **(headers or {})}
    req = urllib.request.Request(B + path, data=json.dumps(body).encode() if body is not None else None,
                                 method=method, headers=h)
    try:
        r = urllib.request.urlopen(req, timeout=60)
        return r.status, r.read(), r.headers
    except urllib.error.HTTPError as e:
        return e.code, e.read(), e.headers


def session_cookie(headers):
    for line in headers.get_all("Set-Cookie") or []:
        if line.startswith("kikan_session="):
            return line
    return None


status, raw, hdrs = call("POST", "/auth/login", {"username": ADMIN, "password": ADMIN_PW})
show("connexion", status == 200, status)
line = session_cookie(hdrs)
show("le cookie de session est pose", line is not None)
flags = (line or "").lower()
show("cookie HttpOnly", "httponly" in flags, line)
show("cookie SameSite=Strict", "samesite=strict" in flags, line)
show("cookie limite a /api", "path=/api" in flags, line)
cookie = (line or "").split(";")[0]
bearer = json.loads(raw).get("access_token", "") if status == 200 else ""

# Lecture : le cookie suffit.
status, _, _ = call("GET", "/auth/me", headers={"Cookie": cookie})
show("GET /auth/me avec le seul cookie", status == 200, status)

# Ecriture par cookie : l'en-tete anti-CSRF est obligatoire.
body = {"old_password": "faux-mot-de-passe-1", "new_password": "un-autre-mot-de-passe-2"}
status, _, _ = call("POST", "/auth/change-password", body, {"Cookie": cookie})
show("ecriture par cookie sans en-tete anti-CSRF : 403", status == 403, status)
status, _, _ = call("POST", "/auth/change-password", body, {"Cookie": cookie, "X-Kikan-Request": "1"})
show("ecriture par cookie avec l'en-tete : traitee (400, ancien mot de passe faux)", status == 400, status)
status, _, _ = call("POST", "/auth/change-password", body, {"Cookie": cookie, "X-Kikan-Request": "0"})
show("en-tete anti-CSRF a une autre valeur : 403", status == 403, status)

# Jeton Bearer (scripts, tests) : toujours accepte, sans l'en-tete.
status, _, _ = call("GET", "/auth/me", headers={"Authorization": "Bearer " + bearer})
show("GET avec Bearer", status == 200, status)
status, _, _ = call("POST", "/auth/change-password", body, {"Authorization": "Bearer " + bearer})
show("ecriture avec Bearer sans en-tete anti-CSRF : traitee (400)", status == 400, status)

# Cookie invalide ou absent.
status, _, _ = call("GET", "/auth/me", headers={"Cookie": "kikan_session=pas-un-jeton"})
show("cookie invalide : 401", status == 401, status)
status, _, _ = call("GET", "/auth/me")
show("sans cookie ni jeton : 401", status == 401, status)

# Deconnexion : le cookie est efface.
status, _, hdrs = call("POST", "/auth/logout", headers={"X-Kikan-Request": "1"})
show("deconnexion : 204", status == 204, status)
line = (session_cookie(hdrs) or "").lower()
show("deconnexion : cookie efface", "max-age=0" in line or "1970" in line, line)

# Deconnexion : le jeton est revoque (une copie faite avant ne sert plus), les autres sessions du compte restent ouvertes.
_s1, _r1, _ = call("POST", "/auth/login", {"username": ADMIN, "password": ADMIN_PW})
_s2, _r2, _ = call("POST", "/auth/login", {"username": ADMIN, "password": ADMIN_PW})
tok_a, tok_b = (json.loads(_r1).get("access_token", ""), json.loads(_r2).get("access_token", "")) if _s1 == _s2 == 200 else ("", "")
show("deux sessions ouvertes, jetons distincts", bool(tok_a) and tok_a != tok_b)
status, _, _ = call("GET", "/auth/me", headers={"Authorization": "Bearer " + tok_a})
show("avant deconnexion : le jeton A est accepte", status == 200, status)
status, _, _ = call("POST", "/auth/logout", headers={"Authorization": "Bearer " + tok_a})
show("deconnexion avec le jeton A : 204", status == 204, status)
status, _, _ = call("GET", "/auth/me", headers={"Authorization": "Bearer " + tok_a})
show("apres deconnexion : le jeton A copie est refuse (401)", status == 401, status)
status, _, _ = call("GET", "/auth/me", headers={"Cookie": "kikan_session=" + tok_a})
show("apres deconnexion : meme refus par le cookie", status == 401, status)
status, _, _ = call("GET", "/auth/me", headers={"Authorization": "Bearer " + tok_b})
show("l'autre session du compte (jeton B) reste ouverte", status == 200, status)
status, _, _ = call("POST", "/auth/logout", headers={"Authorization": "Bearer " + tok_a})
show("deconnexion repetee avec le meme jeton : 204", status == 204, status)
status, _, _ = call("POST", "/auth/logout", headers={"Authorization": "Bearer pas-un-jeton"})
show("deconnexion avec un jeton invalide : 204 sans erreur", status == 204, status)
status, _, _ = call("POST", "/auth/logout", headers={"Cookie": "kikan_session=" + tok_b})
show("deconnexion par cookie (jeton B) : 204", status == 204, status)
status, _, _ = call("GET", "/auth/me", headers={"Authorization": "Bearer " + tok_b})
show("le jeton B est refuse apres sa propre deconnexion", status == 401, status)

# Tolerance d'horloge (app/jeton_session.py) : un recul de l'horloge du serveur juste apres une connexion (1,3 a 1,5 s mesures
# sous Docker Desktop charge) faisait refuser le jeton neuf ("Token invalide ou expire", echec intermittent d'echange_check).
import datetime  # noqa: E402
import secrets  # noqa: E402

sys.path.insert(0, "/app")
import jwt  # noqa: E402
from sqlmodel import Session, select  # noqa: E402

from app.auth import ALGO, SECRET  # noqa: E402
from app.db import engine  # noqa: E402
from app.jeton_session import TOLERANCE_HORLOGE_S  # noqa: E402
from app.models import Account, RevokedToken  # noqa: E402

with Session(engine) as s_:
    epoch = s_.exec(select(Account).where(Account.username == ADMIN.lower())).first().token_epoch


def jeton_emis_dans(secondes):
    now = datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(seconds=secondes)
    return jwt.encode({"sub": ADMIN, "act": ADMIN, "role": "informatique", "te": epoch, "jti": secrets.token_urlsafe(16),
                       "iat": now, "exp": now + datetime.timedelta(minutes=30)}, SECRET, algorithm=ALGO)


status, raw, _ = call("GET", "/auth/me", headers={"Authorization": "Bearer " + jeton_emis_dans(1.4)})
show("jeton emis juste avant un recul d'horloge de 1,4 s : accepte", status == 200, raw[:120])
status, _, _ = call("GET", "/auth/me", headers={"Authorization": "Bearer " + jeton_emis_dans(3600)})
show("jeton emis 1 h dans le futur : refuse (401)", status == 401, status)
claims_b = jwt.decode(tok_b, options={"verify_signature": False}) if tok_b else {"jti": "", "exp": 0}
with Session(engine) as s_:
    ligne = s_.get(RevokedToken, claims_b["jti"])
fin_attendue = datetime.datetime.fromtimestamp(claims_b["exp"] + TOLERANCE_HORLOGE_S, datetime.timezone.utc).replace(tzinfo=None)
show("revocation conservee jusqu'a exp + tolerance (pas de reouverture du jeton dans la marge)",
     ligne is not None and ligne.expire_le >= fin_attendue, (ligne and ligne.expire_le, fin_attendue))

# Concurrence deterministe sur POST /auth/logout (issue #374).
import threading  # noqa: E402
import time  # noqa: E402
import warnings  # noqa: E402

from sqlalchemy import delete, text  # noqa: E402
from sqlalchemy.exc import SAWarning  # noqa: E402

from app.auth import revoquer_jeton  # noqa: E402


def cookie_efface(headers):
    sc = (session_cookie(headers) or "").lower()
    return ("max-age=0" in sc or "1970" in sc) and "httponly" in sc and "samesite=strict" in sc and "path=/api" in sc


def normaliser_set_cookie(headers):
    sc = session_cookie(headers) or ""
    return [p.strip().lower() for p in sc.split(";") if not p.strip().lower().startswith("expires=")]


def attendre_blocage(pid_bloquant, n=1, delai=15):
    fin = time.monotonic() + delai
    with Session(engine) as s:
        while time.monotonic() < fin:
            bloquees = s.exec(text(
                "WITH RECURSIVE attentes AS ("
                " SELECT pid, pg_blocking_pids(pid) AS bloquants FROM pg_stat_activity"
                " WHERE datname = current_database() AND wait_event_type = 'Lock'"
                "), bloques(pid, bloquant) AS ("
                " SELECT pid, unnest(bloquants) FROM attentes"
                " UNION"
                " SELECT b.pid, unnest(a.bloquants) FROM bloques b"
                " JOIN attentes a ON a.pid = b.bloquant)"
                " SELECT count(DISTINCT pid) FROM bloques WHERE bloquant = :pid_bloquant"
            ), params={"pid_bloquant": pid_bloquant}).one()[0]
            if bloquees >= n:
                return True
            s.rollback()
            time.sleep(0.05)
    return False


# 1. Deux deconnexions simultanees du MEME jeton (deterministe via INSERT non committe + rollback).
_sd, _rd, _ = call("POST", "/auth/login", {"username": ADMIN, "password": ADMIN_PW})
tok_dup = json.loads(_rd).get("access_token", "") if _sd == 200 else ""
jti_dup = jwt.decode(tok_dup, options={"verify_signature": False}).get("jti", "") if tok_dup else ""
res_dup = []
with Session(engine) as verrou:
    verrou.add(RevokedToken(jti=jti_dup, expire_le=datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)
                            + datetime.timedelta(hours=1)))
    verrou.flush()
    pid_verrou = verrou.execute(text("SELECT pg_backend_pid()")).scalar()

    def _logout_dup():
        res_dup.append(call("POST", "/auth/logout", headers={"Cookie": "kikan_session=" + tok_dup, "X-Kikan-Request": "1"}))

    fils = [threading.Thread(target=_logout_dup) for _ in range(2)]
    for f in fils:
        f.start()
    bloquees_dup = attendre_blocage(pid_verrou, n=2, delai=10)
    verrou.rollback()
    for f in fils:
        f.join(timeout=15)

show("concurrence meme jeton : les 2 requetes se sont croisees sur le meme jti", bloquees_dup)
show("concurrence meme jeton : les 2 reponses sont 204 (jamais 409)",
     len(res_dup) == 2 and all(st == 204 for st, _, _ in res_dup), [st for st, _, _ in res_dup])
show("concurrence meme jeton : le cookie est efface dans chaque reponse",
     len(res_dup) == 2 and all(cookie_efface(h) for _, _, h in res_dup),
     [session_cookie(h) for _, _, h in res_dup])
with Session(engine) as s_:
    nb_dup = len(s_.exec(select(RevokedToken).where(RevokedToken.jti == jti_dup)).all())
show("concurrence meme jeton : une seule ligne revoked_tokens en base", nb_dup == 1, nb_dup)
st_apres, _, _ = call("GET", "/auth/me", headers={"Authorization": "Bearer " + tok_dup})
show("concurrence meme jeton : jeton refuse en 401 apres deconnexion", st_apres == 401, st_apres)

# 2. Deux deconnexions de jetons DIFFERENTS pendant la purge d'expires (verrou sur une ligne expiree -> SKIP LOCKED).
exp_ids = ["zz-logout-exp-1", "zz-logout-exp-2", "zz-logout-exp-3"]
now_naive = datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)
try:
    with Session(engine) as s_:
        s_.exec(delete(RevokedToken).where(RevokedToken.jti.in_(exp_ids)))
        for idx, ej in enumerate(exp_ids):
            s_.add(RevokedToken(jti=ej, expire_le=now_naive - datetime.timedelta(minutes=30 + idx)))
        s_.commit()

    _sp1, _rp1, _ = call("POST", "/auth/login", {"username": ADMIN, "password": ADMIN_PW})
    _sp2, _rp2, _ = call("POST", "/auth/login", {"username": ADMIN, "password": ADMIN_PW})
    tok_p1 = json.loads(_rp1).get("access_token", "") if _sp1 == 200 else ""
    tok_p2 = json.loads(_rp2).get("access_token", "") if _sp2 == 200 else ""
    res_purge = []
    with Session(engine) as verrou_exp:
        verrou_exp.exec(select(RevokedToken).where(RevokedToken.jti == exp_ids[0]).with_for_update()).one()

        def _logout_p(tok):
            res_purge.append(call("POST", "/auth/logout", headers={"Cookie": "kikan_session=" + tok, "X-Kikan-Request": "1"}))

        fils_p = [threading.Thread(target=_logout_p, args=(t,)) for t in (tok_p1, tok_p2)]
        for f in fils_p:
            f.start()
        for f in fils_p:
            f.join(timeout=5)
        fini_sans_blocage = all(not f.is_alive() for f in fils_p)
        verrou_exp.rollback()
        for f in fils_p:
            f.join(timeout=15)

    show("concurrence purge : 2 deconnexions ne bloquent pas sur une ligne expiree verrouillee", fini_sans_blocage)
    show("concurrence purge : les 2 reponses sont 204 avec cookie efface",
         len(res_purge) == 2 and all(st == 204 and cookie_efface(h) for st, _, h in res_purge),
         [(st, session_cookie(h)) for st, _, h in res_purge])
    with Session(engine) as s_:
        restants_exp = {r.jti for r in s_.exec(select(RevokedToken).where(RevokedToken.jti.in_(exp_ids))).all()}
    show("concurrence purge : les autres lignes expirees ont ete purgees",
         exp_ids[1] not in restants_exp and exp_ids[2] not in restants_exp, restants_exp)
    st_p1, _, _ = call("GET", "/auth/me", headers={"Authorization": "Bearer " + tok_p1})
    st_p2, _, _ = call("GET", "/auth/me", headers={"Authorization": "Bearer " + tok_p2})
    show("concurrence purge : les 2 jetons sont refuses en 401", st_p1 == 401 and st_p2 == 401, (st_p1, st_p2))

    # Purge concurrente directe : aucun SAWarning si une ligne expiree disparait entre-temps.
    with Session(engine) as s_:
        if s_.get(RevokedToken, exp_ids[0]) is None:
            s_.add(RevokedToken(jti=exp_ids[0], expire_le=now_naive - datetime.timedelta(minutes=45)))
            s_.commit()
    with warnings.catch_warnings(record=True) as avert:
        warnings.simplefilter("always", SAWarning)
        with Session(engine) as s_v:
            s_v.exec(select(RevokedToken).where(RevokedToken.jti == exp_ids[0]).with_for_update()).one()
            s_v.exec(delete(RevokedToken).where(RevokedToken.jti == exp_ids[0]))
            fil_direct = threading.Thread(target=lambda: _exec_revoquer_direct())

            def _exec_revoquer_direct():
                with Session(engine) as s_d:
                    revoquer_jeton(s_d, tok_p1)

            fil_direct.start()
            time.sleep(0.15)
            s_v.commit()
            fil_direct.join(timeout=10)
    sa_w = [str(w.message) for w in avert if issubclass(w.category, SAWarning)]
    show("concurrence purge directe : aucun avertissement SQLAlchemy", not sa_w, sa_w)
finally:
    with Session(engine) as s_:
        s_.exec(delete(RevokedToken).where(RevokedToken.jti.in_(exp_ids)))
        s_.commit()

# 2 bis. Purge bornee a 500 lignes sur PostgreSQL : 505 lignes tres anciennes, un logout d'un jeton valide, les 5 plus recentes restent.
bornes = [f"zz-borne-{i:03d}" for i in range(505)]
try:
    with Session(engine) as s_:
        s_.exec(delete(RevokedToken).where(RevokedToken.jti.like("zz-borne-%")))
        base_ancienne = datetime.datetime(2000, 1, 1)
        for idx, bj in enumerate(bornes):
            s_.add(RevokedToken(jti=bj, expire_le=base_ancienne + datetime.timedelta(minutes=idx)))
        s_.commit()
    _sb, _rb, _ = call("POST", "/auth/login", {"username": ADMIN, "password": ADMIN_PW})
    tok_b = json.loads(_rb).get("access_token", "") if _sb == 200 else ""
    st_b, _, _ = call("POST", "/auth/logout", headers={"Cookie": "kikan_session=" + tok_b, "X-Kikan-Request": "1"})
    with Session(engine) as s_:
        restants_b = sorted(r.jti for r in s_.exec(select(RevokedToken).where(RevokedToken.jti.like("zz-borne-%"))).all())
    show("purge bornee PostgreSQL : un logout supprime exactement 500 lignes expirees, les plus anciennes d'abord",
         st_b == 204 and restants_b == bornes[500:], (st_b, restants_b[:3], len(restants_b)))
    # Un appel anonyme (jeton absent) ne declenche aucune purge.
    st_anon, _, _ = call("POST", "/auth/logout", headers={"X-Kikan-Request": "1"})
    with Session(engine) as s_:
        nb_apres_anon = len(s_.exec(select(RevokedToken).where(RevokedToken.jti.like("zz-borne-%"))).all())
    show("purge bornee PostgreSQL : un logout anonyme ne purge rien", st_anon == 204 and nb_apres_anon == 5, nb_apres_anon)
finally:
    with Session(engine) as s_:
        s_.exec(delete(RevokedToken).where(RevokedToken.jti.like("zz-borne-%")))
        s_.commit()

# 3. Absence d'enumeration sur POST /auth/logout : reponse identique (valide, deja revoque, invalide, absent).
_se, _re, _ = call("POST", "/auth/login", {"username": ADMIN, "password": ADMIN_PW})
tok_enum = json.loads(_re).get("access_token", "") if _se == 200 else ""
r_val = call("POST", "/auth/logout", headers={"Cookie": "kikan_session=" + tok_enum, "X-Kikan-Request": "1"})
r_rev = call("POST", "/auth/logout", headers={"Cookie": "kikan_session=" + tok_enum, "X-Kikan-Request": "1"})
r_inv = call("POST", "/auth/logout", headers={"Cookie": "kikan_session=pas-un-jeton", "X-Kikan-Request": "1"})
r_abs = call("POST", "/auth/logout", headers={"X-Kikan-Request": "1"})
sigs = [(st, body, normaliser_set_cookie(h)) for st, body, h in (r_val, r_rev, r_inv, r_abs)]
show("non-enumeration logout : meme 204, corps vide et Set-Cookie pour valide/revoque/invalide/absent",
     all(st == 204 and body == b"" for st, body, _ in sigs) and len({tuple(sc) for _, _, sc in sigs}) == 1, sigs)

# 4. Purge periodique des jetons revoques via reminders.tick() sur PostgreSQL (issue #376).
from app import auth as auth_mod, reminders as reminders_mod  # noqa: E402

tick_bornes = [f"zz-tick-rev-{i:03d}" for i in range(505)]
tick_actif = "zz-tick-rev-actif"
tick_locks = ["zz-tick-lock-1", "zz-tick-lock-2", "zz-tick-lock-3"]
tick_multi = "zz-tick-multi-1"
now_tick = datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)
try:
    with Session(engine) as s_:
        s_.exec(delete(RevokedToken).where(RevokedToken.jti.like("zz-tick-%")))
        base_tick = datetime.datetime(2000, 2, 1)
        for idx, tj in enumerate(tick_bornes):
            s_.add(RevokedToken(jti=tj, expire_le=base_tick + datetime.timedelta(minutes=idx)))
        s_.add(RevokedToken(jti=tick_actif, expire_le=now_tick + datetime.timedelta(hours=2)))
        s_.commit()

    # 4a. Sans aucune deconnexion : un passage reminders.tick() purge exactement 500 lignes expirees (les plus anciennes).
    reminders_mod.tick()
    with Session(engine) as s_:
        restants_t1 = sorted(r.jti for r in s_.exec(select(RevokedToken).where(RevokedToken.jti.like("zz-tick-rev-%"))).all())
    show("purge periodique PostgreSQL : un tick supprime 500 expires (plus anciens) et garde les actifs",
         restants_t1 == tick_bornes[500:] + [tick_actif], (len(restants_t1), restants_t1[:3], restants_t1[-2:]))

    # Second passage : purge les 5 restants, conserve l'actif ; troisieme passage : idempotent.
    reminders_mod.tick()
    reminders_mod.tick()
    with Session(engine) as s_:
        restants_t2 = sorted(r.jti for r in s_.exec(select(RevokedToken).where(RevokedToken.jti.like("zz-tick-rev-%"))).all())
    show("purge periodique PostgreSQL : passages suivants purgent le solde et restent idempotents",
         restants_t2 == [tick_actif], restants_t2)

    # 4b. Concurrence SKIP LOCKED : une ligne expiree verrouillee ne bloque pas reminders.tick() et les autres sont purgees.
    with Session(engine) as s_:
        for idx, lj in enumerate(tick_locks):
            s_.add(RevokedToken(jti=lj, expire_le=now_tick - datetime.timedelta(minutes=30 + idx)))
        s_.commit()
    with warnings.catch_warnings(record=True) as avert_tick:
        warnings.simplefilter("always", SAWarning)
        with Session(engine) as verrou_tick:
            verrou_tick.exec(select(RevokedToken).where(RevokedToken.jti == tick_locks[0]).with_for_update()).one()
            erreurs_fil = []

            def _exec_tick():
                try:
                    reminders_mod.tick()
                except Exception as exc:  # noqa: BLE001
                    erreurs_fil.append(repr(exc))

            fil_tick = threading.Thread(target=_exec_tick)
            fil_tick.start()
            fil_tick.join(timeout=5)
            tick_non_bloquant = not fil_tick.is_alive()
            verrou_tick.rollback()
            fil_tick.join(timeout=15)
    sa_w_tick = [str(w.message) for w in avert_tick if issubclass(w.category, SAWarning)]
    with Session(engine) as s_:
        restants_lock = {r.jti for r in s_.exec(select(RevokedToken).where(RevokedToken.jti.in_(tick_locks))).all()}
    show("purge periodique PostgreSQL : ne bloque pas sur une ligne verrouillee (SKIP LOCKED)",
         tick_non_bloquant and not erreurs_fil and not sa_w_tick, (tick_non_bloquant, erreurs_fil, sa_w_tick))
    show("purge periodique PostgreSQL : purge les autres lignes expirees pendant le verrou",
         tick_locks[0] in restants_lock and tick_locks[1] not in restants_lock and tick_locks[2] not in restants_lock,
         restants_lock)

    # 4c. Multi-instances : si un autre processus tient le verrou consultatif reminders.LOCK_KEY, tick() rend None sans bloquer.
    with Session(engine) as s_:
        s_.add(RevokedToken(jti=tick_multi, expire_le=now_tick - datetime.timedelta(minutes=40)))
        s_.commit()
    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as conn_lock:
        pris = bool(conn_lock.execute(text("select pg_try_advisory_lock(:k)"), {"k": reminders_mod.LOCK_KEY}).scalar())
        try:
            res_multi = reminders_mod.tick()
        finally:
            if pris:
                conn_lock.execute(text("select pg_advisory_unlock(:k)"), {"k": reminders_mod.LOCK_KEY})
    with Session(engine) as s_:
        present_multi = s_.get(RevokedToken, tick_multi) is not None
    show("purge periodique PostgreSQL : multi-instances non bloquant sous verrou consultatif",
         pris and res_multi is None and present_multi, (pris, res_multi, present_multi))

    # 4d. Isolation d'echec : une erreur dans purger_jetons_revoques ne casse pas reminders.tick().
    orig_purge_rev = getattr(auth_mod, "purger_jetons_revoques", None)
    appels_echec_rev = []

    def _purge_rev_echec(*_a, **_kw):
        appels_echec_rev.append(1)
        raise RuntimeError("ZZ376 echec simule")

    if orig_purge_rev is not None:
        auth_mod.purger_jetons_revoques = _purge_rev_echec
        try:
            reminders_mod.tick()
            tick_echec_ok = True
        except Exception as exc:  # noqa: BLE001
            tick_echec_ok = repr(exc)
        finally:
            auth_mod.purger_jetons_revoques = orig_purge_rev
    else:
        tick_echec_ok = "purger_jetons_revoques absente"
    show("purge periodique PostgreSQL : un echec de purger_jetons_revoques ne casse pas reminders.tick",
         tick_echec_ok is True and bool(appels_echec_rev), (tick_echec_ok, len(appels_echec_rev)))
finally:
    with Session(engine) as s_:
        s_.exec(delete(RevokedToken).where(RevokedToken.jti.like("zz-tick-%")))
        s_.commit()


sys.exit(1 if fails else 0)
