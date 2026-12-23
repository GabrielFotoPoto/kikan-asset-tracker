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

"""Unicite de l'e-mail d'un salarie sous ecritures simultanees, sur TOUTES les ecritures : ecran (POST et PUT /users), import CSV
(petit fichier et gros fichier), PUT /v1/users (lot), import GLPI, arrivee /v1, et leur melange. Aussi : lots croises sans
interblocage, doublons anciens toujours modifiables, champ vide jamais rempli par un e-mail deja pris.

Usage :
  docker exec -i -e TEST_ADMIN_USER=admin -e TEST_ADMIN_PASSWORD=... kikan-api python - < tests/verrou_identifiants_check.py

Cree des jetons ZZVL* (source zzvl) et des salaries ZZVL (prenom ZZVL..., nettoyage : tests/cleanup_test_data.sql). Donnees
fictives seulement. Code de sortie 1 si un test echoue. Ce fichier reste en ASCII.
"""
import json
import os
import sys
import threading
import urllib.error
import urllib.request
from datetime import timedelta
from types import SimpleNamespace

sys.path.insert(0, "/app")

from sqlalchemy import func  # noqa: E402
from sqlmodel import Session, select  # noqa: E402

from app import glpi  # noqa: E402
from app.db import engine  # noqa: E402
from app.docname import jour_local  # noqa: E402
from app.models import User  # noqa: E402

B = os.environ.get("TEST_BASE_URL", "http://localhost:8000")
ADMIN = os.environ.get("TEST_ADMIN_USER", "admin")
ADMIN_PW = os.environ.get("TEST_ADMIN_PASSWORD", "")
SRC = "zzvl"
DEMAIN = (jour_local() + timedelta(days=10)).isoformat()
SIMULTANES = 6
fails = 0


def show(name, ok, detail=""):
    global fails
    if not ok:
        fails += 1
    print(("PASS " if ok else "FAIL ") + name + (" | " + str(detail)[:200] if detail else ""))


def call(method, path, payload=None, bearer=None, raw=None, ctype="application/json"):
    h = {"Content-Type": ctype}
    if bearer:
        h["Authorization"] = "Bearer " + bearer
    data = raw if raw is not None else (json.dumps(payload).encode() if payload is not None else None)
    req = urllib.request.Request(B + path, data=data, method=method, headers=h)
    try:
        r = urllib.request.urlopen(req, timeout=60)
        status, body = r.status, r.read()
    except urllib.error.HTTPError as e:
        status, body = e.code, e.read()
    try:
        return status, json.loads(body) if body else None
    except ValueError:
        return status, body


def login(user, pw):
    s, b = call("POST", "/auth/login", {"username": user, "password": pw})
    return b["access_token"] if s == 200 else None


ADM = login(ADMIN, ADMIN_PW)
if not ADM:
    sys.exit("Connexion admin impossible")


def adm(method, path, payload=None):
    return call(method, path, payload, bearer=ADM)


def import_csv(lignes):
    """Import reel d'un fichier de salaries (colonnes matricule;nom;prenom;email)."""
    contenu = ("matricule;nom;prenom;email\r\n" + "".join("%s;%s;%s;%s\r\n" % l for l in lignes)).encode()
    bd = "----kikanVL"
    corps = (f'--{bd}\r\nContent-Disposition: form-data; name="file"; filename="x.csv"\r\n'
             "Content-Type: text/csv\r\n\r\n").encode() + contenu + f"\r\n--{bd}--\r\n".encode()
    return call("POST", "/import/utilisateurs", bearer=ADM, raw=corps, ctype="multipart/form-data; boundary=" + bd)


def simultanees(appels):
    """Lance les appels au meme instant (barriere) ; retourne les resultats dans l'ordre des appels (exception comprise)."""
    barriere, sorties = threading.Barrier(len(appels)), [None] * len(appels)

    def lancer(rang):
        barriere.wait()
        try:
            sorties[rang] = appels[rang]()
        except Exception as exc:  # noqa: BLE001  (une erreur doit se voir dans le detail, pas arreter la suite)
            sorties[rang] = ("exception", repr(exc))

    fils = [threading.Thread(target=lancer, args=(rang,)) for rang in range(len(appels))]
    for f in fils:
        f.start()
    for f in fils:
        f.join()
    return sorties


def fiches_avec_email(email):
    with Session(engine) as ses:
        return len(ses.exec(select(User.id).where(func.lower(User.email) == email.lower())).all())


def creer_en_base(prenom, email=None):
    """Fiche ecrite directement en base (doublon ancien, fiche sans e-mail) : hors des regles de l'application."""
    with Session(engine) as ses:
        u = User(nom="FICTIF", prenom=prenom, email=email)
        ses.add(u)
        ses.commit()
        return u.id


def jeton(nom, droits):
    s, r = adm("POST", "/integrations/tokens", {"nom": nom, "source": SRC, "droits": droits, "portee_globale": True, "jours": 1})
    return r.get("jeton") if s == 201 else None


OUTIL = jeton("ZZVL Outil global", ["users_lecture", "users_ecriture", "arrivees_ecriture", "users_correction"])
show("jeton outil cree", bool(OUTIL))


def ecran_creer(prenom, email, matricule=None):
    return adm("POST", "/users", {"nom": "FICTIF", "prenom": prenom, "email": email, "matricule": matricule})


def ecran_email(user_id, email):
    s, fiche = adm("GET", "/users/%d" % user_id)
    if s != 200:
        return s, fiche
    return adm("PUT", "/users/%d" % user_id, {**{k: fiche[k] for k in ("nom", "prenom", "matricule", "entite_id", "service",
                                                                           "statut", "date_arrivee", "acronyme")},
                                                "email": email})


def v1_lot(items):
    return call("POST", "/v1/users/_batch", {"items": items}, bearer=OUTIL)


def v1_un(ext, email, prenom, **champs):
    """PUT /v1/users/{id_externe} : creer ou completer une fiche (meme fonction que le lot)."""
    return call("PUT", "/v1/users/" + ext, {"nom": "FICTIF", "prenom": prenom, "email": email, **champs}, bearer=OUTIL)


def v1_arrivee(ext, email, prenom):
    return call("POST", "/v1/arrivees", {"id_externe": ext, "nom": "FICTIF", "prenom": prenom, "email": email,
                                         "date_arrivee": DEMAIN}, bearer=OUTIL)


GLPI_SANS_ENTITE = SimpleNamespace(entites={}, entite_kikan=None)   # seuls champs lus pour des salaries


def glpi_import(ext, email, prenom):
    """Import GLPI d'un salarie, dans le processus (sans serveur GLPI) : meme fonction que la route d'import."""
    snap = glpi.Snapshot(users={ext: {"externe_id": ext, "nom": "FICTIF", "prenom": prenom, "email": email, "matricule": None,
                                      "login": prenom.lower().replace(" ", "."), "entite_id": 0}})
    with Session(engine) as ses:
        return glpi.import_apply(ses, GLPI_SANS_ENTITE, snap, [], [{"externe_id": ext, "entite_id": None, "homonyme": "creer"}])


def en_erreur(sortie):
    """Appel plante, expire (API figee), erreur 5xx, ou element de lot en erreur (un interblocage finirait ainsi)."""
    if isinstance(sortie, dict):   # import GLPI dans le processus
        return any(r["resultat"] == "refuse" for r in sortie["resultats"])
    statut, corps = sortie
    return statut == "exception" or statut >= 500 or (
        isinstance(corps, dict) and (corps.get("resultat") == "refuse" or corps.get("code") == "modification_concurrente"))


def resume(sortie):
    if isinstance(sortie, dict):
        return [r["resultat"] for r in sortie["resultats"]]
    statut, corps = sortie
    return (statut, corps.get("resultat") or corps.get("imported") or corps.get("detail")) if isinstance(corps, dict) else sortie


def tours(nom, n, appels):
    """Rejoue n fois des appels simultanes sur un meme e-mail ; appels(tour, email) -> liste de fonctions. Ecart : autre chose
    qu'une seule fiche, ou un appel en erreur."""
    ecarts = []
    for tour in range(n):
        email = "zzvl.%s%d@exemple.test" % (nom, tour)
        sorties = simultanees(appels(tour, email))
        if fiches_avec_email(email) != 1 or any(en_erreur(s) for s in sorties):
            ecarts.append((tour, fiches_avec_email(email), [resume(s) for s in sorties]))
    return ecarts


print("== Ecran ==")
ecarts = tours("ecran", 4, lambda t, e: [lambda i=i: ecran_creer("ZZVL Ecran %d %d" % (t, i), e) for i in range(SIMULTANES)])
show("creations simultanees a l'ecran avec le meme e-mail : une seule fiche", not ecarts, ecarts)

ecarts = []
for tour in range(3):
    ids = [ecran_creer("ZZVL Modif %d %d" % (tour, i), None)[1]["id"] for i in range(SIMULTANES)]
    email = "zzvl.modif%d@exemple.test" % tour
    statuts = [st for st, _ in simultanees([lambda u=u: ecran_email(u, email) for u in ids])]
    if fiches_avec_email(email) != 1 or statuts.count(200) != 1 or set(statuts) - {200, 409}:
        ecarts.append((tour, fiches_avec_email(email), statuts))
show("modifications simultanees a l'ecran vers le meme e-mail : une seule fiche le recoit, les autres 409", not ecarts, ecarts)

s, r = ecran_creer("ZZVL Casse", "ZZVL.MODIF0@EXEMPLE.TEST")
show("ecran : e-mail deja pris (autre casse) -> 409 qui nomme le champ", s == 409 and "mail" in str(r.get("detail")), (s, r))
anciens = [creer_en_base("ZZVL Ancien %d" % i, "zzvl.ancien@exemple.test") for i in range(2)]
s, r = ecran_email(anciens[0], "zzvl.ancien@exemple.test")
show("doublon ancien : la fiche reste modifiable sans changer son e-mail", s == 200, (s, r))
s, r = ecran_email(anciens[0], "ZZVL.Ancien@exemple.test")
show("doublon ancien : changer seulement la casse de son propre e-mail reste permis", s == 200, (s, r))

print("== Import CSV ==")
ecarts = tours("csv", 3, lambda t, e: [lambda i=i: import_csv([("", "FICTIF", "ZZVL Csv %d %d" % (t, i), e)]) for i in range(4)])
show("imports CSV simultanes avec le meme e-mail : une seule fiche", not ecarts, ecarts)

s, r = import_csv([("", "FICTIF", "ZZVL CsvPris", "zzvl.csv0@exemple.test"),
                   ("", "FICTIF", "ZZVL CsvDouble 1", "zzvl.csvdouble@exemple.test"),
                   ("", "FICTIF", "ZZVL CsvDouble 2", "ZZVL.CsvDouble@exemple.test")])
show("import CSV : e-mail deja en base ou deja dans le fichier -> ligne ignoree", s == 200 and r.get("imported") == 1
     and fiches_avec_email("zzvl.csv0@exemple.test") == 1 and fiches_avec_email("zzvl.csvdouble@exemple.test") == 1, (s, r))

# Gros fichier : au-dela d'un certain nombre de valeurs, le lot passe seul (un seul verrou) au lieu d'un verrou par valeur.
GROS = 150
ecarts = []
for tour in range(2):
    emails = ["zzvl.gros%d-%d@exemple.test" % (tour, n) for n in range(GROS)]
    sorties = simultanees([lambda i=i: import_csv([("", "FICTIF", "ZZVL Gros %d %d %d" % (tour, i, n), e)
                                                   for n, e in enumerate(emails)]) for i in range(2)]
                          + [lambda: ecran_creer("ZZVL GrosEcran %d" % tour, emails[GROS // 2])])
    comptes = {e: fiches_avec_email(e) for e in emails}
    statuts = [st for st, _ in sorties]
    if any(c != 1 for c in comptes.values()) or statuts[:2] != [200, 200] or statuts[2] not in (201, 409)             or sum(r["imported"] for _, r in sorties[:2]) + (statuts[2] == 201) != GROS:
        ecarts.append((tour, [st for st, _ in sorties], [e for e, c in comptes.items() if c != 1][:3]))
show("deux gros imports CSV et l'ecran en meme temps : une fiche par e-mail, aucune erreur", not ecarts, ecarts)

print("== PUT /v1/users et lot POST /v1/users/_batch ==")
ecarts = tours("put", 4, lambda t, e: [lambda i=i: v1_un("zzvl-p%d-%d" % (t, i), e, "ZZVL Put %d %d" % (t, i))
                                         for i in range(SIMULTANES)])
show("PUT /v1/users simultanes avec le meme e-mail : une seule fiche (les autres sont liees)", not ecarts, ecarts)

ecarts = []
for tour in range(4):
    a, b = "zzvl.croise%d-a@exemple.test" % tour, "zzvl.croise%d-b@exemple.test" % tour
    sorties = simultanees([lambda i=i: v1_lot([{"id_externe": "zzvl-x%d-%d-%s" % (tour, i, cle), "nom": "FICTIF",
                                                "prenom": "ZZVL Croise %d %d %s" % (tour, i, cle), "email": e}
                                               for cle, e in (("a", a), ("b", b))[::1 if i % 2 else -1]])
                           for i in range(SIMULTANES)])
    # Fiche deja liee a l'id_externe d'un autre lot : "conflit" attendu ; "refuse" (Donnees non traitables) trahirait un interblocage.
    refus = [r for st, rep in sorties if st == 200 for r in rep["resultats"] if r["resultat"] not in ("cree", "lie", "conflit")]
    if fiches_avec_email(a) != 1 or fiches_avec_email(b) != 1 or refus or any(st != 200 for st, _ in sorties):
        ecarts.append((tour, [st for st, _ in sorties], refus[:2]))
show("lots croises (a puis b, b puis a) : une fiche par e-mail, aucun element en erreur (pas d'interblocage)", not ecarts, ecarts)

sans_email = [creer_en_base("ZZVL Vide %d" % i) for i in range(2)]
liaisons = [v1_un("zzvl-vide-%d" % i, None, "ZZVL Vide %d" % i, homonyme="lier")[1].get("resultat")   # meme nom : lier
            for i in range(len(sans_email))]
show("fiches sans e-mail liees a un id_externe", liaisons == ["lie", "lie"], liaisons)
s, res = v1_un("zzvl-vide-0", "zzvl.put0@exemple.test", "ZZVL Vide 0")
show("champ e-mail vide jamais rempli avec un e-mail deja pris : ignore et signale",
     s == 200 and fiches_avec_email("zzvl.put0@exemple.test") == 1 and "email" in (res.get("champs_ignores") or []), (s, res))
ecarts = []
for tour in range(3):
    exts = []
    for i in range(SIMULTANES):
        prenom = "ZZVL Remplir %d %d" % (tour, i)
        creer_en_base(prenom)
        exts.append((v1_un("zzvl-r%d-%d" % (tour, i), None, prenom, homonyme="lier")[1].get("resultat"), prenom))
    email = "zzvl.remplir%d@exemple.test" % tour
    sorties = simultanees([lambda i=i, p=p: v1_un("zzvl-r%d-%d" % (tour, i), email, p) for i, (_, p) in enumerate(exts)])
    if fiches_avec_email(email) != 1 or {lie for lie, _ in exts} != {"lie"}:
        ecarts.append((tour, fiches_avec_email(email), [r.get("resultat") for _, r in sorties]))
show("fiches sans e-mail completees en meme temps avec le meme e-mail : une seule le recoit", not ecarts, ecarts)

print("== Import GLPI ==")
ecarts = tours("glpi", 3, lambda t, e: [lambda i=i: glpi_import("User:zzvl%d%d" % (t, i), e, "ZZVL Glpi %d %d" % (t, i))
                                          for i in range(4)])
show("imports GLPI simultanes avec le meme e-mail : une seule fiche", not ecarts, ecarts)

print("== Toutes les ecritures en meme temps ==")
ecarts = tours("mix", 6, lambda t, e: [
    lambda: ecran_creer("ZZVL Mix ecran %d" % t, e),
    lambda: import_csv([("", "FICTIF", "ZZVL Mix csv %d" % t, e)]),
    lambda: v1_un("zzvl-mput-%d" % t, e, "ZZVL Mix put %d" % t),
    lambda: v1_arrivee("zzvl-marr-%d" % t, e, "ZZVL Mix arrivee %d" % t),
    lambda: glpi_import("User:zzvlm%d" % t, e, "ZZVL Mix glpi %d" % t),
])
show("ecran, CSV, PUT /v1/users, arrivee /v1 et GLPI en meme temps avec le meme e-mail : une seule fiche", not ecarts, ecarts)

print("RESULTAT : %s" % ("ECHEC (%d)" % fails if fails else "OK"))
sys.exit(1 if fails else 0)
