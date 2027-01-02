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

"""Plafond des echecs de connexion ecrits au journal d'audit : une attaque reste visible sans le remplir.

Par fenetre d'une minute et par processus, les premiers echecs sont detailles (60 par adresse, comme les refus de main.py, et 120
toutes adresses confondues) ; les suivants sont comptes, et leur total est toujours ecrit. Le premier echec de chaque compte existant
est detaille meme au-dela. Une seconde instance (`plafond_oubli`, budget separe) applique le meme mecanisme aux demandes
« Mot de passe oublie » refusees (`POST /auth/forgot`, statut >= 300), sans detail par compte et avec l'action totale
`mdp_oublie_refus_total`.

Aucune difference de duree entre compte existant et inconnu : sous le plafond la requete ecrit elle-meme dans les deux cas ;
au-dela elle n'ecrit dans aucun, et un fil dedie ecrit a rythme fixe. Journal occupe, ce qu'il ecrit part en file d'attente
(`audit_attente`) : un arret brutal ne perd que la minute en cours (son total et les premiers echecs de compte pas encore ecrits).
Base indisponible : tout reste en memoire.
"""
import logging
import math
import threading
import time
from collections import Counter

from . import journal_securise
from .audit import ecrire_ou_ranger
from .audit_attente import CHAMPS
from .auth import LoginLimiter
from .db import engine_annexe, entier_env
from .models import utcnow

log = logging.getLogger("kikan.audit")

FENETRE_SEC = 60
PLAFOND_PAR_IP = 60
PLAFOND_TOTAL = 120  # deux adresses au plafond : une seule ne peut pas masquer le detail des autres
ACTION_TOTAL = "connexion_echecs_total"
ACTION_TOTAL_OUBLI = "mdp_oublie_refus_total"
OUBLI_FENETRE_SEC = 300
OUBLI_PLAFOND_PAR_IP = 10
OUBLI_PLAFOND_TOTAL = 60
_RYTHME_SEC = 1
_REPRISE_SEC = 10  # base indisponible : une erreur au journal technique toutes les 10 s, pas chaque seconde
_LOT = 50  # entrees par transaction : le verrou de la chaine n'est jamais tenu longtemps
_ARRET_MAX_SEC = 5


class PlafondEchecs:
    def __init__(self, *, action_total: str = ACTION_TOTAL, plafond_par_ip: int = PLAFOND_PAR_IP,
                 plafond_total: int = PLAFOND_TOTAL, fenetre_sec: int = FENETRE_SEC) -> None:
        self._action_total = action_total
        self._plafond_par_ip = plafond_par_ip
        self._plafond_total = plafond_total
        self._fenetre_sec = fenetre_sec
        self._verrou = threading.Lock()
        self._arret = threading.Event()
        self._fil: threading.Thread | None = None
        self._ouvrir_fenetre(-math.inf)
        # En attente d'ecriture : au plus une entree par compte existant, et un seul total (garde si le journal est en panne).
        self._details: dict[int, dict] = {}
        self._total: Counter = Counter()
        self._total_debut = self._total_dernier = 0.0

    def _ouvrir_fenetre(self, debut: float) -> None:
        self._debut = debut
        self._comptes: set[int] = set()
        # Remplace a chaque fenetre : les adresses passees ne restent pas en memoire.
        self._limite = LoginLimiter(max_per_account=self._plafond_par_ip, max_per_ip=self._plafond_par_ip,
                                    max_global_account=self._plafond_total, window=self._fenetre_sec)

    def a_detailler(self, acteur: str, action: str, *, ip: str, status: int | None, detail: str | None = None,
                    compte_id: int | None = None) -> bool:
        """Vrai : l'appelant ecrit l'entree. Faux : l'echec est deja pris en compte ici, l'appelant n'ecrit rien."""
        maintenant = time.monotonic()
        with self._verrou:
            if self._fil is not None and not self._fil.is_alive() and not self._arret.is_set():
                self._lancer()   # fil mort par accident : ce qui attend serait garde sans jamais etre ecrit
            if maintenant - self._debut >= self._fenetre_sec:
                self._ouvrir_fenetre(maintenant)
            premier = compte_id is not None and compte_id not in self._comptes
            if premier:
                self._comptes.add(compte_id)
            if not self._limite.retry_after(ip, "connexion", now=maintenant):
                self._limite.fail(ip, "connexion", now=maintenant)
                return True
            if premier and compte_id not in self._details:
                self._details[compte_id] = {"actor": acteur, "action": action, "ip": ip, "status": status,
                                            "detail": detail, "ts": utcnow()}
                return False
            if not self._total:
                self._total_debut = self._debut
            self._total[action] += 1
            self._total_dernier = maintenant
            return False

    def ecrire_en_attente(self, *, fin: bool = False) -> bool:
        """Ecrit les details en attente, puis le total si sa fenetre est finie (ou a l'arret). Rien n'est retire avant d'etre
        ecrit, au journal ou en file : faux si la base a refuse, tout est garde pour le passage suivant. Un seul appelant a la fois (le fil)."""
        while details := self._premiers_details():
            if not self._ecrire(list(details.values())):
                return False
            with self._verrou:
                for compte_id in details:
                    del self._details[compte_id]
        maintenant = time.monotonic()
        with self._verrou:
            total, debut = Counter(self._total), self._total_debut
            fin_fenetre = max(min(maintenant, debut + self._fenetre_sec), self._total_dernier)
        if not total or not (fin or maintenant >= debut + self._fenetre_sec):
            return True
        if not self._ecrire([{"actor": "systeme", "action": self._action_total, "status": 429,
                              "target": f"nombre={total.total()} fenetre_s={max(1, math.ceil(fin_fenetre - debut))}",  # `detail` ne part pas au SIEM
                              "detail": " ".join(f"{action}={n}" for action, n in sorted(total.items())),
                              "ts": utcnow()}]):   # datee avant d'ecrire : une coupure a la validation ne la double pas
            return False
        with self._verrou:
            self._total -= total
            self._total_debut = fin_fenetre   # echecs comptes pendant l'ecriture : total suivant
        return True

    def _premiers_details(self) -> dict[int, dict]:
        with self._verrou:
            return dict(list(self._details.items())[:_LOT])

    @staticmethod
    def _ecrire(entrees: list[dict]) -> bool:
        try:
            ecrire_ou_ranger(engine_annexe, *({champ: entree.get(champ) for champ in CHAMPS} for entree in entrees))
            return True
        except Exception as exc:  # noqa: BLE001  (base indisponible : nouvel essai au passage suivant)
            journal_securise.erreur(log, "Echecs de connexion en attente d'ecriture (%s)", type(exc).__name__, exc=exc)
            return False

    def _boucle(self) -> None:
        attente = _RYTHME_SEC
        while not self._arret.wait(attente):
            attente = _RYTHME_SEC if self.ecrire_en_attente() else _REPRISE_SEC
        self.ecrire_en_attente(fin=True)

    def demarrer(self) -> None:
        self._arret.clear()
        self._lancer()

    def _lancer(self) -> None:
        self._fil = threading.Thread(target=self._boucle, name="echecs-connexion", daemon=True)
        self._fil.start()

    def arreter(self) -> None:
        self._arret.set()
        if self._fil is not None:
            self._fil.join(timeout=_ARRET_MAX_SEC)


def creer_plafond_oubli() -> PlafondEchecs:
    return PlafondEchecs(
        action_total=ACTION_TOTAL_OUBLI,
        plafond_par_ip=entier_env("KIKAN_OUBLI_REFUS_MAX_IP", OUBLI_PLAFOND_PAR_IP, 1, 1000),
        plafond_total=entier_env("KIKAN_OUBLI_REFUS_MAX_TOTAL", OUBLI_PLAFOND_TOTAL, 1, 10000),
        fenetre_sec=entier_env("KIKAN_OUBLI_REFUS_WINDOW_SEC", OUBLI_FENETRE_SEC, 30, 86400),
    )


plafond = PlafondEchecs()
plafond_oubli = creer_plafond_oubli()
