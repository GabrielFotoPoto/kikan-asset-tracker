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

"""Une seule synchronisation GLPI a la fois, sur la pile de test isolee (vraie base PostgreSQL, faux GLPI local lent).

A lancer sur l'API configuree avec le jeton GLPI de test (tests/glpi-test.override.yml, voir tests/run_all.sh).
1. Entre processus : ce script tient le verrou ; l'API (autre processus) refuse l'import et l'export lances a l'ecran
   (409 neutre, sans attendre).
2. Ecran et API en meme temps dans ce processus (export puis import des memes objets) : une seule synchronisation reelle,
   aucun objet cree deux fois, ni dans GLPI ni dans Kikan.
3. Le verrou est rendu apres une erreur.
Donnees fictives (domaine exemple.test), nettoyees a la fin.
"""
import json
import os
import secrets
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace

os.environ.setdefault("KIKAN_ENV", "development")

from fastapi import HTTPException  # noqa: E402
from sqlalchemy import delete, func, text  # noqa: E402
from sqlmodel import Session, select  # noqa: E402

from app import appsettings, connecteurs_actions, connecteurs_actions_regles as regles  # noqa: E402
from app import depot_verrou  # noqa: E402
from app.audit_chaine import VERROU_CHAINE  # noqa: E402
from app.codes_erreurs import code_pour_message  # noqa: E402
from app.db import engine  # noqa: E402
from app.models import Account, AuditAttente, AuditLog, Entite, ExternalLink, IntegrationRun, User  # noqa: E402
from app.routers import glpi_admin  # noqa: E402

BASE = os.environ.get("TEST_BASE_URL", "http://localhost:8000")
MARQUEUR = "ZZ1V" + secrets.token_hex(3).upper()
PORT = 2582
JETON = os.environ.get("KIKAN_GLPI_USER_TOKEN", "")
REGLAGES = {"glpi_actif": "1", "glpi_url": f"http://127.0.0.1:{PORT}"}
VALIDEUR = "compte_" + MARQUEUR.lower()
COMPTE_RH = "zz_rh_" + MARQUEUR.lower()
MDP_RH = "Zz-" + secrets.token_urlsafe(16) + "-9a"
echecs = 0


def verifier(libelle, condition):
    global echecs
    echecs += not condition
    print(("PASS " if condition else "FAIL ") + libelle)


# ---------------------------------------------------------------- faux GLPI lent (meme API que tests/glpi_check.py)
TABLES = {"Entity": [{"id": 0, "name": "Root entity", "completename": "Root entity"}], "Profile": [], "Manufacturer": [],
          "State": [], "ComputerModel": [], "PhoneModel": [], "User": [], "UserEmail": [], "Computer": [], "Phone": []}
CREATIONS = []
SEQ = [500]
VERROU_FAUX = threading.Lock()
REFUSER_POST = [False]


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
        chemin = url.path[len("/apirest.php/"):] if url.path.startswith("/apirest.php/") else ""
        longueur = int(self.headers.get("Content-Length") or 0)
        corps = json.loads(self.rfile.read(longueur)) if longueur else None
        if chemin == "initSession":
            if self.headers.get("Authorization") != "user_token " + JETON:
                return self._envoyer(401, ["ERROR_GLPI_LOGIN_USER_TOKEN", "refuse"])
            return self._envoyer(200, {"session_token": "FAUSSESESSION"})
        if chemin == "killSession":
            return self._envoyer(200, [])
        table = chemin.split("/")[0]
        if table not in TABLES:
            return self._envoyer(400, ["ERROR_ITEMTYPE_NOT_FOUND_NOR_COMMONDBTM", "inconnu"])
        if methode == "GET":
            time.sleep(0.05)   # lent : deux synchronisations se chevauchent forcement
            lignes = TABLES[table]
            debut, fin = (int(x) for x in urllib.parse.parse_qs(url.query).get("range", ["0-49"])[0].split("-"))
            if lignes and debut >= len(lignes):
                return self._envoyer(400, ["ERROR_RANGE_EXCEED_TOTAL", "depasse"])
            return self._envoyer(206 if len(lignes) > fin + 1 else 200, lignes[debut:fin + 1])
        time.sleep(0.5)
        if REFUSER_POST[0]:
            return self._envoyer(500, ["ERROR_TEST", "refus partiel"])
        valeurs = (corps or {}).get("input", {})
        with VERROU_FAUX:
            SEQ[0] += 1
            ligne = {"id": SEQ[0], **{k: v for k, v in valeurs.items() if not k.startswith("_")}, "is_deleted": 0,
                     "is_active": 1}
            TABLES[table].append(ligne)
            CREATIONS.append((table, valeurs.get("name")))
        return self._envoyer(201, {"id": ligne["id"], "message": "ok"})

    def do_GET(self):
        self._route("GET")

    def do_POST(self):
        self._route("POST")

    def do_PUT(self):
        self._route("PUT")


def appel(methode, chemin, corps=None, cookie=None, avec_entetes=False):
    headers = {"Content-Type": "application/json"}
    if cookie:
        headers.update({"Cookie": "kikan_session=" + cookie, "X-Kikan-Request": "1"})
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
        if avec_entetes:
            return reponse.status, contenu, {k.lower(): v for k, v in reponse.headers.items()}
        return reponse.status, contenu


def donnees():
    with Session(engine) as session:
        anciens = {cle: appsettings.get(session, cle) for cle in REGLAGES}
        for cle, valeur in REGLAGES.items():
            appsettings.put(session, cle, valeur)
        entite = Entite(code=MARQUEUR, nom=MARQUEUR)
        session.add(entite)
        session.flush()
        salarie = User(nom=MARQUEUR, prenom="Export", entite_id=entite.id, email="export@" + MARQUEUR.lower() + ".exemple.test")
        session.add(salarie)
        session.commit()
        TABLES["User"].append({"id": 401, "name": "login." + MARQUEUR.lower(), "realname": MARQUEUR, "firstname": "Import",
                               "registration_number": MARQUEUR + "I", "is_active": 1, "is_deleted": 0, "entities_id": 0})
        return anciens, salarie.id


def nettoyage(anciens):
    with Session(engine) as session:
        salaries = select(User.id).where(User.nom == MARQUEUR)
        for requete in (delete(ExternalLink).where(ExternalLink.objet == "user", ExternalLink.kikan_id.in_(salaries)),
                        delete(IntegrationRun).where(IntegrationRun.lance_par == VALIDEUR),
                        delete(Account).where(Account.username == COMPTE_RH),
                        delete(User).where(User.nom == MARQUEUR), delete(Entite).where(Entite.code == MARQUEUR)):
            session.execute(requete)
        for cle, valeur in anciens.items():
            appsettings.put(session, cle, valeur)
        session.commit()


def verifier_entre_processus():
    statut, corps = appel("POST", "/auth/login", {"username": os.environ.get("TEST_ADMIN_USER", "admin"),
                                                  "password": os.environ["TEST_ADMIN_PASSWORD"]})
    assert statut == 200, f"Connexion de test refusee ({statut})"
    admin = corps["access_token"]
    with depot_verrou.verrou_unique(depot_verrou.VERROU_SYNCHRO_GLPI) as seule:
        verifier("ce script obtient le verrou de synchronisation GLPI", seule)
        for chemin, corps in (("/glpi/import/appliquer", {"salaries": [{"externe_id": "User:401"}]}),
                              ("/glpi/export/appliquer", {"user_ids": [1]})):
            debut = time.monotonic()
            statut, reponse = appel("POST", chemin, corps, cookie=admin)
            verifier(f"ecran pendant une synchronisation d'un autre processus : {chemin} -> 409 neutre, sans attendre",
                     statut == 409 and reponse.get("detail") == depot_verrou.SYNCHRO_GLPI_EN_COURS
                     and time.monotonic() - debut < 5)
    verifier("aucune creation dans GLPI pendant ce temps", CREATIONS == [])


def simultanes(ecran, api):
    """Lance l'ecran et l'API en meme temps ; retourne (resultat ecran, traces de l'API)."""
    resultats, traces = {}, []
    origine = connecteurs_actions.audit
    connecteurs_actions.audit = lambda acteur, action, **kw: traces.append((action, kw.get("detail")))
    depart = threading.Barrier(2)

    def cote_ecran():
        depart.wait()
        try:
            with Session(engine) as session:
                resultats["ecran"] = ecran(session)
        except HTTPException as exc:
            resultats["ecran"] = exc.status_code

    def cote_api():
        depart.wait()
        api()

    try:
        fils = [threading.Thread(target=cote_ecran), threading.Thread(target=cote_api)]
        for fil in fils:
            fil.start()
        for fil in fils:
            fil.join(timeout=60)
    finally:
        connecteurs_actions.audit = origine
    return resultats.get("ecran"), traces


def verifier_simultanes(salarie_id):
    admin = SimpleNamespace(username=VALIDEUR)
    ecran, traces = simultanes(
        lambda s: glpi_admin.export_apply(glpi_admin.ExportIn(user_ids=[salarie_id]), s, admin),
        lambda: connecteurs_actions.executer_tache(regles.GLPI_EXPORT, {"selection": {"user_ids": [salarie_id]}},
                                                   "api:" + MARQUEUR, VALIDEUR))
    utilisateurs = [nom for table, nom in CREATIONS if table == "User"]
    api_seule = traces and traces[0][1] != regles.SYNCHRO_EN_COURS
    verifier("export ecran et API simultanes : une seule synchronisation reelle",
             (ecran == 409) == bool(api_seule) and len(traces) == 1)
    verifier("export : l'utilisateur n'est cree qu'une fois dans GLPI", len(utilisateurs) == 1)

    ecran, traces = simultanes(
        lambda s: glpi_admin.import_apply(glpi_admin.ImportIn(salaries=[{"externe_id": "User:401"}]), s, admin),
        lambda: connecteurs_actions.executer_tache(regles.GLPI_IMPORT, {"selection": {"actifs": [],
                                                   "salaries": [{"externe_id": "User:401"}]}}, "api:" + MARQUEUR, VALIDEUR))
    with Session(engine) as session:
        liens = session.exec(select(ExternalLink).where(ExternalLink.systeme == "glpi", ExternalLink.objet == "user",
                                                        ExternalLink.externe_id == "User:401")).all()
        importes = session.exec(select(User).where(User.nom == MARQUEUR, User.prenom == "Import")).all()
    api_seule = traces and traces[0][1] != regles.SYNCHRO_EN_COURS
    verifier("import ecran et API simultanes : une seule synchronisation reelle",
             (ecran == 409) == bool(api_seule) and len(traces) == 1)
    verifier("import : le salarie n'est cree et lie qu'une fois dans Kikan", len(importes) == 1 and len(liens) == 1)


def verifier_rendu_apres_erreur():
    try:
        with depot_verrou.verrou_unique(depot_verrou.VERROU_SYNCHRO_GLPI) as seule:
            assert seule
            raise RuntimeError("panne fictive")
    except RuntimeError:
        pass
    with depot_verrou.verrou_unique(depot_verrou.VERROU_SYNCHRO_GLPI) as seule:
        verifier("verrou rendu apres une erreur dans la synchronisation", seule)


def _calme():
    time.sleep(6)
    fin = time.monotonic() + 30
    while time.monotonic() < fin:
        with Session(engine) as session:
            if session.exec(select(AuditAttente.id)).first() is None:
                return
        time.sleep(0.5)


def verifier_audit_export_glpi(salarie_id):
    """Criteres 7 et 8 (S5) : export GLPI refuse en 503 sans ecriture si journal bloque ; echec partiel trace intention + resultat."""
    statut, corps = appel("POST", "/auth/login", {"username": os.environ.get("TEST_ADMIN_USER", "admin"),
                                                  "password": os.environ["TEST_ADMIN_PASSWORD"]})
    assert statut == 200, f"Connexion de test refusee ({statut})"
    admin = corps["access_token"]
    with Session(engine) as session:
        ent = session.exec(select(Entite).where(Entite.code == MARQUEUR)).one()
        u_err = User(nom=MARQUEUR, prenom="EchecPartiel", entite_id=ent.id,
                     email="echec@" + MARQUEUR.lower() + ".exemple.test")
        session.add(u_err)
        session.commit()
        u_err_id = u_err.id

    _calme()
    avant_ecritures = len(CREATIONS)
    with engine.connect() as verrou:
        verrou.execute(text("SELECT pg_advisory_lock(:c)"), {"c": VERROU_CHAINE})
        try:
            st, _ = appel("POST", "/glpi/export/appliquer", {"user_ids": [u_err_id]}, cookie=admin)
        finally:
            verrou.execute(text("SELECT pg_advisory_unlock(:c)"), {"c": VERROU_CHAINE})
    verifier("critere 7 : journal bloque + export GLPI -> 503 et aucune ecriture GLPI",
             st == 503 and len(CREATIONS) == avant_ecritures)
    _calme()

    with Session(engine) as session:
        borne = session.exec(select(func.max(AuditLog.id))).one() or 0
    REFUSER_POST[0] = True
    try:
        st, rep = appel("POST", "/glpi/export/appliquer", {"user_ids": [salarie_id, u_err_id]}, cookie=admin)
    finally:
        REFUSER_POST[0] = False
    _calme()
    with Session(engine) as session:
        actions = [(a.action, a.detail or "") for a in session.exec(
            select(AuditLog).where(AuditLog.id > borne, AuditLog.action.in_(("glpi_export_demande", "glpi_export")))
            .order_by(AuditLog.id)).all()]
    verifier("critere 8 : export GLPI en echec partiel -> intention et resultat au journal",
             st == 200 and len(actions) == 2
             and actions[0][0] == "glpi_export_demande"
             and actions[1][0] == "glpi_export"
             and "salarie_erreur=1" in actions[1][1]
             and "salarie_inchange=1" in actions[1][1])


def verifier_audit_import_glpi_clic():
    """Import GLPI valide par clic : journal bloque > 10 s -> rien importe, pas de glpi_import, api_glpi_import_termine=echec ;
    journal libre -> glpi_import trace actor=jeton et confirme_par=valideur."""
    TABLES["User"].append({"id": 402, "name": "login." + MARQUEUR.lower() + ".b", "realname": MARQUEUR, "firstname": "Bloque",
                           "registration_number": MARQUEUR + "B", "is_active": 1, "is_deleted": 0, "entities_id": 0})
    _calme()
    with Session(engine) as session:
        borne = session.exec(select(func.max(AuditLog.id))).one() or 0
        borne_file = session.exec(select(func.max(AuditAttente.id))).one() or 0
    acteur = "api:" + MARQUEUR
    options = {"selection": {"actifs": [], "salaries": [{"externe_id": "User:402"}]}}
    tache = threading.Thread(target=connecteurs_actions.executer_tache,
                             args=(regles.GLPI_IMPORT, options, acteur, VALIDEUR))
    with engine.connect() as verrou:
        verrou.execute(text("SELECT pg_advisory_lock(:c)"), {"c": VERROU_CHAINE})
        try:
            tache.start()
            tache.join(timeout=30)
        finally:
            verrou.execute(text("SELECT pg_advisory_unlock(:c)"), {"c": VERROU_CHAINE})
    _calme()
    with Session(engine) as session:
        importe = session.exec(select(User).where(User.nom == MARQUEUR, User.prenom == "Bloque")).first()
        lien = session.exec(select(ExternalLink).where(ExternalLink.systeme == "glpi", ExternalLink.objet == "user",
                                                       ExternalLink.externe_id == "User:402")).first()
        imp_log = session.exec(select(AuditLog).where(AuditLog.id > borne, AuditLog.action == "glpi_import")).all()
        imp_file = session.exec(select(AuditAttente).where(AuditAttente.id > borne_file,
                                                           AuditAttente.action == "glpi_import")).all()
        fin = session.exec(select(AuditLog).where(AuditLog.id > borne,
                                                  AuditLog.action == "api_glpi_import_termine")).all()
    verifier("import GLPI par clic, journal bloque > 10 s : rien importe, pas de glpi_import, fin=echec",
             importe is None and lien is None and imp_log == [] and imp_file == []
             and len(fin) == 1 and fin[0].actor == acteur and fin[0].confirme_par == VALIDEUR and fin[0].detail == "echec")

    with Session(engine) as session:
        borne = session.exec(select(func.max(AuditLog.id))).one() or 0
    connecteurs_actions.executer_tache(regles.GLPI_IMPORT, options, acteur, VALIDEUR)
    _calme()
    with Session(engine) as session:
        imp = session.exec(select(AuditLog).where(AuditLog.id > borne, AuditLog.action == "glpi_import")).all()
    verifier("import GLPI par clic, journal libre : glpi_import trace acteur=jeton et confirme_par=valideur",
             len(imp) == 1 and imp[0].actor == acteur and imp[0].confirme_par == VALIDEUR)


def verifier_audit_apercus_glpi():
    """Apercus GLPI a l'ecran (S6) : journal et file verrouilles -> 503 lecture_non_tracee sans donnee ;
    journal libre -> une seule trace par apercu (detail, statut 200, adresse IP) ; compte rh -> 403 sans trace."""
    statut, corps = appel("POST", "/auth/login", {"username": os.environ.get("TEST_ADMIN_USER", "admin"),
                                                  "password": os.environ["TEST_ADMIN_PASSWORD"]})
    assert statut == 200, f"Connexion de test refusee ({statut})"
    admin = corps["access_token"]
    st_c, _ = appel("POST", "/auth/accounts", {"username": COMPTE_RH, "password": MDP_RH, "role": "rh"}, cookie=admin)
    assert st_c in (200, 201), f"Creation compte RH de test refusee ({st_c})"
    with Session(engine) as session:
        cpt = session.exec(select(Account).where(Account.username == COMPTE_RH)).one()
        cpt.must_change_password = False
        session.commit()
    st_rh, corps_rh = appel("POST", "/auth/login", {"username": COMPTE_RH, "password": MDP_RH})
    assert st_rh == 200, f"Connexion RH de test refusee ({st_rh})"
    cookie_rh = corps_rh["access_token"]

    _calme()
    perdues_avant = appel("GET", "/audit/integrite", cookie=admin)[1]["attente"]["perdues"]
    with engine.connect() as verrou, engine.connect() as table:
        verrou.execute(text("SELECT pg_advisory_lock(:c)"), {"c": VERROU_CHAINE})
        try:
            table.execute(text("LOCK TABLE audit_attente IN ACCESS EXCLUSIVE MODE"))
            for chemin in ("/glpi/import/apercu", "/glpi/export/apercu"):
                st, rep, entetes = appel("POST", chemin, {}, cookie=admin, avec_entetes=True)
                verifier(f"S6 {chemin} journal+file verrouilles -> 503 lecture_non_tracee sans donnee",
                         st == 503 and bool(entetes.get("retry-after"))
                         and isinstance(rep, dict) and set(rep) == {"detail", "code"}
                         and rep.get("code") == "lecture_non_tracee"
                         and code_pour_message(rep.get("detail", "")) == "lecture_non_tracee"
                         and MARQUEUR not in json.dumps(rep))
        finally:
            table.rollback()
            verrou.execute(text("SELECT pg_advisory_unlock(:c)"), {"c": VERROU_CHAINE})
    _calme()
    verifier("S6 apercus GLPI refuses : aucune entree comptee perdue",
             appel("GET", "/audit/integrite", cookie=admin)[1]["attente"]["perdues"] == perdues_avant)

    for chemin, action_attendue, formater_detail in (
        ("/glpi/import/apercu", "glpi_import_apercu",
         lambda rep: f"{len(rep.get('actifs', []))} actif(s), {len(rep.get('salaries', []))} salarie(s) lus"),
        ("/glpi/export/apercu", "glpi_export_apercu",
         lambda rep: f"{len(rep.get('salaries', []))} salarie(s) examines"),
    ):
        with Session(engine) as session:
            borne = session.exec(select(func.max(AuditLog.id))).one() or 0
        st, rep = appel("POST", chemin, {}, cookie=admin)
        _calme()
        with Session(engine) as session:
            traces = session.exec(select(AuditLog).where(AuditLog.id > borne).order_by(AuditLog.id)).all()
        attendu = formater_detail(rep)
        ok = (st == 200 and len(traces) == 1
              and traces[0].action == action_attendue
              and traces[0].detail == attendu
              and traces[0].status == 200
              and bool(traces[0].ip) and traces[0].ip != "?")
        if not ok:
            print("  DIAG", chemin, st, [(t.action, t.status, t.ip, t.detail) for t in traces])
        verifier(f"S6 {chemin} journal libre : une seule trace (detail, statut 200, IP)", ok)

    with Session(engine) as session:
        borne_rh = session.exec(select(func.max(AuditLog.id))).one() or 0
        borne_file_rh = session.exec(select(func.max(AuditAttente.id))).one() or 0
    for chemin in ("/glpi/import/apercu", "/glpi/export/apercu"):
        st, _ = appel("POST", chemin, {}, cookie=cookie_rh)
        verifier(f"S6 compte rh sur {chemin} -> 403", st == 403)
    _calme()
    with Session(engine) as session:
        traces_rh = session.exec(
            select(AuditLog).where(AuditLog.id > borne_rh,
                                   AuditLog.action.in_(("glpi_import_apercu", "glpi_export_apercu")))).all()
        file_rh = session.exec(
            select(AuditAttente).where(AuditAttente.id > borne_file_rh,
                                       AuditAttente.action.in_(("glpi_import_apercu", "glpi_export_apercu")))).all()
    verifier("S6 compte rh sur apercus GLPI : aucune trace d'apercu", not traces_rh and not file_rh)


def main():
    serveur = ThreadingHTTPServer(("127.0.0.1", PORT), FauxGlpi)
    threading.Thread(target=serveur.serve_forever, daemon=True).start()
    anciens = {}
    try:
        anciens, salarie_id = donnees()
        verifier_entre_processus()
        verifier_simultanes(salarie_id)
        verifier_rendu_apres_erreur()
        verifier_audit_export_glpi(salarie_id)
        verifier_audit_import_glpi_clic()
        verifier_audit_apercus_glpi()
    finally:
        serveur.shutdown()
        nettoyage(anciens)
    print(f"ECHECS: {echecs}")
    return int(bool(echecs))


if __name__ == "__main__":
    sys.exit(main())
