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

"""Controle HTTP de l'alerte sur un rapport de revue scelle altere, sur la pile de test isolee (API sans planificateur).

Trace d'audit a chaque detection (ecran et /v1, identifiants techniques seulement), e-mail aux comptes informatique une
seule fois par revue et par periode (anti-rafale, y compris pour une relecture en boucle), 409 neutre, aucune donnee de
salarie dans l'e-mail ni dans les traces. Faux serveur SMTP dans ce script (127.0.0.1:2526, meme conteneur que l'API).
Donnees fictives, nettoyees a la fin ; reglages e-mail restaures. ASCII uniquement.
"""
import email
import email.policy
import json
import os
import secrets
import socketserver
import sys
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta

from sqlalchemy import delete, update
from sqlmodel import Session, select

from app import appsettings, filestore, rapport_alerte
from app.db import engine
from app.models import Account, ApiToken, ApiTokenScope, AuditLog, Entite, RevueAcces, RevueLigne, User

BASE = os.environ.get("TEST_BASE_URL", "http://localhost:8000")
MARQUEUR = "ZZRA" + secrets.token_hex(4).upper()
SECRET_TEST = secrets.token_urlsafe(24)
PORT = 2526
PDF = b"%PDF-1.4 rapport fictif " + MARQUEUR.encode()
REGLAGES = {"mail_actif": "1", "mail_hote": "127.0.0.1", "mail_port": str(PORT), "mail_securite": "aucune",
            "mail_utilisateur": "", "mail_expediteur": "kikan@exemple.test"}
NEUTRE = {"detail": "Le rapport stock\u00e9 ne correspond plus \u00e0 son empreinte : document alt\u00e9r\u00e9"}
SUJET_REVUE = "revue n\u00b0 {}"
INBOX = []
echecs = 0


def verifier(libelle, condition):
    global echecs
    echecs += not condition
    print(("PASS " if condition else "FAIL ") + libelle)


class Smtp(socketserver.StreamRequestHandler):
    def handle(self):
        def ecrire(texte):
            self.wfile.write((texte + "\r\n").encode())

        ecrire("220 faux ESMTP")
        destinataires = []
        while True:
            ligne = self.rfile.readline()
            if not ligne:
                break
            commande = ligne.decode(errors="replace").strip()
            haut = commande.upper()
            if haut.startswith(("EHLO", "HELO")):
                ecrire("250 faux")
            elif haut.startswith("MAIL FROM"):
                destinataires = []
                ecrire("250 ok")
            elif haut.startswith("RCPT TO"):
                destinataires.append(commande[commande.index("<") + 1:commande.index(">")].lower())
                ecrire("250 ok")
            elif haut == "DATA":
                ecrire("354 go")
                brut = []
                while True:
                    rang = self.rfile.readline()
                    if rang in (b".\r\n", b""):
                        break
                    brut.append(rang[1:] if rang.startswith(b"..") else rang)
                INBOX.append((",".join(destinataires), email.message_from_bytes(b"".join(brut), policy=email.policy.default)))
                ecrire("250 queued")
            elif haut in ("RSET", "NOOP"):
                ecrire("250 ok")
            elif haut == "QUIT":
                ecrire("221 bye")
                break
            else:
                ecrire("502 unsupported")


class Serveur(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True


def appel(methode, chemin, corps=None, *, cookie=None, jeton=None):
    headers = {"Content-Type": "application/json"}
    if cookie:
        headers.update({"Cookie": "kikan_session=" + cookie, "X-Kikan-Request": "1"})
    if jeton:
        headers["Authorization"] = "Bearer " + jeton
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


def alertes_de(revue_id):
    """Messages recus pour cette revue : d'autres e-mails peuvent viser d'autres comptes, seuls ceux-ci comptent."""
    return [(dest, msg) for dest, msg in INBOX if SUJET_REVUE.format(revue_id) in sujet(msg)]


def attendre_alertes(revue_id, nombre, delai=8.0):
    fin = time.monotonic() + delai
    while time.monotonic() < fin and len(alertes_de(revue_id)) < nombre:
        time.sleep(0.2)
    time.sleep(1.5)   # laisse arriver un eventuel e-mail en trop
    return alertes_de(revue_id)


def traces(revue_id, action):
    with Session(engine) as session:
        return session.exec(select(AuditLog).where(AuditLog.action == action,
                                                   AuditLog.target == rapport_alerte.cible(revue_id))
                            .order_by(AuditLog.id)).all()


def sujet(msg):
    """Sujet decode, espaces normalises : un long sujet encode (RFC 2047) est replie sur plusieurs lignes."""
    return " ".join(str(msg["Subject"]).split())


def texte(msg):
    return sujet(msg) + " " + msg.get_body(preferencelist=("plain",)).get_content()


def donnees(session, stockage):
    entite = Entite(code=MARQUEUR, nom=MARQUEUR)
    session.add(entite)
    session.flush()
    salarie = User(nom=MARQUEUR, prenom="Fictif", matricule=MARQUEUR + "M", entite_id=entite.id)
    session.add(salarie)
    session.flush()
    reference = filestore.store_document(f"tests/{MARQUEUR}_REVUE.pdf", PDF)
    stockage.append(reference)
    revue = RevueAcces(titre=MARQUEUR + " alteree", statut="cloturee", cree_par="compte_fictif", cloture_par="compte_fictif",
                       cloture_le=datetime.utcnow(), perimetre={"entites": [], "applications": []}, rapport_ref=reference,
                       rapport_empreinte="0" * 64)
    session.add(revue)
    session.flush()
    session.add(RevueLigne(revue_id=revue.id, user_id=salarie.id, entite_id=entite.id, matricule=salarie.matricule,
                           application=MARQUEUR + " ERP", decision="maintenu", note=MARQUEUR + " precision"))
    session.commit()
    return revue.id


def comptes_informatique(admin):
    adresses = []
    for i in (1, 2):
        adresse = f"it{i}-{MARQUEUR.lower()}@exemple.test"
        statut, _ = appel("POST", "/auth/accounts", {"username": f"test_{MARQUEUR.lower()}_it{i}", "password": SECRET_TEST,
                                                     "role": "informatique", "email": adresse}, cookie=admin)
        assert statut == 201, f"Compte informatique de test refuse ({statut})"
        adresses.append(adresse)
    return adresses


def jeton_outil(admin):
    statut, corps = appel("POST", "/integrations/tokens", {"nom": MARQUEUR + " outil", "droits": ["revues_rapport_lecture"],
                                                           "usage": "outil", "roles_delegants": [], "jours": 1,
                                                           "portee_globale": True}, cookie=admin)
    assert statut == 201, f"Creation du jeton de test refusee ({statut})"
    return corps["jeton"]


def nettoyage(anciens, stockage):
    with Session(engine) as session:
        for cle, valeur in anciens.items():
            appsettings.put(session, cle, valeur)
        tokens = select(ApiToken.id).where(ApiToken.nom.startswith(MARQUEUR))
        revues = select(RevueAcces.id).where(RevueAcces.titre.startswith(MARQUEUR))
        for requete in (
            delete(ApiTokenScope).where(ApiTokenScope.token_id.in_(tokens)),
            delete(ApiToken).where(ApiToken.id.in_(tokens)),
            delete(Account).where(Account.username.startswith("test_" + MARQUEUR.lower())),
            delete(RevueLigne).where(RevueLigne.revue_id.in_(revues)),
            delete(RevueAcces).where(RevueAcces.titre.startswith(MARQUEUR)),
            delete(User).where(User.nom == MARQUEUR),
            delete(Entite).where(Entite.code == MARQUEUR),
        ):
            session.execute(requete)
        session.commit()
    for reference in stockage:
        filestore.delete_document(reference)


def verifier_relecture_en_boucle(revue_id, jeton, adresses):
    reponses = [appel("GET", f"/v1/revues/{revue_id}/rapport", jeton=jeton) for _ in range(5)]
    verifier("relecture en boucle (5 fois) : 409 neutre a chaque fois, sans contenu ni mention de l'alerte",
             all(r == (409, NEUTRE) for r in reponses))
    recues = attendre_alertes(revue_id, len(adresses))
    destinataires = [dest for dest, _ in recues]
    verifier(f"un seul e-mail par compte informatique malgre 5 detections ({len(recues)} recus)",
             all(destinataires.count(a) == 1 for a in adresses) and all("," not in d for d in destinataires))
    corps = " ".join(texte(msg) for _, msg in recues)
    verifier("e-mail : numero de revue, date et lien, ni donnee de salarie ni titre libre",
             bool(recues) and SUJET_REVUE.format(revue_id) in corps and "/revues" in corps
             and "D\u00e9tect\u00e9 le" in corps and MARQUEUR not in corps)
    detections = traces(revue_id, rapport_alerte.ACTION_DETECTION)
    verifier("chaque detection tracee (5) : jeton outil, statut 409, sans detail",
             len(detections) == 5 and all(t.actor == f"api:{MARQUEUR} outil" and t.status == 409 and not t.detail
                                          for t in detections))
    alertes = traces(revue_id, rapport_alerte.ACTION_ALERTE)
    verifier("une seule alerte tracee, avec le nombre de destinataires seulement",
             len(alertes) == 1 and alertes[0].detail.endswith("destinataire(s)") and "@" not in alertes[0].detail)
    return len(recues)


def verifier_ecran(revue_id, admin, deja_recues):
    statut, corps = appel("GET", f"/revues/{revue_id}/rapport", cookie=admin)
    detections = traces(revue_id, rapport_alerte.ACTION_DETECTION)
    attendu_ecran = {**NEUTRE, "code": "revue_rapport_integrite_compromise"}
    verifier("ecran : meme 409 neutre, detection tracee au nom du compte, pas de nouvel e-mail",
             (statut, corps) == (409, attendu_ecran) and len(detections) == 6
             and detections[-1].actor == os.environ.get("TEST_ADMIN_USER", "admin")
             and len(attendre_alertes(revue_id, deja_recues + 1, delai=2.0)) == deja_recues)


def verifier_fin_de_periode(revue_id, jeton, adresses):
    with Session(engine) as session:   # fin de la periode anti-rafale simulee : l'alerte precedente date de 25 h
        session.execute(update(AuditLog).where(AuditLog.action == rapport_alerte.ACTION_ALERTE,
                                               AuditLog.target == rapport_alerte.cible(revue_id))
                        .values(ts=datetime.utcnow() - timedelta(hours=25)))
        session.commit()
    avant = len(alertes_de(revue_id))
    appel("GET", f"/v1/revues/{revue_id}/rapport", jeton=jeton)
    verifier("apres la periode anti-rafale : une nouvelle alerte part",
             len(attendre_alertes(revue_id, avant + len(adresses))) - avant >= len(adresses)
             and len(traces(revue_id, rapport_alerte.ACTION_ALERTE)) == 2)
    toutes = traces(revue_id, rapport_alerte.ACTION_DETECTION) + traces(revue_id, rapport_alerte.ACTION_ALERTE)
    verifier("aucun nom, matricule, titre ni adresse dans les traces",
             all(MARQUEUR not in (t.detail or "") + (t.target or "") and "@" not in (t.detail or "") for t in toutes))


def main():
    serveur = Serveur(("127.0.0.1", PORT), Smtp)
    threading.Thread(target=serveur.serve_forever, daemon=True).start()
    stockage, anciens = [], {}
    try:
        with Session(engine) as session:
            anciens = {cle: appsettings.get(session, cle) for cle in REGLAGES}
            for cle, valeur in REGLAGES.items():
                appsettings.put(session, cle, valeur)
            session.commit()
            revue_id = donnees(session, stockage)
        admin = connexion(os.environ.get("TEST_ADMIN_USER", "admin"), os.environ["TEST_ADMIN_PASSWORD"])
        adresses = comptes_informatique(admin)
        jeton = jeton_outil(admin)
        recues = verifier_relecture_en_boucle(revue_id, jeton, adresses)
        verifier_ecran(revue_id, admin, recues)
        verifier_fin_de_periode(revue_id, jeton, adresses)
    finally:
        nettoyage(anciens, stockage)
        serveur.shutdown()
    print(f"ECHECS: {echecs}")
    return int(bool(echecs))


if __name__ == "__main__":
    sys.exit(main())
