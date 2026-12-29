# Kikan - suivi des actifs et remise de materiel signee
# Copyright (C) 2026 Gabriel Chollet
# Developpe avec l'assistance d'une IA (Codex, OpenAI).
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

import json
import os
import secrets
import socket
import sys
import threading
import time
import urllib.error
import urllib.request
from unittest.mock import patch

import uvicorn
from sqlmodel import Session, select

# Chaque passage a sa propre IP fictive, y compris pour les limiteurs persistants.
os.environ["KIKAN_TRUSTED_PROXIES"] = "127.0.0.1"
from app import audit_attente, audit_chaine, ldap_auth  # noqa: E402
from app.auth import audit_actor, hash_password  # noqa: E402
from app.db import engine  # noqa: E402
from app.main import app  # noqa: E402
from app.models import Account, AuditAttente, AuditLog, Role, User, utcnow  # noqa: E402

IP = "127.0.0.1"
suffixe = secrets.token_hex(4)
IP_CLIENT = f"198.{18 + (int(suffixe[:2], 16) % 2)}.{int(suffixe[2:4], 16)}.{int(suffixe[4:6], 16)}"
local, ldap, refus = (f"zz-test-journal-{nom}-{suffixe}" for nom in ("local", "ldap", "refus"))
mdp = secrets.token_urlsafe(24)
identite = ldap_auth.LdapIdentity(suffixe, None, None, ldap, None)


def entrees(modele, action, acteurs):
    with Session(engine) as session:
        return session.exec(select(modele).where(modele.action == action, modele.actor.in_(acteurs))).all()


def appel(port, chemin, donnees):
    requete = urllib.request.Request(
        f"http://{IP}:{port}{chemin}", json.dumps(donnees).encode(),
        {"Content-Type": "application/json", "X-Real-IP": IP_CLIENT},
    )
    debut = time.monotonic()
    try:
        reponse = urllib.request.urlopen(requete, timeout=10)
    except urllib.error.HTTPError as erreur:
        reponse = erreur
    with reponse:
        return reponse.status, reponse.read(), time.monotonic() - debut


def connexion(port, nom, saisie=mdp):
    return appel(port, "/auth/login", {"username": nom, "password": saisie})


def tracer_resultat(libelle, ok):
    print(f"{'PASS' if ok else 'FAIL'} {libelle}", flush=True)
    return int(not ok)


def champs(ligne):
    return ligne.actor, ligne.ip, ligne.status, ligne.ts, ligne.detail


def essais(port, acteur_ldap):
    acteurs = (local, acteur_ldap)
    libre = [connexion(port, nom) for nom in (local, ldap)]
    audit_attente.verser(engine)
    avant = len(entrees(AuditLog, "login_ok", acteurs))
    with Session(engine) as verrou:
        audit_chaine.verrouiller_chaine(verrou)
        debut = utcnow()
        premiere = connexion(port, local)
        time.sleep(audit_attente.PASSAGE_DIRECT_SEC + 0.1)
        seconde = connexion(port, local)
        time.sleep(audit_attente.PASSAGE_DIRECT_SEC + 0.1)
        annuaire = connexion(port, ldap)
        fin = utcnow()
        file = entrees(AuditAttente, "login_ok", acteurs)
    audit_attente.verser(engine)
    audit_attente.verser(engine)
    journal = entrees(AuditLog, "login_ok", acteurs)
    differees = [ligne for ligne in journal if debut <= ligne.ts <= fin]
    with Session(engine) as session:
        chaine = audit_chaine.verifier_chaine(session)["statut"] == "ok"

    print("MESURES secondes local libre/bloque1/bloque2", [round(x[2], 3) for x in (libre[0], premiere, seconde)])
    print("MESURES secondes LDAP libre/bloque", [round(x[2], 3) for x in (libre[1], annuaire)])
    echecs = tracer_resultat("1. succes local sans attente, meme apres cinq secondes",
                              libre[0][0] == 200 and all(r[0] == 200 and r[2] < 0.8 for r in (premiere, seconde)))
    echecs += tracer_resultat("2. succes LDAP sans attente", libre[1][0] == annuaire[0] == 200 and annuaire[2] < 0.8)
    echecs += tracer_resultat(
        "3. trois traces uniques et completes, chaine valide",
        avant == 2 and len(journal) == 5 and len(file) == len(differees) == 3 and chaine
        and sorted(champs(ligne) for ligne in differees) == sorted(champs(ligne) for ligne in file)
        and sorted((l.actor, l.ip, l.status, l.detail or "") for l in differees)
        == sorted([(local, IP_CLIENT, 200, ""), (local, IP_CLIENT, 200, ""), (acteur_ldap, IP_CLIENT, 200, "ldap")])
        and not entrees(AuditAttente, "login_ok", acteurs),
    )

    # L'expiration du rappel de contention laisse l'autre action prendre son chemin habituel.
    time.sleep(audit_attente.PASSAGE_DIRECT_SEC + 0.1)
    reinitialiser = {"token": f"ZZ-TEST-{suffixe}-{suffixe}", "new_password": mdp}
    chemin = "/auth/reset"
    libre_reset = appel(port, chemin, reinitialiser)
    depart_reset = utcnow()
    with Session(engine) as verrou:
        audit_chaine.verrouiller_chaine(verrou)
        bloque_reset = appel(port, chemin, reinitialiser)
        file_reset = [l for l in entrees(AuditAttente, "reset_lien_refuse", ("anonyme",)) if l.ts >= depart_reset]
        erreurs = [connexion(port, refus, "ZZ-TEST-invalide") for _ in range(6)]
    audit_attente.verser(engine)
    traces_reset = [l for l in entrees(AuditLog, "reset_lien_refuse", ("anonyme",)) if l.ts >= depart_reset]
    print("MESURES secondes reset libre/bloque", [round(r[2], 3) for r in (libre_reset, bloque_reset)],
          "statuts", libre_reset[0], bloque_reset[0], "traces", len(file_reset), len(traces_reset))
    echecs += tracer_resultat(
        "4. mauvais mot de passe uniforme, puis limite de tentatives",
        all(r[0] == 401 and json.loads(r[1]) == {"detail": "Identifiants invalides", "code": "identifiants_invalides"} for r in erreurs[:5])
        and erreurs[5][0] == 429,
    )
    echecs += tracer_resultat(
        "5. autre action : meme refus, attente habituelle, trace deversee une fois",
        libre_reset[:2] == bloque_reset[:2] and libre_reset[0] == 400
        and libre_reset[2] < 0.8 and 0.9 <= bloque_reset[2] < 3
        and len(file_reset) == len(traces_reset) == 1 and champs(file_reset[0]) == champs(traces_reset[0]),
    )
    return echecs


with Session(engine) as session:
    salarie = User(nom="ZZ-TEST", prenom="LDAP", matricule=f"ZZ-TEST-{suffixe}")
    session.add(salarie)
    session.flush()
    compte = Account(username=ldap, role=Role.demandeur, source_auth="ldap", external_uid=suffixe, user_id=salarie.id)
    session.add(compte)
    for nom in (local, refus):
        session.add(Account(username=nom, role=Role.lecture, hashed_password=hash_password(mdp)))
    session.flush()
    acteur_ldap = audit_actor(compte)
    session.commit()

with socket.socket() as ecoute:
    ecoute.bind((IP, 0))
    ecoute.listen()
    port = ecoute.getsockname()[1]
    serveur = uvicorn.Server(uvicorn.Config(app, lifespan="off", log_level="error", ws="none"))
    fil = threading.Thread(target=serveur.run, kwargs={"sockets": [ecoute]})
    with patch.object(ldap_auth, "is_active", return_value=True), \
         patch.object(ldap_auth, "read_settings", return_value={"attribut": "sAMAccountName", "groupe_dn": None}), \
         patch.object(ldap_auth, "authenticate", return_value=identite):
        fil.start()
        try:
            for _ in range(100):
                if serveur.started:
                    break
                time.sleep(0.05)
            else:
                sys.exit("API de test non demarree")
            bilan = essais(port, acteur_ldap)
        finally:
            serveur.should_exit = True
            fil.join()
sys.exit(bool(bilan))
