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

"""Creation d'un compte du portail pendant une autre ecriture sur la fiche (depart, e-mail, suppression, purge) : la fiche est
verrouillee et relue avant le compte, sans interblocage.

Usage :
  docker exec -i -e TEST_ADMIN_USER=admin -e TEST_ADMIN_PASSWORD=... kikan-api python - < tests/verrou_compte_portail_check.py

Une transaction du test ecrit (ou retient) la fiche, la requete est lancee, puis le test valide des qu'elle attend ou a repondu.
Donnees fictives ZZVC (nettoyage en fin de script). Code de sortie 1 si un test echoue. Ce fichier reste en ASCII.
"""
import contextlib
import json
import os
import re
import sys
import threading
import time
import urllib.error
import urllib.request
from datetime import date

sys.path.insert(0, "/app")

from sqlalchemy import text  # noqa: E402

from app.db import engine  # noqa: E402

B = os.environ.get("TEST_BASE_URL", "http://localhost:8000")
ADMIN = os.environ.get("TEST_ADMIN_USER", "admin")
ADMIN_PW = os.environ.get("TEST_ADMIN_PASSWORD", "")
CLE = 912_337
INACTIF = "Le salari\u00e9 n'est pas actif"
INTROUVABLE = "Salari\u00e9 introuvable"
IDENTIFIANT_PRIS = "Cet identifiant de connexion est d\u00e9j\u00e0 utilis\u00e9 par un autre compte"
VALEUR_PRISE = "Cette valeur est d\u00e9j\u00e0 utilis\u00e9e (un autre enregistrement vient de la prendre)"
fails = 0


def show(name, ok, detail=""):
    global fails
    if not ok:
        fails += 1
    masque = re.sub(r"('mot_de_passe_provisoire': )'[^']*'", r"\1'***'", str(detail))  # jamais un mot de passe au journal
    print(("PASS " if ok else "FAIL ") + name + (" | " + masque[:200] if detail and not ok else ""))


def call(method, path, payload=None, bearer=None):
    h = {"Content-Type": "application/json"}
    if bearer:
        h["Authorization"] = "Bearer " + bearer
    req = urllib.request.Request(B + path, data=json.dumps(payload).encode() if payload is not None else None, method=method,
                                 headers=h)
    try:
        r = urllib.request.urlopen(req, timeout=60)
        status, body = r.status, r.read()
    except urllib.error.HTTPError as e:
        status, body = e.code, e.read()
    try:
        return status, json.loads(body) if body else None
    except ValueError:
        return status, body


def sql(requete, **params):
    with engine.begin() as conn:
        resultat = conn.execute(text(requete), params)
        return resultat.all() if resultat.returns_rows else []


def salarie(tag, statut="actif", email=None, date_sortie=None):
    ident = sql("INSERT INTO users (matricule, nom, prenom, email, statut, date_sortie, compteur_documents, premiere_liaison_jusqu_au, "
                "cree_le, maj_le) VALUES (:m, 'FICTIF', 'ZZVC', :e, :s, :d, 0, current_date + 7, now(), now()) RETURNING id",
                m=f"ZZ-TEST-VC-{tag}", e=email, s=statut, d=date_sortie)
    return ident[0][0]


def comptes(*ids):
    return sql("SELECT user_id, username, email FROM accounts WHERE user_id = ANY(:i) ORDER BY user_id", i=list(ids))


def delai(ident):
    return sql("SELECT premiere_liaison_jusqu_au FROM users WHERE id = :i", i=ident)[0][0]


def creer(ident):
    return call("POST", f"/users/{ident}/compte-demandeur", {"mode": "mot_de_passe"}, ADM)


def creer_lot(ids):
    return call("POST", "/users/comptes-demandeurs-lot", {"ids": ids, "mode": "mot_de_passe"}, ADM)


def lancer(appel):
    resultat = []
    fil = threading.Thread(target=lambda: resultat.append(appel()))
    fil.start()
    return fil, resultat


def attendre(nombre, fils, pid_bloquant, delai_max=15):
    """Vrai des que `nombre` requetes attendent un verrou ; faux si elles ont toutes repondu sans attendre."""
    fin = time.monotonic() + delai_max
    while time.monotonic() < fin:
        n = sql(
            "WITH RECURSIVE attentes AS ("
            " SELECT pid, pg_blocking_pids(pid) AS bloquants FROM pg_stat_activity"
            " WHERE datname = current_database() AND wait_event_type = 'Lock'"
            "), bloques(pid, bloquant) AS ("
            " SELECT pid, unnest(bloquants) FROM attentes"
            " UNION"
            " SELECT b.pid, unnest(a.bloquants) FROM bloques b JOIN attentes a ON a.pid = b.bloquant)"
            " SELECT count(DISTINCT pid) FROM bloques WHERE bloquant = :pid_bloquant",
            pid_bloquant=pid_bloquant,
        )[0][0]
        if n >= nombre:
            return True
        if not any(f.is_alive() for f in fils):
            break
        time.sleep(0.05)
    return False


def pendant(ecriture, ident, appel):
    """`ecriture` sur la fiche, non validee ; `appel` est lance, puis l'ecriture est validee."""
    conn = engine.connect()
    transaction = conn.begin()
    conn.execute(text(ecriture), {"i": ident})
    pid_bloquant = conn.execute(text("SELECT pg_backend_pid()")).scalar()
    fil, resultat = lancer(appel)
    attendre(1, [fil], pid_bloquant)
    transaction.commit()
    conn.close()
    fil.join(60)
    return resultat[0]


def croiser(ident, premier, second):
    """Retient la fiche, lance `premier` jusqu'a ce qu'il l'attende, puis `second` de meme, et relache."""
    conn = engine.connect()
    transaction = conn.begin()
    conn.execute(text("SELECT id FROM users WHERE id = :i FOR UPDATE"), {"i": ident})
    pid_bloquant = conn.execute(text("SELECT pg_backend_pid()")).scalar()
    fil1, r1 = lancer(premier)
    bloque1 = attendre(1, [fil1], pid_bloquant)
    fil2, r2 = lancer(second)
    bloque2 = attendre(2, [fil1, fil2], pid_bloquant)
    transaction.rollback()
    conn.close()
    fil1.join(60)
    fil2.join(60)
    show("les deux appels se sont attendus", bloque1 and bloque2, (bloque1, bloque2))
    return r1[0], r2[0]


@contextlib.contextmanager
def frein(moment, ident):
    """Pendant le bloc, la creation du compte de la fiche `ident` s'arrete avant (BEFORE) ou apres (AFTER) son insertion."""
    sql("""CREATE OR REPLACE FUNCTION zzvc_frein() RETURNS trigger LANGUAGE plpgsql AS $$
           BEGIN PERFORM pg_advisory_xact_lock(%d); RETURN NEW; END $$""" % CLE)
    sql("DROP TRIGGER IF EXISTS zzvc_frein ON accounts")
    sql("CREATE TRIGGER zzvc_frein %s INSERT ON accounts FOR EACH ROW WHEN (NEW.user_id = %d) EXECUTE FUNCTION zzvc_frein()"
        % (moment, ident))
    porte = engine.connect()
    porte.execute(text("SELECT pg_advisory_xact_lock(:c)"), {"c": CLE})
    pid_bloquant = porte.execute(text("SELECT pg_backend_pid()")).scalar()
    try:
        yield pid_bloquant
    finally:
        porte.rollback()
        porte.close()


def sans_conflit(*reponses):
    return all(s < 500 and "modification_concurrente" not in json.dumps(r) for s, r in reponses)


s, b = call("POST", "/auth/login", {"username": ADMIN, "password": ADMIN_PW})
if s != 200:
    sys.exit("Connexion admin impossible")
ADM = b["access_token"]

try:
    print("== Depart valide juste avant la creation ==")
    u = salarie("dep")
    s, r = pendant("UPDATE users SET statut = 'en_depart' WHERE id = :i", u, lambda: creer(u))
    show("depart : 409 salarie pas actif", (s, r.get("detail")) == (409, INACTIF), (s, r))
    show("depart : aucun compte", comptes(u) == [], comptes(u))

    print("== E-mail modifie au meme instant ==")
    u = salarie("mail", email="ancien.zzvc@exemple.test")
    s, r = pendant("UPDATE users SET email = 'nouveau.zzvc@exemple.test' WHERE id = :i", u, lambda: creer(u))
    show("e-mail : compte cree", s == 201, (s, r))
    show("e-mail : le compte porte la valeur validee",
         comptes(u) == [(u, "nouveau.zzvc@exemple.test", "nouveau.zzvc@exemple.test")], comptes(u))

    def saisie(ident, tag, email):
        return lambda: call("PUT", f"/users/{ident}", {"matricule": f"ZZ-TEST-VC-{tag}", "nom": "FICTIF", "prenom": "ZZVC",
                                                       "email": email, "statut": "actif"}, ADM)

    print("== E-mail rempli par la fiche, puis creation ==")
    u = salarie("put1")
    ouvert = delai(u)
    r_put, r_creer = croiser(u, saisie(u, "put1", "put1.zzvc@exemple.test"), lambda: creer(u))
    show("fiche puis compte : deux succes", (r_put[0], r_creer[0]) == (200, 201), (r_put, r_creer[0]))
    show("fiche puis compte : le compte porte le nouvel e-mail",
         [c[2] for c in comptes(u)] == ["put1.zzvc@exemple.test"], comptes(u))
    show("fiche puis compte : premier remplissage sans compte, delai garde", delai(u) == ouvert, delai(u))

    print("== Creation en cours, puis e-mail rempli sur la fiche ==")
    u = salarie("put2")
    with frein("BEFORE", u) as pid_frein:
        fil_creer, r_creer = lancer(lambda: creer(u))
        attendre(1, [fil_creer], pid_frein)
        fil_put, r_put = lancer(saisie(u, "put2", "put2.zzvc@exemple.test"))
        attendre(2, [fil_put], pid_frein)
    fil_creer.join(60)
    fil_put.join(60)
    show("compte puis fiche : deux succes", (r_creer[0][0], r_put[0][0]) == (201, 200), (r_creer[0][0], r_put[0]))
    show("compte puis fiche : delai de premiere liaison referme", delai(u) is None, delai(u))

    print("== Fiche supprimee entre-temps ==")
    u = salarie("suppr")
    s, r = pendant("DELETE FROM users WHERE id = :i", u, lambda: creer(u))
    show("suppression : 404 a l'unite", (s, isinstance(r, dict) and r.get("detail")) == (404, INTROUVABLE), (s, r))
    a, x, c = salarie("lot-s-a"), salarie("lot-s-x"), salarie("lot-s-c")
    s, r = pendant("DELETE FROM users WHERE id = :i", x, lambda: creer_lot([a, x, c]))
    show("suppression en lot : la fiche est introuvable", s == 201 and r["ignores"] == [{"user_id": x, "raison": INTROUVABLE}], (s, r))
    show("suppression en lot : les autres comptes et mots de passe sont rendus",
         s == 201 and [c_["user_id"] for c_ in r["crees"] if c_.get("mot_de_passe_provisoire")] == [a, c], (s, r))

    print("== Lot avec une fiche tenue ailleurs ==")
    a, x, c = salarie("lot-t-a"), salarie("lot-t-x"), salarie("lot-t-c")
    s, r = pendant("UPDATE users SET statut = 'en_depart' WHERE id = :i", x, lambda: creer_lot([a, x, c]))
    show("lot : la fiche partie est ignoree", s == 201 and r["ignores"] == [{"user_id": x, "raison": INACTIF}], (s, r))
    show("lot : les autres comptes et mots de passe sont rendus",
         s == 201 and [c_["user_id"] for c_ in r["crees"] if c_.get("mot_de_passe_provisoire")] == [a, c], (s, r))
    show("lot : aucun compte pour la fiche partie", comptes(x) == [], comptes(x))

    print("== Deux creations simultanees ==")
    u = salarie("double")
    r1, r2 = croiser(u, lambda: creer(u), lambda: creer(u))
    show("double : un 201 et un 409", sorted((r1[0], r2[0])) == [201, 409], (r1[0], r2))
    show("double : un seul compte", len(comptes(u)) == 1, comptes(u))

    def compte_informatique(identifiant):
        return call("POST", "/auth/accounts", {"username": identifiant, "role": "informatique"}, ADM)

    def porteurs(identifiant):
        return sql("SELECT role::text, user_id FROM accounts WHERE username = :n", n=identifiant)

    print("== Identifiant pris par un compte informatique pendant le lot ==")
    nom = "a.zzvc-doublon@exemple.test"
    a, x, c = salarie("dbl-a"), salarie("dbl-x", email=nom), salarie("dbl-c")
    with frein("BEFORE", x) as pid_frein:   # le controle de l'identifiant est passe, l'insertion pas encore
        fil_lot, r_lot = lancer(lambda: creer_lot([a, x, c]))
        attendre(1, [fil_lot], pid_frein)
        s_it, r_it = compte_informatique(nom)
    fil_lot.join(60)
    s, r = r_lot[0]
    show("compte IT d'abord : cree", s_it == 201, (s_it, r_it))
    show("compte IT d'abord : la fiche est ignoree avec son motif",
         s == 201 and r["ignores"] == [{"user_id": x, "raison": IDENTIFIANT_PRIS}], (s, r))
    show("compte IT d'abord : les autres comptes et mots de passe sont rendus",
         s == 201 and [c_["user_id"] for c_ in r["crees"] if c_.get("mot_de_passe_provisoire")] == [a, c], (s, r))
    show("compte IT d'abord : un seul porteur de l'identifiant", porteurs(nom) == [("informatique", None)], porteurs(nom))

    print("== Identifiant pris par le portail pendant la creation d'un compte informatique ==")
    nom = "b.zzvc-doublon@exemple.test"
    u = salarie("dbl-u", email=nom)
    with frein("AFTER", u) as pid_frein:   # compte du portail insere, pas encore valide
        fil_creer, r_creer = lancer(lambda: creer(u))
        attendre(1, [fil_creer], pid_frein)
        fil_it, r_it = lancer(lambda: compte_informatique(nom))
        bloques = attendre(2, [fil_it], pid_frein)
    fil_creer.join(60)
    fil_it.join(60)
    show("portail d'abord : les deux envois se sont croises", bloques)
    show("portail d'abord : compte du portail cree", r_creer[0][0] == 201, r_creer[0])
    show("portail d'abord : le compte IT recoit un 409 clair",
         (r_it[0][0], r_it[0][1].get("detail") if isinstance(r_it[0][1], dict) else None) == (409, VALEUR_PRISE), r_it[0])
    show("portail d'abord : un seul porteur de l'identifiant", [p[1] for p in porteurs(nom)] == [u], porteurs(nom))

    def depart(ident):
        return lambda: call("POST", f"/lifecycle/depart/{ident}", {"date_sortie": date.today().isoformat()}, ADM)

    print("== Croisements avec le depart et la purge ==")
    u = salarie("x-dep1")
    r_dep, r_creer = croiser(u, depart(u), lambda: creer(u))
    show("depart puis creation : sans conflit, 409 et aucun compte",
         sans_conflit(r_dep, r_creer) and r_dep[0] == 200 and r_creer[0] == 409 and comptes(u) == [], (r_dep, r_creer))
    u = salarie("x-dep2")
    r_creer, r_dep = croiser(u, lambda: creer(u), depart(u))
    show("creation puis depart : sans conflit, compte cree",
         sans_conflit(r_dep, r_creer) and (r_creer[0], r_dep[0]) == (201, 200), (r_creer[0], r_dep))
    u = salarie("x-purge", statut="sorti", date_sortie=date(2000, 1, 1))
    r_purge, r_creer = croiser(u, lambda: call("POST", "/rgpd/purge", {"ids": [u]}, ADM), lambda: creer(u))
    show("purge puis creation : sans conflit, 404 et aucun compte",
         sans_conflit(r_purge, r_creer) and r_purge[0] == 200 and r_creer[0] == 404 and comptes(u) == [], (r_purge, r_creer))
finally:
    sql("DROP TRIGGER IF EXISTS zzvc_frein ON accounts")
    sql("DROP FUNCTION IF EXISTS zzvc_frein()")
    sql("DELETE FROM accounts WHERE username LIKE '%.zzvc-doublon@exemple.test'")
    sql("DELETE FROM accounts WHERE user_id IN (SELECT id FROM users WHERE matricule LIKE 'ZZ-TEST-VC-%')")
    sql("DELETE FROM users WHERE matricule LIKE 'ZZ-TEST-VC-%'")

print("== %d echec(s) ==" % fails)
sys.exit(1 if fails else 0)
