#!/usr/bin/env python3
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

"""EXEMPLE de connecteur pour un assistant : lire, proposer une ecriture, relire la decision de la personne.

A adapter : ce n'est pas un service de Kikan. Bibliotheque standard seule (Python 3.9 ou plus). L'assistant n'ecrit jamais :
il simule (dry_run), Kikan affiche une carte a la personne, et elle seule clique.

Variables d'environnement (jamais en argument : un argument se lit dans la liste des processus) :
  KIKAN_API_URL     adresse de l'API, par exemple https://kikan.exemple.test:3443/api
  KIKAN_API_TOKEN   jeton assistant (kik_...)
  KIKAN_DELEGATION  code de delegation (kdg_...) : page "A valider" de Kikan, bloc "Votre assistant"
  KIKAN_CA_BUNDLE   facultatif : certificat (PEM) de l'autorite interne

Commandes :
  exemple_assistant.py lire
  exemple_assistant.py proposer --id-externe demo-001 --nom EXEMPLE --prenom Camille --entite CODE [--matricule X] [--homonyme lier|creer]
  exemple_assistant.py suivre IDENTIFIANT_DE_CARTE

Codes de sortie : 0 fait (carte validee, rien a changer, ou lecture) ; 1 erreur ; 2 arguments ; 3 carte refusee, expiree
ou annulee.

Limites appliquees par Kikan (backend/app/confirmation_regles.py et apitoken.py) : delegation de 30 minutes, carte de
5 minutes, 20 cartes en attente par personne, 300 requetes par minute et par jeton.
"""
import argparse
import json
import os
import re
import ssl
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

INTERVALLE_RELECTURE_S = 5            # 60 relectures au plus par carte, loin des 300 requetes par minute
DUREE_SUIVI_S = 330                   # la carte dure 5 minutes : au-dela, on n'attend plus
ESSAIS = 3
ATTENTE_MAX_S = 60
DELAI_REQUETE_S = 30
HOTES_LOCAUX = ("localhost", "127.0.0.1", "::1")
_FORME_SECRET = re.compile(r"[A-Za-z0-9._~+/=-]+")


class Erreur(Exception):
    pass


class _SansRedirection(urllib.request.HTTPRedirectHandler):
    """Une redirection suivie renverrait le jeton a une autre adresse."""

    def redirect_request(self, *args, **kwargs):
        return None


def _variable(nom):
    valeur = os.environ.get(nom, "").strip()
    if not valeur:
        raise Erreur(f"Variable d'environnement {nom} absente.")
    return valeur


def _secret(nom):
    valeur = _variable(nom)
    if not _FORME_SECRET.fullmatch(valeur):   # sinon http.client recopie la valeur dans son message d'erreur
        raise Erreur(f"Variable d'environnement {nom} mal formee (espace ou saut de ligne ?).")
    return valeur


class Kikan:
    def __init__(self):
        self.base = _variable("KIKAN_API_URL").rstrip("/")
        adresse = urllib.parse.urlsplit(self.base)
        if adresse.scheme != "https" and not (adresse.scheme == "http" and adresse.hostname in HOTES_LOCAUX):
            raise Erreur("KIKAN_API_URL doit commencer par https:// (http seulement vers cette machine).")
        self._entetes = {"Authorization": "Bearer " + _secret("KIKAN_API_TOKEN"),
                         "X-Kikan-Delegation": _secret("KIKAN_DELEGATION"), "Content-Type": "application/json"}
        contexte = ssl.create_default_context(cafile=os.environ.get("KIKAN_CA_BUNDLE") or None)
        self._ouvreur = urllib.request.build_opener(urllib.request.ProxyHandler({}), _SansRedirection(),
                                                    urllib.request.HTTPSHandler(context=contexte))

    def appeler(self, methode, chemin, corps=None):
        """Rejouer est sans risque ici : lectures et simulations seulement."""
        requete = urllib.request.Request(self.base + chemin, method=methode, headers=self._entetes,
                                         data=None if corps is None else json.dumps(corps).encode("utf-8"))
        for essai in range(1, ESSAIS + 1):
            try:
                with self._ouvreur.open(requete, timeout=DELAI_REQUETE_S) as reponse:
                    return json.load(reponse)
            except urllib.error.HTTPError as erreur:
                attente = _attente(erreur)
                if attente is None or essai == ESSAIS:
                    raise Erreur(_expliquer(erreur)) from None
                print(f"Kikan demande d'attendre {attente} s (code {erreur.code}).")
                time.sleep(attente)
            except (urllib.error.URLError, OSError) as erreur:
                raise Erreur(f"Kikan injoignable : {getattr(erreur, 'reason', erreur)}") from None
            except ValueError:
                raise Erreur("Reponse illisible : verifiez que KIKAN_API_URL pointe bien sur l'API.") from None


def _attente(erreur):
    """Delai annonce par Kikan sur 429 (debit) et 503 (surcharge) ; None : ne pas reessayer."""
    delai = erreur.headers.get("Retry-After", "")
    if erreur.code not in (429, 503) or not delai.isdigit():
        return None
    return min(int(delai), ATTENTE_MAX_S)


CONSEILS = {
    401: "Jeton refuse, ou code de delegation absent, expire (30 minutes) ou coupe : demandez un nouveau code de delegation "
         "a la personne.",
    403: "Droit manquant sur le jeton ou pour le role de la personne, ou ecriture qu'un assistant ne peut pas proposer.",
    404: "Introuvable, hors du perimetre, ou carte d'une autre conversation.",
    409: "La situation ne permet pas l'operation : relisez puis recommencez.",
    422: "Donnees refusees.",
    429: "Trop de demandes : 20 cartes en attente au plus par personne (valider, refuser ou attendre 5 minutes), "
         "300 requetes par minute par jeton.",
    503: "Kikan est surcharge : reessayez plus tard.",
}


def _expliquer(erreur):
    try:
        detail = json.load(erreur).get("detail", "")
    except (ValueError, AttributeError):
        detail = ""
    conseil = CONSEILS.get(erreur.code, "Appel refuse.")
    return f"Erreur {erreur.code}. {conseil}" + (f" Detail : {str(detail)[:300]}" if detail else "")


def lire(kikan, _args):
    moi = kikan.appeler("GET", "/v1/me")
    print(f"Jeton : {moi['nom']} ({moi['usage']}), contrat /v1 {moi['api_version']}")
    print(f"Droits effectifs : {', '.join(moi['droits'])}")
    print(f"Perimetre : {moi['perimetre']}")
    fiches = kikan.appeler("GET", "/v1/users?limit=5")
    # Identifiants et statuts seulement : un terminal ou un journal n'a pas a garder des noms.
    print(f"{len(fiches)} fiche(s) salarie lue(s) :")
    for fiche in fiches:
        print(f"  id {fiche['id']} : {fiche['statut']} ({fiche['entite_code']})")
    return 0


def proposer(kikan, args):
    corps = {"nom": args.nom, "prenom": args.prenom, "matricule": args.matricule, "entite_code": args.entite,
             "homonyme": args.homonyme}
    chemin = f"/v1/users/{urllib.parse.quote(args.id_externe, safe='')}?dry_run=true"
    simulation = kikan.appeler("PUT", chemin, {k: v for k, v in corps.items() if v is not None})
    print(f"Simulation : {simulation['resultat']}" + (f" ({simulation['message']})" if simulation.get("message") else ""))
    carte = simulation.get("confirmation")
    if carte is None:
        return 0 if simulation["resultat"] == "inchange" else 1
    print(f"Carte {carte['id']} ({carte['operation']}), a valider avant {carte['expire_le']} UTC.")
    print("Demandez a la personne d'ouvrir Kikan, page \"A valider\", de relire la carte puis de decider.")
    if args.sans_attendre:
        return 0
    return _suivre(kikan, carte["id"])


def suivre(kikan, args):
    return _suivre(kikan, args.carte)


def _suivre(kikan, carte):
    fin = time.monotonic() + DUREE_SUIVI_S
    while True:
        etat = kikan.appeler("GET", f"/v1/confirmations/{urllib.parse.quote(carte, safe='')}")
        if etat["statut"] != "en_attente":
            break
        if time.monotonic() >= fin:
            raise Erreur("La carte est toujours en attente apres sa duree de vie : relisez-la plus tard.")
        time.sleep(INTERVALLE_RELECTURE_S)
    if etat["statut"] == "validee":
        print(f"Carte validee : reference Kikan {etat['reference']}.")
        return 0
    motif = f" ({etat['motif']})" if etat.get("motif") else ""
    print(f"Carte {etat['statut']}{motif} : rien n'a ete ecrit.")
    return 3


def _arguments(argv):
    parseur = argparse.ArgumentParser(description="Exemple de connecteur d'assistant pour l'API /v1 de Kikan.")
    commandes = parseur.add_subparsers(dest="commande", required=True)
    commandes.add_parser("lire", help="droits du jeton et cinq premieres fiches").set_defaults(action=lire)
    ecriture = commandes.add_parser("proposer", help="proposer la creation ou la mise a jour d'un salarie")
    ecriture.add_argument("--id-externe", required=True, help="cle stable : la rejouer ne cree jamais de doublon")
    ecriture.add_argument("--nom", required=True)
    ecriture.add_argument("--prenom", required=True)
    ecriture.add_argument("--matricule")
    ecriture.add_argument("--entite", help="code de l'entite, exige a la creation")
    ecriture.add_argument("--homonyme", choices=("lier", "creer"),
                          help="sur conflit d'homonyme : decision a demander a la personne, jamais a deviner")
    ecriture.add_argument("--sans-attendre", action="store_true", help="annoncer la carte sans attendre la decision")
    ecriture.set_defaults(action=proposer)
    relecture = commandes.add_parser("suivre", help="relire la decision prise sur une carte")
    relecture.add_argument("carte")
    relecture.set_defaults(action=suivre)
    return parseur.parse_args(argv)


def main(argv=None):
    args = _arguments(argv)
    try:
        return args.action(Kikan(), args)
    except Erreur as erreur:
        print(erreur, file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 1


if __name__ == "__main__":
    sys.exit(main())
