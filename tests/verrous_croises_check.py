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
"""Ecritures en masse, tickets et remises croises deux a deux (salaries, postes, acces, materiels) : aucun interblocage PostgreSQL.

Usage :
  docker exec -i -e TEST_ADMIN_USER=admin -e TEST_ADMIN_PASSWORD=... kikan-api python - < tests/verrous_croises_check.py

Chaque couple d'operations, elle-meme comprise et dans les deux ordres de depart, travaille sur le meme jeu de donnees. Un frein tient
la fiche, le materiel et l'acces du milieu : la premiere operation prend ce qui precede et s'arrete, la seconde fait de meme, puis le
frein est leve. Deux ordres de verrous contraires se croisent alors a chaque passage, sans compter sur le hasard.
Un croisement avec une operation de ticket ajoute trois tickets de ces salaries, aussi tenus par le frein.
Les lignes sont rangees sur le disque par identifiant decroissant : une ecriture en masse sans ordre explicite les prend a l'envers.
Donnees fictives ZZVC (nettoyage : tests/cleanup_test_data.sql). Code de sortie 1 si un test echoue. Ce fichier reste en ASCII.
"""
import base64
import contextlib
import io
import itertools
import json
import os
import secrets
import sys
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import date

sys.path.insert(0, "/app")

from PIL import Image, ImageDraw  # noqa: E402
from sqlalchemy import text  # noqa: E402
from sqlalchemy.exc import DBAPIError  # noqa: E402
from sqlmodel import Session  # noqa: E402

from app import apitoken, glpi  # noqa: E402
from app.db import engine  # noqa: E402
from app.filestore import LOCAL_ROOT  # noqa: E402
from app.models import (Application, Asset, AssetType, Entite, ExternalLink, ImportLot, Poste, RevueAcces, RevueLigne, Service, User,  # noqa: E402
                        UserApplication)

B = os.environ.get("TEST_BASE_URL", "http://localhost:8000")
ADMIN = os.environ.get("TEST_ADMIN_USER", "admin")
ADMIN_PW = os.environ.get("TEST_ADMIN_PASSWORD", "")
fails = 0


def show(name, ok, detail=""):
    global fails
    if not ok:
        fails += 1
    print(("PASS " if ok else "FAIL ") + name + (" | " + str(detail)[:400] if detail else ""), flush=True)


def call(method, path, payload=None, bearer=None, cookie=None, delegation=None, raw=None, ctype="application/json"):
    h = {"Content-Type": ctype}
    if bearer:
        h["Authorization"] = "Bearer " + bearer
    if cookie:
        h["Cookie"] = "kikan_session=" + cookie
        h["X-Kikan-Request"] = "1"
    if delegation:
        h["X-Kikan-Delegation"] = delegation
    data = raw if raw is not None else json.dumps(payload).encode() if payload is not None else None
    try:
        r = urllib.request.urlopen(urllib.request.Request(B + path, data=data, method=method, headers=h), timeout=60)
        status, body = r.status, r.read()
    except urllib.error.HTTPError as e:
        status, body = e.code, e.read()
    try:
        return status, json.loads(body) if body else None
    except ValueError:
        return status, body


def adm(method, path, payload=None):
    return call(method, path, payload, bearer=ADM)


def interblocages():
    time.sleep(1.5)   # pg_stat_database est mis a jour avec un leger retard
    with Session(engine) as ses:
        return ses.exec(text("SELECT deadlocks FROM pg_stat_database WHERE datname = current_database()")).one()[0]


def identifiants(ses, table, nombre=3):
    """Identifiants reserves : inseres du plus grand au plus petit, ils sont ranges a l'envers sur le disque."""
    return [ses.execute(text(f"SELECT nextval(pg_get_serial_sequence('{table}', 'id'))")).scalar_one() for _ in range(nombre)]


class Terrain:
    """Trois salaries d'un meme service et d'un meme poste, leurs acces, trois materiels de meme type et de meme marque."""

    def __init__(self, numero, avec_acces):
        self.nom = f"ZZVC-{PASSAGE}-{numero}"
        self.appels = itertools.count(1)   # deux passages d'une meme operation n'ecrivent pas le meme nouveau nom
        with Session(engine, expire_on_commit=False) as ses:
            self.service, self.type = Service(nom=self.nom + "-srv"), AssetType(nom=self.nom + "-type")
            self.poste = Poste(code=self.nom + "-P", libelle=self.nom + " poste")
            self.app, self.app2 = Application(nom=self.nom + "-app"), Application(nom=self.nom + "-app2")
            ses.add_all([self.service, self.type, self.poste, self.app, self.app2])
            ses.flush()
            self.gens, self.materiels = identifiants(ses, "users"), identifiants(ses, "assets")
            self.acces = identifiants(ses, "user_applications") if avec_acces else []
            for i in reversed(range(3)):
                ses.add(User(id=self.gens[i], matricule=self.matricule(i), nom="FICTIF", prenom=self.nom, service=self.service.nom,
                             code_poste=self.poste.code, statut="sorti", date_sortie=date(2000, 1, 1)))
                ses.add(Asset(id=self.materiels[i], type=self.type.nom, marque=self.nom + "-marque", numero_serie=f"{self.nom}-s{i}",
                              identifiant_interne=f"{self.nom}-i{i}"))
                ses.flush()
                if avec_acces:
                    ses.add(UserApplication(id=self.acces[i], user_id=self.gens[i], application_id=self.app.id, acces=True))
                    ses.flush()
            ses.commit()
        self.tickets = []

    def matricule(self, i):
        return f"{self.nom}-{i}"

    def lot(self, kind, cle, ids):
        with Session(engine) as ses:
            lot = ImportLot(kind=kind, cree_par=ADMIN, nb_creees=len(ids), elements={"ids": {cle: list(reversed(ids))}})
            ses.add(lot)
            ses.commit()
            return lot.id

    def fiches(self):
        """Lot en sens inverse : une personne completee deux fois, une autre, puis une creation sur le meme poste ; le service
        demande est celui que le renommage est en train d'ecrire."""
        def fiche(i, **champs):
            return {"id_externe": self.matricule(i), "matricule": self.matricule(i), "service": self.nom + "-srv-1", **champs}
        return [fiche(2, email=f"{self.nom.lower()}-2@exemple.test"), fiche(2, date_arrivee="1999-01-01"),
                fiche(1, email=f"{self.nom.lower()}-1@exemple.test"), fiche(0, email=f"{self.nom.lower()}-0@exemple.test"),
                fiche(9, nom="FICTIF", prenom=self.nom + " neuf", code_poste=self.poste.code)]


def confirmer(methode, chemin, corps=None):
    s, r = call(methode, chemin + "?dry_run=true", corps, bearer=ASSISTANT, delegation=DELEGATION)
    conf = r.get("confirmation") if s == 200 else None
    if conf is None:
        raise RuntimeError(f"confirmation non proposee : {chemin} {s} {r}")
    return lambda: call("POST", f"/confirmations/{conf['id']}/valider", {"empreinte": conf["empreinte"]}, cookie=ADM)


def importer_fichier(kind, contenu):
    bd = "----kikanZZVC"
    corps = (f'--{bd}\r\nContent-Disposition: form-data; name="file"; filename="f.csv"\r\nContent-Type: text/csv\r\n\r\n'
             f"{contenu}\r\n--{bd}--\r\n").encode()
    return lambda: call("POST", f"/import/{kind}", raw=corps, bearer=ADM, ctype="multipart/form-data; boundary=" + bd)


def import_acces(t):
    return importer_fichier("acces_applicatifs", "matricule_utilisateur,application,acces,note\n"
                            + "".join(f"{t.matricule(i)},{t.app2.nom},oui,\n" for i in (2, 1, 0)))


def import_affectations(t):
    return importer_fichier("affectations", "matricule_utilisateur,identifiant_interne_actif,date_remise\n"
                            + "".join(f"{t.matricule(i)},{t.nom}-i{i},2020-01-01\n" for i in (2, 1, 0)))


def lot_salaries(t):
    fiches = t.fiches()
    return lambda: call("POST", "/v1/users/_batch", {"items": fiches}, bearer=OUTIL)


def lot_materiels(t):
    items = [{"id_externe": f"{t.nom}-m{i}", "type": t.type.nom, "marque": t.nom + "-marque", "numero_serie": f"{t.nom}-s{i}",
              "notes": note} for note in ("zz", "zz bis") for i in (2, 0, 1)]
    return lambda: call("POST", "/v1/assets/_batch", {"items": items}, bearer=OUTIL)


def import_glpi(t):
    fiches = {f"{f['id_externe']}-{n}": {**f, "externe_id": f["id_externe"], "entite_id": None,
                                         "date_arrivee": None} for n, f in enumerate(t.fiches())}
    config = glpi.GlpiConfig(True, "", True, [], [], {}, None, 0, {}, "")

    def appliquer():
        try:
            with Session(engine) as ses:
                return 200, glpi.import_apply(ses, config, glpi.Snapshot(users=fiches), [], [{"externe_id": x} for x in fiches])
        except Exception as exc:  # noqa: BLE001
            return 500, repr(exc)
    return appliquer


def cloture(t):
    with Session(engine) as ses:
        revue = RevueAcces(titre=t.nom, cree_par=ADMIN, perimetre={"entites": [], "applications": [t.app.id]})
        ses.add(revue)
        ses.flush()
        for i in reversed(range(len(t.acces))):
            ses.add(RevueLigne(revue_id=revue.id, user_id=t.gens[i], user_application_id=t.acces[i], matricule=t.matricule(i),
                               application=t.app.nom, decision="a_retirer"))
        ses.commit()
        rid = revue.id
    return lambda: adm("POST", f"/revues/{rid}/cloturer")


def differe(methode, chemin, corps=None):
    return lambda: adm(methode, chemin, corps)


def renommer(t, liste, objet, ecrire):
    return ecrire("PUT", f"/parametres/{liste}/{objet.id}", {"nom": f"{objet.nom}-{next(t.appels)}", "actif": True})


def coder(t, ecrire):
    return ecrire("PUT", f"/parametres/postes/{t.poste.id}/code", {"code": f"{t.poste.code}{next(t.appels)}", "salaries": 3})


def v1(methode, chemin, corps=None):
    return confirmer(methode, "/v1" + chemin, corps)


def annuler(t, *lot):
    return differe("POST", f"/import/lots/{t.lot(*lot)}/annuler")


# Nom -> preparation (rend l'appel a lancer). Les salaries qu'une operation supprime ne portent pas d'acces (elle refuserait).
OPERATIONS = {
    "service (ecran)": lambda t: renommer(t, "services", t.service, differe),
    "service (/v1)": lambda t: renommer(t, "services", t.service, v1),
    "code de poste (ecran)": lambda t: coder(t, differe),
    "code de poste (/v1)": lambda t: coder(t, v1),
    "lot de salaries (/v1)": lot_salaries,
    "import GLPI": import_glpi,
    "fiche (ecran)": lambda t: differe("PUT", f"/users/{t.gens[1]}", {"matricule": t.matricule(1), "nom": "FICTIF", "prenom": t.nom,
                                       "statut": "sorti", "service": t.nom + "-srv-1", "code_poste": t.poste.code}),
    "suppression de salaries": lambda t: differe("POST", "/users/suppression-lot", {"ids": t.gens[::-1], "simulation": False}),
    "annulation d'import de salaries": lambda t: annuler(t, "utilisateurs", "salarie", t.gens),
    "purge RGPD": lambda t: differe("POST", "/rgpd/purge", {"ids": t.gens}),
    "import d'acces": import_acces,
    "annulation d'import d'acces": lambda t: annuler(t, "acces_applicatifs", "acces", t.acces),
    "cloture de revue": cloture,
    "retrait d'anomalies": lambda t: differe("POST", "/revues/anomalies/retirer", {"ids": t.acces[::-1]}),
    "type de materiel (ecran)": lambda t: renommer(t, "types", t.type, differe),
    "fusion de marques (ecran)": lambda t: differe("POST", "/parametres/marques/fusion",
                                                   {"sources": [t.nom + "-marque"], "cible": f"{t.nom}-marque-{next(t.appels)}"}),
    "reforme de materiels": lambda t: differe("POST", "/assets/reforme-lot", {"ids": t.materiels[::-1], "simulation": False}),
    "suppression de materiels": lambda t: differe("POST", "/assets/suppression-lot", {"ids": t.materiels[::-1], "simulation": False}),
    "annulation d'import de materiels": lambda t: annuler(t, "materiel", "actif", t.materiels),
    "import d'affectations": import_affectations,
    "lot de materiels (/v1)": lot_materiels,
}


def annulation_d_affectations(t, appel=differe):
    """Lot d'import d'affectations reel (trois remises), puis son annulation (ecran, ou clic d'une demande /v1)."""
    if not getattr(t, "lot_affectations", None):   # le couple avec elle-meme annule deux fois le meme lot
        s, r = import_affectations(t)()
        if s != 200 or not r.get("lot_id"):
            raise RuntimeError(f"import {s} {r}")
        t.lot_affectations = r["lot_id"]
    prefixe = "/v1" if appel is confirmer else ""
    return appel("POST", f"{prefixe}/import/lots/{t.lot_affectations}/annuler")


OPERATIONS["annulation d'import d'affectations"] = annulation_d_affectations
OPERATIONS["annulation d'import d'affectations (/v1)"] = lambda t: annulation_d_affectations(t, confirmer)
OPERATIONS["type de materiel (/v1)"] = lambda t: renommer(t, "types", t.type, v1)


def csv_affectations(t, rangs=(2, 1, 0)):
    return "matricule_utilisateur,identifiant_interne_actif,date_remise\n" + "".join(
        f"{t.matricule(i)},{t.nom}-i{i},2020-01-01\n" for i in rangs)


def import_affectations_clic(t, rangs=(2, 1, 0)):
    fichier = base64.b64encode(csv_affectations(t, rangs).encode()).decode()
    return confirmer("POST", "/v1/import/affectations", {"fichier": fichier, "strict": False})


def signature():
    image = Image.new("RGBA", (1000, 400), (0, 0, 0, 0))
    ImageDraw.Draw(image).line([(100, 300), (250, 110), (380, 300), (520, 130), (700, 290)], fill=(17, 17, 17, 255), width=7)
    tampon = io.BytesIO()
    image.save(tampon, "PNG")
    return "data:image/png;base64," + base64.b64encode(tampon.getvalue()).decode()


SIGNE = {"consent": True, "signature_image": signature(), "strokes": 4, "duration_ms": 1800}


def retour(t):
    """Le salarie 1 rend le materiel 1, remis a la preparation (deja remis a lui par un lot du meme terrain : 409 ou 422)."""
    s, r = adm("POST", "/assignments", {"user_id": t.gens[1], "asset_ids": [t.materiels[1]], "sans_charte": True})
    if s not in (201, 409, 422):
        raise RuntimeError(f"remise {s} {r}")
    return differe("POST", "/lifecycle/restituer", {"user_id": t.gens[1], **SIGNE})


def cree(preparation):
    """Une creation repond 201 : compte comme une ecriture aboutie."""
    def preparer(t):
        appel = preparation(t)

        def lancer():
            statut, corps = appel()
            return (200 if statut == 201 else statut), corps
        return lancer
    return preparer


def ticket_v1(t):
    ext = f"{t.nom}-t{next(t.appels)}"
    return lambda: call("PUT", "/v1/tickets/" + ext, {"nature_code": "autre", "titre": t.nom, "demandeur_matricule": t.matricule(0),
                                                      "asset_identifiant": f"{t.nom}-i1"}, bearer=OUTIL)


TICKETS = {
    "ticket cree": cree(lambda t: differe("POST", "/tickets", {"nature_code": "autre", "titre": t.nom, "description": "z",
                                          "user_id": t.gens[0], "asset_id": t.materiels[1], "assigne_a_account_id": MOI})),
    "ticket cree (/v1)": cree(ticket_v1),
    "ticket modifie": lambda t: differe("PUT", f"/tickets/{t.tickets[1]}", {"asset_id": t.materiels[2], "criticite": "critique",
                                        "assigne_a_account_id": MOI}),
    "fiche correctif": lambda t: differe("PUT", f"/tickets/{t.tickets[1]}/correctif",
                                         {"importance_choisie": "critique", "analyse": "zz"}),
    "statut de ticket": lambda t: differe("POST", f"/tickets/{t.tickets[1]}/statut", {"statut": "en_cours"}),
    "commentaire de ticket": cree(lambda t: differe("POST", f"/tickets/{t.tickets[1]}/commentaires", {"contenu": "zz"})),
}
OPERATIONS.update(TICKETS)
OPERATIONS["remise"] = cree(lambda t: differe("POST", "/assignments", {"user_id": t.gens[0],
                            "asset_ids": [t.materiels[2], t.materiels[1]], "sans_charte": True}))


def garnir(t, *noms):
    """Tickets du terrain pour un croisement qui en a besoin ; une remise et la creation /v1 demandent des salaries actifs."""
    if set(noms) & {"remise", "retour de materiel", "ticket cree (/v1)"}:
        with Session(engine) as ses:
            ses.execute(text("UPDATE users SET statut='actif', date_sortie=NULL WHERE id = ANY(:i)"), {"i": t.gens})
            ses.commit()
    if set(noms) & set(TICKETS):
        for i in range(3):
            s, r = adm("POST", "/tickets", {"nature_code": "correctif_securite", "titre": t.nom, "description": "z",
                                            "user_id": t.gens[i], "asset_id": t.materiels[i]})
            if s != 201:
                raise RuntimeError(f"ticket {s} {r}")
            t.tickets.append(r["id"])
    return t


SANS_ACCES = {"suppression de salaries", "annulation d'import de salaries"}
AVEC_ACCES = {"annulation d'import d'acces", "cloture de revue", "retrait d'anomalies"}

ATTENTES = text("""WITH RECURSIVE retenues(pid) AS (
    SELECT CAST(:frein AS int) UNION
    SELECT a.pid FROM pg_stat_activity a JOIN retenues r ON r.pid = ANY(pg_blocking_pids(a.pid)))
  SELECT count(*) - 1 FROM retenues""")
FREINS = (("users", "gens"), ("assets", "materiels"), ("user_applications", "acces"), ("tickets", "tickets"))
UN_CLIC_A_LA_FOIS = threading.Lock()   # les clics /v1 prennent tous la ligne du meme compte : jamais deux couples ensemble
numeros = itertools.count(1)
TERRAINS = {}
PASSAGE = int(time.time()) % 100000   # relancee sans nettoyage, la suite n'ecrit pas les memes noms


def arretees(pid, fils, delai=5):
    """Chaque operation lancee est arretee (par le frein ou par l'autre) ou terminee."""
    fin = time.monotonic() + delai
    with Session(engine) as ses:
        while time.monotonic() < fin:
            retenues = ses.execute(ATTENTES, {"frein": pid}).scalar_one()
            if retenues + sum(not f.is_alive() for f in fils) >= len(fils):
                return True
            ses.rollback()   # pg_stat_activity ne change pas pendant une transaction
            time.sleep(0.02)
    return False


def croiser(premiere, seconde):
    """Rend (motif d'echec ou None, statuts)."""
    t = Terrain(next(numeros), bool({premiere, seconde} & AVEC_ACCES) or not {premiere, seconde} & SANS_ACCES)
    garnir(t, premiere, seconde)
    TERRAINS[t.nom] = (premiere, seconde)
    resultats, fils, places = {}, [], True
    appels = [OPERATIONS[premiere](t), OPERATIONS[seconde](t)]

    def lancer(i):
        try:
            resultats[i] = appels[i]()
        except Exception as exc:  # noqa: BLE001
            resultats[i] = (0, repr(exc))

    with Session(engine) as frein:
        for table, attribut in FREINS:
            for ligne in getattr(t, attribut)[1:2]:
                frein.execute(text(f"SELECT id FROM {table} WHERE id = :i FOR UPDATE"), {"i": ligne})
        pid = frein.execute(text("SELECT pg_backend_pid()")).scalar_one()
        for i in range(2):
            fils.append(threading.Thread(target=lancer, args=(i,)))
            fils[-1].start()
            places = arretees(pid, fils) and places
        frein.commit()
    for f in fils:
        f.join(90)
    statuts = [resultats.get(i, (0, "sans reponse")) for i in range(2)]
    for nom, (s, r) in zip((premiere, seconde), statuts):
        # 404, 409 (422 pour un ticket ou une remise) : l'autre operation a deja change ou supprime ces lignes
        rien_a_rendre = s == 400 and nom == "retour de materiel"
        if s not in (200, 404, 409) and not rien_a_rendre and not (s == 422 and (nom in TICKETS or nom == "remise")):
            return f"statut {s}", statuts
        rendu = json.dumps(r, ensure_ascii=False, default=str)
        if "modification_concurrente" in rendu:   # interblocage rendu en 409, ou en element de lot refuse derriere un 200
            return "interblocage", statuts
        if "non traitables" in rendu:
            return "element refuse sans motif", statuts
    return (None if places else "operation non arretee a temps"), statuts


def couple(noms):
    par_clic = any("/v1)" in n and "lot" not in n for n in noms)
    with UN_CLIC_A_LA_FOIS if par_clic else contextlib.nullcontext():
        try:
            return noms, *croiser(*noms)
        except Exception as exc:  # noqa: BLE001
            return noms, "preparation impossible", [(0, repr(exc))]


def seule(nom):
    """Sans concurrence, l'operation ecrit vraiment : un refus (droit, liste fermee) viderait ses croisements de leur sens."""
    try:
        s, r = OPERATIONS[nom](garnir(Terrain(next(numeros), nom not in SANS_ACCES), nom))()
    except Exception as exc:  # noqa: BLE001
        return False, repr(exc)
    refus = (r.get("refuses"), r.get("errors"), [x for x in (r.get("resume") or {}) if "refuse" in x]) if isinstance(r, dict) else ()
    return s == 200 and not any(refus), (s, r)


def jeton(corps):
    s, r = adm("POST", "/integrations/tokens", {"source": "zzvc", "portee_globale": True, "jours": 1, **corps})
    if s != 201:
        sys.exit(f"Jeton refuse : {s}")
    return r["jeton"], r["id"]


s, b = call("POST", "/auth/login", {"username": ADMIN, "password": ADMIN_PW})
if s != 200:
    sys.exit("Connexion admin impossible")
ADM = b["access_token"]
with Session(engine) as _ses:
    MOI = _ses.execute(text("SELECT id FROM accounts WHERE username = :u"), {"u": ADMIN}).scalar_one()
OUTIL, _ = jeton({"nom": "ZZVC Outil", "droits": ["users_ecriture", "assets_ecriture", "tickets_ecriture", "tickets_creation"],
                  "usage": "outil",
                   "mode_strict": False})
ASSISTANT, TID = jeton({"nom": "ZZVC Assistant", "droits": ["parametrage_ecriture", "postes_code_ecriture", "import_action"], "usage": "assistant",
                        "roles_delegants": ["informatique"]})
s, r = call("POST", "/delegations", {"token_id": TID}, cookie=ADM)
DELEGATION = r["delegation"] if s == 201 else None

print("== Chaque couple, dans les deux ordres de depart ==")
debut, avant = time.monotonic(), interblocages()
for operation in OPERATIONS:
    ecrit, detail = seule(operation)
    if not ecrit:
        show(f"seule : {operation}", False, detail)
show("chaque operation, seule, ecrit", fails == 0)
CHOIX = [c for c in os.environ.get("CROISES", "").split(";") if c]
COUPLES = [c for c in itertools.product(OPERATIONS, repeat=2) if not CHOIX or set(c) <= set(CHOIX)]
# Clic d'un import d'affectations et retour : croises avec la remise et l'import seulement (chaque clic compte dans le debit du
# jeton assistant, limite par minute).
OPERATIONS["import d'affectations (/v1)"] = import_affectations_clic
OPERATIONS["retour de materiel"] = cree(retour)
for _nom in ("import d'affectations (/v1)", "retour de materiel"):
    ecrit, detail = seule(_nom)
    if not ecrit:
        show(f"seule : {_nom}", False, detail)
    for _autre in ("remise", "retour de materiel", "import d'affectations"):
        if _nom != _autre:
            COUPLES += [c for c in ((_nom, _autre), (_autre, _nom)) if not CHOIX or set(c) <= set(CHOIX)]
COUPLES = list(dict.fromkeys(COUPLES))
COUPLES.sort(key=lambda c: not any("/v1)" in n for n in c))   # les clics, l'un apres l'autre, commencent les premiers
with ThreadPoolExecutor(2) as groupe:
    RESULTATS = list(groupe.map(couple, COUPLES))
for noms, motif, statuts in RESULTATS:
    if motif:
        show(" puis ".join(noms), False, (motif, statuts))
if os.environ.get("CROISES_DETAIL"):
    for noms, motif, statuts in RESULTATS:
        print("     ", " | ".join(noms), [s for s, _ in statuts], [str(r)[:110] for s, r in statuts if s >= 400])
show(f"{len(COUPLES)} croisements de {len({n for c in COUPLES for n in c})} operations : chacun aboutit",
     not any(motif for _, motif, _ in RESULTATS), f"{time.monotonic() - debut:.0f} s")

SANS_DETENTEUR = """SELECT a.numero_serie FROM assets a WHERE a.numero_serie LIKE 'ZZVC-%' AND a.statut = 'affecte' AND NOT EXISTS (
  SELECT 1 FROM assignment_assets l WHERE l.asset_id = a.id AND l.date_retour IS NULL AND l.non_restitue_le IS NULL)"""
# La purge RGPD est ecartee de ce croisement.
with Session(engine) as _ses:
    orphelins = [serie for (serie,) in _ses.execute(text(SANS_DETENTEUR))
                 if "purge RGPD" not in TERRAINS.get(serie.rsplit("-", 1)[0], ("purge RGPD",))]
show("apres les croisements : aucun materiel affecte sans detenteur", not orphelins,
     [TERRAINS[s.rsplit("-", 1)[0]] for s in orphelins])

print("== Fiche qui rejoint le service ou le poste pendant l'attente ==")


def ajoutee_pendant_l_attente(nom, operation, champ):
    """La liste des salaries est lue avant l'attente : le nouveau venu n'est ni oublie, ni pris hors de l'ordre (409, on recommence)."""
    t = Terrain(next(numeros), True)
    ancien = getattr(t, champ)
    with Session(engine) as frein:
        frein.execute(text("SELECT id FROM users WHERE id = :i FOR UPDATE"), {"i": t.gens[0]})
        pid = frein.execute(text("SELECT pg_backend_pid()")).scalar_one()
        reponse = []
        fil = threading.Thread(target=lambda: reponse.append(operation(t, 3)))
        fil.start()
        attend = arretees(pid, [fil]) and fil.is_alive()
        ajoutee = True
        with Session(engine) as ses:
            ses.execute(text("SET LOCAL lock_timeout = '3s'"))
            ses.add(User(matricule=t.matricule(4), nom="FICTIF", prenom=t.nom, service=t.service.nom, code_poste=t.poste.code))
            try:
                ses.commit()
            except DBAPIError:
                ajoutee = False
        frein.commit()
    fil.join(60)

    def valeurs():
        with Session(engine) as ses:
            colonne = {"service": "service", "poste": "code_poste"}[champ]
            return {v for v, in ses.execute(text(f"SELECT {colonne} FROM users WHERE prenom = :p"), {"p": t.nom})}
    code = {"service": "service_salaries_modifies", "poste": "poste_salaries_modifies"}[champ]
    refusee = attend and ajoutee and reponse[0][0] == 409 and reponse[0][1].get("code") == code and valeurs() == {ancien.nom if champ == "service" else ancien.code}
    s, _ = operation(t, 4)
    show(f"{nom} : 409 sans rien ecrire, puis les quatre fiches suivent", refusee and s == 200 and len(valeurs()) == 1
         and valeurs() != {ancien.nom if champ == "service" else ancien.code}, (attend, reponse, s, valeurs()))


ajoutee_pendant_l_attente("renommage d'un service", lambda t, n: renommer(t, "services", t.service, differe)(), "service")
ajoutee_pendant_l_attente("changement du code d'un poste", lambda t, n: adm(
    "PUT", f"/parametres/postes/{t.poste.id}/code", {"code": f"{t.poste.code}{next(t.appels)}", "salaries": n}), "poste")


def fiche_pendant_un_renommage():
    """La fiche est lue avec l'ancien service, puis attend le renommage : l'ecrire telle quelle recreerait l'ancien service."""
    t = Terrain(next(numeros), True)
    fiche = {"matricule": t.matricule(0), "nom": "FICTIF", "prenom": t.nom, "statut": "sorti", "service": t.service.nom}
    reponses, fils = {}, []
    with Session(engine) as frein:
        frein.execute(text("SELECT id FROM users WHERE id = :i FOR UPDATE"), {"i": t.gens[0]})
        pid = frein.execute(text("SELECT pg_backend_pid()")).scalar_one()
        for nom, appel in (("renommage", renommer(t, "services", t.service, differe).__call__),
                           ("fiche", differe("PUT", f"/users/{t.gens[0]}", fiche))):
            fils.append(threading.Thread(target=lambda n=nom, a=appel: reponses.update({n: a()})))
            fils[-1].start()
            arretees(pid, fils)
        frein.commit()
    for f in fils:
        f.join(60)
    with Session(engine) as ses:
        ancien = ses.execute(text("SELECT count(*) FROM services WHERE nom = :n"), {"n": t.service.nom}).scalar_one()
    statuts = {n: (s, r.get("code") if isinstance(r, dict) else r) for n, (s, r) in reponses.items()}
    show("fiche pendant le renommage de son service : 409, l'ancien service n'est pas recree",
         statuts["renommage"][0] == 200 and statuts["fiche"] == (409, "fiche_service_modifie") and ancien == 0, (statuts, ancien))


fiche_pendant_un_renommage()

print("== Ecriture d'un autre validee pendant l'attente ==")


def pendant(avant_l_appel, appel):
    """Une transaction tient et modifie des lignes ; l'appel s'arrete sur elles, puis elle est validee. Rend sa reponse."""
    reponse = []
    with Session(engine) as frein:
        for requete, parametres in avant_l_appel:
            frein.execute(text(requete), parametres)
        pid = frein.execute(text("SELECT pg_backend_pid()")).scalar_one()
        fil = threading.Thread(target=lambda: reponse.append(appel()))
        fil.start()
        arretees(pid, [fil])
        frein.commit()
    fil.join(60)
    return reponse[0] if reponse else (0, "sans reponse")


def lire(requete, **parametres):
    with Session(engine) as ses:
        return ses.execute(text(requete), parametres).scalar_one()


TENIR = "SELECT id FROM {} WHERE id = :i FOR UPDATE"

print("== Clic d'un import d'affectations en cours : remise et retour du meme salarie ==")


def pendant_le_clic(t, clic, autre):
    """Le clic est arrete sur sa derniere ecriture (le lot), ses fiches et materiels verrouilles ; puis l'autre part."""
    resultats = {}
    with Session(engine) as frein:
        frein.execute(text("LOCK TABLE import_lots IN EXCLUSIVE MODE"))
        pid = frein.execute(text("SELECT pg_backend_pid()")).scalar_one()
        fils = []
        for nom, appel in (("clic", clic), ("autre", autre)):
            fils.append(threading.Thread(target=lambda n=nom, a=appel: resultats.__setitem__(n, a())))
            fils[-1].start()
            attendu = arretees(pid, fils)
        frein.commit()
    for fil in fils:
        fil.join(60)
    return attendu, resultats.get("clic", (0, "")), resultats.get("autre", (0, ""))


def detention(t, i):
    return (lire("SELECT statut FROM assets WHERE id = :i", i=t.materiels[i]),
            lire("SELECT count(*) FROM assignment_assets WHERE asset_id = :i AND date_retour IS NULL", i=t.materiels[i]))


def actifs():
    t = Terrain(next(numeros), False)
    return garnir(t, "remise")


for libelle, preparer, statuts, attendu_detention in (
        ("remise du meme materiel", lambda t: differe("POST", "/assignments", {"user_id": t.gens[0], "asset_ids": [t.materiels[0]],
                                                      "sans_charte": True}), (409, 422), ("affecte", 1)),
        ("retour d'un autre materiel", retour, (201,), ("affecte", 1))):
    t = actifs()
    clic = import_affectations_clic(t, (0,))
    autre = preparer(t)
    arretes, c, a = pendant_le_clic(t, clic, autre)
    etat = (detention(t, 0), detention(t, 1))
    show(f"pendant le clic d'import, {libelle} : clic 200, reponse et detention finale attendues",
         arretes and c[0] == 200 and a[0] in statuts and etat[0] == attendu_detention and etat[1][1] == 0, (arretes, c, a[0], etat))

# L'inverse : la remise ou le retour tient ses lignes, le clic ne les attend pas (409, rien d'ecrit).
for libelle, preparer, apres in (
        ("remise", lambda t: differe("POST", "/assignments", {"user_id": t.gens[0], "asset_ids": [t.materiels[0]],
                                     "sans_charte": True}), 201),
        ("retour", retour, 201)):
    t = actifs()
    clic = import_affectations_clic(t, (0, 1))
    autre = preparer(t)
    resultats = {}
    with Session(engine) as frein:
        frein.execute(text("LOCK TABLE assignment_assets IN EXCLUSIVE MODE"))
        pid = frein.execute(text("SELECT pg_backend_pid()")).scalar_one()
        fil = threading.Thread(target=lambda: resultats.__setitem__("autre", autre()))
        fil.start()
        arretes = arretees(pid, [fil])
        c = clic()
        frein.commit()
    fil.join(60)
    lots = lire("SELECT count(*) FROM assignments WHERE user_id = ANY(:i) AND cree_par = 'import'", i=t.gens)
    show(f"{libelle} en cours puis clic d'import : 409 sans attendre, rien d'ecrit",
         arretes and c[0] == 409 and lots == 0 and resultats.get("autre", (0,))[0] == apres,
         (arretes, c, resultats.get("autre", (0, ""))[0], lots))

t = Terrain(next(numeros), True)
courriel = f"{t.nom.lower()}-neuf@exemple.test"
s, r = pendant([(TENIR.format("users"), {"i": t.gens[0]}), ("UPDATE users SET email = :e WHERE id = :i", {"e": courriel, "i": t.gens[0]})],
               differe("PUT", f"/users/{t.gens[0]}", {"matricule": t.matricule(0), "nom": "FICTIF", "prenom": t.nom, "statut": "sorti",
                                                      "service": t.service.nom}))
garde = lire("SELECT email FROM users WHERE id = :i", i=t.gens[0])
show("e-mail ajoute pendant l'attente, fiche enregistree sans ce champ : conserve", s == 200 and garde == courriel, (s, garde))

t = Terrain(next(numeros), True)
annuler_le_lot = annulation_d_affectations(t, confirmer)
s, r = pendant([(TENIR.format("users"), {"i": t.gens[0]}),
                ("UPDATE assets SET statut = 'rendu' WHERE id = :i", {"i": t.materiels[0]}),
                ("UPDATE assignments SET statut = 'restitue', date_restitution = now() WHERE user_id = :i", {"i": t.gens[0]})],
               annuler_le_lot)
restees = lire("SELECT count(*) FROM assignments WHERE user_id = ANY(:i)", i=t.gens)
show("affectation rendue pendant l'attente, clic /v1 : annulation refusee, rien supprime", s == 409 and restees == 3, (s, r, restees))

t = Terrain(next(numeros), True)
annuler_le_lot = annulation_d_affectations(t)
s, r = pendant([(TENIR.format("assets"), {"i": t.materiels[0]}), ("UPDATE import_lots SET statut = 'annule' WHERE id = :i",
                {"i": t.lot_affectations})], annuler_le_lot)
show("lot annule pendant l'attente : pas d'annulation deux fois", s == 409 and r.get("code") == "import_deja_annule", (s, r))

t = Terrain(next(numeros), True)
with Session(engine) as ses:
    ses.execute(text("UPDATE assets SET statut = 'affecte' WHERE id = :i"), {"i": t.materiels[0]})
    ses.commit()
s, r = pendant([(TENIR.format("assets"), {"i": t.materiels[0]}), ("UPDATE assets SET statut = 'stock' WHERE id = :i", {"i": t.materiels[0]})],
               import_affectations(t))
s2 = adm("POST", f"/import/lots/{r.get('lot_id')}/annuler")[0] if s == 200 else None
statut = lire("SELECT statut FROM assets WHERE id = :i", i=t.materiels[0])
show("materiel rendu pendant l'attente, import puis annulation : il reste en stock",
     s == 200 and s2 == 200 and statut == "stock", (s, s2, statut))

t = Terrain(next(numeros), True)
annuler_le_lot = annulation_d_affectations(t)
s, r = pendant([(TENIR.format("users"), {"i": t.gens[0]}),
                ("UPDATE assets SET statut = 'rendu' WHERE id = :i", {"i": t.materiels[0]}),
                ("UPDATE assignments SET statut = 'restitue', date_restitution = now() WHERE user_id = :i", {"i": t.gens[0]})],
               annuler_le_lot)
restees = lire("SELECT count(*) FROM assignments WHERE user_id = ANY(:i)", i=t.gens)
show("affectation rendue pendant l'attente : annulation refusee, rien supprime", s == 409 and restees == 3, (s, r, restees))

t = Terrain(next(numeros), True)
s, r = pendant([(TENIR.format("assets"), {"i": t.materiels[0]}),
                ("UPDATE assets SET marque = 'ZZVC-autre' WHERE id = :i", {"i": t.materiels[0]})],
               differe("POST", "/parametres/marques/fusion", {"sources": [t.nom + "-marque"], "cible": t.nom + "-cible"}))
show("fusion de marques : le nombre annonce est celui des materiels ecrits", s == 200 and r.get("materiels") == 2, (s, r))

# Securite : un jeton limite a une entite n'attend pas un materiel d'une autre, meme tenu (le delai en revelerait l'existence).
with Session(engine, expire_on_commit=False) as ses:
    ici, ailleurs = Entite(code=f"ZZVC{PASSAGE}A", nom=f"ZZVC{PASSAGE}A"), Entite(code=f"ZZVC{PASSAGE}B", nom=f"ZZVC{PASSAGE}B")
    ses.add_all([ici, ailleurs])
    ses.flush()
    cache = Asset(type="ZZVC", numero_serie=f"ZZVC-{PASSAGE}-cache", entite_id=ailleurs.id)
    ses.add(cache)
    ses.commit()
limite, _ = jeton({"nom": "ZZVC Limite", "droits": ["assets_ecriture"], "usage": "outil", "mode_strict": False,
                   "portee_globale": False, "entites": [ici.id]})
reponse = []
with Session(engine) as frein:
    frein.execute(text(TENIR.format("assets")), {"i": cache.id})
    fil = threading.Thread(target=lambda: reponse.append(call("POST", "/v1/assets/_batch", {"items": [
        {"id_externe": f"ZZVC-{PASSAGE}-x", "type": "ZZVC", "numero_serie": cache.numero_serie, "entite_code": ici.code}]},
        bearer=limite)))
    fil.start()
    fil.join(8)
    repondu = not fil.is_alive()
    frein.commit()
fil.join(60)
show("lot de materiels, jeton limite : aucun materiel hors perimetre n'est attendu", repondu and reponse[0][0] == 200,
     (repondu, reponse))
print("== La portee est relue apres l'attente ==")
MDP = "Aa1!" + secrets.token_hex(12)


def compte_limite(role):
    nom = f"zzvc-{PASSAGE}-{role}"
    s, r = adm("POST", "/auth/accounts", {"username": nom, "password": MDP, "role": role, "entites": [ici.id]})
    if s != 201:
        sys.exit(f"Compte refuse : {s}")
    s, r = call("POST", "/auth/login", {"username": nom, "password": MDP})
    if s != 200:
        sys.exit(f"Connexion refusee : {s}")
    return r["access_token"]


RH = compte_limite("rh")   # informatique est toujours globale : imports et annulations n'ont pas de portee


def terrain_ici():
    t = Terrain(next(numeros), False)
    with Session(engine) as ses:
        ses.execute(text("UPDATE users SET entite_id = :e, statut = 'actif', date_sortie = NULL WHERE id = ANY(:i)"),
                    {"e": ici.id, "i": t.gens})
        ses.execute(text("UPDATE assets SET entite_id = :e WHERE id = ANY(:i)"), {"e": ici.id, "i": t.materiels})
        ses.commit()
    return t


def transferee(t, appel):
    """La fiche 0 change d'entite et d'e-mail pendant que l'appel attend son verrou."""
    courriel = f"{t.nom.lower()}-transfert@exemple.test"
    s, r = pendant([(TENIR.format("users"), {"i": t.gens[0]}),
                    ("UPDATE users SET entite_id = :e, email = :m WHERE id = :i", {"e": ailleurs.id, "m": courriel, "i": t.gens[0]})],
                   appel)
    return s, r, courriel


def affectations(t):
    return lire("SELECT count(*) FROM assignments WHERE user_id = ANY(:i)", i=t.gens)


for libelle, entite in (("avec", {"entite_id": ici.id}), ("sans", {})):
    t = terrain_ici()
    s, r, courriel = transferee(t, lambda: call("PUT", f"/users/{t.gens[0]}", {"matricule": t.matricule(0), "nom": "FICTIF",
                                "prenom": t.nom, "statut": "actif", "service": t.service.nom, **entite}, bearer=RH))
    garde = (lire("SELECT entite_id FROM users WHERE id = :i", i=t.gens[0]), lire("SELECT email FROM users WHERE id = :i", i=t.gens[0]))
    show(f"fiche transferee pendant l'attente, enregistrement {libelle} entite_id : 404, rien d'ecrit",
         s == 404 and r.get("code") == "utilisateur_introuvable" and garde == (ailleurs.id, courriel), (s, r, garde))

# Remise : profil informatique seulement (global a l'ecran) ; seul le clic d'un jeton assistant limite porte une portee.
LIMITE_REMISE, LIMITE_TID = jeton({"nom": "ZZVC Limite remise", "droits": ["remises_ecriture"], "usage": "assistant",
                                   "roles_delegants": ["informatique"], "portee_globale": False, "entites": [ici.id]})
s, r = call("POST", "/delegations", {"token_id": LIMITE_TID}, cookie=ADM)
if s != 201:
    sys.exit(f"Delegation refusee : {s}")
t = terrain_ici()
with Session(engine) as ses:
    ses.add(ExternalLink(systeme=apitoken.regles.espace_liens("zzvc", MOI), objet="user", kikan_id=t.gens[0], externe_id=t.matricule(0), empreinte=""))
    ses.commit()
s, carte = call("POST", "/v1/remises?dry_run=true", {"id_externe": t.nom + "-remise", "salarie_id_externe": t.matricule(0),
                                                     "materiel_ids": [t.materiels[0]]},
                bearer=LIMITE_REMISE, delegation=r["delegation"])
if s != 200 or not carte.get("confirmation"):
    sys.exit(f"Confirmation non proposee : {s} {carte}")
conf = carte["confirmation"]
s, r, _ = transferee(t, lambda: call("POST", f"/confirmations/{conf['id']}/valider", {"empreinte": conf["empreinte"]}, cookie=ADM))
etat = (affectations(t), lire("SELECT statut FROM assets WHERE id = :i", i=t.materiels[0]))
show("salarie transfere pendant le clic d'une remise, jeton limite : refus, rien d'ecrit",
     s in (404, 409) and etat == (0, "stock"), (s, r, etat))

LIMITE_LOTS, _ = jeton({"nom": "ZZVC Limite lots", "droits": ["assets_ecriture", "users_ecriture"], "usage": "outil",
                        "mode_strict": False, "portee_globale": False, "entites": [ici.id]})
for quoi, table, base, ajout, champ in (
        ("assets", "assets", {"type": "ZZVC"}, {"notes": "zz apres transfert"}, "notes"),
        ("users", "users", {"nom": "FICTIF", "prenom": f"ZZVC-{PASSAGE} transfert"}, {"date_arrivee": "1999-01-01"},
         "date_arrivee")):
    element = {"id_externe": f"ZZVC-{PASSAGE}-portee-{quoi}", "entite_code": ici.code, **base}
    s, r = call("POST", f"/v1/{quoi}/_batch", {"items": [element]}, bearer=LIMITE_LOTS)
    ligne = r["resultats"][0]["id"]
    s, r = pendant([(TENIR.format(table), {"i": ligne}),
                    (f"UPDATE {table} SET entite_id = :e WHERE id = :i", {"e": ailleurs.id, "i": ligne})],
                   lambda: call("POST", f"/v1/{quoi}/_batch", {"items": [{**element, **ajout}]}, bearer=LIMITE_LOTS))
    valeur = lire(f"SELECT {champ} FROM {table} WHERE id = :i", i=ligne)
    show(f"lot /v1 ({quoi}), fiche transferee pendant l'attente : element refuse, rien d'ecrit",
         s == 200 and r.get("resume") == {"refuse": 1} and not valeur, (s, r, valeur))

# Depart, restitution, cloture, acces, besoin : ecritures ouvertes a rh, portee relue apres l'attente.
def documents():
    return sum(len(fichiers) for _, _, fichiers in os.walk(LOCAL_ROOT))


def ecrit(t):
    """Tout ce que ces ecritures pourraient changer pour le salarie 0 et le materiel 0, et les documents deposes."""
    i = t.gens[0]
    return (lire("SELECT concat_ws(' ', statut, date_sortie) FROM users WHERE id = :i", i=i),
            lire("SELECT statut FROM assets WHERE id = :i", i=t.materiels[0]),
            lire("SELECT count(*) FROM signatures s JOIN assignments a ON a.id = s.assignment_id WHERE a.user_id = :i", i=i),
            lire("SELECT count(*) FROM user_applications WHERE user_id = :i", i=i),
            lire("SELECT count(*) FROM besoins WHERE user_id = :i", i=i), documents())


def preparer(detient=False, en_depart=False):
    t = terrain_ici()
    if detient:
        s, r = adm("POST", "/assignments", {"user_id": t.gens[0], "asset_ids": [t.materiels[0]], "sans_charte": True})
        if s != 201:
            sys.exit(f"Remise refusee : {s} {r}")
    if en_depart:
        with Session(engine) as ses:
            ses.execute(text("UPDATE users SET statut = 'en_depart', date_sortie = '2030-01-31' WHERE id = :i"), {"i": t.gens[0]})
            ses.commit()
    return t


BESOIN = "ZZVC-categorie-" + str(PASSAGE)
adm("POST", "/parametres/categories-besoin", {"nom": BESOIN, "actif": True})
ECRITURES_RH = (
    ("declaration de depart", {}, lambda t: ("POST", f"/lifecycle/depart/{t.gens[0]}", {"date_sortie": "2030-01-31"})),
    ("restitution", {"detient": True}, lambda t: ("POST", "/lifecycle/restituer", {"user_id": t.gens[0], **SIGNE})),
    ("cloture de depart", {"en_depart": True}, lambda t: ("POST", f"/lifecycle/depart/{t.gens[0]}/cloturer", None)),
    ("attribution d'un acces", {}, lambda t: ("POST", f"/users/{t.gens[0]}/applications",
                                              {"application_id": t.app2.id, "acces": True})),
    ("saisie d'un besoin", {}, lambda t: ("POST", "/besoins", {"user_id": t.gens[0], "type": BESOIN, "quantite": 1})),
)
for libelle, etat, ecriture in ECRITURES_RH:
    t = preparer(**etat)
    avant_ecriture = ecrit(t)
    s, r, _ = transferee(t, lambda: call(*ecriture(t), bearer=RH))
    apres = ecrit(t)
    show(f"salarie transfere pendant l'attente, {libelle} par un rh : 404, rien d'ecrit",
         s == 404 and r.get("code") == "utilisateur_introuvable" and apres == avant_ecriture, (s, r, avant_ecriture, apres))

# Constat de non-restitution : profil informatique seulement (global a l'ecran) ; seule la simulation d'un jeton assistant limite
# porte une portee.
LIMITE_CONSTAT, CONSTAT_TID = jeton({"nom": "ZZVC Limite constat", "droits": ["remises_ecriture"], "usage": "assistant",
                                     "roles_delegants": ["informatique"], "portee_globale": False, "entites": [ici.id]})
s, r = call("POST", "/delegations", {"token_id": CONSTAT_TID}, cookie=ADM)
if s != 201:
    sys.exit(f"Delegation refusee : {s}")
DELEGATION_CONSTAT = r["delegation"]
t = preparer(detient=True, en_depart=True)
remise = lire("SELECT id FROM assignments WHERE user_id = :i", i=t.gens[0])
s, r, _ = transferee(t, lambda: call("POST", f"/v1/remises/{remise}/non-restitution?dry_run=true",
                                     {"materiel_ids": [t.materiels[0]], "motif": "perte"}, bearer=LIMITE_CONSTAT,
                                     delegation=DELEGATION_CONSTAT))
show("salarie transfere pendant la simulation d'un constat, jeton limite : 404, aucune confirmation",
     s == 404 and "confirmation" not in r, (s, r))

# Simulation d'une remise (meme jeton limite) : la fiche est relue apres son verrou.
t = preparer()
with Session(engine) as ses:
    ses.add(ExternalLink(systeme=apitoken.regles.espace_liens("zzvc", MOI), objet="user", kikan_id=t.gens[0],
                         externe_id=t.matricule(0), empreinte=""))
    ses.commit()
s, r, _ = transferee(t, lambda: call("POST", "/v1/remises?dry_run=true", {"id_externe": t.nom + "-remise-simulee",
                                     "salarie_id_externe": t.matricule(0), "materiel_ids": [t.materiels[0]]},
                                     bearer=LIMITE_CONSTAT, delegation=DELEGATION_CONSTAT))
show("salarie transfere pendant la simulation d'une remise, jeton limite : 404, aucune confirmation",
     s == 404 and r.get("detail") == "Salari\u00e9 introuvable" and "confirmation" not in r and affectations(t) == 0, (s, r))

# Besoin par /v1 : un jeton outil limite ecrit directement.
LIMITE_BESOINS, _ = jeton({"nom": "ZZVC Limite besoins", "droits": ["users_ecriture", "besoins_ecriture"], "usage": "outil",
                           "mode_strict": False, "portee_globale": False, "entites": [ici.id]})
ext = f"ZZVC-{PASSAGE}-portee-besoin"
s, r = call("POST", "/v1/users/_batch", {"items": [{"id_externe": ext, "entite_code": ici.code, "nom": "FICTIF",
                                                    "prenom": f"ZZVC-{PASSAGE} besoin"}]}, bearer=LIMITE_BESOINS)
salarie = r["resultats"][0]["id"]
s, r = pendant([(TENIR.format("users"), {"i": salarie}),
                ("UPDATE users SET entite_id = :e WHERE id = :i", {"e": ailleurs.id, "i": salarie})],
               lambda: call("POST", "/v1/besoins", {"id_externe": ext + "-b", "salarie_id_externe": ext, "categorie": BESOIN},
                            bearer=LIMITE_BESOINS))
restes = (lire("SELECT count(*) FROM besoins WHERE user_id = :i", i=salarie),
          lire("SELECT count(*) FROM external_links WHERE externe_id = :x", x=ext + "-b"))
show("salarie transfere pendant la saisie d'un besoin par /v1, jeton limite : 404, rien d'ecrit",
     s == 404 and r.get("detail") == "Salari\u00e9 introuvable" and restes == (0, 0), (s, r, restes))


# Depart, cloture, correction par /v1 : une fiche hors de la portee du jeton, tenue par une autre ecriture, repond comme un
# identifiant inconnu, sans attendre son verrou (l'attente revelerait son existence).
LIMITE_DEPART, _ = jeton({"nom": "ZZVC Limite depart", "droits": ["users_ecriture", "users_correction", "depart_ecriture"], "usage": "outil",
                          "mode_strict": False, "portee_globale": False, "entites": [ici.id]})
ext_b = f"ZZVC-{PASSAGE}-portee-tenue"
s, r = call("POST", "/v1/users/_batch", {"items": [{"id_externe": ext_b, "entite_code": ici.code, "nom": "FICTIF",
                                                    "prenom": f"ZZVC-{PASSAGE} tenue"}]}, bearer=LIMITE_DEPART)
tenu = r["resultats"][0]["id"]
with Session(engine) as ses:
    ses.execute(text("UPDATE users SET entite_id = :e WHERE id = :i"), {"e": ailleurs.id, "i": tenu})
    ses.commit()
for libelle, methode, suite, corps in (("declaration de depart", "POST", "/depart", {"date_sortie": "2030-01-31"}),
                                       ("cloture de depart", "POST", "/depart/cloture", None),
                                       ("correction", "PATCH", "", {"date_arrivee": "1999-01-01"})):
    inconnu = call(methode, f"/v1/users/{ext_b}-inconnu{suite}", corps, bearer=LIMITE_DEPART)
    reponse = []
    with Session(engine) as frein:
        frein.execute(text(TENIR.format("users")), {"i": tenu})
        fil = threading.Thread(target=lambda: reponse.append(call(methode, f"/v1/users/{ext_b}{suite}", corps,
                                                                  bearer=LIMITE_DEPART)))
        fil.start()
        fil.join(20)   # la fiche reste tenue : une reponse ne peut venir que d'un appel qui ne l'attend pas
        sans_attendre = not fil.is_alive()
        frein.commit()
    fil.join(60)
    show(f"fiche hors portee et tenue, {libelle} par /v1 : meme reponse qu'un inconnu, sans attendre",
         sans_attendre and inconnu[0] == 404 and reponse == [inconnu], (sans_attendre, inconnu, reponse))


def supprime_pendant(t, appel):
    """Le salarie 0 et ses remises sont supprimes pendant que l'appel attend son verrou."""
    i = {"i": t.gens[0]}
    return pendant([(TENIR.format("users"), i),
                    ("DELETE FROM assignment_assets WHERE assignment_id IN (SELECT id FROM assignments WHERE user_id = :i)", i),
                    ("DELETE FROM assignments WHERE user_id = :i", i),
                    ("DELETE FROM user_applications WHERE user_id = :i", i),
                    ("DELETE FROM users WHERE id = :i", i)], appel)


SORTIES = ECRITURES_RH[:3] + (
    ("constat de non-restitution", {"detient": True, "en_depart": True},
     lambda t: ("POST", "/lifecycle/non-restitue", {"user_id": t.gens[0], "asset_ids": [t.materiels[0]], "motif": "perte"})),
    ECRITURES_RH[4])
for libelle, etat, ecriture in SORTIES:
    t = preparer(**etat)
    deposes = documents()
    s, r = supprime_pendant(t, lambda: adm(*ecriture(t)))
    show(f"salarie supprime pendant l'attente, {libelle} : 404, aucun document",
         s == 404 and isinstance(r, dict) and r.get("code") == "utilisateur_introuvable" and documents() == deposes, (s, r))

total = interblocages() - avant
show("aucun interblocage compte par PostgreSQL", total == 0, total)

print()
print("RESULTAT : " + ("OK" if fails == 0 else f"{fails} ECHEC(S)"))
sys.exit(1 if fails else 0)
