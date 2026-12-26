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

"""`jeton=<id>` dans les traces d'ecriture /v1, sur une vraie API et un vrai journal.

Usage :
  docker exec -i -e TEST_ADMIN_USER=admin -e TEST_ADMIN_PASSWORD=... <prefixe>-api python - < tests/audit_jeton_ecritures_check.py

Donnees fictives ZZJE* (nettoyage : tests/cleanup_test_data.sql). Code de sortie 1 si un test echoue.
"""
import json
import os
import re
import secrets
import sys
import time
import urllib.error
import urllib.request

sys.path.insert(0, "/app")
from sqlalchemy import func  # noqa: E402
from sqlmodel import Session, col, delete, select  # noqa: E402

from app import appsettings  # noqa: E402
from app.db import engine  # noqa: E402
from app.models import ApiToken, AuditAttente, AuditLog, LoginAttempt, Setting  # noqa: E402

B = os.environ.get("TEST_BASE_URL", "http://localhost:8000")
ADMIN = os.environ.get("TEST_ADMIN_USER", "admin")
ADMIN_PW = os.environ.get("TEST_ADMIN_PASSWORD", "")
X = secrets.token_hex(3).upper()
NOM = f"zzje-sync-{X}"
FAUX = 999999
# E-mails "prets" le temps du cycle, vers un port ferme : aucun message ne part.
REGLAGES_MAIL = {"mail_actif": "1", "mail_hote": "127.0.0.1", "mail_port": "1", "mail_securite": "aucune", "mail_utilisateur": "",
                 "mail_expediteur": "kikan@exemple.test", "mail_liste": "liste@exemple.test"}
fails = 0


def show(name, ok, detail=""):
    global fails
    if not ok:
        fails += 1
    print(("PASS " if ok else "FAIL ") + name + (" | " + str(detail)[:400] if detail != "" else ""), flush=True)


def call(method, path, body=None, bearer=None, cookie=None, delegation=None, entetes_en_plus=None):
    entetes = {"Content-Type": "application/json", **(entetes_en_plus or {})}
    if bearer:
        entetes["Authorization"] = "Bearer " + bearer
    if cookie:
        entetes |= {"Cookie": "kikan_session=" + cookie, "X-Kikan-Request": "1"}
    if delegation:
        entetes["X-Kikan-Delegation"] = delegation
    req = urllib.request.Request(B + path, data=json.dumps(body).encode() if body is not None else None, method=method,
                                 headers=entetes)
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            statut, brut = r.status, r.read()
    except urllib.error.HTTPError as e:
        statut, brut = e.code, e.read()
    return statut, json.loads(brut) if brut else None


def attendre(condition, secondes=60):
    fin = time.monotonic() + secondes
    while time.monotonic() < fin:
        if condition():
            return True
        time.sleep(0.3)
    return False


def file_vide():
    with Session(engine) as s:
        return s.exec(select(func.count(AuditAttente.id))).one() == 0


def borne():
    attendre(file_vide)
    with Session(engine) as s:
        return s.exec(select(func.max(AuditLog.id))).one() or 0


def traces(depuis):
    attendre(file_vide)
    with Session(engine) as s:
        return s.exec(select(AuditLog).where(AuditLog.id > depuis).order_by(col(AuditLog.id))).all()


def du_jeton(lignes):
    return [l for l in lignes if l.actor == "api" or l.actor.startswith("api:")]


def resume(lignes):
    return [(l.actor, l.action, l.detail) for l in lignes]


def finit_par(ligne, token_id):
    return bool(ligne.detail) and re.search(rf"(^| )jeton={token_id}$", ligne.detail) is not None


def creer_jeton(droits, **champs):
    statut, corps = call("POST", "/integrations/tokens", {"nom": NOM, "source": "zzje", "droits": droits,
                                                          "portee_globale": True, "jours": 1, **champs}, bearer=ADM)
    if statut != 201:
        sys.exit(f"jeton : {statut} {corps}")
    return corps["jeton"], corps["id"]


def regler(valeurs):
    """Ecrit les reglages ; rend les anciennes valeurs et les cles qui n'existaient pas."""
    with Session(engine) as s:
        lignes = {cle: s.get(Setting, cle) for cle in valeurs}
        anciens = {cle: ligne.value for cle, ligne in lignes.items() if ligne is not None}
        for cle, valeur in valeurs.items():
            appsettings.put(s, cle, valeur)
        s.commit()
    return anciens, [cle for cle, ligne in lignes.items() if ligne is None]


def remettre(anciens, absentes):
    with Session(engine) as s:
        for cle, valeur in anciens.items():
            appsettings.put(s, cle, valeur)
        s.exec(delete(Setting).where(col(Setting.key).in_(absentes)))
        s.commit()


def salarie(suffixe):
    return f"/v1/users/zzje-{suffixe}-{X}", {"nom": "FICTIF", "prenom": f"ZZJE {suffixe} {X}", "matricule": f"ZZJE-{suffixe}-{X}"}


def ecrire(jeton, suffixe, **options):
    chemin, corps = salarie(suffixe)
    return call("PUT", chemin, corps, bearer=jeton, **options)


with Session(engine) as s:
    s.exec(delete(LoginAttempt))
    s.commit()
statut, corps = call("POST", "/auth/login", {"username": ADMIN, "password": ADMIN_PW})
ADM = corps["access_token"] if statut == 200 else sys.exit(f"connexion : {statut}")
DROITS = ["users_lecture", "users_ecriture", "recherche_lecture"]
UN, UN_ID = creer_jeton(DROITS)
DEUX, DEUX_ID = creer_jeton(DROITS)

print("== Deux jetons de meme nom : chaque trace d'ecriture porte son identifiant ==")
for jeton, token_id, suffixe in ((UN, UN_ID, "a"), (DEUX, DEUX_ID, "b"), (UN, UN_ID, "c")):
    debut = borne()
    statut, rep = ecrire(jeton, suffixe)
    lignes = du_jeton(traces(debut))
    show(f"ecriture {suffixe} : traces metier et generale, toutes avec jeton={token_id}",
         statut == 200 and {l.actor for l in lignes} == {"api", f"api:{NOM}"} and all(finit_par(l, token_id) for l in lignes),
         (statut, resume(lignes)))

print("== Jamais depuis le client, jamais d'une requete a la suivante ==")
debut = borne()
chemin, corps = salarie("d")
statut, _ = call("PUT", chemin, {**corps, "nom": f"FICTIF jeton={FAUX}"}, bearer=UN,
                 entetes_en_plus={"X-Kikan-Jeton": str(FAUX), "X-Jeton": str(FAUX)})
lignes = du_jeton(traces(debut))
show("en-tetes et donnees du client : l'identifiant reste celui du jeton presente",
     statut == 200 and bool(lignes) and all(finit_par(l, UN_ID) and f"jeton={FAUX}" not in (l.detail or "") for l in lignes),
     (statut, resume(lignes)))
debut = borne()
statut, _ = ecrire("kik_" + secrets.token_urlsafe(32), "e", entetes_en_plus={"X-Kikan-Jeton": str(UN_ID)})
lignes = traces(debut)
show("jeton inconnu juste apres : 401, aucune trace ne porte de jeton=",
     statut == 401 and bool(lignes) and not [l for l in lignes if "jeton=" in (l.detail or "")], (statut, resume(lignes)))
debut = borne()
statut, _ = call("PUT", "/auth/accounts/1", {"nom_affiche": f"ZZJE {X}"}, bearer=ADM)
lignes = traces(debut)
show("ecriture d'une personne juste apres : aucune trace ne porte de jeton=",
     bool(lignes) and not [l for l in lignes if "jeton=" in (l.detail or "")], (statut, resume(lignes)))

print("== Lectures : detail inchange, un seul jeton= ==")
for nom, methode, chemin, corps in (("GET", "GET", salarie("a")[0], None),
                                    ("recherche par POST", "POST", "/v1/recherche", {"q": "zzje"})):
    debut = borne()
    statut, rep = call(methode, chemin, corps, bearer=UN)
    lignes = du_jeton(traces(debut))
    lues = [l for l in lignes if (l.detail or "").startswith(f"jeton={UN_ID} ")]
    show(f"lecture {nom} : un seul jeton=, au debut comme avant",
         statut == 200 and len(lues) == 1 and lues[0].detail.count("jeton=") == 1, (statut, rep, resume(lignes)))

print("== Droits : refus 403 trace avec l'identifiant, sans le jeton ni son empreinte ==")
SANS, SANS_ID = creer_jeton(["users_lecture"])
with Session(engine) as s:
    empreinte = s.get(ApiToken, SANS_ID).token_hash
debut = borne()
statut, _ = ecrire(SANS, "f")
lignes = traces(debut)
texte = " ".join(f"{l.actor} {l.action} {l.target} {l.detail}" for l in lignes)
show("sans le droit : 403, trace du refus avec jeton=",
     statut == 403 and bool(du_jeton(lignes)) and all(finit_par(l, SANS_ID) for l in du_jeton(lignes)), (statut, resume(lignes)))
show("sans le droit : ni le jeton en clair ni son empreinte au journal", SANS not in texte and empreinte not in texte)

print("== Ecriture assistant validee au clic ==")
from app import exploitation_actions_regles  # noqa: E402

droits = sorted(exploitation_actions_regles.DROITS | {"entites_lecture", "entites_action"})
ASS, ASS_ID = creer_jeton(droits, usage="assistant", roles_delegants=["informatique"])
statut, corps = call("POST", "/delegations", {"token_id": ASS_ID}, cookie=ADM)
DEL = corps["delegation"] if statut == 201 else sys.exit(f"delegation : {statut} {corps}")


def proposer(chemin, corps=None):
    statut, rep = call("POST", chemin + "?dry_run=true", corps, bearer=ASS, delegation=DEL)
    if statut != 200 or not rep.get("confirmation"):
        sys.exit(f"simulation {chemin} : {statut} {rep}")
    return rep["confirmation"]["id"], rep["confirmation"]["empreinte"]


def valider(carte):
    return call("POST", f"/confirmations/{carte[0]}/valider", {"empreinte": carte[1]}, cookie=ADM)


debut = borne()
carte = proposer("/v1/entites", {"code": f"ZZJE-{X}", "nom": "ZZJE entite fictive"})
lignes = du_jeton(traces(debut))
show("proposition : ses traces portent le jeton", bool(lignes) and all(finit_par(l, ASS_ID) for l in lignes), resume(lignes))
debut = borne()
statut, rep = valider(carte)
lignes = du_jeton(traces(debut))
show("clic : confirmation_validee et traces metier avec jeton=",
     statut == 200 and "confirmation_validee" in [l.action for l in lignes] and len(lignes) >= 2
     and all(finit_par(l, ASS_ID) for l in lignes), (statut, resume(lignes)))

anciens, absentes = regler(REGLAGES_MAIL)
try:
    carte = proposer("/v1/emails/executer", {"rappels": True, "rapport": False})
    debut = borne()
    statut, rep = valider(carte)
    termine = "api_emails_cycle_termine"
    attendre(lambda: termine in [l.action for l in traces(debut)], 90)
    lignes = du_jeton(traces(debut))
    show("tache de fond apres le clic : sa trace porte le jeton",
         statut == 200 and termine in [l.action for l in lignes] and all(finit_par(l, ASS_ID) for l in lignes),
         (statut, resume(lignes)))
finally:
    remettre(anciens, absentes)
with Session(engine) as s:
    restantes = [cle for cle in absentes if s.get(Setting, cle) is not None]
show("reglages d'e-mails remis comme avant : aucune cle ajoutee ne reste", not restantes, restantes)

sys.exit(1 if fails else 0)
