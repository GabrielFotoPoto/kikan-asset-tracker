# Kikan - suivi des actifs et remise de materiel signee
# Copyright (C) 2026 Gabriel Chollet
# Developpe avec l'assistance d'une IA (MiniMax).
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

"""État des événements sortants (webhooks) et envoi d'un événement de test. Rôle informatique uniquement.

Les deux routes ne modifient jamais la configuration (variables d'environnement seulement) et ne renvoient
jamais l'URL, son chemin, le secret ni une charge utile : le nom d'hôte seul est exposé, avec un booléen
pour le secret. Hors rôle informatique, la route répond 404 : elle ne révèle pas son existence.
"""
import threading
import time
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException

from .. import webhooks
from ..audit import audit
from ..auth import require_roles_or_404
from ..models import Account

router = APIRouter(prefix="/webhooks", tags=["webhooks"])

_INTERVALLE_TEST_SEC = 60.0
_verrou_test = threading.Lock()
_dernier_test = 0.0  # horloge monotone du dernier test accepté, pour toute l'instance

# Motifs de refus du module d'envoi, traduits en texte court (jamais l'URL ni le secret).
MOTIFS_REFUS = {
    "url_absente": "URL absente",
    "url_invalide": "URL invalide",
    "http_refuse": "Destination en http refusée",
    "secret_absent": "Secret absent",
    "secret_trop_court": "Secret trop court",
    "liste_blanche_vide": "Liste blanche d'hôtes vide",
    "hote_hors_liste_blanche": "Hôte hors liste blanche",
    "refus_netguard": "Hôte refusé par la politique réseau",
}


def _instant_iso(horodatage_unix: int | None) -> str | None:
    if horodatage_unix is None:
        return None
    return datetime.fromtimestamp(horodatage_unix, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


@router.get("/etat")
def etat_webhooks(account: Account = Depends(require_roles_or_404("informatique"))):
    """État de l'envoi en lecture seule : compteurs depuis le démarrage, nom d'hôte seul, jamais l'URL ni le secret."""
    expediteur = webhooks.obtenir_expediteur()
    cfg = expediteur.config
    brut = expediteur.etat()
    return {
        "actif": brut["actif"],
        "etat": brut["etat"],
        "motif_desactivation": MOTIFS_REFUS.get(brut["motif_refus"] or ""),
        "hote": brut["hote"],
        "evenements": sorted(cfg.evenements),
        "envoyes": brut["envoyes"],
        "echecs_definitifs": brut["echecs_definitifs"],
        "abandonnes": brut["abandonnes"],
        "file": brut["file"],
        "file_max": brut["file_max"],
        "dernier_succes": _instant_iso(brut["dernier_succes"]),
        "dernier_echec": _instant_iso(brut["dernier_echec"]),
        "derniere_erreur": brut["derniere_erreur"] or None,
        "tentatives_max": cfg.tentatives,
        "delai_sec": cfg.timeout_sec,
        "secret_defini": bool(cfg.secret),
        "depuis": brut["depuis"],
    }


@router.post("/test")
def tester_webhooks(account: Account = Depends(require_roles_or_404("informatique"))):
    """Dépose un événement test.ping dans la file existante et rend le résultat de la PREMIÈRE tentative.

    Les nouvelles tentatives éventuelles continuent en arrière-plan comme pour tout événement. Aucune session de
    base n'est ouverte pendant l'attente : la route n'attend que le fil d'envoi, puis écrit son entrée d'audit.
    """
    global _dernier_test
    expediteur = webhooks.obtenir_expediteur()
    if expediteur.etat()["etat"] in ("desactive", "configuration_refusee"):
        raise HTTPException(409, "Envoi des événements désactivé")
    with _verrou_test:
        reste = _INTERVALLE_TEST_SEC - (time.monotonic() - _dernier_test)
        if reste > 0:
            raise HTTPException(429, "Un test par minute au plus", headers={"Retry-After": str(int(reste) + 1)})
        _dernier_test = time.monotonic()

    evenement = webhooks.EvenementWebhook(type=webhooks.TYPE_TEST, reference="test")
    recu = threading.Event()
    observe: dict = {}

    def rappel(statut, motif, duree_ms):
        observe["code_http"] = statut
        observe["motif"] = motif
        observe["duree_ms"] = duree_ms
        recu.set()

    expediteur.observer(evenement.id, rappel)
    try:
        if not expediteur.enfiler(evenement):
            raise HTTPException(503, "File d'envoi pleine : test non envoyé")
        if not recu.wait(expediteur.config.timeout_sec + 1):
            observe = {"code_http": None, "motif": "delai_attente", "duree_ms": None}
    finally:
        expediteur.oublier_observateur(evenement.id)

    code = observe.get("code_http")
    ok = code is not None and 200 <= code < 300
    motif = None if ok else (observe.get("motif") or "inconnu")
    duree_ms = observe.get("duree_ms")
    resultat = "ok" if ok else "echec"
    audit(account.username, "webhook_test", detail=f"resultat={resultat}" + (f" motif={motif}" if motif else ""))
    return {
        "resultat": resultat,
        "code_http": code,
        "motif": motif,
        "duree_ms": int(duree_ms) if duree_ms is not None else None,
    }
