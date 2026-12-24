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

"""Controle HTTP des actions /v1 de l'import et des connecteurs (lot 1g, partie 2), sur la pile de test isolee.

A lancer sur l'API configuree avec le jeton GLPI de test (tests/glpi-test.override.yml, voir tests/run_all.sh). Faux GLPI
integre (127.0.0.1:2581), donnees fictives (domaine exemple.test), nettoyees a la fin. Verifie : roles et types de jeton,
portee limitee, simulation sans effet (aucune ecriture dans Kikan ni dans GLPI), carte puis clic, changement concurrent,
rejeu, echec au clic (502 action_echouee), secrets et adresse refuses (422), minimisation, traces.
"""
import base64
import hashlib
import json
import os
import secrets
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from sqlalchemy import delete, func
from sqlmodel import Session, select

from app.apitoken import digest, new_token
from app.connecteurs_actions_regles import DROITS
from app.db import engine
from app.models import (Account, AccountScope, ApiDelegation, ApiToken, ApiTokenScope, Asset, AssetType, AuditAttente, AuditLog, Entite,
                        ExternalLink, ImportLot, IntegrationRun, User)

BASE = os.environ.get("TEST_BASE_URL", "http://localhost:8000")
MARQUEUR = "ZZ1L" + secrets.token_hex(3).upper()
SECRET_TEST = secrets.token_urlsafe(24)
DOMAINE = MARQUEUR.lower() + ".exemple.test"
PORT_GLPI = 2581
URL_GLPI = f"http://127.0.0.1:{PORT_GLPI}"
JETON_GLPI = os.environ.get("KIKAN_GLPI_USER_TOKEN", "")
PRENOM = "Prenomfictif"
TYPE_PC = MARQUEUR + " portable"
ABSENT = 2_147_483_647
echecs = 0


def verifier(libelle, condition):
    global echecs
    echecs += not condition
    print(("PASS " if condition else "FAIL ") + libelle)


# ---------------------------------------------------------------- faux GLPI (meme API que tests/glpi_check.py)
class Glpi:
    def __init__(self):
        self.tables = {"Entity": [{"id": 0, "name": "Root entity", "completename": "Root entity"}],
                       "Profile": [{"id": 1, "name": "Self-Service"}], "Manufacturer": [], "State": [],
                       "ComputerModel": [], "PhoneModel": [], "User": [], "UserEmail": [], "Computer": [], "Phone": []}
        self.seq = 100
        self.refuser = False
        self.appels = []

    def ajouter(self, table, ligne):
        self.seq += 1
        ligne = {"id": self.seq, **ligne}
        self.tables[table].append(ligne)
        return ligne

    def ecritures(self):
        return [(m, p) for m, p in self.appels if m in ("POST", "PUT") and p not in ("initSession", "killSession")]


GLPI = Glpi()


class FauxGlpi(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _envoyer(self, statut, corps):
        brut = json.dumps(corps).encode()
        self.send_response(statut)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(brut)))
        self.end_headers()
        self.wfile.write(brut)

    def _route(self, methode):
        url = urllib.parse.urlparse(self.path)
        chemin = url.path[len("/apirest.php/"):] if url.path.startswith("/apirest.php/") else None
        longueur = int(self.headers.get("Content-Length") or 0)
        corps = json.loads(self.rfile.read(longueur)) if longueur else None
        GLPI.appels.append((methode, chemin))
        if chemin == "initSession":
            if GLPI.refuser or self.headers.get("Authorization") != "user_token " + JETON_GLPI:
                return self._envoyer(401, ["ERROR_GLPI_LOGIN_USER_TOKEN", "refuse"])
            return self._envoyer(200, {"session_token": "FAUSSESESSION"})
        if chemin == "killSession":
            return self._envoyer(200, [])
        table = (chemin or "").split("/")[0]
        if table not in GLPI.tables:
            return self._envoyer(400, ["ERROR_ITEMTYPE_NOT_FOUND_NOR_COMMONDBTM", "inconnu"])
        if methode == "GET":
            lignes = GLPI.tables[table]
            debut, fin = (int(x) for x in urllib.parse.parse_qs(url.query).get("range", ["0-49"])[0].split("-"))
            if lignes and debut >= len(lignes):
                return self._envoyer(400, ["ERROR_RANGE_EXCEED_TOTAL", "depasse"])
            return self._envoyer(206 if len(lignes) > fin + 1 else 200, lignes[debut:fin + 1])
        valeurs = (corps or {}).get("input", {})
        ligne = GLPI.ajouter(table, {k: v for k, v in valeurs.items() if not k.startswith("_")} | {"is_deleted": 0,
                                                                                                   "is_active": 1})
        return self._envoyer(201, {"id": ligne["id"], "message": "ok"})

    def do_GET(self):
        self._route("GET")

    def do_POST(self):
        self._route("POST")

    def do_PUT(self):
        self._route("PUT")


# ---------------------------------------------------------------- client HTTP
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


def identifiants(admin, entite_id, nom, droits, *, globale=True, usage="assistant", roles=()):
    corps = {"nom": MARQUEUR + " " + nom, "droits": sorted(droits), "usage": usage, "roles_delegants": list(roles), "jours": 1}
    corps.update({"portee_globale": True} if globale else {"entites": [entite_id]})
    statut, resultat = appel("POST", "/integrations/tokens", corps, cookie=admin)
    assert statut == 201, f"Creation du jeton de test refusee ({statut})"
    return resultat["id"], resultat["jeton"]


def compte(admin, role, entite_id, suffixe=""):
    nom = "test_" + MARQUEUR.lower() + "_" + role + suffixe
    corps = {"username": nom, "password": SECRET_TEST, "role": role}
    if role != "informatique":
        corps["entites"] = [entite_id]
    statut, _ = appel("POST", "/auth/accounts", corps, cookie=admin)
    assert statut == 201, f"Compte {role} refuse ({statut})"
    return connexion(nom, SECRET_TEST)


def deleguer(cookie, token_id):
    statut, corps = appel("POST", "/delegations", {"token_id": token_id}, cookie=cookie)
    assert statut == 201, f"Delegation refusee ({statut})"
    return corps["delegation"]


def valider(cookie, conf_id):
    statut, carte = appel("GET", "/confirmations/" + conf_id, cookie=cookie)
    if statut != 200:
        return statut, carte, None
    statut, recu = appel("POST", f"/confirmations/{conf_id}/valider", {"empreinte": carte["empreinte"]}, cookie=cookie)
    return statut, recu, carte


def csv64(*codes):
    lignes = ["code;nom;code_parent;actif", *(f"{code};{code} fictive;;oui" for code in codes)]
    return base64.b64encode(("\n".join(lignes) + "\n").encode()).decode()


def traces(debut, action=None):
    with Session(engine) as session:
        requete = select(AuditLog).where(AuditLog.id > debut)
        if action:
            requete = requete.where(AuditLog.action == action)
        return session.exec(requete).all()


def attendre_trace(debut, action, delai=15):
    fin = time.time() + delai
    while time.time() < fin:
        lignes = traces(debut, action)
        if lignes:
            return lignes
        time.sleep(0.5)
    return []


def entites(*codes):
    with Session(engine) as session:
        return set(session.exec(select(Entite.code).where(Entite.code.in_(codes))).all())


def nettoyage():
    with Session(engine) as session:
        tokens = select(ApiToken.id).where(ApiToken.nom.startswith(MARQUEUR))
        comptes = select(Account.id).where(Account.username.startswith("test_" + MARQUEUR.lower() + "_"))
        actifs = select(Asset.id).where(Asset.numero_serie.startswith(MARQUEUR))
        salaries = select(User.id).where(User.nom == MARQUEUR)
        for requete in (
            delete(ApiDelegation).where(ApiDelegation.token_id.in_(tokens)),
            delete(ApiTokenScope).where(ApiTokenScope.token_id.in_(tokens)),
            delete(ApiToken).where(ApiToken.id.in_(tokens)),
            delete(AccountScope).where(AccountScope.account_id.in_(comptes)),
            delete(IntegrationRun).where(IntegrationRun.lance_par.startswith("test_" + MARQUEUR.lower())),
            delete(ImportLot).where(ImportLot.cree_par.startswith("test_" + MARQUEUR.lower())),
            delete(Account).where(Account.id.in_(comptes)),
            delete(ExternalLink).where(ExternalLink.objet == "asset", ExternalLink.kikan_id.in_(actifs)),
            delete(ExternalLink).where(ExternalLink.objet == "user", ExternalLink.kikan_id.in_(salaries)),
            delete(Asset).where(Asset.id.in_(actifs)),
            delete(User).where(User.id.in_(salaries)),
            delete(AssetType).where(AssetType.nom == TYPE_PC),
            delete(Entite).where(Entite.code.startswith(MARQUEUR)),
        ):
            session.execute(requete)
        session.commit()


def preparer_donnees(admin):
    utilisateur = GLPI.ajouter("User", {"name": "login." + MARQUEUR.lower(), "realname": MARQUEUR, "firstname": PRENOM,
                                        "registration_number": MARQUEUR + "M", "is_active": 1, "is_deleted": 0,
                                        "entities_id": 0})
    GLPI.ajouter("UserEmail", {"users_id": utilisateur["id"], "is_default": 1, "email": "glpi@" + DOMAINE})
    poste = GLPI.ajouter("Computer", {"name": "PC-" + MARQUEUR + "-" + PRENOM, "serial": MARQUEUR + "SN1", "otherserial": None,
                                      "users_id": utilisateur["id"], "entities_id": 0, "manufacturers_id": 0,
                                      "computermodels_id": 0, "states_id": 0, "is_deleted": 0, "is_template": 0})
    with Session(engine) as session:
        session.add(AssetType(nom=TYPE_PC))
        entite = Entite(code=MARQUEUR + "E", nom=MARQUEUR + " E")
        session.add(entite)
        session.flush()
        salarie = User(nom=MARQUEUR, prenom="Export", entite_id=entite.id, email="export@" + DOMAINE)
        session.add(salarie)
        session.commit()
        ids = {"entite": entite.id, "salarie": salarie.id, "glpi_user": f"User:{utilisateur['id']}",
               "glpi_pc": f"Computer:{poste['id']}"}
    statut, _ = appel("PUT", "/glpi/config", {"actif": True, "url": URL_GLPI, "verifier_cert": True,
                                              "types_computer": [TYPE_PC], "types_phone": [], "entites": {},
                                              "entite_kikan": ids["entite"], "entite_glpi": 0, "profil": ""}, cookie=admin)
    assert statut == 200, f"Reglage GLPI de test refuse ({statut})"
    return ids


def routes(ids):
    return [
        ("POST", "/v1/import/entites", {"fichier": csv64(MARQUEUR + "A", MARQUEUR + "B"), "strict": False}, 200),
        ("PUT", "/v1/glpi/config", {"profil": "Self-Service"}, 200),
        ("POST", "/v1/glpi/tester", None, 200),
        ("POST", "/v1/glpi/import/apercu", None, 200),
        ("POST", "/v1/glpi/import/appliquer", {"actifs": [{"externe_id": ids["glpi_pc"]}],
                                                "salaries": [{"externe_id": ids["glpi_user"]}]}, 200),
        ("POST", "/v1/glpi/export/apercu", None, 200),
        ("POST", "/v1/glpi/export/appliquer", {"user_ids": [ids["salarie"]]}, 200),
        ("POST", "/v1/ldap/test", None, 409),
        ("POST", "/v1/sso/tester-config", None, 409),
        ("POST", "/v1/webhooks/test", None, 409),
        ("POST", f"/v1/import/lots/{ABSENT}/annuler", None, 404),
    ]


def verifier_matrice(ids, profils):
    simulations = {}
    for nom, auth in profils.items():
        for methode, chemin, corps, attendu_it in routes(ids):
            lecture = chemin.endswith("/apercu")
            statut, reponse = appel(methode, chemin + ("" if lecture else "?dry_run=true"), corps, **auth)
            attendu = attendu_it if nom == "informatique" else 403
            verifier(f"{nom} {methode} {chemin} -> {attendu} (recu {statut})", statut == attendu)
            if statut == 200:
                simulations[chemin] = reponse
    statut, _ = appel("POST", "/v1/glpi/tester", None, **profils["informatique"])
    verifier("assistant sans simulation : 403", statut == 403)
    return simulations


def verifier_simulations(ids, simulations, profil_it):
    texte = json.dumps(simulations)
    interdits = [DOMAINE, PRENOM, MARQUEUR + "M", "login." + MARQUEUR.lower(), "127.0.0.1", "apirest", "@"]
    verifier("simulations et apercus sans nom, e-mail, identifiant de connexion, matricule ni adresse du serveur",
             not any(mot in texte for mot in interdits))
    verifier("aucun jeton GLPI dans les reponses", bool(JETON_GLPI) and JETON_GLPI not in texte)
    verifier("aucune ecriture dans GLPI pendant les simulations", GLPI.ecritures() == [])
    verifier("aucune entite importee pendant la simulation", entites(MARQUEUR + "A", MARQUEUR + "B") == set())
    with Session(engine) as session:
        verifier("aucune synchronisation enregistree", not session.exec(select(IntegrationRun).where(
            IntegrationRun.lance_par.startswith("test_" + MARQUEUR.lower()))).all())
    importe = simulations["/v1/import/entites"]
    verifier("carte de l'import : comptes seulement", importe["apercu"]["creees"] == 2 and importe["apercu"]["erreurs"] == 0
             and "fichier" not in importe["apercu"]
             and [l["champ"] for l in importe["confirmation"]["recapitulatif"]] == ["kind", "strict", "lignes", "creees",
                                                                                    "ignorees", "erreurs", "sha256"])
    apercu = simulations["/v1/glpi/import/apercu"]
    verifier("apercu d'import GLPI : etats et identifiants techniques",
             ids["glpi_pc"] in {a["externe_id"] for a in apercu["actifs"]} and apercu["salaries"]
             and all(set(u) <= {"externe_id", "etat_import", "critere", "importable", "kikan_id", "entite_glpi"}
                     for u in apercu["salaries"]))
    for corps in ({"url": "http://autre." + DOMAINE}, {"verifier_cert": False}, {"jeton": "x"}):
        statut, _ = appel("PUT", "/v1/glpi/config?dry_run=true", corps, **profil_it)
        verifier(f"adresse, certificat ou jeton GLPI refuses par l'API : {list(corps)} -> 422", statut == 422)


def verifier_clics(ids, cookie_it, profil_it, simulations, debut):
    conf = simulations["/v1/glpi/tester"]["confirmation"]["id"]
    avant = len(GLPI.appels)
    statut, recu, carte = valider(cookie_it, conf)
    verifier("test GLPI : connexion au clic seulement, validee", statut == 200 and len(GLPI.appels) > avant
             and "127.0.0.1" not in json.dumps(carte))
    statut, _ = appel("POST", f"/confirmations/{conf}/valider", {"empreinte": carte["empreinte"]}, cookie=cookie_it)
    verifier("rejeu du clic : 409", statut == 409)

    statut, recu, _ = valider(cookie_it, simulations["/v1/glpi/config"]["confirmation"]["id"])
    _, config = appel("GET", "/glpi/config", cookie=cookie_it)
    verifier("reglage GLPI ecrit au clic, adresse inchangee", statut == 200 and config["config"]["profil"] == "Self-Service"
             and config["config"]["url"] == URL_GLPI)

    statut, recu, _ = valider(cookie_it, simulations["/v1/import/entites"]["confirmation"]["id"])
    verifier("import ecrit au clic", statut == 200 and entites(MARQUEUR + "A", MARQUEUR + "B") == {MARQUEUR + "A",
                                                                                                  MARQUEUR + "B"})
    lot_id = int(recu["reference"])

    statut, simulation = appel("POST", "/v1/import/entites?dry_run=true", {"fichier": csv64(MARQUEUR + "C", MARQUEUR + "D")},
                               **profil_it)
    with Session(engine) as session:   # changement concurrent, a l'ecran, entre la simulation et le clic
        session.add(Entite(code=MARQUEUR + "C", nom=MARQUEUR + "C"))
        session.commit()
    statut, _, _ = valider(cookie_it, simulation["confirmation"]["id"])
    _, relu = appel("GET", "/v1/confirmations/" + simulation["confirmation"]["id"], **profil_it)
    verifier("changement concurrent : 409, rien d'importe, situation_modifiee",
             statut == 409 and entites(MARQUEUR + "D") == set() and relu.get("motif") == "situation_modifiee")
    empreinte = hashlib.sha256(base64.b64decode(csv64(MARQUEUR + "C", MARQUEUR + "D"))).hexdigest()[:12]
    verifier("import refuse au clic (409) : aucune trace import_reel pour ce fichier",
             not [l for l in traces(debut, "import_reel") if empreinte in (l.detail or "")])

    statut, simulation = appel("POST", f"/v1/import/lots/{lot_id}/annuler?dry_run=true", None, **profil_it)
    verifier("annulation simulee : les deux entites, rien de supprime encore", statut == 200
             and simulation["resultat"] == "supprime" and entites(MARQUEUR + "A") == {MARQUEUR + "A"})
    statut, _, _ = valider(cookie_it, simulation["confirmation"]["id"])
    verifier("annulation de l'import au clic", statut == 200 and entites(MARQUEUR + "A", MARQUEUR + "B") == set())

    statut, recu, _ = valider(cookie_it, simulations["/v1/glpi/import/appliquer"]["confirmation"]["id"])
    fin = attendre_trace(debut, "api_glpi_import_termine")
    with Session(engine) as session:
        importe = session.exec(select(Asset).where(Asset.numero_serie == MARQUEUR + "SN1")).first()
    verifier("import GLPI lance apres le clic, trace en compteurs", statut == 200 and fin and importe is not None
             and all(PRENOM not in (l.detail or "") for l in fin))

    statut, recu, _ = valider(cookie_it, simulations["/v1/glpi/export/appliquer"]["confirmation"]["id"])
    fin = attendre_trace(debut, "api_glpi_export_termine")
    verifier("export GLPI lance apres le clic : l'utilisateur est cree dans GLPI", statut == 200 and fin
             and any(m == "POST" and p == "User" for m, p in GLPI.ecritures()))

    _, simulation = appel("POST", "/v1/glpi/import/appliquer?dry_run=true",
                          {"actifs": [{"externe_id": ids["glpi_pc"]}], "salaries": []}, **profil_it)
    GLPI.tables["Computer"] = []   # l'element disparait de GLPI entre la simulation et le clic
    statut, _, _ = valider(cookie_it, simulation["confirmation"]["id"])
    verifier("import GLPI : situation changee dans GLPI, 409", statut == 409)

    _, simulation = appel("POST", "/v1/glpi/tester?dry_run=true", None, **profil_it)
    GLPI.refuser = True
    statut, recu, _ = valider(cookie_it, simulation["confirmation"]["id"])
    _, relu = appel("GET", "/v1/confirmations/" + simulation["confirmation"]["id"], **profil_it)
    GLPI.refuser = False
    verifier("GLPI refuse au clic : 502, annulee action_echouee, sans texte d'erreur",
             statut == 502 and relu.get("motif") == "action_echouee" and "ERROR" not in json.dumps(recu)
             and (not JETON_GLPI or JETON_GLPI not in json.dumps(recu)))


def jeton_outil_legacy():
    """Jeton outil portant connecteurs_action, ecrit en base : l'ecran refuse desormais de le creer (422, droit reserve aux
    assistants), mais un jeton d'avant l'interdiction doit rester refuse a l'usage (403)."""
    brut = new_token()
    with Session(engine) as session:
        session.add(ApiToken(nom=MARQUEUR + " outil webhooks", token_hash=digest(brut), prefixe=brut[:8], source="zz1l",
                             droits="connecteurs_action", portee_globale=True, mode_strict=True,
                             expire_le=date.today() + timedelta(days=1), cree_par="admin", confirmation_requise=False))
        session.commit()
    return brut


def verifier_droits_webhooks(admin, ids):
    """POST /v1/webhooks/test : jeton outil refuse (403) meme avec le droit, jeton sans le droit refuse (403), delegation
    absente ou invalide refusee (401), assistant sans simulation refuse (403). Aucun envoi (webhooks desactives)."""
    statut, _ = appel("POST", "/v1/webhooks/test?dry_run=true", None, jeton=jeton_outil_legacy())
    verifier("jeton outil avec connecteurs_action : POST /v1/webhooks/test -> 403", statut == 403)
    id_sans, sans = identifiants(admin, ids["entite"], "sans droit webhooks", {"connecteurs_lecture"},
                                 roles=("informatique",))
    statut, _ = appel("POST", "/v1/webhooks/test?dry_run=true", None, jeton=sans,
                      delegation=deleguer(compte(admin, "informatique", ids["entite"], "_sans"), id_sans))
    verifier("jeton assistant sans connecteurs_action : POST /v1/webhooks/test -> 403", statut == 403)
    id_assistant, assistant = identifiants(admin, ids["entite"], "assistant webhooks", DROITS, roles=("informatique",))
    statut, _ = appel("POST", "/v1/webhooks/test?dry_run=true", None, jeton=assistant)
    verifier("jeton assistant sans delegation : POST /v1/webhooks/test -> 401", statut == 401)
    statut, _ = appel("POST", "/v1/webhooks/test?dry_run=true", None, jeton=assistant, delegation="kdg_invalide")
    verifier("jeton assistant avec une delegation invalide : POST /v1/webhooks/test -> 401", statut == 401)
    statut, _ = appel("POST", "/v1/webhooks/test", None, jeton=assistant,
                      delegation=deleguer(compte(admin, "informatique", ids["entite"], "_assistant"), id_assistant))
    verifier("jeton assistant sans simulation : POST /v1/webhooks/test -> 403", statut == 403)


def verifier_portee_limitee(admin, ids):
    id_limite, limite = identifiants(admin, ids["entite"], "limite", DROITS, globale=False, roles=("informatique",))
    profil = {"jeton": limite, "delegation": deleguer(compte(admin, "informatique", ids["entite"], "_limite"), id_limite)}
    statut, _ = appel("POST", "/v1/import/entites?dry_run=true", {"fichier": csv64(MARQUEUR + "X")}, **profil)
    verifier("import par un assistant informatique de portee limitee : 403", statut == 403)
    statut, _ = appel("POST", "/v1/glpi/import/apercu", None, **profil)
    verifier("apercu GLPI en portee limitee : 403", statut == 403)


def verifier_apercu_en_cache(profil_it):
    """Un assistant qui relit l'apercu en boucle ne relit pas GLPI a chaque fois (cache court de la reponse minimisee)."""
    statut_1, premier = appel("POST", "/v1/glpi/import/apercu", None, **profil_it)
    avant = len(GLPI.appels)
    statuts = [appel("POST", "/v1/glpi/import/apercu", None, **profil_it) for _ in range(5)]
    verifier("apercu GLPI relu 5 fois de suite : aucune nouvelle lecture de GLPI, meme reponse",
             statut_1 == 200 and len(GLPI.appels) == avant and all(r == (200, premier) for r in statuts))


def attendre_file_vide(delai=30):
    """Une trace passee par la file d'attente arrive au journal environ une seconde plus tard (10 s apres un versement rate)."""
    fin = time.time() + delai
    while time.time() < fin:
        with Session(engine) as session:
            if session.exec(select(AuditAttente.id)).first() is None:
                return
        time.sleep(0.5)


def verifier_audit(debut):
    attendre_file_vide()
    lignes = [l for l in traces(debut) if (l.actor or "").startswith(f"api:{MARQUEUR}")]
    actions = {l.action for l in lignes}
    verifier("simulations, clics, import et fins de synchronisation traces", {
        "api_import_fichier_simulation", "api_import_fichier", "import_reel", "api_glpi_test", "api_glpi_test_simulation",
        "api_glpi_import_termine", "api_glpi_export_termine", "api_glpi_import_apercu", "import_annule"} <= actions)
    texte = json.dumps([(l.target, l.detail) for l in lignes])
    verifier("aucun nom, e-mail, serveur ni jeton dans les traces", PRENOM not in texte and DOMAINE not in texte
             and "127.0.0.1" not in texte and (not JETON_GLPI or JETON_GLPI not in texte))
    with Session(engine) as session:
        reel = session.exec(select(AuditLog).where(AuditLog.id > debut, AuditLog.action == "import_reel")).all()
    verifier("import au clic trace avec la personne qui a valide", reel and all(l.confirme_par for l in reel))


def main():
    serveur = ThreadingHTTPServer(("127.0.0.1", PORT_GLPI), FauxGlpi)
    threading.Thread(target=serveur.serve_forever, daemon=True).start()
    try:
        with Session(engine) as session:
            debut = session.exec(select(func.coalesce(func.max(AuditLog.id), 0))).one()
        admin = connexion(os.environ.get("TEST_ADMIN_USER", "admin"), os.environ["TEST_ADMIN_PASSWORD"])
        ids = preparer_donnees(admin)
        _, outil = identifiants(admin, ids["entite"], "outil", {"import_lecture", "connecteurs_lecture"}, usage="outil")
        id_assistant, assistant = identifiants(admin, ids["entite"], "assistant", DROITS | {"revues_lecture"},
                                               roles=("informatique", "rh", "lecture"))
        cookies = {role: compte(admin, role, ids["entite"]) for role in ("informatique", "rh", "lecture")}
        profils = {"outil": {"jeton": outil}}
        for role, cookie in cookies.items():
            profils[role] = {"jeton": assistant, "delegation": deleguer(cookie, id_assistant)}
        simulations = verifier_matrice(ids, profils)
        if not echecs:
            verifier_simulations(ids, simulations, profils["informatique"])
            verifier_clics(ids, cookies["informatique"], profils["informatique"], simulations, debut)
        verifier_droits_webhooks(admin, ids)
        verifier_portee_limitee(admin, ids)
        verifier_apercu_en_cache(profils['informatique'])
        verifier_audit(debut)
    finally:
        serveur.shutdown()
        nettoyage()
    print(f"ECHECS: {echecs}")
    return int(bool(echecs))


if __name__ == "__main__":
    sys.exit(main())
