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

Usage :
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


sys.exit(1 if fails else 0)
