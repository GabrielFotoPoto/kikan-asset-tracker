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

"""Controle HTTP des lectures /v1 du journal d'audit et des revues d'acces (lot 1f, partie 1), sur la pile de test isolee.

Roles et types de jeton, portee globale exigee, 404 indiscernables, minimisation, traces, lectures concurrentes,
recherche par POST sans confirmation ni terme journalise, aucune ecriture possible. Donnees fictives, nettoyees a la fin.
"""
import json
import os
import secrets
import sys
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

from sqlalchemy import delete, func
from sqlmodel import Session, select

from app.audit import audit as ecrire_audit
from app.audit_revues_regles import DROITS, DROITS_COMMUNS
from app.db import engine
from app.models import (Account, AccountScope, ApiDelegation, ApiToken, ApiTokenScope, Application, AuditLog, EmployeeStatus,
                        Entite, RevueAcces, RevueLigne, User, UserApplication)

BASE = os.environ.get("TEST_BASE_URL", "http://localhost:8000")
MARQUEUR = "ZZ1F" + secrets.token_hex(4).upper()
SECRET_TEST = secrets.token_urlsafe(24)
ABSENT = 2_147_483_647
LECTURES_SIMULTANEES = 5
echecs = 0


def verifier(libelle, condition):
    global echecs
    echecs += not condition
    print(("PASS " if condition else "FAIL ") + libelle)


def appel(methode, chemin, corps=None, *, cookie=None, jeton=None, delegation=None):
    headers = {"Content-Type": "application/json"}
    if cookie:
        headers.update({"Cookie": "kikan_session=" + cookie, "X-Kikan-Request": "1"})
    if jeton:
        headers["Authorization"] = "Bearer " + jeton
    if delegation:
        headers["X-Kikan-Delegation"] = delegation
    data = json.dumps(corps).encode() if corps is not None else None
    requete = urllib.request.Request(BASE + chemin, data=data, method=methode, headers=headers)
    try:
        reponse = urllib.request.urlopen(requete, timeout=60)
    except urllib.error.HTTPError as erreur:
        reponse = erreur
    with reponse:
        contenu = reponse.read()
        if reponse.headers.get_content_type() == "application/json":
            contenu = json.loads(contenu)
        return reponse.status, contenu


def connexion(nom, mot_de_passe):
    statut, corps = appel("POST", "/auth/login", {"username": nom, "password": mot_de_passe})
    assert statut == 200, f"Connexion de test refusee ({statut})"
    return corps["access_token"]


def inserer(session, *lignes):
    session.add_all(lignes)
    session.flush()


def donnees(session):
    dedans = Entite(code=MARQUEUR + "A", nom=MARQUEUR + "A")
    dehors = Entite(code=MARQUEUR + "B", nom=MARQUEUR + "B")
    inserer(session, dedans, dehors)
    interne = User(nom=MARQUEUR, prenom="Dedans", matricule=MARQUEUR + "MI", entite_id=dedans.id, service=MARQUEUR + " Service")
    sorti = User(nom=MARQUEUR, prenom="Sorti", matricule=MARQUEUR + "MS", entite_id=dedans.id, statut=EmployeeStatus.sorti)
    externe = User(nom=MARQUEUR, prenom="Dehors", matricule=MARQUEUR + "MD", entite_id=dehors.id)
    appli = Application(nom=MARQUEUR + " ERP", revue_periode_mois=3)
    inserer(session, interne, sorti, externe, appli)
    inserer(session, *[UserApplication(user_id=u.id, application_id=appli.id, note=MARQUEUR + " precision",
                                       attribue_par="compte_fictif") for u in (interne, sorti, externe)])
    cloturee = RevueAcces(titre=MARQUEUR + " cloturee", statut="cloturee", cree_par="compte_fictif",
                          cloture_par="compte_fictif", cloture_le=datetime.utcnow(), perimetre={"entites": [], "applications": []})
    hors = RevueAcces(titre=MARQUEUR + " hors", cree_par="compte_fictif", perimetre={"entites": [dehors.id], "applications": []})
    inserer(session, cloturee, hors)
    for revue, salarie in ((cloturee, interne), (cloturee, externe), (hors, externe)):
        inserer(session, RevueLigne(revue_id=revue.id, user_id=salarie.id, entite_id=salarie.entite_id,
                                    matricule=salarie.matricule, application=appli.nom, note=MARQUEUR + " precision",
                                    decision="a_retirer", commentaire=MARQUEUR + " commentaire", decide_par="compte_fictif",
                                    decide_le=datetime.utcnow(), retrait="a_faire" if revue is cloturee else None))
    ids = {"entite": dedans.id, "entite_hors": dehors.id, "application": appli.id, "revue": cloturee.id, "revue_hors": hors.id}
    session.commit()
    return ids


def identifiants(admin, ids, nom, droits, *, globale=False, usage="outil", roles=()):
    corps = {"nom": MARQUEUR + " " + nom, "droits": sorted(droits), "usage": usage, "roles_delegants": list(roles), "jours": 1}
    corps.update({"portee_globale": True} if globale else {"entites": [ids["entite"]]})
    statut, resultat = appel("POST", "/integrations/tokens", corps, cookie=admin)
    assert statut == 201, f"Creation du jeton de test refusee ({statut})"
    return resultat["id"], resultat["jeton"]


def delegation(role, token_id, admin, entite_id, suffixe=""):
    nom = "test_" + MARQUEUR.lower() + "_" + role + suffixe
    compte = {"username": nom, "password": SECRET_TEST, "role": role}
    if role != "informatique":
        compte["entites"] = [entite_id]
    statut, _ = appel("POST", "/auth/accounts", compte, cookie=admin)
    assert statut == 201, f"Compte {role} refuse ({statut})"
    statut, corps = appel("POST", "/delegations", {"token_id": token_id}, cookie=connexion(nom, SECRET_TEST))
    assert statut == 201, f"Delegation {role} refusee ({statut})"
    return corps["delegation"]


def nettoyage():
    with Session(engine) as session:
        tokens = select(ApiToken.id).where(ApiToken.nom.startswith(MARQUEUR))
        comptes = select(Account.id).where(Account.username.startswith("test_" + MARQUEUR.lower() + "_"))
        revues = select(RevueAcces.id).where(RevueAcces.titre.startswith(MARQUEUR))
        salaries = select(User.id).where(User.nom == MARQUEUR)
        for requete in (
            delete(ApiDelegation).where(ApiDelegation.token_id.in_(tokens)),
            delete(ApiTokenScope).where(ApiTokenScope.token_id.in_(tokens)),
            delete(ApiToken).where(ApiToken.id.in_(tokens)),
            delete(AccountScope).where(AccountScope.account_id.in_(comptes)),
            delete(Account).where(Account.id.in_(comptes)),
            delete(RevueLigne).where(RevueLigne.revue_id.in_(revues)),
            delete(RevueAcces).where(RevueAcces.id.in_(revues)),
            delete(UserApplication).where(UserApplication.user_id.in_(salaries)),
            delete(Application).where(Application.nom.startswith(MARQUEUR)),
            delete(User).where(User.id.in_(salaries)),
            delete(Entite).where(Entite.code.startswith(MARQUEUR)),
        ):
            session.execute(requete)
        session.commit()


def routes(ids):
    """(methode, chemin, corps) -> (droit, portee globale exigee)."""
    lignes = f"/v1/revues/{ids['revue']}/lignes/recherche"
    return {
        # Le curseur d'abord : les deux chemins partagent la cle /v1/audit des resultats, la lecture historique doit rester la derniere.
        ("GET", "/v1/audit?apres_seq=0&limit=1"): ("audit_lecture", True),
        ("GET", "/v1/audit?action=api_&limit=5"): ("audit_lecture", True),
        ("GET", "/v1/revues"): ("revues_lecture", False),
        ("GET", f"/v1/revues/{ids['revue']}"): ("revues_lecture", False),
        ("POST", lignes): ("revues_lecture", False),
        ("GET", "/v1/revues/acces"): ("revues_acces_lecture", False),
        ("GET", "/v1/revues/anomalies"): ("revues_acces_lecture", False),
        ("GET", "/v1/revues/periodique"): ("revues_lecture", False),
        ("GET", "/v1/revues/retraits"): ("revues_retraits_lecture", False),
        ("GET", "/v1/parametres/revue-acces"): ("revues_periode_lecture", True),
        ("GET", f"/v1/parametres/revue-acces/applications/{ids['application']}"): ("revues_periode_lecture", True),
    }


def verifier_matrice(ids, profils):
    """Chaque profil (type de jeton, role delegant, portee) sur chaque route : 200 ou 403, jamais autre chose."""
    droits = {"outil": (DROITS, False), "global": (DROITS, True), "ancien": (set(), True),
              "informatique": (DROITS, True), "rh": (DROITS_COMMUNS, False), "lecture": (DROITS_COMMUNS, False)}
    resultats = {}
    for nom, authentification in profils.items():
        accordes, globale = droits[nom]
        for (methode, chemin), (droit, portee) in routes(ids).items():
            statut, corps = appel(methode, chemin, {"q": "Dedans"} if methode == "POST" else None, **authentification)
            attendu = 200 if droit in accordes and (globale or not portee) else 403
            verifier(f"{nom} {methode} {chemin} -> {attendu} (recu {statut})", statut == attendu)
            resultats[nom, chemin.split("?")[0]] = corps
    return resultats


def verifier_contenus(ids, r):
    revues = [v for v in r["outil", "/v1/revues"] if v["titre"].startswith(MARQUEUR)]
    verifier("liste des revues limitee au perimetre, sans compte operateur",
             [v["id"] for v in revues] == [ids["revue"]]
             and revues[0]["total"] == 1 and not {"cree_par", "cloture_par"} & revues[0].keys())
    globales = [v["id"] for v in r["global", "/v1/revues"] if v["titre"].startswith(MARQUEUR)]
    verifier("portee globale : les deux revues", sorted(globales) == sorted([ids["revue"], ids["revue_hors"]]))
    detail = r["outil", f"/v1/revues/{ids['revue']}"]
    verifier("detail de revue avec compteurs du perimetre et sans compte", detail["total"] == 1 and detail["a_retirer"] == 1
             and not {"cree_par", "cloture_par"} & detail.keys())
    lignes = r["rh", f"/v1/revues/{ids['revue']}/lignes/recherche"]
    verifier("lignes de revue du perimetre sans texte libre ni reviseur", lignes["total"] == 1
             and lignes["lignes"][0]["salarie"] == "Dedans " + MARQUEUR
             and not {"note", "commentaire", "decide_par"} & lignes["lignes"][0].keys())
    acces_outil = [a for a in r["outil", "/v1/revues/acces"]["rows"] if a["application"].startswith(MARQUEUR)]
    acces_rh = [a for a in r["rh", "/v1/revues/acces"]["rows"] if a["application"].startswith(MARQUEUR)]
    verifier("rapport des acces du perimetre sans precision ni attributeur", len(acces_outil) == 2
             and all(not {"note", "attribue_par"} & a.keys() for a in acces_outil + acces_rh))
    verifier("service visible pour rh, absent pour un jeton outil ou lecture",
             all("service" not in a for a in acces_outil) and all("service" in a for a in acces_rh)
             and all("service" not in a for a in r["lecture", "/v1/revues/acces"]["rows"]))
    anomalies = [a for a in r["outil", "/v1/revues/anomalies"]["anomalies"] if a["application"].startswith(MARQUEUR)]
    verifier("anomalies du perimetre seulement (salarie sorti)", [a["salarie"] for a in anomalies] == ["Sorti " + MARQUEUR])
    retraits = [x for x in r["outil", "/v1/revues/retraits"] if x["revue_id"] == ids["revue"]]
    verifier("retraits du perimetre sans commentaire", [x["matricule"] for x in retraits] == [MARQUEUR + "MI"]
             and "commentaire" not in retraits[0])
    verifier("retraits en portee globale : les deux entites",
             len([x for x in r["global", "/v1/revues/retraits"] if x["revue_id"] == ids["revue"]]) == 2)
    journal = r["global", "/v1/audit"]
    verifier("journal pagine, sans IP ni detail", journal["total"] >= 1 and len(journal["entrees"]) <= 5
             and all(e["action"].startswith("api_") and not {"ip", "detail"} & e.keys() for e in journal["entrees"]))
    reglage = r["global", "/v1/parametres/revue-acces"]
    verifier("reglage de la periode sans compte dans l'historique", all("compte" not in h for h in reglage["historique"]))
    appli = r["global", f"/v1/parametres/revue-acces/applications/{ids['application']}"]
    verifier("periode propre de l'application", appli["periode_mois"] == 3 and appli["application_id"] == ids["application"])
    periodique = r["lecture", "/v1/revues/periodique"]
    verifier("situation periodique lisible par le role lecture", "echeance" in periodique and "applications" in periodique)


def verifier_curseur(profil_global):
    """Lecture incrementale GET /v1/audit?apres_seq=N : ordre croissant par rang, pages sans trou ni doublon, 422, minimisation."""
    prefixe = "zzcur_" + MARQUEUR.lower() + "_"
    for nom, acteur, cible in (("un", "dem-701", "dem-701"), ("deux", "admin", "dem-702"), ("trois", "zzzz_operateur", None),
                               ("quatre", "dem-703", "TKT-2026-0002"), ("cinq", "admin", None)):
        ecrire_audit(acteur, prefixe + nom, target=cible, status=200, detail="detail fictif ZZ")

    def page(apres, limite):
        return appel("GET", f"/v1/audit?action={prefixe}&apres_seq={apres}&limit={limite}", **profil_global)

    statut, p1 = page(0, 2)
    entrees = p1.get("entrees", []) if statut == 200 else []
    rangs = [e.get("chaine_seq") for e in entrees]
    verifier("curseur : premiere page de 2 entrees par rang croissant, avec a_suite et dernier_seq",
             statut == 200 and len(entrees) == 2 and rangs == sorted(rangs) and all(isinstance(r, int) for r in rangs)
             and p1.get("a_suite") is True and p1.get("dernier_seq") == rangs[-1] and p1.get("total") == 5
             and [e["action"].removeprefix(prefixe) for e in entrees] == ["un", "deux"])
    verifier("curseur : chaque entree porte chaine_seq et une chaine_empreinte hexadecimale de 64 caracteres",
             all(len(e.get("chaine_empreinte") or "") == 64 and all(c in "0123456789abcdef" for c in e["chaine_empreinte"])
                 for e in entrees))
    vus, curseur, tours = [], 0, 0
    while tours < 10:
        statut, corps = page(curseur, 2)
        if statut != 200:
            break
        vus += [e["action"].removeprefix(prefixe) for e in corps["entrees"]]
        tours += 1
        if not corps.get("a_suite"):
            break
        curseur = corps["dernier_seq"]
    verifier("curseur : pagination de bout en bout sans trou ni doublon, dans l'ordre d'ecriture",
             vus == ["un", "deux", "trois", "quatre", "cinq"] and tours == 3)
    statut, reste = page(rangs[0], 100)
    verifier("curseur : apres le rang du premier, les 4 suivants en ordre croissant",
             statut == 200 and [e["action"].removeprefix(prefixe) for e in reste["entrees"]] == ["deux", "trois", "quatre", "cinq"]
             and reste["a_suite"] is False and reste["total"] == 4)
    statut, vide = page(rangs[-1] + 1000000, 10)
    verifier("curseur au-dela de la tete : page vide, pas d'erreur", statut == 200 and vide["entrees"] == []
             and vide["dernier_seq"] is None and vide["a_suite"] is False)
    blob = json.dumps(reste, ensure_ascii=False).lower()
    verifier("curseur : aucun IP, detail ni pseudonyme dem-* en clair (minimisation inchangee)",
             "dem-" not in blob and "detail fictif" not in blob
             and all(not {"ip", "detail", "chaine_precedent"} & e.keys() for e in reste["entrees"])
             and any(e["actor"] == "demandeur" for e in p1["entrees"]))
    for valeur in ("-1", "abc", "9223372036854775808", "1.5"):
        statut, corps = appel("GET", f"/v1/audit?apres_seq={valeur}", **profil_global)
        verifier(f"curseur : apres_seq={valeur} refuse en 422 sans detail interne",
                 statut == 422 and "Traceback" not in json.dumps(corps) and "sqlalchemy" not in json.dumps(corps).lower())
    for incompatible in ("tri=id", "sens=asc", "offset=0"):
        statut, corps = appel("GET", f"/v1/audit?apres_seq=0&{incompatible}", **profil_global)
        verifier(f"curseur : {incompatible} refuse avec apres_seq (422)", statut == 422 and "incompatible" in json.dumps(corps))
    statut, ancien = appel("GET", f"/v1/audit?action={prefixe}&limit=50", **profil_global)
    identifiants = [e["id"] for e in ancien.get("entrees", [])]
    verifier("sans apres_seq : comportement historique (id decroissant, dernier_seq et a_suite nuls)",
             statut == 200 and identifiants == sorted(identifiants, reverse=True) and ancien.get("dernier_seq") is None
             and ancien.get("a_suite") is None and ancien.get("total") == 5)
    statut, _ = appel("GET", "/v1/audit?apres_seq=0")
    verifier("curseur sans jeton : 401 comme sans curseur (recu %s)" % statut, statut == 401)


def verifier_refus(ids, outil, globale):
    def lire(methode, chemin, profil=outil, corps=None):
        return appel(methode, chemin, corps, **profil)

    hors, absent = lire("GET", f"/v1/revues/{ids['revue_hors']}"), lire("GET", f"/v1/revues/{ABSENT}")
    verifier("revue hors perimetre et inexistante indiscernables", hors[0] == 404 and hors == absent)
    corps = {"q": ""}
    hors = lire("POST", f"/v1/revues/{ids['revue_hors']}/lignes/recherche", corps=corps)
    absent = lire("POST", f"/v1/revues/{ABSENT}/lignes/recherche", corps=corps)
    verifier("lignes d'une revue hors perimetre et inexistante indiscernables", hors[0] == 404 and hors == absent)
    hors = lire("GET", f"/v1/revues/acces?entite_id={ids['entite_hors']}")
    verifier("rapport des acces : entite hors perimetre et inconnue indiscernables",
             hors[0] == 404 and hors == lire("GET", f"/v1/revues/acces?entite_id={ABSENT}"))
    tous_acces = lire("GET", f"/v1/revues/acces?application_id={ids['application']}&limit=1000")
    page_acces = lire("GET", f"/v1/revues/acces?application_id={ids['application']}&limit=1&offset=1")
    verifier("rapport des acces pagine (count = total, fenetre slice)",
             tous_acces[0] == 200 and tous_acces[1]["count"] == 2 and len(tous_acces[1]["rows"]) == 2
             and page_acces[0] == 200 and page_acces[1]["count"] == 2
             and page_acces[1]["rows"] == tous_acces[1]["rows"][1:2])
    verifier("rapport des acces : bornes limit et offset refusees (422)",
             all(lire("GET", f"/v1/revues/acces?{q}")[0] == 422 for q in ("limit=0", "limit=1001", "offset=-1")))
    statut, _ = lire("GET", f"/v1/parametres/revue-acces/applications/{ABSENT}", globale)
    verifier("application inconnue : 404", statut == 404)
    verifier("identifiant de revue invalide : 422", lire("GET", "/v1/revues/0")[0] == 422)
    terme = MARQUEUR + " Terme Invalide"
    statut, corps = lire("POST", f"/v1/revues/{ids['revue']}/lignes/recherche", corps={"q": terme, "limit": 99999})
    verifier("recherche invalide sans reflexion du terme", statut == 422 and terme not in json.dumps(corps))
    statut, _ = lire("POST", f"/v1/revues/{ids['revue']}/lignes/recherche", corps={"q": "x", "inconnu": 1})
    verifier("champ inconnu refuse", statut == 422)
    # Lancer une revue et regler sa periode existent depuis le lot 1f partie 3 (droit revues_action, confirmation prouvee) :
    # un jeton de lecture est refuse (403 exact, corps valide) ; decisions, cloture et retraits n'existent pas (404 ou 405).
    for methode, chemin, corps in (("POST", "/v1/revues", {}), ("PUT", "/v1/parametres/revue-acces", {"periode_mois": 6})):
        statut, _ = lire(methode, chemin, globale, corps=corps)
        verifier(f"les droits de lecture ne permettent aucune ecriture : {methode} {chemin} -> 403 (recu {statut})", statut == 403)
    for methode, chemin in (("POST", f"/v1/revues/{ids['revue']}/decisions"), ("POST", f"/v1/revues/{ids['revue']}/cloturer"),
                            ("POST", "/v1/revues/retraits/confirmer")):
        statut, _ = lire(methode, chemin, globale, corps={})
        verifier(f"decisions, cloture et retraits restent a l'ecran : {methode} {chemin} -> {statut}", statut in (404, 405))


def verifier_concurrence(globale):
    with Session(engine) as session:
        debut = session.exec(select(func.coalesce(func.max(AuditLog.id), 0))).one()
    with ThreadPoolExecutor(max_workers=LECTURES_SIMULTANEES) as executeur:
        statuts = list(executeur.map(lambda _: appel("GET", "/v1/audit?limit=1", **globale)[0], range(LECTURES_SIMULTANEES)))
    with Session(engine) as session:
        traces = session.exec(select(AuditLog).where(AuditLog.id > debut, AuditLog.action == "api_journal_audit_lu",
                                                     AuditLog.actor == f"api:{MARQUEUR} global")).all()
    verifier("lectures simultanees du journal : toutes servies et chacune tracee",
             statuts == [200] * LECTURES_SIMULTANEES and len(traces) == LECTURES_SIMULTANEES)


def verifier_portee_limitee(ids, admin):
    """Assistant delegue par l'informatique (compte toujours global) sur un jeton a portee limitee : portee commune limitee,
    donc ni journal ni reglage de la periode, sans trace de lecture ; revues et retraits du seul perimetre."""
    id_limite, limite = identifiants(admin, ids, "limite", DROITS, usage="assistant", roles=("informatique",))
    profil = {"jeton": limite, "delegation": delegation("informatique", id_limite, admin, ids["entite"], "_limite")}
    with Session(engine) as session:
        debut = session.exec(select(func.coalesce(func.max(AuditLog.id), 0))).one()
    for chemin in ("/v1/audit", "/v1/audit?action=api_&limit=1", "/v1/parametres/revue-acces",
                   f"/v1/parametres/revue-acces/applications/{ids['application']}"):
        statut, corps = appel("GET", chemin, **profil)
        verifier(f"assistant informatique a portee limitee : GET {chemin} -> 403 (recu {statut})",
                 statut == 403 and "entrees" not in json.dumps(corps))
    with Session(engine) as session:
        traces = session.exec(select(AuditLog).where(AuditLog.id > debut, AuditLog.action == "api_journal_audit_lu")).all()
    verifier("journal refuse : aucune trace de lecture", not traces)
    statut, retraits = appel("GET", "/v1/revues/retraits", **profil)
    verifier("assistant informatique a portee limitee : retraits du seul perimetre", statut == 200
             and [x["matricule"] for x in retraits if x["revue_id"] == ids["revue"]] == [MARQUEUR + "MI"])
    statut, revues = appel("GET", "/v1/revues", **profil)
    verifier("assistant informatique a portee limitee : revues du seul perimetre", statut == 200
             and [v["id"] for v in revues if v["titre"].startswith(MARQUEUR)] == [ids["revue"]])
    hors, absent = (appel("GET", f"/v1/revues/{n}", **profil) for n in (ids["revue_hors"], ABSENT))
    verifier("assistant informatique a portee limitee : revue hors perimetre et inexistante indiscernables",
             hors[0] == 404 and hors == absent)


def verifier_audit(ids, debut):
    with Session(engine) as session:
        lignes = session.exec(select(AuditLog).where(AuditLog.id > debut, AuditLog.actor.startswith(f"api:{MARQUEUR}"))).all()
    traces = {(ligne.actor, ligne.action, ligne.target) for ligne in lignes}
    outil = f"api:{MARQUEUR} outil"
    verifier("lectures nominatives tracees avec des identifiants techniques", {
        (f"api:{MARQUEUR} global", "api_journal_audit_lu", None),
        (outil, "api_revue_lignes_lues", f"revues/{ids['revue']}"),
        (outil, "api_revue_acces_lu", None),
        (outil, "api_revue_anomalies_lues", None),
        (outil, "api_revue_retraits_lus", None),
    } <= traces)
    lectures = [ligne for ligne in lignes if ligne.action.startswith("api_revue") or ligne.action == "api_journal_audit_lu"]
    interdits = ("Dedans", "Sorti", "Dehors", "precision", "commentaire", "compte_fictif")
    verifier("aucun nom de salarie ni texte libre dans les traces", lectures and all(
        mot not in (ligne.detail or "") + (ligne.target or "") for ligne in lectures for mot in interdits))
    verifier("trace d'un jeton outil : le seul identifiant du jeton",
             all((ligne.detail or "").removeprefix("jeton=").isdigit() for ligne in lectures if ligne.actor == outil))
    verifier("trace d'un assistant avec le compte delegant et la delegation", any(
        (ligne.detail or "").partition(", ")[2].startswith("pour test_" + MARQUEUR.lower() + "_rh, delegation ")
        for ligne in lectures if ligne.action == "api_revue_lignes_lues"))
    with Session(engine) as session:
        recherches = session.exec(select(AuditLog).where(AuditLog.id > debut,
                                                         AuditLog.action.like("POST /v1/revues/%/lignes/recherche"))).all()
    verifier("recherche des lignes absente du journal des ecritures (lecture), sauf refus",
             all(ligne.status in (401, 403) for ligne in recherches))


def verifier_masquage_demandeurs(admin, profil_global):
    """Decision DPO : aucun pseudonyme dem-* sur /v1/audit (actor, target, tri=actor, filtre, pagination) ; ecran inchange."""
    st_int_av, integrite_av = appel("GET", "/v1/audit/integrite", **profil_global)
    prefixe = "zzdem_" + MARQUEUR.lower() + "_"
    ecrire_audit("dem-909", prefixe + "login", target="dem-909", status=200, detail="demandeur")
    ecrire_audit("admin", prefixe + "cree", target="dem-101", status=200)
    ecrire_audit("dem-101", prefixe + "ticket", target="TKT-2026-0001", status=200)
    ecrire_audit("dem-a1b2c3d4e5f6", prefixe + "sso", target="dem-a1b2c3d4e5f6", status=200)
    ecrire_audit("zzzz_operateur", prefixe + "op", target="comptes/dem-55", status=200)

    statut, corps = appel("GET", f"/v1/audit?action={prefixe}&limit=50", **profil_global)
    blob = json.dumps(corps, ensure_ascii=False).lower()
    par_action = {e["action"].removeprefix(prefixe): e for e in corps.get("entrees", [])}
    verifier("GET /v1/audit : aucun pseudonyme dem-* dans actor ni target",
             statut == 200 and corps.get("total") == 5 and "dem-" not in blob
             and par_action["login"]["actor"] == "demandeur" and par_action["login"]["target"] == "demandeur"
             and par_action["cree"]["actor"] == "admin" and par_action["cree"]["target"] == "demandeur"
             and par_action["ticket"]["actor"] == "demandeur" and par_action["ticket"]["target"] == "TKT-2026-0001"
             and par_action["sso"]["actor"] == "demandeur" and par_action["sso"]["target"] == "demandeur"
             and par_action["op"]["actor"] == "zzzz_operateur" and par_action["op"]["target"] == "comptes/demandeur")

    # Tri tri=actor asc : toutes les lignes demandeur partagent la cle 'demandeur', departagees uniquement par id
    # (dem-909 insere avant dem-101 et dem-a1b2... : l'ordre ne revele pas 'dem-101' < 'dem-909').
    st_asc, asc = appel("GET", f"/v1/audit?action={prefixe}&tri=actor&sens=asc&limit=50", **profil_global)
    entrees_asc = asc.get("entrees", [])
    acteurs_asc = [e["actor"] for e in entrees_asc]
    dem_asc = [e["action"].removeprefix(prefixe) for e in entrees_asc if e["actor"] == "demandeur"]
    verifier("GET /v1/audit tri=actor asc : meme cle demandeur, ordre relatif des ids non revele",
             st_asc == 200 and "dem-" not in json.dumps(asc).lower()
             and acteurs_asc == ["admin", "demandeur", "demandeur", "demandeur", "zzzz_operateur"]
             and dem_asc == ["login", "ticket", "sso"])

    st_desc, desc = appel("GET", f"/v1/audit?action={prefixe}&tri=actor&sens=desc&limit=50", **profil_global)
    entrees_desc = desc.get("entrees", [])
    acteurs_desc = [e["actor"] for e in entrees_desc]
    dem_desc = [e["action"].removeprefix(prefixe) for e in entrees_desc if e["actor"] == "demandeur"]
    verifier("GET /v1/audit tri=actor desc : meme cle demandeur, ordre relatif des ids non revele",
             st_desc == 200 and "dem-" not in json.dumps(desc).lower()
             and acteurs_desc == ["zzzz_operateur", "demandeur", "demandeur", "demandeur", "admin"]
             and dem_desc == ["sso", "ticket", "login"])

    # Pagination et tentative de filtre par actor=dem-909 (parametre non expose sur /v1/audit).
    st_page, page = appel("GET", f"/v1/audit?action={prefixe}&tri=actor&sens=asc&limit=2&offset=1", **profil_global)
    verifier("GET /v1/audit pagination : total coherent et zero pseudonyme dem-*",
             st_page == 200 and page.get("total") == 5 and len(page.get("entrees", [])) == 2
             and "dem-" not in json.dumps(page).lower())
    st_filtre, filtre = appel("GET", f"/v1/audit?action={prefixe}&actor=dem-909&limit=50", **profil_global)
    verifier("GET /v1/audit : impossible de filtrer sur un pseudonyme dem-<id>",
             st_filtre == 200 and filtre.get("total") == 5 and "dem-" not in json.dumps(filtre).lower())

    # Ecran interne GET /audit (informatique) : inchange, les pseudonymes dem-<id> restent lisibles.
    st_ui, ui = appel("GET", f"/audit?action={prefixe}&limit=50", cookie=admin)
    ui_blob = json.dumps(ui, ensure_ascii=False)
    verifier("ecran interne GET /audit inchange : pseudonymes dem-<id> toujours visibles",
             st_ui == 200 and "dem-909" in ui_blob and "dem-101" in ui_blob and "dem-a1b2c3d4e5f6" in ui_blob)

    st_int, integrite = appel("GET", "/v1/audit/integrite", **profil_global)
    verifier("GET /v1/audit/integrite coherent, inchange et sans pseudonyme dem-*",
             st_int_av == 200 and st_int == 200
             and integrite.get("statut") == integrite_av.get("statut")
             and integrite.get("premiere_rupture_id") == integrite_av.get("premiere_rupture_id")
             and integrite.get("total", 0) >= integrite_av.get("total", 0) + 5
             and "dem-" not in json.dumps(integrite).lower())


def main():
    try:
        with Session(engine) as session:
            debut = session.exec(select(func.coalesce(func.max(AuditLog.id), 0))).one()
            ids = donnees(session)
        admin = connexion(os.environ.get("TEST_ADMIN_USER", "admin"), os.environ["TEST_ADMIN_PASSWORD"])
        _, outil = identifiants(admin, ids, "outil", DROITS)
        _, globale = identifiants(admin, ids, "global", DROITS, globale=True)
        _, ancien = identifiants(admin, ids, "ancien", {"assets_lecture", "applications_lecture"}, globale=True)
        roles = ("informatique", "rh", "lecture")
        id_assistant, assistant = identifiants(admin, ids, "assistant", DROITS, globale=True, usage="assistant", roles=roles)
        profils = {"outil": {"jeton": outil}, "global": {"jeton": globale}, "ancien": {"jeton": ancien}}
        for role in roles:
            profils[role] = {"jeton": assistant, "delegation": delegation(role, id_assistant, admin, ids["entite"])}
        resultats = verifier_matrice(ids, profils)
        if not echecs:
            verifier_contenus(ids, resultats)
        verifier_refus(ids, profils["outil"], profils["global"])
        verifier_concurrence(profils["global"])
        verifier_portee_limitee(ids, admin)
        verifier_masquage_demandeurs(admin, profils["global"])
        verifier_curseur(profils["global"])
        verifier_audit(ids, debut)
    finally:
        nettoyage()
    print(f"ECHECS: {echecs}")
    return int(bool(echecs))


if __name__ == "__main__":
    sys.exit(main())
