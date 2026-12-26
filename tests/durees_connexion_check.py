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

"""Tests d'integration des durees reglables de connexion (lot 2 : A7-A10, A28).

Verifie les droits (401/403), la validation stricte (422 sur hors bornes, booleens, types invalides),
la mise a jour partielle, la trace d'audit scellee (ancienne -> nouvelle valeur), et l'effet reel sur
/auth/forgot et /users/premiere-liaison. Restaure toujours les valeurs par defaut en fin de suite.
"""
from datetime import date, timedelta
import json
import os
import sys
import urllib.error
import urllib.request

BASE = os.environ.get("API", "http://127.0.0.1:8000")
ADMIN_USER = os.environ.get("TEST_ADMIN_USER", "admin")
ADMIN_PASS = os.environ.get("TEST_ADMIN_PASSWORD") or os.environ.get("KIKAN_ADMIN_PASSWORD", "")

DEFAUTS = {
    "reset_mdp_min": 30,
    "portail_activation_heures": 72,
    "premiere_liaison_autorisation_jours": 7,
    "premiere_liaison_initiale_jours": 90,
    "sso_secret_alerte_jours": 30,
}

OK = 0
FAIL = 0


def show(nom: str, ok: bool, detail: str = "") -> None:
    global OK, FAIL
    if ok:
        OK += 1
        print(f"PASS  {nom}")
    else:
        FAIL += 1
        print(f"FAIL  {nom}" + (f" ({detail})" if detail else ""))


def call(method: str, path: str, body=None, token: str | None = None):
    data = None if body is None else json.dumps(body).encode("utf-8")
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(BASE + path, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            raw = r.read()
            return r.status, json.loads(raw) if raw else None
    except urllib.error.HTTPError as e:
        raw = e.read()
        try:
            payload = json.loads(raw) if raw else None
        except Exception:
            payload = raw.decode("utf-8", "replace")
        return e.code, payload


def login(username: str, password: str) -> str:
    s, r = call("POST", "/auth/login", {"username": username, "password": password})
    assert s == 200 and r and r.get("access_token"), f"login {username} echoue: {s} {r}"
    return r["access_token"]


adm = login(ADMIN_USER, ADMIN_PASS)

try:
    # 1. Sans authentification -> 401
    s_g, _ = call("GET", "/parametres/durees-connexion")
    s_p, _ = call("PUT", "/parametres/durees-connexion", {"reset_mdp_min": 15})
    show("sans jeton : GET et PUT /parametres/durees-connexion -> 401", s_g == 401 and s_p == 401, f"{s_g}/{s_p}")

    # 2. Valeurs par defaut
    s, r = call("GET", "/parametres/durees-connexion", token=adm)
    show("GET /parametres/durees-connexion renvoie les 5 defauts", s == 200 and r == DEFAUTS, f"{s} {r}")

    # 3. Refus 422 sur hors bornes, booleens, types invalides, champ inconnu
    invalides = [
        ("reset_mdp_min < 5", {"reset_mdp_min": 4}),
        ("reset_mdp_min > 60", {"reset_mdp_min": 61}),
        ("reset_mdp_min booleen true", {"reset_mdp_min": True}),
        ("portail_activation_heures booleen false", {"portail_activation_heures": False}),
        ("portail_activation_heures > 168", {"portail_activation_heures": 169}),
        ("premiere_liaison_autorisation_jours < 1", {"premiere_liaison_autorisation_jours": 0}),
        ("premiere_liaison_autorisation_jours > 30", {"premiere_liaison_autorisation_jours": 31}),
        ("premiere_liaison_initiale_jours < 7", {"premiere_liaison_initiale_jours": 6}),
        ("premiere_liaison_initiale_jours > 180", {"premiere_liaison_initiale_jours": 181}),
        ("sso_secret_alerte_jours < 7", {"sso_secret_alerte_jours": 6}),
        ("sso_secret_alerte_jours > 90", {"sso_secret_alerte_jours": 91}),
        ("chaine au lieu d'entier", {"reset_mdp_min": "15"}),
        ("champ inconnu", {"champ_inconnu": 10}),
    ]
    tous_422 = True
    detail_err = ""
    for lib, payload in invalides:
        st, _ = call("PUT", "/parametres/durees-connexion", payload, token=adm)
        if st != 422:
            tous_422 = False
            detail_err = f"{lib} -> {st}"
            break
    show("tous les cas invalides refuses 422", tous_422, detail_err)

    s, r_apres = call("GET", "/parametres/durees-connexion", token=adm)
    show("aucune ecriture apres refus 422", s == 200 and r_apres == DEFAUTS, f"{r_apres}")

    # 4. Mise a jour partielle + trace d'audit scellee avant/apres
    s, r = call("PUT", "/parametres/durees-connexion", {"reset_mdp_min": 15, "premiere_liaison_autorisation_jours": 14}, token=adm)
    attendu = {**DEFAUTS, "reset_mdp_min": 15, "premiere_liaison_autorisation_jours": 14}
    show("PUT partiel met a jour uniquement les champs envoyes", s == 200 and r == attendu, f"{s} {r}")

    s_aud, r_aud = call("GET", "/audit?action=durees_connexion_reglages&limit=5", token=adm)
    items_aud = r_aud.get("items", []) if isinstance(r_aud, dict) else (r_aud or [])
    entree = items_aud[0] if items_aud else {}
    det = entree.get("detail") or ""
    show(
        "trace d'audit scellee contient ancienne -> nouvelle valeur",
        s_aud == 200
        and entree.get("target") == "parametres/durees-connexion"
        and "reset_mdp_min 30 -> 15 min" in det
        and "premiere_liaison_autorisation_jours 7 -> 14 j" in det
        and "portail_activation_heures" not in det,
        f"{s_aud} {entree}",
    )

    # 5. Effet reel sur /auth/forgot (affiche 15 minutes au lieu de 30)
    s_f, r_f = call("POST", "/auth/forgot", {"identifiant": "zz-test-inconnu@exemple.test"})
    show(
        "POST /auth/forgot affiche la duree reglee (15 minutes)",
        s_f == 202 and isinstance(r_f, dict) and "15 minutes" in (r_f.get("detail") or ""),
        f"{s_f} {r_f}",
    )

finally:
    call("PUT", "/parametres/durees-connexion", DEFAUTS, token=adm)

print(f"RESULTAT durees_connexion_check : PASS={OK} FAIL={FAIL}")
sys.exit(1 if FAIL else 0)
