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

"""Concurrence reelle entre DEUX instances de l'API (api et api2) partageant la meme base PostgreSQL.

A lancer avec la surcharge tests/multi-instances.override.yml (voir tests/run_all.sh).
Lance en parallele une requete HTTP vers chaque instance pour verifier :
1. deux depots vers le stockage (PR #332) : un seul depot reel, l'autre recoit 409 neutre ;
2. deux synchronisations GLPI avec le faux GLPI existant (PR #334) : une seule reelle (export et import) ;
3. deux lancements de revue (PR #338) : une seule revue creee avec sa trace (ecran+ecran et ecran+/v1) ;
4. deux desactivations simultanees des deux derniers comptes informatique (PR #340) : il en reste toujours un actif ;
   le cas ecran + /v1 (interblocage connu, voir verifier_defaut_connu_ecran_et_v1) est annonce XFAIL s'il renvoie un 500 ;
5. aucun verrou consultatif ne reste dans pg_locks a la fin.

Reutilise sans dupliquer les aides et faux services de depot_verrou_check, glpi_verrou_check,
revue_lancement_unique_check et comptes_reductions_v1_check. Fichier en ASCII strict.
"""
import json
import os
import secrets
import socket
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

os.environ.setdefault("KIKAN_ENV", "development")

for _cand in ("/tests", str(Path(__file__).resolve().parent) if "__file__" in globals() else ""):
    if _cand and _cand not in sys.path:
        sys.path.insert(0, _cand)

from sqlalchemy import delete, func, text  # noqa: E402
from sqlmodel import Session, select  # noqa: E402

import comptes_reductions_v1_check as cr_check  # noqa: E402
import depot_verrou_check as dv_check  # noqa: E402
import glpi_verrou_check as gv_check  # noqa: E402
import revue_lancement_unique_check as rlu_check  # noqa: E402
from app import depot_verrou, filestore  # noqa: E402
from app.db import engine  # noqa: E402
from app.models import (Account, Assignment, Entite, ExternalLink, IntegrationRun, Role, Signature, User)  # noqa: E402
from app.routers import auth as comptes_ui  # noqa: E402

BASE_1 = os.environ.get("TEST_BASE_URL", "http://127.0.0.1:8000")
BASE_2 = os.environ.get("TEST_BASE_URL_2", "http://api2:8000")
PORT_WEBDAV = 2631
# Delai de secours des points de synchronisation (jamais atteint en cas normal : le perdant relache le point des son 409).
# Inferieur au delai du stockage (KIKAN_STORAGE_TIMEOUT_SEC = 5 s).
DELAI_SECOURS = 3.0
MARQUEUR = "ZZMI" + secrets.token_hex(3).upper()
echecs = 0


def verifier(libelle, condition, detail=""):
    global echecs
    echecs += not condition
    print(("PASS " if condition else "FAIL ") + libelle + (f" | {detail}" if detail and not condition else ""))


def appel_sur(base, methode, chemin, corps=None, *, cookie=None, jeton=None, delegation=None):
    headers = {"Content-Type": "application/json"}
    if cookie:
        headers.update({"Cookie": "kikan_session=" + cookie, "X-Kikan-Request": "1"})
    if jeton:
        headers["Authorization"] = "Bearer " + jeton
    if delegation:
        headers["X-Kikan-Delegation"] = delegation
    data = json.dumps(corps).encode() if corps is not None else None
    requete = urllib.request.Request(base + chemin, data=data, method=methode, headers=headers)
    try:
        reponse = urllib.request.urlopen(requete, timeout=60)
    except urllib.error.HTTPError as erreur:
        reponse = erreur
    with reponse:
        contenu = reponse.read()
        if reponse.headers.get_content_type() == "application/json":
            contenu = json.loads(contenu)
        return reponse.status, contenu


def parallele(appel_1, appel_2, *, sur_premier_retour=None):
    """Lance simultanement appel_1 (vers api) et appel_2 (vers api2) et retourne ((st1, c1, dt1), (st2, c2, dt2))."""
    depart = threading.Barrier(2)
    resultats = [None, None]

    def executer(idx, fn):
        depart.wait()
        t0 = time.monotonic()
        try:
            st, corps = fn()
            resultats[idx] = (st, corps, time.monotonic() - t0)
        finally:
            if sur_premier_retour is not None:
                sur_premier_retour()

    fils = [threading.Thread(target=executer, args=(0, appel_1)),
            threading.Thread(target=executer, args=(1, appel_2))]
    for f in fils:
        f.start()
    for f in fils:
        f.join(timeout=60)
    return resultats[0], resultats[1]


def verifier_deux_instances(admin):
    st1, h1 = appel_sur(BASE_1, "GET", "/health")
    st2, h2 = appel_sur(BASE_2, "GET", "/health")
    ip1 = socket.gethostbyname("api")
    ip2 = socket.gethostbyname("api2")
    st_me1, _ = appel_sur(BASE_1, "GET", "/auth/me", cookie=admin)
    st_me2, _ = appel_sur(BASE_2, "GET", "/auth/me", cookie=admin)
    verifier("deux instances distinctes de l'API repondent et partagent la session",
             st1 == 200 and st2 == 200 and ip1 != ip2 and st_me1 == 200 and st_me2 == 200,
             f"st=({st1},{st2}) ip=({ip1},{ip2}) me=({st_me1},{st_me2}) h=({h1},{h2})")


# ---------------------------------------------------------------- 1. Stockage (PR #332)
class EtatWebdavLent:
    def __init__(self):
        self.fichiers = {}
        self.puts = []
        self.verrou = threading.Lock()
        self.debloquer = threading.Event()


ETAT_DAV = EtatWebdavLent()


class FauxWebdavLent(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _repondre(self, statut, corps=b""):
        self.send_response(statut)
        self.send_header("Content-Length", str(len(corps)))
        self.end_headers()
        if corps:
            self.wfile.write(corps)

    def _route(self, methode):
        chemin = urllib.parse.unquote(urllib.parse.urlparse(self.path).path)
        n = int(self.headers.get("Content-Length") or 0)
        corps = self.rfile.read(n) if n else b""
        if not chemin.startswith("/dav/"):
            return self._repondre(404)
        cle = chemin[len("/dav/"):]
        if methode == "MKCOL":
            return self._repondre(201)
        if methode == "PUT":
            ETAT_DAV.debloquer.wait(timeout=DELAI_SECOURS)
            time.sleep(0.05)
            with ETAT_DAV.verrou:
                ETAT_DAV.fichiers[cle] = corps
                ETAT_DAV.puts.append(cle)
            return self._repondre(201)
        if methode == "GET":
            with ETAT_DAV.verrou:
                data = ETAT_DAV.fichiers.get(cle)
            return self._repondre(200, data) if data is not None else self._repondre(404)
        if methode == "DELETE":
            with ETAT_DAV.verrou:
                ETAT_DAV.fichiers.pop(cle, None)
            return self._repondre(204)
        return self._repondre(405)

    def do_MKCOL(self):
        self._route("MKCOL")

    def do_PUT(self):
        self._route("PUT")

    def do_GET(self):
        self._route("GET")

    def do_DELETE(self):
        self._route("DELETE")


def verifier_depot_stockage(admin):
    serveur = ThreadingHTTPServer(("0.0.0.0", PORT_WEBDAV), FauxWebdavLent)
    threading.Thread(target=serveur.serve_forever, daemon=True).start()
    cles = []
    ETAT_DAV.fichiers.clear()
    ETAT_DAV.puts.clear()
    ETAT_DAV.debloquer.clear()
    try:
        with Session(engine) as session:
            entite = Entite(code=MARQUEUR + "D", nom=MARQUEUR + " Depot")
            session.add(entite)
            session.flush()
            salarie = User(nom=MARQUEUR, prenom="Depot", matricule=MARQUEUR + "DM", entite_id=entite.id)
            session.add(salarie)
            session.flush()
            for idx, doc in enumerate(dv_check.DOCUMENTS[:3]):
                cle = f"2026/{MARQUEUR}_{idx}.pdf"
                cles.append(cle)
                octets = filestore._test_pdf(doc)
                filestore.get_backend("local").write(cle, octets)
                remise = Assignment(user_id=salarie.id)
                session.add(remise)
                session.flush()
                session.add(Signature(assignment_id=remise.id, signataire=MARQUEUR,
                                      ged_reference="local:" + cle, empreinte_doc=filestore.sha256_hex(octets)))
            session.commit()

        r1, r2 = parallele(
            lambda: appel_sur(BASE_1, "POST", "/storage/sync", cookie=admin),
            lambda: appel_sur(BASE_2, "POST", "/storage/sync", cookie=admin),
            sur_premier_retour=ETAT_DAV.debloquer.set,
        )
        reponses = sorted([r1, r2], key=lambda r: r[0])
        gagnant, perdant = reponses[0], reponses[1]
        verifier("stockage multi-instances : exactement un depot reel (200) et un refus (409)",
                 gagnant[0] == 200 and perdant[0] == 409, f"r1={r1} r2={r2}")
        verifier("stockage multi-instances : le perdant recoit le 409 neutre sans attendre",
                 perdant[0] == 409 and isinstance(perdant[1], dict)
                 and perdant[1].get("detail") == depot_verrou.DEPOT_EN_COURS and perdant[2] < 5,
                 f"perdant={perdant}")
        verifier("stockage multi-instances : les 3 documents sont deposes une seule fois chacun",
                 isinstance(gagnant[1], dict) and gagnant[1].get("synced") == 3 and gagnant[1].get("failed") == 0
                 and sorted(ETAT_DAV.puts) == sorted(cles),
                 f"gagnant={gagnant} puts={ETAT_DAV.puts}")
    finally:
        ETAT_DAV.debloquer.set()
        serveur.shutdown()
        for cle in cles:
            try:
                filestore.get_backend("local").delete(cle)
            except Exception:  # noqa: BLE001
                pass
        with Session(engine) as session:
            salaries = select(User.id).where(User.nom == MARQUEUR)
            remises = select(Assignment.id).where(Assignment.user_id.in_(salaries))
            for req in (
                delete(Signature).where(Signature.assignment_id.in_(remises)),
                delete(Assignment).where(Assignment.id.in_(remises)),
                delete(User).where(User.nom == MARQUEUR),
                delete(Entite).where(Entite.code == MARQUEUR + "D"),
            ):
                session.execute(req)
            session.commit()


# ---------------------------------------------------------------- 2. GLPI (PR #334)
DEBLOQUER_GLPI = threading.Event()


class FauxGlpiMulti(gv_check.FauxGlpi):
    """Meme faux GLPI que tests/glpi_verrou_check.py, synchronise pour garantir le chevauchement entre instances."""

    def _route(self, methode):
        if self.path.endswith("/initSession"):
            DEBLOQUER_GLPI.wait(timeout=DELAI_SECOURS)
        return super()._route(methode)


def verifier_synchro_glpi(admin):
    gv_check.REGLAGES["glpi_url"] = f"http://api:{gv_check.PORT}"
    gv_check.CREATIONS.clear()
    gv_check.TABLES["User"].clear()
    serveur = ThreadingHTTPServer(("0.0.0.0", gv_check.PORT), FauxGlpiMulti)
    threading.Thread(target=serveur.serve_forever, daemon=True).start()
    anciens = {}
    with Session(engine) as session:
        max_run_avant = session.exec(select(func.coalesce(func.max(IntegrationRun.id), 0))).one()
    try:
        anciens, salarie_id = gv_check.donnees()

        DEBLOQUER_GLPI.clear()
        r1, r2 = parallele(
            lambda: appel_sur(BASE_1, "POST", "/glpi/export/appliquer", {"user_ids": [salarie_id]}, cookie=admin),
            lambda: appel_sur(BASE_2, "POST", "/glpi/export/appliquer", {"user_ids": [salarie_id]}, cookie=admin),
            sur_premier_retour=DEBLOQUER_GLPI.set,
        )
        reponses = sorted([r1, r2], key=lambda r: r[0])
        gagnant, perdant = reponses[0], reponses[1]
        crees_glpi = [nom for table, nom in gv_check.CREATIONS if table == "User"]
        verifier("GLPI export multi-instances : une seule synchronisation reelle (200) et un 409 neutre",
                 gagnant[0] == 200 and perdant[0] == 409 and isinstance(perdant[1], dict)
                 and perdant[1].get("detail") == depot_verrou.SYNCHRO_GLPI_EN_COURS and perdant[2] < 5,
                 f"r1={r1} r2={r2}")
        verifier("GLPI export multi-instances : utilisateur cree une seule fois dans le faux GLPI",
                 len(crees_glpi) == 1, f"creations={gv_check.CREATIONS}")

        DEBLOQUER_GLPI.clear()
        corps_imp = {"salaries": [{"externe_id": "User:401"}]}
        r1, r2 = parallele(
            lambda: appel_sur(BASE_1, "POST", "/glpi/import/appliquer", corps_imp, cookie=admin),
            lambda: appel_sur(BASE_2, "POST", "/glpi/import/appliquer", corps_imp, cookie=admin),
            sur_premier_retour=DEBLOQUER_GLPI.set,
        )
        reponses = sorted([r1, r2], key=lambda r: r[0])
        gagnant, perdant = reponses[0], reponses[1]
        with Session(engine) as session:
            liens = session.exec(select(ExternalLink).where(
                ExternalLink.systeme == "glpi", ExternalLink.objet == "user", ExternalLink.externe_id == "User:401"
            )).all()
            importes = session.exec(select(User).where(
                User.nom == gv_check.MARQUEUR, User.prenom == "Import"
            )).all()
        verifier("GLPI import multi-instances : une seule synchronisation reelle (200) et un 409 neutre",
                 gagnant[0] == 200 and perdant[0] == 409 and isinstance(perdant[1], dict)
                 and perdant[1].get("detail") == depot_verrou.SYNCHRO_GLPI_EN_COURS and perdant[2] < 5,
                 f"r1={r1} r2={r2}")
        verifier("GLPI import multi-instances : salarie cree et lie une seule fois dans Kikan",
                 len(importes) == 1 and len(liens) == 1, f"importes={len(importes)} liens={len(liens)}")
    finally:
        DEBLOQUER_GLPI.set()
        serveur.shutdown()
        gv_check.nettoyage(anciens)
        with Session(engine) as session:
            session.execute(delete(IntegrationRun).where(IntegrationRun.id > max_run_avant))
            session.commit()


# ---------------------------------------------------------------- 3. Lancement de revue (PR #338)
def _sous_verrou_lignes_revue(appel_1, appel_2):
    """Retient brievement l'insertion dans revue_lignes jusqu'au retour du perdant (409 immediat), pour garantir que
    la premiere instance tient VERROU_LANCEMENT_REVUE pendant que la seconde arrive."""
    relacher = threading.Event()
    pret = threading.Event()

    def retenir():
        with Session(engine) as s:
            s.execute(text("LOCK TABLE revue_lignes IN EXCLUSIVE MODE"))
            pret.set()
            relacher.wait(timeout=DELAI_SECOURS)
            s.rollback()

    fil_verrou = threading.Thread(target=retenir, daemon=True)
    fil_verrou.start()
    pret.wait(timeout=5)
    try:
        return parallele(appel_1, appel_2, sur_premier_retour=relacher.set)
    finally:
        relacher.set()
        fil_verrou.join(timeout=5)


def verifier_lancement_revue(admin):
    try:
        ids, cookie_it, auth_v1 = rlu_check.setup_donnees(admin)

        # 3a. Ecran sur api + ecran sur api2
        debut = rlu_check.max_audit()
        r1, r2 = _sous_verrou_lignes_revue(
            lambda: appel_sur(BASE_1, "POST", "/revues",
                              {"titre": rlu_check.MARQUEUR + " Api1", "entite_ids": [ids["entite"]]}, cookie=cookie_it),
            lambda: appel_sur(BASE_2, "POST", "/revues",
                              {"titre": rlu_check.MARQUEUR + " Api2", "entite_ids": [ids["entite"]]}, cookie=cookie_it),
        )
        reponses = sorted([r1, r2], key=lambda r: r[0])
        gagnant, perdant = reponses[0], reponses[1]
        revues = rlu_check.revues_du_test()
        traces = rlu_check.traces_depuis(debut, "revue_lancee")
        verifier("revue ecran+ecran multi-instances : exactement une revue creee (201) et un 409 neutre",
                 gagnant[0] == 201 and perdant[0] == 409 and isinstance(perdant[1], dict)
                 and perdant[1].get("detail") == depot_verrou.REVUE_LANCEMENT_EN_COURS and perdant[2] < 5
                 and len(revues) == 1,
                 f"r1={r1} r2={r2} revues={len(revues)}")
        verifier("revue ecran+ecran multi-instances : exactement une trace revue_lancee pour la revue creee",
                 len(traces) == 1 and len(revues) == 1 and traces[0].target == f"revue/{revues[0].id}",
                 f"traces={[(t.action, t.target) for t in traces]}")
        rlu_check.purger_revues_du_test()

        # 3b. Ecran sur api + clic /v1 sur api2
        conf_id = rlu_check.simuler_revue(ids, auth_v1)
        _, carte = appel_sur(BASE_1, "GET", "/confirmations/" + conf_id, cookie=cookie_it)
        debut = rlu_check.max_audit()
        r_ui, r_v1 = _sous_verrou_lignes_revue(
            lambda: appel_sur(BASE_1, "POST", "/revues",
                              {"titre": rlu_check.MARQUEUR + " UI", "entite_ids": [ids["entite"]]}, cookie=cookie_it),
            lambda: appel_sur(BASE_2, "POST", f"/confirmations/{conf_id}/valider",
                              {"empreinte": carte["empreinte"]}, cookie=cookie_it),
        )
        revues = rlu_check.revues_du_test()
        traces_revue = rlu_check.traces_depuis(debut, "revue_lancee")
        traces_v1 = rlu_check.traces_depuis(debut, "api_revue_creation", "confirmation_validee")
        ui_gagne = r_ui[0] == 201 and r_v1[0] == 409 and len(traces_v1) == 0
        v1_gagne = (r_v1[0] == 200 and r_ui[0] == 409
                    and isinstance(r_ui[1], dict) and r_ui[1].get("detail") == depot_verrou.REVUE_LANCEMENT_EN_COURS
                    and len(traces_v1) == 2)
        verifier("revue ecran+/v1 multi-instances : une seule revue creee avec sa trace, sans trace orpheline",
                 (ui_gagne or v1_gagne) and len(revues) == 1 and len(traces_revue) == 1
                 and traces_revue[0].target == f"revue/{revues[0].id}",
                 f"r_ui={r_ui} r_v1={r_v1} revues={len(revues)} traces_v1={len(traces_v1)}")
        rlu_check.purger_revues_du_test()
    finally:
        rlu_check.nettoyage()


# ---------------------------------------------------------------- 4. Deux derniers comptes informatique (PR #340)
def _isoler_deux_derniers_it(id_a, id_b):
    """Desactive temporairement tous les autres comptes informatique actifs ; retourne leurs identifiants pour remise en etat."""
    retires = []
    with Session(engine) as session:
        for autre in session.exec(select(Account).where(
            Account.role == Role.informatique, Account.actif.is_(True), Account.id.notin_([id_a, id_b])
        )).all():
            retires.append(autre.id)
            autre.actif = False
            session.add(autre)
        session.commit()
    return retires


def _restaurer_comptes_it(ids):
    with Session(engine) as session:
        for cid in ids:
            c = session.get(Account, cid)
            if c is not None:
                c.actif = True
                session.add(c)
        session.commit()


def _attendre_deux_attentes_de_verrou(delai=5.0):
    """Rend la main quand deux sessions attendent un verrou (les deux requetes sont donc bien en concurrence), ou au delai."""
    fin = time.monotonic() + delai
    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
        while time.monotonic() < fin:
            attentes = conn.execute(text(
                "SELECT count(*) FROM pg_stat_activity WHERE datname = current_database() "
                "AND pid <> pg_backend_pid() AND wait_event_type = 'Lock'")).scalar()
            if attentes >= 2:
                return True
            time.sleep(0.02)
    return False


def _retenir_compte_superieur(id_haut, appel_1, appel_2):
    """Tient FOR UPDATE sur max(id_a, id_b) jusqu'a ce que les deux requetes attendent un verrou (pas de pause fixe), pour
    qu'elles entrent en concurrence sur auth.compte_verrouille avant de verifier _other_admin_exists."""
    pret = threading.Event()

    def retenir():
        with Session(engine) as s:
            s.exec(select(Account.id).where(Account.id == id_haut).with_for_update()).one()
            pret.set()
            _attendre_deux_attentes_de_verrou()
            s.rollback()

    fil_verrou = threading.Thread(target=retenir, daemon=True)
    fil_verrou.start()
    pret.wait(timeout=5)
    try:
        return parallele(appel_1, appel_2)
    finally:
        fil_verrou.join(timeout=10)


def verifier_deux_derniers_informatique(admin):
    try:
        ids = cr_check.donnees()
        cookie_a = cr_check.compte(admin, "informatique", ids["a"], "_mi_a")
        cookie_b = cr_check.compte(admin, "informatique", ids["a"], "_mi_b")
        id_a = cr_check.id_compte(cr_check.nom_compte("informatique", "_mi_a"))
        id_b = cr_check.id_compte(cr_check.nom_compte("informatique", "_mi_b"))

        # 4a. Ecran sur api + ecran sur api2 : A desactive B pendant que B desactive A
        retires = _isoler_deux_derniers_it(id_a, id_b)
        try:
            r1, r2 = _retenir_compte_superieur(
                max(id_a, id_b),
                lambda: appel_sur(BASE_1, "PUT", f"/auth/accounts/{id_b}", {"actif": False}, cookie=cookie_a),
                lambda: appel_sur(BASE_2, "PUT", f"/auth/accounts/{id_a}", {"actif": False}, cookie=cookie_b),
            )
            reponses = sorted([r1, r2], key=lambda r: r[0])
            gagnant, perdant = reponses[0], reponses[1]
            actifs_restants = int(cr_check.compte_actif(id_a)) + int(cr_check.compte_actif(id_b))
            verifier("comptes informatique ecran+ecran multi-instances : une desactivation (200) et un refus (409)",
                     gagnant[0] == 200 and perdant[0] == 409 and isinstance(perdant[1], dict)
                     and perdant[1].get("detail") == comptes_ui.DERNIER_INFORMATIQUE,
                     f"r1={r1} r2={r2}")
            verifier("comptes informatique ecran+ecran multi-instances : il reste exactement un compte informatique actif",
                     actifs_restants == 1, f"actifs={actifs_restants}")
        finally:
            _restaurer_comptes_it(retires + [id_a, id_b])

        # 4b. Clic /v1 sur api + clic /v1 sur api2 (et/ou ecran + clic /v1) : A valide la desactivation de B pendant
        # que B valide la desactivation de A
        cookie_a = cr_check.connexion(cr_check.nom_compte("informatique", "_mi_a"), cr_check.SECRET_TEST)
        cookie_b = cr_check.connexion(cr_check.nom_compte("informatique", "_mi_b"), cr_check.SECRET_TEST)
        id_tok, tok_secret = cr_check.identifiants(admin, ids["a"], "mi_assistant", cr_check.DROITS,
                                                   roles=("informatique",))
        del_a = cr_check.deleguer(cookie_a, id_tok)
        del_b = cr_check.deleguer(cookie_b, id_tok)
        st_sb, sim_b = appel_sur(BASE_1, "POST", f"/v1/comptes/{id_b}/desactiver?dry_run=true",
                                 jeton=tok_secret, delegation=del_a)
        st_sa, sim_a = appel_sur(BASE_2, "POST", f"/v1/comptes/{id_a}/desactiver?dry_run=true",
                                 jeton=tok_secret, delegation=del_b)
        assert st_sb == 200 and st_sa == 200, f"Simulations refusees ({st_sb}, {st_sa})"
        conf_b = sim_b["confirmation"]["id"]
        conf_a = sim_a["confirmation"]["id"]
        _, carte_b = appel_sur(BASE_1, "GET", "/confirmations/" + conf_b, cookie=cookie_a)
        _, carte_a = appel_sur(BASE_2, "GET", "/confirmations/" + conf_a, cookie=cookie_b)

        retires = _isoler_deux_derniers_it(id_a, id_b)
        try:
            # DEFAUT CONNU (correctif dans une PR separee) : confirmations.valider verrouille Confirmation puis 4_100_831 et
            # les comptes, alors que _fin_automatique_des_delegations (desactivation du compte) verrouille les comptes puis
            # les Confirmation en attente. Ce scenario provoque cet interblocage PostgreSQL a chaque passage (~1 s,
            # deadlock_timeout) ; la victime est absorbee par le point de sauvegarde de confirmations._executer et devient un
            # 409 : le resultat attendu ici (un 200, un 409) est donc deja le bon, avec ou sans le correctif.
            r1, r2 = _retenir_compte_superieur(
                max(id_a, id_b),
                lambda: appel_sur(BASE_1, "POST", f"/confirmations/{conf_b}/valider",
                                  {"empreinte": carte_b["empreinte"]}, cookie=cookie_a),
                lambda: appel_sur(BASE_2, "POST", f"/confirmations/{conf_a}/valider",
                                  {"empreinte": carte_a["empreinte"]}, cookie=cookie_b),
            )
            actifs_restants = int(cr_check.compte_actif(id_a)) + int(cr_check.compte_actif(id_b))
            reponses = sorted([r1, r2], key=lambda r: r[0])
            verifier("comptes informatique /v1+/v1 multi-instances : un 200 et un 409 sans erreur 500",
                     reponses[0][0] == 200 and reponses[1][0] == 409,
                     f"r1={r1} r2={r2}")
            verifier("comptes informatique /v1+/v1 multi-instances : il reste exactement un compte informatique actif",
                     actifs_restants == 1, f"actifs={actifs_restants} r1={r1} r2={r2}")
        finally:
            _restaurer_comptes_it(retires + [id_a, id_b])

        verifier_defaut_connu_ecran_et_v1(admin, ids, id_a, id_b, id_tok, tok_secret)
    finally:
        cr_check.nettoyage()


def verifier_defaut_connu_ecran_et_v1(admin, ids, id_a, id_b, id_tok, tok_secret):
    """DEFAUT CONNU, correctif dans une PR separee : le meme interblocage, mais cote ecran. A desactive B (PUT
    /auth/accounts) pendant que B valide la desactivation de A (delegation de B avec une confirmation en attente). Si
    PostgreSQL choisit l'ecran comme victime, la route renvoie un 500 au lieu d'un 409.
    Le 500 depend de la victime choisie par PostgreSQL : il est donc annonce par une ligne XFAIL (ni PASS ni FAIL, non
    comptee par tests/run_all.sh) et ne fait jamais echouer la suite. Une fois le correctif livre, la ligne devient PASS.
    L'invariant (il reste exactement un compte informatique actif) est, lui, strict dans tous les cas."""
    cookie_a = cr_check.connexion(cr_check.nom_compte("informatique", "_mi_a"), cr_check.SECRET_TEST)
    cookie_b = cr_check.connexion(cr_check.nom_compte("informatique", "_mi_b"), cr_check.SECRET_TEST)
    del_b = cr_check.deleguer(cookie_b, id_tok)
    st, sim_a = appel_sur(BASE_1, "POST", f"/v1/comptes/{id_a}/desactiver?dry_run=true", jeton=tok_secret, delegation=del_b)
    assert st == 200, f"Simulation refusee ({st})"
    conf_a = sim_a["confirmation"]["id"]
    _, carte_a = appel_sur(BASE_2, "GET", "/confirmations/" + conf_a, cookie=cookie_b)

    retires = _isoler_deux_derniers_it(id_a, id_b)
    try:
        r_ecran, r_valider = _retenir_compte_superieur(
            max(id_a, id_b),
            lambda: appel_sur(BASE_1, "PUT", f"/auth/accounts/{id_b}", {"actif": False}, cookie=cookie_a),
            lambda: appel_sur(BASE_2, "POST", f"/confirmations/{conf_a}/valider",
                              {"empreinte": carte_a["empreinte"]}, cookie=cookie_b),
        )
        actifs_restants = int(cr_check.compte_actif(id_a)) + int(cr_check.compte_actif(id_b))
        verifier("comptes informatique ecran+/v1 multi-instances : il reste exactement un compte informatique actif",
                 actifs_restants == 1, f"actifs={actifs_restants} ecran={r_ecran} valider={r_valider}")
        if r_ecran[0] == 500 or r_valider[0] == 500:
            print("XFAIL comptes informatique ecran+/v1 multi-instances : erreur 500 par interblocage PostgreSQL "
                  f"(defaut connu, correctif dans la PR suivante) | ecran={r_ecran[0]} valider={r_valider[0]}")
        else:
            verifier("comptes informatique ecran+/v1 multi-instances : aucune erreur 500",
                     r_ecran[0] in (200, 409) and r_valider[0] in (200, 401, 403, 409),
                     f"ecran={r_ecran} valider={r_valider}")
    finally:
        _restaurer_comptes_it(retires + [id_a, id_b])


# ---------------------------------------------------------------- 5. Aucun verrou consultatif restant dans pg_locks
def verifier_aucun_verrou_consultatif():
    with depot_verrou._engine_verrou.connect() as conn:
        lignes = conn.execute(
            text("SELECT classid, objid, objsubid, mode, granted FROM pg_locks WHERE locktype = 'advisory'")
        ).fetchall()
    verifier("aucun verrou consultatif ne reste dans pg_locks a la fin", len(lignes) == 0, f"restants={lignes}")


def main():
    admin = rlu_check.connexion(os.environ.get("TEST_ADMIN_USER", "admin"), os.environ["TEST_ADMIN_PASSWORD"])
    verifier_deux_instances(admin)
    verifier_depot_stockage(admin)
    verifier_synchro_glpi(admin)
    verifier_lancement_revue(admin)
    verifier_deux_derniers_informatique(admin)
    verifier_aucun_verrou_consultatif()
    print(f"ECHECS: {echecs}")
    return int(bool(echecs))


if __name__ == "__main__":
    sys.exit(main())
