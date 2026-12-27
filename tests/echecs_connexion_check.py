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

"""Plafond des echecs de connexion au journal d'audit (app/echecs_connexion.py), sur de vraies API et un vrai journal PostgreSQL :
200 essais d'une adresse, attaque repartie (retour SSO), premier echec de chaque compte existant, total ecrit sans nouvelle
requete et a l'arret propre, reponses identiques, aucune attente du verrou du journal au-dela du plafond, reussite toujours tracee,
journal bloque 40 s sous 5000 mots de passe faux (une personne se connecte en au plus max(3 s, d_ref + 1,5 s) et sous le
plafond fixe, total exact au retour ; d_ref est la plus longue de 5 connexions identiques sous le meme flot de 16 envois, journal libre).

Usage :
  docker exec -i -e TEST_ADMIN_USER=admin -e TEST_ADMIN_PASSWORD=... <prefixe>-api python - < tests/echecs_connexion_check.py

Demarre six API jetables dans le conteneur (127.0.0.1). Donnees fictives zz-test-* (nettoyage : tests/cleanup_test_data.sql).
Dure environ quatre minutes : la fenetre du plafond est attendue en vrai. Code de sortie 1 si un test echoue.
"""
import json
import os
import re
import secrets
import socket
import statistics
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, "/app")
from sqlalchemy import func, text  # noqa: E402
from sqlmodel import Session, col, delete, select  # noqa: E402

from app.audit_chaine import VERROU_CHAINE  # noqa: E402
from app.auth import hash_password  # noqa: E402
from app.echecs_connexion import FENETRE_SEC, PLAFOND_TOTAL  # noqa: E402
from app.db import engine  # noqa: E402
from app.models import Account, AuditAttente, AuditLog, LoginAttempt, Role, utcnow  # noqa: E402

ADMIN = os.environ.get("TEST_ADMIN_USER", "admin")
ADMIN_PW = os.environ.get("TEST_ADMIN_PASSWORD", "")
TOTAL = "connexion_echecs_total"
PAIRES_SOUS_PLAFOND = 5
PAIRES_AU_DELA = 15
PAIRES_MIN_AU_DELA = 9
DUREE_MAX_AU_DELA_SEC = 45
MARGE_REF_SEC = 1.5
MINI_REF_SEC = 3.0
# Plafond fixe de securite : mesure a 1 CPU max 4,80 s sous ce flot, a 2 CPU max 3,49 s de limite observee.
PLAFOND_REF_SEC = 6.0
fails = 0


def show(name, ok, detail=""):
    global fails
    if not ok:
        fails += 1
    print(("PASS " if ok else "FAIL ") + name + (" | " + str(detail)[:300] if detail != "" else ""), flush=True)


class SansRedirection(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *_):
        return None


ouvrir = urllib.request.build_opener(SansRedirection).open


class Api:
    """API jetable qui fait confiance a X-Real-IP depuis 127.0.0.1 : une adresse fictive par essai."""

    def __init__(self, **reglages):
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        self.base = f"http://127.0.0.1:{port}"
        env = {**os.environ, "KIKAN_SCHEDULER": "0", "KIKAN_TRUSTED_PROXIES": "127.0.0.1", **reglages}
        self.proc = subprocess.Popen([sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(port),
                                      "--no-server-header", "--no-proxy-headers"], cwd="/app", env=env,
                                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(240):
            try:
                if self.appel("GET", "/health")[0] == 200:
                    return
            except OSError:
                time.sleep(0.25)
        sys.exit("API jetable non demarree")

    def appel(self, methode, chemin, corps=None, ip="192.0.2.1", jeton=None):
        entetes = {"Content-Type": "application/json", "X-Real-IP": ip} | ({"Authorization": "Bearer " + jeton} if jeton else {})
        req = urllib.request.Request(self.base + chemin, method=methode, headers=entetes,
                                     data=json.dumps(corps).encode() if corps is not None else None)
        try:
            r = ouvrir(req, timeout=60)
        except urllib.error.HTTPError as e:
            r = e
        with r:
            return r.status, r.read(), {k.lower(): v for k, v in r.headers.items() if k.lower() != "date"}

    def connexion(self, nom, mdp="mauvais-zz", ip="192.0.2.1"):
        return self.appel("POST", "/auth/login", {"username": nom, "password": mdp}, ip)

    def retour_sso(self, ip):
        return self.appel("GET", "/auth/sso/callback?state=zz-inconnu&code=zz", ip=ip)

    def arreter(self):
        self.proc.terminate()
        return self.proc.wait(timeout=60)


def dernier_id():
    with Session(engine) as session:
        return session.exec(select(func.max(AuditLog.id))).one() or 0


def journal(depuis):
    with Session(engine) as session:
        return [(e.actor, e.action, e.target, e.status, e.ip, e.detail)
                for e in session.exec(select(AuditLog).where(AuditLog.id > depuis).order_by(AuditLog.id))]


def nombre(entrees):
    return sum(int(re.fullmatch(r"nombre=(\d+) fenetre_s=\d+", e[2])[1]) for e in entrees if e[1] == TOTAL)


def attendre(condition, secondes):
    fin = time.monotonic() + secondes
    while time.monotonic() < fin:
        if condition():
            return True
        time.sleep(0.5)
    return False


MDP = "Zz-" + secrets.token_urlsafe(16) + "-Aa1"
SUFFIXE = secrets.token_hex(3)
ACTIF, DESACTIVE, VERROU_A, VERROU_D, LECTEUR = (f"zz-test-{n}-{SUFFIXE}" for n in ("actif", "desactive", "va", "vd", "lecteur"))
with Session(engine) as session:
    session.exec(delete(LoginAttempt))
    COMPARES = [f"zz-test-compare-{rang}-{SUFFIXE}" for rang in range(PAIRES_AU_DELA)]
    for nom, actif in ((ACTIF, True), (DESACTIVE, False), (VERROU_A, True), (VERROU_D, False), (LECTEUR, True),
                       *((nom, True) for nom in COMPARES)):
        session.add(Account(username=nom, actif=actif, hashed_password=hash_password(MDP), role=Role.lecture))
    session.commit()

print("== 1. 200 essais d'une seule adresse, reglages par defaut, arret propre ==")
api = Api()
depart = dernier_id()
with ThreadPoolExecutor(8) as fils:
    statuts = {r[0] for r in fils.map(lambda i: api.connexion(f"zz-inconnu-{i}", ip="192.0.2.10"), range(200))}
show("reponses inchangees (401 puis 429)", statuts == {401, 429}, statuts)
detaillees = [e for e in journal(depart) if e[1] in ("login_echec", "login_bloque")]
show("200 essais : au plus 60 entrees detaillees", len(detaillees) <= 60, f"{len(detaillees)} entree(s)")
show("arret propre de l'API", api.arreter() in (0, -15))
entrees = journal(depart)
show("total ecrit a l'arret : detaillees + total = 200", len(detaillees) + nombre(entrees) == 200,
     [e for e in entrees if e[1] == TOTAL] or "aucun total")

print("== 2. Attaque repartie sur 200 adresses (retour SSO), puis comptes existants ==")
api = Api(KIKAN_LOGIN_MAX_FAILS="100", KIKAN_LOGIN_MAX_FAILS_IP="1000", KIKAN_LOGIN_MAX_FAILS_COMPTE="1000")
depart = dernier_id()
debut = time.monotonic()
with ThreadPoolExecutor(8) as fils:
    retours = {(r[0], r[2].get("location", "").split("?")[-1]) for r in fils.map(lambda i: api.retour_sso(f"198.51.100.{i}"), range(200))}
show("retour SSO : redirection inchangee", retours == {(303, "sso_erreur=session")}, retours)
sso = [e for e in journal(depart) if e[1] == "sso_refuse"]
show("200 adresses : au plus 120 entrees detaillees", len(sso) <= 120, f"{len(sso)} entree(s)")

essais = [f"zz-inconnu-x-{SUFFIXE}", ACTIF, DESACTIVE] * 3
reponses = [api.connexion(nom, ip="203.0.113.9") for nom in essais]
show("meme statut, meme corps, memes en-tetes : inconnu, existant, desactive, deja detaille",
     len({(s, b, tuple(sorted(h.items()))) for s, b, h in reponses}) == 1 and reponses[0][0] == 401, {r[0] for r in reponses})


def details_connexion():
    return [e for e in journal(depart) if e[1] == "login_echec"]


attendre(lambda: len(details_connexion()) >= 2, 5)
show("plafond atteint : un seul echec detaille par compte existant, avec l'adresse, aucun pour l'inconnu",
     sorted(details_connexion()) == sorted((n, "login_echec", None, 401, "203.0.113.9", None) for n in (ACTIF, DESACTIVE)),
     details_connexion())

print("== 3. Verrou du journal tenu : aucune attente, compte existant ou non ==")
with Session(engine) as bloqueur:
    bloqueur.execute(text("SELECT pg_advisory_xact_lock(:c)"), {"c": VERROU_CHAINE})
    with ThreadPoolExecutor(4) as fils:
        def chronometrer(nom):
            t = time.monotonic()
            statut = api.connexion(nom, ip="203.0.113.10")[0]
            return nom.rsplit("-", 1)[0], statut, round(time.monotonic() - t, 2)
        appels = [fils.submit(chronometrer, n) for n in (VERROU_A, VERROU_D, f"zz-inconnu-y-{SUFFIXE}", ACTIF)]
        attendre(lambda: all(a.done() for a in appels), 15)
        termines = [a.done() for a in appels]
        bloqueur.rollback()
        mesures = [a.result() for a in appels]
show("les quatre reponses arrivent pendant que le verrou est tenu", all(termines) and {m[1] for m in mesures} == {401}, mesures)
show("les deux comptes vises pendant le blocage sont detailles ensuite",
     attendre(lambda: {VERROU_A, VERROU_D} <= {e[0] for e in details_connexion()}, 5))

print("== 4. Reussite toujours tracee, plafond atteint ==")
statut, _, _ = api.connexion(ACTIF, MDP, ip="203.0.113.11")
show("connexion reussie tracee", statut == 200 and (ACTIF, "login_ok", None, 200, "203.0.113.11", None) in journal(depart), statut)
show("(controle) tout s'est joue dans une seule fenetre", time.monotonic() - debut < 60, round(time.monotonic() - debut, 1))

print("== 5. Total ecrit sans nouvelle requete ==")
envoyes = 200 + len(essais) + 4
show("total ecrit apres la fenetre, l'attaque etant arretee", attendre(lambda: nombre(journal(depart)) > 0, 75 - (time.monotonic() - debut)))
entrees = journal(depart)
totaux = [e for e in entrees if e[1] == TOTAL]
detaillees = [e for e in entrees if e[1] in ("sso_refuse", "login_echec")]
show("detaillees + total = echecs envoyes", len(detaillees) + nombre(entrees) == envoyes,
     f"{len(detaillees)} + {nombre(entrees)} pour {envoyes}")
show("total sans adresse ni identifiant, en alerte (429), reparti par action",
     len(totaux) == 1 and totaux[0][0] == "systeme" and totaux[0][3:5] == (429, None)
     and re.fullmatch(r"login_echec=\d+ sso_refuse=\d+", totaux[0][5]) is not None, totaux)

print("== 6. Lecture du total ==")
_, corps, _ = api.connexion(ADMIN, ADMIN_PW, ip="203.0.113.12")
statut, corps, _ = api.appel("GET", "/audit?limit=200", jeton=json.loads(corps).get("access_token"))
show("l'administrateur voit le total dans l'ecran du journal",
     statut == 200 and any(e["action"] == TOTAL and e["target"] == totaux[0][2] for e in json.loads(corps)) if totaux else False, statut)
_, corps, _ = api.connexion(LECTEUR, MDP, ip="203.0.113.13")
statut, _, _ = api.appel("GET", "/audit?limit=200", jeton=json.loads(corps).get("access_token"))
show("un compte lecture ne lit pas le journal (refus inchange)", statut == 403, statut)
api.arreter()

print("== 7. Journal bloque 40 s et 5000 mots de passe faux : une personne se connecte, rien n'est perdu ==")
# La mesure sous le plafond a son API : la fenetre de celle du flot ne s'ouvre qu'avec lui.
ENVOIS = 5000


def inonder(i):
    return api.connexion(f"zz-test-flot-{SUFFIXE}-{i}", ip=f"198.18.{i % 200}.1")[0]


def duree(appel):
    debut_appel = time.monotonic()
    statut = appel()[0]
    return statut, round(time.monotonic() - debut_appel, 2)


def comparer(cible, existants, etiquette, premiere_ip, pause=0, fin=None):
    """Paires alternees (existant puis inconnu, puis l'inverse) : une mesure unique par cas varie trop sur une machine chargee.
    `fin` (time.monotonic) optionnelle : aucune nouvelle paire n'est commencee apres cette echeance."""
    statuts, durees = [], {"existant": [], "inconnu": []}
    for rang, existant in enumerate(existants):
        if fin is not None and time.monotonic() >= fin:
            break
        paire = [("existant", existant), ("inconnu", f"zz-test-{etiquette}-{rang}-{SUFFIXE}")]
        for place, (cas, nom) in enumerate(paire if rang % 2 == 0 else paire[::-1]):
            statut, secondes = duree(lambda: cible.connexion(nom, ip=f"203.0.113.{premiere_ip + 2 * rang + place}"))
            statuts.append(statut)
            durees[cas].append(secondes)
            time.sleep(pause)
    return statuts, durees


def aussi_rapides(nom_essai, mesures):
    statuts, durees = mesures
    ecarts = [existant - inconnu for existant, inconnu in zip(durees["existant"], durees["inconnu"])]
    mediane = statistics.median(ecarts) if ecarts else float("nan")
    show(nom_essai, set(statuts) == {401} and abs(mediane) < 0.5,
         f"mediane des ecarts par paire {mediane:.2f} s, ecarts {ecarts}, statuts {set(statuts)}, durees {durees}")


def en_file(*conditions):
    with Session(engine) as session:
        return session.exec(select(func.count()).select_from(AuditAttente).where(*conditions)).one()


anonymes = (col(AuditAttente.action).in_(("login_echec", "login_bloque")), col(AuditAttente.actor).like("inconnu:%"))

# Reference a journal libre, sous le meme flot de 16 envois, terminee avant le blocage : API et adresses a part.
t_ref = time.monotonic()
with Session(engine) as s:
    attempt_max = s.exec(select(func.max(LoginAttempt.id))).one() or 0
api_ref = Api()
arret_ref = threading.Event()
compte_ref, compte_ref_verrou = [0], threading.Lock()


def inonder_ref(i):
    rang = 0
    while not arret_ref.is_set():
        try:
            api_ref.connexion(f"zz-test-ref-{i}-{rang}", "mauvais-zz", f"198.17.{i}.{rang % 250 + 1}")
        except OSError:
            return
        with compte_ref_verrou:
            compte_ref[0] += 1
        rang += 1


fils_ref = [threading.Thread(target=inonder_ref, args=(i,), daemon=True) for i in range(16)]
for fil in fils_ref:
    fil.start()
attendre(lambda: compte_ref[0] >= 16, 10)
ref_connexions = []
for rang in range(1, 6):
    statut, secondes = duree(lambda r=rang: api_ref.connexion(ACTIF, MDP, ip=f"203.0.113.{30 + r}"))
    ref_connexions.append((statut, secondes))
arret_ref.set()
for fil in fils_ref:
    fil.join(timeout=10)
api_ref.arreter()
for fil in fils_ref:
    fil.join(timeout=5)
with Session(engine) as s:
    s.exec(delete(LoginAttempt).where(col(LoginAttempt.id) > attempt_max))
    s.commit()
attendre(lambda: en_file(*anonymes) == 0, 5)
assert all(statut == 200 for statut, _ in ref_connexions), ref_connexions
d_ref = max(secondes for _, secondes in ref_connexions)
print(f"reference journal libre : {ref_connexions}, d_ref={d_ref:.2f} s, ajout={time.monotonic() - t_ref:.1f} s")
api_sous_plafond, api = Api(), Api()
depart = dernier_id()


with Session(engine) as bloqueur:
    bloqueur.execute(text("SELECT pg_advisory_xact_lock(:c)"), {"c": VERROU_CHAINE})
    # Sous le plafond d'abord (chaque echec attend le journal), puis au-dela : meme duree dans les deux cas.
    # La pause laisse repasser l'attente du journal : apres un refus, l'API le contourne pendant quelques secondes.
    sous_plafond = comparer(api_sous_plafond, [DESACTIVE] * PAIRES_SOUS_PLAFOND, "avant", 100, pause=6)
    api_sous_plafond.arreter()
    lignes_avant_flot = en_file(*anonymes)
    debut_blocage, debut_utc = time.monotonic(), utcnow()
    with ThreadPoolExecutor(16) as fils:
        flot = [fils.submit(inonder, i) for i in range(ENVOIS)]
        connexions = []
        for rang in range(1, 4):
            time.sleep(max(0, debut_blocage + 10 * rang - time.monotonic()))
            connexions.append(duree(lambda r=rang: api.connexion(ACTIF, MDP, ip=f"203.0.113.{20 + r}")))
        # premier echec de chaque compte : le chemin le plus different ; 15 paires visees, au moins 9, bornees a 45 s de mesure
        au_dela = comparer(api, COMPARES, "seul", 120, fin=time.monotonic() + DUREE_MAX_AU_DELA_SEC)
        time.sleep(max(0, debut_blocage + 40 - time.monotonic()))
        lignes_en_file = en_file(*anonymes) - lignes_avant_flot
        duree_blocage, liberation_utc = time.monotonic() - debut_blocage, utcnow()
        termines = sum(f.done() for f in flot)
        bloqueur.rollback()
        statuts = {f.result() for f in flot}
print(f"envois termines pendant le blocage : {termines}/{ENVOIS}, lignes en file : {lignes_en_file}, "
      f"connexions : {connexions}, "
      f"duree totale : {round(time.monotonic() - debut_blocage)} s")
limite = min(max(MINI_REF_SEC, d_ref + MARGE_REF_SEC), PLAFOND_REF_SEC)
show("la personne se connecte en au plus max(3 s, d_ref + 1,5 s) pendant le blocage (et sous le plafond fixe)",
     all(s == 200 and d <= limite for s, d in connexions),
     f"d_ref={d_ref:.2f} s, durees={connexions}, limite={limite:.2f} s (max(3 s, d_ref+1,5)={max(MINI_REF_SEC, d_ref + MARGE_REF_SEC):.2f} s, plafond={PLAFOND_REF_SEC:.1f} s)")
aussi_rapides("compte existant aussi rapide qu'un inconnu", au_dela)
aussi_rapides("sous le plafond aussi, compte existant aussi rapide qu'un inconnu", sous_plafond)
paires_au_dela = len(au_dela[1]["existant"])
show(f"au-dela du plafond : au moins {PAIRES_MIN_AU_DELA} paires mesurees pendant le blocage",
     paires_au_dela >= PAIRES_MIN_AU_DELA, f"{paires_au_dela} paire(s) sur {PAIRES_AU_DELA} visees")
plafond_du_blocage = PLAFOND_TOTAL * (int(duree_blocage // FENETRE_SEC) + 1)
show("lignes anonymes en file : au plus le plafond par minute sur la duree du blocage",
     0 < lignes_en_file <= plafond_du_blocage, f"{lignes_en_file} pour {plafond_du_blocage}")
show("reponses inchangees pendant le flot", statuts == {401}, statuts)
ecrits = ENVOIS + len(au_dela[0]) + len(sous_plafond[0])


def comptes():
    return len([e for e in journal(depart) if e[1] in ("login_echec", "login_bloque")]) + nombre(journal(depart))


show("arret propre de l'API", api.arreter() in (0, -15))
attendre(lambda: comptes() >= ecrits, 60)
show("total exact au retour : detaillees + totaux = envois", comptes() == ecrits, f"{comptes()} pour {ecrits}")


def reussites():
    with Session(engine) as session:
        return session.exec(select(AuditLog.ts).where(AuditLog.id > depart, AuditLog.action == "login_ok", AuditLog.actor == ACTIF)).all()


attendre(lambda: len(reussites()) >= 3, 30)
dates = reussites()
show("connexions faites pendant le blocage : au journal ensuite, avec leur date",
     len(dates) == 3 and all(debut_utc <= d <= liberation_utc for d in dates), dates)

print("== 8. Arret propre pendant que le journal est bloque : rien n'est perdu ==")
api = Api()
depart = dernier_id()
detail_en_file = (col(AuditAttente.actor) == VERROU_A,)
total_en_file = (col(AuditAttente.action) == TOTAL,)
with Session(engine) as bloqueur:
    bloqueur.execute(text("SELECT pg_advisory_xact_lock(:c)"), {"c": VERROU_CHAINE})
    with ThreadPoolExecutor(8) as fils:
        list(fils.map(lambda i: api.connexion(f"zz-test-arret-{SUFFIXE}-{i}", ip="198.19.0.1"), range(70)))
    api.connexion(VERROU_A, ip="198.19.0.1")   # compte existant au-dela du plafond : detaille par le fil
    show("journal bloque : le fil met le detail en file", attendre(lambda: en_file(*detail_en_file) == 1, 5))
    show("arret propre pendant le blocage", api.arreter() in (0, -15))
    show("journal bloque : le total est en file a l'arret", en_file(*total_en_file) == 1, en_file(*total_en_file))
    bloqueur.rollback()
api = Api()
attendre(lambda: comptes() >= 71, 30)
show("apres redemarrage : detaillees + total = envois", comptes() == 71, f"{comptes()} pour 71")
api.arreter()

print(f"\n{'ECHEC' if fails else 'OK'} : {fails} test(s) en echec")
sys.exit(1 if fails else 0)
