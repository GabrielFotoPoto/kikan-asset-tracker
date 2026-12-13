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

"""Palette Ctrl K (POST /palette) : pages et actions filtrees par role, etancheite de la portee par entite de la
recherche et forme de la reponse. Le terme cherche voyage dans le corps de la requete, jamais dans l'URL.

Usage :
  docker exec -i -e TEST_ADMIN_USER=admin -e TEST_ADMIN_PASSWORD=... kikan-api python - < tests/search_check.py

Organisation de test : un groupe ZZSR-G avec deux filiales (A, B) et un site sous A. Cree des donnees ZZSR et des
comptes sec_sr* (nettoyage : tests/cleanup_test_data.sql). Code de sortie 1 si un test echoue. ASCII uniquement.
"""
import json
import os
import sys
import urllib.error
import urllib.request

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


def account(name, role, **scope):
    body = {"username": name, "password": PW, "role": role, **scope}
    s, r = j("POST", "/auth/accounts", body)
    if s == 409:
        accs = j("GET", "/auth/accounts")[1]
        acc = next(a for a in accs if a["username"] == name.lower())
        s, r = j("PUT", "/auth/accounts/%d" % acc["id"], {"actif": True, "role": role, "password": PW, **scope})
    return s, r


def palette(q, token, **params):
    return j("POST", "/palette", {"q": q, **params}, token=token)


def search(q, token, **params):
    """Partie recherche de la palette : (statut, resultats) ; le corps d'erreur tel quel si le statut n'est pas 200."""
    s, r = palette(q, token, **params)
    return s, (r["resultats"] if s == 200 else r)


def cles(r, groupe):
    return {e["cle"] for e in r.get(groupe, [])} if isinstance(r, dict) else set()


def seen(rows, wanted):
    """Cles (A, A1, B, N) des elements de test presents dans `rows`."""
    ids = {r["id"] for r in rows}
    return {k for k, v in wanted.items() if v["id"] in ids}


print("== Organisation de test ==")
ent = {}
for code, parent in [("ZZSR-G", None), ("ZZSR-A", "ZZSR-G"), ("ZZSR-B", "ZZSR-G"), ("ZZSR-A1", "ZZSR-A")]:
    s, r = j("POST", "/entites", {"code": code, "nom": code, "code_parent": parent})
    if s == 409:
        r = next(e for e in j("GET", "/entites")[1] if e["code"] == code)
    ent[code] = r["id"]
EA, EB, EA1 = ent["ZZSR-A"], ent["ZZSR-B"], ent["ZZSR-A1"]
show("4 entites creees", len(ent) == 4)

assets, users = {}, {}
for key, eid in [("A", EA), ("A1", EA1), ("B", EB), ("N", None)]:
    s, r = j("POST", "/assets", {"type": "ZZSR type", "marque": "ZZSR Marqu" + chr(233), "modele": "Mod" + key,
                                   "numero_serie": "ZZSR-SN-" + key, "identifiant_interne": "ZZSR-ID-" + key,
                                   "notes": "ZZSR note confidentielle", "entite_id": eid})
    assets[key] = r
show("4 actifs crees (A, site A1, B, sans entite)", all(isinstance(a, dict) and "id" in a for a in assets.values()), assets)
for key, eid in [("A", EA), ("B", EB), ("N", None)]:
    s, r = j("POST", "/users", {"matricule": "ZZSR-U" + key, "nom": "ZZSRNom" + key, "prenom": "Zoe", "email": "zzsr.%s@exemple.test" % key.lower(),
                                  "entite_id": eid})
    users[key] = r
show("3 salaries crees (A, B, sans entite)", all(isinstance(u, dict) and "id" in u for u in users.values()), users)

print("== Comptes ==")
account("sec_sr_it", "informatique")
account("sec_sr_rh0", "rh")
s, r = account("sec_sr_rhA", "rh", portee_globale=False, entites=[EA])
RHA_ID = r.get("id")
account("sec_sr_rhB", "rh", portee_globale=False, entites=[EB])
account("sec_sr_lecA", "lecture", portee_globale=False, entites=[EA])
IT, R0, RA, RB, LA = (login(n, PW) for n in ("sec_sr_it", "sec_sr_rh0", "sec_sr_rhA", "sec_sr_rhB", "sec_sr_lecA"))
show("connexions de test", all([IT, R0, RA, RB, LA]))

print("== Acces et validation ==")
s, b = call("POST", "/palette", {"q": "zzsr"})
show("sans jeton : refuse", s in (401, 403), s)
s, b = call("GET", "/palette?q=zzsr", token=IT)
show("GET refuse (405) : le terme ne passe jamais dans l'URL", s == 405, s)
s, r = palette("zzsr", IT, champ_inconnu=1)
show("champ inconnu dans le corps : 422", s == 422, s)
s, r = search("z", IT)
show("moins de 2 caracteres : resultat vide", s == 200 and r["materiel"] == [] and r["utilisateurs"] == [] and r["total_materiel"] == 0, r)
s, r = search("", IT)
show("requete vide : resultat vide", s == 200 and r["materiel"] == [] and r["utilisateurs"] == [])
s, r = search("  ", IT)
show("espaces seuls : resultat vide", s == 200 and r["materiel"] == [])
s, r = search("x" * 81, IT)
show("requete de plus de 80 caracteres : 422", s == 422, s)
s, r = search("zzsr", IT, limit=11)
show("limit au-dela de 10 : 422", s == 422, s)
s, r = search("zzsr", IT, limit=0)
show("limit a 0 : 422", s == 422, s)
s, r = search("%' OR 1=1 --", IT)
show("caracteres SQL : traites comme du texte, aucun resultat", s == 200 and r["materiel"] == [] and r["utilisateurs"] == [], r)

print("== Pages et actions filtrees par role ==")
RESERVEES_IT = {"action-ticket", "action-materiel", "action-remise", "action-import", "page-tickets", "page-parametres",
                "page-comptes", "page-import", "page-journal", "page-rgpd", "page-sauvegarde", "page-renouvellements"}
s, r = palette("", IT)
show("informatique : actions et pages d'administration proposees",
     s == 200 and {"action-ticket", "action-import"} <= cles(r, "actions") and "tickets" in r["resultats"], sorted(cles(r, "actions")))
for who, tok in [("RH globale", R0), ("RH A", RA)]:
    s, r = palette("", tok)
    show(who + " : aucune action ni page reservee a l'informatique",
         s == 200 and not (cles(r, "actions") | cles(r, "pages")) & RESERVEES_IT and cles(r, "actions") == {"action-salarie", "action-depart"},
         sorted(cles(r, "actions")))
    show(who + " : pas de groupe tickets dans la recherche", s == 200 and "tickets" not in r["resultats"])
s, r = palette("import", RA)
show("RH : chercher une action reservee ne la fait pas apparaitre", s == 200 and not cles(r, "actions") and not cles(r, "pages"), r)
s, r = palette("", LA)
show("lecture : aucune action", s == 200 and r["actions"] == [] and "page-materiel" in cles(r, "pages"), sorted(cles(r, "actions")))
s, r = palette("parametrage", IT)
show("filtre des pages : casse et accents ignores", s == 200 and cles(r, "pages") == {"page-parametres"}, sorted(cles(r, "pages")))
s, r = palette("", IT)
show("entree : ni roles ni synonymes", s == 200 and all(set(e) == {"cle", "libelle", "vers", "section"} for e in r["pages"] + r["actions"]))

print("== Compte global (informatique) ==")
s, r = search("zzsr-sn", IT)
show("voit les 4 actifs, dont celui sans entite", s == 200 and seen(r["materiel"], assets) == {"A", "A1", "B", "N"} and r["total_materiel"] >= 4, r.get("total_materiel"))
s, r = search("MARQUE zzsr", IT)
show("casse et accents ignores, tous les termes exiges", s == 200 and seen(r["materiel"], assets) == {"A", "A1", "B", "N"}, r.get("total_materiel"))
s, r = search("zzsr marque modb", IT)
show("un terme qui ne correspond pas exclut l'actif", s == 200 and seen(r["materiel"], assets) == {"B"}, seen(r["materiel"], assets))
s, r = search("zzsrnom", IT)
show("voit les 3 salaries", s == 200 and seen(r["utilisateurs"], users) == {"A", "B", "N"}, r.get("total_utilisateurs"))
s, r = search("zzsr-sn", IT, limit=2)
show("limit borne la liste, le total reste complet", s == 200 and len(r["materiel"]) == 2 and r["total_materiel"] >= 4, (len(r.get("materiel", [])), r.get("total_materiel")))

print("== Portee par entite ==")
for who, tok, expect_assets, expect_users in [("RH A", RA, {"A", "A1"}, {"A"}), ("RH B", RB, {"B"}, {"B"}),
                                              ("lecture A", LA, {"A", "A1"}, {"A"}), ("RH sans portee", R0, set(), set())]:
    s, r = search("zzsr", tok)
    show("actifs - " + who, s == 200 and seen(r["materiel"], assets) == expect_assets, sorted(seen(r.get("materiel", []), assets)))
    show("salaries - " + who, s == 200 and seen(r["utilisateurs"], users) == expect_users, sorted(seen(r.get("utilisateurs", []), users)))
s, r = search("zzsr", RA)
show("RH A : les totaux ne revelent pas les elements hors portee",
     s == 200 and r["total_materiel"] == 2 and r["total_utilisateurs"] == 1, (r.get("total_materiel"), r.get("total_utilisateurs")))
s, r = search("zzsr", R0)
show("RH sans portee : totaux a zero", s == 200 and r["total_materiel"] == 0 and r["total_utilisateurs"] == 0, r)
s, r = search("zzsr-sn-b", RA)
show("recherche exacte d'un actif hors portee : introuvable", s == 200 and r["materiel"] == [] and r["total_materiel"] == 0, r)
s, r = search("zzsr-sn-n", RA)
show("actif sans entite : invisible d'un compte cloisonne", s == 200 and r["materiel"] == [])

print("== Forme de la reponse ==")
s, r = search("zzsr-sn-a", IT)
item = next((a for a in r["materiel"] if a["id"] == assets["A"]["id"]), {})
show("actif : seulement les champs deja visibles dans les listes",
     set(item) == {"id", "type", "marque", "modele", "numero_serie", "identifiant_interne", "statut"}, sorted(item))
s, r = search("zzsrnoma", IT)
item = next((u for u in r["utilisateurs"] if u["id"] == users["A"]["id"]), {})
show("salarie : ni e-mail ni autre donnee personnelle", set(item) == {"id", "nom", "prenom", "matricule", "statut"}, sorted(item))
s, r = search("confidentielle", IT)
show("les notes ne sont pas indexees", s == 200 and r["materiel"] == [], r.get("materiel"))
s, r = search("zzsr.a@exemple", IT)
show("l'e-mail n'est pas indexe", s == 200 and r["utilisateurs"] == [], r.get("utilisateurs"))

print("== Effet immediat d'un changement de portee ==")
if RHA_ID:
    s, r = j("PUT", "/auth/accounts/%d" % RHA_ID, {"entites": [EB]})
    s, r = search("zzsr-sn", RA)
    show("portee deplacee de A vers B : la recherche suit", s == 200 and seen(r["materiel"], assets) == {"B"}, sorted(seen(r.get("materiel", []), assets)))
    j("PUT", "/auth/accounts/%d" % RHA_ID, {"entites": [EA]})
    s, r = search("zzsr-sn", RA)
    show("portee remise sur A", s == 200 and seen(r["materiel"], assets) == {"A", "A1"}, sorted(seen(r.get("materiel", []), assets)))
else:
    show("compte RH A recupere", False)

print("== Recherche pour choisir (groupes) : formulaire de ticket ==")
s, r = palette("zzsrnom", IT, groupes=["utilisateurs"], limit=10)
res = r.get("resultats", {}) if s == 200 else {}
show("groupes=[utilisateurs] : seul ce groupe, sans tickets, pages ni actions",
     s == 200 and set(r) == {"resultats"} and set(res) == {"utilisateurs"}, r if s != 200 else sorted(res))
show("utilisateurs : les 3 salaries de test, seulement id, nom, prenom et matricule",
     seen(res.get("utilisateurs", []), users) == {"A", "B", "N"}
     and all(set(u) == {"id", "nom", "prenom", "matricule"} for u in res.get("utilisateurs", [])), res)
s, r = palette("zzsr-sn", IT, groupes=["materiel"], limit=10)
res = r.get("resultats", {}) if s == 200 else {}
show("groupes=[materiel] : actifs sans statut ni autre champ",
     s == 200 and set(res) == {"materiel"} and seen(res["materiel"], assets) == {"A", "A1", "B", "N"}
     and all(set(a) == {"id", "type", "marque", "modele", "numero_serie", "identifiant_interne"} for a in res["materiel"]), r)
s, r = palette("zzsr", IT, groupes=["utilisateurs", "materiel"])
show("deux groupes demandes : les deux, jamais de tickets",
     s == 200 and set(r["resultats"]) == {"utilisateurs", "materiel"}, r if s != 200 else sorted(r["resultats"]))
s, r = palette("z", IT, groupes=["utilisateurs"])
show("un seul caractere : groupe vide", s == 200 and r["resultats"] == {"utilisateurs": []}, r)
s, r = palette("zzsr", IT, groupes=["utilisateurs"], limit=1)
show("limit borne la liste", s == 200 and len(r["resultats"]["utilisateurs"]) == 1, r)
for valeur in (["tickets"], ["utilisateurs", "inconnu"], [], "utilisateurs"):
    s, r = palette("zzsr", IT, groupes=valeur)
    show("groupes invalide %r : 422" % (valeur,), s == 422, s)
s, r_sans = palette("zzsrnom", IT)
show("sans groupes : forme actuelle (pages, actions, tickets, totaux)",
     s == 200 and {"pages", "actions", "resultats"} <= set(r_sans)
     and {"materiel", "utilisateurs", "tickets", "total_utilisateurs"} <= set(r_sans["resultats"]), sorted(r_sans))
for who, tok, attendu in [("RH A", RA, {"A"}), ("RH B", RB, {"B"}), ("lecture A", LA, {"A"})]:
    s, r = palette("zzsr", tok, groupes=["utilisateurs", "materiel"])
    res = r.get("resultats", {}) if s == 200 else {}
    show("portee - " + who + " : salaries de son entite seulement, jamais ceux d'une autre",
         s == 200 and seen(res.get("utilisateurs", []), users) == attendu, r if s != 200 else sorted(seen(res["utilisateurs"], users)))
s, r = palette("zzsr", RA, groupes=["materiel"])
show("portee - RH A : aucun actif de l'entite B ni sans entite",
     s == 200 and seen(r["resultats"]["materiel"], assets) == {"A", "A1"}, r if s != 200 else sorted(seen(r["resultats"]["materiel"], assets)))
s, r = palette("zzsrnom", R0, groupes=["utilisateurs"])
show("portee - RH sans portee : aucune suggestion", s == 200 and r["resultats"]["utilisateurs"] == [], r)

print("== Creation de ticket : un salarie hors portee reste refuse ==")
body = {"nature_code": "panne_materiel", "titre": "ZZSR ticket hors portee", "user_id": users["B"]["id"]}
s, r = j("POST", "/tickets", body, token=RA)
show("compte RH limite a l'entite A : POST /tickets refuse (403), meme avec un salarie de B", s == 403, s)
s, r = j("POST", "/tickets", body, token=LA)
show("compte lecture limite a l'entite A : POST /tickets refuse (403)", s == 403, s)
s, r = j("POST", "/tickets", {**body, "user_id": 999999}, token=RA)
show("meme refus pour un salarie inexistant (rien ne revele son existence)", s == 403, s)

print("== Journal d'audit : la recherche est une lecture, les refus restent traces ==")
s, log = j("GET", "/audit?limit=300", token=IT)
log = log if isinstance(log, list) else (log or {}).get("items", [])
lignes = [x for x in log if x.get("action") == "POST /palette"]
show("aucune ligne POST /palette pour une recherche aboutie (200)", s == 200 and not [x for x in lignes if x.get("status") == 200], lignes[:3])
# Refus du portail salarie : 404 trace sous l'acteur pseudonyme dem-<id> (un refus sans jeton est plafonne par acteur anonyme).
s, cpt = j("POST", "/users/%d/compte-demandeur" % users["A"]["id"], {"mode": "mot_de_passe"}, token=IT)
show("compte portail fictif cree", s == 201 and isinstance(cpt, dict) and cpt.get("username"), s)
if s == 201:
    s, lg = j("POST", "/auth/login", {"username": cpt["username"], "password": cpt["mot_de_passe_provisoire"]})
    # 403 : mot de passe provisoire non change (seul cas de 403 sur /palette : require_roles_or_404 repond 404 hors droits, auth.py:655-664).
    s, _ = palette("zzsr", lg["access_token"])
    show("mot de passe provisoire : POST /palette refuse (403)", s == 403, s)
    s, ch = j("POST", "/auth/change-password", {"old_password": cpt["mot_de_passe_provisoire"], "new_password": "Zzsr-Portail-2026!"},
              token=lg["access_token"])
    s, _ = palette("zzsr", ch["access_token"])
    show("demandeur : POST /palette refuse (404)", s == 404, s)
    s, log = j("GET", "/audit?limit=300", token=IT)
    log = log if isinstance(log, list) else (log or {}).get("items", [])
    refus_404 = [x for x in log if x.get("action") == "POST /palette" and x.get("status") == 404 and str(x.get("actor")).startswith("dem-")]
    show("ce refus reste trace au journal (POST /palette, 404, acteur dem-<id>)", bool(refus_404))
    acteur_dem = refus_404[0]["actor"] if refus_404 else None  # meme compte fictif pour les refus 403 et 401 ci-dessous
    # 401 : jeton revoque par la deconnexion, acteur dem-<id> (un compte neuf, donc hors du plafond des refus anonymes).
    s, _ = j("POST", "/auth/logout", token=ch["access_token"])
    s, _ = palette("zzsr", ch["access_token"])
    show("jeton revoque : POST /palette refuse (401)", s == 401, s)
    s, log = j("GET", "/audit?limit=300", token=IT)
    log = log if isinstance(log, list) else (log or {}).get("items", [])
    show("le refus 401 reste trace (POST /palette, 401, meme acteur dem-<id>)",
         any(x.get("action") == "POST /palette" and x.get("status") == 401 and x.get("actor") == acteur_dem for x in log))
    show("le refus 403 reste trace (POST /palette, 403, meme acteur dem-<id>)",
         any(x.get("action") == "POST /palette" and x.get("status") == 403 and x.get("actor") == acteur_dem for x in log))

# Ecriture reussie : toujours tracee (seule la recherche est une lecture).
def lire_journal(limit=300):
    _, journal = j("GET", "/audit?limit=%d" % limit, token=IT)
    return journal if isinstance(journal, list) else (journal or {}).get("items", [])

# Repere : plus grand id du journal avant l'appel. Seule une entree posterieure prouve que CET appel est trace.
repere = max([x.get("id") or 0 for x in lire_journal()] or [0])
s, tk = j("POST", "/tickets", {"nature_code": "panne_materiel", "titre": "ZZSR ticket audit", "user_id": users["A"]["id"]}, token=IT)
show("POST /tickets par le compte informatique (201)", s == 201, s)
show("cette ecriture reussie reste tracee (POST /tickets, 201, entree posterieure au repere)",
     any(x.get("action") == "POST /tickets" and x.get("status") == 201 and (x.get("id") or 0) > repere for x in lire_journal()))

print("")
print("ECHECS: %d" % fails)
sys.exit(1 if fails else 0)
