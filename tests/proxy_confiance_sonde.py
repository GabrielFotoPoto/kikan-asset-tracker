# Kikan - suivi des actifs et remise de materiel signee
# Copyright (C) 2026 Gabriel Chollet
# Developpe avec l'assistance d'une IA (Claude, Anthropic).
# Licence GPLv3 (voir LICENSE).
"""Sonde lancee par tests/proxy_confiance_check.sh dans un conteneur VOISIN, sur le reseau de la pile de test.

Elle joue deux roles : un client legitime qui passe par le nginx de Kikan (https://web/api), et un voisin malveillant qui
joint l'API directement (http://api:8000) en forgeant X-Real-IP. Bibliotheque standard seulement. Les secrets (mot de passe
de test, jetons) ne sont jamais affiches. Sortie : lignes PASS/FAIL, puis une ligne "ETAT {...}" lue par le script.
"""
import json
import os
import secrets
import socket
import ssl
import sys
import urllib.error
import urllib.request

NGINX = "https://web/api"
DIRECT = "http://api:8000"
AILLEURS = "10.200.0.12"
MARQUEUR = "ZZPX" + secrets.token_hex(3).upper()
TLS = ssl._create_unverified_context()   # certificat auto-signe de la pile jetable, ici seulement
echecs = 0


def verifier(libelle, condition):
    global echecs
    echecs += not condition
    print(("PASS " if condition else "FAIL ") + libelle, flush=True)


def appel(base, methode, chemin, corps=None, *, cookie=None, jeton=None, entetes=None):
    headers = {"Content-Type": "application/json", **(entetes or {})}
    if cookie:
        headers.update({"Cookie": "kikan_session=" + cookie, "X-Kikan-Request": "1"})
    if jeton:
        headers["Authorization"] = "Bearer " + jeton
    data = json.dumps(corps).encode() if corps is not None else None
    requete = urllib.request.Request(base + chemin, data=data, method=methode, headers=headers)
    try:
        reponse = urllib.request.urlopen(requete, timeout=30, context=TLS if base.startswith("https") else None)
    except urllib.error.HTTPError as erreur:
        reponse = erreur
    with reponse:
        contenu = reponse.read()
        if reponse.headers.get_content_type() == "application/json":
            contenu = json.loads(contenu)
        return reponse.status, contenu


def mon_adresse():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect((socket.gethostbyname("api"), 8000))
        return s.getsockname()[0]
    finally:
        s.close()


def main():
    ici = mon_adresse()
    statut, corps = appel(NGINX, "POST", "/auth/login", {"username": "admin", "password": os.environ["KIKAN_PX_PASSWORD"]})
    verifier("connexion par le nginx de Kikan : 200 (trafic legitime inchange)", statut == 200)
    if statut != 200:
        return {}
    admin = corps["access_token"]

    def creer(nom, ips):
        statut, jeton = appel(NGINX, "POST", "/integrations/tokens", {
            "nom": f"{MARQUEUR} {nom}", "droits": ["assets_lecture"], "portee_globale": True, "jours": 1,
            "hebergement": "local", "ips_autorisees": ips}, cookie=admin)
        assert statut == 201, f"creation du jeton {nom} : {statut}"
        return jeton

    local = creer("vraie adresse", [ici])
    ailleurs = creer("ailleurs", [AILLEURS])

    statut, _ = appel(NGINX, "GET", "/v1/me", jeton=local["jeton"])
    verifier("jeton local accepte depuis sa vraie adresse, par nginx (X-Real-IP pose par nginx, web de confiance)",
             statut == 200)
    statut, _ = appel(DIRECT, "GET", "/v1/me", jeton=local["jeton"])
    verifier("jeton local accepte depuis sa vraie adresse, en direct", statut == 200)
    statut, _ = appel(NGINX, "GET", "/v1/me", jeton=local["jeton"], entetes={"X-Real-IP": AILLEURS})
    verifier("par nginx, un X-Real-IP envoye par le client est ecrase (adresse reelle gardee) : 200", statut == 200)

    for entetes in ({"X-Real-IP": AILLEURS}, {"X-Forwarded-For": AILLEURS},
                    {"X-Real-IP": AILLEURS, "X-Forwarded-For": AILLEURS, "Forwarded": f"for={AILLEURS}"}):
        statut, _ = appel(DIRECT, "GET", "/v1/me", jeton=ailleurs["jeton"], entetes=entetes)
        verifier(f"autre conteneur, API en direct, {' + '.join(entetes)} forge : ignore (401)", statut == 401)
        statut, _ = appel(NGINX, "GET", "/v1/me", jeton=ailleurs["jeton"], entetes=entetes)
        verifier(f"autre conteneur, par nginx, {' + '.join(entetes)} forge : ignore (401)", statut == 401)
    return {"ici": ici, "marqueur": MARQUEUR, "ailleurs": ailleurs["jeton"], "ailleurs_id": ailleurs["id"]}


if __name__ == "__main__":
    etat = main()
    # Le jeton "ailleurs" (lie a une adresse que personne n'a) est passe au script pour l'essai depuis l'hote, sans affichage.
    with open("/sortie/etat.json", "w", encoding="utf-8") as f:
        json.dump(etat, f)
    print(f"SONDE echecs={echecs}")
    sys.exit(1 if echecs else 0)
