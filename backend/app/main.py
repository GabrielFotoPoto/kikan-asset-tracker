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

import logging
import os
import threading
import time
from contextlib import asynccontextmanager

import anyio.to_thread
from fastapi import FastAPI, Request, Response
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.utils import is_body_allowed_for_status_code
from sqlalchemy.exc import DBAPIError, IntegrityError, TimeoutError as PoolTimeoutError
from sqlmodel import Session
from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException as StarletteHTTPException

from .audit import audit, ouvrir_porteur_jeton
from .audit_attente import versement as versement_audit
from .auth import IS_PROD, MUTATING, SCOPE_REFUS_PORTAIL, SCOPE_TRACE_EN_FILE, LoginLimiter, actor_from_request, client_ip, ensure_bootstrap_account
from .config import settings
from .db import PLACES_REQUETES, engine, init_db
from . import auth as auth_mod, conflit_concurrence, echecs_connexion, horloge, journal_securise, nul_v1, proxies_confiance, reminders, siem, signing, trace_export, webhooks
from .depot_verrou import depot_unique
from .filestore import StorageError, sync_pending
from .limite_corps import LimiteCorpsMiddleware
from .charte import MESSAGE_SATURATION, RETRY_AFTER_S, ServiceSature
from .codes_erreurs import code_pour_message
from .audit_revues_regles import RECHERCHE_LIGNES_V1
from .connecteurs_actions_regles import APERCUS_GLPI_V1
from .lectures_regles import RECHERCHE_V1
from .erreurs_validation_v1 import assainir_loc
from .recherche_erreurs import detail_recherche
from .routers import (
    accueil,
    apropos,
    applications,
    assets,
    assets_duplication,
    assignments,
    audit_log,
    auth,
    backup_admin,
    besoins,
    branding,
    certfr_veille,
    correctifs as correctifs_router,
    correctifs_appareils,
    confirmations,
    edr,
    edr_changements,
    edr_propositions,
    entites,
    fuites_fournisseurs,
    import_data,
    integrations,
    glpi_admin,
    api_v1,
    ldap_admin,
    lifecycle,
    mail_admin,
    parametres,
    parametres_durees,
    parcours,
    policies,
    postes,
    vm,
    portail,
    previsions,
    renouvellements,
    reports,
    sso,
    revue_periode,
    revues,
    rgpd,
    arrivee,
    palette,
    stats,
    storage_admin,
    tickets as tickets_router,
    user_apps,
    users,
    webhooks_api,
)


log = logging.getLogger("kikan.main")

# Recherches envoyees en POST pour garder le terme hors de l'adresse : des lectures, hors de la trace generale des ecritures comme un GET (les lectures /v1 tracent elles-memes).
LECTURES_PAR_POST = (revues.LECTURES_PAR_POST | tickets_router.LECTURES_PAR_POST | glpi_admin.LECTURES_PAR_POST
                     | {RECHERCHE_V1, RECHERCHE_LIGNES_V1, "/palette"} | set(APERCUS_GLPI_V1))


def _sync_storage_in_background() -> None:
    """Au demarrage : depose les PDF restes dans le tampon local (partage indisponible auparavant). Si un depot est deja en
    cours (ecran, API /v1 ou autre processus), passe son tour : le depot en cours les reprendra."""
    try:
        with depot_unique() as seul:
            if not seul:
                log.info("Depot deja en cours : reprise des depots en attente laissee au depot en cours")
                return
            with Session(engine) as session:
                result = sync_pending(session)
        if result["pending"]:
            log.warning("Depots en attente : %d, deposes : %d, echecs : %d",
                        result["pending"], result["synced"], result["failed"])
    except Exception as exc:  # noqa: BLE001
        journal_securise.erreur(log, "Synchronisation du stockage impossible au demarrage (%s)", type(exc).__name__, exc=exc)


@asynccontextmanager
async def lifespan(app: FastAPI):
    signing.verifier_secret_demarrage()  # refus au demarrage si le secret de scellement est absent ou invalide
    # Fils d'execution des routes synchrones : toujours plus que de requetes servies avec une session (db.get_session), pour
    # que les routes sans base et les fins de requete trouvent un fil meme quand toutes les places sont prises.
    limiteur = anyio.to_thread.current_default_thread_limiter()
    limiteur.total_tokens = max(limiteur.total_tokens, PLACES_REQUETES + 10)
    init_db()
    ensure_bootstrap_account()
    signing.etat_chaine()  # une chaine de scellement invalide est signalee des le demarrage (jamais bloquant)
    proxies_confiance.signaler_au_demarrage(auth_mod._TRUSTED_PROXIES)  # confiance X-Real-IP trop large : avertie
    versement_audit.demarrer()
    echecs_connexion.plafond.demarrer()
    echecs_connexion.plafond_oubli.demarrer()
    siem.demarrer()
    horloge.demarrer()
    webhooks.demarrer()
    threading.Thread(target=_sync_storage_in_background, daemon=True).start()
    if os.environ.get("KIKAN_SCHEDULER", "1") != "0":
        reminders.start_scheduler()
    yield
    echecs_connexion.plafond.arreter()  # avant le SIEM : le dernier total est au journal quand il s'arrete
    echecs_connexion.plafond_oubli.arreter()  # avant le SIEM : le dernier total est au journal quand il s'arrete
    versement_audit.arreter()
    siem.arreter()
    horloge.arreter()
    webhooks.arreter()


if not IS_PROD:
    log.warning("KIKAN_ENV=development : mode de developpement (cle de session generee si absente, documentation de "
                "l'API exposee). Ne pas utiliser en exploitation : KIKAN_ENV=production.")

# En production, la documentation interactive n'est pas exposee.
_docs = {"docs_url": None, "redoc_url": None, "openapi_url": None} if IS_PROD else {}
VERSION = os.environ.get("KIKAN_VERSION", "dev").lstrip("v")
app = FastAPI(title=f"{settings.app_name} API", version=VERSION, lifespan=lifespan, **_docs)

# CORS : le front passe par Nginx (meme origine), donc inutile en usage normal.
# En production, aucune origine n'est autorisee par defaut ; en developpement, localhost est permis si non defini. Jamais "*".
DEV_CORS_ORIGINS = "http://localhost:3000,https://localhost:3443"


def origines_cors(env_val: str | None = None, *, is_prod: bool = IS_PROD) -> list[str]:
    brut = os.environ.get("KIKAN_CORS_ORIGINS") if env_val is None else env_val
    if brut is None or not brut.strip():
        brut = "" if is_prod else DEV_CORS_ORIGINS
    return [o.strip() for o in brut.split(",") if o.strip() and o.strip() != "*"]


_origins = origines_cors()
app.add_middleware(
    CORSMiddleware,
    allow_origins=_origins,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
    allow_headers=["Authorization", "Content-Type", "X-Kikan-Request"],
    expose_headers=["X-Total-Count"],  # total des listes /v1 paginees (comptes, jetons), lisible par un client autorise
)


def _filtrer_erreurs_validation(erreurs) -> list:
    """Retire 'input' et 'url' de chaque erreur Pydantic pour ne jamais refleter un mot de passe, secret ou donnee personnelle."""
    return [
        {k: v for k, v in err.items() if k not in ("input", "url")} if isinstance(err, dict) else err
        for err in erreurs
    ]


@app.exception_handler(RequestValidationError)
async def validation_handler(request: Request, exc: RequestValidationError):
    route = getattr(request.scope.get("route"), "path", None)
    if route in (RECHERCHE_V1, RECHERCHE_LIGNES_V1):
        # Le contenu d'une recherche invalide peut aussi être nominatif : jamais la valeur envoyee,
        # ni un nom de champ choisi par le client. Seul un champ declare du modele est designe.
        return JSONResponse(status_code=422, content={"detail": detail_recherche(route, exc.errors())})
    erreurs = _filtrer_erreurs_validation(exc.errors())
    if _est_v1(request.url.path):
        erreurs = assainir_loc(request.scope.get("route"), erreurs)   # jamais une cle choisie par le client
    return JSONResponse(status_code=422, content={"detail": jsonable_encoder(erreurs)})


def _reponse_erreur(request: Request | None, status_code: int, detail, headers: dict | None = None) -> JSONResponse:
    """Reponse d'erreur JSON : ajoute le code stable hors /v1 si le message est enregistre.
    Le detail francais reste inchange ; /v1 ne recoit jamais de champ code (contrat v1)."""
    contenu: dict = {"detail": detail}
    chemin = getattr(getattr(request, "url", None), "path", "") or ""
    if not _est_v1(chemin) and isinstance(detail, str):
        code = code_pour_message(detail)
        if code is not None:
            contenu["code"] = code
    return JSONResponse(status_code=status_code, content=contenu, headers=headers)


@app.exception_handler(StarletteHTTPException)
async def http_exception_handler(request: Request, exc: StarletteHTTPException):
    headers = getattr(exc, "headers", None)
    if not is_body_allowed_for_status_code(exc.status_code):
        return Response(status_code=exc.status_code, headers=headers)
    return _reponse_erreur(request, exc.status_code, exc.detail, headers=headers)


@app.exception_handler(StorageError)
async def storage_error_handler(request: Request, exc: StorageError):
    return _reponse_erreur(request, 503, str(exc))


@app.exception_handler(signing.ErreurCleScellement)
async def erreur_cle_scellement_handler(request: Request, exc: signing.ErreurCleScellement):
    return _reponse_erreur(request, 503, str(exc))


# Pool de connexions a la base epuise pendant KIKAN_DB_POOL_TIMEOUT secondes : surcharge passagere, pas une erreur du
# serveur. Un 503 avec Retry-After dit au client (integration, assistant) de reessayer plus tard au lieu d'un 500 opaque.
SURCHARGE_RETRY_AFTER_SEC = 5


@app.exception_handler(PoolTimeoutError)
async def pool_timeout_handler(request: Request, exc: PoolTimeoutError):
    # Gabarit de la route, jamais le chemin reel (un identifiant externe peut y etre nominatif).
    log.warning("Pool de connexions a la base epuise : 503 renvoye (%s %s)", request.method,
                getattr(request.scope.get("route"), "path", "route inconnue"))
    return _reponse_erreur(request, 503, "Service momentanément surchargé : réessayez dans quelques secondes",
                           headers={"Retry-After": str(SURCHARGE_RETRY_AFTER_SEC)})


# PDFium occupe (places de traitement ou verrou de rendu) : meme reponse que la surcharge, jamais un refus de fichier (400, 422)
# ni un 500 opaque, sur toutes les routes (depot de charte ecran et /v1, aperçus, pages de charte, texte).
@app.exception_handler(ServiceSature)
async def service_sature_handler(request: Request, exc: ServiceSature):
    log.warning("PDFium occupe : 503 renvoye (%s)", getattr(getattr(request, "scope", {}).get("route"), "path", "route inconnue"))
    return _reponse_erreur(request, 503, MESSAGE_SATURATION, headers={"Retry-After": RETRY_AFTER_S})


@app.exception_handler(IntegrityError)
async def integrity_error_handler(request: Request, exc: IntegrityError):
    """Filet de securite : deux requetes simultanees peuvent passer le controle applicatif ; l'index unique de la base
    tranche alors, et la perdante recoit un 409 clair au lieu d'une erreur 500. Les autres violations restent des erreurs."""
    if getattr(exc.orig, "pgcode", None) == "23505":
        return _reponse_erreur(request, 409, "Cette valeur est déjà utilisée (un autre enregistrement vient de la prendre)")
    raise exc


@app.exception_handler(DBAPIError)
async def conflit_concurrence_handler(request: Request, exc: DBAPIError):
    """Interblocage ou echec de serialisation : 409 avec un code stable, sur /v1 aussi (seule exception a « pas de code sur
    /v1 »). Toute autre erreur de base reste une erreur."""
    if not conflit_concurrence.est_conflit(exc):
        raise exc
    log.warning("Ecritures simultanees (SQLSTATE %s) : 409 renvoye (%s %s)", exc.orig.pgcode, request.method,
                getattr(request.scope.get("route"), "path", "route inconnue"))
    return JSONResponse(status_code=409, content={"detail": conflit_concurrence.MESSAGE, "code": conflit_concurrence.CODE})


@app.exception_handler(ValueError)
async def caractere_nul_handler(request: Request, exc: ValueError):
    """/v1 : un NUL qui atteint la base est une saisie refusee (422), pas une erreur du serveur. Le reste est inchange."""
    if _est_v1(request.url.path) and nul_v1.est_refus_nul(exc):
        return _reponse_erreur(request, 422, nul_v1.REFUS)
    raise exc


# Les refus (401/403) sont journalises, mais plafonnes pour que des requetes en boucle ne remplissent pas la table
# d'audit. Le plafond est par couple (adresse IP, appelant) et non par adresse seule : sinon des requetes anonymes
# (401) en rafale, ou derriere le meme proxy, epuiseraient le budget et masqueraient les refus (403) d'un compte
# authentifie qui sonde ses droits. Les ecritures authentifiees restent toujours journalisees.
_denied = LoginLimiter(max_per_account=60, max_per_ip=10**9, window=60)


def _denial_loggable(ip: str, actor: str) -> bool:
    if _denied.retry_after(ip, actor):
        return False
    _denied.fail(ip, actor)
    return True


def _est_v1(path: str) -> bool:
    """Chemin /v1, y compris ecrit avec plusieurs barres en tete (//v1/...) : la route ne correspond pas (404), mais le
    chemin porte quand meme un identifiant externe qui ne doit pas aller au journal."""
    chemin = path.lstrip("/")
    return chemin == "v1" or chemin.startswith("v1/")


def gabarit_v1(path: str, methode: str | None = None) -> str:
    """Gabarit de la route /v1 qui correspond a `path` (/v1/users/{id_externe}), de preference pour la meme methode HTTP
    (PUT /v1/tickets/{id_externe}, GET /v1/tickets/{reference}) ; un chemin sans route, sans son detail."""
    chemin = "/" + path.lstrip("/")
    meme_chemin = [route for route in api_v1.router.routes if route.path_regex.match(chemin)]
    for route in meme_chemin:
        if methode is None or methode in (getattr(route, "methods", None) or ()):
            return route.path
    return meme_chemin[0].path if meme_chemin else "/v1/{chemin inconnu}"


def chemin_journalise(request: Request) -> str:
    """Chemin ecrit au journal d'audit. /v1 : le gabarit de la route, jamais le chemin reel, ou un identifiant externe peut
    etre nominatif (adresse e-mail...) alors que le journal est conserve longtemps."""
    path = request.url.path
    if not _est_v1(path):
        return path
    return getattr(request.scope.get("route"), "path", None) or gabarit_v1(path, request.method)


class _JournalAccesSansRequete(logging.Filter):
    """Journal d'acces d'uvicorn (sortie du conteneur) : jamais la chaine de requete (retour SSO, recherche), et chemin /v1
    remplace par son gabarit. Arguments d'uvicorn : (client, methode, chemin, version HTTP, statut)."""

    def filter(self, record: logging.LogRecord) -> bool:
        args = record.args
        if isinstance(args, tuple) and len(args) == 5 and isinstance(args[2], str):
            chemin = args[2].split("?", 1)[0]
            record.args = (*args[:2], gabarit_v1(chemin, args[1]) if _est_v1(chemin) else chemin, *args[3:])
        return True


logging.getLogger("uvicorn.access").addFilter(_JournalAccesSansRequete())


def _action_refus_oubli(status_code: int) -> str:
    """Action bornee comptee pour les refus sur POST /auth/forgot (jamais le chemin recu)."""
    if status_code in (422, 429):
        return f"refus_{status_code}"
    return f"refus_{status_code // 100}xx" if 300 <= status_code < 600 else "refus_autre"


@app.middleware("http")
async def audit_and_headers(request: Request, call_next):
    trace_export.debut_requete.set(time.monotonic())
    ouvrir_porteur_jeton(request.method in MUTATING)
    response = await call_next(request)
    path = chemin_journalise(request)
    # Journal : toute ecriture, et tout refus d'acces (401/403, et le 404 du portail salarie : SCOPE_REFUS_PORTAIL). Jamais de
    # corps de requete (mots de passe, donnees personnelles). Les connexions sont journalisees dans /auth/login.
    denied = response.status_code in (401, 403) or bool(request.scope.get(SCOPE_REFUS_PORTAIL))
    lecture_par_post = getattr(request.scope.get("route"), "path", None) in LECTURES_PAR_POST  # recherche : une lecture, comme un GET
    if request.method in MUTATING and path.rstrip("/") == "/auth/forgot" and response.status_code >= 300:
        if echecs_connexion.plafond_oubli.a_detailler(
            actor_from_request(request), _action_refus_oubli(response.status_code),
            ip=client_ip(request), status=response.status_code,
        ):
            await run_in_threadpool(
                audit, actor_from_request(request), f"{request.method} {path}",
                status=response.status_code, ip=client_ip(request), sans_attendre=bool(request.scope.get(SCOPE_TRACE_EN_FILE)),
            )
    elif path != "/health" and path != "/auth/login" and (
        (request.method in MUTATING and not denied and not lecture_par_post) or (denied and _denial_loggable(client_ip(request), actor_from_request(request)))
    ):
        await run_in_threadpool(
            audit, actor_from_request(request), f"{request.method} {path}",
            status=response.status_code, ip=client_ip(request), sans_attendre=bool(request.scope.get(SCOPE_TRACE_EN_FILE)),
        )
    # Defense en profondeur hors nginx (port 8080 ou proxy tiers) : ne pas ecraser un Cache-Control pose volontairement.
    response.headers.setdefault("Cache-Control", "no-store")
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    return response


# Middleware le plus externe : rejette un corps trop volumineux avant toute lecture complete ou ecriture temporaire.
app.add_middleware(LimiteCorpsMiddleware)


@app.get("/health", tags=["meta"])
def health():
    return {"status": "ok", "app": settings.app_name, "version": VERSION}


app.include_router(auth.router)
app.include_router(entites.router)
app.include_router(policies.router)
app.include_router(parametres.router)
app.include_router(parametres_durees.router)
app.include_router(postes.router)
app.include_router(postes.router_lecture)
app.include_router(postes.router_demandes)
app.include_router(sso.router)
app.include_router(users.router)
app.include_router(assets.router)
app.include_router(assets_duplication.router)
app.include_router(applications.router)
app.include_router(vm.router)
app.include_router(edr.router)
app.include_router(edr_changements.router)
app.include_router(assignments.router)
app.include_router(import_data.router)
app.include_router(lifecycle.router)
app.include_router(reports.router)
app.include_router(rgpd.router)
app.include_router(rgpd.router_etat)
app.include_router(revues.router)
app.include_router(revues.router_recherche)
app.include_router(revue_periode.router)
app.include_router(user_apps.router)
app.include_router(accueil.router)
app.include_router(stats.router)
app.include_router(palette.router)
app.include_router(arrivee.router)
app.include_router(parcours.router)
app.include_router(branding.router)
app.include_router(previsions.router)
app.include_router(renouvellements.router)
app.include_router(apropos.router)
app.include_router(audit_log.router)
app.include_router(storage_admin.router)
app.include_router(mail_admin.router)
app.include_router(besoins.router)
app.include_router(backup_admin.router)
app.include_router(integrations.router)
app.include_router(glpi_admin.router)
app.include_router(api_v1.router)
app.include_router(confirmations.router)
app.include_router(tickets_router.router)
app.include_router(portail.router)
app.include_router(certfr_veille.router)
app.include_router(correctifs_router.router)
app.include_router(correctifs_appareils.router)
app.include_router(edr_propositions.router)
app.include_router(fuites_fournisseurs.router)
app.include_router(ldap_admin.router)
app.include_router(webhooks_api.router)
