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
"""Machines virtuelles (lot A1) : page reservee a l'informatique (404 pour rh, lecture, salarie), fiche et note, suppression
d'une VM disparue seulement, suppression d'une source avec ses VM (critere A-17), journal sans aucun nom, /v1 (droits
vm_lecture et vm_ecriture, jeton a portee globale, critere A-15).

Usage :
  docker exec -i -e TEST_ADMIN_USER=admin -e TEST_ADMIN_PASSWORD=... kiktest-api python - < tests/vm_check.py

Cree des donnees ZZVM (nettoyees en debut et fin de passage). Code de sortie 1 si un test echoue. ASCII.
"""
import datetime
import json
import os
import secrets
import sys
import threading
import time
import urllib.error
import urllib.request

from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select

from app.db import engine
from app.models import MachineVirtuelle, VmSource

B = os.environ.get("TEST_BASE_URL", "http://localhost:8000")
ADMIN = os.environ.get("TEST_ADMIN_USER", "admin")
ADMIN_PW = os.environ.get("TEST_ADMIN_PASSWORD", "")
TEST_PW = "Zz-" + secrets.token_urlsafe(18) + "-9a"
NOM_PRESENTE = "ZZVM-DEMO-SRV-01"
NOM_DISPARUE = "ZZVM-DEMO-SRV-02"
NOTE = "ZZVM note fictive : a migrer"
fails = 0


def show(name, ok, detail=""):
    global fails
    if not ok:
        fails += 1
    print(("PASS " if ok else "FAIL ") + name + (" | " + str(detail)[:200] if detail else ""))


def call(method, path, body=None, token=None, delegation=None, cookie=None):
    h = {"Content-Type": "application/json"}
    if token:
        h["Authorization"] = "Bearer " + token
    if delegation:
        h["X-Kikan-Delegation"] = delegation
    if cookie:
        h["Cookie"] = "kikan_session=" + cookie
        h["X-Kikan-Request"] = "1"
    req = urllib.request.Request(B + path, data=json.dumps(body).encode() if body is not None else None, method=method, headers=h)
    try:
        r = urllib.request.urlopen(req, timeout=60)
        status, raw = r.status, r.read()
    except urllib.error.HTTPError as e:
        status, raw = e.code, e.read()
    try:
        return status, json.loads(raw) if raw else None
    except ValueError:
        return status, None


def nettoyer():
    with Session(engine) as s:
        for source in s.exec(select(VmSource).where(VmSource.nom.startswith("ZZVM"))).all():
            for vm in s.exec(select(MachineVirtuelle).where(MachineVirtuelle.source_id == source.id)).all():
                s.delete(vm)
            s.flush()
            s.delete(source)
        s.commit()


def semer():
    """Deux sources fictives ; l'import (lot A2) n'existe pas encore, les lignes sont posees en base."""
    with Session(engine) as s:
        a, b = VmSource(nom="ZZVM-DEMO-vc-a"), VmSource(nom="ZZVM-DEMO-vc-b")
        s.add(a)
        s.add(b)
        s.flush()
        presente = MachineVirtuelle(source_id=a.id, id_externe="ZZVM-1", nom=NOM_PRESENTE, genre="vm", etat="marche",
                                    systeme="Debian 12", vcpu=4, ram_mo=8192, hote="demo-hote-1", grappe="demo-grappe")
        disparue = MachineVirtuelle(source_id=a.id, id_externe="ZZVM-2", nom=NOM_DISPARUE, genre="conteneur",
                                    disparue_le=datetime.datetime(2026, 1, 15, 10, 0))
        autre = MachineVirtuelle(source_id=b.id, id_externe="ZZVM-1", nom="ZZVM-DEMO-SRV-03", genre="vm")
        s.add(presente)
        s.add(disparue)
        s.add(autre)
        s.commit()
        return a.id, b.id, presente.id, disparue.id, autre.id


def existe(modele, ident):
    with Session(engine) as s:
        return s.get(modele, ident) is not None


def traces(action, cible):
    _, journal = call("GET", "/audit?limit=200", token=ADM)
    return [e for e in journal or [] if e.get("action") == action and e.get("target") == cible]


def suppressions_simultanees(modele, ident, chemin):
    """Le test tient le verrou de la ligne : les deux requetes attendent ensemble, puis se suivent."""
    statuts = []
    fils = [threading.Thread(target=lambda: statuts.append(call("DELETE", chemin, token=ADM)[0])) for _ in range(2)]
    with Session(engine) as s:
        s.get(modele, ident, with_for_update=True)
        for f in fils:
            f.start()
        time.sleep(2)
        s.commit()
    for f in fils:
        f.join()
    return sorted(statuts)


def refuse_par_la_base(ligne):
    with Session(engine) as s:
        s.add(ligne)
        try:
            s.commit()
        except IntegrityError:
            return True
        s.delete(ligne)
        s.commit()
        return False


def login(user, pw):
    s, b = call("POST", "/auth/login", {"username": user, "password": pw})
    return b["access_token"] if s == 200 else None


ADM = login(ADMIN, ADMIN_PW)
if not ADM:
    sys.exit("Connexion admin impossible : definir TEST_ADMIN_USER / TEST_ADMIN_PASSWORD")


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
        return None, None
    return b["jeton"], b["id"]


nettoyer()
SRC_A, SRC_B, PRESENTE, DISPARUE, AUTRE = semer()

# --- Droits d'ecran : informatique seule, 404 sinon (A-15) ---
ROUTES = (("GET", "/vm", None), ("GET", "/vm/sources", None), ("GET", f"/vm/{PRESENTE}", None),
          ("PUT", f"/vm/{PRESENTE}/note", {"note": "x"}), ("DELETE", f"/vm/{DISPARUE}", None),
          ("DELETE", f"/vm/sources/{SRC_A}", None))
for role in ("rh", "lecture"):
    tok = compte(f"zz_vm_{role}", role)
    statuts = [call(m, p, body, tok)[0] for m, p, body in ROUTES]
    show(f"A-15 {role} : toutes les routes VM repondent 404", tok is not None and statuts == [404] * len(ROUTES), statuts)
statuts = [call(m, p, body)[0] for m, p, body in ROUTES]
show("sans session : 401 sur toutes les routes VM", statuts == [401] * len(ROUTES), statuts)
matricule = "ZZVM-" + secrets.token_hex(4)
s, b = call("POST", "/users", {"nom": "VmZZ", "prenom": "ZZVm", "matricule": matricule, "statut": "actif"}, ADM)
uid = b["id"] if s in (200, 201) else None
show("creation d'un salarie fictif", uid is not None, f"HTTP {s}")
s, prov = call("POST", f"/users/{uid}/compte-demandeur", {"mode": "mot_de_passe"}, ADM)
portail = None
if s == 201:
    provisoire = login(prov["username"], prov["mot_de_passe_provisoire"])
    s, b = call("POST", "/auth/change-password",
                {"old_password": prov["mot_de_passe_provisoire"], "new_password": TEST_PW}, provisoire)
    portail = b["access_token"] if s == 200 else None
statuts = [call(m, p, body, portail)[0] for m, p, body in ROUTES]
show("A-15 salarie (portail) : toutes les routes VM repondent 404", portail is not None and statuts == [404] * len(ROUTES), statuts)
show("refus : rien n'a ete supprime", existe(MachineVirtuelle, DISPARUE) and existe(VmSource, SRC_A))

# --- Liste, sources, fiche, note ---
s, liste = call("GET", "/vm", token=ADM)
mien = {v["id"]: v for v in liste or [] if v["nom"].startswith("ZZVM")}
show("liste : les 3 VM avec leur source", s == 200 and set(mien) == {PRESENTE, DISPARUE, AUTRE}
     and mien[PRESENTE]["source_nom"] == "ZZVM-DEMO-vc-a", f"HTTP {s}")
show("liste : la note n'y figure pas (minimisation)", bool(mien) and all("note" not in v for v in mien.values()))
s, sources = call("GET", "/vm/sources", token=ADM)
a = next((x for x in sources or [] if x["id"] == SRC_A), {})
show("sources : nombres de VM et de disparues", s == 200 and a.get("nb_vm") == 2 and a.get("nb_disparues") == 1, a)

s, fiche = call("PUT", f"/vm/{PRESENTE}/note", {"note": "  " + NOTE + "  "}, ADM)
show("note enregistree, espaces retires", s == 200 and fiche.get("note") == NOTE, f"HTTP {s}")
s, fiche = call("GET", f"/vm/{PRESENTE}", token=ADM)
show("fiche : champs et note", s == 200 and fiche.get("note") == NOTE and fiche.get("vcpu") == 4
     and fiche.get("ram_mo") == 8192 and fiche.get("disparue_le") is None, fiche)
s, _ = call("PUT", f"/vm/{PRESENTE}/note", {"note": "x" * 2001}, ADM)
show("note de plus de 2000 caracteres : 422", s == 422, f"HTTP {s}")
s, _ = call("PUT", f"/vm/{PRESENTE}/note", {"note": "x", "nom": "ZZVM-autre"}, ADM)
show("champ inconnu a l'ecriture de la note : 422", s == 422, f"HTTP {s}")
show("trace de la note a l'ecran", any(e.get("detail") == "champs : note" for e in traces("modification", f"vm/{PRESENTE}")))
s, _ = call("PUT", f"/vm/{PRESENTE}/note", {"note": "ZZVM\x00"}, ADM)
show("note avec caractere NUL : 422", s == 422, f"HTTP {s}")
statuts = [call(m, p, token=ADM)[0] for m, p in (("GET", "/vm/0"), ("DELETE", "/vm/0"), ("DELETE", "/vm/sources/2147483648"))]
show("bornes des identifiants a l'ecran : 422", statuts == [422] * 3, statuts)
show("contraintes CHECK de la migration",
     refuse_par_la_base(VmSource(nom="ZZVM-DEMO-check", genre="autre"))
     and refuse_par_la_base(MachineVirtuelle(source_id=SRC_B, id_externe="ZZVM-C1", nom="ZZVM-check", genre="autre"))
     and refuse_par_la_base(MachineVirtuelle(source_id=SRC_B, id_externe="ZZVM-C2", nom="ZZVM-check", etat="autre")))
s, _ = call("GET", "/vm/2147483647", token=ADM)
show("VM inconnue : 404", s == 404, f"HTTP {s}")
s, _ = call("GET", "/vm/99999999999", token=ADM)
show("identifiant hors bornes : 422", s == 422, f"HTTP {s}")

# --- /v1 : droits fermes par defaut, portee globale (A-15) ---
LECTEUR, lecteur_id = jeton("ZZVM-lecture", ["vm_lecture"])
ECRIVAIN, ecrivain_id = jeton("ZZVM-ecriture", ["vm_ecriture"])
SANS, sans_id = jeton("ZZVM-sans", ["assets_lecture"])
s, b = call("POST", "/entites", {"code": "ZZVM-ENT", "nom": "ZZVM entite", "actif": True}, ADM)
ent = b["id"] if s in (200, 201) else next(e["id"] for e in call("GET", "/entites", token=ADM)[1] if e["code"] == "ZZVM-ENT")
RESTREINT, restreint_id = jeton("ZZVM-restreint", ["vm_lecture", "vm_ecriture"], globale=False, entites=[ent])

LECTURES = ("/v1/vm", "/v1/vm/sources", f"/v1/vm/{PRESENTE}")
statuts = [call("GET", p, token=SANS)[0] for p in LECTURES] + [call("PUT", f"/v1/vm/{PRESENTE}", {"note": "x"}, SANS)[0]]
show("A-15 jeton sans droit VM : 403", statuts == [403] * 4, statuts)
statuts = [call("GET", p, token=RESTREINT)[0] for p in LECTURES] + [call("PUT", f"/v1/vm/{PRESENTE}", {"note": "x"}, RESTREINT)[0]]
show("jeton a portee restreinte : 403", statuts == [403] * 4, statuts)
s, liste = call("GET", "/v1/vm?limit=500", token=LECTEUR)
v1 = next((v for v in liste or [] if v["id"] == PRESENTE), {})
show("/v1/vm : liste sans note", s == 200 and v1.get("nom") == NOM_PRESENTE and "note" not in v1, f"HTTP {s} {v1}")
s, liste = call("GET", f"/v1/vm?source_id={SRC_A}&disparue=true", token=LECTEUR)
show("/v1/vm : filtres source et disparue", s == 200 and [v["id"] for v in liste] == [DISPARUE], liste)
s, liste = call("GET", f"/v1/vm?source_id={SRC_B}", token=LECTEUR)
show("/v1/vm : filtre source_id", s == 200 and [v["id"] for v in liste] == [AUTRE], liste)
s, p1 = call("GET", f"/v1/vm?source_id={SRC_A}&limit=1", token=LECTEUR)
s, p2 = call("GET", f"/v1/vm?source_id={SRC_A}&limit=1&offset=1", token=LECTEUR)
show("/v1/vm : pagination", [v["id"] for v in p1 + p2] == [PRESENTE, DISPARUE], (p1, p2))
BORNES = ("/v1/vm/0", "/v1/vm/2147483648", "/v1/vm?limit=0", "/v1/vm?limit=501", "/v1/vm?offset=-1",
          "/v1/vm?offset=2147483648", "/v1/vm?source_id=0", "/v1/vm?source_id=2147483648")
statuts = [call("GET", p, token=LECTEUR)[0] for p in BORNES]
show("/v1/vm : bornes, 422", statuts == [422] * len(BORNES), statuts)
s, sources = call("GET", "/v1/vm/sources", token=LECTEUR)
show("/v1/vm/sources", s == 200 and any(x["id"] == SRC_A and x["nb_vm"] == 2 for x in sources), f"HTTP {s}")
s, fiche = call("GET", f"/v1/vm/{DISPARUE}", token=LECTEUR)
show("/v1 fiche : date de disparition en UTC", s == 200 and fiche.get("disparue_le", "").endswith("Z"), fiche)
s, _ = call("PUT", f"/v1/vm/{PRESENTE}", {"note": "x"}, LECTEUR)
show("/v1 : la lecture seule n'ecrit pas (403)", s == 403, f"HTTP {s}")
s, fiche = call("PUT", f"/v1/vm/{PRESENTE}?dry_run=true", {"note": "ZZVM simulee"}, ECRIVAIN)
show("/v1 note : la simulation ne rend que id, note et simulation",
     fiche == {"id": PRESENTE, "note": "ZZVM simulee", "simulation": True}, fiche)
show("/v1 note : la simulation n'ecrit rien", s == 200
     and call("GET", f"/vm/{PRESENTE}", token=ADM)[1]["note"] == NOTE, f"HTTP {s}")
s, fiche = call("PUT", f"/v1/vm/{PRESENTE}", {"note": None}, ECRIVAIN)
show("/v1 note : l'ecriture ne rend que id, note et simulation",
     fiche == {"id": PRESENTE, "note": None, "simulation": False}, fiche)
show("trace de la note par /v1", len(traces("api_vm_note", f"vm/{PRESENTE}")) == 1)
show("/v1 note : effacee avec null", s == 200
     and call("GET", f"/vm/{PRESENTE}", token=ADM)[1]["note"] is None, f"HTTP {s}")
call("PUT", f"/vm/{PRESENTE}/note", {"note": NOTE}, ADM)
s, _ = call("DELETE", f"/v1/vm/{DISPARUE}", token=ECRIVAIN)
show("/v1 : aucune suppression", s in (404, 405) and existe(MachineVirtuelle, DISPARUE), f"HTTP {s}")

# --- Assistant IA (#757) : lecture tracee pour informatique a portee globale, ecriture refusee ---
def make_assistant(nom, droits, *, globale=True, entites=None, roles_del=None):
    s_t, b_t = call("POST", "/integrations/tokens", {
        "nom": nom, "source": "zz_vm_ass", "droits": droits,
        "usage": "assistant", "roles_delegants": roles_del or ["informatique"], "mode_strict": True,
        "portee_globale": globale, "entites": entites or [], "jours": 30,
    }, ADM)
    assert s_t in (200, 201), (s_t, b_t)
    return b_t["jeton"], b_t["id"]

def login_compte(username, role, *, globale=True, entites=None):
    s_c, c = call("POST", "/auth/accounts", {
        "username": username, "password": TEST_PW, "role": role,
        "portee_globale": globale, "entites": entites or [],
    }, ADM)
    assert s_c in (200, 201, 409), (username, s_c, c)
    s_l, l_b = call("POST", "/auth/login", {"username": username, "password": TEST_PW})
    assert s_l == 200, (username, s_l, l_b)
    if l_b and l_b.get("must_change_password"):
        s_ch, ch = call("POST", "/auth/change-password", {"old_password": TEST_PW, "new_password": TEST_PW + "2!"}, l_b["access_token"])
        assert s_ch == 200, (username, s_ch, ch)
        return ch["access_token"]
    return l_b["access_token"]

def deleguer(jwt_user, token_id):
    s_d, b_d = call("POST", "/delegations", {"token_id": token_id}, cookie=jwt_user)
    assert s_d in (200, 201), (s_d, b_d)
    return b_d["delegation"]

ASS_VM, ass_vm_id = make_assistant("ZZVM-ass", ["vm_lecture", "vm_ecriture", "stats_parc_lecture"], roles_del=["informatique", "rh", "lecture"])
ASS_RESTR, ass_restr_id = make_assistant("ZZVM-ass-restr", ["vm_lecture"], globale=False, entites=[ent])
ASS_SANS, ass_sans_id = make_assistant("ZZVM-ass-sans", ["assets_lecture"])
del_ass = deleguer(ADM, ass_vm_id)
del_restr = deleguer(ADM, ass_restr_id)
del_sans = deleguer(ADM, ass_sans_id)

tok_rh = login_compte("zzvm_rh", "rh")
tok_lec = login_compte("zzvm_lec", "lecture")
del_rh = deleguer(tok_rh, ass_vm_id)
del_lec = deleguer(tok_lec, ass_vm_id)

s1, o_liste = call("GET", "/v1/vm?limit=500", token=LECTEUR)
s2, a_liste = call("GET", "/v1/vm?limit=500", token=ASS_VM, delegation=del_ass)
s3, a_srcs = call("GET", "/v1/vm/sources", token=ASS_VM, delegation=del_ass)
s4, a_regl = call("GET", "/v1/vm/reglages", token=ASS_VM, delegation=del_ass)
s5, a_fiche = call("GET", f"/v1/vm/{PRESENTE}", token=ASS_VM, delegation=del_ass)
_, o_fiche = call("GET", f"/v1/vm/{PRESENTE}", token=LECTEUR)
show("assistant IT global + vm_lecture : 200 sur GET /v1/vm*, memes champs que outil",
     s1 == 200 and s2 == 200 and s3 == 200 and s4 == 200 and s5 == 200
     and a_liste == o_liste and a_fiche == o_fiche, (s2, s3, s4, s5))

show("assistant sans delegation : 401", call("GET", "/v1/vm", token=ASS_VM)[0] == 401)
show("assistant portee restreinte : 403", call("GET", "/v1/vm", token=ASS_RESTR, delegation=del_restr)[0] == 403)
show("assistant sans vm_lecture : 403", call("GET", "/v1/vm", token=ASS_SANS, delegation=del_sans)[0] == 403)
show("delegant rh ou lecture : 403",
     call("GET", "/v1/vm", token=ASS_VM, delegation=del_rh)[0] == 403
     and call("GET", "/v1/vm", token=ASS_VM, delegation=del_lec)[0] == 403)
show("assistant avec vm_ecriture : PUT /v1/vm/{id} et POST /v1/vm/import* refuses (403)",
     call("PUT", f"/v1/vm/{PRESENTE}", {"note": "x"}, token=ASS_VM, delegation=del_ass)[0] == 403
     and call("POST", "/v1/vm/import/apercu", {"fichier": "QQ=="}, token=ASS_VM, delegation=del_ass)[0] == 403
     and call("POST", "/v1/vm/import", {"fichier": "QQ==", "attendu": "x"}, token=ASS_VM, delegation=del_ass)[0] == 403)

for act, cid in (("api_vm_liste_lue", None), ("api_vm_sources_lues", None),
                 ("api_vm_reglages_lus", None), ("api_vm_lue", f"vm/{PRESENTE}")):
    tr = traces(act, cid)
    show(f"trace {act} avec assistant et personne",
         any(x.get("actor") == "api:ZZVM-ass" and "pour admin" in (x.get("detail") or "") for x in tr), tr)

for ident in (ass_vm_id, ass_restr_id, ass_sans_id):
    if ident:
        call("POST", f"/integrations/tokens/{ident}/revoquer", token=ADM)

# --- Suppressions (ecran) ---
s, b = call("DELETE", f"/vm/{PRESENTE}", token=ADM)
show("suppression d'une VM presente refusee (409)", s == 409 and existe(MachineVirtuelle, PRESENTE), f"HTTP {s} {b}")
statuts = suppressions_simultanees(MachineVirtuelle, DISPARUE, f"/vm/{DISPARUE}")
show("suppression d'une VM disparue, deux demandes simultanees : une seule reussit",
     statuts == [204, 404] and not existe(MachineVirtuelle, DISPARUE), statuts)
show("suppression de VM : une seule trace", len(traces("suppression", f"vm/{DISPARUE}")) == 1)
statuts = suppressions_simultanees(VmSource, SRC_A, f"/vm/sources/{SRC_A}")
show("source, deux demandes simultanees : une seule reussit", statuts == [204, 404], statuts)
show("suppression de source : une seule trace", len(traces("suppression", f"vm_sources/{SRC_A}")) == 1)
show("A-17 suppression d'une source : ses VM et leurs notes sont effacees",
      not existe(VmSource, SRC_A) and not existe(MachineVirtuelle, PRESENTE), f"HTTP {s}")
show("A-17 l'autre source ne change pas", existe(VmSource, SRC_B) and existe(MachineVirtuelle, AUTRE))
s, _ = call("DELETE", f"/vm/sources/{SRC_A}", token=ADM)
show("source inconnue : 404", s == 404, f"HTTP {s}")

s, journal = call("GET", "/audit?limit=200", token=ADM)
texte = json.dumps(journal)
show("A-17 suppression tracee avec le nombre de VM", f"vm_sources/{SRC_A}" in texte and "machines supprimees : 1" in texte, f"HTTP {s}")
show("journal : aucun nom de VM, de source ni note",
     s == 200 and not any(v in texte for v in (NOM_PRESENTE, NOM_DISPARUE, "ZZVM-DEMO-vc", NOTE)))

for ident in (lecteur_id, ecrivain_id, sans_id, restreint_id):
    if ident:
        call("POST", f"/integrations/tokens/{ident}/revoquer", token=ADM)
nettoyer()
sys.exit(1 if fails else 0)
