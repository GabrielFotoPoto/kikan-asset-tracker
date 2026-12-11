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

"""Role lecture minimise, PR 2 : les routes autres que /users ne lui renvoient ni service, ni poste, ni dates d'arrivee
et de sortie. Pour chaque route, champs recus par informatique, rh et lecture (limitee a une entite, puis globale) :

- GET /parcours/depart/{id} : salarie sans service ni date_sortie, etape "Depart declare" sans date, retard dit par
  en_retard (sans retard_jours ni nombre de jours) ; rh et informatique inchanges ;
- GET /arrivee/{id}, GET /lifecycle/recap/{id}, GET /assignments/{id}/recap : 404 pour lecture, meme corps qu'une
  ressource inexistante ; 200 inchange pour rh et informatique ;
- GET /besoins, GET /besoins/ouverts/{id} : ni date_arrivee ni date_souhaitee pour lecture (la date souhaitee vaut la
  date d'arrivee par defaut), tri par nom du salarie ;
- GET /reports/holdings (json, csv, xlsx, pdf) : sans colonne service pour lecture (texte du PDF lu), ?service= refuse
  (400, message neutre) ;
- GET /revues/acces (json, csv, xlsx) : sans service pour lecture ; anomalie "date de sortie depassee" gardee ;
- GET /stats : pour lecture, chaque ligne par service compte au moins 5 detenteurs (le regroupement aussi), un detenteur
  hors perimetre ou absent n'est pas compte, et ?entite_id= masque la repartition par service (pas de soustraction
  entre perimetres) ; json et exports (csv, xlsx, pdf) ; inchange sinon ;
- valeurs historiques hors bornes (304 caracteres sans espace) : json, csv, xlsx et pdf sans 500, pour chaque role.

Usage :
  docker exec -i -e TEST_ADMIN_USER=admin -e TEST_ADMIN_PASSWORD=... kiktest-api python - < tests/lecture_routes_check.py

Cree des donnees ZZ (entites ZZLR*, salaries ZZLR*, comptes zz_lr_*, materiels ZZLR-SN-*, application ZZLR-App,
categorie ZZLR portable ; nettoyage : tests/cleanup_test_data.sql). Mots de passe de test tires au hasard. ASCII.
"""
import csv
import io
import json
import os
import secrets
import sys
import urllib.error
import urllib.request
from datetime import timedelta

import openpyxl
from pypdf import PdfReader
from sqlmodel import Session

from app.db import engine
from app.docname import jour_local
from app.models import Asset, AssetStatus, User

B = os.environ.get("TEST_BASE_URL", "http://localhost:8000")
ADMIN = os.environ.get("TEST_ADMIN_USER", "admin")
ADMIN_PW = os.environ.get("TEST_ADMIN_PASSWORD", "")
TEST_PW = "Zz-" + secrets.token_urlsafe(18) + "-9a"
SERVICE, GRAND, MOYEN, PETIT, PARTIS = "ZZLR Tresorerie", "ZZLR Grand", "ZZLR Moyen", "ZZLR Petit", "ZZLR Partis"
ARRIVEE = "2025-02-03"
SORTIE = jour_local() - timedelta(days=3)
SORTIE_ISO, SORTIE_FR = SORTIE.isoformat(), SORTIE.strftime("%d/%m/%Y")
AUTRES = "Autres services (regroup\u00e9s)"
MASQUE = "R\u00e9partition par service disponible sans filtre par entit\u00e9"
NEUTRE = "Param\u00e8tre non pris en charge"
fails = 0


def show(name, ok, detail=""):
    global fails
    if not ok:
        fails += 1
    print(("PASS " if ok else "FAIL ") + name + (" | " + str(detail)[:200] if detail else ""))


def call(method, path, body=None, token=None):
    h = {"Content-Type": "application/json"}
    if token:
        h["Authorization"] = "Bearer " + token
    req = urllib.request.Request(B + path, data=json.dumps(body).encode() if body is not None else None, method=method, headers=h)
    try:
        r = urllib.request.urlopen(req, timeout=60)
        return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def j(method, path, body=None, token=None):
    s, b = call(method, path, body, token)
    try:
        return s, json.loads(b or b"null")
    except ValueError:
        return s, None


def login(user, pw):
    s, r = j("POST", "/auth/login", {"username": user, "password": pw})
    return r["access_token"] if s == 200 else None


ADM = login(ADMIN, ADMIN_PW)
if not ADM:
    sys.exit("Connexion admin impossible : definir TEST_ADMIN_USER / TEST_ADMIN_PASSWORD")


def entite(code):
    s, r = j("POST", "/entites", {"code": code, "nom": code}, ADM)
    if s not in (200, 201):
        r = next(e for e in j("GET", "/entites", token=ADM)[1] if e["code"] == code)
    return r["id"]


def compte(nom, role, **portee):
    s, r = j("POST", "/auth/accounts", {"username": nom, "password": TEST_PW, "role": role, **portee}, ADM)
    if s == 409:
        acc = next(a for a in j("GET", "/auth/accounts", token=ADM)[1] if a["username"] == nom)
        j("PUT", f"/auth/accounts/{acc['id']}", {"actif": True, "role": role, "password": TEST_PW, **portee}, ADM)
    return login(nom, TEST_PW)


def en_base(uid, **valeurs):
    """Ecrit directement en base, hors API : date de sortie passee, ou valeur historique que la saisie refuse."""
    with Session(engine) as session:
        u = session.get(User, uid)
        for k, v in valeurs.items():
            setattr(u, k, v)
        session.add(u)
        session.commit()


def actif_en_base(asset_id, **valeurs):
    with Session(engine) as session:
        a = session.get(Asset, asset_id)
        for k, v in valeurs.items():
            setattr(a, k, v)
        session.add(a)
        session.commit()


def texte_pdf(corps):
    """Texte du PDF sans espaces ni retours a la ligne (une cellule etroite coupe un mot n'importe ou)."""
    return "".join("".join(p.extract_text() or "" for p in PdfReader(io.BytesIO(corps)).pages).split())


def compact(texte):
    return "".join(texte.split())


def salarie(matricule, service, arrivee=None, entite_id=None):
    corps = {"matricule": matricule, "nom": "ZZLR" + matricule[-2:], "prenom": "ZZLR" + matricule[-2:], "service": service,
             "entite_id": entite_id, "statut": "actif"}
    if arrivee:
        corps["date_arrivee"] = arrivee
    s, u = j("POST", "/users", corps, ADM)
    return u if s == 201 else None


def remettre(uid, n_serie, entite_id):
    s, a = j("POST", "/assets", {"type": "PC", "marque": "ZZLR", "numero_serie": n_serie, "entite_id": entite_id}, ADM)
    s2, asg = j("POST", "/assignments", {"user_id": uid, "asset_ids": [a["id"]], "sans_charte": True}, ADM)
    if s == 201 and s2 in (200, 201):
        ACTIF_DE[uid] = a["id"]
        return asg
    return None


ACTIF_DE = {}


def actif_affecte_sans_detenteur(n_serie, entite_id):
    s, a = j("POST", "/assets", {"type": "PC", "marque": "ZZLR", "numero_serie": n_serie, "entite_id": entite_id}, ADM)
    if s != 201:
        return None
    actif_en_base(a["id"], statut=AssetStatus.affecte)  # valeur historique : affecte sans remise en cours
    return a


def fuites(corps, *marqueurs):
    texte = corps.decode("utf-8", "replace") if isinstance(corps, bytes) else str(corps)
    return [m for m in marqueurs if m in texte]


def en_tete_xlsx(corps):
    ws = openpyxl.load_workbook(io.BytesIO(corps), read_only=True).active
    lignes = [[c for c in r] for r in ws.iter_rows(values_only=True)]
    return lignes[0] if lignes else [], lignes


# ---------------------------------------------------------------- Preparation (donnees fictives ZZLR)
EA, EB = entite("ZZLRA"), entite("ZZLRB")
TOK = {
    "informatique": compte("zz_lr_it", "informatique"),
    "rh": compte("zz_lr_rh", "rh", portee_globale=False, entites=[EA]),
    "lecture": compte("zz_lr_lecture", "lecture", portee_globale=False, entites=[EA]),
    "lecture_globale": compte("zz_lr_lecture_g", "lecture", portee_globale=True),
}
show("comptes de test connectes (informatique, rh et lecture limites a A, lecture globale)", all(TOK.values()))
LECTURES = ("lecture", "lecture_globale")
DETAILLES = ("informatique", "rh")

U = salarie("ZZLR-U1", SERVICE, ARRIVEE, EA)
V = salarie("ZZLR-V1", GRAND, "2026-09-01", EA)
W = salarie("ZZLR-W1", GRAND, "2026-06-01", EA)
X = salarie("ZZLR-X1", GRAND, None, EA)
show("salaries fictifs crees", all((U, V, W, X)))
ASG_U = remettre(U["id"], "ZZLR-SN-U", EA)
show("materiel remis au salarie U", ASG_U is not None)
j("POST", "/parametres/categories-besoin", {"nom": "ZZLR portable"}, ADM)
# W sans date souhaitee : le serveur prend sa date d'arrivee (regle metier existante) ; X a la meme date souhaitee que V.
for uid, souhait in ((U["id"], "2027-01-02"), (V["id"], "2027-03-01"), (W["id"], None), (X["id"], "2027-03-01")):
    corps = {"user_id": uid, "type": "ZZLR portable", "quantite": 1}
    if souhait:
        corps["date_souhaitee"] = souhait
    s, _ = j("POST", "/besoins", corps, ADM)
    show(f"besoin fictif cree ({souhait or 'sans date souhaitee'})", s == 201, f"HTTP {s}")
s, app = j("POST", "/applications", {"nom": "ZZLR-App", "description": "essai", "actif": True}, ADM)
s2, _ = j("POST", f"/users/{U['id']}/applications", {"application_id": app["id"], "acces": True, "note": "profil fictif"}, ADM)
show("acces applicatif fictif de U", s in (200, 201) and s2 in (200, 201), f"HTTP {s} {s2}")
s, _ = j("POST", f"/lifecycle/depart/{U['id']}", {"date_sortie": (jour_local() + timedelta(days=30)).isoformat()}, ADM)
show("depart declare pour U", s in (200, 201), f"HTTP {s}")
en_base(U["id"], date_sortie=SORTIE)  # date passee, materiel non rendu : etape de restitution en retard
# Statistiques (materiel de l'entite A) : 5 detenteurs dans GRAND et dans MOYEN, 1 dans PETIT et 1 dans SERVICE ; 4
# materiels detenus par des salaries passes ensuite dans l'entite B (hors perimetre de lecture A) et 1 materiel affecte
# sans detenteur : ces 5 materiels sont "(non renseigne)" pour lecture A, sans aucun detenteur compte.
for k in range(1, 6):
    g = salarie(f"ZZLR-G{k}", GRAND, entite_id=EA)
    remettre(g["id"], f"ZZLR-SN-G{k}", EA)
    m = salarie(f"ZZLR-M{k}", MOYEN, entite_id=EA)
    remettre(m["id"], f"ZZLR-SN-M{k}", EA)
p = salarie("ZZLR-P1", PETIT, entite_id=EA)
remettre(p["id"], "ZZLR-SN-P1", EA)
for k in range(1, 5):
    o = salarie(f"ZZLR-O{k}", PARTIS, entite_id=EA)
    remettre(o["id"], f"ZZLR-SN-O{k}", EA)
    en_base(o["id"], entite_id=EB)
show("materiel affecte sans detenteur", actif_affecte_sans_detenteur("ZZLR-SN-N1", EA) is not None)
INEXISTANT = 2000000000

# ---------------------------------------------------------------- GET /parcours/depart/{id}
print("== Parcours de depart ==")
for role in DETAILLES:
    s, r = j("GET", f"/parcours/depart/{U['id']}", token=TOK[role])
    etapes = {e["cle"]: e for e in (r or {}).get("etapes", [])}
    show(f"{role} : parcours avec service et date de sortie", s == 200 and r["salarie"].get("service") == SERVICE
         and r["salarie"].get("date_sortie") == SORTIE_ISO, r and r.get("salarie"))
    show(f"{role} : etape de depart datee, retard en jours", etapes.get("depart", {}).get("detail") == f"Sortie le {SORTIE_FR}"
         and etapes.get("restitution", {}).get("retard_jours") == 3, etapes.get("restitution"))
for role in LECTURES:
    s, corps = call("GET", f"/parcours/depart/{U['id']}", token=TOK[role])
    r = json.loads(corps) if s == 200 else {}
    etapes = {e["cle"]: e for e in r.get("etapes", [])}
    show(f"{role} : parcours lisible", s == 200, f"HTTP {s}")
    show(f"{role} : salarie = id, nom, prenom, entite_id, statut", set(r.get("salarie", {})) == {"id", "nom", "prenom", "entite_id", "statut"},
         r.get("salarie"))
    show(f"{role} : etape de depart sans date", etapes.get("depart", {}).get("detail") == "D\u00e9part d\u00e9clar\u00e9",
         etapes.get("depart"))
    rest = etapes.get("restitution", {})
    show(f"{role} : retard dit sans nombre de jours (en_retard, pas de retard_jours)", rest.get("en_retard") is True
         and "retard_jours" not in rest and rest.get("detail", "").endswith("- en retard"), rest)
    show(f"{role} : ni date de sortie, ni service, ni jours dans le corps", not fuites(corps, SORTIE_ISO, SORTIE_FR, SERVICE, "jour(s)",
                                                                                     '"service"', '"date_sortie"', "retard_jours"),
         fuites(corps, SORTIE_ISO, SORTIE_FR, SERVICE, "jour(s)", '"service"', '"date_sortie"', "retard_jours"))
    show(f"{role} : l'etat en retard reste visible (etape courante, prochaine action)", r.get("etape_courante") == "restitution")

# ---------------------------------------------------------------- 404 pour lecture : arrivee et recapitulatifs
print("== Parcours d'arrivee et recapitulatifs : 404 pour lecture ==")
ROUTES_404 = [("/arrivee/{}", U["id"], INEXISTANT), ("/lifecycle/recap/{}", U["id"], INEXISTANT),
              ("/assignments/{}/recap", ASG_U["id"], INEXISTANT)]
for gabarit, existant, absent in ROUTES_404:
    for role in DETAILLES:
        s, corps = call("GET", gabarit.format(existant), token=TOK[role])
        show(f"{role} : GET {gabarit} 200 avec le service", s == 200 and SERVICE.encode() in corps, f"HTTP {s}")
    for role in LECTURES:
        s, corps = call("GET", gabarit.format(existant), token=TOK[role])
        s2, corps2 = call("GET", gabarit.format(absent), token=TOK[role])
        show(f"{role} : GET {gabarit} -> 404, meme corps qu'inexistant", s == 404 and s2 == 404 and corps == corps2,
             f"HTTP {s} {corps[:60]!r} / {s2} {corps2[:60]!r}")

# ---------------------------------------------------------------- Besoins
print("== Besoins ==")
NOMS = {U["id"]: "U", V["id"]: "V", W["id"]: "W", X["id"]: "X"}


def besoins_zz(liste):
    return [b for b in liste or [] if b.get("user_id") in NOMS]


for role in ("informatique", "rh"):
    s, liste = j("GET", "/besoins", token=TOK[role])
    zz = besoins_zz(liste)
    show(f"{role} : GET /besoins avec date d'arrivee", s == 200 and len(zz) == 4 and all("date_arrivee" in b for b in zz), f"HTTP {s}")
    show(f"{role} : ordre inchange (date souhaitee, sinon date d'arrivee)", [NOMS[b["user_id"]] for b in zz][:2] == ["W", "U"]
         and {NOMS[b["user_id"]] for b in zz[2:]} == {"V", "X"}, [NOMS[b["user_id"]] for b in zz])
for role in LECTURES:
    s, corps = call("GET", "/besoins", token=TOK[role])
    liste = json.loads(corps) if s == 200 else []
    zz = besoins_zz(liste)
    show(f"{role} : GET /besoins sans date d'arrivee ni date souhaitee (aucune ligne)", s == 200 and len(zz) == 4
         and all("date_arrivee" not in b and "date_souhaitee" not in b for b in liste), f"HTTP {s}")
    # W n'a pas de date souhaitee : le serveur a pris sa date d'arrivee, qui ne doit apparaitre nulle part pour lecture.
    show(f"{role} : GET /besoins ni cle ni valeur de date (arrivee de W 2026-06-01 comprise)",
         not fuites(corps, '"date_arrivee"', '"date_souhaitee"', ARRIVEE, "2026-06-01", "2026-09-01"),
         fuites(corps, '"date_arrivee"', '"date_souhaitee"', ARRIVEE, "2026-06-01", "2026-09-01"))
    show(f"{role} : tri par nom du salarie (pas par date : W n'est pas en tete)",
         [NOMS[b["user_id"]] for b in zz] == ["U", "V", "W", "X"], [NOMS[b["user_id"]] for b in zz])
s, liste = j("GET", f"/besoins/ouverts/{U['id']}", token=TOK["informatique"])
show("informatique : GET /besoins/ouverts/{id} avec date d'arrivee", s == 200 and liste and liste[0].get("date_arrivee") == ARRIVEE)
s, liste = j("GET", f"/besoins/ouverts/{W['id']}", token=TOK["informatique"])
show("informatique : date souhaitee de W = sa date d'arrivee (regle metier inchangee)", s == 200 and liste
     and liste[0].get("date_souhaitee") == "2026-06-01", liste)
for role in LECTURES:
    s, corps = call("GET", f"/besoins/ouverts/{U['id']}", token=TOK[role])
    liste = json.loads(corps) if s == 200 else []
    show(f"{role} : GET /besoins/ouverts/{{id}} sans date d'arrivee ni date souhaitee", s == 200 and liste
         and all("date_arrivee" not in b and "date_souhaitee" not in b for b in liste) and not fuites(corps, ARRIVEE), f"HTTP {s}")
    s, corps = call("GET", f"/besoins/ouverts/{W['id']}", token=TOK[role])
    show(f"{role} : GET /besoins/ouverts/{{W}} sans la date d'arrivee de W (2026-06-01)", s == 200 and json.loads(corps)
         and not fuites(corps, "2026-06-01", '"date_souhaitee"'), f"HTTP {s}")
s, _ = j("GET", f"/besoins/ouverts/{U['id']}", token=TOK["rh"])
show("rh : GET /besoins/ouverts/{id} toujours refuse (403, inchange)", s == 403, f"HTTP {s}")

# ---------------------------------------------------------------- Rapports
print("== Rapports (detentions) ==")
for role in DETAILLES:
    s, r = j("GET", f"/reports/holdings?entite_id={EA}", token=TOK[role])
    show(f"{role} : rapport avec la colonne service", s == 200 and any(x.get("service") == SERVICE for x in r["rows"]), f"HTTP {s}")
    s, corps = call("GET", f"/reports/holdings?format=csv&entite_id={EA}", token=TOK[role])
    entete = next(csv.reader(io.StringIO(corps.decode("utf-8-sig")), delimiter=";"), [])
    show(f"{role} : export CSV avec Service", s == 200 and "Service" in entete and SERVICE.encode() in corps, entete)
    s, corps = call("GET", f"/reports/holdings?service={SERVICE.replace(' ', '%20')}", token=TOK[role])
    show(f"{role} : filtre ?service= toujours accepte", s == 200, f"HTTP {s}")
    s, corps = call("GET", f"/reports/holdings?format=pdf&entite_id={EA}", token=TOK[role])
    texte = texte_pdf(corps) if s == 200 else ""
    show(f"{role} : texte du PDF avec Service et sa valeur", "Service" in texte and compact(SERVICE) in texte, f"HTTP {s}")
for role in LECTURES:
    s, corps = call("GET", f"/reports/holdings?entite_id={EA}", token=TOK[role])
    r = json.loads(corps) if s == 200 else {"rows": []}
    show(f"{role} : rapport sans service (ni cle ni valeur)", s == 200 and r["rows"] and all("service" not in x for x in r["rows"])
         and not fuites(corps, SERVICE, GRAND, PETIT, '"service"'), f"HTTP {s}")
    s, corps = call("GET", f"/reports/holdings?format=csv&entite_id={EA}", token=TOK[role])
    entete = next(csv.reader(io.StringIO(corps.decode("utf-8-sig")), delimiter=";"), [])
    show(f"{role} : export CSV sans Service", s == 200 and "Service" not in entete and "Entit\u00e9" in entete
         and not fuites(corps, SERVICE, GRAND, PETIT), entete)
    s, corps = call("GET", f"/reports/holdings?format=xlsx&entite_id={EA}", token=TOK[role])
    entete, lignes = en_tete_xlsx(corps) if s == 200 else ([], [])
    show(f"{role} : export Excel sans Service", s == 200 and "Service" not in entete and "Entit\u00e9" in entete
         and not any(v in (SERVICE, GRAND, PETIT) for ligne in lignes for v in ligne), entete)
    s, corps = call("GET", f"/reports/holdings?format=pdf&entite_id={EA}", token=TOK[role])
    texte = texte_pdf(corps) if s == 200 and corps[:4] == b"%PDF" else ""
    show(f"{role} : texte du PDF sans Service ni valeur de service", bool(texte) and "Entit" in texte and "Service" not in texte
         and not fuites(texte, *(compact(v) for v in (SERVICE, GRAND, MOYEN, PETIT))), f"HTTP {s}")
    for valeur in (SERVICE.replace(" ", "%20"), ""):
        s, corps = call("GET", f"/reports/holdings?service={valeur}", token=TOK[role])
        show(f"{role} : filtre ?service={valeur or '(vide)'} refuse (400, message neutre)", s == 400
             and (json.loads(corps) or {}).get("detail") == NEUTRE and not fuites(corps, SERVICE), f"HTTP {s} {corps[:80]!r}")

# ---------------------------------------------------------------- Revue des acces
print("== Revue des acces ==")
for role in DETAILLES:
    s, r = j("GET", "/revues/acces", token=TOK[role])
    lu = [x for x in r["rows"] if x.get("matricule") == "ZZLR-U1"] if s == 200 else []
    show(f"{role} : qui a acces a quoi, avec le service", lu and lu[0].get("service") == SERVICE, lu)
for role in LECTURES:
    s, corps = call("GET", "/revues/acces", token=TOK[role])
    r = json.loads(corps) if s == 200 else {"rows": []}
    lu = [x for x in r["rows"] if x.get("matricule") == "ZZLR-U1"]
    show(f"{role} : qui a acces a quoi, sans service (ni cle ni valeur)", lu and all("service" not in x for x in r["rows"])
         and not fuites(corps, SERVICE, '"service"'), lu)
    s, corps = call("GET", "/revues/acces?format=csv", token=TOK[role])
    entete = next(csv.reader(io.StringIO(corps.decode("utf-8-sig")), delimiter=";"), [])
    show(f"{role} : export CSV sans Service", s == 200 and "Service" not in entete and "Application" in entete
         and not fuites(corps, SERVICE), entete)
    s, corps = call("GET", "/revues/acces?format=xlsx", token=TOK[role])
    entete, lignes = en_tete_xlsx(corps) if s == 200 else ([], [])
    show(f"{role} : export Excel sans Service, date de mise a jour gardee", s == 200 and "Service" not in entete
         and "Mis \u00e0 jour le" in entete and not any(v == SERVICE for ligne in lignes for v in ligne), entete)
    s, r = j("GET", "/revues/anomalies", token=TOK[role])
    an = [x for x in (r or {}).get("anomalies", []) if x.get("matricule") == "ZZLR-U1"]
    show(f"{role} : anomalie 'date de sortie depassee' gardee, sans la date", an and "date de sortie d\u00e9pass\u00e9e" in an[0]["anomalie"]
         and not fuites(json.dumps(r), SORTIE_ISO, SORTIE_FR), an)

# ---------------------------------------------------------------- Statistiques par service (seuil de 5 detenteurs)
print("== Statistiques par service ==")
s, r = j("GET", f"/stats?entite_id={EA}", token=TOK["rh"])
par = {x["service"]: x["count"] for x in (r or {}).get("par_service", [])}
show("rh : repartition par service inchangee (petits services nommes)", par.get(GRAND) == 5 and par.get(PETIT) == 1
     and par.get(SERVICE) == 1 and AUTRES not in par, par)
s, r = j("GET", f"/stats?entite_id={EA}", token=TOK["informatique"])
par = {x["service"]: x["count"] for x in (r or {}).get("par_service", [])}
show("informatique : repartition par service inchangee", par.get(PETIT) == 1 and AUTRES not in par, par)
s, r = j("GET", "/stats", token=TOK["lecture"])
# 2 detenteurs dans les petits services (PETIT, SERVICE) et 0 pour les 5 materiels "(non renseigne)" : le regroupement
# compterait moins de 5 detenteurs, GRAND (le plus petit service garde, a egalite avec MOYEN) le rejoint.
show("lecture (entite A) : chaque ligne a au moins 5 detenteurs, regroupement compris", s == 200 and r["par_service"] ==
     [{"service": MOYEN, "count": 5}, {"service": AUTRES, "count": 12}], r and r.get("par_service"))
show("lecture (entite A) : la somme des lignes est le total du materiel affecte (rien a soustraire)",
     s == 200 and sum(x["count"] for x in r["par_service"]) == r["actifs_par_statut"].get("affecte"), r and r.get("actifs_par_statut"))


def texte_export(fmt, s, corps):
    if s != 200:
        return ""
    if fmt == "pdf":
        return texte_pdf(corps) if corps[:4] == b"%PDF" else ""
    if fmt == "xlsx":
        return " ".join(str(v) for f in openpyxl.load_workbook(io.BytesIO(corps), read_only=True).worksheets
                        for ligne in f.iter_rows(values_only=True) for v in ligne if v is not None)
    return corps.decode("utf-8-sig", "replace")


for role in LECTURES:
    s, corps = call("GET", "/stats", token=TOK[role])
    show(f"{role} : aucun petit service nomme dans les statistiques", s == 200 and not fuites(corps, PETIT, SERVICE, PARTIS),
         fuites(corps, PETIT, SERVICE, PARTIS))
    for fmt in ("csv", "xlsx", "pdf"):
        s, corps = call("GET", f"/stats?format={fmt}", token=TOK[role])
        texte = texte_export(fmt, s, corps)
        cherche = compact if fmt == "pdf" else (lambda x: x)
        show(f"{role} : export {fmt} des statistiques sans petit service", bool(texte) and cherche(AUTRES) in texte
             and not fuites(texte, cherche(PETIT), cherche(SERVICE)), f"HTTP {s}")
    # Filtre par entite : pas de repartition par service (sinon toutes entites - entite A = comptes de l'entite B)
    s, r = j("GET", f"/stats?entite_id={EA}", token=TOK[role])
    show(f"{role} : ?entite_id= sans repartition par service (pas de soustraction)", s == 200 and r["par_service"] == []
         and r.get("par_service_masque") == MASQUE and r["filtres"]["entite_id"] == EA, r and r.get("par_service"))
    for fmt in ("csv", "xlsx", "pdf"):
        s, corps = call("GET", f"/stats?format={fmt}&entite_id={EA}", token=TOK[role])
        texte = texte_export(fmt, s, corps)
        cherche = compact if fmt == "pdf" else (lambda x: x)
        show(f"{role} : export {fmt} avec ?entite_id= sans aucun service", bool(texte) and cherche(MASQUE) in texte
             and not fuites(texte, *(cherche(v) for v in (GRAND, MOYEN, PETIT, SERVICE, AUTRES))), f"HTTP {s}")
for role in DETAILLES:
    s, r = j("GET", f"/stats?entite_id={EA}", token=TOK[role])
    par = {x["service"]: x["count"] for x in (r or {}).get("par_service", [])}
    show(f"{role} : ?entite_id= garde la repartition par service nommee", par.get(MOYEN) == 5 and par.get(PETIT) == 1
         and "par_service_masque" not in (r or {}), par)

# ---------------------------------------------------------------- Valeurs historiques hors bornes : pas de 500
print("== Valeurs historiques hors bornes ==")
LONG_SERVICE = "ZZLR" + "S" * 300  # 304 caracteres sans espace ; borne de saisie : 100
LONG_MODELE = "ZZLR" + "M" * 300
en_base(U["id"], service=LONG_SERVICE)
actif_en_base(ACTIF_DE[U["id"]], modele=LONG_MODELE, marque=LONG_MODELE)
for role in ("informatique", "rh") + LECTURES:
    codes = [call("GET", chemin, token=TOK[role])[0] for chemin in (
        f"/parcours/depart/{U['id']}", "/besoins", f"/reports/holdings?entite_id={EA}", "/revues/acces", "/stats")]
    show(f"{role} : parcours, besoins, rapports, revue et statistiques lisibles (pas de 500)", codes == [200] * 5, codes)
    for chemin in (f"/reports/holdings?entite_id={EA}&format=", "/stats?format="):
        for fmt in ("csv", "xlsx", "pdf"):
            s, corps = call("GET", chemin + fmt, token=TOK[role])
            texte = texte_export(fmt, s, corps)
            nom = chemin.split("?")[0] + " " + fmt
            show(f"{role} : {nom} avec valeurs de 304 caracteres (pas de 500)", s == 200 and bool(texte), f"HTTP {s}")
            if role in LECTURES:
                show(f"{role} : {nom} sans le service hors bornes", compact(LONG_SERVICE) not in compact(texte), f"HTTP {s}")
            elif chemin.startswith("/reports") and fmt != "pdf":
                show(f"{role} : {nom} garde la valeur entiere", LONG_SERVICE in texte and LONG_MODELE in texte, f"HTTP {s}")

print(f"\n{fails} echec(s)")
sys.exit(1 if fails else 0)
