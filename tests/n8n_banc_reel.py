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

"""Banc MANUEL du flux n8n docs/TICKETS-EMAIL-N8N.json dans un vrai n8n (Docker), contre un FAUX Kikan local.

Hors integration continue (il faut Docker et l'image n8n) : a rejouer a la main apres une modification du flux.
  python tests/n8n_banc_reel.py [image n8n, par defaut docker.n8n.io/n8nio/n8n:2.44.6, la version verifiee]

Ce qui est execute pour de vrai : les noeuds Code, Set, IF, Switch, Wait, Loop Over Items et HTTP Request du flux, avec les reprises
classees par le flux (429, 503, erreur reseau, delai depasse), l'attente du Retry-After, la boucle de reprise et le bilan de fin de lot. Ce qui est remplace : le declencheur IMAP (un noeud Code
"Mails de test" rend des mails fictifs de meme forme que le format resolved) et l'adresse de Kikan (un faux serveur sur ce poste).
Le faux Kikan ecoute sur un port libre choisi au hasard, sur la seule adresse par laquelle le conteneur n8n joint la machine hote
(jamais toutes les interfaces) : boucle locale avec Docker Desktop, passerelle du pont Docker sous Linux. Il refuse toute requete sans le jeton fictif. Aucun secret : le jeton envoye est une valeur fictive. Donnees fictives (@exemple.test, DEMO-*). Code de sortie 1 si un controle echoue.
"""
import hashlib
import ipaddress
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

RACINE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
IMAGE = sys.argv[1] if len(sys.argv) > 1 else "docker.n8n.io/n8nio/n8n:2.44.6"
PORT = 0  # choisi au demarrage (voir main)
CREES = set()  # identifiants externes deja crees : un rejeu rend "inchange", comme Kikan
ETAT = {"plafond_leve": False, "note_ko": False}
SUSPICIONS = {}  # titre -> corps recu, sans suspicion_securite = None
JOURNAL = []  # (methode, id externe ou chemin, titre, materiel envoye, heure)
VUS = {}
verrou = threading.Lock()
echecs = 0


def verifier(libelle, condition, detail=""):
    global echecs
    echecs += not condition
    print(("PASS " if condition else "FAIL ") + libelle + (f" | {str(detail)[:300]}" if detail else ""))


class FauxKikan(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def repondre(self, statut, corps, entetes=None):
        brut = json.dumps(corps).encode()
        self.send_response(statut)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(brut)))
        for cle, valeur in (entetes or {}).items():
            self.send_header(cle, valeur)
        self.end_headers()
        self.wfile.write(brut)

    def do_POST(self):
        taille = int(self.headers.get("Content-Length") or 0)
        self.rfile.read(taille)
        with verrou:
            JOURNAL.append(("POST", self.path, "", False, time.time()))
        if ETAT["note_ko"]:
            return self.repondre(500, {"detail": "erreur interne"})
        self.repondre(201, {"id": 1})

    def do_PUT(self):
        taille = int(self.headers.get("Content-Length") or 0)
        corps = json.loads(self.rfile.read(taille) or b"{}")
        titre = corps.get("titre", "")
        with verrou:
            VUS[titre] = VUS.get(titre, 0) + 1
            SUSPICIONS[titre] = corps.get("suspicion_securite")
            fois = VUS[titre]
            JOURNAL.append(("PUT", self.path.rsplit("/", 1)[-1], titre, "asset_identifiant" in corps, time.time()))
        if self.headers.get("Authorization") != "Bearer jeton-fictif-de-banc":
            return self.repondre(401, {"detail": "non authentifie"})
        if titre.startswith("LIMITE") and fois == 1:
            return self.repondre(429, {"detail": "trop de requetes"}, {"Retry-After": "2"})
        if titre.startswith("SATURE") and fois == 1:
            return self.repondre(503, {"detail": "service sature"}, {"Retry-After": "8"})
        if titre.startswith("TARD") and fois == 1:
            CREES.add(self.path.rsplit("/", 1)[-1])  # le ticket est cree, mais la reponse arrive apres le delai de n8n (30 s)
            time.sleep(34)
            return self.repondre(201, {"resultat": "cree", "reference": "TKT-2026-9999"})
        if titre.startswith("PERDU") and fois == 1:
            CREES.add(self.path.rsplit("/", 1)[-1])  # le ticket est cree, mais la reponse se perd
            return self.repondre(500, {"detail": "erreur interne apres l'enregistrement"})
        if titre.startswith("EPUISE"):
            return self.repondre(429, {"detail": "limite"}, {"Retry-After": "1"})
        if titre.startswith("PLAFOND") and not ETAT["plafond_leve"]:
            return self.repondre(429, {"detail": "plafond"}, {"Retry-After": "3600"})
        if titre.startswith("PANNE") and fois == 1:
            return self.repondre(500, {"detail": "erreur interne"})
        if titre.startswith("MATERIEL") and "asset_identifiant" in corps:
            return self.repondre(422, {"detail": "Mat\u00e9riel introuvable dans le p\u00e9rim\u00e8tre"})
        if titre.startswith("INCONNU"):
            return self.repondre(422, {"detail": "Salari\u00e9 actif introuvable ou ambigu pour cette adresse e-mail"})
        identifiant = self.path.rsplit("/", 1)[-1]
        if identifiant in CREES:
            return self.repondre(200, {"resultat": "inchange", "reference": "TKT-2026-0000"})
        CREES.add(identifiant)
        return self.repondre(201, {"resultat": "cree", "reference": "TKT-2026-%04d" % len(JOURNAL)})


def id_mail(sujet):
    """Identifiant externe que le flux calcule pour le mail fictif de ce sujet."""
    return "mail-" + hashlib.sha256(f"<{sujet}@exemple.test>".encode()).hexdigest()[:40]


def passerelle_docker():
    return subprocess.run(["docker", "network", "inspect", "bridge", "-f", "{{(index .IPAM.Config 0).Gateway}}"],
                          capture_output=True, text=True, check=True, timeout=60).stdout


def adresse_ecoute(plateforme=sys.platform, lire_passerelle=passerelle_docker):
    """Adresse ou le faux Kikan ecoute : celle que le conteneur n8n atteint par host.docker.internal, jamais 0.0.0.0."""
    if not plateforme.startswith("linux"):
        return "127.0.0.1"  # Docker Desktop relaie host.docker.internal vers la boucle locale de l'hote
    texte = lire_passerelle().strip()
    try:
        adresse = ipaddress.IPv4Address(texte)
    except ValueError:
        raise RuntimeError(f"passerelle du pont Docker illisible : {texte!r}") from None
    if adresse.is_unspecified:
        raise RuntimeError("passerelle du pont Docker non bornee : ecoute refusee")
    return texte


def port_ferme():
    with socket.socket() as sock:
        sock.bind((adresse_ecoute(), 0))
        return sock.getsockname()[1]


def mail(sujet, texte="Bonjour, mon ecran ne s allume plus.", numero="DEMO-PC-0001"):
    return {"messageId": f"<{sujet}@exemple.test>", "subject": sujet, "text": f"{texte} {numero}",
            "from": {"value": [{"address": "camille.martin0@exemple.test"}]}, "date": "2026-12-09T09:00:00Z"}


def preparer_flux(mails, port):
    flux = json.load(open(os.path.join(RACINE, "docs", "TICKETS-EMAIL-N8N.json"), encoding="utf-8"))
    for n in flux["nodes"]:
        for cle in ("url",):
            if cle in n["parameters"]:
                n["parameters"][cle] = n["parameters"][cle].replace("https://kikan.entreprise.local/api", f"http://host.docker.internal:{port}/api")
    flux["nodes"] = [n for n in flux["nodes"] if n["name"] != "Email Trigger (IMAP)"]
    flux["nodes"] += [
        {"parameters": {}, "name": "Declencheur manuel", "type": "n8n-nodes-base.manualTrigger", "typeVersion": 1, "position": [0, 300],
         "id": "c2d1a002-0000-4000-8000-0000000000a1"},
        {"parameters": {"jsCode": "return " + json.dumps(mails) + ".map((m) => ({ json: m }));"}, "name": "Mails de test",
         "type": "n8n-nodes-base.code", "typeVersion": 2, "position": [100, 300], "id": "c2d1a002-0000-4000-8000-0000000000a2"},
    ]
    flux["connections"].pop("Email Trigger (IMAP)", None)
    flux["connections"]["Declencheur manuel"] = {"main": [[{"node": "Mails de test", "type": "main", "index": 0}]]}
    flux["connections"]["Mails de test"] = {"main": [[{"node": "Analyser le mail (regles)", "type": "main", "index": 0}]]}
    flux["id"] = "BancKikanMail1"
    flux["active"] = False
    return flux


def executer(mails, port=None, garder_etat=False):
    port = port or PORT
    if not garder_etat:
        CREES.clear()
    JOURNAL.clear()
    VUS.clear()
    with tempfile.TemporaryDirectory() as dossier:
        chemin = os.path.join(dossier, "flux.json")
        json.dump([preparer_flux(mails, port)], open(chemin, "w", encoding="utf-8"))
        sortie = subprocess.run(
            ["docker", "run", "--rm", "--add-host", "host.docker.internal:host-gateway", "-v", f"{dossier}:/banc:ro",
             "-e", "KIKAN_API_TOKEN=jeton-fictif-de-banc", "-e", "N8N_BLOCK_ENV_ACCESS_IN_NODE=false", "-e", "NODE_FUNCTION_ALLOW_BUILTIN=crypto",
             "-e", "N8N_DIAGNOSTICS_ENABLED=false", "-e", "N8N_VERSION_NOTIFICATIONS_ENABLED=false", "--entrypoint", "sh", IMAGE, "-c",
             "n8n import:workflow --input=/banc/flux.json >/dev/null 2>&1; n8n execute --id=BancKikanMail1 2>&1"],
            capture_output=True, text=True, timeout=600)
    return sortie.stdout + sortie.stderr


def appels(sujet, methode="PUT"):
    return [j for j in JOURNAL if j[0] == methode and j[2] == sujet]


def main():
    global PORT
    debut_banc = time.time()
    serveur = ThreadingHTTPServer((adresse_ecoute(), 0), FauxKikan)
    PORT = serveur.server_address[1]
    threading.Thread(target=serveur.serve_forever, daemon=True).start()
    try:
        print("== Lot de mails varies dans un vrai n8n ==")
        mails = [mail("OK un"), mail("LIMITE deux"), mail("PANNE trois"), mail("MATERIEL quatre"), mail("OK cinq"),
                 mail("SATURE neuf"), mail("GROS six", texte="x" * 250000), mail("INCONNU sept"), mail("PLAFOND huit")]
        debut = time.time()
        sortie = executer(mails)
        duree = time.time() - debut
        print(f"   duree {duree:.0f} s")
        verifier("mail ordinaire : un seul PUT, puis une seule note interne", len(appels("OK un")) == 1)
        verifier("429 avec Retry-After de 2 s : un second PUT apres l'attente", len(appels("LIMITE deux")) == 2
                 and appels("LIMITE deux")[1][4] - appels("LIMITE deux")[0][4] >= 2, appels("LIMITE deux"))
        verifier("500 : un second PUT apres 5 s", len(appels("PANNE trois")) == 2
                 and appels("PANNE trois")[1][4] - appels("PANNE trois")[0][4] >= 5, appels("PANNE trois"))
        verifier("materiel refuse (422) : second PUT sans materiel", len(appels("MATERIEL quatre")) == 2
                 and appels("MATERIEL quatre")[0][3] and not appels("MATERIEL quatre")[1][3], appels("MATERIEL quatre"))
        verifier("503 avec Retry-After de 8 s : un second PUT au plus tot 8 s apres (plus que les 5 s de la reprise espacee)",
                 len(appels("SATURE neuf")) == 2 and appels("SATURE neuf")[1][4] - appels("SATURE neuf")[0][4] >= 8, appels("SATURE neuf"))
        verifier("mail de 250 000 caracteres : aucun appel a Kikan", len(appels("GROS six")) == 0)
        verifier("expediteur inconnu (422) : un seul PUT, pas de reprise", len(appels("INCONNU sept")) == 1)
        verifier("plafond horaire de Kikan (429, Retry-After 3600) : un seul PUT, pas d'attente d'une heure", len(appels("PLAFOND huit")) == 1)
        verifier("notes internes : une pour chaque ticket cree (6)", len([j for j in JOURNAL if j[0] == "POST"]) == 6, len([j for j in JOURNAL if j[0] == "POST"]))
        verifier("le bilan fait echouer l'execution une fois, avec l'identifiant de chacun des 3 mails en echec (trop gros, inconnu, plafond)",
                 "3 mail(s) sans ticket ou sans note interne" in sortie and all(id_mail(f"{t}") in sortie for t in ("GROS six", "INCONNU sept", "PLAFOND huit")), sortie[-900:])
        print("--- sortie n8n (fin) ---")
        print(sortie[-700:])

        print("== Ordre defavorable : les echecs d'abord, un echec apres plusieurs reprises ==")
        sortie = executer([mail("INCONNU un"), mail("EPUISE deux"), mail("MATERIEL trois"), mail("LIMITE quatre"), mail("OK cinq")])
        verifier("echec apres quatre envois (429 repete, Retry-After 1 s)", len(appels("EPUISE deux")) == 4, len(appels("EPUISE deux")))
        verifier("les mails sains du meme lot sont tous crees malgre les echecs (3 notes)",
                 len([j for j in JOURNAL if j[0] == "POST"]) == 3 and len(appels("MATERIEL trois")) == 2 and len(appels("LIMITE quatre")) == 2
                 and len(appels("OK cinq")) == 1, (len([j for j in JOURNAL if j[0] == "POST"]), [(j[2], j[3]) for j in JOURNAL if j[0] == "PUT"]))

        print("== Kikan injoignable (port ferme) ==")
        debut = time.time()
        sortie = executer([mail("OK injoignable")], port=port_ferme())
        duree = time.time() - debut
        verifier("quatre envois espaces de 5, 15 et 45 s (65 s), puis bilan en erreur avec l'identifiant du mail, sans ticket ni note",
                 "1 mail(s) sans ticket ou sans note interne : " + id_mail("OK injoignable") in sortie and not JOURNAL and duree >= 65, sortie[-300:])

        print("== Reponse perdue apres la creation : la note est quand meme ecrite, une seule fois ==")
        executer([mail("PERDU un")])
        verifier("deux envois (500 puis inchange), un seul ticket, une note", len(appels("PERDU un")) == 2 and len([j for j in JOURNAL if j[0] == "POST"]) == 1,
                 ([(j[0], j[2]) for j in JOURNAL]))

        print("== Delai depasse apres la creation (30 s) : renvoi, la note est ecrite une seule fois ==")
        executer([mail("TARD un")])
        verifier("deux envois (delai depasse puis inchange), un seul ticket, une note",
                 len(appels("TARD un")) == 2 and len([j for j in JOURNAL if j[0] == "POST"]) == 1, [(j[0], j[2]) for j in JOURNAL])

        print("== Note interne refusee : jamais rejouee, signalee au bilan ==")
        ETAT["note_ko"] = True
        sortie = executer([mail("OK note"), mail("OK suite")])
        ETAT["note_ko"] = False
        verifier("deux tickets crees, une seule tentative de note par ticket (un POST n'est pas rejoue)",
                 len(appels("OK note")) == 1 and len(appels("OK suite")) == 1 and len([j for j in JOURNAL if j[0] == "POST"]) == 2)
        verifier("le bilan signale les 2 notes non ecrites, avec l'identifiant des mails",
                 "2 mail(s) sans ticket ou sans note interne" in sortie and id_mail("OK note") in sortie and id_mail("OK suite") in sortie, sortie[-400:])

        print("== Suspicion de securite : envoyee a Kikan, jamais un niveau ==")
        executer([mail("SUSPECT vol", "On m a vole mon portable dans le train."), mail("SUSPECT hameconnage", "J ai recu un mail de phishing, j ai clique sur le lien."),
                  mail("ANODIN ecran", "Mon ecran ne s allume plus.")])
        verifier("vol -> vol, message suspect -> phishing, mail ordinaire -> aucune",
                 (SUSPICIONS.get("SUSPECT vol"), SUSPICIONS.get("SUSPECT hameconnage"), SUSPICIONS.get("ANODIN ecran")) == ("vol", "phishing", "aucune"), SUSPICIONS)

        print("== Rejeu a la main apres un echec : sans doublon ==")
        ETAT["plafond_leve"] = False
        executer([mail("PLAFOND neuf")])
        verifier("premier passage : refuse (plafond), un seul PUT, aucune note", len(appels("PLAFOND neuf")) == 1 and not [j for j in JOURNAL if j[0] == "POST"])
        ETAT["plafond_leve"] = True
        executer([mail("PLAFOND neuf")], garder_etat=True)
        verifier("rejeu du meme mail apres la levee du plafond : ticket cree, une note", len(appels("PLAFOND neuf")) == 1 and len([j for j in JOURNAL if j[0] == "POST"]) == 1)
        executer([mail("PLAFOND neuf")], garder_etat=True)
        verifier("second rejeu : rien de nouveau (resultat inchange, aucune seconde note)", len(appels("PLAFOND neuf")) == 1 and not [j for j in JOURNAL if j[0] == "POST"])
        executer([mail("MATERIEL cinq")])
        executer([mail("MATERIEL cinq")], garder_etat=True)
        verifier("rejeu d'un mail dont le materiel est refuse : deux envois, resultat inchange, aucune seconde note",
                 len(appels("MATERIEL cinq")) == 2 and not [j for j in JOURNAL if j[0] == "POST"], [(j[0], j[2], j[3]) for j in JOURNAL])
        print(f"   duree de cette execution : {duree:.0f} s (demarrage de n8n compris)")
    finally:
        serveur.shutdown()
    print(f"\n{'ECHEC' if echecs else 'OK'} : {echecs} controle(s) en echec ({time.time() - debut_banc:.0f} s au total)")
    sys.exit(1 if echecs else 0)


if __name__ == "__main__":
    main()
