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
"""Import de fichier des machines virtuelles (lot A2, criteres A-01 a A-16) : apercu sans ecriture, validation liee a
l'apercu, disparues jamais supprimees par un import, sources cloisonnees, doublons, refus, droits de l'ecran et de /v1,
conservation et purge. Les classeurs sont fictifs, fabriques ici.

Usage :
  docker exec -i -e TEST_ADMIN_USER=admin -e TEST_ADMIN_PASSWORD=... kiktest-api python - < tests/vm_import_check.py

Cree des donnees ZZVMI (nettoyees en debut et fin de passage). Code de sortie 1 si un test echoue. ASCII.
"""
import base64
import datetime
import io
import json
import os
import secrets
import sys
import threading
import time
import urllib.error
import urllib.request

import openpyxl
from sqlalchemy.exc import OperationalError
from sqlmodel import Session, select

from app import appsettings, vm_service
from app.db import engine
from app.models import Asset, IntegrationRun, MachineVirtuelle, Setting, VmSource, utcnow

B = os.environ.get("TEST_BASE_URL", "http://localhost:8000")
ADMIN = os.environ.get("TEST_ADMIN_USER", "admin")
ADMIN_PW = os.environ.get("TEST_ADMIN_PASSWORD", "")
TEST_PW = "Zz-" + secrets.token_urlsafe(18) + "-9a"
INTERDIT = "ZZVMI-INTERDIT-192.0.2.7"
ENTETES = (["VM", "Powerstate", "Template", "CPUs", "Memory", "Host", "Cluster", "Primary IP Address", "Annotation"]
           + [f"Colonne {i}" for i in range(60)]
           + ["OS according to the VMware Tools", "VM UUID", "SMBIOS UUID", "VI SDK Server", "VI SDK UUID"])
fails = 0


def show(name, ok, detail=""):
    global fails
    if not ok:
        fails += 1
    print(("PASS " if ok else "FAIL ") + name + (" | " + str(detail)[:300] if detail else ""))


def requete(method, path, data, headers, token):
    if token:
        headers["Authorization"] = "Bearer " + token
    req = urllib.request.Request(B + path, data=data, method=method, headers=headers)
    try:
        r = urllib.request.urlopen(req, timeout=60)
        status, raw = r.status, r.read()
    except urllib.error.HTTPError as e:
        status, raw = e.code, e.read()
    try:
        return status, json.loads(raw) if raw else None
    except ValueError:
        return status, None


def call(method, path, body=None, token=None):
    data = json.dumps(body).encode() if body is not None else None
    return requete(method, path, data, {"Content-Type": "application/json"}, token)


def envoyer(path, brut, token, **champs):
    """Formulaire multipart de l'ecran."""
    bord = "zz" + secrets.token_hex(12)
    corps = b""
    for nom, valeur in champs.items():
        corps += f'--{bord}\r\nContent-Disposition: form-data; name="{nom}"\r\n\r\n{valeur}\r\n'.encode()
    corps += (f'--{bord}\r\nContent-Disposition: form-data; name="file"; filename="export.xlsx"\r\n'
              "Content-Type: application/octet-stream\r\n\r\n").encode() + brut + f"\r\n--{bord}--\r\n".encode()
    return requete("POST", path, corps, {"Content-Type": f"multipart/form-data; boundary={bord}"}, token)


def vm(num, nom=None, uuid=None, **autres):
    valeurs = {"VM": nom or f"ZZVMI-SRV-{num:02d}", "Powerstate": "poweredOn", "CPUs": 2, "Memory": 4096,
               "Host": "demo-hote", "Cluster": "DEMO-grappe", "Primary IP Address": INTERDIT, "Annotation": INTERDIT,
               "OS according to the VMware Tools": "Debian 13", "VM UUID": uuid or f"zzvmi-{num}",
               "SMBIOS UUID": f"zzvmi-smbios-{num}", "VI SDK Server": "ZZVMI-DEMO-vcenter", "VI SDK UUID": "zzvmi-vc-a"}
    valeurs.update(autres)
    return valeurs


def classeur(lignes, entetes=ENTETES):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "vInfo"
    ws.append(entetes)
    for valeurs in lignes:
        ws.append([valeurs.get(c, "") for c in entetes])
    sortie = io.BytesIO()
    wb.save(sortie)
    return sortie.getvalue()


def nettoyer():
    with Session(engine) as s:
        for source in s.exec(select(VmSource).where(VmSource.nom.startswith("ZZVMI"))).all():
            for machine in s.exec(select(MachineVirtuelle).where(MachineVirtuelle.source_id == source.id)).all():
                s.delete(machine)
            s.flush()
            s.delete(source)
        for materiel in s.exec(select(Asset).where(Asset.identifiant_interne.startswith("ZZVMI"))).all():
            s.delete(materiel)
        reglage = s.get(Setting, vm_service.RETENTION_KEY)
        if reglage:
            s.delete(reglage)
        s.commit()


def machines(source_id):
    with Session(engine) as s:
        lignes = s.exec(select(MachineVirtuelle).where(MachineVirtuelle.source_id == source_id)).all()
        return {m.id_externe: m.model_dump() for m in lignes}


def nb_sources():
    with Session(engine) as s:
        return len(s.exec(select(VmSource).where(VmSource.nom.startswith("ZZVMI"))).all())


def login(user, pw):
    s, b = call("POST", "/auth/login", {"username": user, "password": pw})
    return b["access_token"] if s == 200 else None


ADM = login(ADMIN, ADMIN_PW)
if not ADM:
    sys.exit("Connexion admin impossible : definir TEST_ADMIN_USER / TEST_ADMIN_PASSWORD")


def apercu(brut, **champs):
    return envoyer("/vm/import/apercu", brut, ADM, **champs)


def valider(brut, vu, **champs):
    if vu["source"]["id"]:
        champs.setdefault("source_id", vu["source"]["id"])
    else:
        champs.setdefault("source_nom", vu["source"]["nom"])
    if vu["source"]["reconnue"]:
        champs.pop("source_id", None)
    return envoyer("/vm/import", brut, ADM, attendu=vu["empreinte"], **champs)


def importer(brut, **champs):
    s, vu = apercu(brut, **champs)
    if s != 200:
        return s, vu
    return valider(brut, vu, **champs)


def compte(nom, role):
    s, b = call("POST", "/auth/accounts", {"username": nom, "password": TEST_PW, "role": role}, ADM)
    if s == 409:
        acc_id = next(a for a in call("GET", "/auth/accounts", token=ADM)[1] if a["username"] == nom)["id"]
        call("PUT", f"/auth/accounts/{acc_id}", {"actif": True, "role": role, "password": TEST_PW}, ADM)
    else:
        acc_id = b["id"]
    call("PUT", f"/auth/accounts/{acc_id}", {"portee_globale": True}, ADM)
    return login(nom, TEST_PW)


def jeton(nom, droits, globale=True, entites=None):
    corps = {"nom": nom, "droits": droits, "portee_globale": globale, "jours": 2}
    if entites:
        corps["entites"] = entites
    s, b = call("POST", "/integrations/tokens", corps, ADM)
    if s not in (200, 201):
        show(f"creation du jeton {nom}", False, f"HTTP {s} {b}")
        return None
    return b["jeton"]


nettoyer()
TROIS = classeur([vm(1), vm(2), vm(3)])

# --- A-01 a A-03 : apercu sans ecriture, validation, historique ---
s, vu = apercu(TROIS)
show("A-01 apercu de 3 VM : 3 nouvelles, rien d'ecrit", s == 200 and vu["compte"]["nouvelles"] == 3
     and vu["simulation"] is True and nb_sources() == 0, f"HTTP {s} {vu}")
show("source proposee d'apres le serveur du fichier", vu["source"] == {"id": None, "nom": "ZZVMI-DEMO-vcenter",
                                                                       "reconnue": False}, vu["source"])
show("A-14 apercu : ni adresse ni annotation", INTERDIT not in json.dumps(vu))
s, b = envoyer("/vm/import", TROIS, ADM, source_nom="ZZVMI-DEMO-vcenter")
show("validation sans apercu : 409, rien d'ecrit", s == 409 and nb_sources() == 0, f"HTTP {s} {b}")
s, fait = valider(TROIS, vu)
SRC = fait["source"]["id"] if s == 200 else None
lues = machines(SRC)
show("A-02 validation : les 3 VM existent", s == 200 and fait["simulation"] is False and len(lues) == 3, f"HTTP {s} {fait}")
show("A-03 identifiants lus apres la 60e colonne", set(lues) == {"zzvmi-1", "zzvmi-2", "zzvmi-3"}
     and lues.get("zzvmi-1", {}).get("uuid_materiel") == "zzvmi-smbios-1", list(lues))
show("A-14 ni adresse ni annotation en base", INTERDIT not in json.dumps(lues, default=str))
with Session(engine) as s_:
    run = s_.exec(select(IntegrationRun).where(IntegrationRun.systeme == "vm").order_by(IntegrationRun.id.desc())).first()
show("A-02 historique : auteur et nombres, aucun nom", run is not None and run.lance_par == ADMIN
     and json.loads(run.resume)["nouvelles"] == 3 and "ZZVMI" not in run.resume, run and run.resume)
_, journal = call("GET", "/audit?limit=100", token=ADM)
traces = [e for e in journal if e.get("action") == "vm_import" and e.get("target") == f"vm_sources/{SRC}"]
show("trace de l'import : des nombres, aucun nom", len(traces) == 1 and "nouvelles : 3" in traces[0]["detail"]
     and "ZZVMI" not in traces[0]["detail"] and INTERDIT not in json.dumps(journal), traces)

# --- A-04 a A-07 : modifiees, note, disparues ---
UNE = lues["zzvmi-1"]["id"]
call("PUT", f"/vm/{UNE}/note", {"note": "ZZVMI note fictive"}, ADM)
RENOMMEE = classeur([vm(1, "ZZVMI-SRV-renommee", CPUs=8)])
s, vu = apercu(RENOMMEE)
show("source reconnue par l'identifiant du vCenter", s == 200 and vu["source"]["reconnue"] is True
     and vu["source"]["id"] == SRC, f"HTTP {s} {vu}")
show("A-04 meme identifiant renomme : modifiee, ni nouvelle ni disparue de ce fait",
     vu["compte"]["modifiees"] == 1 and vu["compte"]["nouvelles"] == 0 and vu["compte"]["disparues"] == 2, vu["compte"])
s, b = envoyer("/vm/import", RENOMMEE, ADM, attendu=vu["empreinte"], source_nom="ZZVMI-autre")
show("fichier d'une source connue : refuse sous un autre nom (409)", s == 409, f"HTTP {s} {b}")
s, _ = importer(RENOMMEE, complet="false")
apres = machines(SRC)
show("A-07 fichier incomplet : aucune disparue", s == 200 and all(m["disparue_le"] is None for m in apres.values()),
     f"HTTP {s}")
show("A-04 et A-05 : renommee, note intacte", apres["zzvmi-1"]["nom"] == "ZZVMI-SRV-renommee"
     and apres["zzvmi-1"]["vcpu"] == 8 and apres["zzvmi-1"]["note"] == "ZZVMI note fictive", apres["zzvmi-1"])
s, _ = importer(RENOMMEE)
apres = machines(SRC)
show("A-06 2 VM absentes d'un fichier complet : datees, jamais supprimees", s == 200 and len(apres) == 3
     and [bool(apres[k]["disparue_le"]) for k in ("zzvmi-1", "zzvmi-2", "zzvmi-3")] == [False, True, True], apres)
s, fait = importer(TROIS)
apres = machines(SRC)
show("reapparition : de nouveau presentes", s == 200 and fait["compte"]["reapparues"] == 2
     and all(m["disparue_le"] is None for m in apres.values()), f"HTTP {s}")

# --- A-09 : une autre source ne change pas ---
AUTRE_VC = {"VI SDK UUID": "zzvmi-vc-b", "VI SDK Server": "ZZVMI-DEMO-vcenter-b"}
avant = machines(SRC)
s, fait = importer(classeur([vm(1, **AUTRE_VC)]), source_nom="ZZVMI-DEMO-b")
show("A-09 import de la source B : la source A ne change pas", s == 200 and fait["source"]["id"] != SRC
     and machines(SRC) == avant, f"HTTP {s} {fait}")
s, b = apercu(TROIS, source_id=fait["source"]["id"]) if s == 200 else (0, None)
show("un fichier d'un autre vCenter ne va pas dans la source B (409)", s == 409, f"HTTP {s} {b}")
s, b = apercu(classeur([vm(1, **{"VI SDK UUID": "zzvmi-vc-c"})]), source_nom="ZZVMI-DEMO-b")
show("nom de source deja pris : 409", s == 409, f"HTTP {s}")
s, b = apercu(TROIS, source_id=2147483647)
show("fichier d'une source connue vers une autre source : 409", s == 409, f"HTTP {s}")

# --- A-08 : confirmation des disparitions massives ---
HUIT = classeur([vm(i) for i in range(1, 9)])
importer(HUIT)
avant = machines(SRC)
UNE_SEULE = classeur([vm(1)])
s, vu = apercu(UNE_SEULE)
show("A-08 apercu : confirmation demandee", s == 200 and vu["confirmation_requise"] is True
     and vu["compte"]["disparues"] == 7, vu.get("compte") if vu else s)
s, b = valider(UNE_SEULE, vu)
show("A-08 sans confirmation : 409, rien ne change", s == 409 and machines(SRC) == avant, f"HTTP {s} {b}")
s, fait = valider(UNE_SEULE, vu, confirmer_disparitions="true")
show("A-08 avec confirmation : 7 disparues", s == 200 and fait["compte"]["disparues"] == 7 and len(machines(SRC)) == 8,
     f"HTTP {s}")
importer(HUIT)

# --- A-12 : l'apercu est lie au fichier et a l'etat de la source ---
s, vu = apercu(HUIT)
avant = machines(SRC)
s, _ = valider(classeur([vm(i) for i in range(1, 9)] + [vm(9)]), vu)
show("A-12 fichier change depuis l'apercu : 409", s == 409 and machines(SRC) == avant, f"HTTP {s}")
s, vu = apercu(HUIT)
with Session(engine) as s_:
    ligne = s_.exec(select(MachineVirtuelle).where(MachineVirtuelle.source_id == SRC,
                                                   MachineVirtuelle.id_externe == "zzvmi-2")).one()
    ligne.systeme = "ZZVMI autre systeme"
    s_.add(ligne)
    s_.commit()
s, _ = valider(HUIT, vu)
show("A-12 VM modifiees entre l'apercu et la validation : 409", s == 409
     and machines(SRC)["zzvmi-2"]["systeme"] == "ZZVMI autre systeme", f"HTTP {s}")

# --- A-10 et A-11 : doublons et lignes refusees ---
importer(HUIT)
DOUBLE = classeur([vm(i) for i in range(1, 9)] + [vm(20, "zzvmi-srv-01"), vm(21)])
s, vu = apercu(DOUBLE)
show("A-10 doublon de nom a decider", s == 200 and vu["compte"]["doublons_a_decider"] == 1
     and vu["doublons"][0]["cle"] == "zzvmi-20" and vu["doublons"][0]["candidates"] == [], vu.get("doublons"))
s, fait = valider(DOUBLE, vu)
show("A-10 sans choix : le reste est importe, pas le doublon, qui est compte", s == 200
     and set(machines(SRC)) == {f"zzvmi-{i}" for i in range(1, 9)} | {"zzvmi-21"}
     and fait["compte"]["doublons_a_decider"] == 1, f"HTTP {s} {fait}")
call("PUT", f"/vm/{machines(SRC)['zzvmi-1']['id']}/note", {"note": "ZZVMI gardee"}, ADM)
MEME = classeur([vm(i) for i in range(2, 9)] + [vm(20, "zzvmi-srv-01"), vm(21)])
s, fait = importer(MEME, decisions=json.dumps([{"cle": "zzvmi-20", "choix": "meme"}]))
apres = machines(SRC)
show("doublon meme VM : identifiant repris, note et ligne gardees", s == 200 and "zzvmi-1" not in apres
     and apres["zzvmi-20"]["note"] == "ZZVMI gardee" and len(apres) == 9, f"HTTP {s} {fait}")
s, b = apercu(MEME, decisions="[{\"cle\": \"x\", \"choix\": \"autre\"}]")
show("decision de doublon invalide : 422", s == 422, f"HTTP {s}")
avant = machines(SRC)
s, fait = importer(classeur([vm(30), vm(31, uuid="zzvmi-30"), vm(32, VM="")]), complet="false")
show("A-11 meme identifiant deux fois : les deux refusees avec leur numero, ligne sans nom aussi", s == 200
     and [(r["ligne"], r["motif"]) for r in fait["refusees"]]
     == [(2, "identifiant_en_double"), (3, "identifiant_en_double"), (4, "sans_nom")]
     and "zzvmi-30" not in machines(SRC), f"HTTP {s} {fait}")

# --- A-13 : refus sans ecriture ---
avant, sources_avant = machines(SRC), nb_sources()
CAS = (("ni classeur ni CSV", b"\x00\x01binaire", 400),
       ("CSV avec un octet nul apres 4096 octets", b"nom\n" + b"ZZVMI-N\n" * 700 + b"ZZVMI-\x00N\n", 400),
       ("CSV sans colonne nom", b"VM;Powerstate\n", 422),
       ("classeur illisible", b"PK\x03\x04" + b"x" * 100, 400),
       ("sans colonne VM", classeur([vm(1)], entetes=["Name"] + ENTETES[1:]), 422),
       ("plusieurs vCenter", classeur([vm(1), vm(2, **AUTRE_VC)]), 400),
       ("trop gros", b"PK\x03\x04" + b"0" * (6 * 1024 * 1024), 413))
for libelle, brut, attendu_http in CAS:
    s, b = apercu(brut)
    s2, _ = envoyer("/vm/import", brut, ADM, attendu="0" * 64, source_id=SRC)
    show(f"A-13 {libelle} : {attendu_http} avec la raison", s == attendu_http and s2 == attendu_http
         and isinstance((b or {}).get("detail"), str), f"HTTP {s}/{s2} {b}")
show("A-13 rien n'est ecrit", machines(SRC) == avant and nb_sources() == sources_avant)

# --- Avertissement : meme nom qu'un materiel ---
with Session(engine) as s_:
    s_.add(Asset(identifiant_interne="ZZVMI-SRV-40", type="Poste"))
    s_.commit()
AVEC_MATERIEL = classeur([vm(40)])
s, vu = apercu(AVEC_MATERIEL, complet="false")
show("meme nom qu'une fiche materiel : avertissement a l'ecran", s == 200
     and vu["avertissements_materiel"] == ["ZZVMI-SRV-40"] and vu["compte"]["nouvelles"] == 1, f"HTTP {s} {vu}")

# --- A-15 : droits ---
CHEMINS = ("/vm/import/apercu", "/vm/import")
avant = machines(SRC)
for role in ("rh", "lecture"):
    tok = compte(f"zz_vmi_{role}", role)
    statuts = [envoyer(p, TROIS, tok)[0] for p in CHEMINS]
    statuts += [call("GET", "/vm/reglages", token=tok)[0]]
    show(f"A-15 {role} : import et reglages repondent 404", tok is not None and statuts == [404] * 3, statuts)
statuts = [envoyer(p, TROIS, compte("zz_vmi_lecture", "lecture"), decisions="x")[0] for p in CHEMINS]
show("A-15 decisions illisibles sans droit : 404, pas 422", statuts == [404] * 2, statuts)
statuts = [envoyer(p, TROIS, None, decisions="x")[0] for p in CHEMINS]
show("decisions illisibles sans session : 401", statuts == [401] * 2, statuts)
statuts = [envoyer(p, TROIS, None)[0] for p in CHEMINS] + [call("GET", "/vm/reglages")[0]]
show("sans session : 401", statuts == [401] * 3, statuts)
show("refus : rien d'ecrit", machines(SRC) == avant)


def v1(chemin, brut, token, **champs):
    return call("POST", chemin, {"fichier": base64.b64encode(brut).decode(), **champs}, token)


ECRIVAIN = jeton("ZZVMI-ecriture", ["vm_ecriture"])
COMPLET = jeton("ZZVMI-complet", ["vm_lecture", "vm_ecriture"])
LECTEUR = jeton("ZZVMI-lecture", ["vm_lecture"])
s, b = call("POST", "/entites", {"code": "ZZVMI-ENT", "nom": "ZZVMI entite", "actif": True}, ADM)
ent = b["id"] if s in (200, 201) else next(e["id"] for e in call("GET", "/entites", token=ADM)[1] if e["code"] == "ZZVMI-ENT")
RESTREINT = jeton("ZZVMI-restreint", ["vm_lecture", "vm_ecriture"], globale=False, entites=[ent])
V1 = ("/v1/vm/import/apercu", "/v1/vm/import")
for libelle, tok in (("lecture seule", LECTEUR), ("ecriture seule", ECRIVAIN), ("portee restreinte", RESTREINT)):
    reponses = [v1(p, AVEC_MATERIEL, tok, complet=False, attendu="0" * 64, source_id=SRC) for p in V1]
    show(f"/v1 jeton {libelle} : 403, rien de revele", tok is not None and [r[0] for r in reponses] == [403] * 2
         and all("ZZVMI" not in json.dumps(r[1]) and "vm_id" not in json.dumps(r[1]) for r in reponses), reponses)
s, vu = v1(V1[0], AVEC_MATERIEL, COMPLET, complet=False)
show("/v1 apercu avec vm_lecture : noms, sans avertissement materiel", s == 200
     and vu["nouvelles"][0]["nom"] == "ZZVMI-SRV-40" and vu["avertissements_materiel"] == [], f"HTTP {s} {vu}")
s, fait = v1(V1[1], AVEC_MATERIEL, COMPLET, complet=False, source_id=SRC, attendu=vu["empreinte"] if s == 200 else "")
show("/v1 import apres apercu, avec les deux droits", s == 200 and fait["simulation"] is False and "zzvmi-40" in machines(SRC)
     and fait["avertissements_materiel"] == [], f"HTTP {s} {fait}")
s, b = v1(V1[1], AVEC_MATERIEL, COMPLET, complet=False, source_id=SRC, attendu="0" * 64)
show("/v1 empreinte perimee : 409", s == 409, f"HTTP {s}")
s, b = call("POST", V1[0], {"fichier": "pas du base64 !"}, COMPLET)
show("/v1 base64 invalide : 422", s == 422, f"HTTP {s}")
s, b = v1(V1[0], b"0" * (2 * 1024 * 1024 + 1), COMPLET)
show("/v1 plus de 2 Mo : 413", s == 413, f"HTTP {s}")
s, b = v1(V1[0], TROIS, COMPLET, inconnu=1)
show("/v1 champ inconnu : 422", s == 422, f"HTTP {s}")

# --- A3 : CSV au modele Kikan, meme tri que l'export VMware ---
CSV = ("nom;identifiant;type;etat;vcpu;ram_go;Adresse IP\r\n"
       f"ZZVMI-CSV-01;zzvmi-csv-1;conteneur;marche;2;1,5;{INTERDIT}\r\n").encode("utf-8-sig")
s, vu = apercu(CSV, source_nom="ZZVMI-CSV", complet="false")
show("CSV : apercu a l'ecran, colonnes absentes signalees, rien d'ecrit", s == 200 and vu["compte"]["nouvelles"] == 1
     and vu["colonnes_absentes"] == ["systeme", "hote", "grappe", "gabarit"] and INTERDIT not in json.dumps(vu), f"HTTP {s} {vu}")
s, vu = v1(V1[0], CSV, COMPLET, source_nom="ZZVMI-CSV", complet=False)
s, fait = v1(V1[1], CSV, COMPLET, source_nom="ZZVMI-CSV", complet=False, attendu=vu["empreinte"] if s == 200 else "")
ecrite = machines(fait["source"]["id"]).get("zzvmi-csv-1") if s == 200 else None
show("CSV : import par /v1, conteneur et memoire en Go", ecrite is not None and (ecrite["genre"], ecrite["ram_mo"]) == ("conteneur", 1536),
     f"HTTP {s} {fait}")
s, b = apercu(b"Machine;vcpu\r\nZZVMI-CSV-02;1\r\n")
show("CSV sans colonne nom : 422 qui la nomme", s == 422 and "nom" in b["detail"], f"HTTP {s} {b}")

# --- A-16 : conservation (ecran RGPD) et purge ---
def regler(mois_vm, token=ADM):
    """Le reglage passe par l'ecran RGPD, avec les autres durees."""
    reg = call("GET", "/rgpd/retention", token=ADM)[1]
    corps = {"mois": reg["mois"], "retention_vm_disparues_mois": mois_vm}
    if isinstance(mois_vm, int) and mois_vm < reg["retention_vm_disparues_mois"]:
        corps["retention_vm_disparues_mois_actuelle"] = reg["retention_vm_disparues_mois"]
    return call("PUT", "/rgpd/retention", corps, token)


def conservation_lue():
    ecran = call("GET", "/rgpd/retention", token=ADM)[1].get("retention_vm_disparues_mois")
    page = call("GET", "/vm/reglages", token=ADM)[1]
    return ecran, page


s, b = call("GET", "/vm/reglages", token=ADM)
show("A-16 conservation par defaut : 12 mois", s == 200 and b == {"mois": 12}, f"HTTP {s} {b}")
with Session(engine) as s_:
    appsettings.put(s_, vm_service.RETENTION_KEY, "7")
    s_.commit()
show("valeur deja reglee conservee : lue a l'ecran RGPD et sur la page", conservation_lue() == (7, {"mois": 7}),
     conservation_lue())
with Session(engine) as s_:
    appsettings.put(s_, vm_service.RETENTION_KEY, "12")
    s_.commit()
statuts = [regler(m)[0] for m in (0, 121)]
show("conservation hors bornes : 422", statuts == [422] * 2, statuts)
s, b = call("PUT", "/vm/reglages", {"mois": 1}, ADM)
show("la page Machines virtuelles n'ecrit plus la duree", s == 405 and conservation_lue() == (12, {"mois": 12}),
     f"HTTP {s} {conservation_lue()}")
# Le chemin retire tombe sur PUT /v1/vm/{vm_id} : identifiant illisible.
s, b = call("PUT", "/v1/vm/reglages", {"mois": 24}, ECRIVAIN)
show("ni /v1/vm/reglages", s == 422 and conservation_lue() == (12, {"mois": 12}), f"HTTP {s}")
statuts = [regler(1, compte(f"zz_vmi_{role}", role))[0] for role in ("rh", "lecture")]
show("duree a l'ecran RGPD : informatique seulement", statuts == [403] * 2 and conservation_lue()[0] == 12, statuts)


def vieillir(cle, jours):
    with Session(engine) as s_:
        ligne = s_.exec(select(MachineVirtuelle).where(MachineVirtuelle.source_id == SRC,
                                                       MachineVirtuelle.id_externe == cle)).one()
        ligne.disparue_le = utcnow() - datetime.timedelta(days=jours)
        ligne.note = "ZZVMI note a purger"
        s_.add(ligne)
        s_.commit()


def purger():
    with Session(engine) as s_:
        return vm_service.purger_disparues(s_, utcnow())


vieillir("zzvmi-2", 400)
vieillir("zzvmi-3", 200)
purger()
restantes = machines(SRC)
show("A-16 disparue depuis plus de 12 mois : supprimee avec sa note", "zzvmi-2" not in restantes
     and "zzvmi-3" in restantes and "zzvmi-4" in restantes)
s, b = regler(3)
purger()
show("A-16 duree reglable a l'ecran", s == 200 and "zzvmi-3" not in machines(SRC), f"HTTP {s}")
_, journal = call("GET", "/audit?limit=100", token=ADM)
show("purge et reglage traces, sans nom", any(e.get("action") == "vm_purge" for e in journal)
     and any(e.get("action") == "rgpd_retention" and "VM disparues 12 -> 3 mois" in e.get("detail", "") for e in journal)
     and "ZZVMI-SRV" not in json.dumps(journal))
s, b = call("GET", "/v1/vm/reglages", token=LECTEUR)
show("/v1 lire la conservation", s == 200 and b == {"mois": 3}, f"HTTP {s} {b}")
s, b = call("GET", "/v1/vm/reglages", token=RESTREINT)
show("/v1 reglages : portee restreinte refusee", s == 403, f"HTTP {s}")

# --- Verrous : ecrire une note pendant une suppression, importer pendant la suppression de la source ---
SEUL = classeur([vm(60)])
_, vu = apercu(SEUL, complet="false")


def pendant_un_verrou(modele, ident, action, effacer):
    """La requete part pendant que le test tient le verrou de la ligne ; rend son resultat une fois le verrou relache."""
    resultat = []
    fil = threading.Thread(target=lambda: resultat.append(action()))
    with Session(engine) as s_:
        ligne = s_.get(modele, ident, with_for_update=True)
        fil.start()
        time.sleep(2)
        libre = effacer(s_, ligne)
        s_.commit()
    fil.join()
    return resultat[0], libre


def vm_de_passage(cle):
    with Session(engine) as s_:
        machine = MachineVirtuelle(source_id=SRC, id_externe=cle, nom="ZZVMI-passage", genre="vm")
        s_.add(machine)
        s_.commit()
        return machine.id


def effacer_la_ligne(s_, ligne):
    s_.delete(ligne)


for libelle, chemin, corps, tok in (("ecran", "/vm/{}/note", {"note": "x"}, ADM), ("/v1", "/v1/vm/{}", {"note": "x"}, ECRIVAIN)):
    ident = vm_de_passage(f"zzvmi-passage-{len(libelle)}")
    (s, b), _ = pendant_un_verrou(MachineVirtuelle, ident, lambda: call("PUT", chemin.format(ident), corps, tok), effacer_la_ligne)
    show(f"{libelle} : note pendant la suppression de la VM : 404", s == 404, f"HTTP {s} {b}")


def vm_non_verrouillees(s_, ligne):
    with Session(engine) as autre:
        try:
            autre.exec(select(MachineVirtuelle).where(MachineVirtuelle.source_id == SRC).with_for_update(nowait=True)).all()
            return True
        except OperationalError:
            return False


(s, b), libre = pendant_un_verrou(VmSource, SRC, lambda: valider(SEUL, vu, complet="false"), vm_non_verrouillees)
show("import : la source est verrouillee avant ses VM (meme ordre que sa suppression)", libre and s == 200, f"HTTP {s} {libre}")

nettoyer()
sys.exit(1 if fails else 0)
