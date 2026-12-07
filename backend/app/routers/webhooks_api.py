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

L'API /v1 (routers/api_v1.py) réutilise les deux fonctions de ce module : lecture de l'état sous le droit
connecteurs_lecture, envoi de test sous connecteurs_action et confirmation prouvée (0c), avec la même limite
d'un test par minute pour toute l'instance.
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
ENVOI_DESACTIVE = "Envoi des événements désactivé"
UN_TEST_PAR_MINUTE = "Un test par minute au plus"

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


def creneau_test_restant() -> float:
    """Secondes à attendre avant un prochain test (0 si le créneau est libre) : même limite pour l'écran et pour /v1."""
    with _verrou_test:
        return max(0.0, _INTERVALLE_TEST_SEC - (time.monotonic() - _dernier_test))


def entete_retry_after(reste: float) -> dict[str, str]:
    """En-tête Retry-After du 429 : secondes arrondies au supérieur, jamais plus que l'intervalle d'une minute."""
    return {"Retry-After": str(min(int(_INTERVALLE_TEST_SEC), int(reste) + 1))}


def etat_expediteur() -> dict:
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


@router.get("/etat")
def etat_webhooks(account: Account = Depends(require_roles_or_404("informatique"))):
    """État de l'envoi en lecture seule, réservé au rôle informatique (404 hors rôle)."""
    return etat_expediteur()


@router.post("/test")
def tester_webhooks(account: Account = Depends(require_roles_or_404("informatique"))):
    """Dépose un événement test.ping dans la file existante et rend le résultat de la PREMIÈRE tentative.

    Les nouvelles tentatives éventuelles continuent en arrière-plan comme pour tout événement. La route n'attend que
    le fil d'envoi ; par la voie de confirmation /v1, le clic tient son verrou et sa transaction pendant l'attente.
    """
    return _tester(account.username, None)


def tester_webhooks_confirme(account: Account, *, acteur: str) -> dict:
    """Même envoi après un clic sur une confirmation /v1 : l'entrée d'audit trace le jeton et le compte qui valide."""
    return _tester(acteur, account.username)


def _tester(acteur: str, confirme_par: str | None) -> dict:
    """Envoi de test et entrée d'audit : acteur = compte à l'écran, jeton d'API après un clic (confirme_par = la personne)."""
    global _dernier_test
    expediteur = webhooks.obtenir_expediteur()
    if expediteur.etat()["etat"] in ("desactive", "configuration_refusee"):
        raise HTTPException(409, ENVOI_DESACTIVE)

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
        # Le créneau n'est consommé qu'APRÈS un enfilement réussi : une file pleine (503) ne bloque pas le test suivant
        # pendant une minute. Le verrou couvre le contrôle et l'enfilement (non bloquant) : un seul test part à la fois.
        with _verrou_test:
            reste = _INTERVALLE_TEST_SEC - (time.monotonic() - _dernier_test)
            if reste > 0:
                # arrondi au superieur, jamais plus que l'intervalle (deux lectures d'horloge identiques : reste == 60)
                raise HTTPException(429, UN_TEST_PAR_MINUTE, headers=entete_retry_after(reste))
            if not expediteur.enfiler(evenement):
                raise HTTPException(503, "File d'envoi pleine : test non envoyé")
            _dernier_test = time.monotonic()
        if not recu.wait(expediteur.config.timeout_sec + 1):
            observe = {"code_http": None, "motif": "delai_attente", "duree_ms": None}
    finally:
        expediteur.oublier_observateur(evenement.id)

    code = observe.get("code_http")
    ok = code is not None and 200 <= code < 300
    motif = None if ok else (observe.get("motif") or "inconnu")
    duree_ms = observe.get("duree_ms")
    resultat = "ok" if ok else "echec"
    audit(acteur, "webhook_test", confirme_par=confirme_par,
          detail=f"resultat={resultat}" + (f" motif={motif}" if motif else ""))
    return {
        "resultat": resultat,
        "code_http": code,
        "motif": motif,
        "duree_ms": int(duree_ms) if duree_ms is not None else None,
    }
