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
"""Interblocage PostgreSQL reel : 409 reessayable a l'ecran, sur /v1 (unitaire et lot) et au clic de confirmation.

Usage :
  docker exec -i -e TEST_ADMIN_USER=admin -e TEST_ADMIN_PASSWORD=... kikan-api python - < tests/interblocage_409_check.py

Un declencheur de test retient, sur un verrou consultatif que ce script tient, toute mise a jour de la fiche ZZIBFrein ; la route
a alors verrouille la ligne et attend. Le script demande a son tour cette ligne : le cycle est ferme, et PostgreSQL annule la
route, qui attendait la premiere. Donnees fictives ZZIB (nettoyage : tests/cleanup_test_data.sql). Ce fichier reste en ASCII.
"""
import contextlib
import json
import os
import sys
import threading
import time
import urllib.error
import urllib.request

sys.path.insert(0, "/app")

from sqlalchemy import text  # noqa: E402

from app.db import engine  # noqa: E402

B = os.environ.get("TEST_BASE_URL", "http://localhost:8000")
ADMIN = os.environ.get("TEST_ADMIN_USER", "admin")
ADMIN_PW = os.environ.get("TEST_ADMIN_PASSWORD", "")
CLE = 7_462_001
MARQUE = "ZZIBFrein"
ATTENDU = {"detail": "Une autre modification \u00e9tait en cours, r\u00e9essayez", "code": "modification_concurrente"}
fails = 0


def show(name, ok, detail=""):
    global fails
    if not ok:
        fails += 1
    print(("PASS " if ok else "FAIL ") + name + (" | " + str(detail)[:400] if detail and not ok else ""), flush=True)


def call(method, path, payload=None, bearer=None, cookie=None, delegation=None):
    h = {"Content-Type": "application/json"}
    if bearer:
        h["Authorization"] = "Bearer " + bearer
    if cookie:
        h["Cookie"] = "kikan_session=" + cookie
        h["X-Kikan-Request"] = "1"
    if delegation:
        h["X-Kikan-Delegation"] = delegation
    data = None if payload is None else json.dumps(payload).encode()
    try:
        r = urllib.request.urlopen(urllib.request.Request(B + path, data=data, method=method, headers=h), timeout=60)
        status, body = r.status, r.read()
    except urllib.error.HTTPError as e:
        status, body = e.code, e.read()
    try:
        return status, json.loads(body) if body else None
    except ValueError:
        return status, body


def sql(requete, **valeurs):
    with engine.begin() as conn:
        r = conn.execute(text(requete), valeurs)
        return r.fetchall() if r.returns_rows else None


def fiche(ident):
    return sql("SELECT nom, matricule FROM users WHERE id = :i", i=ident)[0]


@contextlib.contextmanager
def interblocage(ident):
    """Pendant le bloc, la premiere mise a jour de la fiche `ident` par l'application finit en interblocage (40P01)."""
    conn = engine.connect()
    conn.execute(text("SELECT pg_advisory_xact_lock(:c)"), {"c": CLE})
    croise = []

    def croiser():
        for _ in range(400):
            if sql("SELECT 1 FROM pg_locks WHERE locktype = 'advisory' AND objid = :c AND NOT granted", c=CLE):
                conn.execute(text("SELECT id FROM users WHERE id = :i FOR UPDATE"), {"i": ident})
                croise.append(True)
                break
            time.sleep(0.05)
        conn.rollback()

    fil = threading.Thread(target=croiser)
    fil.start()
    try:
        yield croise
    finally:
        fil.join(60)
        conn.close()


s, r = call("POST", "/auth/login", {"username": ADMIN, "password": ADMIN_PW})
if s != 200:
    sys.exit("Connexion admin impossible")
ADM = r["access_token"]
sql("""CREATE OR REPLACE FUNCTION zzib_frein() RETURNS trigger LANGUAGE plpgsql AS $$
       BEGIN PERFORM pg_advisory_xact_lock(%d); RETURN NEW; END $$""" % CLE)
sql("DROP TRIGGER IF EXISTS zzib_frein ON users")
sql("CREATE TRIGGER zzib_frein BEFORE UPDATE ON users FOR EACH ROW WHEN (OLD.prenom = '%s') EXECUTE FUNCTION zzib_frein()" % MARQUE)
try:
    s, e = call("POST", "/entites", {"code": "ZZIBA", "nom": "Filiale fictive interblocage"}, bearer=ADM)
    ENTITE = e["id"] if s == 201 else next(x["id"] for x in call("GET", "/entites", bearer=ADM)[1] if x["code"] == "ZZIBA")
    droits = ["users_lecture", "users_ecriture"]
    s, r = call("POST", "/integrations/tokens", {"nom": "ZZIB outil", "source": "zzib", "droits": droits, "portee_globale": True,
                                                 "jours": 1}, bearer=ADM)
    OUTIL = r["jeton"]
    s, r = call("POST", "/integrations/tokens", {"nom": "ZZIB assistant", "source": "zzib", "droits": droits,
                                                 "portee_globale": True, "jours": 1, "usage": "assistant",
                                                 "roles_delegants": ["informatique"]}, bearer=ADM)
    ASSIST, TID = r["jeton"], r["id"]

    def corps(nom, prenom="ZZIB", **kw):
        return {"nom": nom, "prenom": prenom, "entite_code": "ZZIBA", **kw}

    s, r = call("PUT", "/v1/users/zzib-frein", corps("ZZIBCible", MARQUE), bearer=OUTIL)
    CIBLE = r["id"]
    show("preparation : fiche cible creee", s == 200 and r["resultat"] == "cree", (s, r))
    avant = fiche(CIBLE)

    print("== Ecran ==")
    s, u = call("GET", f"/users/{CIBLE}", bearer=ADM)
    saisie = {k: u[k] for k in ("nom", "prenom", "matricule", "email", "entite_id")}
    with interblocage(CIBLE) as croise:
        s, r = call("PUT", f"/users/{CIBLE}", {**saisie, "nom": "ZZIBEcran"}, bearer=ADM)
    show("interblocage provoque", croise == [True], croise)
    show("ecran : 409, code stable et texte, rien d'autre (ni SQL ni valeur)", (s, r) == (409, ATTENDU), (s, r))
    show("ecran : rien d'ecrit", fiche(CIBLE) == avant, fiche(CIBLE))

    print("== /v1 unitaire ==")
    with interblocage(CIBLE) as croise:
        s, r = call("PUT", "/v1/users/zzib-frein", corps("ZZIBCible", MARQUE, matricule="ZZ-TEST-IB1"), bearer=OUTIL)
    show("/v1 : interblocage provoque", croise == [True], croise)
    show("/v1 : 409 avec le code", (s, r) == (409, ATTENDU), (s, r))
    show("/v1 : rien d'ecrit", fiche(CIBLE) == avant, fiche(CIBLE))

    print("== /v1 lot ==")
    lot = [{"id_externe": "zzib-a", **corps("ZZIBAlpha")}, {"id_externe": "zzib-frein", **corps("ZZIBCible", MARQUE, matricule="ZZ-TEST-IB1")},
           {"id_externe": "zzib-b", **corps("ZZIBBeta", entite_code="ZZIB-INCONNUE")},
           {"id_externe": "zzib-c", **corps("ZZIBGamma")}]
    with interblocage(CIBLE) as croise:
        s, r = call("POST", "/v1/users/_batch", {"items": lot}, bearer=OUTIL)
    res = {x["id_externe"]: x for x in r["resultats"]} if s == 200 else {}
    show("lot : interblocage provoque", croise == [True], croise)
    show("lot : 200", s == 200, (s, r))
    pris = res.get("zzib-frein", {})
    show("lot : l'element en conflit porte le motif et le code", (pris.get("resultat"), pris.get("message"), pris.get("code"))
         == ("refuse", ATTENDU["detail"], ATTENDU["code"]), pris)
    invalide = res.get("zzib-b", {})
    show("lot : la donnee invalide garde son motif, sans code", invalide.get("resultat") == "refuse" and "code" not in invalide
         and invalide.get("message") != ATTENDU["detail"], invalide)
    show("lot : les autres elements sont ecrits", [res.get(k, {}).get("resultat") for k in ("zzib-a", "zzib-c")]
         == ["cree", "cree"], res)
    show("lot : la fiche en conflit est inchangee", fiche(CIBLE) == avant, fiche(CIBLE))

    print("== Clic de confirmation ==")
    s, r = call("POST", "/delegations", {"token_id": TID}, cookie=ADM)
    DEL = r["delegation"]

    def proposer(contenu):
        s, r = call("PUT", "/v1/users/zzib-conf?dry_run=true", contenu, bearer=ASSIST, delegation=DEL)
        return r["confirmation"]

    def cliquer(conf):
        return call("POST", f"/confirmations/{conf['id']}/valider", {"empreinte": conf["empreinte"]}, cookie=ADM)

    s, r = cliquer(proposer(corps("ZZIBConf", MARQUE)))
    CONF_ID = int(r["reference"])
    avant_conf = fiche(CONF_ID)
    conf = proposer(corps("ZZIBConf", MARQUE, matricule="ZZ-TEST-IB2"))
    with interblocage(CONF_ID) as croise:
        s, r = cliquer(conf)
    show("clic : interblocage provoque", croise == [True], croise)
    show("clic : 409 avec le meme motif", (s, r) == (409, ATTENDU), (s, r))
    show("clic : rien d'ecrit", fiche(CONF_ID) == avant_conf, fiche(CONF_ID))
    s, r = call("GET", f"/confirmations/{conf['id']}", cookie=ADM)
    show("clic : la confirmation reste en attente", s == 200 and r["statut"] == "en_attente", (s, r))
    s, r = cliquer(conf)
    show("clic suivant : la confirmation s'execute", s == 200 and fiche(CONF_ID)[1] == "ZZ-TEST-IB2", (s, r))

    print("== Lot de comptes demandeurs ==")
    lot = [{"id_externe": "zzib-cpt%d" % i, **corps("ZZIBCompte%d" % i, matricule="ZZ-TEST-IBC%d" % i)} for i in range(1, 7)]
    s, r = call("POST", "/v1/users/_batch", {"items": lot}, bearer=OUTIL)
    ids = [sql("SELECT id FROM users WHERE matricule = :m", m=x["matricule"])[0][0] for x in lot]
    pris = ids[2]
    sql("""CREATE OR REPLACE FUNCTION zzib_frein_compte() RETURNS trigger LANGUAGE plpgsql AS $$
           BEGIN PERFORM 1 FROM users WHERE id = NEW.user_id FOR UPDATE; PERFORM pg_advisory_xact_lock(%d);
           RETURN NEW; END $$""" % CLE)
    sql("CREATE TRIGGER zzib_frein_compte BEFORE INSERT ON accounts FOR EACH ROW WHEN (NEW.user_id = %d) "
        "EXECUTE FUNCTION zzib_frein_compte()" % pris)

    def envoyer_lot():
        return call("POST", "/users/comptes-demandeurs-lot", {"ids": ids, "mode": "mot_de_passe"}, bearer=ADM)

    def comptes():
        return sorted(x[0] for x in sql("SELECT user_id FROM accounts WHERE user_id = ANY(:i)", i=ids))

    with interblocage(pris) as croise:
        s, r = envoyer_lot()
    crees = r.get("crees", []) if s == 201 else []
    show("comptes : interblocage provoque", croise == [True], croise)
    show("comptes : les 5 autres sont crees et leurs mots de passe rendus",
         sorted(c["user_id"] for c in crees) == sorted(i for i in ids if i != pris)
         and all(c.get("mot_de_passe_provisoire") for c in crees), (s, "%d crees" % len(crees)))
    show("comptes : le touche est ignore avec le motif a reessayer",
         s == 201 and r["ignores"] == [{"user_id": pris, **{"raison": ATTENDU["detail"], "code": ATTENDU["code"]}}], (s, s == 201 and r["ignores"]))
    show("comptes : aucun compte pour le touche", comptes() == sorted(i for i in ids if i != pris), comptes())
    s, r = envoyer_lot()
    show("comptes : le second envoi cree le seul manquant", s == 201 and [c["user_id"] for c in r["crees"]] == [pris],
         (s, s == 201 and r["ignores"]))
    show("comptes : aucun doublon", comptes() == sorted(ids), comptes())

    print("== Deux lots simultanes en ordre inverse ==")
    sql("DROP TRIGGER zzib_frein_compte ON accounts")
    sql("DELETE FROM accounts WHERE user_id = ANY(:i)", i=ids)
    sql("""CREATE OR REPLACE FUNCTION zzib_porte() RETURNS trigger LANGUAGE plpgsql AS $$
           BEGIN PERFORM pg_advisory_xact_lock(%d); RETURN NEW; END $$""" % CLE)
    sql("CREATE TRIGGER zzib_porte BEFORE INSERT ON accounts FOR EACH ROW WHEN (NEW.user_id = %d) "
        "EXECUTE FUNCTION zzib_porte()" % pris)
    porte = engine.connect()
    pid_porte = porte.execute(text("SELECT pg_backend_pid()")).scalar()
    porte.execute(text("SELECT pg_advisory_xact_lock(:c)"), {"c": CLE})
    reponses = [None, None]

    def lancer(rang, ordre):
        reponses[rang] = call("POST", "/users/comptes-demandeurs-lot", {"ids": ordre, "mode": "mot_de_passe"}, bearer=ADM)

    fils = [threading.Thread(target=lancer, args=(n, o)) for n, o in enumerate((ids, ids[::-1]))]
    for fil in fils:
        fil.start()
    attente = []
    for _ in range(400):  # un envoi attend d'inserer le compte, l'autre attend la fiche que le premier tient
        attente = sql(
            "WITH RECURSIVE attentes AS ("
            " SELECT pid, pg_blocking_pids(pid) AS bloquants FROM pg_stat_activity"
            " WHERE datname = current_database() AND wait_event_type = 'Lock'"
            "), bloques(pid, bloquant) AS ("
            " SELECT pid, unnest(bloquants) FROM attentes"
            " UNION"
            " SELECT b.pid, unnest(a.bloquants) FROM bloques b"
            " JOIN attentes a ON a.pid = b.bloquant)"
            " SELECT DISTINCT pid FROM bloques WHERE bloquant = :pid_bloquant",
            pid_bloquant=pid_porte,
        )
        if len(attente) == 2:
            break
        time.sleep(0.05)
    porte.rollback()
    porte.close()
    for fil in fils:
        fil.join(60)
    rendus = [c["user_id"] for s, r in reponses if s == 201 for c in r["crees"] if c.get("mot_de_passe_provisoire")]
    show("lots croises : les deux envois se sont croises", len(attente) == 2, len(attente))
    show("lots croises : les deux reponses aboutissent", [s for s, _ in reponses] == [201, 201], [s for s, _ in reponses])
    show("lots croises : chaque mot de passe est rendu une fois", sorted(rendus) == sorted(ids), sorted(rendus))
    show("lots croises : un compte par salarie", comptes() == sorted(ids), comptes())
finally:
    sql("DROP TRIGGER IF EXISTS zzib_frein ON users")
    sql("DROP FUNCTION IF EXISTS zzib_frein()")
    sql("DROP TRIGGER IF EXISTS zzib_porte ON accounts")
    sql("DROP FUNCTION IF EXISTS zzib_porte()")
    sql("DROP TRIGGER IF EXISTS zzib_frein_compte ON accounts")
    sql("DROP FUNCTION IF EXISTS zzib_frein_compte()")
    sql("DELETE FROM accounts WHERE user_id IN (SELECT id FROM users WHERE matricule LIKE 'ZZ-TEST-IBC%')")

print("== %d echec(s) ==" % fails)
sys.exit(1 if fails else 0)
