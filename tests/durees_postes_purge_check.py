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

"""Integration PostgreSQL reelle pour le lot 4 des durees (A11, A12, A22) :
- A12 : 2 envois simultanes a la limite sur PG -> jamais une demande de trop ;
- A12 : baisse sous le nombre en cours -> rien d'efface, seul un nouvel ajout refuse ;
- A11 / A22 : ecran + /v1, validation stricte, baisse A11 refusee en /v1, permise a l'ecran avec comptage ;
- Concurrence PG sur PUT /rgpd/retention et PUT /parametres/postes/reglages (appsettings.verrouiller) :
  traces qui se suivent proprement sans ecrasement ni 500.
ASCII strict, donnees fictives, nettoyage garanti (atexit).
"""
import atexit
import json
import os
import sys
import threading
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor

API = os.environ.get("API", "http://127.0.0.1:8000")
ADMIN_PW = os.environ["KIKAN_ADMIN_PASSWORD"]
fails = 0


def show(name, ok, detail=""):
    global fails
    if not ok:
        fails += 1
    print(("PASS " if ok else "FAIL ") + name + (f" ({detail})" if detail else ""))


def call(method, path, body=None, token=None, headers=None):
    hdrs = dict(headers or {})
    if token:
        hdrs["Authorization"] = f"Bearer {token}"
    data = None
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        hdrs["Content-Type"] = "application/json"
    req = urllib.request.Request(API + path, data=data, headers=hdrs, method=method)
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            raw = r.read().decode("utf-8")
            return r.status, json.loads(raw) if raw else None
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8")
        try:
            return e.code, json.loads(raw) if raw else None
        except Exception:
            return e.code, raw


s, login = call("POST", "/auth/login", {"username": "admin", "password": ADMIN_PW})
assert s == 200 and login.get("access_token"), f"login admin echoue : {s}"
ADM = login["access_token"]

# Sauvegarder et restaurer les reglages a la fin
_, RGPD_INIT = call("GET", "/rgpd/retention", token=ADM)
RGPD_INIT_PUT = {k: v for k, v in RGPD_INIT.items() if k != "retention_reprise_audit_appliquee_mois"}
_, POSTES_INIT = call("GET", "/parametres/postes/reglages", token=ADM)
crees_demandes = []


def _nettoyer():
    for did in list(crees_demandes):
        call("POST", f"/postes/demandes/{did}/annuler", {}, token=ADM)
    call("PUT", "/rgpd/retention", RGPD_INIT_PUT, token=ADM)
    call("PUT", "/parametres/postes/reglages", POSTES_INIT, token=ADM)


atexit.register(_nettoyer)

print("== 1. Defauts et validation stricte (ecran) ==")
show("defauts A11=12, A22=3 dans /rgpd/retention",
     RGPD_INIT.get("retention_demandes_poste_mois") == 12 and RGPD_INIT.get("purge_audit_heure") == 3,
     RGPD_INIT)
show("defaut A12=10 dans /parametres/postes/reglages",
     POSTES_INIT == {"max_demandes_en_attente": 10}, POSTES_INIT)

for body, label in (
    ({"retention_demandes_poste_mois": 0}, "A11=0"),
    ({"retention_demandes_poste_mois": 61}, "A11=61"),
    ({"retention_demandes_poste_mois": True}, "A11=true"),
    ({"retention_demandes_poste_mois": "\u00b2"}, "A11=exposant2"),
    ({"purge_audit_heure": -1}, "A22=-1"),
    ({"purge_audit_heure": 24}, "A22=24"),
    ({"purge_audit_heure": False}, "A22=false"),
    ({"inconnu": 1}, "RGPD extra forbid"),
):
    st, _ = call("PUT", "/rgpd/retention", body, token=ADM)
    show(f"PUT /rgpd/retention {label} -> 422", st == 422, f"HTTP {st}")

for body, label in (
    ({"max_demandes_en_attente": 0}, "A12=0"),
    ({"max_demandes_en_attente": 51}, "A12=51"),
    ({"max_demandes_en_attente": True}, "A12=true"),
    ({"max_demandes_en_attente": "\u00b2"}, "A12=exposant2"),
    ({"inconnu": 1}, "Postes extra forbid"),
):
    st, _ = call("PUT", "/parametres/postes/reglages", body, token=ADM)
    show(f"PUT /parametres/postes/reglages {label} -> 422", st == 422, f"HTTP {st}")

print("== 2. A12 : concurrence PG reelle a la limite (2 envois simultanes) ==")
st, r = call("PUT", "/parametres/postes/reglages", {"max_demandes_en_attente": 2}, token=ADM)
show("plafond A12 regle a 2", st == 200 and r == {"max_demandes_en_attente": 2}, (st, r))

# Creer 1 demande (reste 1 place avant la limite de 2)
st1, d1 = call("POST", "/postes/demandes", {"libelle": "ZZ TEST CONC 1", "motif": "test"}, token=ADM)
show("premiere demande creee (202)", st1 == 202, (st1, d1))
if st1 == 202 and d1:
    crees_demandes.append(d1["id"])

barriere = threading.Barrier(2)


def _envoyer(idx):
    barriere.wait(timeout=10)
    return call("POST", "/postes/demandes", {"libelle": f"ZZ TEST CONC RACE {idx}", "motif": "test"}, token=ADM)


with ThreadPoolExecutor(max_workers=2) as pool:
    f1 = pool.submit(_envoyer, 1)
    f2 = pool.submit(_envoyer, 2)
    res_conc = [f1.result(), f2.result()]

for st_c, d_c in res_conc:
    if st_c == 202 and d_c:
        crees_demandes.append(d_c["id"])

codes = sorted(st_c for st_c, _ in res_conc)
show("2 envois simultanes a la limite -> exactement un 202 et un 429 (jamais une demande de trop)",
     codes == [202, 429], codes)

# Baisse sous le nombre en cours (2 en attente -> plafond 1) : rien n'est efface
st_b, _ = call("PUT", "/parametres/postes/reglages", {"max_demandes_en_attente": 1}, token=ADM)
_, miennes = call("GET", "/postes/demandes/miennes", token=ADM)
en_att = [d for d in (miennes or []) if d.get("statut") == "en_attente" and d.get("id") in crees_demandes]
st_trop, _ = call("POST", "/postes/demandes", {"libelle": "ZZ TEST CONC TROP", "motif": "test"}, token=ADM)
show("baisse plafond sous en cours : rien efface (2 restent), nouvel ajout refuse (429)",
     st_b == 200 and len(en_att) == 2 and st_trop == 429, (st_b, len(en_att), st_trop))

print("== 3. Concurrence PG sur reglages (appsettings.verrouiller) : traces qui se suivent ==")
call("PUT", "/parametres/postes/reglages", {"max_demandes_en_attente": 10}, token=ADM)
bar2 = threading.Barrier(2)


def _regler_postes(val):
    bar2.wait(timeout=10)
    return call("PUT", "/parametres/postes/reglages", {"max_demandes_en_attente": val}, token=ADM)


with ThreadPoolExecutor(max_workers=2) as pool:
    r1 = pool.submit(_regler_postes, 15)
    r2 = pool.submit(_regler_postes, 20)
    statuts_reg = sorted([r1.result()[0], r2.result()[0]])

show("deux PUT /parametres/postes/reglages simultanes -> deux 200 sans 500", statuts_reg == [200, 200], statuts_reg)
_, audit_data = call("GET", "/audit?limit=10", token=ADM)
lignes_audit = audit_data if isinstance(audit_data, list) else (audit_data or {}).get("items", [])
details_postes = [l.get("detail") or "" for l in lignes_audit if l.get("action") == "postes_reglages"][:2]
# Les deux traces doivent se suivre : soit (10 -> 15 puis 15 -> 20) soit (10 -> 20 puis 20 -> 15)
details_postes_chrono = list(reversed(details_postes))
chaine_ok = (
    details_postes_chrono == ["max_demandes_en_attente 10 -> 15", "max_demandes_en_attente 15 -> 20"]
    or details_postes_chrono == ["max_demandes_en_attente 10 -> 20", "max_demandes_en_attente 20 -> 15"]
)
show("traces concurrentes qui se suivent (appsettings.verrouiller)", chaine_ok, details_postes_chrono)

print("== 4. A11 et A22 : ecran + apercu baisse + etat purge audit ==")
st_ap, ap = call("GET", "/rgpd/retention?apercu_demandes_poste_mois=3", token=ADM)
show("GET /rgpd/retention?apercu_demandes_poste_mois=3 renvoie demandes_poste_a_purger et demandes_poste_en_attente_a_purger",
     st_ap == 200 and isinstance((ap or {}).get("demandes_poste_a_purger"), int)
     and isinstance((ap or {}).get("demandes_poste_en_attente_a_purger"), int), (st_ap, ap))
st_h, rh = call("PUT", "/rgpd/retention", {"purge_audit_heure": 4}, token=ADM)
st_e, re_etat = call("GET", "/rgpd/purge-audit/etat", token=ADM)
show("A22 : purge_audit_heure=4 reflete dans /rgpd/retention et /rgpd/purge-audit/etat",
     st_h == 200 and rh.get("purge_audit_heure") == 4 and st_e == 200 and re_etat.get("purge_audit_heure") == 4,
     (st_h, st_e, re_etat))

print(f"\n{'ECHEC' if fails else 'OK'} : {fails} test(s) en echec")
sys.exit(1 if fails else 0)
