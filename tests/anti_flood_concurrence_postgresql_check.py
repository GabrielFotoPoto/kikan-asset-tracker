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

"""Lot 3 bis (anti-hameconnage) : les deux points non verifies par backend/tests/test_anti_flood.py (base sqlite) et
tests/anti_flood_check.py (API, mais sans mailer configure donc sans toucher aux compteurs persistes) :

1. Concurrence multi-connexions SUR POSTGRESQL (pas sqlite) : 40 appels simultanes a anti_flood.autoriser_notification
   contre le vrai moteur de la pile de test (app.db.engine, PostgreSQL), chacun ouvrant sa propre connexion comme le
   ferait une requete concurrente reelle. Verifie que le plafond du seau (compteur_envoi) est exact.
2. Vrai redemarrage du conteneur API (docker restart, pas une simulation en memoire) entre deux envois : l'etat vit
   en base (echeance_notification, compteur_envoi), donc apres redemarrage un accuse deja envoye n'est pas renvoye
   au meme salarie, et le seau plein bloque aussi un autre salarie.

A lancer DEPUIS LA MACHINE HOTE, a la racine du projet, pile de test demarree (docker compose, service api nomme
<prefixe>-api) :

  KIKAN_PREFIX=kiktest python tests/anti_flood_concurrence_postgresql_check.py

Redemarre reellement le conteneur API de la pile de test (section 2) : ne pas lancer contre une pile qui sert a
autre chose en meme temps. N'importe aucune donnee reelle (adresses fictives @exemple.test). Code de sortie 1 si un
test echoue. ASCII uniquement."""
import json
import os
import secrets
import subprocess
import sys
import time

PFX = (os.environ.get("KIKAN_PREFIX") or os.environ.get("KIKAN_TEST_PREFIX") or "kiktest").strip()
API = f"{PFX}-api"

fails = 0


def show(name, ok, detail=""):
    global fails
    if not ok:
        fails += 1
    print(("PASS " if ok else "FAIL ") + name + (f" | {str(detail)[:200]}" if detail else ""), flush=True)


def sh(cmd, stdin=None, timeout=120):
    r = subprocess.run(cmd, input=stdin, capture_output=True, text=True, timeout=timeout)
    return r.returncode, (r.stdout or "") + (r.stderr or "")


def exec_py(code, env=None, timeout=60):
    """Execute `code` dans le conteneur API (meme moteur Postgres que l'application) ; renvoie (rc, dernieres_sorties)."""
    cmd = ["docker", "exec", "-i"]
    for k, v in (env or {}).items():
        cmd += ["-e", f"{k}={v}"]
    cmd += [API, "python", "-"]
    return sh(cmd, stdin=code, timeout=timeout)


def dernier_json(sortie):
    for ligne in reversed(sortie.strip().splitlines()):
        ligne = ligne.strip()
        if ligne.startswith("{"):
            return json.loads(ligne)
    raise ValueError(f"aucune ligne JSON dans la sortie : {sortie!r}")


print(f"== Pile de test : {PFX} (conteneur API : {API}) ==")
rc, out = sh(["docker", "inspect", "-f", "{{.State.Running}}", API])
if rc != 0 or out.strip() != "true":
    sys.exit(f"ARRET : le conteneur {API} n'est pas demarre (pile de test lancee ?) : {out.strip()}")

print("== 1. 40 appels simultanes sur PostgreSQL (pas sqlite) : le plafond du seau est exact ==")
dest_conc = f"zzflood-conc-{secrets.token_hex(4)}@exemple.test"
plafond = 10
code_concurrence = f"""
import json
from concurrent.futures import ThreadPoolExecutor
from sqlmodel import Session, select
from app import anti_flood as af
from app.db import engine
from app.models import CompteurEnvoi

af.reinitialiser(db_engine=engine)

def tentative(i):
    # un destinataire different par appel : seul le seau (par categorie) est partage, pas le cooldown par destinataire.
    return af.autoriser_notification(900000 + i, f"zzflood-conc-{{i}}-{secrets.token_hex(3)}@exemple.test",
                                      af.SALARIE, db_engine=engine)

with ThreadPoolExecutor(max_workers=40) as pool:
    resultats = list(pool.map(tentative, range(40)))

with Session(engine) as session:
    lignes = session.exec(select(CompteurEnvoi).where(CompteurEnvoi.categorie == af.SALARIE)).all()

print(json.dumps({{
    "autorises": sum(resultats),
    "lignes_seau": len(lignes),
    "nombre_en_base": lignes[0].nombre if lignes else None,
}}))
"""
rc, out = exec_py(code_concurrence, env={"KIKAN_MAIL_SALARIES_MAX_PAR_HEURE": str(plafond)})
try:
    resultat = dernier_json(out) if rc == 0 else None
except ValueError:
    resultat = None
show(f"exactement {plafond} notifications autorisees sur 40 appels simultanes", rc == 0 and resultat and resultat["autorises"] == plafond,
     out if rc != 0 or not resultat else resultat)
show("une seule ligne de seau, et son compte en base vaut le plafond (aucun depassement par course)",
     resultat and resultat["lignes_seau"] == 1 and resultat["nombre_en_base"] == plafond, resultat)

print("== 2. Un accuse persiste et un seau plein survivent a un vrai redemarrage du conteneur API ==")
dest_a = f"zzflood-redem-a-{secrets.token_hex(4)}@exemple.test"
dest_b = f"zzflood-redem-b-{secrets.token_hex(4)}@exemple.test"
env_accuse = {"KIKAN_ACCUSES_MAX_PAR_HEURE": "1"}

code_avant = f"""
import json
from app import anti_flood as af
from app.db import engine

af.reinitialiser(db_engine=engine)
premier = af.autoriser_notification(1, {dest_a!r}, af.ACCUSE, db_engine=engine)
print(json.dumps({{"premier": premier}}))
"""
rc, out = exec_py(code_avant, env=env_accuse)
try:
    resultat = dernier_json(out) if rc == 0 else None
except ValueError:
    resultat = None
show("avant redemarrage : le premier accuse part (seau consomme, cooldown du salarie pose)",
     rc == 0 and resultat and resultat["premier"] is True, out if not resultat else resultat)

print(f"redemarrage reel du conteneur {API} (docker restart)...")
rc, out = sh(["docker", "restart", API], timeout=120)
show("conteneur API redemarre", rc == 0, out)

sain = False
for _ in range(60):
    rc, _ = sh(["docker", "exec", API, "python", "-c",
                "import urllib.request; urllib.request.urlopen('http://localhost:8000/health', timeout=2)"])
    if rc == 0:
        sain = True
        break
    time.sleep(2)
show("API de nouveau saine apres redemarrage", sain)

code_apres = f"""
import json
from app import anti_flood as af
from app.db import engine

second_meme_salarie = af.autoriser_notification(2, {dest_a!r}, af.ACCUSE, db_engine=engine)
autre_salarie = af.autoriser_notification(3, {dest_b!r}, af.ACCUSE, db_engine=engine)
print(json.dumps({{"second_meme_salarie": second_meme_salarie, "autre_salarie": autre_salarie}}))
"""
rc, out = exec_py(code_apres, env=env_accuse)
try:
    resultat = dernier_json(out) if rc == 0 else None
except ValueError:
    resultat = None
show("apres redemarrage : l'accuse n'est pas renvoye au meme salarie (etat lu en base, pas en memoire)",
     rc == 0 and resultat and resultat["second_meme_salarie"] is False, out if not resultat else resultat)
show("apres redemarrage : le seau reste plein, un AUTRE salarie reste aussi bloque",
     rc == 0 and resultat and resultat["autre_salarie"] is False, out if not resultat else resultat)

print(f"\nResultat : {fails} echec(s)")
sys.exit(1 if fails else 0)
