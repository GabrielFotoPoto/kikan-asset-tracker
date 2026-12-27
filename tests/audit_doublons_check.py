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

"""Une action, une trace : confirmations simultanees, et clics dont la trace suit la transaction.

Usage :
  docker exec -i -e TEST_ADMIN_USER=admin -e TEST_ADMIN_PASSWORD=... kikan-api python - < tests/audit_doublons_check.py

Deterministe : le test tient lui-meme les lignes dans une transaction, lance les deux confirmations (la seconde avec les numeros
dans l'ordre inverse), attend qu'elles soient toutes deux bloquees, puis libere. Cree une application, des salaries et une revue
marques ZZAD (nettoyage : tests/cleanup_test_data.sql). Puis, pour les chartes, l'apparence et les postes, chaque clic est refuse
au moment de valider (declencheur differe) avant d'etre rejoue ; pour les correctifs, le journal est bloque et la file refusee.
Donnees fictives seulement. Code de sortie 1 si un test echoue.
Ce fichier reste en ASCII.
"""
import base64
import contextlib
import io
import json
import os
import secrets
import sys
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime

sys.path.insert(0, "/app")

from PIL import Image  # noqa: E402
from sqlalchemy import text  # noqa: E402
from sqlmodel import Session, col, func, select  # noqa: E402

from app import pdf_template  # noqa: E402
from app.audit_chaine import VERROU_CHAINE  # noqa: E402
from app.db import engine  # noqa: E402
from app.langue import CLE_LANGUE  # noqa: E402
from app.models import Application, AuditLog, Confirmation, RevueAcces, RevueLigne, Setting, User  # noqa: E402
from app.routers.branding import ICON_KEY  # noqa: E402

B = os.environ.get("TEST_BASE_URL", "http://localhost:8000")
ADMIN = os.environ.get("TEST_ADMIN_USER", "admin")
ADMIN_PW = os.environ.get("TEST_ADMIN_PASSWORD", "")
MDP = "Sec-Test-Passw0rd-2026"
ACTION = "revue_retrait_confirme"
fails = 0


def show(name, ok, detail=""):
    global fails
    if not ok:
        fails += 1
    print(("PASS " if ok else "FAIL ") + name + (" | " + str(detail)[:170] if detail else ""))


def call(method, path, payload=None, jeton=None):
    h = {"Content-Type": "application/json"}
    if jeton:
        h["Authorization"] = "Bearer " + jeton
    req = urllib.request.Request(B + path, data=json.dumps(payload).encode() if payload is not None else None, method=method,
                                 headers=h)
    try:
        r = urllib.request.urlopen(req, timeout=60)
        status, raw = r.status, r.read()
    except urllib.error.HTTPError as e:
        status, raw = e.code, e.read()
    try:
        return status, json.loads(raw) if raw else None
    except ValueError:
        return status, raw


def login(user, pw):
    return (call("POST", "/auth/login", {"username": user, "password": pw})[1] or {}).get("access_token")


def confirmer(ids, jeton):
    return call("POST", "/revues/retraits/confirmer", {"ids": ids}, jeton)


def preparer(nom, nb):
    """`nb` lignes au retrait a faire, dans une revue close."""
    with Session(engine) as s:
        app = Application(nom=f"ZZAD-{nom}")
        revue = RevueAcces(titre=f"ZZAD {nom}", statut="cloturee", cree_par="zzad", perimetre={"entites": [], "applications": []})
        salaries = [User(matricule=f"ZZ-TEST-AD-{nom}-{i}", nom="FICTIF", prenom="ZZAD") for i in range(nb)]
        s.add_all([app, revue, *salaries])
        s.flush()
        lignes = [RevueLigne(revue_id=revue.id, user_id=u.id, matricule=u.matricule, application=app.nom,
                             decision="a_retirer", retrait="a_faire", decide_par="zzad", decide_le=datetime.utcnow())
                  for u in salaries]
        s.add_all(lignes)
        s.flush()
        ids = [l.id for l in lignes]
        s.commit()
    return ids


def etat(ids):
    with Session(engine) as s:
        return [(l.retrait, l.retrait_par) for l in (s.get(RevueLigne, i) for i in ids)]


def borne():
    with Session(engine) as s:
        return s.exec(select(func.max(AuditLog.id))).one() or 0


def traces(depuis):
    with Session(engine) as s:
        return [a.detail for a in s.exec(select(AuditLog).where(AuditLog.id > depuis, AuditLog.action == ACTION)).all()]


def attendre_blocages(nb, pid_bloquant, delai=20):
    """Vrai des que `nb` requetes de la base attendent un verrou."""
    fin = time.monotonic() + delai
    with Session(engine) as s:
        while time.monotonic() < fin:
            if s.exec(text(
                "WITH RECURSIVE attentes AS ("
                " SELECT pid, pg_blocking_pids(pid) AS bloquants FROM pg_stat_activity"
                " WHERE datname = current_database() AND wait_event_type = 'Lock'"
                "), bloques(pid, bloquant) AS ("
                " SELECT pid, unnest(bloquants) FROM attentes"
                " UNION"
                " SELECT b.pid, unnest(a.bloquants) FROM bloques b"
                " JOIN attentes a ON a.pid = b.bloquant)"
                " SELECT count(DISTINCT pid) FROM bloques WHERE bloquant = :pid_bloquant"
            ), params={"pid_bloquant": pid_bloquant}).one()[0] >= nb:
                return True
            s.rollback()
            time.sleep(0.1)
    return False


ADM = login(ADMIN, ADMIN_PW)
if not ADM:
    sys.exit("Connexion admin impossible")

print("== Deux confirmations simultanees des memes retraits ==")
IDS = preparer("double", 3)
avant = borne()
reponses = []
fils = [threading.Thread(target=lambda ordre=ordre: reponses.append(confirmer(ordre, ADM))) for ordre in (IDS, IDS[::-1])]
with Session(engine) as verrou:
    verrou.exec(select(RevueLigne).where(RevueLigne.id.in_(IDS)).with_for_update()).all()
    pid_verrou = verrou.execute(text("SELECT pg_backend_pid()")).scalar()
    for fil in fils:
        fil.start()
    bloquees = attendre_blocages(2, pid_verrou)
    verrou.commit()
for fil in fils:
    fil.join(60)
statuts = [s for s, _ in reponses]
confirmes = [r.get("confirmes") for s, r in reponses if s == 200]
show("les deux confirmations attendaient les lignes", bloquees, bloquees)
show("les deux repondent 200", statuts == [200, 200], reponses)
show("la somme des confirmes vaut le nombre de lignes", sum(confirmes) == len(IDS), confirmes)
show("une seule trace revue_retrait_confirme", len(traces(avant)) == 1, traces(avant))
show("toutes les lignes sont faites", etat(IDS) == [("fait", ADMIN)] * len(IDS), etat(IDS))

print("== Reconfirmation ==")
avant = borne()
s, r = confirmer(IDS, ADM)
show("lignes deja confirmees : 200, confirmes a 0", s == 200 and r == {"confirmes": 0}, (s, r))
show("aucune trace", traces(avant) == [], traces(avant))

print("== Droits ==")
IDS = preparer("droits", 2)
call("POST", "/auth/accounts", {"username": "sec_ad_lecture", "password": MDP, "role": "lecture", "portee_globale": True}, ADM)
jeton = login("sec_ad_lecture", MDP)
show("compte lecture connecte", bool(jeton))
avant = borne()
s, r = confirmer(IDS, jeton)
show("role lecture : 403", s == 403, (s, r))
show("role lecture : lignes inchangees, aucune trace", etat(IDS) == [("a_faire", None)] * len(IDS) and traces(avant) == [],
     (etat(IDS), traces(avant)))

# --- Partie B : la trace est ecrite avec l'action, jamais avant sa validation ---

X = secrets.token_hex(3).upper()
TRACES_METIER = ("parametrage", "modification", "charte_deposee", "charte_archivee", "poste_demande_acceptee",
                 "poste_demande_refusee", "poste_code_change", "postes_import")


def v1(method, path, payload=None, bearer=None, delegation=None):
    h = {"Content-Type": "application/json", "Authorization": "Bearer " + bearer}
    if delegation:
        h["X-Kikan-Delegation"] = delegation
    req = urllib.request.Request(B + path, data=json.dumps(payload).encode() if payload is not None else None, method=method,
                                 headers=h)
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.status, json.loads(r.read() or "null")
    except urllib.error.HTTPError as e:
        return e.code, e.read()   # un 500 n'est pas du JSON


def navigateur(path, corps):
    """Delegations et clics : reserves a la session du navigateur."""
    req = urllib.request.Request(B + path, data=json.dumps(corps).encode(), method="POST",
                                 headers={"Content-Type": "application/json", "Cookie": "kikan_session=" + ADM,
                                          "X-Kikan-Request": "1"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.status, json.loads(r.read() or "null")
    except urllib.error.HTTPError as e:
        return e.code, e.read()   # un 500 n'est pas du JSON


def creer(path, corps):
    statut, rep = call("POST", path, corps, ADM)
    if statut not in (200, 201, 202):
        sys.exit(f"preparation {path} : {statut} {rep}")
    return rep


def jeton(nom, droits, assistant):
    corps = {"nom": f"ZZAD {nom} {X}", "source": "zzad", "droits": droits, "portee_globale": True, "jours": 1,
             "usage": "assistant" if assistant else "outil"}
    if assistant:
        corps["roles_delegants"] = ["informatique"]
    return creer("/integrations/tokens", corps)


def nombre(requete, **valeurs):
    with engine.connect() as c:
        return c.execute(text(requete), valeurs).scalar()


def file_vide():
    fin = time.monotonic() + 30
    while time.monotonic() < fin:
        if not nombre("SELECT count(*) FROM audit_attente"):
            return True
        time.sleep(0.3)
    return False


def calme():
    """Apres un refus du journal : passage direct referme et file versee."""
    time.sleep(6)
    file_vide()


def ecrites(depuis, actions, acteur):
    """Traces au journal apres versement de la file."""
    time.sleep(1)
    file_vide()
    with Session(engine) as s:
        return [a.action for a in s.exec(select(AuditLog).where(AuditLog.id > depuis, col(AuditLog.action).in_(actions),
                                                                col(AuditLog.actor) == acteur)).all()]


@contextlib.contextmanager
def refus_en_base(table, evenement, condition, code="P0001"):
    """La base refuse au moment de valider (declencheur differe) ; `code` 40P01 simule un interblocage."""
    with engine.begin() as c:
        c.execute(text("CREATE OR REPLACE FUNCTION zz_refus() RETURNS trigger LANGUAGE plpgsql AS "
                       f"$$ BEGIN RAISE EXCEPTION 'zz_refus' USING ERRCODE = '{code}'; END $$"))
        c.execute(text(f"CREATE CONSTRAINT TRIGGER zz_refus AFTER {evenement} ON {table} DEFERRABLE INITIALLY DEFERRED "
                       f"FOR EACH ROW WHEN ({condition}) EXECUTE FUNCTION zz_refus()"))
    try:
        yield
    finally:
        with engine.begin() as c:
            c.execute(text(f"DROP TRIGGER zz_refus ON {table}"))


def clic_refuse(code="P0001"):
    return refus_en_base("confirmations", "UPDATE", "NEW.statut = 'validee'", code)


@contextlib.contextmanager
def journal_bloque():
    with engine.connect() as verrou:
        verrou.execute(text("SELECT pg_advisory_lock(:c)"), {"c": VERROU_CHAINE})
        try:
            yield
        finally:
            verrou.execute(text("SELECT pg_advisory_unlock(:c)"), {"c": VERROU_CHAINE})


ASSISTANT = jeton("assistant", ["parametrage_lecture", "parametrage_ecriture", "parametrage_suppression", "chartes_lecture",
                                "chartes_ecriture", "postes_validation", "postes_code_ecriture"], assistant=True)
ACTEUR = "api:" + f"ZZAD assistant {X}"
statut, rep = navigateur("/delegations", {"token_id": ASSISTANT["id"]})
if statut != 201:
    sys.exit(f"delegation : {statut} {rep}")
DELEGATION = rep["delegation"]


def proposer(methode, chemin, corps=None):
    statut, rep = v1(methode, chemin + "?dry_run=true", corps, ASSISTANT["jeton"], DELEGATION)
    if statut != 200 or not rep.get("confirmation"):
        sys.exit(f"simulation {chemin} : {statut} {rep}")
    return rep["confirmation"]["id"], rep["confirmation"]["empreinte"]


def clic(carte):
    return navigateur(f"/confirmations/{carte[0]}/valider", {"empreinte": carte[1]})


def carte_en_attente(carte):
    with Session(engine) as s:
        return s.get(Confirmation, carte[0]).statut == "en_attente"


def refus_puis_succes(nom, carte, nb=1, inchange=None):
    """Clic refuse a la validation : aucune trace. Meme carte ensuite : `nb` traces."""
    file_vide()
    depuis = borne()
    with clic_refuse():
        statut, rep = clic(carte)
    traces_refus = ecrites(depuis, TRACES_METIER, ACTEUR)
    show(f"{nom} : clic refuse a la validation, aucune trace", statut >= 400 and carte_en_attente(carte) and traces_refus == []
         and (inchange is None or inchange()), (statut, traces_refus))
    statut, rep = clic(carte)
    traces_succes = ecrites(depuis, TRACES_METIER, ACTEUR)
    show(f"{nom} : clic suivant, {nb} trace(s) en tout", statut == 200 and len(traces_succes) == nb,
         (statut, traces_succes, rep if statut != 200 else ""))


def png(taille):
    tampon = io.BytesIO()
    Image.new("RGB", (taille, taille), (20, 80, 160)).save(tampon, format="PNG")
    return "data:image/png;base64," + base64.b64encode(tampon.getvalue()).decode("ascii")


def charte(suffixe):
    contenu = base64.b64encode(f"# Charte ZZAD {suffixe} {X}\n\nTexte fictif.\n".encode()).decode("ascii")
    return {"titre": f"ZZAD charte {suffixe} {X}", "nom_fichier": "zzad.md", "contenu_base64": contenu}


def chartes(suffixe):
    return nombre("SELECT count(*) FROM policies WHERE titre = :t", t=f"ZZAD charte {suffixe} {X}")


def poste(code):
    return nombre("SELECT id FROM postes WHERE code = :c", c=code)


REGLAGES = (ICON_KEY, CLE_LANGUE, *pdf_template.TEXT_KEYS.values(), pdf_template.LOGO_KEY)


def lire_reglages():
    with Session(engine) as s:
        return {k: (s.get(Setting, k).value if s.get(Setting, k) else None) for k in REGLAGES}


def remettre_reglages(valeurs):
    with Session(engine) as s:
        for cle, valeur in valeurs.items():
            ligne = s.get(Setting, cle)
            if ligne is not None:
                s.delete(ligne)
                s.flush()
            if valeur is not None:
                s.add(Setting(key=cle, value=valeur))
        s.commit()


print("== Traces des clics : chartes et apparence ==")
AVANT_ESSAI = lire_reglages()
try:
    remettre_reglages(dict.fromkeys(REGLAGES))
    refus_puis_succes("icone posee", proposer("PUT", "/v1/parametres/icone", {"image": png(48)}))
    refus_puis_succes("icone retiree", proposer("DELETE", "/v1/parametres/icone"))
    refus_puis_succes("modele PDF", proposer("PUT", "/v1/parametres/pdf", {"organisation": "ZZAD fictive"}))
    refus_puis_succes("logo pose", proposer("POST", "/v1/parametres/pdf/logo", {"image": png(64)}))
    refus_puis_succes("logo retire", proposer("DELETE", "/v1/parametres/pdf/logo"))
    refus_puis_succes("charte deposee", proposer("POST", "/v1/chartes", charte("a")), inchange=lambda: chartes("a") == 0)
    CHARTE = nombre("SELECT id FROM policies WHERE titre = :t", t=f"ZZAD charte a {X}")
    refus_puis_succes("charte archivee", proposer("POST", f"/v1/chartes/{CHARTE}/archiver"))

    print("== Traces des clics : postes ==")
    MDP_IT = {"username": f"sec_ad_it_{X.lower()}", "password": MDP, "role": "informatique", "portee_globale": True}
    creer("/auth/accounts", MDP_IT)
    IT = login(MDP_IT["username"], MDP)
    demandes = []
    for suffixe in ("acceptee", "refusee"):
        statut, rep = call("POST", "/postes/demandes", {"libelle": f"ZZAD {suffixe} {X}", "motif": "essai"}, IT)
        if statut not in (200, 201, 202):
            sys.exit(f"demande {suffixe} : {statut} {rep}")
        demandes.append(rep["id"])
    refus_puis_succes("demande acceptee", proposer("POST", f"/v1/parametres/postes/demandes/{demandes[0]}/accepter",
                                                   {"libelle": f"ZZAD acceptee {X}", "code": f"ZZAD{X}A"}))
    refus_puis_succes("demande refusee", proposer("POST", f"/v1/parametres/postes/demandes/{demandes[1]}/refuser",
                                                  {"commentaire": "essai"}))
    refus_puis_succes("poste cree", proposer("POST", "/v1/parametres/postes", {"libelle": f"ZZAD poste {X}", "code": f"ZZAD{X}B"}),
                      inchange=lambda: poste(f"ZZAD{X}B") is None)
    POSTE = poste(f"ZZAD{X}B")
    refus_puis_succes("poste desactive et renomme", proposer("PUT", f"/v1/parametres/postes/{POSTE}",
                                                             {"libelle": f"ZZAD renomme {X}", "actif": False}), nb=2)
    refus_puis_succes("code de poste change", proposer("PUT", f"/v1/parametres/postes/{POSTE}/code", {"code": f"ZZAD{X}C"}))
    refus_puis_succes("postes importes", proposer("POST", "/v1/parametres/postes/import",
                                                  {"contenu": f"code;libelle;alias\nZZAD{X}I;ZZAD importe {X};\n"}))

    print("== Interblocage au clic, puis second essai ==")
    carte = proposer("POST", "/v1/parametres/postes", {"libelle": f"ZZAD bloque {X}", "code": f"ZZAD{X}D"})
    file_vide()
    depuis = borne()
    with clic_refuse("40P01"):
        statut, rep = clic(carte)
    show("interblocage simule : 409, rien cree", statut == 409 and poste(f"ZZAD{X}D") is None and carte_en_attente(carte),
         (statut, rep))
    statut, _ = clic(carte)
    traces_poste = ecrites(depuis, TRACES_METIER, ACTEUR)
    show("second essai : 200, une seule trace", statut == 200 and len(traces_poste) == 1, (statut, traces_poste))

    print("== Journal bloque au clic ==")
    for nom, carte, cree in (
            ("poste", proposer("POST", "/v1/parametres/postes", {"libelle": f"ZZAD attente {X}", "code": f"ZZAD{X}E"}),
             lambda: poste(f"ZZAD{X}E") is not None),
            ("charte", proposer("POST", "/v1/chartes", charte("b")), lambda: chartes("b") == 1)):
        calme()
        depuis = borne()
        with journal_bloque():
            statut, rep = clic(carte)
        show(f"{nom} : 503, rien ecrit, carte toujours a valider", statut == 503 and not cree() and carte_en_attente(carte),
             (statut, rep))
        calme()
        restes = ecrites(depuis, TRACES_METIER, ACTEUR)
        show(f"{nom} : aucune trace du clic refuse", restes == [], restes)
        statut, _ = clic(carte)
        finales = ecrites(depuis, TRACES_METIER, ACTEUR)
        show(f"{nom} : clic suivant 200, une seule trace", statut == 200 and cree() and len(finales) == 1, (statut, finales))
finally:
    remettre_reglages(AVANT_ESSAI)

print("== Fiche correctif et appareils : la trace suit la transaction ==")
calme()
SALARIE = creer("/users", {"matricule": f"ZZ-TEST-AD-{X}", "nom": "FICTIF", "prenom": "ZZAD"})["id"]
OUTIL = jeton("outil", ["correctifs_ecriture", "correctifs_lecture", "tickets_lecture"], assistant=False)
ACTEUR_OUTIL = "api:" + f"ZZAD outil {X}"
TICKET = creer("/tickets", {"nature_code": "correctif_securite", "titre": f"ZZAD correctif {X}", "description": "ZZAD",
                            "user_id": SALARIE})
TID, REF = TICKET["id"], TICKET["reference"]
FICHE = "ticket_correctif_fiche"
AJOUT = "ticket_correctif_appareils_ajout"


def titre_fiche():
    return nombre("SELECT titre FROM ticket_correctifs WHERE ticket_id = :t", t=TID)


def nb_appareils():
    return nombre("SELECT count(*) FROM ticket_correctif_appareils WHERE ticket_id = :t", t=TID)


ECRITURES = (
    ("fiche a l'ecran", FICHE, ADMIN, titre_fiche,
     lambda v, q="": call("PUT", f"/tickets/{TID}/correctif", {"titre": v}, ADM)),
    ("fiche /v1", FICHE, ACTEUR_OUTIL, titre_fiche,
     lambda v, q="": v1("PUT", f"/v1/tickets/{REF}/correctif{q}", {"titre": v}, OUTIL["jeton"])),
    ("appareil a l'ecran", AJOUT, ADMIN, nb_appareils,
     lambda v, q="": call("POST", f"/tickets/{TID}/correctif/appareils", {"libelle": v}, ADM)),
    ("appareil /v1", AJOUT, ACTEUR_OUTIL, nb_appareils,
     lambda v, q="": v1("POST", f"/v1/tickets/{REF}/correctif/appareils{q}", {"libelle": v}, OUTIL["jeton"])),
)
for i, (nom, action, acteur, etat_de, ecrire) in enumerate(ECRITURES):
    calme()
    depuis, avant_ecriture = borne(), etat_de()
    with journal_bloque():
        statut, rep = ecrire(f"ZZAD bloque {i} {X}")
    calme()
    traces_fiche = ecrites(depuis, (action,), acteur)
    show(f"{nom}, journal bloque : ecriture faite, une seule trace", statut in (200, 201) and etat_de() != avant_ecriture
         and len(traces_fiche) == 1, (statut, traces_fiche, rep if statut >= 300 else ""))
    depuis, avant_ecriture = borne(), etat_de()
    with refus_en_base("audit_attente", "INSERT", f"NEW.action = '{action}'"):
        statut, rep = ecrire(f"ZZAD refuse {i} {X}")
    traces_fiche = ecrites(depuis, (action,), acteur)
    show(f"{nom}, file refusee : ni ecriture ni trace", statut >= 400 and etat_de() == avant_ecriture and traces_fiche == [],
         (statut, etat_de(), traces_fiche))
    if "/v1" in nom:
        depuis, avant_ecriture = borne(), etat_de()
        statut, _ = ecrire(f"ZZAD simule {i} {X}", "?dry_run=true")
        traces_fiche = ecrites(depuis, (action,), acteur)
        show(f"{nom}, simulation : ni ecriture ni trace", statut == 200 and etat_de() == avant_ecriture and traces_fiche == [],
             (statut, traces_fiche))

print()
print("RESULTAT : " + ("OK" if fails == 0 else f"{fails} ECHEC(S)"))
sys.exit(1 if fails else 0)
