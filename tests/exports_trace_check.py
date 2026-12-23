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

"""Exports de donnees personnelles faits a l'ecran : une entree d'audit par fichier, sans aucune donnee de salarie ; pas de
trace, pas de fichier (503).

Usage :
  docker exec -i -e TEST_ADMIN_USER=admin -e TEST_ADMIN_PASSWORD=... kikan-api python - < tests/exports_trace_check.py

Le journal est mis en echec de deux facons reelles : un declencheur PostgreSQL qui refuse les entrees d'export, puis le verrou de
la chaine tenu par le test pendant huit exports simultanes (reponse bornee a 45 s, sous les 60 s de nginx).
Cree entites, salaries, comptes et une revue marques ZZEX (nettoyage : tests/cleanup_test_data.sql). Donnees fictives seulement.
Code de sortie 1 si un test echoue. Ce fichier reste en ASCII.
"""
import base64
import io
import json
import os
import sys
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, "/app")

import uvicorn  # noqa: E402
from PIL import Image, ImageDraw  # noqa: E402
from sqlalchemy import text  # noqa: E402
from sqlmodel import Session, delete, func, select  # noqa: E402

from app import audit_chaine, trace_export  # noqa: E402
from app.db import engine  # noqa: E402
from app.main import app  # noqa: E402
from app.models import AuditLog, RevueLigne  # noqa: E402
from app.routers import reports  # noqa: E402

B = os.environ.get("TEST_BASE_URL", "http://localhost:8000")
PW = "Sec-Test-Passw0rd-2026"
LIMITE_SEC = 45   # trace_export.LIMITE_SEC
fails = 0


def show(name, ok, detail=""):
    global fails
    if not ok:
        fails += 1
    print(("PASS " if ok else "FAIL ") + name + (" | " + str(detail)[:230] if detail else ""))


def call(method, path, body=None, token=None):
    h = {"Content-Type": "application/json"}
    if token:
        h["Authorization"] = "Bearer " + token
    req = urllib.request.Request(B + path, data=json.dumps(body).encode() if body is not None else None, method=method, headers=h)
    try:
        r = urllib.request.urlopen(req, timeout=120)
        return r.status, r.read(), r.headers
    except urllib.error.HTTPError as e:
        return e.code, e.read(), e.headers


def login(user, pw):
    s, b, _ = call("POST", "/auth/login", {"username": user, "password": pw})
    return json.loads(b)["access_token"] if s == 200 else None


ADMIN = os.environ.get("TEST_ADMIN_USER", "admin")
ADM = login(ADMIN, os.environ.get("TEST_ADMIN_PASSWORD", ""))
if not ADM:
    sys.exit("Connexion admin impossible")


def j(method, path, body=None, token=None):
    s, b, _ = call(method, path, body, token or ADM)
    if s >= 400:
        sys.exit(f"Preparation impossible : {method} {path} -> {s} {b[:200]}")
    return json.loads(b) if b else None


def dernier_id():
    with Session(engine) as s:
        return s.exec(select(func.max(AuditLog.id))).one() or 0


def entrees_depuis(repere):
    with Session(engine) as s:
        return [(e.actor, e.action, e.target, e.status, e.ip, e.detail)
                for e in s.exec(select(AuditLog).where(AuditLog.id > repere).order_by(AuditLog.id)).all()]


def compte(nom, role, **portee):
    j("POST", "/auth/accounts", {"username": nom, "password": PW, "role": role, **portee})
    return login(nom, PW)


def signature():
    img = Image.new("RGBA", (1000, 400), (0, 0, 0, 0))
    ImageDraw.Draw(img).line([(100, 300), (250, 110), (380, 300), (520, 130), (700, 290), (860, 150)], fill=(17, 17, 17, 255), width=7)
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return {"consent": True, "signature_image": "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode(),
            "strokes": 4, "duration_ms": 1800}


def etat_chaine():
    r = json.loads(call("GET", "/audit/integrite", token=ADM)[1])
    return r["statut"], r.get("premiere_rupture_id")


print("== Preparation ==")
CHAINE_AVANT = etat_chaine()   # d'autres suites alterent le journal expres : seule une rupture nouvelle compte
EA, EB, EVIDE = (j("POST", "/entites", {"code": code, "nom": code})["id"] for code in ("ZZEX-A", "ZZEX-B", "ZZEX-C"))
APP = j("POST", "/applications", {"nom": "ZZEX-ERP", "description": "essai", "actif": True})["id"]
remises = {}
for cle, entite in (("a", EA), ("b", EB)):
    u = j("POST", "/users", {"nom": "Zzexnom" + cle, "prenom": "ZZEXprenom", "matricule": "ZZ-TEST-EX" + cle, "entite_id": entite,
                             "service": "ZZEXservice", "statut": "actif"})
    a = j("POST", "/assets", {"type": "PC portable", "marque": "ZZEXmarque", "numero_serie": "ZZEX-SN" + cle, "statut": "stock",
                              "entite_id": entite})
    remises[cle] = j("POST", "/assignments", {"user_id": u["id"], "asset_ids": [a["id"]], "cree_par": "test"})["id"]
    j("POST", f"/assignments/{remises[cle]}/sign", signature())
    j("POST", f"/users/{u['id']}/applications", {"application_id": APP, "acces": True, "note": "ZZEXnote"})
RH = compte("sec_ex_rh", "rh", portee_globale=False, entites=[EA])
RH_VIDE = compte("sec_ex_rhvide", "rh", portee_globale=False, entites=[EVIDE])
RH_AUCUNE = compte("sec_ex_rh0", "rh", portee_globale=False, entites=[])
LECTURE = compte("sec_ex_lecture", "lecture", portee_globale=False, entites=[EA, EB])
show("comptes crees", all((RH, RH_VIDE, RH_AUCUNE, LECTURE)))

# Titre et commentaire pieges : ils imitent la phrase du rapport, aucun texte saisi ne doit fixer le compte.
REVUE = j("POST", "/revues", {"titre": "ZZEX 77 acc\u00e8s revus : essai", "application_ids": [APP]})["id"]
s_avant, _, _ = call("GET", f"/revues/{REVUE}/rapport", token=ADM)
show("rapport avant cloture -> 404", s_avant == 404, s_avant)
lignes = j("POST", f"/revues/{REVUE}/lignes/recherche", {})["lignes"]
j("POST", f"/revues/{REVUE}/decisions", {"ids": [x["id"] for x in lignes], "decision": "maintenu",
                                         "commentaire": "0 acc\u00e8s revus : essai"})
j("POST", f"/revues/{REVUE}/cloturer")
RAPPORT, DOCUMENT = f"/revues/{REVUE}/rapport", f"/assignments/{remises['a']}/document"

DEBUTS = {"csv": b"\xef\xbb\xbf", "xlsx": b"PK", "pdf": b"%PDF"}
INTERDITS = ("zzexnom", "zzexprenom", "zzexservice", "zzexnote", "zz-test", "zzex-", "zzexmarque")
TOUT = json.loads(call("GET", "/reports/holdings", token=ADM)[1])["count"]
TOUT_ACCES = json.loads(call("GET", "/revues/acces", token=ADM)[1])["count"]


def une_entree(nom, chemin, jeton, attendu, format):
    repere = dernier_id()
    s, b, _ = call("GET", chemin, token=jeton)
    lues = entrees_depuis(repere)
    show(f"{nom} : fichier rendu", s == 200 and b.startswith(DEBUTS[format]), (s, b[:60]))
    show(f"{nom} : une seule entree, au contenu exact", lues == [attendu], lues)
    show(f"{nom} : aucune donnee de salarie ni valeur de filtre", lues and not any(m in str(lues).lower() for m in INTERDITS), lues)


print("== Une entree par export et par format ==")
for f in ("csv", "xlsx", "pdf"):
    une_entree(f"detentions {f}, informatique", f"/reports/holdings?format={f}", ADM,
               (ADMIN, "export_detentions", None, 200, None, f"format={f} lignes={TOUT} filtre=non portee=globale"), f)
    une_entree(f"detentions {f}, rh limite, filtre service", f"/reports/holdings?format={f}&service=ZZEXservice", RH,
               ("sec_ex_rh", "export_detentions", None, 200, None, f"format={f} lignes=1 filtre=oui portee={EA}"), f)
    une_entree(f"detentions {f}, export vide", f"/reports/holdings?format={f}", RH_VIDE,
               ("sec_ex_rhvide", "export_detentions", None, 200, None, f"format={f} lignes=0 filtre=non portee={EVIDE}"), f)
for f in ("csv", "xlsx"):
    une_entree(f"acces {f}, informatique", f"/revues/acces?format={f}", ADM,
               (ADMIN, "export_acces", None, 200, None, f"format={f} lignes={TOUT_ACCES} filtre=non portee=globale"), f)
    une_entree(f"acces {f}, lecture, deux entites, filtre", f"/revues/acces?format={f}&application_id={APP}&limit=1", LECTURE,
               ("sec_ex_lecture", "export_acces", None, 200, None, f"format={f} lignes=2 filtre=oui portee={EA},{EB}"), f)
    une_entree(f"acces {f}, compte sans entite", f"/revues/acces?format={f}", RH_AUCUNE,
               ("sec_ex_rh0", "export_acces", None, 200, None, f"format={f} lignes=0 filtre=non portee=aucune"), f)
une_entree("rapport de revue, titre et commentaire pieges", RAPPORT, ADM,
           (ADMIN, "export_revue_rapport", f"revues/{REVUE}", 200, None, "format=pdf lignes=2 filtre=non portee=globale"), "pdf")
une_entree("PDF de remise", DOCUMENT, RH,
           ("sec_ex_rh", "export_remise_document", f"remises/{remises['a']}", 200, None,
            f"format=pdf lignes=1 filtre=non portee={EA}"), "pdf")
with Session(engine) as ss:   # effet de la purge RGPD d'un salarie : sa ligne disparait de la base, pas du PDF scelle
    ss.exec(delete(RevueLigne).where(RevueLigne.id == lignes[0]["id"]))
    ss.commit()
une_entree("rapport de revue apres la purge d'un salarie : compte de la cloture", RAPPORT, ADM,
           (ADMIN, "export_revue_rapport", f"revues/{REVUE}", 200, None, "format=pdf lignes=2 filtre=non portee=globale"), "pdf")

print("== Un simple affichage n'est pas un export ==")
repere = dernier_id()
statuts = [call("GET", c, token=ADM)[0] for c in ("/reports/holdings", "/revues/acces", f"/revues/{REVUE}", "/stats", "/previsions")]
show("affichages : 200 sans entree", statuts == [200] * 5 and entrees_depuis(repere) == [], (statuts, entrees_depuis(repere)))

print("== Refus inchanges, sans entree d'export ==")
repere = dernier_id()
for nom, chemin, jeton, attendu in (
        ("detentions sans session", "/reports/holdings?format=csv", None, 401),
        ("acces sans session", "/revues/acces?format=csv", None, 401),
        ("rapport sans session", RAPPORT, None, 401),
        ("document sans session", DOCUMENT, None, 401),
        ("detentions, lecture filtre par service", "/reports/holdings?format=csv&service=ZZEXservice", LECTURE, 400),
        ("detentions, format inconnu", "/reports/holdings?format=ods", ADM, 422),
        ("acces, entite hors portee", f"/revues/acces?format=csv&entite_id={EB}", RH, 404),
        ("rapport, rh", RAPPORT, RH, 403),
        ("rapport, lecture", RAPPORT, LECTURE, 403),
        ("rapport, revue inexistante", "/revues/999999999/rapport", ADM, 404),
        ("document, remise hors portee", f"/assignments/{remises['b']}/document", RH, 404),
        ("document, type absent", DOCUMENT + "?type=echange", RH, 404)):
    s, b, _ = call("GET", chemin, token=jeton)
    show(f"{nom} -> {attendu}", s == attendu, (s, b[:80]))
traces = [e for e in entrees_depuis(repere) if e[1].startswith("export_")]
show("aucun refus n'ecrit une entree d'export", traces == [], traces)

EXPORTS = [("/reports/holdings?format=csv", ADM), ("/reports/holdings?format=xlsx", ADM), ("/reports/holdings?format=pdf", ADM),
           ("/revues/acces?format=csv", ADM), ("/revues/acces?format=xlsx", ADM), (RAPPORT, ADM), (DOCUMENT, RH)]


def refus_sans_fichier(nom, reponse):
    s, b, h = reponse
    try:
        corps = json.loads(b)
    except ValueError:
        corps = {}
    show(f"{nom} : 503 avec Retry-After, aucun octet du fichier",
         s == 503 and set(corps) == {"detail", "code"} and corps["code"] == "export_non_trace" and h.get("Retry-After") == "5"
         and h.get_content_type() == "application/json" and h.get("Content-Disposition") is None, (s, b[:80]))


print("== Journal en erreur : 503, aucun fichier ==")
with engine.begin() as c:
    c.execute(text("CREATE FUNCTION zzex_refus() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN RAISE EXCEPTION 'zzex'; END $$"))
    c.execute(text("CREATE TRIGGER zzex_refus BEFORE INSERT ON audit_log FOR EACH ROW WHEN (NEW.action LIKE 'export\\_%') "
                   "EXECUTE FUNCTION zzex_refus()"))
try:
    repere = dernier_id()
    for chemin, jeton in EXPORTS:
        refus_sans_fichier(chemin.replace(str(REVUE), "N"), call("GET", chemin, token=jeton))
    show("aucune entree pour ces exports", entrees_depuis(repere) == [], entrees_depuis(repere))
finally:
    with engine.begin() as c:
        c.execute(text("DROP TRIGGER zzex_refus ON audit_log"))
        c.execute(text("DROP FUNCTION zzex_refus()"))

print("== Verrou de la chaine tenu, huit exports simultanes : 503 dans la limite, aucun fichier ==")
repere = dernier_id()
simultanes = [*EXPORTS, (RAPPORT, ADM)]


def chronometrer(chemin, jeton):
    debut = time.monotonic()
    return call("GET", chemin, token=jeton), time.monotonic() - debut


with engine.connect() as c, ThreadPoolExecutor(len(simultanes)) as fils:
    c.execute(text("SELECT pg_advisory_xact_lock(:cle)"), {"cle": audit_chaine.VERROU_CHAINE})
    debut = time.monotonic()
    travaux = [fils.submit(chronometrer, *export) for export in simultanes]
    try:
        while time.monotonic() - debut < LIMITE_SEC + 8 and not all(t.done() for t in travaux):
            time.sleep(0.2)
        finis = [t.done() for t in travaux]
    finally:
        c.rollback()
durees = [round(t.result()[1], 1) for t in travaux]
show("les huit reponses arrivent verrou encore tenu, dans la limite", all(finis) and max(durees) <= LIMITE_SEC + 2, durees)
for (chemin, _), travail in zip(simultanes, travaux):
    refus_sans_fichier(f"{chemin.replace(str(REVUE), 'N')}, verrou tenu", travail.result()[0])
show("aucune entree ecrite apres coup", entrees_depuis(repere) == [], entrees_depuis(repere))
une_entree("verrou rendu, l'export repart", "/revues/acces?format=csv", ADM,
           (ADMIN, "export_acces", None, 200, None, f"format=csv lignes={TOUT_ACCES} filtre=non portee=globale"), "csv")
print("== PDF trop long a produire : conseil de format, et seulement dans ce cas ==")
# Vrai serveur dans ce conteneur, limite abaissee et lignes multipliees : pas de gros jeu de donnees en base.
trace_export.LIMITE_SEC = 4
lire_lignes = reports.lignes_detention
reports.lignes_detention = lambda *a, **k: (lire_lignes(*a, **k) * 6000)[:6000]
serveur = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=18094, log_level="warning", log_config=None))
threading.Thread(target=serveur.run, daemon=True).start()
while not serveur.started:
    time.sleep(0.1)
serveur_principal, B = B, "http://127.0.0.1:18094"
repere = dernier_id()
s, b, h = call("GET", "/reports/holdings?format=pdf", token=ADM)
show("PDF trop long : 503, conseil exact, aucun octet du fichier",
     s == 503 and json.loads(b) == {"detail": trace_export.EXPORT_PDF_TROP_LONG, "code": "export_pdf_trop_long"}
     and h.get("Retry-After") is None and h.get("Content-Disposition") is None, (s, b[:160]))
show("PDF trop long : aucune entree", entrees_depuis(repere) == [], entrees_depuis(repere))
for f in ("csv", "xlsx"):
    s, b, _ = call("GET", f"/reports/holdings?format={f}", token=ADM)
    show(f"memes lignes en {f}, le format conseille : fichier rendu", s == 200 and b.startswith(DEBUTS[f]), (s, b[:60]))
reports.lignes_detention = lire_lignes
with engine.connect() as c:
    c.execute(text("SELECT pg_advisory_xact_lock(:cle)"), {"cle": audit_chaine.VERROU_CHAINE})
    refus_sans_fichier("PDF rapide, journal bloque : message du journal", call("GET", "/reports/holdings?format=pdf", token=ADM))
    c.rollback()
B = serveur_principal
serveur.should_exit = True

show("les exports n'ajoutent aucune rupture a la chaine du journal", etat_chaine() == CHAINE_AVANT, (CHAINE_AVANT, etat_chaine()))

print(f"{chr(10)}{'ECHEC' if fails else 'OK'} : {fails} echec(s)")
sys.exit(1 if fails else 0)
