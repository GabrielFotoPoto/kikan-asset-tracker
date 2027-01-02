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

"""Jetons de l'API d'integration : generation, empreinte, authentification, limitation de debit.

Un jeton ("kik_..." ) n'est jamais stocke en clair (empreinte SHA-256, comme un secret a forte entropie) ; il n'ouvre que
l'API /v1, avec des droits et un perimetre limites et une date d'expiration. Il n'est pas un jeton de session : aucun autre
endpoint ne l'accepte.
"""
import hashlib
import hmac
import logging
import secrets
import threading
import time
from collections import defaultdict, deque
from dataclasses import dataclass, field
from datetime import datetime

from fastapi import Depends, Header, HTTPException, Request
from sqlmodel import Session, select

from . import confirmation_regles as regles
from . import nul_v1
from .lectures_regles import DROITS_LECTURES
from . import audit_revues_regles, connecteurs_actions_regles, connecteurs_regles, exploitation_actions_regles
from . import exploitation_regles
from . import comptes_entites_regles, revues_rgpd_actions_regles
from . import suppressions_regles
from .confirmations import DELEGATION_INVALIDE, delegation_valide
from . import jetons_reseau
from .audit import audit, porter_jeton
from .auth import MUTATING, client_ip
from .db import get_session
from .models import Account, ApiDelegation, ApiToken, ApiTokenScope, utcnow
from .docname import jour_local
from .scope import GLOBAL, Scope, compute_scope, expand_scope

PREFIX = "kik_"
DROITS = (
    "assets_lecture", "assets_ecriture", "materiel_correction", "materiel_duplication", "users_lecture", "users_ecriture",
    "tickets_lecture", "tickets_ecriture", "tickets_creation", "tickets_proposition", "tickets_interne", "tickets_suivi_ecriture",
    "tickets_edition", "correctifs_appareils_ecriture", "correctifs_deploiement_ecriture", "correctifs_creation",
    "referentiels_lecture", "postes_demande", "arrivees_ecriture", "users_correction",
    "besoins_lecture", "besoins_ecriture", "besoins_statut", "depart_ecriture",
    "remises_lecture", "remises_ecriture", "documents_lecture", "applications_lecture", "applications_ecriture",
    "parametrage_lecture", "parametrage_ecriture", "parametrage_suppression", "parametrage_fusion",
    "postes_validation", "postes_code_ecriture", "chartes_lecture", "chartes_ecriture",
    "tickets_securite_lecture", "tickets_securite_ecriture", "vm_lecture", "vm_ecriture",
    "correctifs_lecture", "correctifs_ecriture", "edr_lecture", "edr_ecriture", "edr_propositions_lecture",
    "edr_changements_lecture",
) + tuple(sorted(DROITS_LECTURES)) + tuple(sorted(audit_revues_regles.DROITS)) + tuple(sorted(exploitation_regles.DROITS)) \
  + tuple(sorted(connecteurs_regles.DROITS)) + tuple(sorted(exploitation_actions_regles.DROITS)) \
  + tuple(sorted(connecteurs_actions_regles.DROITS)) \
  + tuple(sorted(revues_rgpd_actions_regles.DROITS)) + tuple(sorted(comptes_entites_regles.DROITS)) \
  + tuple(sorted(suppressions_regles.DROITS))
RATE_PER_MIN = 300
MAX_BATCH = 100

_hits: dict[int, deque] = defaultdict(deque)
_lock = threading.Lock()
log = logging.getLogger("kikan.apitoken")


def new_token() -> str:
    return PREFIX + secrets.token_urlsafe(32)


def digest(raw: str) -> str:
    return hashlib.sha256(raw.encode()).hexdigest()


CONFIRMATION_REQUISE = ("confirmation_requise : un jeton assistant n'écrit jamais directement ; simuler une écriture unitaire "
                        "confirmable (fiches, besoins, départs, remises, accès applicatifs, échéances ou paramétrage) avec "
                        "?dry_run=true, puis la personne valide dans Kikan")


@dataclass
class ApiAuth:
    """Jeton authentifie. Pour un jeton assistant : droits et perimetre = intersection du jeton et du compte qui delegue."""
    token: ApiToken
    scope: Scope
    droits: frozenset
    delegation: ApiDelegation | None = None
    account: Account | None = None
    recue_le: datetime = field(default_factory=utcnow)
    ip: str | None = None   # adresse de l'appelant, pour les traces de lecture

    @property
    def assistant(self) -> bool:
        return bool(self.token.confirmation_requise)

    def has(self, droit: str) -> bool:
        return droit in self.droits

    def need(self, droit: str) -> None:
        if not self.has(droit):
            raise HTTPException(403, "Droit insuffisant pour ce jeton")

    def need_un(self, *droits: str) -> None:
        """Comme need, mais satisfait des que l'un des droits donnes est present (route ouverte par l'un OU l'autre)."""
        if not any(self.has(d) for d in droits):
            raise HTTPException(403, "Droit insuffisant pour ce jeton")

    @property
    def systeme(self) -> str:
        """Espace des identifiants externes : celui de la source du jeton ; pour un assistant, propre au compte delegant."""
        if self.assistant and self.account is not None:
            return regles.espace_liens(self.token.source, self.account.id)
        return self.token.source

    @property
    def actor(self) -> str:
        return f"api:{self.token.nom}"


def token_scope(session: Session, token: ApiToken) -> Scope:
    if token.portee_globale:
        return GLOBAL
    return expand_scope(session, {r.entite_id for r in session.exec(select(ApiTokenScope).where(ApiTokenScope.token_id == token.id)).all()})


def _throttle(token_id: int) -> None:
    now = time.monotonic()
    with _lock:
        q = _hits[token_id]
        while q and now - q[0] > 60:
            q.popleft()
        if len(q) >= RATE_PER_MIN:
            raise HTTPException(429, "Trop de requêtes : réessayez dans une minute", headers={"Retry-After": "60"})
        q.append(now)


JETON_INVALIDE = "Jeton d'API invalide, révoqué ou expiré"
# Refus d'adresse traces au plus TRACES_RESEAU_PAR_MINUTE fois par jeton et par minute : un jeton vole rejoue en boucle
# depuis une autre adresse ne remplit pas le journal d'audit. Les refus non traces sont comptes et cites dans la trace
# suivante : l'attaque reste visible. Un e-mail previent l'informatique au premier refus, puis au plus une fois par 24 h
# et par jeton (un refus d'adresse avec le bon secret signale un jeton probablement vole).
TRACES_RESEAU_PAR_MINUTE = 10
ALERTE_RESEAU_INTERVALLE_S = 24 * 3600
_traces_reseau: dict[int, deque] = defaultdict(deque)
_refus_non_traces: dict[int, int] = defaultdict(int)
_alertes_reseau: dict[int, float] = {}


def _tracer_refus_reseau(token: ApiToken, ip: str) -> None:
    now = time.monotonic()
    with _lock:
        q = _traces_reseau[token.id]
        while q and now - q[0] > 60:
            q.popleft()
        if len(q) >= TRACES_RESEAU_PAR_MINUTE:
            _refus_non_traces[token.id] += 1
            return
        q.append(now)
        non_traces = _refus_non_traces.pop(token.id, 0)
        derniere_alerte = _alertes_reseau.get(token.id)
        alerter = derniere_alerte is None or now - derniere_alerte >= ALERTE_RESEAU_INTERVALLE_S
        if alerter:
            _alertes_reseau[token.id] = now
    detail = f"hebergement {token.hebergement}, adresse hors liste"
    if non_traces:
        detail += f", {non_traces} refus non trace(s) depuis la trace precedente (plafond {TRACES_RESEAU_PAR_MINUTE} par minute)"
    audit(f"api:{token.nom}", "jeton_api_adresse_refusee", target=str(token.id), status=401, ip=ip, detail=detail)
    if alerter:   # hors de la requete : un serveur de messagerie lent ne retarde pas le 401
        threading.Thread(target=alerter_refus_reseau, args=(token.id, token.nom), daemon=True).start()


def alerter_refus_reseau(token_id: int, nom: str) -> bool:
    """E-mail a l'informatique (comptes informatique et adresse de liste), sans l'adresse vue (elle est dans le journal)."""
    from . import mailer
    from .db import engine_annexe   # import tardif : la configuration (secret) n'est pas exigee par les tests unitaires
    from .i18n import tr
    from .langue import LANGUE_DEFAUT, langue_instance
    from .reminders import report_recipients
    try:
        with Session(engine_annexe) as session:
            cfg = mailer.load_config(session)
            destinataires = report_recipients(session, cfg) if cfg.actif and cfg.pret else []
            langue = langue_instance(session) if destinataires else LANGUE_DEFAUT
        if not destinataires:
            return False
        sujet = tr("mails_securite.jeton_adresse_refusee.sujet", langue)
        corps = tr("mails_securite.jeton_adresse_refusee.corps", langue, echappement=mailer.echapper_parametre,
                   nom=nom, token_id=token_id)
        for adresse in destinataires:
            mailer.send(cfg, [adresse], sujet, corps)
        return True
    except Exception as exc:  # noqa: BLE001  (une alerte en echec ne change pas le refus, deja trace)
        log.warning("Alerte de jeton hors liste non envoyee : %s", type(exc).__name__)
        return False


def _refuser_hors_reseau(request: Request, token: ApiToken) -> None:
    """Jeton lie a des adresses (local, ou externe avec une liste) : refuse hors liste, avec la MEME reponse qu'un jeton
    invalide (rien ne dit a l'appelant que le jeton est bon). Adresse = auth.client_ip : X-Real-IP pose par le nginx de
    Kikan, accepte seulement d'un proxy de confiance (jamais X-Forwarded-For ni un en-tete du client)."""
    ip = client_ip(request)
    if not jetons_reseau.acces_reseau_autorise(token.hebergement, token.ips_autorisees, ip):
        _tracer_refus_reseau(token, ip)
        raise HTTPException(401, JETON_INVALIDE)


def _refuser_ecriture_directe(request: Request) -> None:
    """Jeton assistant : seules passent la simulation d'une ecriture confirmable et la demande d'ajout de poste. Toute autre
    ecriture /v1, presente ou future, est refusee ici (refus par defaut, sans dependre de chaque route)."""
    if request.method not in MUTATING:
        return
    cle = (request.method, getattr(request.scope.get("route"), "path", None))
    if cle in regles.SANS_CONFIRMATION or cle in regles.LECTURES_PAR_POST:
        return
    if cle in regles.CONFIRMABLES and regles.est_vrai(request.query_params.get("dry_run")):
        return
    raise HTTPException(403, CONFIRMATION_REQUISE)


def api_auth(request: Request, session: Session = Depends(get_session),
             x_kikan_delegation: str | None = Header(
                 default=None, alias="X-Kikan-Delegation",
                 description="Jeton assistant seulement : delegation emise par Kikan pour la conversation (kdg_...)")) -> ApiAuth:
    header = request.headers.get("authorization", "")
    raw = header[7:].strip() if header.lower().startswith("bearer ") else ""
    if not raw.startswith(PREFIX):
        raise HTTPException(401, "Jeton d'API requis")
    empreinte = digest(raw)
    token = session.exec(select(ApiToken).where(ApiToken.token_hash == empreinte)).first()
    # Recherche indexee par empreinte SHA-256 en base, puis verification en temps constant (hygiene).
    if (token is None or not hmac.compare_digest(token.token_hash, empreinte)
            or not token.actif or token.expire_le < jour_local()):
        raise HTTPException(401, JETON_INVALIDE)
    if (request.method, getattr(request.scope.get("route"), "path", None)) not in regles.LECTURES_PAR_POST:   # une recherche est une lecture
        porter_jeton(token.id)
    _refuser_hors_reseau(request, token)
    _throttle(token.id)
    token.derniere_utilisation = datetime.utcnow()
    token.utilisations += 1
    session.add(token)
    session.commit()
    if not token.confirmation_requise:
        nul_v1.refuser_nul(request)
        return ApiAuth(token, token_scope(session, token), regles.droits_outil_effectifs(token.droits), ip=client_ip(request))
    trouvee = delegation_valide(session, token, x_kikan_delegation)
    if trouvee is None:
        raise HTTPException(401, DELEGATION_INVALIDE)
    _refuser_ecriture_directe(request)
    nul_v1.refuser_nul(request)
    delegation, account = trouvee
    droits = regles.droits_effectifs(token.droits, getattr(account.role, "value", account.role), token.roles_delegants)
    portee = regles.intersection_portee(token_scope(session, token), compute_scope(session, account))
    return ApiAuth(token, portee, droits, delegation, account, ip=client_ip(request))
