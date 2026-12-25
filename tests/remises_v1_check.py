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

"""Remise et restitution hors signature par l'API /v1 (lot 0d-4) : lectures des remises, PDF scelle, creation d'une remise a
signer et constat de non-restitution, avec des jetons outil puis des jetons assistant (confirmation prouvee, regles du role
de la personne).

Usage :
  docker exec -i -e TEST_ADMIN_USER=admin -e TEST_ADMIN_PASSWORD=... kikan-api python - < tests/remises_v1_check.py

Cas fonctionnels (lectures, filtres, detenteur d'un materiel, document scelle, creation, reprise inchange, constat, cloture du
depart), droits (chaque droit seul n'ouvre que lui-meme ; documents_lecture exige pour le PDF ; jeton outil : ecritures
refusees, 403 ; assistant rh : lectures seulement), perimetre (404 identique a inexistant), etat (409 : salarie sorti ou pas en
depart, materiel deja affecte ou non detenu), interface inchangee (meme fonction que /v1), confirmation (carte, clic, clic d'un
autre compte, second clic, situation changee entre la carte et le clic, remplacement par objet metier, droit retire), purge
RGPD (404), audit sans donnee personnelle ; relecture Gemini-Neon : materiel rendu puis remis a un autre salarie (constat
refuse, remise soldee), materiel d'une autre entite detenu par un salarie du perimetre, reprise apres signature (signee reel),
lecture du PDF tracee (compte delegant, delegation, IP, nosniff), situation de la carte (nom, entite, description du materiel,
besoins) changee avant le clic, verrous du materiel et des besoins (ecriture concurrente tenue par un second fil).
Cree des entites ZZRM*, des comptes sec_rm_*, des jetons ZZRM* (source zzrm), une
categorie de besoin ZZRM, du materiel ZZRM et des salaries ZZRM (nettoyage : tests/cleanup_test_data.sql). Donnees fictives
seulement. Code de sortie 1 si un test echoue. Ce fichier reste en ASCII.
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
from datetime import date, datetime, timedelta

sys.path.insert(0, "/app")

from PIL import Image, ImageDraw  # noqa: E402
from sqlmodel import Session, select  # noqa: E402

from app import purge as purge_mod  # noqa: E402
from app.confirmation_regles import CHAMPS_CONTEXTE, OPERATIONS  # noqa: E402
from app.db import engine  # noqa: E402
from app.docname import jour_local  # noqa: E402
from app.models import (Account, ApiDelegation, Asset, AssetStatus, Assignment, AssignmentAsset, AuditAttente, AuditLog, Besoin,  # noqa: E402
                        Confirmation, EmployeeStatus, ExternalLink, User)
from app.remise_api import INTROUVABLE  # noqa: E402
from app.remise_regles import NON_RESTITUTION_HUMAINE, PAS_EN_DEPART, REMISE_HUMAINE, SALARIE_SORTI  # noqa: E402
from app.remise_service import DOCUMENT_INTROUVABLE, NON_DETENU  # noqa: E402

B = os.environ.get("TEST_BASE_URL", "http://localhost:8000")
ADMIN = os.environ.get("TEST_ADMIN_USER", "admin")
ADMIN_PW = os.environ.get("TEST_ADMIN_PASSWORD", "")
PW = "Sec-Test-Passw0rd-2026"
SRC = "zzrm"
ARRIVEE = (jour_local() - timedelta(days=60)).isoformat()
SORTIE = (jour_local() + timedelta(days=10)).isoformat()
NOMS = ("FICTIF", "ZZRM zzrm")
fails = 0


def show(name, ok, detail=""):
    global fails
    if not ok:
        fails += 1
    print(("PASS " if ok else "FAIL ") + name + (" | " + str(detail)[:170] if detail else ""))


def call(method, path, payload=None, bearer=None, cookie=None, delegation=None, brut=False):
    h = {"Content-Type": "application/json"}
    if bearer:
        h["Authorization"] = "Bearer " + bearer
    if cookie:
        h["Cookie"] = "kikan_session=" + cookie
        h["X-Kikan-Request"] = "1"
    if delegation:
        h["X-Kikan-Delegation"] = delegation
    req = urllib.request.Request(B + path, data=json.dumps(payload).encode() if payload is not None else None, method=method,
                                 headers=h)
    try:
        r = urllib.request.urlopen(req, timeout=60)
        status, body, entetes = r.status, r.read(), r.headers
    except urllib.error.HTTPError as e:
        status, body, entetes = e.code, e.read(), e.headers
    if brut:
        return status, body, entetes
    try:
        return status, json.loads(body) if body else None
    except ValueError:
        return status, body


def login(user, pw):
    s, b = call("POST", "/auth/login", {"username": user, "password": pw})
    return b["access_token"] if s == 200 else None


def adm(method, path, payload=None):
    return call(method, path, payload, bearer=ADM)


def max_audit():
    """Une trace encore en file (un depart, par exemple) passerait la borne : attendre qu'elle soit versee."""
    fin = time.monotonic() + 30
    while time.monotonic() < fin:
        with Session(engine) as s:
            if not s.exec(select(AuditAttente.id).limit(1)).first():
                break
        time.sleep(0.5)
    with Session(engine) as s:
        return max([a.id for a in s.exec(select(AuditLog)).all()] or [0])


def audit_depuis(debut):
    with Session(engine) as s:
        return s.exec(select(AuditLog).where(AuditLog.id > debut).order_by(AuditLog.id)).all()


def sans_nom(texte):
    return not any(n in texte for n in NOMS)


def statut(user_id):
    with Session(engine) as s:
        u = s.get(User, user_id)
        return getattr(u.statut, "value", u.statut) if u else None


def statut_materiel(asset_id):
    with Session(engine) as s:
        a = s.get(Asset, asset_id)
        return getattr(a.statut, "value", a.statut) if a else None


def statut_besoin(besoin_id):
    with Session(engine) as s:
        b = s.get(Besoin, besoin_id)
        return b.statut if b else None


def role_force(username, role, globale):
    """Role et portee changes en base sans fermer les sessions (cas d'une synchronisation d'annuaire qui ne revoquerait rien)."""
    with Session(engine) as s:
        a = s.exec(select(Account).where(Account.username == username)).one()
        a.role, a.portee_globale = role, globale
        s.add(a)
        s.commit()


def carte(conf, compte):
    return call("GET", f"/confirmations/{conf['id']}", cookie=JWT[compte]) if conf else (0, None)


def cliquer(conf, compte):
    return call("POST", f"/confirmations/{conf['id']}/valider", {"empreinte": conf["empreinte"]}, cookie=JWT[compte]) \
        if conf else (0, None)


def statut_lu(conf, bearer, delegation):
    """Statut relu par l'assistant qui a propose la confirmation : (statut HTTP, corps de GET /v1/confirmations/{id})."""
    return call("GET", f"/v1/confirmations/{conf['id']}", bearer=bearer, delegation=delegation) if conf else (0, None)


def relecture_validee(conf, bearer, delegation, resultat):
    """Non-regression : apres un clic reussi, la relecture repondait 500 si le resultat sortait du modele de reponse."""
    s, r = statut_lu(conf, bearer, delegation)
    show(f"relecture /v1 apres validation ({(conf or {}).get('operation')}) : 200, validee, {resultat}", s == 200
         and isinstance(r, dict) and r.get("statut") == "validee" and r.get("resultat") == resultat and r.get("effet") == resultat
         and r.get("reference") is not None, (s, r))


def refuser(conf, compte):
    if conf:
        call("POST", f"/confirmations/{conf['id']}/refuser", {}, cookie=JWT[compte])


def sig_image():
    img = Image.new("RGBA", (1000, 400), (0, 0, 0, 0))
    ImageDraw.Draw(img).line([(100, 300), (250, 110), (380, 300), (520, 130), (700, 290), (860, 150)], fill=(17, 17, 17, 255),
                             width=7)
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()


SIG = sig_image()
ADM = login(ADMIN, ADMIN_PW)
if not ADM:
    sys.exit("Connexion admin impossible")

print("== Preparation : entites, categorie, comptes, jetons, salaries, materiel ==")
ENT = {}
for code in ("ZZRMA", "ZZRMB"):
    s, e = adm("POST", "/entites", {"code": code, "nom": "Filiale fictive " + code[-1]})
    ENT[code] = e["id"] if s == 201 else next(x["id"] for x in adm("GET", "/entites")[1] if x["code"] == code)
adm("POST", "/parametres/categories-besoin", {"nom": "ZZRM Portable"})

COMPTES = {"sec_rm_rh": ("rh", {"entites": [ENT["ZZRMA"]]}), "sec_rm_info": ("informatique", {}),
           "sec_rm_lect": ("lecture", {"portee_globale": True})}
for nom, (role, portee) in COMPTES.items():
    adm("POST", "/auth/accounts", {"username": nom, "password": PW, "role": role, **portee})
JWT = {nom: login(nom, PW) for nom in COMPTES}
show("comptes de test connectes (rh limite a ZZRMA, informatique, lecture)", all(JWT.values()), list(JWT))

TOUS = ["users_lecture", "assets_lecture", "arrivees_ecriture", "besoins_lecture", "besoins_ecriture", "depart_ecriture",
        "remises_lecture", "remises_ecriture", "documents_lecture"]
TOUS_OUTIL = [d for d in TOUS if d != "remises_ecriture"]


def jeton(nom, droits=TOUS_OUTIL, **kw):
    corps = {"nom": nom, "source": SRC, "droits": droits, "portee_globale": True, "jours": 1, **kw}
    s, r = adm("POST", "/integrations/tokens", corps)
    return (r.get("jeton"), r.get("id")) if s == 201 else (None, None)


OUTIL, _ = jeton("ZZRM Outil global")
LIMITE, _ = jeton("ZZRM Outil limite A", portee_globale=False, entites=[ENT["ZZRMA"]])
R_LECT, _ = jeton("ZZRM Remises lecture", droits=["remises_lecture"])
R_ECR, _ = jeton("ZZRM Autre droit", droits=["assets_lecture"])
DOCS, _ = jeton("ZZRM Documents lecture", droits=["documents_lecture"])
s_refus, _ = adm("POST", "/integrations/tokens", {"nom": "ZZRM Outil interdit", "source": SRC, "droits": ["remises_ecriture"],
                                                  "portee_globale": True, "jours": 1})
show("jetons outil crees (global, limite, un droit chacun) et remises_ecriture refuse 422 en outil",
     all([OUTIL, LIMITE, R_LECT, R_ECR, DOCS]) and s_refus == 422, s_refus)


def arrivee(ext, entite):
    corps = {"id_externe": ext, "nom": "FICTIF", "prenom": "ZZRM " + ext, "date_arrivee": ARRIVEE, "entite_code": entite}
    s, r = call("POST", "/v1/arrivees", corps, bearer=OUTIL)
    return r.get("id") if s == 200 else None


SALARIES = (("zzrm-a1", "ZZRMA"), ("zzrm-a2", "ZZRMA"), ("zzrm-a3", "ZZRMA"), ("zzrm-dep", "ZZRMA"), ("zzrm-dep2", "ZZRMA"),
            ("zzrm-sorti", "ZZRMA"), ("zzrm-b1", "ZZRMB"), ("zzrm-purge", "ZZRMA"), ("zzrm-a4", "ZZRMA"),
            ("zzrm-dep3", "ZZRMA"), ("zzrm-dep4", "ZZRMA"), ("zzrm-dep5", "ZZRMA"))
ID = {ext: arrivee(ext, ent) for ext, ent in SALARIES}
show("salaries fictifs actifs (ZZRMA, et zzrm-b1 en ZZRMB)", all(ID.values()) and statut(ID["zzrm-a1"]) == "actif", ID)


def materiel(cle, entite="ZZRMA"):
    """Materiel saisi a l'ecran, lie a l'id_externe zzrm-m<cle> dans l'espace du jeton outil (source zzrm)."""
    corps = {"type": "ZZRM portable", "marque": "ZZRM", "modele": "M" + cle, "numero_serie": "ZZRM-SN-" + cle,
             "identifiant_interne": "ZZRM-ID-" + cle, "entite_id": ENT[entite]}
    s, r = adm("POST", "/assets", corps)
    if s not in (200, 201):
        return None
    with Session(engine) as ses:
        ses.add(ExternalLink(systeme=SRC, objet="asset", externe_id="zzrm-m" + cle, kikan_id=r["id"]))
        ses.commit()
    return r["id"]


M = {cle: materiel(cle) for cle in [str(n) for n in range(1, 24)]}
M["B"] = materiel("B", "ZZRMB")
M["B2"] = materiel("B2", "ZZRMB")
show("materiel fictif en stock (ZZRMA, et un en ZZRMB)", all(M.values()), M)


def remise_ecran(user_id, assets, compte=None):
    corps = {"user_id": user_id, "asset_ids": assets, "sans_charte": True}
    return call("POST", "/assignments", corps, bearer=JWT[compte] if compte else ADM)


def besoin(ext, salarie):
    s, r = call("POST", "/v1/besoins", {"id_externe": ext, "salarie_id_externe": salarie, "categorie": "ZZRM Portable"},
                bearer=OUTIL)
    return r.get("id") if s == 200 else None


s, R1 = remise_ecran(ID["zzrm-a1"], [M["1"]])
R1 = R1["id"] if s == 201 else None
s2, _ = adm("POST", f"/assignments/{R1}/sign", {"consent": True, "signature_image": SIG})
s3, RB = remise_ecran(ID["zzrm-b1"], [M["B"]])
RB = RB["id"] if s3 == 201 else None
adm("POST", f"/assignments/{RB}/sign", {"consent": True, "signature_image": SIG})
show("remise R1 (zzrm-a1) signee a l'ecran, remise RB (zzrm-b1, ZZRMB)", R1 and RB and s2 == 201, (s, s2, s3))


def lister(query="", token=OUTIL, delegation=None):
    return call("GET", "/v1/remises" + query, bearer=token, delegation=delegation)


def lire(remise_id, token=OUTIL, delegation=None):
    return call("GET", f"/v1/remises/{remise_id}", bearer=token, delegation=delegation)


def document(remise_id, type_doc=None, token=OUTIL, delegation=None):
    return call("GET", f"/v1/remises/{remise_id}/document" + (f"?type={type_doc}" if type_doc else ""), bearer=token,
                delegation=delegation, brut=True)


def creer(corps, token=OUTIL, dry=False, delegation=None):
    return call("POST", "/v1/remises" + ("?dry_run=true" if dry else ""), corps, bearer=token, delegation=delegation)


def constater(remise_id, assets, motif="perte", token=OUTIL, dry=False, delegation=None):
    return call("POST", f"/v1/remises/{remise_id}/non-restitution" + ("?dry_run=true" if dry else ""),
                {"materiel_ids": assets, "motif": motif}, bearer=token, delegation=delegation)


print("== Droits : chaque droit seul n'ouvre que lui-meme ==")
s1, _ = lister(token=R_ECR)
s2, _ = lister(token=DOCS)
s3, _ = lire(R1, token=DOCS)
show("lectures des remises sans remises_lecture -> 403", s1 == s2 == s3 == 403, (s1, s2, s3))
s1, _, _ = document(R1, token=R_LECT)
s2, _, _ = document(R1, token=R_ECR)
show("PDF sans documents_lecture -> 403 (remises_lecture ne suffit pas)", s1 == s2 == 403, (s1, s2))
s1, _ = creer({"id_externe": "zzrm-x", "salarie_id_externe": "zzrm-a2", "materiel_ids": [M["2"]]}, token=R_LECT, dry=True)
s2, _ = constater(R1, [M["1"]], token=DOCS, dry=True)
show("ecritures sans remises_ecriture -> 403", s1 == s2 == 403, (s1, s2))
s1, _ = lister(token=R_LECT)
s2, _, h = document(R1, token=DOCS)
show("remises_lecture seul liste les remises, documents_lecture seul lit le PDF", s1 == 200 and s2 == 200, (s1, s2))

print("== Lectures ==")
s, L = lister("?salarie_id_externe=zzrm-a1")
x = (L or [{}])[0] if s == 200 else {}
show("liste filtree par salarie : la remise signee, son materiel detenu", s == 200 and len(L) == 1 and x.get("id") == R1
     and x.get("salarie_id_externe") == "zzrm-a1" and x.get("signee") is True and x.get("date_signature")
     and x.get("documents") == ["remise"] and x.get("type") == "remise" and x.get("statut") == "en_cours"
     and [(m["id"], m["id_externe"], m["etat"]) for m in x.get("materiels", [])] == [(M["1"], "zzrm-m1", "detenu")], (s, L))
show("reponse minimisee : ni nom, ni identifiant interne du salarie, ni motif, ni notes", s == 200
     and set(x) == {"id", "id_externe", "salarie_id_externe", "entite_code", "type", "statut", "signee", "date_remise",
                    "date_signature", "date_restitution", "charte_jointe", "materiels", "besoins_soldes", "documents"}
     and set(x["materiels"][0]) == {"id", "id_externe", "type", "marque", "modele", "numero_serie", "identifiant_interne",
                                    "etat"} and sans_nom(json.dumps(L)), sorted(x))
s, L = lister(f"?materiel_id={M['1']}")
show("filtre materiel_id : la remise qui porte ce materiel (son detenteur)", s == 200 and [r["id"] for r in L] == [R1]
     and L[0]["salarie_id_externe"] == "zzrm-a1", (s, L))
s, L = lister("?salarie_id_externe=zzrm-a1&statut=restitue")
show("filtre statut : aucune remise restituee", s == 200 and L == [], (s, L))
s, r = lire(R1)
show("lecture unitaire : meme vue que la liste", s == 200 and r["id"] == R1 and r["materiels"][0]["etat"] == "detenu", (s, r))
debut = max_audit()
s, corps, h = document(R1)
show("PDF scelle : application/pdf, nom de fichier neutre, pas de cache", s == 200 and corps[:4] == b"%PDF"
     and h.get("Content-Type") == "application/pdf" and h.get("Content-Disposition") == f'inline; filename="remise_{R1}.pdf"'
     and h.get("Cache-Control") == "no-store", (s, h.get("Content-Type"), h.get("Content-Disposition")))
lignes = [a for a in audit_depuis(debut) if a.action == "api_remise_document"]
show("lecture du PDF tracee (cible technique, IP, sans nom ; jeton outil : pas de compte delegant)", len(lignes) == 1
     and lignes[0].target == f"remises/{R1}" and bool(lignes[0].ip) and "pour " not in (lignes[0].detail or "")
     and sans_nom(f"{lignes[0].target} {lignes[0].detail}"), [(a.action, a.target, a.ip, a.detail) for a in lignes])
show("PDF : X-Content-Type-Options nosniff", h.get("X-Content-Type-Options") == "nosniff", h.get("X-Content-Type-Options"))
s, corps, _ = document(R1, "restitution")
show("aucun document de ce type -> 404", s == 404 and json.loads(corps)["detail"] == DOCUMENT_INTROUVABLE, (s, corps[:80]))
s, _, _ = document(R1, "autre")
show("type de document inconnu -> 422", s == 422, s)

print("== Perimetre : 404 identique a inexistant ==")
s1, r1 = lire(RB, token=LIMITE)
s2, r2 = lire(99999999, token=LIMITE)
show("remise hors perimetre ou inconnue -> meme 404", s1 == s2 == 404 and r1 == r2 and r1["detail"] == INTROUVABLE,
     (s1, r1, s2, r2))
s1, c1, _ = document(RB, token=LIMITE)
s2, c2, _ = document(99999999, token=LIMITE)
show("PDF hors perimetre ou inconnu -> meme 404", s1 == s2 == 404 and c1 == c2, (s1, s2))
s1, r1 = lister("?salarie_id_externe=zzrm-b1", token=LIMITE)
s2, r2 = lister("?salarie_id_externe=zzrm-inconnu", token=LIMITE)
show("filtre sur un salarie hors perimetre ou inconnu -> meme 404", s1 == s2 == 404 and r1 == r2, (s1, s2))
s, L = lister(f"?materiel_id={M['B']}", token=LIMITE)
s2, L2 = lister("?limit=500", token=LIMITE)
show("jeton limite : les remises hors perimetre n'apparaissent pas", s == 200 and L == [] and s2 == 200
     and RB not in [r["id"] for r in L2] and R1 in [r["id"] for r in L2], (s, L))

print("== Jeton outil : creation et constat refuses (403, geste de l'informatique) ==")
corps = {"id_externe": "zzrm-r-outil", "salarie_id_externe": "zzrm-a2", "materiel_ids": [M["2"]]}
s1, r1 = creer(corps)
s2, r2 = creer(corps, dry=True)
s3, r3 = constater(R1, [M["1"]])
s4, r4 = constater(R1, [M["1"]], dry=True)
show("jeton outil : remise refusee (403 uniforme), simulation comprise, rien ecrit",
     s1 == s2 == 403 and r1["detail"] == r2["detail"] == "Droit insuffisant pour ce jeton"
     and statut_materiel(M["2"]) == "stock", (s1, r1, s2))
show("jeton outil : constat refuse (403 uniforme), simulation comprise",
     s3 == s4 == 403 and r3["detail"] == r4["detail"] == "Droit insuffisant pour ce jeton"
     and statut_materiel(M["1"]) == "affecte", (s3, r3, s4))

print("== Interface : regles inchangees (meme fonction que /v1) ==")
s, r = remise_ecran(ID["zzrm-a2"], [M["2"]], compte="sec_rm_lect")
show("compte lecture : remise refusee a l'ecran (403)", s == 403 and statut_materiel(M["2"]) == "stock", (s, r))
s, r = remise_ecran(ID["zzrm-a2"], [M["1"]])
show("ecran : materiel deja affecte -> 409", s == 409 and statut_materiel(M["1"]) == "affecte", (s, r))
s, r = adm("POST", "/lifecycle/non-restitue", {"user_id": ID["zzrm-a1"], "asset_ids": [M["1"]], "motif": "perte"})
show("ecran : constat pour un salarie pas en depart -> 409", s == 409 and r["detail"] == PAS_EN_DEPART, (s, r))
SORTI = ID["zzrm-sorti"]
call("POST", f"/lifecycle/depart/{SORTI}", {"date_sortie": SORTIE}, bearer=JWT["sec_rm_rh"])
call("POST", f"/lifecycle/depart/{SORTI}/cloturer", bearer=JWT["sec_rm_rh"])
s, r = remise_ecran(SORTI, [M["2"]])
show("ecran : remise a un salarie sorti -> 409", statut(SORTI) == "sorti" and s == 409 and r["detail"] == SALARIE_SORTI
     and statut_materiel(M["2"]) == "stock", (s, r))
s, r = adm("GET", f"/assignments?user_id={ID['zzrm-a1']}")
show("ecran : liste des remises avec l'heure de signature", s == 200 and len(r) == 1 and r[0]["date_signature"], (s, r))
s, corps, _ = call("GET", f"/assignments/{R1}/document", bearer=ADM, brut=True)
show("ecran : PDF scelle (meme fonction que /v1)", s == 200 and corps[:4] == b"%PDF", s)

print("== Jetons assistant : regles du role de la personne, sous confirmation prouvee ==")
s, r = adm("POST", "/integrations/tokens", {"nom": "ZZRM Assistant", "source": SRC, "droits": TOUS, "portee_globale": True,
                                            "jours": 1, "usage": "assistant", "roles_delegants": ["rh", "informatique"]})
ASSIST, TID = (r["jeton"], r["id"]) if s == 201 else (None, None)
s1, r1 = call("POST", "/delegations", {"token_id": TID}, cookie=JWT["sec_rm_info"])
s2, r2 = call("POST", "/delegations", {"token_id": TID}, cookie=JWT["sec_rm_rh"])
DEL_I = r1["delegation"] if s1 == 201 else None
DEL_R = r2["delegation"] if s2 == 201 else None
show("assistant et delegations (informatique, rh limite a ZZRMA)", bool(ASSIST and DEL_I and DEL_R), (s1, s2))
with Session(engine) as ses:   # fiches liees dans l'espace d'identifiants de cet assistant pour chaque compte
    IDS_COMPTES = {n: ses.exec(select(Account).where(Account.username == n)).one().id for n in ("sec_rm_info", "sec_rm_rh")}
    for compte in IDS_COMPTES.values():
        for ext, _ in SALARIES:
            ses.add(ExternalLink(systeme=f"{SRC}#{compte}", objet="user", externe_id=ext, kikan_id=ID[ext]))
    ses.commit()
s1, ME_I = call("GET", "/v1/me", bearer=ASSIST, delegation=DEL_I)
s2, ME_R = call("GET", "/v1/me", bearer=ASSIST, delegation=DEL_R)
show("droits : l'informatique a les trois, le rh lit les remises et les documents sans les ecrire", s1 == s2 == 200
     and {"remises_lecture", "remises_ecriture", "documents_lecture"} <= set(ME_I["droits"])
     and {"remises_lecture", "documents_lecture"} <= set(ME_R["droits"]) and "remises_ecriture" not in ME_R["droits"],
     (ME_I and ME_I["droits"], ME_R and ME_R["droits"]))
s1, _ = creer({"id_externe": "zzrm-r-rh", "salarie_id_externe": "zzrm-a2", "materiel_ids": [M["2"]]}, token=ASSIST, dry=True,
              delegation=DEL_R)
s2, _ = constater(R1, [M["1"]], token=ASSIST, dry=True, delegation=DEL_R)
show("assistant rh : remise et constat refuses (403), comme a l'ecran", s1 == s2 == 403, (s1, s2))
s1, r1 = lire(R1, token=ASSIST, delegation=DEL_R)
debut = max_audit()
s2, _, h2 = document(R1, token=ASSIST, delegation=DEL_R)
s3, _ = lire(RB, token=ASSIST, delegation=DEL_R)
with Session(engine) as ses:
    ID_DEL_R = ses.exec(select(ApiDelegation.id).where(ApiDelegation.token_id == TID,
                                                       ApiDelegation.account_id == IDS_COMPTES["sec_rm_rh"])).first()
lignes = [a for a in audit_depuis(debut) if a.action == "api_remise_document"]
show("lecture du PDF par un assistant tracee : jeton, compte qui a delegue, delegation, IP, sans nom du salarie",
     len(lignes) == 1 and lignes[0].actor == "api:ZZRM Assistant" and lignes[0].target == f"remises/{R1}"
     and f"pour sec_rm_rh, delegation {ID_DEL_R}" in (lignes[0].detail or "") and bool(lignes[0].ip)
     and sans_nom(f"{lignes[0].target} {lignes[0].detail}"), [(a.actor, a.target, a.ip, a.detail) for a in lignes])
show("PDF lu par l'assistant : X-Content-Type-Options nosniff, pas de cache", s2 == 200
     and h2.get("X-Content-Type-Options") == "nosniff" and h2.get("Cache-Control") == "no-store", dict(h2 or {}))
show("assistant rh : lit la remise et le PDF de son perimetre, 404 hors perimetre", s1 == 200 and s2 == 200 and s3 == 404
     and r1["salarie_id_externe"] == "zzrm-a1", (s1, s2, s3))
s, r = creer({"id_externe": "zzrm-r2", "salarie_id_externe": "zzrm-a2", "materiel_ids": [M["2"]]}, token=ASSIST,
             delegation=DEL_I)
show("ecriture directe -> 403 confirmation_requise", s == 403 and str(r["detail"]).startswith("confirmation_requise")
     and statut_materiel(M["2"]) == "stock", (s, r))

print("== Creation d'une remise par l'assistant de l'informatique ==")
B2 = besoin("zzrm-b-a2", "zzrm-a2")
corps = {"id_externe": "zzrm-r2", "salarie_id_externe": "zzrm-a2", "materiel_ids": [M["2"]], "besoin_ids": [B2]}
s, R = creer(corps, token=ASSIST, dry=True, delegation=DEL_I)
CONF = R.get("confirmation") if s == 200 else None
recap = {c["champ"]: c["valeur"] for c in (CONF or {}).get("recapitulatif", [])}
show("simulation : confirmation remises.creer, recapitulatif sans nom", CONF is not None and R["id"] is None
     and R["resultat"] == "cree" and R["signee"] is False and R["besoins_soldes"] == [B2]
     and CONF["operation"] == "remises.creer"
     and recap == {"id_externe": "zzrm-r2", "salarie_id_externe": "zzrm-a2", "materiel_ids": str(M["2"]),
                   "besoin_ids": str(B2), "charte_jointe": "oui" if R["charte_jointe"] else "non"}
     and sans_nom(json.dumps(R)), (s, R))
show("rien ecrit avant le clic", statut_materiel(M["2"]) == "stock" and statut_besoin(B2) == "demande")
s, C = carte(CONF, "sec_rm_info")
lc = {l["champ"]: l for l in (C or {}).get("recapitulatif") or []}
show("carte : libelle, salarie nomme, materiel et besoin decrits (relus par Kikan), entite", s == 200
     and C["libelle"] == OPERATIONS["remises.creer"] and C["recapitulatif"][0]["champ"] == "salarie"
     and lc["salarie"]["valeur"] == "ZZRM zzrm-a2 FICTIF" and lc["materiel"]["libelle"] == CHAMPS_CONTEXTE["materiel"]
     and "ZZRM-ID-2" in (lc["materiel"]["valeur"] or "") and "ZZRM Portable" in (lc["besoins"]["valeur"] or "")
     and C["entite"] == "Filiale fictive A", (s, C))
s, _ = cliquer(CONF, "sec_rm_rh")
show("clic par un autre compte -> 404, rien ecrit", s == 404 and statut_materiel(M["2"]) == "stock", s)
debut = max_audit()
s, RECU = cliquer(CONF, "sec_rm_info")
REF = int(RECU["reference"]) if s == 200 else None
show("clic du delegant -> validee : materiel affecte, besoin satisfait", s == 200 and RECU["statut"] == "validee"
     and RECU["resultat"] == "cree" and statut_materiel(M["2"]) == "affecte" and statut_besoin(B2) == "satisfait", (s, RECU))
s, r = cliquer(CONF, "sec_rm_info")
show("second clic -> 409, rien de plus", s == 409, s)
lignes = [a for a in audit_depuis(debut) if a.action.startswith("api_")]
show("audit a deux identites (jeton et compte qui a clique), sans nom", [(a.action, a.target, a.confirme_par) for a in lignes]
     == [("api_remise", f"remises/{REF}", "sec_rm_info")] and sans_nom(" ".join(a.detail or "" for a in lignes)),
     [(a.action, a.target, a.confirme_par, a.detail) for a in lignes])
relecture_validee(CONF, ASSIST, DEL_I, "cree")
s, r = lire(REF, token=ASSIST, delegation=DEL_I)
show("remise creee : a signer, id_externe de l'assistant, besoin solde", s == 200 and r["signee"] is False
     and r["id_externe"] == "zzrm-r2" and r["besoins_soldes"] == [B2] and r["documents"] == []
     and [m["etat"] for m in r["materiels"]] == ["detenu"], (s, r))
s, r = creer(corps, token=ASSIST, dry=True, delegation=DEL_I)
show("renvoi du meme id_externe -> inchange, pas de confirmation, signee false (pas encore signee)", s == 200
     and r["resultat"] == "inchange" and r["id"] == REF and r["signee"] is False and "confirmation" not in r, (s, r))
s0, _ = adm("POST", f"/assignments/{REF}/sign", {"consent": True, "signature_image": SIG})
s, r = creer(corps, token=ASSIST, dry=True, delegation=DEL_I)
show("renvoi apres la signature reelle du salarie -> inchange, signee true (etat reel, plus false code en dur)", s0 == 201
     and s == 200 and r["resultat"] == "inchange" and r["id"] == REF and r["signee"] is True and "confirmation" not in r,
     (s0, s, r))

print("== Situation changee entre la carte et le clic ==")
s1, R = creer({"id_externe": "zzrm-r3", "salarie_id_externe": "zzrm-a3", "materiel_ids": [M["3"]]}, token=ASSIST, dry=True,
              delegation=DEL_I)
CONF = R.get("confirmation") if s1 == 200 else None
s0, _ = remise_ecran(ID["zzrm-a1"], [M["3"]])   # le meme materiel est remis a un autre salarie pendant que la carte est ouverte
s2, _ = cliquer(CONF, "sec_rm_info")
s3, C = carte(CONF, "sec_rm_info")
show("materiel remis ailleurs avant le clic -> 409 situation_modifiee, rien ecrit", CONF is not None and s0 == 201 and s2 == 409
     and C["motif"] == "situation_modifiee" and lister("?salarie_id_externe=zzrm-a3")[1] == [], (s1, s0, s2))
B3 = besoin("zzrm-b-a3", "zzrm-a3")
s1, R = creer({"id_externe": "zzrm-r4", "salarie_id_externe": "zzrm-a3", "materiel_ids": [M["4"]], "besoin_ids": [B3]},
              token=ASSIST, dry=True, delegation=DEL_I)
CONF = R.get("confirmation") if s1 == 200 else None
s0, _ = adm("POST", f"/besoins/{B3}/statut", {"statut": "en_preparation"})   # toujours ouvert : l'ecriture passerait
s2, _ = cliquer(CONF, "sec_rm_info")
s3, C = carte(CONF, "sec_rm_info")
show("besoin pris en charge avant le clic (TOCTOU) -> 409 situation_modifiee, rien ecrit", CONF is not None and s0 == 200
     and s2 == 409 and C["motif"] == "situation_modifiee" and statut_materiel(M["4"]) == "stock"
     and statut_besoin(B3) == "en_preparation", (s1, s0, s2))
s, r = creer({"id_externe": "zzrm-r-s", "salarie_id_externe": "zzrm-sorti", "materiel_ids": [M["4"]]}, token=ASSIST, dry=True,
             delegation=DEL_I)
show("remise a un salarie sorti -> 409, pas de confirmation", s == 409 and r["detail"] == SALARIE_SORTI and "confirmation" not in r,
     (s, r))
s, r = creer({"id_externe": "zzrm-r-x", "salarie_id_externe": "zzrm-a3", "materiel_ids": [M["1"]]}, token=ASSIST, dry=True,
             delegation=DEL_I)
show("materiel deja affecte -> 409", s == 409 and "confirmation" not in r, (s, r))
s, r = creer({"id_externe": "zzrm-r-x", "salarie_id_externe": "zzrm-a3", "materiel_ids": [M["4"]], "besoin_ids": [B2]},
             token=ASSIST, dry=True, delegation=DEL_I)
show("besoin d'un autre salarie -> 422 (contrat /v1 ; 400 a l'ecran)", s == 422, (s, r))
s, r = creer({"id_externe": "zzrm-r-x", "salarie_id_externe": "zzrm-a3", "materiel_ids": []}, token=ASSIST, dry=True,
             delegation=DEL_I)
show("aucun materiel -> 422", s == 422, (s, r))

print("== Assistant a jeton limite a ZZRMA : perimetre ==")
s, r = adm("POST", "/integrations/tokens", {"nom": "ZZRM Assistant limite A", "source": SRC, "droits": TOUS,
                                            "portee_globale": False, "entites": [ENT["ZZRMA"]], "jours": 1,
                                            "usage": "assistant", "roles_delegants": ["informatique"]})
ASSIST_L, TID_L = (r["jeton"], r["id"]) if s == 201 else (None, None)
s, r = call("POST", "/delegations", {"token_id": TID_L}, cookie=JWT["sec_rm_info"])
DEL_L = r["delegation"] if s == 201 else None
# Meme source : l'espace d'identifiants de la personne (zzrm#compte) est celui du premier assistant, deja lie.
s1, r1 = creer({"id_externe": "zzrm-r-l", "salarie_id_externe": "zzrm-b1", "materiel_ids": [M["5"]]}, token=ASSIST_L, dry=True,
               delegation=DEL_L)
s2, r2 = creer({"id_externe": "zzrm-r-l", "salarie_id_externe": "zzrm-inconnu", "materiel_ids": [M["5"]]}, token=ASSIST_L,
               dry=True, delegation=DEL_L)
show("salarie hors perimetre ou inconnu -> meme 404", s1 == s2 == 404 and r1 == r2, (s1, r1, s2, r2))
s1, r1 = creer({"id_externe": "zzrm-r-l", "salarie_id_externe": "zzrm-a3", "materiel_ids": [M["B"]]}, token=ASSIST_L,
               dry=True, delegation=DEL_L)
s2, r2 = creer({"id_externe": "zzrm-r-l", "salarie_id_externe": "zzrm-a3", "materiel_ids": [99999999]}, token=ASSIST_L,
               dry=True, delegation=DEL_L)
show("materiel hors perimetre ou inconnu -> 404", s1 == s2 == 404 and "introuvable" in r1["detail"], (s1, r1, s2, r2))
s1, r1 = constater(RB, [M["B"]], token=ASSIST_L, dry=True, delegation=DEL_L)
s2, r2 = constater(99999999, [M["B"]], token=ASSIST_L, dry=True, delegation=DEL_L)
show("constat sur une remise hors perimetre ou inconnue -> meme 404", s1 == s2 == 404 and r1 == r2, (s1, r1, s2, r2))

print("== Remplacement par objet metier ==")
DEP = ID["zzrm-dep"]
s, RD = remise_ecran(DEP, [M["7"], M["8"]])
RD = RD["id"] if s == 201 else None
call("POST", "/v1/users/zzrm-dep/depart", {"date_sortie": SORTIE}, bearer=OUTIL)
s1, R = constater(RD, [M["7"]], token=ASSIST, dry=True, delegation=DEL_I)
CONF_N = R.get("confirmation") if s1 == 200 else None
s2, R = creer({"id_externe": f"remises/{RD}", "salarie_id_externe": "zzrm-a3", "materiel_ids": [M["5"]]}, token=ASSIST,
              dry=True, delegation=DEL_I)
CONF_1 = R.get("confirmation") if s2 == 200 else None
s3, R = creer({"id_externe": f"remises/{RD}", "salarie_id_externe": "zzrm-a3", "materiel_ids": [M["6"]]}, token=ASSIST,
              dry=True, delegation=DEL_I)
CONF_2 = R.get("confirmation") if s3 == 200 else None
_, C1 = carte(CONF_1, "sec_rm_info")
_, CN = carte(CONF_N, "sec_rm_info")
show("une nouvelle simulation remplace la precedente de la meme remise ; le constat en attente sur la remise reste",
     CONF_N and CONF_1 and CONF_2 and C1["statut"] == "annulee" and C1["motif"] == "remplacee" and CN["statut"] == "en_attente",
     (s1, s2, s3, C1 and (C1["statut"], C1["motif"]), CN and CN["statut"]))
refuser(CONF_2, "sec_rm_info")
refuser(CONF_N, "sec_rm_info")

print("== Constat de non-restitution par l'assistant de l'informatique ==")
s, r = constater(R1, [M["1"]], token=ASSIST, dry=True, delegation=DEL_I)
show("salarie pas en depart -> 409, pas de confirmation", s == 409 and r["detail"] == PAS_EN_DEPART and "confirmation" not in r,
     (s, r))
s, r = constater(RD, [M["1"]], token=ASSIST, dry=True, delegation=DEL_I)
show("materiel d'une autre remise -> 409", s == 409 and r["detail"] == NON_DETENU, (s, r))
s1, _ = constater(RD, [M["7"]], motif="oubli", token=ASSIST, dry=True, delegation=DEL_I)
s2, _ = constater(RD, [], token=ASSIST, dry=True, delegation=DEL_I)
show("motif inconnu ou aucun materiel -> 422", s1 == s2 == 422, (s1, s2))
s, R = constater(RD, [M["7"]], token=ASSIST, dry=True, delegation=DEL_I)
CONF = R.get("confirmation") if s == 200 else None
recap = {c["champ"]: c["valeur"] for c in (CONF or {}).get("recapitulatif", [])}
show("simulation : confirmation, cloture du depart annoncee non (un autre materiel reste)", CONF is not None
     and CONF["operation"] == "non_restitutions.constater" and R["cloture_du_depart"] is False
     and R["statut_salarie"] == "en_depart" and recap.get("motif") == "perte" and recap.get("cloture_du_depart") == "non"
     and statut_materiel(M["7"]) == "affecte", (s, R))
s, C = carte(CONF, "sec_rm_info")
lc = {l["champ"]: l["valeur"] for l in (C or {}).get("recapitulatif") or []}
show("carte du constat : salarie nomme, materiel decrit", s == 200 and C["libelle"] == OPERATIONS["non_restitutions.constater"]
     and lc.get("salarie") == "ZZRM zzrm-dep FICTIF" and "ZZRM-ID-7" in (lc.get("materiel") or ""), (s, C))
s0, _ = adm("POST", "/lifecycle/restituer", {"user_id": DEP, "asset_ids": [M["8"]], "consent": True, "signature_image": SIG})
s2, _ = cliquer(CONF, "sec_rm_info")
s3, C = carte(CONF, "sec_rm_info")
show("restitution signee d'un autre materiel avant le clic (TOCTOU) -> 409 situation_modifiee, rien ecrit", s0 == 201
     and s2 == 409 and C["motif"] == "situation_modifiee" and statut_materiel(M["7"]) == "affecte" and statut(DEP) == "en_depart",
     (s0, s2))
s, R = constater(RD, [M["7"]], token=ASSIST, dry=True, delegation=DEL_I)
CONF = R.get("confirmation") if s == 200 else None
show("nouvelle simulation : le dernier materiel, cloture du depart annoncee", CONF is not None and R["cloture_du_depart"] is True
     and R["statut_salarie"] == "sorti" and statut(DEP) == "en_depart", (s, R))
debut = max_audit()
s, RECU = cliquer(CONF, "sec_rm_info")
show("clic : materiel non restitue, depart cloture (sorti)", s == 200 and RECU["reference"] == str(RD)
     and statut_materiel(M["7"]) == "non_restitue" and statut(DEP) == "sorti", (s, RECU))
lignes = [a for a in audit_depuis(debut) if a.action.startswith("api_")]
show("audit du clic : api_non_restitution, confirme par la personne, sans nom",
     [(a.action, a.target, a.confirme_par) for a in lignes] == [("api_non_restitution", f"remises/{RD}", "sec_rm_info")]
     and sans_nom(" ".join(a.detail or "" for a in lignes)), [(a.action, a.target, a.detail) for a in lignes])
relecture_validee(CONF, ASSIST, DEL_I, "modifie")
s, r = lire(RD)
show("remise apres le constat : restituee, etats par materiel, sans motif", s == 200 and r["statut"] == "restitue"
     and {m["id"]: m["etat"] for m in r["materiels"]} == {M["7"]: "non_restitue", M["8"]: "rendu"}
     and "perte" not in json.dumps(r) and "restitution" in r["documents"], (s, r))

print("== Droit retire avant le clic ==")
DEP2 = ID["zzrm-dep2"]
s, RD2 = remise_ecran(DEP2, [M["9"]])
RD2 = RD2["id"] if s == 201 else None
call("POST", "/v1/users/zzrm-dep2/depart", {"date_sortie": SORTIE}, bearer=OUTIL)
s, R = constater(RD2, [M["9"]], motif="vol", token=ASSIST, dry=True, delegation=DEL_I)
CONF = R.get("confirmation") if s == 200 else None
role_force("sec_rm_info", "rh", True)
try:
    s2, r2 = cliquer(CONF, "sec_rm_info")
    s3, C = carte(CONF, "sec_rm_info")
finally:
    role_force("sec_rm_info", "informatique", False)
show("role passe a rh avant le clic : 403 droit_retire, rien ecrit", CONF is not None and s2 == 403
     and C["motif"] == "droit_retire" and statut_materiel(M["9"]) == "affecte" and statut(DEP2) == "en_depart", (s, s2, r2))


def changer(table, obj_id, /, **valeurs):
    """Valeurs changees en base (comme un collegue a l'ecran) ; rend les anciennes pour les remettre ensuite."""
    with Session(engine) as ses:
        obj = ses.get(table, obj_id)
        anciennes = {k: getattr(obj, k) for k in valeurs}
        for k, v in valeurs.items():
            setattr(obj, k, v)
        ses.add(obj)
        ses.commit()
    return anciennes


def ligne_remise(remise_id, asset_id):
    with Session(engine) as ses:
        return ses.get(AssignmentAsset, (remise_id, asset_id))


def statut_remise(remise_id):
    with Session(engine) as ses:
        r = ses.get(Assignment, remise_id)
        return r.statut if r else None


def tenir_verrou(ecrire, pret, delai=1.5):
    """Ecriture concurrente : une transaction verrouille une ligne, l'ecrit, garde le verrou un moment puis valide."""
    def fil():
        with Session(engine) as ses:
            ecrire(ses)
            ses.flush()
            pret.set()
            time.sleep(delai)
            ses.commit()
    t = threading.Thread(target=fil)
    t.start()
    return t


def remise_id_de(rep):
    s, r = rep
    return r["id"] if s == 201 else None


print("== Situation de la carte changee avant le clic (empreinte : nom, entite, materiel, besoins) ==")
A4 = ID["zzrm-a4"]


def simuler_remise(ext, assets, besoins=()):
    s, R = creer({"id_externe": ext, "salarie_id_externe": "zzrm-a4", "materiel_ids": assets, "besoin_ids": list(besoins)},
                 token=ASSIST, dry=True, delegation=DEL_I)
    return R.get("confirmation") if s == 200 else None


def clic_refuse(conf, *assets):
    s, _ = cliquer(conf, "sec_rm_info")
    _, C = carte(conf, "sec_rm_info")
    return conf is not None and s == 409 and C["motif"] == "situation_modifiee" \
        and all(statut_materiel(a) == "stock" for a in assets)


CONF = simuler_remise("zzrm-r-nom", [M["12"]])
avant = changer(User, A4, prenom="ZZRM zzrm-a4 bis")
show("prenom du salarie corrige avant le clic -> 409 situation_modifiee, rien ecrit", clic_refuse(CONF, M["12"]))
changer(User, A4, **avant)
CONF = simuler_remise("zzrm-r-ent", [M["12"]])
avant = changer(User, A4, entite_id=ENT["ZZRMB"])
show("salarie change d'entite avant le clic -> 409 situation_modifiee, rien ecrit", clic_refuse(CONF, M["12"]))
changer(User, A4, **avant)
for champ, valeur in (("type", "ZZRM ecran"), ("marque", "ZZRMX"), ("modele", "MX"), ("identifiant_interne", "ZZRM-ID-X"),
                      ("numero_serie", "ZZRM-SN-X")):
    CONF = simuler_remise("zzrm-r-mat-" + champ, [M["12"]])
    avant = changer(Asset, M["12"], **{champ: valeur})
    show(f"materiel modifie avant le clic ({champ}) -> 409 situation_modifiee, rien ecrit", clic_refuse(CONF, M["12"]))
    changer(Asset, M["12"], **avant)
BA4 = besoin("zzrm-b-a4", "zzrm-a4")
for champ, valeur in (("type", "ZZRM Autre"), ("gamme", "ZZRM gamme"), ("quantite", 3),
                      ("date_souhaitee", jour_local() + timedelta(days=40)), ("commentaire", "ZZRM commentaire change")):
    CONF = simuler_remise("zzrm-r-bes-" + champ, [M["12"]], [BA4])
    avant = changer(Besoin, BA4, **{champ: valeur})
    show(f"besoin modifie avant le clic ({champ}) -> 409 situation_modifiee, rien ecrit, besoin ouvert",
         clic_refuse(CONF, M["12"]) and statut_besoin(BA4) == "demande")
    changer(Besoin, BA4, **avant)
CONF = simuler_remise("zzrm-r-ok", [M["12"]], [BA4])
s, RECU = cliquer(CONF, "sec_rm_info")
show("rien de change : le clic passe (materiel affecte, besoin satisfait)", s == 200 and statut_materiel(M["12"]) == "affecte"
     and statut_besoin(BA4) == "satisfait", (s, RECU))
with Session(engine) as ses:
    contenus = [c.contenu for c in ses.exec(select(Confirmation).where(Confirmation.statut == "en_attente")).all()]
show("aucune confirmation en attente ne garde en clair le nom ou la description lus pour l'empreinte",
     not any("ZZRM-SN-" in json.dumps(c or {}) or "FICTIF" in json.dumps(c or {}) for c in contenus))

print("== Verrou des besoins : prise en charge concurrente pendant le clic ==")
BT = besoin("zzrm-b-a4-t", "zzrm-a4")
CONF = simuler_remise("zzrm-r-toctou", [M["13"]], [BT])
pret = threading.Event()


def prendre_en_charge(ses):
    b = ses.exec(select(Besoin).where(Besoin.id == BT).with_for_update()).one()
    b.statut = "en_preparation"
    ses.add(b)


t = tenir_verrou(prendre_en_charge, pret)
pret.wait(10)
debut_clic = time.monotonic()
s, _ = cliquer(CONF, "sec_rm_info")
attente = time.monotonic() - debut_clic
t.join()
_, C = carte(CONF, "sec_rm_info")
show("besoin pris en charge pendant le clic (verrou tenu) : le clic attend, voit le changement -> 409 situation_modifiee",
     CONF is not None and s == 409 and C["motif"] == "situation_modifiee" and attente >= 1.0
     and statut_materiel(M["13"]) == "stock" and statut_besoin(BT) == "en_preparation", (s, round(attente, 2), C and C["motif"]))

print("== Verrou du materiel : restitution concurrente pendant un constat ==")
DEP3 = ID["zzrm-dep3"]
RD3 = remise_id_de(remise_ecran(DEP3, [M["14"], M["15"]]))
call("POST", "/v1/users/zzrm-dep3/depart", {"date_sortie": SORTIE}, bearer=OUTIL)
pret = threading.Event()


def rendre(ses):
    a = ses.exec(select(Asset).where(Asset.id == M["14"]).with_for_update()).one()
    lien = ses.get(AssignmentAsset, (RD3, M["14"]))
    a.statut, lien.date_retour = AssetStatus.rendu, datetime.utcnow()
    ses.add(a)
    ses.add(lien)


t = tenir_verrou(rendre, pret)
pret.wait(10)
s, r = adm("POST", "/lifecycle/non-restitue", {"user_id": DEP3, "asset_ids": [M["14"]], "motif": "perte"})
t.join()
show("materiel rendu pendant le constat (verrou tenu) : relu sous verrou -> 409, reste rendu, pas de constat",
     RD3 and s == 409 and r["detail"] == NON_DETENU and statut_materiel(M["14"]) == "rendu"
     and ligne_remise(RD3, M["14"]).non_restitue_le is None, (s, r, statut_materiel(M["14"])))

print("== Materiel rendu puis remis a un autre salarie : le constat ne le touche pas ==")
DEP4 = ID["zzrm-dep4"]
RD4 = remise_id_de(remise_ecran(DEP4, [M["16"], M["17"]]))
s0, _ = adm("POST", "/lifecycle/restituer", {"user_id": DEP4, "asset_ids": [M["16"]], "consent": True, "signature_image": SIG})
RA2 = remise_id_de(remise_ecran(ID["zzrm-a2"], [M["16"]]))
call("POST", "/v1/users/zzrm-dep4/depart", {"date_sortie": SORTIE}, bearer=OUTIL)
show("M16 remis a zzrm-dep4, rendu, puis remis a zzrm-a2", RD4 and RA2 and s0 == 201 and statut_materiel(M["16"]) == "affecte",
     (RD4, s0, RA2))
s1, r1 = constater(RD4, [M["16"]], token=ASSIST, dry=True, delegation=DEL_I)
s2, r2 = adm("POST", "/lifecycle/non-restitue", {"user_id": DEP4, "asset_ids": [M["16"]], "motif": "perte"})
show("constat de M16 au titre de l'ancienne remise (/v1 et ecran) -> 409, la remise de zzrm-a2 reste intacte",
     s1 == s2 == 409 and r1["detail"] == r2["detail"] == NON_DETENU and "confirmation" not in r1
     and statut_materiel(M["16"]) == "affecte" and ligne_remise(RA2, M["16"]).non_restitue_le is None
     and statut_remise(RA2) == "en_cours", (s1, r1, s2, r2))
s, R = constater(RD4, [M["17"]], token=ASSIST, dry=True, delegation=DEL_I)
CONF = R.get("confirmation") if s == 200 else None
s, RECU = cliquer(CONF, "sec_rm_info")
show("constat du dernier materiel encore detenu : l'ancienne remise se solde (M16 rendu ne la retient plus)", s == 200
     and statut_materiel(M["17"]) == "non_restitue" and statut_remise(RD4) == "restitue"
     and statut_materiel(M["16"]) == "affecte" and statut_remise(RA2) == "en_cours", (s, statut_remise(RD4)))

print("== Assistant limite a ZZRMA : materiel de ZZRMB detenu par un salarie de ZZRMA (choix 8) ==")
DEP5 = ID["zzrm-dep5"]
RD5 = remise_id_de(remise_ecran(DEP5, [M["B2"]]))
call("POST", "/v1/users/zzrm-dep5/depart", {"date_sortie": SORTIE}, bearer=OUTIL)
s, R = constater(RD5, [M["B2"]], token=ASSIST_L, dry=True, delegation=DEL_L)
CONF = R.get("confirmation") if s == 200 else None
s1, C = carte(CONF, "sec_rm_info")
lc = {l["champ"]: l["valeur"] for l in (C or {}).get("recapitulatif") or []}
s2, RECU = cliquer(CONF, "sec_rm_info")
show("constat permis : remise du perimetre, materiel ZZRMB reellement detenu ; carte qui le decrit ; clic -> non restitue",
     RD5 and CONF is not None and s1 == 200 and "ZZRM-ID-B2" in (lc.get("materiel") or "") and s2 == 200
     and statut_materiel(M["B2"]) == "non_restitue" and statut_remise(RD5) == "restitue", (s, s1, s2, R))
s, R = constater(RD5, [M["B2"]], token=ASSIST_L, dry=True, delegation=DEL_L)
show("dernier materiel constate : depart cloture (sorti), un second constat -> 409", statut(DEP5) == "sorti" and s == 409
     and R["detail"] == PAS_EN_DEPART, (s, R))

print("== Constat : description du materiel changee avant le clic ==")
DEP6 = ID["zzrm-dep2"]
RD6 = remise_id_de(remise_ecran(DEP6, [M["18"]]))
s, R = constater(RD6, [M["18"]], motif="perte", token=ASSIST, dry=True, delegation=DEL_I)
CONF = R.get("confirmation") if s == 200 else None
avant = changer(Asset, M["18"], modele="MZ")
s2, _ = cliquer(CONF, "sec_rm_info")
_, C = carte(CONF, "sec_rm_info")
changer(Asset, M["18"], **avant)
show("materiel modifie avant le clic du constat -> 409 situation_modifiee, rien ecrit", CONF is not None and s2 == 409
     and C["motif"] == "situation_modifiee" and statut_materiel(M["18"]) == "affecte", (s, s2))

print("== Purge RGPD : les remises d'un salarie purge repondent 404 ==")
P_ID = ID["zzrm-purge"]
s, RP = remise_ecran(P_ID, [M["10"]])
RP = RP["id"] if s == 201 else None
with Session(engine) as ses:
    ses.add(ExternalLink(systeme=SRC, objet="remise", externe_id="zzrm-r-purge", kikan_id=RP))
    u = ses.get(User, P_ID)
    u.statut, u.date_sortie = EmployeeStatus.sorti, date(2000, 1, 1)
    ses.add(u)
    ses.commit()
    purge_mod.purger(ses, "test", ids=[P_ID], today=date(2100, 1, 1))
with Session(engine) as ses:
    lien = ses.exec(select(ExternalLink).where(ExternalLink.objet == "remise", ExternalLink.kikan_id == RP)).first()
s1, _ = lire(RP)
s2, _, _ = document(RP)
s3, _ = constater(RP, [M["10"]], token=ASSIST, dry=True, delegation=DEL_I)
s4, L = lister(f"?materiel_id={M['10']}")
show("salarie purge : remise, document et constat -> 404, absent des listes, identifiant externe efface",
     s1 == s2 == s3 == 404 and s4 == 200 and L == [] and lien is None, (s1, s2, s3, s4, L))

print("== Bilan ==")
print("ECHECS : %d" % fails)
sys.exit(1 if fails else 0)
