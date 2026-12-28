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

"""Acces applicatifs et report d'echeance par l'API /v1 (lot 0d-5) : catalogue des applications, acces d'un salarie (lecture
tracee, attribution, modification, retrait) et report de l'echeance de renouvellement d'un materiel, avec des jetons outil
puis des jetons assistant (confirmation prouvee, regles du role de la personne).

Usage :
  docker exec -i -e TEST_ADMIN_USER=admin -e TEST_ADMIN_PASSWORD=... kikan-api python - < tests/acces_echeance_v1_check.py

Cas fonctionnels (catalogue, liste des acces, attribution, inchange, modification, retrait, report), droits (chaque droit seul
n'ouvre que lui-meme ; jeton outil : ecritures refusees, 403 ; assistant rh : acces oui, echeance non), perimetre (404
identique a inexistant), etat (409 : materiel rendu, meme echeance ; 422 : echeance passee ou au-dela de 5 ans),
interface inchangee (meme service que /v1, pas de doublon sous ecritures simultanees), confirmation (carte, clic, clic d'un
autre compte, second clic, situation changee avant le clic, ecriture concurrente tenue par un second fil, remplacement par
objet metier, droit retire), purge RGPD (404, lignes et liens effaces), audit (compte delegant, delegation, IP ; ni nom ni
motif). Cree des entites ZZAE*, des comptes sec_ae_*, des jetons ZZAE* (source zzae), des applications ZZAE, du materiel ZZAE
et des salaries ZZAE (nettoyage : tests/cleanup_test_data.sql). Donnees fictives seulement. Code de sortie 1 si un test
echoue. Ce fichier reste en ASCII.
"""
import json
import os
import sys
import threading
import time
import urllib.error
import urllib.request
from datetime import date, timedelta

sys.path.insert(0, "/app")

from sqlmodel import Session, select  # noqa: E402

from app import audit as journal, confirmations, purge as purge_mod  # noqa: E402
from app.acces_regles import ACCES_HUMAIN, SALARIE_SORTI  # noqa: E402
from app.confirmation_regles import CHAMPS_CONTEXTE, OPERATIONS  # noqa: E402
from app.db import engine  # noqa: E402
from app.docname import jour_local  # noqa: E402
from app.echeance_regles import (DANS_LE_PASSE, DEJA_CETTE_ECHEANCE, PLUS_A_RENOUVELER, REPORT_HUMAIN,  # noqa: E402
                                 TROP_LOIN, _message_trop_loin, echeance_max)
from app.integration import FICHE_CLOSE  # noqa: E402
from app.models import (Account, ApiDelegation, Application, Asset, AssetStatus, AuditAttente, AuditLog, Confirmation,  # noqa: E402
                        EcheanceReport, EmployeeStatus, ExternalLink, Setting, User, UserApplication)

B = os.environ.get("TEST_BASE_URL", "http://localhost:8000")
ADMIN = os.environ.get("TEST_ADMIN_USER", "admin")
ADMIN_PW = os.environ.get("TEST_ADMIN_PASSWORD", "")
PW = "Sec-Test-Passw0rd-2026"
SRC = "zzae"
ARRIVEE = (jour_local() - timedelta(days=60)).isoformat()
TODAY = jour_local()
NOMS = ("FICTIF", "ZZAE zzae")
fails = 0


def show(name, ok, detail=""):
    global fails
    if not ok:
        fails += 1
    print(("PASS " if ok else "FAIL ") + name + (" | " + str(detail)[:170] if detail else ""))


def call(method, path, payload=None, bearer=None, cookie=None, delegation=None):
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
    return not any(n in (texte or "") for n in NOMS)


def acces_de(user_id):
    with Session(engine) as s:
        return [(u.application_id, u.acces, u.note) for u in
                s.exec(select(UserApplication).where(UserApplication.user_id == user_id).order_by(UserApplication.id)).all()]


def ligne_acces(user_id, app_id):
    with Session(engine) as s:
        return s.exec(select(UserApplication).where(UserApplication.user_id == user_id,
                                                    UserApplication.application_id == app_id)).first()


def echeance(asset_id):
    with Session(engine) as s:
        return s.get(Asset, asset_id).echeance_renouvellement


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


def role_force(username, role, globale):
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


def relecture(conf, delegation, effet):
    """GET /v1/confirmations/{id} par l'assistant qui l'a proposee, apres le clic (500 avant le correctif pour un retrait) :
    effet dit ce qui a ete ecrit ; resultat garde l'enumeration publiee (null pour un retrait)."""
    s, r = call("GET", f"/v1/confirmations/{conf['id']}", bearer=ASSIST, delegation=delegation) if conf else (0, None)
    r = r if isinstance(r, dict) else {}
    resultat = None if effet == "supprime" else effet
    show(f"relecture /v1 apres validation ({r.get('operation')}) : 200, validee, effet {effet}, resultat {resultat}",
         s == 200 and r.get("statut") == "validee" and r.get("effet") == effet and r.get("resultat") == resultat
         and bool(r.get("reference")), (s, r))


def import_acces(lignes_csv):
    """Import d'un historique d'acces (fichier CSV, ecran Import) : hors des regles de l'ecran Acces et de /v1."""
    bd = "----kikanZZAE"
    corps = (f'--{bd}\r\nContent-Disposition: form-data; name="file"; filename="acces.csv"\r\n'
             "Content-Type: text/csv\r\n\r\n").encode() + lignes_csv.encode() + f"\r\n--{bd}--\r\n".encode()
    req = urllib.request.Request(B + "/import/acces_applicatifs", data=corps, method="POST",
                                 headers={"Authorization": "Bearer " + ADM, "Content-Type": "multipart/form-data; boundary=" + bd})
    try:
        r = urllib.request.urlopen(req, timeout=60)
        return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def statut_conf(conf):
    with Session(engine) as s:
        c = s.get(Confirmation, conf["id"]) if conf else None
        return (c.statut, c.motif) if c else (None, None)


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


ADM = login(ADMIN, ADMIN_PW)
if not ADM:
    sys.exit("Connexion admin impossible")

print("== Preparation : entites, comptes, jetons, salaries, applications, materiel ==")
ENT = {}
for code in ("ZZAEA", "ZZAEB"):
    s, e = adm("POST", "/entites", {"code": code, "nom": "Filiale fictive " + code[-1]})
    ENT[code] = e["id"] if s == 201 else next(x["id"] for x in adm("GET", "/entites")[1] if x["code"] == code)

COMPTES = {"sec_ae_rh": ("rh", {"entites": [ENT["ZZAEA"]]}), "sec_ae_info": ("informatique", {}),
           "sec_ae_lect": ("lecture", {"portee_globale": True})}
for nom, (role, portee) in COMPTES.items():
    adm("POST", "/auth/accounts", {"username": nom, "password": PW, "role": role, **portee})
JWT = {nom: login(nom, PW) for nom in COMPTES}
show("comptes de test connectes (rh limite a ZZAEA, informatique, lecture)", all(JWT.values()), list(JWT))

TOUS = ["users_lecture", "assets_lecture", "assets_ecriture", "arrivees_ecriture", "applications_lecture",
        "applications_ecriture"]
TOUS_OUTIL = [d for d in TOUS if d != "applications_ecriture"]


def jeton(nom, droits=TOUS_OUTIL, **kw):
    corps = {"nom": nom, "source": SRC, "droits": droits, "portee_globale": True, "jours": 1, **kw}
    s, r = adm("POST", "/integrations/tokens", corps)
    return (r.get("jeton"), r.get("id")) if s == 201 else (None, None)


OUTIL, _ = jeton("ZZAE Outil global")
LIMITE, _ = jeton("ZZAE Outil limite A", portee_globale=False, entites=[ENT["ZZAEA"]])
A_LECT, _ = jeton("ZZAE Applications lecture", droits=["applications_lecture"])
A_ECR, _ = jeton("ZZAE Autre droit", droits=["users_lecture"])
AS_ECR, _ = jeton("ZZAE Materiel ecriture", droits=["assets_ecriture"])
s_refus, _ = adm("POST", "/integrations/tokens", {"nom": "ZZAE Outil interdit", "source": SRC,
                                                  "droits": ["applications_ecriture"], "portee_globale": True, "jours": 1})
show("jetons outil crees (global, limite, un droit chacun) et applications_ecriture refuse 422 en outil",
     all([OUTIL, LIMITE, A_LECT, A_ECR, AS_ECR]) and s_refus == 422, s_refus)


def arrivee(ext, entite):
    corps = {"id_externe": ext, "nom": "FICTIF", "prenom": "ZZAE " + ext, "date_arrivee": ARRIVEE, "entite_code": entite}
    s, r = call("POST", "/v1/arrivees", corps, bearer=OUTIL)
    return r.get("id") if s == 200 else None


SALARIES = (("zzae-a1", "ZZAEA"), ("zzae-a2", "ZZAEA"), ("zzae-a3", "ZZAEA"), ("zzae-a4", "ZZAEA"), ("zzae-sorti", "ZZAEA"),
            ("zzae-b1", "ZZAEB"), ("zzae-purge", "ZZAEA"), ("zzae-conc", "ZZAEA"))
ID = {ext: arrivee(ext, ent) for ext, ent in SALARIES}
show("salaries fictifs actifs (ZZAEA, et zzae-b1 en ZZAEB)", all(ID.values()), ID)


def application(nom, **kw):
    s, r = adm("POST", "/applications", {"nom": nom, **kw})
    return r["id"] if s == 201 else None


APP = {"g": application("ZZAE App commune"), "a": application("ZZAE App A", entite_id=ENT["ZZAEA"]),
       "b": application("ZZAE App B", entite_id=ENT["ZZAEB"]), "off": application("ZZAE App off", actif=False),
       "g2": application("ZZAE App commune 2")}
show("applications fictives (commune, ZZAEA, ZZAEB, desactivee)", all(APP.values()), APP)


def materiel(cle, entite="ZZAEA", ech=TODAY + timedelta(days=90)):
    """Materiel saisi a l'ecran, lie a l'id_externe zzae-m<cle> dans l'espace du jeton outil (source zzae)."""
    corps = {"type": "ZZAE portable", "marque": "ZZAE", "modele": "M" + cle, "numero_serie": "ZZAE-SN-" + cle,
             "identifiant_interne": "ZZAE-ID-" + cle, "entite_id": ENT[entite], "echeance_renouvellement": ech.isoformat()}
    s, r = adm("POST", "/assets", corps)
    if s not in (200, 201):
        return None
    with Session(engine) as ses:
        ses.add(ExternalLink(systeme=SRC, objet="asset", externe_id="zzae-m" + cle, kikan_id=r["id"]))
        ses.commit()
    return r["id"]


M = {cle: materiel(cle) for cle in ("1", "2", "3", "4", "5", "6")}
M["B"] = materiel("B", "ZZAEB")
show("materiel fictif avec une echeance (ZZAEA, et un en ZZAEB)", all(M.values()), M)


def lister_applications(query="", token=OUTIL, delegation=None):
    return call("GET", "/v1/applications" + query, bearer=token, delegation=delegation)


def acces_v1(ext, token=OUTIL, delegation=None):
    return call("GET", f"/v1/users/{ext}/applications", bearer=token, delegation=delegation)


def attribuer(ext, app_id, acces=True, note=None, token=OUTIL, dry=False, delegation=None):
    return call("POST", f"/v1/users/{ext}/applications" + ("?dry_run=true" if dry else ""),
                {"application_id": app_id, "acces": acces, "note": note}, bearer=token, delegation=delegation)


def retirer(acces_id, token=OUTIL, dry=False, delegation=None):
    return call("DELETE", f"/v1/acces-applicatifs/{acces_id}" + ("?dry_run=true" if dry else ""), bearer=token,
                delegation=delegation)


def reporter(ext, nouvelle, motif=None, token=OUTIL, dry=False, delegation=None):
    corps = {"echeance": nouvelle.isoformat() if hasattr(nouvelle, "isoformat") else nouvelle}
    if motif is not None:
        corps["motif"] = motif
    return call("POST", f"/v1/assets/{ext}/report-echeance" + ("?dry_run=true" if dry else ""), corps, bearer=token,
                delegation=delegation)


def ecran_acces(user_id, app_id, acces=True, note=None, jwt=None):
    return call("POST", f"/users/{user_id}/applications", {"application_id": app_id, "acces": acces, "note": note},
                bearer=jwt or ADM)


print("== Catalogue des applications ==")
s1, _ = lister_applications(token=A_ECR)
s2, _ = call("GET", f"/v1/applications/{APP['g']}", bearer=AS_ECR)
show("catalogue sans applications_lecture -> 403", s1 == s2 == 403, (s1, s2))
s, L = lister_applications(token=A_LECT)
zz = {a["nom"]: a for a in L or [] if a["nom"].startswith("ZZAE")} if s == 200 else {}
show("catalogue global : commune, ZZAEA, ZZAEB et desactivee, avec entite_code et actif", s == 200
     and set(zz) == {"ZZAE App commune", "ZZAE App A", "ZZAE App B", "ZZAE App off", "ZZAE App commune 2"}
     and zz["ZZAE App A"]["entite_code"] == "ZZAEA" and zz["ZZAE App commune"]["entite_code"] is None
     and zz["ZZAE App off"]["actif"] is False and set(zz["ZZAE App A"]) == {"id", "nom", "description", "entite_code", "actif"},
     (s, zz))
s, L = lister_applications("?actif=false", token=A_LECT)
show("filtre actif=false : la desactivee seulement (parmi les ZZAE)", s == 200
     and [a["nom"] for a in L if a["nom"].startswith("ZZAE")] == ["ZZAE App off"], L)
s, L = lister_applications(token=LIMITE)
noms = {a["nom"] for a in L or [] if a["nom"].startswith("ZZAE")}
s1, r1 = call("GET", f"/v1/applications/{APP['b']}", bearer=LIMITE)
s2, r2 = call("GET", "/v1/applications/99999999", bearer=LIMITE)
s3, r3 = call("GET", f"/v1/applications/{APP['a']}", bearer=LIMITE)
show("jeton limite a ZZAEA : application de ZZAEB absente, 404 identique a inexistante", s == 200
     and "ZZAE App B" not in noms and "ZZAE App A" in noms and s1 == s2 == 404 and r1 == r2 and s3 == 200, (noms, s1, s2, s3))

print("== Droits : chaque droit seul n'ouvre que lui-meme ; jeton outil sans ecriture ==")
s1, _ = acces_v1("zzae-a1", token=A_ECR)
s2, _ = acces_v1("zzae-a1", token=AS_ECR)
show("acces d'un salarie sans applications_lecture -> 403", s1 == s2 == 403, (s1, s2))
s1, _ = attribuer("zzae-a1", APP["g"], token=A_LECT, dry=True)
s2, _ = retirer(1, token=AS_ECR, dry=True)
s3, _ = reporter("zzae-m1", TODAY + timedelta(days=200), token=A_LECT, dry=True)
show("ecritures sans le droit -> 403 (applications_ecriture, assets_ecriture)", s1 == s2 == s3 == 403, (s1, s2, s3))
s1, r1 = attribuer("zzae-a1", APP["g"], token=A_ECR)
s2, r2 = attribuer("zzae-a1", APP["g"], token=OUTIL, dry=True)
s3, r3 = attribuer("zzae-inconnu", APP["g"], token=OUTIL)
show("jeton outil : attribution refusee (403 uniforme, meme simulee, avant toute recherche), rien ecrit",
     s1 == s2 == s3 == 403 and r1["detail"] == r2["detail"] == r3["detail"] == "Droit insuffisant pour ce jeton"
     and acces_de(ID["zzae-a1"]) == [], (s1, r1, s2, s3))
s1, r1 = reporter("zzae-m1", TODAY + timedelta(days=200), token=AS_ECR)
s2, r2 = reporter("zzae-m1", TODAY + timedelta(days=200), token=OUTIL, dry=True)
show("jeton outil : report d'echeance refuse (403), echeance inchangee", s1 == s2 == 403 and r1["detail"] == REPORT_HUMAIN
     and echeance(M["1"]) == TODAY + timedelta(days=90), (s1, r1, s2))

print("== Interface : meme service, comportement inchange ==")
s, r = ecran_acces(ID["zzae-a1"], APP["g"], True, "profil fictif")
ACC1 = r["id"] if s == 201 else None
s2, r2 = ecran_acces(ID["zzae-a1"], APP["g"], True, "profil fictif")
show("ecran : attribution 201, renvoi identique -> meme ligne, pas de doublon", s == s2 == 201 and r2["id"] == ACC1
     and acces_de(ID["zzae-a1"]) == [(APP["g"], True, "profil fictif")], (s, s2, acces_de(ID["zzae-a1"])))
s, r = ecran_acces(ID["zzae-a1"], APP["off"], False, None)
show("ecran : acces enregistre comme refuse sur une application desactivee (inchange)", s == 201 and r["acces"] is False, (s, r))
s1, _ = call("POST", f"/lifecycle/depart/{ID['zzae-sorti']}", {"date_sortie": TODAY.isoformat()}, bearer=JWT["sec_ae_rh"])
s2, _ = call("POST", f"/lifecycle/depart/{ID['zzae-sorti']}/cloturer", bearer=JWT["sec_ae_rh"])
s3, r3 = ecran_acces(ID["zzae-sorti"], APP["g"], True)
show("ecran : salarie sorti -> acces accorde refuse (409, message neutre), rien ecrit", s1 == s2 == 200 and s3 == 409
     and r3["detail"] == SALARIE_SORTI and acces_de(ID["zzae-sorti"]) == [], (s1, s2, s3, r3))
s4, r4 = ecran_acces(ID["zzae-sorti"], APP["g"], False, "retire")
s5, r5 = ecran_acces(ID["zzae-sorti"], APP["g"], True, "retire")
show("ecran : salarie sorti -> acces enregistre comme refuse ou retire permis ; le rendre accorde -> 409", s4 == 201
     and s5 == 409 and acces_de(ID["zzae-sorti"]) == [(APP["g"], False, "retire")], (s4, r4, s5))
changer(User, ID["zzae-sorti"], matricule="ZZAE-SORTI")
s, r = import_acces("matricule_utilisateur,application,acces,note\nZZAE-SORTI,ZZAE App commune 2,oui,import historique\n")
show("import d'un historique : un salarie deja sorti garde ses acces (la revue des acces le signalera)", s == 200
     and r["imported"] == 1 and (APP["g2"], True, "import historique") in acces_de(ID["zzae-sorti"]), (s, r))
s1, _ = ecran_acces(ID["zzae-b1"], APP["g"], True, jwt=JWT["sec_ae_rh"])
s2, _ = ecran_acces(ID["zzae-a2"], APP["b"], True, jwt=JWT["sec_ae_rh"])
s3, _ = call("DELETE", "/user-applications/99999999", bearer=JWT["sec_ae_rh"])
s4, _ = ecran_acces(ID["zzae-a2"], APP["g"], True, jwt=JWT["sec_ae_lect"])
show("ecran : rh hors perimetre (salarie, application) 404, acces inconnu 404, lecture 403", s1 == s2 == s3 == 404
     and s4 == 403, (s1, s2, s3, s4))
s1, _ = ecran_acces(ID["zzae-a4"], APP["g2"], True, "n" * 201)
s2, r2 = ecran_acces(ID["zzae-a4"], APP["g2"], True, "  profil \n fictif\t ")
show("ecran : note de 201 caracteres -> 422 ; espaces et sauts de ligne reduits comme /v1", s1 == 422 and s2 == 201
     and r2["note"] == "profil fictif", (s1, s2, r2))
s, r = call("POST", f"/renouvellements/{M['6']}/reporter", {"nouvelle": (TODAY + timedelta(days=2000)).isoformat()}, bearer=ADM)
show("ecran : echeance au-dela de 5 ans refusee (400, meme regle que /v1)", s == 400 and r["detail"] == TROP_LOIN, (s, r))

print("== Interface : attribution, modification et retrait traces comme par /v1, avec l'etat avant et apres ==")


def traces_acces(depuis):
    return [(a.actor, a.action, a.target, a.detail) for a in audit_depuis(depuis) if a.action.startswith("acces_applicatif")]


NOTE_TEST = "zz note confidentielle"
U_TR, A_TR = ID["zzae-a4"], APP["g"]
debut = max_audit()
s1, r1 = ecran_acces(U_TR, A_TR, True, jwt=JWT["sec_ae_rh"])
s2, _ = ecran_acces(U_TR, A_TR, False, jwt=JWT["sec_ae_rh"])
s3, _ = ecran_acces(U_TR, A_TR, False, NOTE_TEST, jwt=JWT["sec_ae_rh"])
s4, _ = ecran_acces(U_TR, A_TR, False, NOTE_TEST, jwt=JWT["sec_ae_rh"])
s5, _ = call("DELETE", f"/user-applications/{r1.get('id')}", bearer=JWT["sec_ae_rh"])
CIBLE, FIN = f"acces_applicatifs/{r1.get('id')}", f", salarie {U_TR}, acces precedent "
attendues = [
    ("sec_ae_rh", "acces_applicatif", CIBLE, f"cree, application {A_TR}, acces oui{FIN}aucun"),
    ("sec_ae_rh", "acces_applicatif", CIBLE, f"modifie, application {A_TR}, acces non{FIN}oui"),
    ("sec_ae_rh", "acces_applicatif", CIBLE, f"modifie, application {A_TR}, acces non{FIN}non, note modifiee"),
    ("sec_ae_rh", "acces_applicatif", CIBLE, f"inchange, application {A_TR}, acces non{FIN}non"),
    ("sec_ae_rh", "acces_applicatif_retrait", CIBLE, f"supprime, application {A_TR}, acces aucun{FIN}non"),
]
lignes = traces_acces(debut)
show("ecran : le RH attribue, modifie et retire directement (droits inchanges)", (s1, s2, s3, s4, s5) == (201, 201, 201, 201, 204),
     (s1, s2, s3, s4, s5))
show("ecran : chaque ecriture porte salarie, application, etat avant et apres", lignes == attendues, lignes)
show("ecran : IP tracee, ni note, ni nom dans le journal", all(a.ip for a in audit_depuis(debut) if a.action.startswith("acces_applicatif"))
     and not any(m in (a.detail or "") for a in audit_depuis(debut) for m in (NOTE_TEST, "ZZAE", "zzae", "@")), lignes)
ACC_REFUS = ecran_acces(ID["zzae-b1"], A_TR, True)[1]["id"]
debut = max_audit()
codes = [ecran_acces(ID["zzae-sorti"], A_TR, True)[0], ecran_acces(ID["zzae-b1"], A_TR, False, jwt=JWT["sec_ae_rh"])[0],
         ecran_acces(U_TR, APP["b"], True, jwt=JWT["sec_ae_rh"])[0], ecran_acces(U_TR, A_TR, True, jwt=JWT["sec_ae_lect"])[0],
         ecran_acces(U_TR, A_TR, True, "n" * 201)[0],
         call("DELETE", f"/user-applications/{ACC_REFUS}", bearer=JWT["sec_ae_rh"])[0],
         call("DELETE", f"/user-applications/{ACC_REFUS}", bearer=JWT["sec_ae_lect"])[0]]
show("ecran : operation refusee -> aucun etat avant ou apres trace, rien ecrit", codes == [409, 404, 404, 403, 422, 404, 403]
     and traces_acces(debut) == [] and acces_de(ID["zzae-b1"]) == [(A_TR, True, None)], (codes, traces_acces(debut)))
call("DELETE", f"/user-applications/{ACC_REFUS}", bearer=ADM)

print("== Ecritures simultanees a l'ecran : une seule ligne par salarie et par application ==")
codes = []


def poster(n):
    codes.append(ecran_acces(ID["zzae-conc"], APP["g"], True, f"essai {n % 2}")[0])


fils = [threading.Thread(target=poster, args=(n,)) for n in range(8)]
for f in fils:
    f.start()
for f in fils:
    f.join()
show("8 attributions simultanees de la meme application : toutes 201, une seule ligne", codes == [201] * 8
     and len(acces_de(ID["zzae-conc"])) == 1, (codes, acces_de(ID["zzae-conc"])))

print("== Lecture des acces par /v1 ==")
debut = max_audit()
s, L = acces_v1("zzae-a1", token=A_LECT)
show("acces du salarie : champs exacts, ni compte attributeur ni nom", s == 200 and len(L) == 2
     and set(L[0]) == {"id", "application_id", "application_nom", "application_active", "acces", "note", "date_maj"}
     and L[0]["id"] == ACC1 and L[0]["application_nom"] == "ZZAE App commune" and L[0]["note"] == "profil fictif"
     and L[1]["application_active"] is False and "sec_ae" not in json.dumps(L) and sans_nom(json.dumps(L)), (s, L))
lignes = [a for a in audit_depuis(debut) if a.action == "api_acces_lecture"]
show("lecture tracee : jeton, salarie (identifiant), IP, sans nom", len(lignes) == 1
     and lignes[0].actor == "api:ZZAE Applications lecture" and lignes[0].target == f"users/{ID['zzae-a1']}"
     and bool(lignes[0].ip) and sans_nom(lignes[0].detail), [(a.actor, a.target, a.ip, a.detail) for a in lignes])
s1, r1 = acces_v1("zzae-b1", token=LIMITE)
s2, r2 = acces_v1("zzae-inconnu", token=LIMITE)
show("salarie hors perimetre ou inconnu -> meme 404", s1 == s2 == 404 and r1 == r2, (s1, r1, s2, r2))

print("== Jetons assistant : regles du role de la personne, sous confirmation prouvee ==")
s, r = adm("POST", "/integrations/tokens", {"nom": "ZZAE Assistant", "source": SRC, "droits": TOUS, "portee_globale": True,
                                            "jours": 1, "usage": "assistant", "roles_delegants": ["rh", "informatique"]})
ASSIST, TID = (r["jeton"], r["id"]) if s == 201 else (None, None)
s1, r1 = call("POST", "/delegations", {"token_id": TID}, cookie=JWT["sec_ae_info"])
s2, r2 = call("POST", "/delegations", {"token_id": TID}, cookie=JWT["sec_ae_rh"])
DEL_I = r1["delegation"] if s1 == 201 else None
DEL_R = r2["delegation"] if s2 == 201 else None
show("assistant et delegations (informatique, rh limite a ZZAEA)", bool(ASSIST and DEL_I and DEL_R), (s1, s2))
with Session(engine) as ses:   # fiches et materiel lies dans l'espace d'identifiants de cet assistant pour chaque compte
    IDS_COMPTES = {n: ses.exec(select(Account).where(Account.username == n)).one().id for n in ("sec_ae_info", "sec_ae_rh")}
    for compte in IDS_COMPTES.values():
        for ext, _ in SALARIES:
            ses.add(ExternalLink(systeme=f"{SRC}#{compte}", objet="user", externe_id=ext, kikan_id=ID[ext]))
        for cle, asset_id in M.items():
            ses.add(ExternalLink(systeme=f"{SRC}#{compte}", objet="asset", externe_id="zzae-m" + cle, kikan_id=asset_id))
    ses.commit()
    ID_DEL = {n: ses.exec(select(ApiDelegation.id).where(ApiDelegation.token_id == TID,
                                                         ApiDelegation.account_id == IDS_COMPTES[n])).first()
              for n in IDS_COMPTES}
s1, ME_I = call("GET", "/v1/me", bearer=ASSIST, delegation=DEL_I)
s2, ME_R = call("GET", "/v1/me", bearer=ASSIST, delegation=DEL_R)
show("droits : l'informatique a les acces et le materiel, le rh les acces sans le materiel", s1 == s2 == 200
     and {"applications_lecture", "applications_ecriture", "assets_ecriture"} <= set(ME_I["droits"])
     and {"applications_lecture", "applications_ecriture"} <= set(ME_R["droits"]) and "assets_ecriture" not in ME_R["droits"],
     (ME_I and ME_I["droits"], ME_R and ME_R["droits"]))
s1, r1 = attribuer("zzae-a2", APP["g"], token=ASSIST, delegation=DEL_R)
s2, r2 = retirer(ACC1, token=ASSIST, delegation=DEL_R)
s3, r3 = reporter("zzae-m1", TODAY + timedelta(days=200), token=ASSIST, delegation=DEL_I)
show("ecriture directe -> 403 confirmation_requise (attribution, retrait, report)", s1 == s2 == s3 == 403
     and all(str(r["detail"]).startswith("confirmation_requise") for r in (r1, r2, r3)), (s1, s2, s3))
s, r = reporter("zzae-m1", TODAY + timedelta(days=200), token=ASSIST, dry=True, delegation=DEL_R)
show("assistant rh : report d'echeance refuse (403, assets_ecriture absent), comme a l'ecran", s == 403, (s, r))

print("== Attribution d'un acces par l'assistant du rh ==")
debut = max_audit()
s, R = attribuer("zzae-a2", APP["a"], True, " niveau   fictif ", token=ASSIST, dry=True, delegation=DEL_R)
CONF = R.get("confirmation") if s == 200 else None
recap = {c["champ"]: c["valeur"] for c in (CONF or {}).get("recapitulatif", [])}
show("simulation : confirmation acces.attribuer, note normalisee, recapitulatif sans nom", CONF is not None
     and R["resultat"] == "cree" and R["id"] is None and R["acces_precedent"] is None and R["note"] == "niveau fictif"
     and CONF["operation"] == "acces.attribuer"
     and recap == {"salarie_id_externe": "zzae-a2", "application_id": str(APP["a"]), "acces_precedent": None,
                   "note_precedente": None, "acces": "oui", "note": "niveau fictif"} and sans_nom(json.dumps(R)), (s, R))
show("rien ecrit avant le clic", acces_de(ID["zzae-a2"]) == [])
lignes = [a for a in audit_depuis(debut) if a.action == "api_acces_applicatif_simulation"]
show("simulation tracee : compte delegant, delegation, IP, sans nom", len(lignes) == 1
     and f"pour sec_ae_rh, delegation {ID_DEL['sec_ae_rh']}" in (lignes[0].detail or "") and bool(lignes[0].ip)
     and sans_nom(lignes[0].detail), [(a.target, a.ip, a.detail) for a in lignes])
s, C = carte(CONF, "sec_ae_rh")
lc = {l["champ"]: l for l in (C or {}).get("recapitulatif") or []}
show("carte : libelle, salarie nomme, application nommee (relus par Kikan), entite", s == 200
     and C["libelle"] == OPERATIONS["acces.attribuer"] and [l["champ"] for l in C["recapitulatif"][:2]] == ["salarie", "application"]
     and lc["salarie"]["valeur"] == "ZZAE zzae-a2 FICTIF" and lc["application"]["libelle"] == CHAMPS_CONTEXTE["application"]
     and lc["application"]["valeur"] == "ZZAE App A" and C["entite"] == "Filiale fictive A", (s, C))
s, _ = cliquer(CONF, "sec_ae_info")
show("clic par un autre compte -> 404, rien ecrit", s == 404 and acces_de(ID["zzae-a2"]) == [], s)
debut = max_audit()
s, RECU = cliquer(CONF, "sec_ae_rh")
ACC2 = int(RECU["reference"]) if s == 200 else None
show("clic du delegant -> validee, acces cree", s == 200 and RECU["resultat"] == "cree"
     and acces_de(ID["zzae-a2"]) == [(APP["a"], True, "niveau fictif")], (s, RECU))
s, _ = cliquer(CONF, "sec_ae_rh")
show("second clic -> 409, rien de plus", s == 409 and len(acces_de(ID["zzae-a2"])) == 1, s)
lignes = [a for a in audit_depuis(debut) if a.action.startswith("api_")]
show("audit a deux identites (jeton et compte qui a clique), sans nom", [(a.action, a.target, a.confirme_par) for a in lignes]
     == [("api_acces_applicatif", f"acces_applicatifs/{ACC2}", "sec_ae_rh")] and sans_nom(" ".join(a.detail or "" for a in lignes)),
     [(a.action, a.target, a.confirme_par, a.detail) for a in lignes])
show("audit du clic : delegation et adresse IP", len(lignes) == 1
     and f"delegation {ID_DEL['sec_ae_rh']}" in (lignes[0].detail or "") and bool(lignes[0].ip),
     [(a.ip, a.detail) for a in lignes])
show("audit du clic : salarie, application, acces avant et apres, comme a l'ecran", len(lignes) == 1 and (lignes[0].detail or "").startswith(
     f"cree, application {APP['a']}, acces oui, salarie {ID['zzae-a2']}, acces precedent aucun ; cree=1 via ")
     and "niveau" not in lignes[0].detail, [a.detail for a in lignes])
relecture(CONF, DEL_R, "cree")
with Session(engine) as ses:
    par = ses.get(UserApplication, ACC2).attribue_par if ACC2 else None
show("acces attribue par le jeton (api:...), comme une remise", par == "api:ZZAE Assistant", par)
s, r = attribuer("zzae-a2", APP["a"], True, "niveau fictif", token=ASSIST, dry=True, delegation=DEL_R)
show("renvoi identique -> inchange, pas de confirmation", s == 200 and r["resultat"] == "inchange" and r["id"] == ACC2
     and "confirmation" not in r, (s, r))

print("== Situation changee entre la carte et le clic ==")
s, R = attribuer("zzae-a2", APP["a"], True, "niveau 2", token=ASSIST, dry=True, delegation=DEL_R)
CONF = R.get("confirmation") if s == 200 else None
s0, _ = ecran_acces(ID["zzae-a2"], APP["a"], True, "niveau ecran")
s2, _ = cliquer(CONF, "sec_ae_rh")
_, C = carte(CONF, "sec_ae_rh")
show("note changee a l'ecran avant le clic -> 409 situation_modifiee, la valeur de l'ecran reste", CONF is not None
     and R["resultat"] == "modifie" and R["acces_precedent"] is True and s0 == 201 and s2 == 409
     and C["motif"] == "situation_modifiee" and acces_de(ID["zzae-a2"]) == [(APP["a"], True, "niveau ecran")], (s, s0, s2))
for champ, valeur in (("nom", "ZZAE App A bis"), ("actif", False)):
    s, R = attribuer("zzae-a2", APP["a"], True, "niveau 3", token=ASSIST, dry=True, delegation=DEL_R)
    CONF = R.get("confirmation") if s == 200 else None
    avant = changer(Application, APP["a"], **{champ: valeur})
    s2, _ = cliquer(CONF, "sec_ae_rh")
    _, C = carte(CONF, "sec_ae_rh")
    changer(Application, APP["a"], **avant)
    show(f"application modifiee avant le clic ({champ}) -> 409 situation_modifiee, rien ecrit", CONF is not None and s2 == 409
         and C["motif"] == "situation_modifiee" and acces_de(ID["zzae-a2"]) == [(APP["a"], True, "niveau ecran")], (s, s2))
s, R = attribuer("zzae-a2", APP["a"], True, "niveau 4", token=ASSIST, dry=True, delegation=DEL_R)
CONF = R.get("confirmation") if s == 200 else None
avant = changer(User, ID["zzae-a2"], prenom="ZZAE zzae-a2 bis")
s2, _ = cliquer(CONF, "sec_ae_rh")
changer(User, ID["zzae-a2"], **avant)
show("prenom du salarie corrige avant le clic -> 409, rien ecrit", CONF is not None and s2 == 409
     and acces_de(ID["zzae-a2"]) == [(APP["a"], True, "niveau ecran")], s2)

print("== Ecriture concurrente tenue par un second fil pendant le clic ==")
s, R = attribuer("zzae-a2", APP["a"], True, "niveau 5", token=ASSIST, dry=True, delegation=DEL_R)
CONF = R.get("confirmation") if s == 200 else None
pret = threading.Event()


def changer_note(ses):
    ligne = ses.exec(select(UserApplication).where(UserApplication.id == ACC2).with_for_update()).one()
    ligne.note = "niveau concurrent"
    ses.add(ligne)


t = tenir_verrou(changer_note, pret)
pret.wait(10)
debut_clic = time.monotonic()
s2, _ = cliquer(CONF, "sec_ae_rh")
attente = time.monotonic() - debut_clic
t.join()
_, C = carte(CONF, "sec_ae_rh")
show("note changee pendant le clic (verrou tenu) : le clic attend, relit -> 409 situation_modifiee", CONF is not None
     and s2 == 409 and C["motif"] == "situation_modifiee" and attente >= 1.0
     and acces_de(ID["zzae-a2"]) == [(APP["a"], True, "niveau concurrent")], (s2, round(attente, 2)))

print("== Remplacement par objet metier ==")
s1, R1 = attribuer("zzae-a3", APP["g"], True, "v1", token=ASSIST, dry=True, delegation=DEL_R)
s2, R2 = retirer(ACC2, token=ASSIST, dry=True, delegation=DEL_R)
s3, R3 = attribuer("zzae-a3", APP["g"], True, "v2", token=ASSIST, dry=True, delegation=DEL_R)
C1, C2, C3 = (R.get("confirmation") for R in (R1, R2, R3))
show("nouvelle proposition sur le meme acces : la precedente est remplacee ; un retrait (autre espace) reste en attente",
     statut_conf(C1) == ("annulee", "remplacee") and statut_conf(C2) == ("en_attente", None)
     and statut_conf(C3) == ("en_attente", None), (statut_conf(C1), statut_conf(C2), statut_conf(C3)))

print("== Retrait d'un acces par l'assistant du rh ==")
s, C = carte(C2, "sec_ae_rh")
lc = {l["champ"]: l["valeur"] for l in (C or {}).get("recapitulatif") or []}
show("carte du retrait : salarie et application nommes, niveau actuel", s == 200
     and C["libelle"] == OPERATIONS["retraits_acces.retirer"] and lc["salarie"] == "ZZAE zzae-a2 FICTIF"
     and lc["application"] == "ZZAE App A" and lc["note"] == "niveau concurrent" and lc["acces"] == "oui", (s, C))
show("simulation du retrait : rien n'est supprime avant le clic", R2["resultat"] == "supprime"
     and R2["salarie_id_externe"] == "zzae-a2" and len(acces_de(ID["zzae-a2"])) == 1, R2)
with Session(engine) as ses:   # panne du journal au clic : ni retrait, ni confirmation validee
    compte = ses.exec(select(Account).where(Account.username == "sec_ae_rh")).one()
    clic = confirmations.Clic(account=compte, jti=ses.get(Confirmation, C2["id"]).jti, empreinte=C2["empreinte"], ip=None)
    reelle, leve = journal.ecrire_dans_session, False

    def panne(*_args, **_kw):
        raise RuntimeError("panne simulee du journal")

    journal.ecrire_dans_session = panne
    try:
        confirmations.valider(ses, C2["id"], clic)
    except RuntimeError:
        leve = True
    finally:
        journal.ecrire_dans_session = reelle
show("panne du journal au clic -> acces garde, confirmation toujours en attente", leve and len(acces_de(ID["zzae-a2"])) == 1
     and statut_conf(C2)[0] == "en_attente", (leve, statut_conf(C2)))
debut = max_audit()
s, RECU = cliquer(C2, "sec_ae_rh")
lignes = [a for a in audit_depuis(debut) if a.action.startswith("api_")]
show("clic -> acces retire, audit a deux identites", s == 200 and RECU["resultat"] == "supprime"
     and acces_de(ID["zzae-a2"]) == [] and [(a.action, a.target, a.confirme_par) for a in lignes]
     == [("api_acces_applicatif_retrait", f"acces_applicatifs/{ACC2}", "sec_ae_rh")], (s, RECU, [(a.action, a.target) for a in lignes]))
show("audit du retrait : salarie, application, acces avant et apres", len(lignes) == 1 and (lignes[0].detail or "").startswith(
     f"supprime, application {APP['a']}, acces aucun, salarie {ID['zzae-a2']}, acces precedent oui ; supprime=1 via "),
     [a.detail for a in lignes])
relecture(C2, DEL_R, "supprime")
s, RECU = cliquer(C3, "sec_ae_rh")
ACC3 = int(RECU["reference"]) if s == 200 else None
s1, R = retirer(ACC3, token=ASSIST, dry=True, delegation=DEL_R)
CONF = R.get("confirmation") if s1 == 200 else None
s2, _ = call("DELETE", f"/user-applications/{ACC3}", bearer=ADM)
debut = max_audit()
s3, _ = cliquer(CONF, "sec_ae_rh")
_, C = carte(CONF, "sec_ae_rh")
show("acces deja retire a l'ecran avant le clic -> refus, rien ecrit ni trace", CONF is not None and s2 == 204 and s3 in (404, 409)
     and C["statut"] == "annulee" and not [a for a in audit_depuis(debut) if a.action.startswith("api_acces")],
     (s1, s2, s3, C and C["motif"]))
s, R = retirer(ligne_acces(ID["zzae-sorti"], APP["g"]).id, token=ASSIST, dry=True, delegation=DEL_R)
show("retrait de l'acces d'un salarie sorti -> permis (simulation)", s == 200 and "confirmation" in R, (s, R))
s, r = attribuer("zzae-sorti", APP["g"], True, token=ASSIST, dry=True, delegation=DEL_R)
show("/v1 : acces accorde a un salarie sorti -> 409 (meme message qu'a l'ecran), pas de confirmation", s == 409
     and r["detail"] == SALARIE_SORTI, (s, r))
s, r = attribuer("zzae-sorti", APP["g"], False, "retrait note", token=ASSIST, dry=True, delegation=DEL_R)
show("/v1 : salarie sorti, acces enregistre comme refuse -> permis sous confirmation", s == 200 and r["resultat"] == "modifie"
     and "confirmation" in r, (s, r))

print("== Perimetre de l'assistant du rh (ZZAEA) ==")
ACC_B = ecran_acces(ID["zzae-b1"], APP["g"], True)[1]["id"]
s1, r1 = attribuer("zzae-b1", APP["g"], token=ASSIST, dry=True, delegation=DEL_R)
s2, r2 = attribuer("zzae-inconnu", APP["g"], token=ASSIST, dry=True, delegation=DEL_R)
show("salarie hors perimetre ou inconnu -> meme 404", s1 == s2 == 404 and r1 == r2, (s1, r1, s2, r2))
s1, r1 = retirer(ACC_B, token=ASSIST, dry=True, delegation=DEL_R)
s2, r2 = retirer(99999999, token=ASSIST, dry=True, delegation=DEL_R)
show("retrait d'un acces hors perimetre ou inconnu -> meme 404", s1 == s2 == 404 and r1 == r2, (s1, r1, s2, r2))
s1, r1 = attribuer("zzae-a3", APP["b"], token=ASSIST, dry=True, delegation=DEL_R)
s2, r2 = attribuer("zzae-a3", 99999999, token=ASSIST, dry=True, delegation=DEL_R)
show("application hors perimetre ou inconnue -> meme 404", s1 == s2 == 404 and r1 == r2, (s1, r1, s2, r2))
debut = max_audit()
s1, _ = acces_v1("zzae-b1", token=ASSIST, delegation=DEL_R)
s2, _ = acces_v1("zzae-a3", token=ASSIST, delegation=DEL_R)
show("lecture : 404 hors perimetre, 200 dans le perimetre", s1 == 404 and s2 == 200, (s1, s2))
lignes = [a for a in audit_depuis(debut) if a.action == "api_acces_lecture"]
show("lecture par un assistant tracee : jeton, compte delegant, delegation, IP", len(lignes) == 1
     and lignes[0].actor == "api:ZZAE Assistant" and lignes[0].target == f"users/{ID['zzae-a3']}"
     and f"pour sec_ae_rh, delegation {ID_DEL['sec_ae_rh']}" in (lignes[0].detail or "") and bool(lignes[0].ip),
     [(a.actor, a.target, a.ip, a.detail) for a in lignes])

print("== Retrait : application relue sous verrou et dans le perimetre ==")
ACC_HB = ecran_acces(ID["zzae-a4"], APP["b"], True)[1]["id"]
s1, r1 = retirer(ACC_HB, token=ASSIST, dry=True, delegation=DEL_R)
s2, r2 = call("DELETE", f"/user-applications/{ACC_HB}", bearer=JWT["sec_ae_rh"])
s3, r3 = retirer(99999999, token=ASSIST, dry=True, delegation=DEL_R)
show("acces d'un salarie du perimetre a une application hors perimetre : retrait 404 (comme inexistant), ligne gardee",
     s1 == s2 == s3 == 404 and r1 == r3 and ligne_acces(ID["zzae-a4"], APP["b"]) is not None, (s1, r1, s2, s3))
ACC_G2 = ligne_acces(ID["zzae-a4"], APP["g2"]).id
s, R = retirer(ACC_G2, token=ASSIST, dry=True, delegation=DEL_R)
CONF = R.get("confirmation") if s == 200 else None
pret = threading.Event()


def renommer_application(ses):
    a = ses.exec(select(Application).where(Application.id == APP["g2"]).with_for_update()).one()
    a.nom = "ZZAE App commune 2 bis"
    ses.add(a)


t = tenir_verrou(renommer_application, pret)
pret.wait(10)
debut_clic = time.monotonic()
s2, _ = cliquer(CONF, "sec_ae_rh")
attente = time.monotonic() - debut_clic
t.join()
_, C = carte(CONF, "sec_ae_rh")
changer(Application, APP["g2"], nom="ZZAE App commune 2")
show("application renommee pendant le clic du retrait (verrou tenu) : le clic attend, relit -> 409, acces garde",
     CONF is not None and s2 == 409 and C["motif"] == "situation_modifiee" and attente >= 1.0
     and ligne_acces(ID["zzae-a4"], APP["g2"]) is not None, (s, s2, round(attente, 2)))

print("== Bornes HTTP : note et motif ==")
s1, r1 = attribuer("zzae-a3", APP["g2"], True, "n" * 201, token=ASSIST, dry=True, delegation=DEL_R)
s2, r2 = attribuer("zzae-a3", APP["g2"], True, "n" * 200, token=ASSIST, dry=True, delegation=DEL_R)
show("note de 201 caracteres -> 422 ; 200 caracteres -> 200", s1 == 422 and s2 == 200 and r2["note"] == "n" * 200, (s1, s2))
codes = [attribuer("zzae-a3", APP["g2"], True, note, token=ASSIST, dry=True, delegation=DEL_R)[0]
         for note in ("niveau\u200bcache", "\u202eniveau", "niveau\x9bfictif")]
show("note avec un caractere invisible ou de controle -> 422, rien ecrit", codes == [422] * 3
     and ligne_acces(ID["zzae-a3"], APP["g2"]) is None, codes)
codes = [reporter("zzae-m6", TODAY + timedelta(days=200), motif, token=ASSIST, dry=True, delegation=DEL_I)[0]
         for motif in ("motif\u200bcache", "\u202emotif", "m" * 201)]
show("motif avec un caractere invisible, ou de 201 caracteres -> 422", codes == [422] * 3, codes)

print("== Report d'echeance par l'assistant de l'informatique ==")
nouvelle = TODAY + timedelta(days=400)
debut = max_audit()
s, R = reporter("zzae-m2", nouvelle, "  materiel   en bon etat ", token=ASSIST, dry=True, delegation=DEL_I)
CONF = R.get("confirmation") if s == 200 else None
recap = {c["champ"]: c["valeur"] for c in (CONF or {}).get("recapitulatif", [])}
show("simulation : confirmation echeances.reporter, motif normalise, echeance inchangee", CONF is not None
     and R["echeance_precedente"] == (TODAY + timedelta(days=90)).isoformat() and R["echeance"] == nouvelle.isoformat()
     and recap == {"id_externe": "zzae-m2", "echeance_precedente": (TODAY + timedelta(days=90)).isoformat(),
                   "echeance": nouvelle.isoformat(), "motif": "materiel en bon etat"}
     and echeance(M["2"]) == TODAY + timedelta(days=90), (s, R))
lignes = [a for a in audit_depuis(debut) if a.action == "api_echeance_report_simulation"]
show("simulation tracee par les dates seulement (jamais le motif), compte delegant, IP", len(lignes) == 1
     and lignes[0].target == f"assets/{M['2']}" and "bon etat" not in (lignes[0].detail or "")
     and f"pour sec_ae_info, delegation {ID_DEL['sec_ae_info']}" in (lignes[0].detail or "") and bool(lignes[0].ip),
     [(a.target, a.detail) for a in lignes])
s, C = carte(CONF, "sec_ae_info")
lc = {l["champ"]: l["valeur"] for l in (C or {}).get("recapitulatif") or []}
show("carte : materiel decrit (relu par Kikan), entite du materiel", s == 200 and C["libelle"] == OPERATIONS["echeances.reporter"]
     and C["recapitulatif"][0]["champ"] == "materiel" and "ZZAE-ID-2" in (lc.get("materiel") or "")
     and C["entite"] == "Filiale fictive A", (s, C))
debut = max_audit()
s, RECU = cliquer(CONF, "sec_ae_info")
with Session(engine) as ses:
    hist = ses.exec(select(EcheanceReport).where(EcheanceReport.asset_id == M["2"]).order_by(EcheanceReport.id)).all()
lignes = [a for a in audit_depuis(debut) if a.action.startswith("api_")]
show("clic -> echeance reportee, historique avec motif et jeton", s == 200 and echeance(M["2"]) == nouvelle and len(hist) == 1
     and hist[0].motif == "materiel en bon etat" and hist[0].par == "api:ZZAE Assistant"
     and hist[0].ancienne == TODAY + timedelta(days=90), (s, RECU, [(h.ancienne, h.nouvelle, h.par) for h in hist]))
show("audit du clic : deux identites, dates sans motif", [(a.action, a.target, a.confirme_par) for a in lignes]
     == [("api_echeance_report", f"assets/{M['2']}", "sec_ae_info")]
     and not any("bon etat" in (a.detail or "") for a in lignes), [(a.action, a.target, a.detail) for a in lignes])
relecture(CONF, DEL_I, "modifie")
s, r = reporter("zzae-m2", nouvelle, token=ASSIST, dry=True, delegation=DEL_I)
show("meme echeance -> 409, pas de confirmation", s == 409 and r["detail"] == DEJA_CETTE_ECHEANCE, (s, r))
s1, r1 = reporter("zzae-m3", TODAY - timedelta(days=1), token=ASSIST, dry=True, delegation=DEL_I)
s2, r2 = reporter("zzae-m3", TODAY + timedelta(days=2000), token=ASSIST, dry=True, delegation=DEL_I)
s3, r3 = reporter("zzae-m3", "pas une date", token=ASSIST, dry=True, delegation=DEL_I)
show("echeance passee, au-dela de 5 ans ou invalide -> 422", s1 == s2 == s3 == 422 and r1["detail"] == DANS_LE_PASSE
     and r2["detail"] == TROP_LOIN, (s1, r1, s2, r2, s3))
changer(Asset, M["4"], statut=AssetStatus.rendu)
s, r = reporter("zzae-m4", TODAY + timedelta(days=200), token=ASSIST, dry=True, delegation=DEL_I)
show("materiel rendu -> 409", s == 409 and r["detail"] == PLUS_A_RENOUVELER, (s, r))
s1, r1 = reporter("zzae-inconnu", TODAY + timedelta(days=200), token=ASSIST, dry=True, delegation=DEL_I)
show("materiel inconnu -> 404", s1 == 404, (s1, r1))

print("== Report : situation changee avant le clic, remplacement, droit retire ==")
for champ, valeur in (("modele", "MX"), ("identifiant_interne", "ZZAE-ID-X"), ("echeance_renouvellement", TODAY + timedelta(days=30)),
                      ("statut", AssetStatus.affecte)):
    s, R = reporter("zzae-m3", TODAY + timedelta(days=300), token=ASSIST, dry=True, delegation=DEL_I)
    CONF = R.get("confirmation") if s == 200 else None
    avant = changer(Asset, M["3"], **{champ: valeur})
    attendue = echeance(M["3"])
    s2, _ = cliquer(CONF, "sec_ae_info")
    _, C = carte(CONF, "sec_ae_info")
    changer(Asset, M["3"], **avant)
    show(f"materiel modifie avant le clic ({champ}) -> 409 situation_modifiee, rien ecrit", CONF is not None and s2 == 409
         and C["motif"] == "situation_modifiee" and attendue == (valeur if champ == "echeance_renouvellement"
                                                                   else TODAY + timedelta(days=90)), (s, s2))
s1, R1 = reporter("zzae-m3", TODAY + timedelta(days=300), token=ASSIST, dry=True, delegation=DEL_I)
s2, R2 = reporter("zzae-m3", TODAY + timedelta(days=310), token=ASSIST, dry=True, delegation=DEL_I)
C1, C2 = R1.get("confirmation"), R2.get("confirmation")
show("nouveau report du meme materiel : le precedent est remplace", statut_conf(C1) == ("annulee", "remplacee")
     and statut_conf(C2) == ("en_attente", None), (statut_conf(C1), statut_conf(C2)))
role_force("sec_ae_info", "rh", True)
try:
    s, r = cliquer(C2, "sec_ae_info")
    _, C = carte(C2, "sec_ae_info")
finally:
    role_force("sec_ae_info", "informatique", False)
show("role passe a rh avant le clic : 403, rien ecrit", s == 403 and C["statut"] == "annulee"
     and echeance(M["3"]) == TODAY + timedelta(days=90), (s, r, C and C["motif"]))

print("== Verrou du materiel : report concurrent pendant le clic ==")
s, R = reporter("zzae-m5", TODAY + timedelta(days=300), token=ASSIST, dry=True, delegation=DEL_I)
CONF = R.get("confirmation") if s == 200 else None
pret = threading.Event()


def reporter_ailleurs(ses):
    a = ses.exec(select(Asset).where(Asset.id == M["5"]).with_for_update()).one()
    a.echeance_renouvellement = TODAY + timedelta(days=120)
    ses.add(a)


t = tenir_verrou(reporter_ailleurs, pret)
pret.wait(10)
debut_clic = time.monotonic()
s2, _ = cliquer(CONF, "sec_ae_info")
attente = time.monotonic() - debut_clic
t.join()
_, C = carte(CONF, "sec_ae_info")
show("echeance changee pendant le clic (verrou tenu) : le clic attend, relit -> 409, l'autre report reste", CONF is not None
     and s2 == 409 and C["motif"] == "situation_modifiee" and attente >= 1.0
     and echeance(M["5"]) == TODAY + timedelta(days=120), (s2, round(attente, 2)))

print("== Assistant a jeton limite a ZZAEA : materiel de ZZAEB ==")
s, r = adm("POST", "/integrations/tokens", {"nom": "ZZAE Assistant limite A", "source": SRC, "droits": TOUS,
                                            "portee_globale": False, "entites": [ENT["ZZAEA"]], "jours": 1,
                                            "usage": "assistant", "roles_delegants": ["informatique"]})
ASSIST_L, TID_L = (r["jeton"], r["id"]) if s == 201 else (None, None)
s, r = call("POST", "/delegations", {"token_id": TID_L}, cookie=JWT["sec_ae_info"])
DEL_L = r["delegation"] if s == 201 else None
s1, r1 = reporter("zzae-mB", TODAY + timedelta(days=200), token=ASSIST_L, dry=True, delegation=DEL_L)
s2, r2 = reporter("zzae-inconnu", TODAY + timedelta(days=200), token=ASSIST_L, dry=True, delegation=DEL_L)
show("materiel hors perimetre ou inconnu -> meme 404", s1 == s2 == 404 and r1 == r2, (s1, r1, s2, r2))

print("== Report : bornes exactes (jour de l'organisation) ==")
J = jour_local()
s1, r1 = reporter("zzae-m6", J, token=ASSIST, dry=True, delegation=DEL_I)
s2, r2 = reporter("zzae-m6", echeance_max(J), token=ASSIST, dry=True, delegation=DEL_I)
s3, r3 = reporter("zzae-m6", J - timedelta(days=1), token=ASSIST, dry=True, delegation=DEL_I)
s4, r4 = reporter("zzae-m6", echeance_max(J) + timedelta(days=1), token=ASSIST, dry=True, delegation=DEL_I)
show("aujourd'hui et aujourd'hui + 5 ans -> 200 ; la veille et le lendemain de la borne -> 422", s1 == s2 == 200
     and s3 == s4 == 422 and r3["detail"] == DANS_LE_PASSE and r4["detail"] == TROP_LOIN, (s1, s2, s3, s4))

print("== Materiel par PUT et _batch : echeance ecrite a la creation seulement, fiche close ==")


def historique(asset_id):
    with Session(engine) as ses:
        return len(ses.exec(select(EcheanceReport).where(EcheanceReport.asset_id == asset_id)).all())


AUTRE = (J + timedelta(days=700)).isoformat()
debut = max_audit()
s, r = call("PUT", "/v1/assets/zzae-m1", {"type": "ZZAE portable", "echeance_renouvellement": AUTRE}, bearer=OUTIL)
show("PUT d'un materiel existant, echeance seule : inchange, signalee (champs_ignores), ni ecrite ni historisee", s == 200
     and r["resultat"] == "inchange" and r.get("champs_ignores") == ["echeance_renouvellement"]
     and echeance(M["1"]) == TODAY + timedelta(days=90) and historique(M["1"]) == 0, (s, r))
s, r = call("PUT", "/v1/assets/zzae-m1", {"type": "ZZAE portable", "modele": "M1 bis", "echeance_renouvellement": AUTRE},
            bearer=OUTIL)
show("PUT avec un autre changement : modele ecrit, echeance ignoree", s == 200 and r["resultat"] == "modifie"
     and r.get("champs_ignores") == ["echeance_renouvellement"] and echeance(M["1"]) == TODAY + timedelta(days=90), (s, r))
show("aucun report trace par une mise a jour", not [a for a in audit_depuis(debut) if a.action.startswith("api_echeance")])
s, R = call("PUT", "/v1/assets/zzae-m1?dry_run=true", {"type": "ZZAE portable", "modele": "M1 ter",
                                                        "echeance_renouvellement": AUTRE}, bearer=ASSIST, delegation=DEL_I)
CONF = R.get("confirmation") if s == 200 and isinstance(R, dict) else None
_, C = carte(CONF, "sec_ae_info")
lc = {l["champ"]: l for l in (C or {}).get("recapitulatif") or []}
ech = lc.get("echeance_renouvellement") or {}
show("carte d'une modification par l'assistant : echeance marquee ignoree, avec la proposition", CONF is not None
     and ech.get("ignoree") is True and ech.get("propose") == AUTRE
     and ech.get("valeur") == (TODAY + timedelta(days=90)).isoformat(), (s, ech))
s, r = call("POST", "/v1/assets/_batch", {"items": [
    {"id_externe": "zzae-m1", "type": "ZZAE portable", "modele": "M1 bis", "echeance_renouvellement": AUTRE},
    {"id_externe": "zzae-np", "type": "ZZAE portable", "numero_serie": "ZZAE-SN-NP", "entite_code": "ZZAEA",
     "echeance_renouvellement": (J - timedelta(days=1)).isoformat()},
    {"id_externe": "zzae-nm", "type": "ZZAE portable", "numero_serie": "ZZAE-SN-NM", "entite_code": "ZZAEA",
     "echeance_renouvellement": echeance_max(J).isoformat()}]}, bearer=OUTIL)
res = r.get("resultats") if s == 200 else None
show("_batch : existant ignore, creation passee refusee (le lot continue), creation a + 5 ans ecrite", res is not None
     and res[0]["resultat"] == "inchange" and res[0].get("champs_ignores") == ["echeance_renouvellement"]
     and res[1]["resultat"] == "refuse" and res[1]["message"] == DANS_LE_PASSE and res[2]["resultat"] == "cree"
     and echeance(res[2]["id"]) == echeance_max(J), (s, r))
s1, r1 = call("PUT", "/v1/assets/zzae-n1", {"type": "ZZAE portable", "numero_serie": "ZZAE-SN-N1", "entite_code": "ZZAEA",
                                            "echeance_renouvellement": (J - timedelta(days=1)).isoformat()}, bearer=OUTIL)
s2, r2 = call("PUT", "/v1/assets/zzae-n1", {"type": "ZZAE portable", "numero_serie": "ZZAE-SN-N1", "entite_code": "ZZAEA",
                                            "echeance_renouvellement": (echeance_max(J) + timedelta(days=1)).isoformat()},
              bearer=OUTIL)
with Session(engine) as ses:
    cree = ses.exec(select(Asset).where(Asset.numero_serie == "ZZAE-SN-N1")).first()
show("PUT d'une creation : echeance passee ou au-dela de 5 ans -> 422, rien cree", s1 == s2 == 422
     and r1["detail"] == DANS_LE_PASSE and r2["detail"] == TROP_LOIN and cree is None, (s1, r1, s2, r2))
s, r = call("PUT", "/v1/assets/zzae-n1", {"type": "ZZAE portable", "numero_serie": "ZZAE-SN-N1", "entite_code": "ZZAEA",
                                          "echeance_renouvellement": J.isoformat()}, bearer=OUTIL)
show("PUT d'une creation : echeance aujourd'hui -> cree", s == 200 and r["resultat"] == "cree" and echeance(r["id"]) == J, (s, r))
s1, r1 = call("PUT", "/v1/assets/zzae-m4", {"type": "ZZAE portable", "modele": "M4 bis"}, bearer=OUTIL)
s2, r2 = call("PUT", "/v1/assets/zzae-m4", {"type": "ZZAE portable", "modele": "M4"}, bearer=OUTIL)
with Session(engine) as ses:
    modele = ses.get(Asset, M["4"]).modele
show("materiel rendu : modification refusee (fiche close), renvoi identique inchange", s1 == s2 == 200
     and r1["resultat"] == "refuse" and r1["message"] == FICHE_CLOSE and r2["resultat"] == "inchange" and modele == "M4",
     (r1, r2, modele))

print("== Echeance maximale reglee : refus 422 sur creation /v1 et autres refus inchanges ==")
s_cfg, cfg_ren = adm("GET", "/parametres/renouvellements")
assert s_cfg == 200, (s_cfg, cfg_ren)


def regler_echeance_max(valeur):
    return adm("PUT", "/parametres/renouvellements", {
        "echeance_max_mois": valeur,
        "horizon_defaut_mois": cfg_ren["horizon_defaut_mois"],
        "horizon_max_mois": cfg_ren["horizon_max_mois"],
    })[0]


def asset_par_serie(serie):
    with Session(engine) as ses:
        return ses.exec(select(Asset).where(Asset.numero_serie == serie)).first()


assert regler_echeance_max(12) == 200
s_12, r_12 = call("PUT", "/v1/assets/zzae-max12", {
    "type": "ZZAE portable", "numero_serie": "ZZAE-SN-MAX12", "entite_code": "ZZAEA",
    "echeance_renouvellement": echeance_max(J, 48).isoformat(),
}, bearer=OUTIL)
show("maximum 12 : creation a +48 mois -> 422, message 12 mois, rien cree",
     s_12 == 422 and r_12.get("detail") == _message_trop_loin(12)
     and "12 mois" in r_12.get("detail", "") and asset_par_serie("ZZAE-SN-MAX12") is None,
     (s_12, r_12))

assert regler_echeance_max(120) == 200
s_130, r_130 = call("PUT", "/v1/assets/zzae-max130", {
    "type": "ZZAE portable", "numero_serie": "ZZAE-SN-MAX130", "entite_code": "ZZAEA",
    "echeance_renouvellement": echeance_max(J, 130).isoformat(),
}, bearer=OUTIL)
show("maximum 120 : creation a +130 mois -> 422, message 120 mois, rien cree",
     s_130 == 422 and r_130.get("detail") == _message_trop_loin(120)
     and asset_par_serie("ZZAE-SN-MAX130") is None, (s_130, r_130))
s_100, r_100 = call("PUT", "/v1/assets/zzae-max100", {
    "type": "ZZAE portable", "numero_serie": "ZZAE-SN-MAX100", "entite_code": "ZZAEA",
    "echeance_renouvellement": echeance_max(J, 100).isoformat(),
}, bearer=OUTIL)
show("maximum 120 : creation a +100 mois -> cree",
     s_100 == 200 and r_100.get("resultat") == "cree"
     and asset_par_serie("ZZAE-SN-MAX100") is not None, (s_100, r_100))

with Session(engine) as ses:
    for ligne in ses.exec(select(Setting).where(
            Setting.key.in_(("renouvellement_echeance_max_mois",)))).all():
        ses.delete(ligne)
    ses.commit()
s_def, r_def = call("PUT", "/v1/assets/zzae-default", {
    "type": "ZZAE portable", "numero_serie": "ZZAE-SN-DEFAULT", "entite_code": "ZZAEA",
    "echeance_renouvellement": (echeance_max(J, 60) + timedelta(days=1)).isoformat(),
}, bearer=OUTIL)
show("reglage absent : meme 422 et meme message 5 ans qu'aujourd'hui, rien cree",
     s_def == 422 and r_def.get("detail") == TROP_LOIN
     and asset_par_serie("ZZAE-SN-DEFAULT") is None, (s_def, r_def))
s_autre, r_autre = call("PUT", "/v1/assets/zzae-m4", {
    "type": "ZZAE portable", "modele": "M4 max",
}, bearer=OUTIL)
show("autre refus hors echeance : reponse inchangee (200, refuse, fiche close)",
     s_autre == 200 and r_autre.get("resultat") == "refuse"
     and r_autre.get("message") == FICHE_CLOSE, (s_autre, r_autre))
adm("PUT", "/parametres/renouvellements", {
    "echeance_max_mois": cfg_ren["echeance_max_mois"],
    "horizon_defaut_mois": cfg_ren["horizon_defaut_mois"],
    "horizon_max_mois": cfg_ren["horizon_max_mois"],
})

print("== Retrait d'echeance par l'assistant de l'informatique (#758-5) ==")


def materiel_zz_test(cle, entite="ZZAEA", ech=TODAY + timedelta(days=90)):
    """Materiel fictif ZZ-TEST-* lie a l'espace du compte sec_ae_info pour l'assistant."""
    corps = {"type": "ZZ-TEST portable", "marque": "ZZ-TEST", "modele": "RET-" + cle,
             "numero_serie": "ZZ-TEST-RET-SN-" + cle, "identifiant_interne": "ZZ-TEST-RET-ID-" + cle,
             "entite_id": ENT[entite], "echeance_renouvellement": ech.isoformat() if ech else None}
    s, r = adm("POST", "/assets", corps)
    if s not in (200, 201):
        return None
    with Session(engine) as ses:
        ses.add(ExternalLink(systeme=f"{SRC}#{IDS_COMPTES['sec_ae_info']}", objet="asset",
                             externe_id="zz-test-ret-" + cle, kikan_id=r["id"]))
        ses.commit()
    return r["id"]


R1 = materiel_zz_test("1")
R2 = materiel_zz_test("2")
RB = materiel_zz_test("B", "ZZAEB")
R0 = materiel_zz_test("0", ech=None)
show("materiels fictifs de retrait crees (avec echeance, hors perimetre, sans echeance)",
     all([R1, R2, RB, R0]), (R1, R2, RB, R0))

debut = max_audit()
s, R = reporter("zz-test-ret-1", None, "  ZZ-TEST-MOTIF   hors cycle ", token=ASSIST, dry=True, delegation=DEL_I)
CONF = R.get("confirmation") if s == 202 else None
recap = {c["champ"]: c["valeur"] for c in (CONF or {}).get("recapitulatif", [])}
show("retrait simulation (dry_run) : 202 RetraitEcheanceSimuleOut avec carte, ancienne date, motif normalise, rien ecrit",
     s == 202 and R.get("simulation") is True and R.get("resultat") == "modifie"
     and R.get("id") == R1 and R.get("id_externe") == "zz-test-ret-1"
     and "echeance" not in R
     and CONF is not None and R["echeance_precedente"] == (TODAY + timedelta(days=90)).isoformat()
     and recap["echeance"] == "Plus de suivi de renouvellement"
     and recap["motif"] == "ZZ-TEST-MOTIF hors cycle"
     and echeance(R1) == TODAY + timedelta(days=90), (s, R))
s, C = carte(CONF, "sec_ae_info")
lc = {l["champ"]: l["valeur"] for l in (C or {}).get("recapitulatif") or []}
show("retrait carte : mention 'Plus de suivi de renouvellement', ancienne date et motif",
     s == 200 and lc.get("echeance") == "Plus de suivi de renouvellement"
     and lc.get("echeance_precedente") == (TODAY + timedelta(days=90)).isoformat()
     and lc.get("motif") == "ZZ-TEST-MOTIF hors cycle", (s, lc))
s, RECU = cliquer(CONF, "sec_ae_info")
with Session(engine) as ses:
    hist = ses.exec(select(EcheanceReport).where(EcheanceReport.asset_id == R1).order_by(EcheanceReport.id)).all()
lignes = [a for a in audit_depuis(debut) if a.action.startswith("api_echeance")]
show("retrait clic : echeance vide, ligne EcheanceReport avec ancienne date, motif absent de l'audit",
     s == 200 and RECU["resultat"] == "modifie" and echeance(R1) is None and len(hist) == 1
     and hist[0].ancienne == TODAY + timedelta(days=90) and hist[0].nouvelle is None
     and hist[0].motif == "ZZ-TEST-MOTIF hors cycle" and hist[0].par == "api:ZZAE Assistant"
     and len(lignes) == 2 and all("ZZ-TEST-MOTIF" not in (a.detail or "") and "hors cycle" not in (a.detail or "")
                                  for a in lignes),
     (s, [(h.ancienne, h.nouvelle, h.par) for h in hist], [(a.action, a.detail) for a in lignes]))

nouvelle_apres = TODAY + timedelta(days=250)
s, R = reporter("zz-test-ret-1", nouvelle_apres, "reprise suivi", token=ASSIST, dry=True, delegation=DEL_I)
CONF = R.get("confirmation") if s == 200 else None
show("apres retrait : une nouvelle date repond 200 ReportEcheanceOut et passe par une carte (echeance_precedente None)",
     s == 200 and CONF is not None and R["simulation"] is True and R["resultat"] == "modifie"
     and R["id"] == R1 and R["id_externe"] == "zz-test-ret-1"
     and R["echeance_precedente"] is None and R["echeance"] == nouvelle_apres.isoformat()
     and echeance(R1) is None, (s, R))
s, _ = cliquer(CONF, "sec_ae_info")
show("apres retrait : clic enregistre la nouvelle date", s == 200 and echeance(R1) == nouvelle_apres, (s, echeance(R1)))

s, r = reporter("zz-test-ret-1", None, "retrait par outil", token=OUTIL)
show("retrait par jeton outil (echeance: null) -> 403", s == 403 and echeance(R1) == nouvelle_apres, (s, r))

s1, r1 = reporter("zz-test-ret-B", None, "hors perimetre", token=ASSIST_L, dry=True, delegation=DEL_L)
s2, r2 = reporter("zz-test-inconnu", None, "inexistant", token=ASSIST_L, dry=True, delegation=DEL_L)
show("retrait : 404 identique pour materiel inexistant et hors perimetre", s1 == s2 == 404 and r1 == r2, (s1, r1, s2, r2))

s, R = reporter("zz-test-ret-2", None, "changement concurrent", token=ASSIST, dry=True, delegation=DEL_I)
CONF = R.get("confirmation") if s == 202 else None
avant = changer(Asset, R2, echeance_renouvellement=TODAY + timedelta(days=45))
s2, _ = cliquer(CONF, "sec_ae_info")
_, C = carte(CONF, "sec_ae_info")
show("retrait : echeance modifiee entre carte et clic -> 409 situation_modifiee, rien ecrit",
     CONF is not None and s2 == 409 and C["motif"] == "situation_modifiee"
     and echeance(R2) == TODAY + timedelta(days=45), (s, s2, C and C["motif"]))

s, r = reporter("zz-test-ret-0", None, "deja sans echeance", token=ASSIST, dry=True, delegation=DEL_I)
show("retrait sur materiel sans echeance (echeance: null) -> 409 sans carte",
     s == 409 and r.get("detail") == DEJA_CETTE_ECHEANCE and "confirmation" not in r, (s, r))

print("== Purge RGPD : acces d'un salarie purge ==")
P_ID = ID["zzae-purge"]
s, r = ecran_acces(P_ID, APP["g2"], True, "purge")
ACC_P = r["id"] if s == 201 else None
with Session(engine) as ses:
    u = ses.get(User, P_ID)
    u.statut, u.date_sortie = EmployeeStatus.sorti, date(2000, 1, 1)
    ses.add(u)
    ses.commit()
    purge_mod.purger(ses, "test", ids=[P_ID], today=date(2100, 1, 1))
with Session(engine) as ses:
    liens = ses.exec(select(ExternalLink).where(ExternalLink.objet == "user", ExternalLink.kikan_id == P_ID)).all()
    reste = ses.get(UserApplication, ACC_P) if ACC_P else None
s1, _ = acces_v1("zzae-purge", token=OUTIL)
s2, _ = retirer(ACC_P, token=ASSIST, dry=True, delegation=DEL_I)
s3, _ = attribuer("zzae-purge", APP["g"], token=ASSIST, dry=True, delegation=DEL_I)
show("salarie purge : acces efface, identifiants externes effaces, lecture et ecritures -> 404", ACC_P and reste is None
     and liens == [] and s1 == s2 == s3 == 404, (s1, s2, s3, len(liens)))

print("== Donnees personnelles ==")
with Session(engine) as ses:
    contenus = [c.contenu for c in ses.exec(select(Confirmation).where(Confirmation.statut == "en_attente")).all()]
    audits = [a for a in ses.exec(select(AuditLog).where(AuditLog.action.like("api_acces%") | AuditLog.action.like("api_echeance%")))]
show("aucune confirmation en attente ne garde le nom ou la description du materiel lus pour l'empreinte",
     not any("ZZAE-SN-" in json.dumps(c or {}) or "FICTIF" in json.dumps(c or {}) for c in contenus))
show("journal des acces et des reports : ni nom, ni note, ni motif", audits and all(
    sans_nom(f"{a.target} {a.detail}") and "niveau" not in (a.detail or "") and "bon etat" not in (a.detail or "")
    for a in audits), [(a.action, a.detail) for a in audits][:3])

print("== Bilan ==")
print("ECHECS : %d" % fails)
sys.exit(1 if fails else 0)
