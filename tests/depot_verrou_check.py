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

"""Un seul depot vers le stockage a la fois, sur la pile de test isolee (vraie base PostgreSQL, faux depots locaux).

1. Entre processus : ce script tient le verrou de depot ; l'API (autre processus) refuse alors un depot lance a l'ecran
   (409, message neutre) et accepte de nouveau une fois le verrou rendu.
2. Trois chemins en meme temps dans ce processus, chacun sur sa propre connexion (ecran, demarrage, action /v1 validee) :
   un faux depot lent compte les documents envoyes ; un seul depot a lieu et aucun document n'est envoye deux fois.
Aucun service de stockage reel : les depots sont remplaces par des fonctions locales.
"""
import json
import os
import sys
import threading
import time
import urllib.error
import urllib.request

os.environ.setdefault("KIKAN_ENV", "development")

from fastapi import HTTPException  # noqa: E402
from sqlalchemy import text  # noqa: E402

from app import depot_verrou, exploitation_actions, exploitation_actions_regles as regles  # noqa: E402
from app import main as app_main  # noqa: E402
from app.routers import storage_admin  # noqa: E402

BASE = os.environ.get("TEST_BASE_URL", "http://localhost:8000")
DOCUMENTS = [f"document-fictif-{i}" for i in range(5)]
echecs = 0


def verifier(libelle, condition):
    global echecs
    echecs += not condition
    print(("PASS " if condition else "FAIL ") + libelle)


def appel(methode, chemin, corps=None, cookie=None):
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
        return reponse.status, contenu


def verifier_entre_processus():
    statut, corps = appel("POST", "/auth/login", {"username": os.environ.get("TEST_ADMIN_USER", "admin"),
                                                  "password": os.environ["TEST_ADMIN_PASSWORD"]})
    assert statut == 200, f"Connexion de test refusee ({statut})"
    admin = corps["access_token"]
    with depot_verrou.depot_unique() as seul:
        verifier("ce script obtient le verrou de depot", seul)
        for chemin in ("/storage/sync", "/storage/pieces-jointes/sync"):
            debut = time.monotonic()
            statut, corps = appel("POST", chemin, cookie=admin)
            verifier(f"ecran pendant un depot d'un autre processus : {chemin} -> 409 neutre, sans attendre",
                     statut == 409 and corps.get("detail") == depot_verrou.DEPOT_EN_COURS and time.monotonic() - debut < 5)
    statut, _ = appel("POST", "/storage/sync", cookie=admin)
    verifier("verrou rendu : l'ecran depose de nouveau (200)", statut == 200)


class FauxStockage:
    """Faux depot lent : compte chaque document envoye, par chemin."""

    def __init__(self):
        self.envois = []
        self.verrou = threading.Lock()

    def deposer(self, chemin):
        def depot(_session):
            for document in DOCUMENTS:
                time.sleep(0.1)
                with self.verrou:
                    self.envois.append((chemin, document))
            return {"pending": len(DOCUMENTS), "synced": len(DOCUMENTS), "failed": 0, "errors": []}
        return depot


def verifier_trois_chemins():
    faux = FauxStockage()
    resultats, traces = {}, []
    origine = (storage_admin.storage.sync_pending, app_main.sync_pending, exploitation_actions.filestore.sync_pending,
               exploitation_actions.audit)
    depart = threading.Barrier(3)

    def ecran():
        depart.wait()
        try:
            resultats["ecran"] = storage_admin._depot_seul(faux.deposer("ecran"), None)
        except HTTPException as exc:
            resultats["ecran"] = exc.status_code

    def demarrage():
        depart.wait()
        time.sleep(0.05)
        app_main._sync_storage_in_background()
        resultats["demarrage"] = "fini"

    def api():
        depart.wait()
        time.sleep(0.05)
        exploitation_actions.executer_tache(regles.STOCKAGE_SYNC, {}, "api:fictif", "compte_fictif")
        resultats["api"] = "fini"

    try:
        app_main.sync_pending = faux.deposer("demarrage")
        exploitation_actions.filestore.sync_pending = faux.deposer("api")
        exploitation_actions.audit = lambda acteur, action, **kw: traces.append((action, kw.get("detail")))
        fils = [threading.Thread(target=f) for f in (ecran, demarrage, api)]
        for fil in fils:
            fil.start()
        for fil in fils:
            fil.join(timeout=30)
    finally:
        (storage_admin.storage.sync_pending, app_main.sync_pending, exploitation_actions.filestore.sync_pending,
         exploitation_actions.audit) = origine
    chemins = {chemin for chemin, _ in faux.envois}
    documents = [document for _, document in faux.envois]
    verifier("trois depots simultanes (ecran, demarrage, API) : un seul depot reel", len(chemins) == 1)
    verifier("aucun document envoye deux fois", sorted(documents) == sorted(DOCUMENTS))
    verifier("le premier depot est celui de l'ecran, les autres n'attendent pas indefiniment",
             chemins == {"ecran"} and resultats.get("demarrage") == "fini" and resultats.get("api") == "fini")
    verifier("l'action /v1 trace qu'un depot etait en cours", traces == [("api_stockage_sync_termine", regles.DEPOT_EN_COURS)])
    with depot_verrou.depot_unique() as seul:
        verifier("verrou rendu apres les depots", seul)


def verifier_rendu_sur_erreur():
    """Un depot qui echoue rend le verrou, et aucune session de la base ne le garde ensuite."""
    def depot_en_echec(_session):
        raise RuntimeError("panne fictive du stockage")
    try:
        storage_admin._depot_seul(depot_en_echec, None)
    except RuntimeError:
        pass
    with depot_verrou.depot_unique() as seul:
        verifier("depot en echec : verrou rendu", seul)
    with depot_verrou._engine_verrou.connect() as conn:
        restants = conn.execute(text("SELECT count(*) FROM pg_locks WHERE locktype = 'advisory' AND objid = :cle"),
                                {"cle": depot_verrou.VERROU_DEPOT}).scalar()
    verifier("aucune session ne garde le verrou de depot", restants == 0)


def main():
    verifier_entre_processus()
    verifier_trois_chemins()
    verifier_rendu_sur_erreur()
    print(f"ECHECS: {echecs}")
    return int(bool(echecs))


if __name__ == "__main__":
    sys.exit(main())
