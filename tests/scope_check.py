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

"""Etancheite du cloisonnement par entite (B2) : comptes RH et lecture limites a des entites.

Usage :
  docker exec -i -e TEST_ADMIN_USER=admin -e TEST_ADMIN_PASSWORD=... kikan-api python - < tests/scope_check.py

Organisation de test : un groupe ZZSC-G avec trois filiales (A, B, C) et un site sous A. Cree des donnees ZZSC et des
comptes sec_sc* (nettoyage : tests/cleanup_test_data.sql). Code de sortie 1 si un test echoue. ASCII uniquement.
"""
import json
import os
import sys
import urllib.error
import urllib.request
import uuid

B = os.environ.get("TEST_BASE_URL", "http://localhost:8000")
ADMIN = os.environ.get("TEST_ADMIN_USER", "admin")
ADMIN_PW = os.environ.get("TEST_ADMIN_PASSWORD", "")
PW = "Sec-Test-Passw0rd-2026"
fails = 0


def show(name, ok, detail=""):
    global fails
    if not ok:
        fails += 1
    print(("PASS " if ok else "FAIL ") + name + (" | " + str(detail)[:160] if detail else ""))


def call(method, path, body=None, token=None):
    h = {"Content-Type": "application/json"}
    if token:
        h["Authorization"] = "Bearer " + token
    req = urllib.request.Request(B + path, data=json.dumps(body).encode() if body is not None else None, method=method, headers=h)
    try:
        r = urllib.request.urlopen(req, timeout=120)
        return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def login(user, pw):
    s, b = call("POST", "/auth/login", {"username": user, "password": pw})
    return json.loads(b)["access_token"] if s == 200 else None


ADM = login(ADMIN, ADMIN_PW)
if not ADM:
    sys.exit("Connexion admin impossible")


def j(method, path, body=None, token=None):
    s, b = call(method, path, body, token or ADM)
    try:
        return s, json.loads(b)
    except ValueError:
        return s, b


def ids_of(rows):
    return {r["id"] for r in rows}


def account(name, role, **scope):
    body = {"username": name, "password": PW, "role": role, **scope}
    s, r = j("POST", "/auth/accounts", body)
    if s == 409:
        accs = j("GET", "/auth/accounts")[1]
        acc = next(a for a in accs if a["username"] == name.lower())
        s, r = j("PUT", "/auth/accounts/%d" % acc["id"], {"actif": True, "role": role, "password": PW, **scope})
    return s, r


def upload(path, fields, token):
    bnd = uuid.uuid4().hex
    parts = []
    for k, v in fields.items():
        parts.append(('--%s\r\nContent-Disposition: form-data; name="%s"\r\n\r\n%s\r\n' % (bnd, k, v)).encode())
    parts.append(('--%s\r\nContent-Disposition: form-data; name="file"; filename="c.md"\r\nContent-Type: text/markdown\r\n\r\n'
                  '# Charte ZZSC\n\nTexte de test.\r\n--%s--\r\n' % (bnd, bnd)).encode())
    req = urllib.request.Request(B + path, data=b"".join(parts), method="POST",
                                 headers={"Authorization": "Bearer " + token, "Content-Type": "multipart/form-data; boundary=" + bnd})
    try:
        r = urllib.request.urlopen(req, timeout=120)
        return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, e.read()


print("== Organisation de test ==")
ent = {}
for code, parent in [("ZZSC-G", None), ("ZZSC-A", "ZZSC-G"), ("ZZSC-B", "ZZSC-G"), ("ZZSC-C", "ZZSC-G"), ("ZZSC-A1", "ZZSC-A")]:
    s, r = j("POST", "/entites", {"code": code, "nom": code, "code_parent": parent})
    if s == 409:
        r = next(e for e in j("GET", "/entites")[1] if e["code"] == code)
    ent[code] = r["id"]
EA, EB, EC, EA1, EG = ent["ZZSC-A"], ent["ZZSC-B"], ent["ZZSC-C"], ent["ZZSC-A1"], ent["ZZSC-G"]
show("5 entites creees", len(ent) == 5)

users = {}
for key, eid in [("A", EA), ("A1", EA1), ("B", EB), ("N", None)]:
    s, r = j("POST", "/users", {"matricule": "ZZSC-" + key, "nom": "ZZSC" + key, "prenom": "ZZSC-" + key, "entite_id": eid})
    users[key] = r
show("salaries A, A1 (site), B et sans entite", all(isinstance(u, dict) and "id" in u for u in users.values()), users)

assets, asg = {}, {}
for key, eid in [("A", EA), ("B", EB), ("N", None)]:
    s, r = j("POST", "/assets", {"type": "ZZSC type", "marque": "ZZSC", "modele": "M" + key, "numero_serie": "ZZSC-SN-" + key,
                                   "identifiant_interne": "ZZSC-ID-" + key, "entite_id": eid})
    assets[key] = r
for key in ("A", "B"):
    s, r = j("POST", "/assignments", {"user_id": users[key]["id"], "asset_ids": [assets[key]["id"]]})
    asg[key] = r
show("materiel et remises creees", all("id" in a for a in assets.values()) and all("id" in a for a in asg.values()), (assets, asg))

apps = {}
for key, eid in [("A", EA), ("B", EB), ("C", None)]:
    s, r = j("POST", "/applications", {"nom": "ZZSC app " + key, "entite_id": eid})
    apps[key] = r

print("== Comptes et portee ==")
s, r = account("sec_sc_it", "informatique")
show("compte informatique cree : global", s in (200, 201) and r["portee_globale"] is True, r)
s, r = account("sec_sc_it2", "informatique", portee_globale=False, entites=[EA])
show("informatique cloisonne refuse (toujours administrateur)", s == 400, r)
s, r = account("sec_sc_rh0", "rh")
show("RH sans portee a la creation : aucune portee", s in (200, 201) and r["portee_globale"] is False and r["entites"] == [], r)
s, r = account("sec_sc_rhA", "rh", portee_globale=False, entites=[EA])
show("RH limite a l'entite A", s in (200, 201) and r["entites"] == [EA], r)
account("sec_sc_rhB", "rh", portee_globale=False, entites=[EB])
s, r = account("sec_sc_rhG", "rh", portee_globale=True)
show("RH global", r.get("portee_globale") is True, r)
account("sec_sc_lecA", "lecture", portee_globale=False, entites=[EA])
s, r = account("sec_sc_bad", "rh", portee_globale=False, entites=[999999])
show("entite inconnue dans la portee -> 400", s == 400, r)
s, r = account("sec_sc_bad2", "rh", portee_globale=True, entites=[EA])
show("globale + entites -> 400", s == 400, r)

IT, R0, RA, RB, RG, LA = (login(n, PW) for n in ("sec_sc_it", "sec_sc_rh0", "sec_sc_rhA", "sec_sc_rhB", "sec_sc_rhG", "sec_sc_lecA"))
show("connexions de test", all([IT, R0, RA, RB, RG, LA]))
s, me = j("GET", "/auth/me", token=RA)
show("/auth/me : portee effective = A et son site", me["portee"]["entites"] == sorted([EA, EA1]) and not me["portee"]["globale"], me.get("portee"))
s, me = j("GET", "/auth/me", token=IT)
show("/auth/me informatique : globale", me["portee"]["globale"] is True)
s, me = j("GET", "/auth/me", token=R0)
show("/auth/me RH sans portee : vide", me["portee"]["vide"] is True)

print("== Salaries ==")
for who, tok, expect in [("informatique", IT, {"A", "A1", "B", "N"}), ("RH global", RG, {"A", "A1", "B", "N"}),
                         ("RH A", RA, {"A", "A1"}), ("RH B", RB, {"B"}), ("lecture A", LA, {"A", "A1"}), ("RH sans portee", R0, set())]:
    s, rows = j("GET", "/users", token=tok)
    mine = {k for k, u in users.items() if u["id"] in ids_of(rows)}
    show("liste salaries - " + who, s == 200 and mine == expect, sorted(mine))
    if s == 200:
        lignes_test = {k: row for row in rows for k, u in users.items() if row["id"] == u["id"]}
        if who == "lecture A":
            show("derniere activite absente pour lecture", all("derniere_activite" not in row for row in lignes_test.values()))
        else:
            show("derniere activite des seules fiches visibles - " + who,
                 set(lignes_test) == expect and all(
                     "derniere_activite" in row and (row["derniere_activite"] is not None) == (k in asg)
                     for k, row in lignes_test.items()
                 ))
s, r = j("GET", "/users/%d" % users["B"]["id"], token=RA)
show("salarie d'une autre filiale -> 404", s == 404, r)
s, r = j("GET", "/users/%d" % users["N"]["id"], token=RA)
show("salarie sans entite : invisible d'un compte cloisonne", s == 404)
s, r = j("GET", "/users/%d" % users["A1"]["id"], token=RA)
show("salarie du site (sous-entite) visible", s == 200)
s, r = j("GET", "/users?entite_id=%d" % EB, token=RA)
show("filtre entite hors portee : liste vide", s == 200 and r == [])
s, r = j("PUT", "/users/%d" % users["B"]["id"], {"matricule": "ZZSC-B", "nom": "X", "prenom": "X", "entite_id": EB}, token=RA)
show("modifier un salarie hors portee -> 404", s == 404)
s, r = j("PUT", "/users/%d" % users["A"]["id"], {"matricule": "ZZSC-A", "nom": "ZZSCA", "prenom": "ZZSC-A", "entite_id": EB}, token=RA)
show("deplacer un salarie vers une entite hors portee -> 403", s == 403, r)
s, r = j("POST", "/users", {"matricule": "ZZSC-NEW1", "nom": "N", "prenom": "ZZSC-N", "entite_id": EB}, token=RA)
show("creer un salarie hors portee -> 403", s == 403, r)
s, r = j("POST", "/users", {"matricule": "ZZSC-NEW2", "nom": "N", "prenom": "ZZSC-N"}, token=RA)
show("creer un salarie sans entite (compte cloisonne) -> 403", s == 403, r)
s, r = j("POST", "/users", {"matricule": "ZZSC-NEW3", "nom": "N", "prenom": "ZZSC-N", "entite_id": EA1}, token=RA)
show("creer un salarie dans le site -> 201", s == 201, r)
s, r = j("POST", "/users", {"matricule": "ZZSC-NEW4", "nom": "N", "prenom": "ZZSC-N", "entite_id": EA}, token=LA)
show("lecture : ecriture refusee", s == 403)
s, r = j("POST", "/users", {"matricule": "ZZSC-NEW5", "nom": "N", "prenom": "ZZSC-N", "entite_id": EA}, token=R0)
show("RH sans portee : creation refusee", s == 403)
s, r = j("DELETE", "/users/%d" % users["A"]["id"], token=RA)
show("suppression : informatique seulement", s == 403)

print("== Materiel ==")
for who, tok, expect in [("informatique", IT, {"A", "B", "N"}), ("RH A", RA, {"A"}), ("RH B", RB, {"B"}), ("lecture A", LA, {"A"}), ("RH sans portee", R0, set())]:
    s, rows = j("GET", "/assets", token=tok)
    mine = {k for k, a in assets.items() if a["id"] in ids_of(rows)}
    show("liste materiel - " + who, s == 200 and mine == expect, sorted(mine))
s, r = j("GET", "/assets/%d" % assets["B"]["id"], token=RA)
show("materiel d'une autre filiale -> 404", s == 404)
s, r = j("GET", "/assets/%d" % assets["N"]["id"], token=RA)
show("materiel sans entite -> 404", s == 404)

print("== Veille CERT-FR : avis publics, informatique seule quel que soit le perimetre ==")
for who, tok in [("RH A", RA), ("lecture A", LA), ("RH sans portee", R0)]:
    s, r = j("GET", "/correctifs/avis", token=tok)
    show("avis proposes %s : 404" % who, s == 404, s)
    s, r = j("POST", "/correctifs/avis/compteurs-edr", {"references": ["CERTFR-2026-AVI-9999"]}, token=tok)
    show("compteurs EDR avis %s : 404" % who, s == 404, s)
    s, r = j("POST", "/correctifs/avis/CERTFR-2026-AVI-9999/ticket", token=tok)
    show("ticket depuis un avis %s : 404" % who, s == 404, s)

for who, tok in [("RH A", RA), ("lecture A", LA), ("RH sans portee", R0)]:
    for path, body in (("/correctifs/apercu", {"reference": "CERTFR-2026-AVI-0001"}), ("/correctifs", {"reference": "CERTFR-2026-AVI-0001"})):
        s, r = j("POST", path, body, token=tok)
        show("import CERT-FR %s %s : 404" % (path, who), s == 404, s)

print("== Proposition de l'IA : informatique seule quel que soit le perimetre ==")
for who, tok in [("RH A", RA), ("lecture A", LA), ("RH sans portee", R0)]:
    for action, corps in (("appliquer", {"version": 1, "champs": {"criticite": "haute"}}), ("ecarter", {"version": 1}),
                          ("retablir-titre", {"version": 1})):
        s, r = j("POST", "/tickets/1/proposition/%s" % action, corps, token=tok)
        show("proposition %s %s : 404" % (action, who), s == 404, s)

print("== Duplication de materiel (#554) ==")
n_avant = len(j("GET", "/assets")[1])
for who, tok in [("RH A", RA), ("lecture A", LA), ("RH sans portee", R0)]:
    for cible in ("A", "B"):
        s, r = j("POST", "/assets/%d/duplication" % assets[cible]["id"], {"exemplaires": [{"numero_serie": "ZZSC-DUP-" + cible}]}, token=tok)
        show("duplication %s, materiel %s : 404 (le role n'ecrit pas le parc, meme dans son perimetre)" % (who, cible), s == 404, s)
show("aucune duplication refusee n'a cree de materiel", len(j("GET", "/assets")[1]) == n_avant)
s, r = j("POST", "/assets/%d/duplication" % assets["N"]["id"], {"exemplaires": [{"numero_serie": "ZZSC-DUP-N"}]})
show("informatique : duplique un materiel sans entite", s == 201 and j("GET", "/assets/%d" % r["crees"][0]["id"])[1]["entite_id"] is None, r)

print("== Remises et documents ==")
s, rows = j("GET", "/assignments", token=RA)
show("liste remises RH A : seulement A", s == 200 and asg["A"]["id"] in ids_of(rows) and asg["B"]["id"] not in ids_of(rows))
s, rows = j("GET", "/assignments", token=R0)
show("liste remises RH sans portee : vide", s == 200 and rows == [])
s, rows = j("GET", "/assignments?user_id=%d" % users["B"]["id"], token=RA)
show("remises d'un salarie hors portee : vide", s == 200 and rows == [])
for path in ("", "/recap", "/document"):
    s, r = j("GET", "/assignments/%d%s" % (asg["B"]["id"], path), token=RA)
    show("remise hors portee %s -> 404" % (path or "(detail)"), s == 404, s)
s, r = j("GET", "/assignments/%d" % asg["A"]["id"], token=RA)
show("remise dans la portee lisible", s == 200)
s, r = j("POST", "/assignments", {"user_id": users["A"]["id"], "asset_ids": [assets["N"]["id"]]}, token=RA)
show("creer une remise : informatique seulement", s == 403)

print("== Sorties et restitutions ==")
for path in ("/holdings/%d", "/recap/%d"):
    s, r = j("GET", "/lifecycle" + path % users["B"]["id"], token=RA)
    show("lifecycle %s hors portee -> 404" % path[:-3], s == 404)
    s, r = j("GET", "/lifecycle" + path % users["A"]["id"], token=RA)
    show("lifecycle %s dans la portee" % path[:-3], s == 200)
s, r = j("POST", "/lifecycle/depart/%d" % users["B"]["id"], {"date_sortie": "2026-12-31"}, token=RA)
show("declarer le depart hors portee -> 404", s == 404)
s, r = j("POST", "/lifecycle/restituer", {"user_id": users["B"]["id"], "consent": True}, token=RA)
show("restituer hors portee -> 404", s == 404)
s, r = j("POST", "/lifecycle/depart/%d" % users["A1"]["id"], {"date_sortie": "2026-12-31"}, token=RA)
show("declarer le depart dans la portee", s == 200)

print("== Applications et acces ==")
s, rows = j("GET", "/applications", token=RA)
got = ids_of(rows)
show("applications RH A : A et catalogue commun, pas B", apps["A"]["id"] in got and apps["C"]["id"] in got and apps["B"]["id"] not in got)
s, r = j("GET", "/applications/%d" % apps["B"]["id"], token=RA)
show("application d'une autre filiale -> 404", s == 404)
s, r = j("GET", "/applications/%d" % apps["C"]["id"], token=RA)
show("application commune lisible", s == 200)
s, r = j("POST", "/users/%d/applications" % users["A"]["id"], {"application_id": apps["A"]["id"], "acces": True}, token=RA)
show("attribuer un acces dans la portee", s == 201, r)
ua = r.get("id") if isinstance(r, dict) else None
s, r = j("POST", "/users/%d/applications" % users["A"]["id"], {"application_id": apps["B"]["id"], "acces": True}, token=RA)
show("application hors portee -> 404", s == 404)
s, r = j("POST", "/users/%d/applications" % users["B"]["id"], {"application_id": apps["C"]["id"], "acces": True}, token=RA)
show("acces d'un salarie hors portee -> 404", s == 404)
s, r = j("GET", "/users/%d/applications" % users["B"]["id"], token=RA)
show("lecture des acces d'un salarie hors portee -> 404", s == 404)
s, r = j("POST", "/users/%d/applications" % users["B"]["id"], {"application_id": apps["C"]["id"], "acces": True})
ub = r["id"]
s, r = j("DELETE", "/user-applications/%d" % ub, token=RA)
show("supprimer l'acces d'un salarie hors portee -> 404", s == 404)
s, r = j("DELETE", "/user-applications/%d" % ua, token=RA)
show("supprimer un acces dans la portee", s == 204)

print("== Retrait direct depuis Anomalies (#558) : informatique seul, sans restriction de portee ==")
# Anomalie construite comme en production : acces accorde tant que le salarie est encore actif (attribuer refuse
# l'octroi a un salarie deja sorti, BLOQUANT integrite), puis depart sans materiel (cloture immediate, sans restitution).
s, r = j("POST", "/users", {"matricule": "ZZSC-SORTI-B", "nom": "ZZSCSortiB", "prenom": "ZZSC", "entite_id": EB})
u_sorti_b = r["id"]
s, r = j("POST", "/users/%d/applications" % u_sorti_b, {"application_id": apps["B"]["id"], "acces": True})
ua_b = r["id"]
s, r = j("POST", "/lifecycle/depart/%d" % u_sorti_b, {"date_sortie": "2026-01-01"})
show("declarer le depart du salarie de l'anomalie", s == 200, r)
s, r = j("POST", "/lifecycle/depart/%d/cloturer" % u_sorti_b)
show("cloturer le depart sans materiel (salarie sorti)", s == 200, r)
s, r = j("POST", "/revues/anomalies/retirer", {"ids": [ua_b]}, token=RA)
show("retrait depuis Anomalies refuse a rh, meme dans sa propre portee", s == 403, s)
s, r = j("POST", "/users/%d/applications" % users["B"]["id"], {"application_id": apps["B"]["id"], "acces": True})
ua_b_sans_anomalie = r["id"]
s, r = j("POST", "/revues/anomalies/retirer", {"ids": [ua_b_sans_anomalie]})
show("informatique : acces actif sans anomalie refuse (BLOQUANT integrite)",
     s == 200 and r["retires"] == [] and r["refuses"] and r["refuses"][0]["acces_id"] == ua_b_sans_anomalie, r)
s, r = j("POST", "/revues/anomalies/retirer", {"ids": [ua_b]})
show("informatique retire un acces en anomalie d'une filiale hors de toute portee (toujours global)", s == 200 and r["retires"] == [ua_b], r)
s, r = j("POST", "/revues/anomalies/retirer", {"ids": [ua]})
show("identifiant deja supprime -> lot refuse en 404", s == 404, r)

print("== Entites et chartes ==")
s, rows = j("GET", "/entites", token=RA)
show("liste des entites RH A : A et son site", ids_of(rows) == {EA, EA1}, sorted(ids_of(rows)))
s, rows = j("GET", "/entites", token=R0)
show("liste des entites RH sans portee : vide", rows == [])
s, r = j("GET", "/entites/%d" % EB, token=RA)
show("entite hors portee -> 404", s == 404)
s, r = j("POST", "/entites", {"code": "ZZSC-X", "nom": "X"}, token=RA)
show("creer une entite : informatique seulement", s == 403)

pol = {}
for key, eid in [("G", None), ("A", EA), ("B", EB)]:
    fields = {"titre": "ZZSC charte " + key}
    if eid:
        fields["entite_id"] = str(eid)
    s, r = upload("/policies", fields, ADM)
    pol[key] = r
s, rows = j("GET", "/policies", token=RA)
got = ids_of(rows)
show("chartes RH A : globale et A, pas B", pol["G"]["id"] in got and pol["A"]["id"] in got and pol["B"]["id"] not in got)
for suffix in ("/fichier", "/source", "/page/1", "/texte"):
    s, r = j("GET", "/policies/%d%s" % (pol["B"]["id"], suffix), token=RA)
    show("charte d'une autre filiale %s -> 404" % suffix, s == 404, s)
s, r = j("GET", "/policies/%d/fichier" % pol["G"]["id"], token=RA)
show("charte globale lisible", s == 200)
# Texte extrait (lot P5-1) : memes droits que les images ; hors perimetre = meme reponse qu'une charte absente.
s, r = j("GET", "/policies/%d/texte" % pol["G"]["id"], token=RA)
show("texte de la charte globale lisible", s == 200 and r.get("sha256") == pol["G"]["sha256"] and r.get("statut") in ("complet", "absent", "partiel"), s)
s, r = j("GET", "/policies/%d/texte" % pol["A"]["id"], token=RA)
show("texte de la charte de son entite lisible", s == 200, s)
s_hors, r_hors = j("GET", "/policies/%d/texte" % pol["B"]["id"], token=RA)
s_abs, r_abs = j("GET", "/policies/999999/texte", token=RA)
show("texte d'une charte hors perimetre : reponse identique a une charte inexistante", s_hors == s_abs == 404 and r_hors == r_abs, (s_hors, r_hors, r_abs))
s, r = j("GET", "/policies/applicable?entite_id=%d" % EB, token=RA)
show("charte applicable d'une entite hors portee : rien", s == 200 and r is None, r)
s, r = j("GET", "/policies/applicable?entite_id=%d" % EA1, token=RA)
show("charte applicable du site : celle de A (heritage)", s == 200 and r and r["id"] == pol["A"]["id"], r)
s, r = j("POST", "/policies/%d/archiver" % pol["A"]["id"], token=RA)
show("archiver une charte : informatique seulement", s == 403)

print("== Rapports et statistiques ==")
s, r = j("GET", "/reports/holdings?format=json", token=RA)
mats = {x["matricule"] for x in r["rows"]}
show("rapport RH A : seulement ses salaries", "ZZSC-A" in mats and "ZZSC-B" not in mats, sorted(mats))
s, r = j("GET", "/reports/holdings?format=json&entite_id=%d" % EB, token=RA)
show("rapport filtre sur une entite hors portee : vide", r["count"] == 0)
s, r = j("GET", "/reports/holdings?format=json", token=R0)
show("rapport RH sans portee : vide", r["count"] == 0)
s, r = j("GET", "/reports/holdings?format=json", token=IT)
mats = {x["matricule"] for x in r["rows"]}
show("rapport informatique : tout", {"ZZSC-A", "ZZSC-B"} <= mats)
for fmt in ("csv", "xlsx", "pdf"):
    s, r = call("GET", "/reports/holdings?format=" + fmt, token=RA)
    show("export %s RH A sans fuite de l'autre filiale" % fmt, s == 200 and (fmt != "csv" or b"ZZSC-B" not in r), s)
s, r = j("GET", "/stats", token=RA)
show("statistiques RH A : materiel de A seulement", s == 200 and r["actifs_total"] == 1, r.get("actifs_total"))
s, r = j("GET", "/stats", token=R0)
show("statistiques RH sans portee : zero", r["actifs_total"] == 0 and r["taux_equipement"]["salaries_actifs"] == 0)
s, r = j("GET", "/stats", token=IT)
show("statistiques informatique : tout", r["actifs_total"] >= 3)

print("== Compteurs accueil (GET /accueil/compteurs) ==")
# Actifs en retard (A, A1, B, N) + un futur en A, besoins a traiter (A, A1, B, N) + un besoin annule (non compte),
# et salaries prevus / en_depart repartis sur A, A1, B et N pour verifier le cloisonnement de arrivees/departs.
from datetime import timedelta  # noqa: E402
if "/app" not in sys.path:
    sys.path.insert(0, "/app")
from app.docname import jour_local  # noqa: E402
_hier = (jour_local() - timedelta(days=1)).isoformat()
_demain = (jour_local() + timedelta(days=10)).isoformat()
j("POST", "/parametres/categories-besoin", {"nom": "ZZSC PC"})
for _k, _eid in (("A", EA), ("A1", EA1), ("B", EB), ("N", None)):
    j("POST", "/assets", {"type": "ZZSC type", "marque": "ZZSC", "modele": "MR-" + _k, "numero_serie": "ZZSC-SNR-" + _k,
                          "identifiant_interne": "ZZSC-IDR-" + _k, "entite_id": _eid, "echeance_renouvellement": _hier})
j("POST", "/assets", {"type": "ZZSC type", "marque": "ZZSC", "modele": "MA-FUT", "numero_serie": "ZZSC-SN-AFUT",
                      "identifiant_interne": "ZZSC-ID-AFUT", "entite_id": EA, "echeance_renouvellement": _demain})
for _k in ("A", "A1", "B", "N"):
    j("POST", "/besoins", {"user_id": users[_k]["id"], "type": "ZZSC PC"})
_s_ba, _ba = j("POST", "/besoins", {"user_id": users["A"]["id"], "type": "ZZSC PC"})
if _s_ba == 201 and isinstance(_ba, dict) and "id" in _ba:
    j("POST", "/besoins/%d/statut" % _ba["id"], {"statut": "annule"})
for _mk, _st, _eid in (
    ("PA", "prevu", EA),
    ("DA1", "en_depart", EA1),
    ("PB", "prevu", EB),
    ("DB", "en_depart", EB),
    ("DN", "en_depart", None),
):
    j("POST", "/users", {"matricule": "ZZSC-" + _mk, "nom": "ZZSC" + _mk, "prenom": "ZZSC-" + _mk,
                         "entite_id": _eid, "statut": _st})

s_la, c_la = j("GET", "/accueil/compteurs", token=LA)
_, st_la = j("GET", "/stats", token=LA)
show("compteurs lecture A : besoins borne a A + A1 (pas B ni N), retard/arrivees/departs absents",
     s_la == 200 and c_la == {"besoins": 2}
     and "retard" not in c_la and "arrivees" not in c_la and "departs" not in c_la
     and c_la["besoins"] == st_la["besoins_a_traiter"], c_la)
s_ra, c_ra = j("GET", "/accueil/compteurs", token=RA)
# users["A1"] a deja ete passe en_depart en section Sorties, plus DA1 cree ci-dessus -> 2 departs dans A + A1.
show("compteurs RH A : arrivees/departs bornes a A + A1, besoins et retard absents",
     s_ra == 200 and c_ra == {"arrivees": 1, "departs": 2} and "besoins" not in c_ra and "retard" not in c_ra, c_ra)
s_rb, c_rb = j("GET", "/accueil/compteurs", token=RB)
show("compteurs RH B : arrivees/departs bornes a B, besoins et retard absents",
     s_rb == 200 and c_rb == {"arrivees": 1, "departs": 1} and "besoins" not in c_rb and "retard" not in c_rb, c_rb)
s_r0, c_r0 = j("GET", "/accueil/compteurs", token=R0)
show("compteurs RH sans portee : arrivees=0, departs=0, besoins et retard absents",
     s_r0 == 200 and c_r0 == {"arrivees": 0, "departs": 0} and "besoins" not in c_r0 and "retard" not in c_r0, c_r0)
s_rg, c_rg = j("GET", "/accueil/compteurs", token=RG)
_, u_rg = j("GET", "/users", token=RG)
show("compteurs RH global : arrivees/departs globaux, besoins et retard absents",
     s_rg == 200 and set(c_rg.keys()) == {"arrivees", "departs"}
     and c_rg["arrivees"] == sum(1 for u in u_rg if u["statut"] == "prevu")
     and c_rg["departs"] == sum(1 for u in u_rg if u["statut"] == "en_depart")
     and c_rg["arrivees"] >= 2 and c_rg["departs"] >= 3
     and "besoins" not in c_rg and "retard" not in c_rg, c_rg)
s_it, c_it = j("GET", "/accueil/compteurs", token=IT)
_, st_it = j("GET", "/stats", token=IT)
_, rn_it = j("GET", "/renouvellements?horizon_mois=0", token=IT)
show("compteurs informatique : parite exacte avec /stats, /renouvellements et /users",
     s_it == 200 and set(c_it.keys()) == {"besoins", "retard", "arrivees", "departs"}
     and c_it["besoins"] == st_it["besoins_a_traiter"]
     and c_it["retard"] == rn_it["totaux"]["en_retard"]
     and c_it["arrivees"] == c_rg["arrivees"]
     and c_it["departs"] == c_rg["departs"]
     and c_it["besoins"] >= 4 and c_it["retard"] >= 4,
     (c_it, st_it.get("besoins_a_traiter"), rn_it.get("totaux")))

print("== Tableau de bord agrege (GET /accueil) ==")
for _who, _tok, _cles_c, _avec_sortis in (
    ("lecture A", LA, {"besoins", "anomalies"}, False),
    ("RH A", RA, {"arrivees", "departs", "anomalies"}, True),
    ("RH B", RB, {"arrivees", "departs", "anomalies"}, True),
    ("RH sans portee", R0, {"arrivees", "departs", "anomalies"}, True),
    ("RH global", RG, {"arrivees", "departs", "anomalies"}, True),
    ("informatique", IT, {"besoins", "retard", "arrivees", "departs", "anomalies"}, True),
):
    _s_ac, _ac = j("GET", "/accueil", token=_tok)
    _, _us = j("GET", "/users", token=_tok)
    _, _as = j("GET", "/assets", token=_tok)
    _exp_u = {"total": len(_us), "en_depart": sum(1 for u in _us if u["statut"] == "en_depart")}
    _exp_prev = sum(1 for u in _us if u["statut"] == "prevu")
    _exp_a = {
        "total": len(_as),
        "affecte": sum(1 for a in _as if a["statut"] == "affecte"),
        "stock": sum(1 for a in _as if a["statut"] == "stock"),
    }
    _ok_mouv = True
    if "arrivees" in _cles_c:
        _ok_mouv = (_ac["compteurs"].get("arrivees") == _exp_prev and _ac["compteurs"].get("departs") == _exp_u["en_depart"])
    _ok_base = (
        _s_ac == 200
        and isinstance(_ac, dict)
        and set(_ac.keys()) == {"utilisateurs", "actifs", "compteurs", "departs"}
        and _ac["utilisateurs"] == _exp_u
        and _ac["actifs"] == _exp_a
        and set(_ac["compteurs"].keys()) == _cles_c
        and _ok_mouv
        and _ac["departs"]["en_depart_total"] == _exp_u["en_depart"]
    )
    if _avec_sortis:
        _ok_dep = "sortis_recents" in _ac["departs"] and "sortis_recents_total" in _ac["departs"]
    else:
        _ok_dep = (
            "sortis_recents" not in _ac["departs"]
            and "sortis_recents_total" not in _ac["departs"]
            and all("date_sortie" not in u for u in _ac["departs"]["en_depart"])
        )
    show("accueil %s : parite exacte avec /users et /assets dans la portee et minimisation par role" % _who,
         _ok_base and _ok_dep, (_ac, _exp_u, _exp_a))
_, _ac_a = j("GET", "/accueil", token=RA)
_, _ac_b = j("GET", "/accueil", token=RB)
_, _ac_0 = j("GET", "/accueil", token=R0)
show("accueil RH sans portee : 0 utilisateur, 0 actif, 0 anomalie, aucune fuite par soustraction",
     _ac_0["utilisateurs"] == {"total": 0, "en_depart": 0}
     and _ac_0["actifs"] == {"total": 0, "affecte": 0, "stock": 0}
     and _ac_0["compteurs"] == {"arrivees": 0, "departs": 0, "anomalies": 0}
     and _ac_a["utilisateurs"]["total"] >= 2
     and _ac_b["utilisateurs"]["total"] >= 1,
     (_ac_0, _ac_a["utilisateurs"], _ac_b["utilisateurs"]))

print("== Pages reservees ==")
for path in ("/auth/accounts", "/audit", "/rgpd/retention", "/rgpd/purge-audit/etat", "/parametres/types", "/parametres/categories-besoin", "/storage/status", "/import/specs", "/auth/sso/admin/etat"):
    for who, tok in (("RH A", RA), ("lecture", LA), ("RH global", RG)):
        s, r = j("GET", path, token=tok)
        show("%s reservee a l'informatique (%s)" % (path, who), s in (403, 404), s)

print("== Changement de portee a chaud ==")
acc_a = next(a for a in j("GET", "/auth/accounts")[1] if a["username"] == "sec_sc_rha")
s, r = j("GET", "/users/%d" % users["B"]["id"], token=RA)
show("avant : salarie B invisible", s == 404)
s, r = j("PUT", "/auth/accounts/%d" % acc_a["id"], {"entites": [EA, EB]})
show("portee etendue a A et B", s == 200 and r["entites"] == [EA, EB], r)
s, r = j("GET", "/users/%d" % users["B"]["id"], token=RA)
show("apres : effet immediat", s == 200)
s, r = j("PUT", "/auth/accounts/%d" % acc_a["id"], {"portee_globale": True})
RA = login("sec_sc_rhA", PW)
s, r = j("GET", "/users/%d" % users["N"]["id"], token=RA)
show("passage en global : salarie sans entite visible", s == 200)
j("PUT", "/auth/accounts/%d" % acc_a["id"], {"portee_globale": False, "entites": [EA]})
s, r = j("PUT", "/auth/accounts/%d" % acc_a["id"], {"role": "informatique"})
show("promotion informatique : devient global", s == 200 and r["portee_globale"] is True and r["entites"] == [], r)
s, r = j("PUT", "/auth/accounts/%d" % acc_a["id"], {"role": "rh"})
show("retrogradation RH : repart sans portee", s == 200 and r["portee_globale"] is False and r["entites"] == [], r)
RA = login("sec_sc_rhA", PW)
s, rows = j("GET", "/users", token=RA)
show("apres retrogradation : ne voit rien", s == 200 and not (ids_of(rows) & {u["id"] for u in users.values()}))

print("== Inventaire des routes ==")
sys.path.insert(0, "/app")
from fastapi import APIRouter, Depends, FastAPI  # noqa: E402
from fastapi.routing import iter_route_contexts  # noqa: E402
from app.main import app  # noqa: E402

DATA = ("/users", "/assets", "/assignments", "/lifecycle", "/user-applications", "/applications", "/entites", "/policies",
        "/reports", "/stats", "/besoins", "/palette", "/arrivee", "/accueil")
# Referentiels globaux (listes de parametrage sans entite ni donnee personnelle), identiques pour toutes les entites :
# - /assets/catalogue/types et /users/catalogue/services : types de materiel et services des salaries ;
# - /besoins/categories et /besoins/choix : categories de besoin (et leurs gammes) gerees par l'informatique, sans entite.
# Les suggestions de marques et de modeles (/assets/catalogue/marques et /modeles) sont deduites du materiel saisi, avec leur
# nombre d'usages : elles sont filtrees par perimetre et restent dans l'inventaire.
REFERENTIELS_GLOBAUX = ("/assets/catalogue/types", "/users/catalogue/services", "/besoins/categories", "/besoins/choix")
# Garde-fous : sous ces nombres, l'inventaire ne voit plus les routes (ex. changement de FastAPI) et passerait a vide,
# comme avant le passage a iter_route_contexts (0 route vue).
INVENTAIRE_MINIMUM = 150
LECTURES_MINIMUM = 25


def dependances(route):
    """Noms de toutes les dependances d'une route, dependances imbriquees comprises."""
    names, stack = [], list(route.dependant.dependencies)
    while stack:
        d = stack.pop()
        names.append(getattr(d.call, "__name__", ""))
        stack.extend(d.dependencies)
    return names


def lectures_de_donnees(application):
    """(routes inventoriees, routes GET de donnees, routes GET de donnees sans scope_dep).

    Depuis FastAPI 0.163, app.routes ne contient plus que les routes de premier niveau et des routeurs inclus emballes :
    iter_route_contexts les deplie (meme methode que tests/api_couverture_check.py).
    """
    contextes = list(iter_route_contexts(application.routes))
    lectures, sans_portee = [], []
    for contexte in contextes:
        path, route = contexte.path, contexte.route
        if not hasattr(route, "dependant") or "GET" not in (contexte.methods or ()):
            continue
        if not path.startswith(DATA) or path in REFERENTIELS_GLOBAUX:
            continue
        lectures.append(path)
        if "scope_dep" not in dependances(route):
            sans_portee.append(path)
    return contextes, lectures, sans_portee


def scope_dep():
    """Homonyme de app.scope.scope_dep pour l'application fictive (la detection se fait par le nom)."""


def _auto_test_inventaire():
    fictive = FastAPI()
    routeur = APIRouter(prefix="/users")
    routeur.add_api_route("/filtree", lambda s=Depends(scope_dep): None, methods=["GET"])
    routeur.add_api_route("/ouverte", lambda: None, methods=["GET"])
    routeur.add_api_route("/catalogue/services", lambda: None, methods=["GET"])
    routeur.add_api_route("/catalogue/marques", lambda: None, methods=["GET"])
    fictive.include_router(routeur)
    fictive.add_api_route("/besoins/choix", lambda: None, methods=["GET"])
    fictive.add_api_route("/hors-donnees", lambda: None, methods=["GET"])
    _, lectures, sans_portee = lectures_de_donnees(fictive)
    show("inventaire : routes des routeurs inclus relevees, route ouverte detectee, referentiels ecartes",
         sorted(lectures) == ["/users/catalogue/marques", "/users/filtree", "/users/ouverte"]
         and sorted(sans_portee) == ["/users/catalogue/marques", "/users/ouverte"],
         (lectures, sans_portee))


_auto_test_inventaire()
inventaire, lectures, unscoped = lectures_de_donnees(app)
show("inventaire : au moins %d routes vues (%d)" % (INVENTAIRE_MINIMUM, len(inventaire)), len(inventaire) >= INVENTAIRE_MINIMUM)
show("inventaire : au moins %d lectures de donnees vues (%d)" % (LECTURES_MINIMUM, len(lectures)), len(lectures) >= LECTURES_MINIMUM)
show("toute route de lecture de donnees passe par le filtre de portee (%d routes)" % len(lectures), not unscoped, unscoped[:6])

# Cloisonnement /v1/preparations-signature et /assignments/preparations (#745) :
# un jeton EA ou un informaticien limite a EA ne voit pas une preparation sur EB (404 et absente de la liste)
import datetime as _dt745
from types import SimpleNamespace as _NS745
from fastapi import HTTPException as _HTTPExc745  # noqa: E402
from sqlmodel import Session as _Session745  # noqa: E402
from app import preparations_service as _prep_svc745  # noqa: E402
from app.db import engine as _engine745  # noqa: E402
from app.models import Account as _Account745, PreparationActif as _PrepActif745, PreparationMouvement as _PrepMvt745, Role as _Role745, User as _User745  # noqa: E402
from app.routers import assignments as _asg_router745  # noqa: E402
from app.scope import GLOBAL as _GLOBAL745, expand_scope as _expand_scope745  # noqa: E402

_exp745 = (_dt745.date.today() + _dt745.timedelta(days=2)).isoformat()
s_tg, r_tg = j("POST", "/integrations/tokens", {
    "nom": "ZZSC-745-GLOBAL", "droits": ["remises_lecture"], "portee_globale": True, "expire_le": _exp745,
})
s_ta, r_ta = j("POST", "/integrations/tokens", {
    "nom": "ZZSC-745-EA", "droits": ["remises_lecture"], "portee_globale": False, "entites": [EA], "expire_le": _exp745,
})
if s_tg in (200, 201) and s_ta in (200, 201):
    _prep_eb_id = None
    try:
        with _Session745(_engine745) as _s745:
            _ub = _s745.get(_User745, users["B"]["id"])
            _prep_eb = _prep_svc745.creer_preparation_restitution(
                _s745, _GLOBAL745, _ub, asset_ids=[assets["B"]["id"]], note="ZZSC-745-EB", cree_par="sec_sc_it",
            )
            _s745.commit()
            _prep_eb_id = _prep_eb.id
            _ea_scope = _expand_scope745(_s745, {EA})

        _tok_a = r_ta["jeton"]
        s_404, _ = j("GET", "/v1/preparations-signature/999999", token=_tok_a)
        show("/v1/preparations-signature/{id} inexistant -> 404", s_404 == 404, s_404)
        s_eb_404, _ = j("GET", f"/v1/preparations-signature/{_prep_eb_id}", token=_tok_a)
        show("/v1/preparations-signature/{id} sur EB vu avec jeton EA -> 404", s_eb_404 == 404, s_eb_404)
        s_lst_a, r_lst_a = j("GET", "/v1/preparations-signature", token=_tok_a)
        show("/v1/preparations-signature scoped EA -> 200 et preparation EB absente",
             s_lst_a == 200 and isinstance(r_lst_a, list) and all(p["id"] != _prep_eb_id for p in r_lst_a),
             (s_lst_a, [p["id"] for p in (r_lst_a if isinstance(r_lst_a, list) else [])]))

        with _Session745(_engine745) as _s745:
            _acc_it = _Account745(id=999999, username="sec_sc_it", role=_Role745.informatique, password_hash="x")
            _rows_ea = _asg_router745.list_preparations(session=_s745, scope=_ea_scope)
            show("/assignments/preparations informaticien limite EA : preparation EB absente",
                 all(p["id"] != _prep_eb_id for p in _rows_ea), [p["id"] for p in _rows_ea])
            for _label, _fn in [
                ("GET /assignments/preparations/{id}", lambda: _asg_router745.get_preparation(_prep_eb_id, session=_s745, scope=_ea_scope)),
                ("POST /assignments/preparations/{id}/annuler", lambda: _asg_router745.annuler_preparation(_prep_eb_id, session=_s745, account=_acc_it, scope=_ea_scope)),
                ("POST /assignments/preparations/{id}/signer", lambda: _asg_router745.signer_preparation(
                    _prep_eb_id, _asg_router745.SignerPreparationRequest(consent=True),
                    _NS745(headers={}, client=_NS745(host="127.0.0.1")), session=_s745, account=_acc_it, scope=_ea_scope,
                )),
            ]:
                _code745 = None
                try:
                    _fn()
                except _HTTPExc745 as _exc745:
                    _code745 = _exc745.status_code
                show(f"{_label} EB avec informaticien limite EA -> 404", _code745 == 404, _code745)
    finally:
        if _prep_eb_id is not None:
            with _Session745(_engine745) as _s745:
                for _pa in _s745.query(_PrepActif745).filter(_PrepActif745.preparation_id == _prep_eb_id).all():
                    _s745.delete(_pa)
                _pm = _s745.get(_PrepMvt745, _prep_eb_id)
                if _pm is not None:
                    _s745.delete(_pm)
                _s745.commit()
        j("POST", "/integrations/tokens/%d/revoquer" % r_tg["id"])
        j("POST", "/integrations/tokens/%d/revoquer" % r_ta["id"])

print("")
print("ECHECS: %d" % fails)
sys.exit(1 if fails else 0)
