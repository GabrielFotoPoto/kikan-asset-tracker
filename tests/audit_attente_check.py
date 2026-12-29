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

"""Journal d'audit bloque (verrou de la chaine tenu 40 s sur un PostgreSQL reel) : les actions ordinaires reussissent sans
attendre, leurs entrees attendent puis sont versees une seule fois, avec leur date d'origine.

Usage (dans le conteneur API de test) :
  docker exec -i -e TEST_ADMIN_USER=admin -e TEST_ADMIN_PASSWORD=... <prefixe>-api python - < tests/audit_attente_check.py

Strict ASCII. Donnees fictives ZZ, nettoyees en fin d'essai.
"""
from concurrent.futures import ThreadPoolExecutor
import json
import os
import secrets
import sys
import time
import urllib.error
import urllib.request

from sqlalchemy import func, text
from sqlalchemy.exc import OperationalError
from sqlmodel import Session, col, select

from app import audit_chaine
from app.db import engine
from app.models import AuditLog, utcnow

B = os.environ.get("TEST_BASE_URL", "http://localhost:8000")
ADMIN = os.environ.get("TEST_ADMIN_USER", "admin")
ADMIN_PW = os.environ.get("TEST_ADMIN_PASSWORD", "")
PW = "Zz-" + secrets.token_urlsafe(18) + "-9a"
BLOCAGE_SEC = 40
fails = 0


def show(name, ok, detail=""):
    global fails
    if not ok:
        fails += 1
    print(("PASS " if ok else "FAIL ") + name + (" | " + str(detail)[:220] if detail else ""))


def j(method, path, body=None, token=None):
    h = {"Content-Type": "application/json"}
    if token:
        h["Authorization"] = "Bearer " + token
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(B + path, data=data, method=method, headers=h)
    try:
        r = urllib.request.urlopen(req, timeout=90)
        return r.status, json.loads(r.read() or b"null")
    except urllib.error.HTTPError as e:
        return e.code, e.read()
    except Exception as e:  # noqa: BLE001
        return 0, type(e).__name__


def chrono(appel):
    debut = time.monotonic()
    statut, corps = j(*appel)
    return statut, time.monotonic() - debut


def entrees(action):
    with Session(engine) as s:
        return list(s.exec(select(AuditLog).where(col(AuditLog.action) == action).order_by(col(AuditLog.id))).all())


def id_max_journal():
    # Les identifiants d'audit_attente sont reutilises apres un downgrade/upgrade : borner au passage courant.
    with Session(engine) as s:
        return s.exec(select(func.max(AuditLog.id))).one() or 0


def entrees_depuis(action, id_min):
    with Session(engine) as s:
        return list(s.exec(select(AuditLog).where(
            col(AuditLog.action) == action, col(AuditLog.id) > id_min
        ).order_by(col(AuditLog.id))).all())


def tenir_le_journal():
    connexion = engine.connect()
    connexion.execute(text("SELECT pg_advisory_lock(:cle)"), {"cle": audit_chaine.VERROU_CHAINE})
    return connexion


def liberer(connexion):
    connexion.execute(text("SELECT pg_advisory_unlock(:cle)"), {"cle": audit_chaine.VERROU_CHAINE})
    connexion.close()


def etat(token):
    statut, corps = j("GET", "/audit/integrite", token=token)
    return corps if statut == 200 else {"statut": statut}


def attendre_file_vide(token, delai=30):
    fin = time.monotonic() + delai
    while time.monotonic() < fin:
        if etat(token).get("attente", {}).get("en_attente") == 0:
            return True
        time.sleep(1)
    return False


s_adm, b_adm = j("POST", "/auth/login", {"username": ADMIN, "password": ADMIN_PW})
if s_adm != 200:
    sys.exit(f"Connexion admin impossible ({s_adm})")
ADM = b_adm["access_token"]
suffixe = secrets.token_hex(3)
applications, comptes = [], []

try:
    for i in range(4):
        statut, corps = j("POST", "/applications", {"nom": f"ZZATT-{suffixe}-{i}"}, ADM)
        applications.append(corps["id"])
    avant_creations = len(entrees("POST /applications"))
    avant_majs = {i: len(entrees(f"PUT /applications/{i}")) for i in applications}

    # 1. Journal bloque : 8 actions ordinaires simultanees
    verrou = tenir_le_journal()
    debut_blocage, debut_utc = time.monotonic(), utcnow().replace(tzinfo=None)
    try:
        appels = [("POST", "/applications", {"nom": f"ZZATT-{suffixe}-B{i}"}, ADM) for i in range(4)]
        appels += [("PUT", f"/applications/{a}", {"nom": f"ZZATT-{suffixe}-M{a}"}, ADM) for a in applications]
        with ThreadPoolExecutor(max_workers=8) as pool:
            reponses = list(pool.map(chrono, appels))
        show("journal bloque : 8 actions reussies", all(s in (200, 201) for s, _ in reponses), [s for s, _ in reponses])
        show("journal bloque : reponse en moins de 5 s", max(d for _, d in reponses) < 5, f"max {max(d for _, d in reponses):.1f} s")
        _, duree = chrono(("PUT", f"/applications/{applications[0]}", {"nom": f"ZZATT-{suffixe}-N"}, ADM))
        show("apres un refus du verrou : passage direct par la file", duree < 0.9, f"{duree:.2f} s")
        pendant = etat(ADM)
        attente = pendant.get("attente", {})
        show("journal bloque : integrite lisible, entrees en attente comptees et datees",
             pendant.get("statut") == "ok" and attente.get("en_attente", 0) >= 9 and attente.get("plus_ancienne"), attente)
        show("etat : nombres et dates seulement",
             set(attente) == {"en_attente", "plus_ancienne", "perdues", "derniere_perte", "alterees"}, sorted(attente))
        time.sleep(max(0, BLOCAGE_SEC - (time.monotonic() - debut_blocage)))
        liberation_utc = utcnow().replace(tzinfo=None)
    finally:
        liberer(verrou)

    show("journal libere : file versee", attendre_file_vide(ADM))
    creations = entrees("POST /applications")[avant_creations:]
    majs = [e for i in applications for e in entrees(f"PUT /applications/{i}")[avant_majs[i]:]]
    show("chaque creation a sa trace, une seule fois", len(creations) == 4, len(creations))
    show("chaque modification a sa trace, une seule fois", len(majs) == 5, len(majs))
    show("date d'origine conservee",
         bool(creations + majs) and all(debut_utc <= e.ts < liberation_utc for e in creations + majs))
    show("chaine ok apres versement", etat(ADM).get("statut") == "ok")

    # 2. Plusieurs verseurs en meme temps (comme plusieurs instances), et une entree modifiee en base
    from app import audit, audit_attente
    action, fausse = f"zz_concurrence_{suffixe}", f"zz_alteree_{suffixe}"
    alterees_avant_id = id_max_journal()
    verrou = tenir_le_journal()
    try:
        with ThreadPoolExecutor(max_workers=3) as pool:
            list(pool.map(lambda i: audit.audit("zz_essai", action, target=str(i)), range(200)))
        audit.audit("zz_essai", fausse)
        with engine.begin() as c:
            c.execute(text("UPDATE audit_attente SET actor = 'zz_autre' WHERE action = :a"), {"a": fausse})
    finally:
        liberer(verrou)
    def verser_malgre_la_charge(_):
        fin = time.monotonic() + 60
        while True:
            try:
                return audit_attente.verser()
            except OperationalError as exc:  # verrou de la chaine refuse : un autre verseur le tient
                if getattr(exc.orig, "pgcode", None) != "55P03" or time.monotonic() > fin:
                    raise

    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(verser_malgre_la_charge, range(4)))
    attendre_file_vide(ADM)
    cibles = [e.target for e in entrees(action)]
    show("4 verseurs : 200 entrees, aucune perdue ni doublee", sorted(cibles, key=int) == [str(i) for i in range(200)], len(cibles))
    show("entree modifiee en base : pas signee au journal", not entrees(fausse))
    show("entree modifiee en base : signalee et comptee",
         bool(entrees_depuis("audit_attente_alteree", alterees_avant_id)) and etat(ADM)["attente"]["alterees"] >= 1)
    show("chaine ok", etat(ADM).get("statut") == "ok")

    # 3. Date illisible (an 20000) : seule en file d'abord, puis suivie de deux lignes lisibles
    dates = f"zz_dates_{suffixe}"
    alterees_avant_id = id_max_journal()
    attendre_file_vide(ADM)
    verrou = tenir_le_journal()
    try:
        audit.audit("zz_essai", dates, target="1")
        with engine.begin() as c:
            c.execute(text("UPDATE audit_attente SET ts = '20000-01-01' WHERE action = :a"), {"a": dates})
        statut, _ = j("GET", "/audit/integrite", token=ADM)
        show("date illisible seule en file : /audit/integrite repond 200", statut == 200, statut)
        for i in ("0", "2"):
            audit.audit("zz_essai", dates, target=i)
    finally:
        liberer(verrou)
    attendre_file_vide(ADM)
    versees = sorted(e.target for e in entrees(dates))
    show("date illisible : les 2 autres lignes versees", versees == ["0", "2"], versees)
    show("date illisible : ligne ecartee et mentionnee",
         len(entrees_depuis("audit_attente_alteree", alterees_avant_id)) == 1)
    statut, _ = j("GET", "/audit/integrite", token=ADM)
    show("date illisible ecartee : /audit/integrite repond 200 et chaine ok", statut == 200 and etat(ADM).get("statut") == "ok", statut)

    # 3 ter. Beaucoup de dates illisibles : ecartees par lots, le verrou de la chaine est rendu entre deux
    lots = f"zz_lots_{suffixe}"
    avant_lots_id = id_max_journal()
    with engine.begin() as c:
        c.execute(text("INSERT INTO audit_attente (ts, actor, action, signature, alteree) "
                       "SELECT '20000-01-01', 'zz_essai', :a, repeat('0', 64), false FROM generate_series(1, 120)"), {"a": lots})
    attendre_file_vide(ADM)
    with engine.connect() as c:
        par_transaction = c.execute(text(
            "SELECT count(*) FROM audit_log WHERE action = 'audit_attente_alteree' AND id > :avant AND target IN "
            "(SELECT 'audit_attente/' || id FROM audit_attente WHERE action = :a) GROUP BY xmin::text"),
            {"a": lots, "avant": avant_lots_id}).scalars().all()
    show("120 dates illisibles : toutes ecartees, 50 au plus par lot",
         sum(par_transaction) == 120 and max(par_transaction, default=0) <= 50, par_transaction)

    # 3 bis. Ligne recopiee avant son versement, puis reinseree apres
    rejeu = f"zz_rejeu_{suffixe}"
    colonnes = "ts, actor, action, target, status, ip, detail, confirme_par, signature, alteree"
    mentions_avant_id = id_max_journal()
    verrou = tenir_le_journal()
    try:
        audit.audit("zz_essai", rejeu)
        with engine.begin() as c:
            c.execute(text(f"CREATE TABLE zz_copie AS SELECT {colonnes} FROM audit_attente WHERE action = :a"), {"a": rejeu})
            c.execute(text(f"INSERT INTO audit_attente ({colonnes}) SELECT {colonnes} FROM zz_copie"))
    finally:
        liberer(verrou)
    attendre_file_vide(ADM)
    show("ligne recopiee : une seule trace", len(entrees(rejeu)) == 1, len(entrees(rejeu)))
    with engine.begin() as c:
        c.execute(text(f"INSERT INTO audit_attente ({colonnes}) SELECT {colonnes} FROM zz_copie"))
    attendre_file_vide(ADM)
    show("ligne reinseree apres versement : une seule trace", len(entrees(rejeu)) == 1, len(entrees(rejeu)))
    show("lignes ecartees mentionnees comme deja au journal",
         len(entrees_depuis("audit_attente_deja_au_journal", mentions_avant_id)) == 2)

    # 4. Droits : l'etat de la file suit le rapport d'integrite
    for role in ("rh", "lecture"):
        nom = f"zzatt_{role}_{suffixe}"
        statut, corps = j("POST", "/auth/accounts", {"username": nom, "password": PW, "role": role}, ADM)
        comptes.append(corps["id"])
        jeton = j("POST", "/auth/login", {"username": nom, "password": PW})[1]["access_token"]
        statut, corps = j("GET", "/audit/integrite", token=jeton)
        show(f"{role} : etat refuse (403)", statut == 403 and b"attente" not in corps, statut)
    statut, corps = j("GET", "/audit/integrite")
    show("anonyme : etat refuse (401)", statut == 401, statut)
finally:
    with engine.begin() as c:
        if c.execute(text("SELECT to_regclass('audit_attente')")).scalar():
            c.execute(text("DELETE FROM audit_attente WHERE actor = 'zz_autre' OR actor = 'zz_essai'"))
        c.execute(text("DROP TABLE IF EXISTS zz_copie"))
        c.execute(text("DELETE FROM applications WHERE nom LIKE :n"), {"n": f"ZZATT-{suffixe}-%"})
        for compte in comptes:
            c.execute(text("UPDATE accounts SET actif = false WHERE id = :i"), {"i": compte})

print(f"Total : {fails} echec(s)")
sys.exit(1 if fails else 0)
