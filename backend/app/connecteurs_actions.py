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

"""Actions /v1 de l'import et des connecteurs sous confirmation prouvee (lot 1g, partie 2) : import d'un fichier et son
annulation, reglages, test, import et export GLPI, tests de l'annuaire LDAP et de la configuration Microsoft 365, envoi
d'un evenement de test aux webhooks.

preparer() : simulation sans effet. L'import d'un fichier est simule comme a l'ecran (rien n'est valide). Les apercus
d'import et d'export GLPI lisent GLPI, comme l'ecran, pour montrer la situation des elements choisis : c'est la seule
connexion sortante avant le clic, en lecture seule. Les essais de connexion (GLPI, LDAP, Microsoft 365) ne se connectent
qu'au clic. executer() : au clic, la situation est relue sous verrou et comparee a la simulation ; les ecritures en base se
font dans le point de sauvegarde de la confirmation (annule si le resultat differe), les essais et la relecture de GLPI
avant toute action externe, les synchronisations GLPI juste apres le clic (executer_tache), comme l'ecran qui les valide
lui-meme. Jamais de secret, de serveur, de DN, de tenant ni de texte d'erreur dans ce qui est renvoye ou trace.
"""
import base64
import binascii
import logging
import threading
import time

from fastapi import HTTPException
from sqlalchemy import text
from sqlmodel import Session, select

from . import arrivees, glpi, import_undo, journal_securise, ldap_auth, ordre_verrous, purge, sso
from . import connecteurs_actions_regles as regles
from .audit import ATTENTE_LOT_SEC, audit, sceller, trace
from .confirmation_regles import empreinte_etat
from .db import engine
from .exploitation_actions import ActionEchouee
from .models import Account, ImportLot, Setting
from .parametrage_regles import refus_admin
from .resultats import CREE, INCHANGE, MODIFIE, SUPPRIME
from .routers import glpi_admin, import_data, sso as sso_ui, webhooks_api
from .routers.webhooks_api import ENVOI_DESACTIVE, UN_TEST_PAR_MINUTE
from .depot_verrou import VERROU_SYNCHRO_GLPI, verrou_unique   # meme verrou que l'ecran GLPI

log = logging.getLogger("kikan.connecteurs_actions")
VERROU = 4_100_811
# Apercus GLPI sans confirmation : chaque appel lit GLPI. Un assistant qui boucle ne fait qu'une lecture de GLPI par sens
# et par periode : la reponse minimisee est gardee APERCU_DUREE secondes (l'ecran, lui, lit toujours GLPI).
APERCU_DUREE = 30
_apercus: dict[str, tuple[float, dict]] = {}
_apercus_verrou = threading.Lock()
GLPI_INJOIGNABLE = "GLPI inactif, mal réglé ou injoignable : vérifiez le connecteur à l'écran"
FICHIER_REFUSE = "Fichier refusé : format illisible ou colonnes obligatoires absentes (voir GET /v1/import/specs)"


def _verifier(profil: str, scope) -> None:
    refus = refus_admin(profil, portee_globale=bool(scope.globale))
    if refus:
        raise arrivees.RefusDeRole(*refus)


def _verrouiller(session: Session, genre: str) -> None:
    """Verrou des actions /v1, puis, pour les reglages GLPI, leurs lignes dans l'ordre ou l'ecran les ecrit (cle
    croissante, ordre des mises a jour de SQLAlchemy) : un enregistrement simultane a l'ecran attend au lieu d'etre ecrase."""
    session.execute(text("SELECT pg_advisory_xact_lock(:cle)"), {"cle": VERROU})
    if genre == regles.GLPI_REGLAGES:
        session.exec(select(Setting).where(Setting.key.in_(regles.CLES_REGLAGES_GLPI))
                     .order_by(Setting.key).with_for_update()).all()


def _statut_refus_ecran(exc: HTTPException) -> int:
    """Conversion neutre des statuts d'une fonction de l'ecran : 400 -> 422, 409 -> 409, autre -> 502."""
    return {400: 422, 409: 409}.get(exc.status_code, 502)


# --- Import d'un fichier ---

def _fichier(contenu: dict) -> bytes:
    try:
        brut = base64.b64decode(contenu.get("fichier") or "", validate=True)
    except (binascii.Error, ValueError) as exc:
        raise arrivees.Refus(422, "fichier : base64 invalide") from exc
    if not brut:
        raise arrivees.Refus(422, "fichier : vide")
    if len(brut) > regles.MAX_IMPORT_OCTETS:
        raise arrivees.Refus(413, f"Fichier trop volumineux par l'API (maximum {regles.MAX_IMPORT_OCTETS // 1024 // 1024} Mo)")
    return brut


def _importer(session: Session, item: dict, scope, account: Account, *, simulation: bool, acteur: str,
              confirme_par: str | None = None, attendu: str | None = None) -> dict:
    if item.get("kind") not in import_data.HANDLERS:
        raise arrivees.Refus(404, "Type d'import inconnu (voir GET /v1/import/specs)")
    try:
        return import_data._importer(item["kind"], _fichier(item), simulation, bool(item.get("strict")), attendu, session,
                                     account, scope, acteur=acteur, confirme_par=confirme_par, commit=simulation)
    except HTTPException as exc:
        if exc.status_code == 413:
            raise arrivees.Refus(413, f"Trop de lignes (maximum {import_data.MAX_IMPORT_ROWS})") from exc
        raise arrivees.Refus(_statut_refus_ecran(exc), FICHIER_REFUSE) from exc


def _preparer_import(session, item, scope, account, acteur) -> dict:
    rapport = _importer(session, item, scope, account, simulation=True, acteur=acteur)
    resume = regles.resume_import(rapport)
    rien = not resume["creees"] or (item.get("strict") and resume["erreurs"])
    apercu = {**resume, "strict": bool(item.get("strict")), "lignes_en_erreur": regles.lignes_en_erreur(rapport),
              "colonnes_ignorees": rapport.get("colonnes_ignorees") or []}
    return {"resultat": INCHANGE if rien else CREE, "id": None, "etat": empreinte_etat(resume), "apercu": apercu,
            "contenu": {"fichier": item["fichier"], "strict": bool(item.get("strict")), **resume}}


def _executer_import(session, contenu, scope, account, acteur) -> dict:
    rapport = _importer(session, contenu, scope, account, simulation=False, acteur=acteur, confirme_par=account.username,
                        attendu=contenu["sha256"])
    return {"resultat": CREE, "id": rapport.get("lot_id") or 0, "etat": empreinte_etat(regles.resume_import(rapport)),
            "traces": [rapport["trace"]]}


# --- Annulation d'un import ---

def _lot(session: Session, lot_id, *, verrou: bool = False) -> ImportLot:
    stmt = select(ImportLot).where(ImportLot.id == int(lot_id or 0))
    lot = session.exec(stmt.with_for_update() if verrou else stmt).first()
    if lot is None:
        raise arrivees.Refus(404, "Import introuvable")
    return lot


def _preparer_annulation(session, item, scope) -> dict:
    lot = _lot(session, item.get("lot_id"))
    plan = import_undo.analyser(session, lot, scope)
    contenu = {"lot_id": lot.id, "kind": lot.kind, "a_supprimer": regles.resume_annulation(plan),
               "deja_absents": plan["deja_absents"]}
    apercu = {**contenu, "statut": lot.statut, "bloquants": plan["bloquants"]}
    resultat = SUPPRIME if plan["annulable"] else INCHANGE
    return {"resultat": resultat, "id": lot.id, "etat": empreinte_etat(plan), "apercu": apercu, "contenu": contenu}


def _executer_annulation(session, contenu, scope, account, acteur) -> dict:
    lot = _lot(session, contenu["lot_id"], verrou=True)
    import_undo.verrouiller(session, lot)   # analyser sous verrou, comme l'ecran
    plan = import_undo.analyser(session, lot, scope)
    if not plan["annulable"]:
        raise arrivees.Refus(409, "situation modifiee")
    salaries = import_undo.verrouiller_tickets(session, lot)   # tickets avant les lignes, comme la purge
    if ordre_verrous.verrouiller_lignes_revue_salaries(session, salaries, sans_attente=True) is None:
        raise arrivees.Refus(409, "situation modifiee")   # ligne Confirmation tenue : jamais d'attente
    resultat = import_undo.annuler(session, lot, account.username, commit=False, acteur=acteur, confirme_par=account.username)
    reponse = {"resultat": SUPPRIME, "id": lot.id, "etat": empreinte_etat(plan),
               "traces": [("import_annule", f"lot/{lot.id}", f"{lot.kind} : {resultat['supprimes']} ligne(s) supprimee(s)")]}
    if resultat["tickets_purges"]:   # PDF des tickets purges : rangement en quarantaine apres le commit, comme l'ecran
        reponse.update(tache_exploitation=regles.IMPORT_ANNULATION, options={})
    return reponse


# --- GLPI ---

def _config_glpi(session: Session) -> dict:
    cfg = glpi.load_config(session)
    return {"url": cfg.url, "verifier_cert": cfg.verifier_cert, **{c: getattr(cfg, c) for c in regles.REGLAGES_GLPI}}


def _situation_reglages_glpi(session, valeurs: dict) -> tuple[dict, dict, list[str]]:
    config = _config_glpi(session)
    nouveaux, champs = regles.nouveaux_reglages_glpi({c: config[c] for c in regles.REGLAGES_GLPI}, valeurs)
    return config, nouveaux, champs


GLPI_URL_REQUISE = "L'adresse du serveur GLPI est requise pour activer le connecteur"
GLPI_TYPE_CONFLIT = "Un type ne peut pas être à la fois ordinateur et téléphone"
GLPI_TYPE_INVALIDE = "Nom de type invalide"
GLPI_ENTITE_INCONNUE = "Entité Kikan inconnue"
GLPI_CHAMP_INVALIDE = "Correspondance de champ invalide"


def _appliquer_reglages_glpi(session, config: dict, nouveaux: dict) -> None:
    donnees = glpi_admin.GlpiConfigIn(url=config["url"], verifier_cert=config["verifier_cert"], **nouveaux)
    try:
        glpi_admin.appliquer_config(session, donnees, verifier_url=False)
    except HTTPException as exc:
        detail = str(exc.detail)
        if detail == GLPI_URL_REQUISE:
            raise arrivees.Refus(409, GLPI_URL_REQUISE) from exc
        if detail == GLPI_TYPE_CONFLIT:
            raise arrivees.Refus(409, GLPI_TYPE_CONFLIT) from exc
        if detail == GLPI_TYPE_INVALIDE:
            raise arrivees.Refus(409, GLPI_TYPE_INVALIDE) from exc
        if detail == GLPI_ENTITE_INCONNUE:
            raise arrivees.Refus(409, GLPI_ENTITE_INCONNUE) from exc
        if detail == GLPI_CHAMP_INVALIDE:
            raise arrivees.Refus(409, GLPI_CHAMP_INVALIDE) from exc
        raise arrivees.Refus(409, GLPI_INJOIGNABLE) from exc


def _preparer_reglages_glpi(session, item) -> dict:
    config, nouveaux, champs = _situation_reglages_glpi(session, item)
    if champs:
        _appliquer_reglages_glpi(session, config, nouveaux)   # controle seulement : la route annule
    contenu = {"champs_modifies": ", ".join(champs) or None, "valeurs": nouveaux,
               **{c: regles.texte_reglage(nouveaux[c]) for c in regles.REGLAGES_GLPI}}
    apercu = {c: v for c, v in contenu.items() if c != "valeurs"}
    return {"resultat": MODIFIE if champs else INCHANGE, "id": 0, "apercu": apercu, "contenu": contenu,
            "etat": empreinte_etat({"config": config, "nouveaux": nouveaux})}


def _executer_reglages_glpi(session, contenu, acteur, account) -> dict:
    config, nouveaux, champs = _situation_reglages_glpi(session, contenu["valeurs"])
    etat = empreinte_etat({"config": config, "nouveaux": nouveaux})
    _appliquer_reglages_glpi(session, config, nouveaux)
    return {"resultat": MODIFIE, "id": 0, "etat": etat,
            "traces": [("glpi_reglages", None, "champs : " + (", ".join(champs) or "aucun"))]}


def lire_glpi(session: Session):
    """Instantane GLPI (lecture seule) ; refus neutre si GLPI est inactif, mal regle ou injoignable."""
    try:
        return glpi_admin.lire_glpi(session)
    except HTTPException as exc:
        raise arrivees.Refus(_statut_refus_ecran(exc), GLPI_INJOIGNABLE) from exc


def _etats_import(session, selection: dict) -> dict:
    cfg, _, snap = lire_glpi(session)
    propositions = glpi.import_proposals(session, cfg, snap)
    actifs = {a["externe_id"]: a["etat_import"] for a in propositions["actifs"]}
    salaries = {u["externe_id"]: u["etat_import"] for u in propositions["salaries"]}
    return {"actifs": {s["externe_id"]: actifs.get(s["externe_id"], "absent") for s in selection["actifs"]},
            "salaries": {s["externe_id"]: salaries.get(s["externe_id"], "absent") for s in selection["salaries"]}}


def _etats_export(session, selection: dict) -> dict:
    cfg, _, snap = lire_glpi(session)
    voulus = set(selection["user_ids"])
    return {str(u["id"]): [u["etat_export"], *sorted(a["etat_export"] for a in u["actifs"])]
            for u in glpi.export_proposals(session, cfg, snap) if u["id"] in voulus}


def _preparer_synchro(session, genre, item) -> dict:
    if genre == regles.GLPI_IMPORT:
        selection = glpi_admin.ImportIn.model_validate(item).model_dump()
        if not selection["actifs"] and not selection["salaries"]:
            raise arrivees.Refus(422, "Rien n'est sélectionné")
        etats = _etats_import(session, selection)
        contenu = {"actifs": len(selection["actifs"]), "salaries": len(selection["salaries"]),
                   "repartition": regles.repartition([*etats["actifs"].values(), *etats["salaries"].values()])}
    else:
        selection = glpi_admin.ExportIn.model_validate(item).model_dump()
        selection["user_ids"] = list(dict.fromkeys(selection["user_ids"]))
        etats = _etats_export(session, selection)
        contenu = {"salaries": len(selection["user_ids"]),
                   "repartition": regles.repartition([e[0] for e in etats.values()] or ["inconnu"])}
    return {"resultat": MODIFIE, "id": 0, "apercu": dict(contenu), "contenu": {**contenu, "selection": selection},
            "etat": empreinte_etat({"selection": selection, "etats": etats})}


def _executer_synchro(session, genre, contenu) -> dict:
    selection = contenu["selection"]
    try:
        etats = _etats_import(session, selection) if genre == regles.GLPI_IMPORT else _etats_export(session, selection)
    except arrivees.Refus as exc:
        if exc.code == 502:
            raise ActionEchouee() from exc
        raise
    return {"resultat": MODIFIE, "id": 0, "etat": empreinte_etat({"selection": selection, "etats": etats}),
            "tache_exploitation": genre, "options": {"selection": selection}}


# --- Essais de connexion (au clic seulement) ---

def _situation_essai(session, genre) -> dict:
    if genre == regles.GLPI_TEST:
        config = _config_glpi(session)
        if not config["url"]:
            raise arrivees.Refus(409, "Renseignez l'adresse du serveur GLPI à l'écran")
        return {"config": config, "jeton": bool(glpi.user_token())}
    if genre == regles.LDAP_TEST:
        resume = ldap_auth.config_summary()
        if not resume["configure"]:
            raise arrivees.Refus(409, "Configuration de l'annuaire LDAP incomplète : à compléter dans l'environnement")
        return {c: resume[c] for c in ("hosts", "port", "tls", "base_dn", "bind_dn", "ca_bundle")}
    if genre == regles.WEBHOOKS_TEST:
        etat = webhooks_api.etat_expediteur()   # jamais l'URL, son chemin ni le secret
        if etat["etat"] in ("desactive", "configuration_refusee"):
            raise arrivees.Refus(409, ENVOI_DESACTIVE)
        reste = webhooks_api.creneau_test_restant()   # meme limite que l'ecran : un test par minute
        if reste > 0:
            raise arrivees.Refus(429, UN_TEST_PAR_MINUTE, headers=webhooks_api.entete_retry_after(reste))
        return {c: etat[c] for c in ("actif", "etat", "hote", "evenements")}
    if not sso.configured():
        raise arrivees.Refus(409, "Configuration Microsoft 365 incomplète : à compléter dans l'environnement")
    return {"tenant": sso.tenant(), "client": sso.client_id(), "autorite": sso.authority(), "adresse": sso.public_url()}


CONNECTEUR = {regles.GLPI_TEST: "GLPI", regles.LDAP_TEST: "Annuaire LDAP", regles.SSO_TEST: "Microsoft 365",
              regles.WEBHOOKS_TEST: "Webhooks"}


def _essayer(session, genre, account, acteur) -> None:
    """La connexion elle-meme, par la fonction de l'ecran ; tout refus devient un echec neutre."""
    try:
        if genre == regles.GLPI_TEST:
            glpi_admin.test_connection(session, account)
        elif genre == regles.LDAP_TEST:
            ldap_auth.test_connection()
        elif genre == regles.WEBHOOKS_TEST:
            if webhooks_api.tester_webhooks_confirme(account, acteur=acteur)["resultat"] != "ok":
                raise ActionEchouee()
        else:
            sso_ui.admin_test_config()
    except HTTPException as exc:
        raise ActionEchouee() from exc


# --- Entrees de la brique ---

def preparer(session: Session, genre: str, item: dict, scope, *, profil: str, account: Account | None,
             acteur: str) -> dict:
    """Simulation : resultat, contenu de la carte, apercu pour l'assistant et empreinte de la situation."""
    _verifier(profil, scope)
    if genre == regles.IMPORT_FICHIER:
        return _preparer_import(session, item, scope, account, acteur)
    if genre == regles.IMPORT_ANNULATION:
        return _preparer_annulation(session, item, scope)
    if genre == regles.GLPI_REGLAGES:
        return _preparer_reglages_glpi(session, item)
    if genre in regles.DIFFEREES:
        return _preparer_synchro(session, genre, item)
    situation = _situation_essai(session, genre)
    contenu = {"connecteur": CONNECTEUR[genre]}
    return {"resultat": MODIFIE, "id": 0, "apercu": dict(contenu), "contenu": contenu, "etat": empreinte_etat(situation)}


def executer(session: Session, genre: str, contenu: dict, scope, *, profil: str, account: Account, acteur: str,
             etat_attendu: str | None) -> dict:
    """Au clic. Ecritures en base : comparees apres coup par la confirmation (point de sauvegarde annule si la situation
    differe). Essais et synchronisations GLPI : situation comparee AVANT toute connexion ou ecriture externe."""
    _verifier(profil, scope)
    _verrouiller(session, genre)
    if genre == regles.IMPORT_FICHIER:
        return _executer_import(session, contenu, scope, account, acteur)
    if genre == regles.IMPORT_ANNULATION:
        return _executer_annulation(session, contenu, scope, account, acteur)
    if genre == regles.GLPI_REGLAGES:
        return _executer_reglages_glpi(session, contenu, acteur, account)
    if genre in regles.DIFFEREES:
        resultat = _executer_synchro(session, genre, contenu)
        if resultat["etat"] != etat_attendu:
            raise arrivees.Refus(409, "situation modifiee")
        return resultat
    etat = empreinte_etat(_situation_essai(session, genre))
    if etat != etat_attendu:
        raise arrivees.Refus(409, "situation modifiee")
    _essayer(session, genre, account, acteur)
    return {"resultat": MODIFIE, "id": 0, "etat": etat, "traces": [(f"api_{genre}_reussi", f"connecteurs/{genre}", None)]}


def executer_tache(genre: str, options: dict, acteur: str, valide_par: str) -> None:
    """Apres le clic, hors de la requete et avec ses propres transactions (comme l'ecran) : synchronisation GLPI, ou
    rangement en quarantaine des PDF des tickets purges par une annulation d'import."""
    try:
        if genre in regles.DIFFEREES:
            with verrou_unique(VERROU_SYNCHRO_GLPI) as seule:
                detail = _synchroniser(genre, options, valide_par, acteur) if seule else regles.SYNCHRO_EN_COURS
        else:
            with Session(engine) as session:
                detail = "deplaces={deplaces}, en_attente={en_attente}".format(**purge.deplacer_en_attente(session, acteur))
    except Exception as exc:  # noqa: BLE001  (la tache ne doit pas tomber en silence ; aucun detail technique dans la trace)
        journal_securise.erreur(log, "Action de connecteur %s en echec (%s)", genre, type(exc).__name__, exc=exc)
        detail = "echec"
    audit(acteur, f"api_{genre}_termine", target=f"connecteurs/{genre}", confirme_par=valide_par, detail=detail)


def _synchroniser(genre: str, options: dict, valide_par: str, acteur: str) -> str:
    """Synchronisation GLPI validee par un clic, une seule a la fois (comme l'ecran, elle valide ses transactions)."""
    with Session(engine) as session:
        if genre == regles.GLPI_IMPORT:
            cfg, _, snap = glpi_admin.lire_glpi(session)
            selection = options["selection"]
            outcome = glpi.import_apply(
                session, cfg, snap, selection["actifs"], selection["salaries"],
                avant_commit=lambda o: sceller(
                    session, [trace(acteur, "glpi_import", confirme_par=valide_par, detail=regles.bilan(o))],
                    attente_sec=ATTENTE_LOT_SEC))
            glpi_admin._run(session, "import", valide_par, outcome)
            return regles.bilan(outcome)
        cfg = glpi_admin._ready(session)
        client = glpi_admin._client(cfg)
        with client:
            snap = glpi.read_glpi(client)
            outcome = glpi.export_apply(session, cfg, client, snap, options["selection"]["user_ids"])
        glpi_admin._run(session, "export", valide_par, outcome)
        return regles.bilan(outcome)


def apercu_glpi(session: Session, sens: str, scope, *, profil: str) -> dict:
    """Apercu d'import ou d'export GLPI, lecture seule comme a l'ecran (qui lit GLPI pour le construire), minimise : etats
    et identifiants techniques, sans nom, identifiant de connexion, e-mail ni matricule."""
    _verifier(profil, scope)
    maintenant = time.monotonic()
    with _apercus_verrou:
        garde = _apercus.get(sens)
        if garde and maintenant - garde[0] < APERCU_DUREE:
            return garde[1]
        cfg, _, snap = lire_glpi(session)
        if sens == "import":
            apercu = regles.apercu_import(glpi.import_proposals(session, cfg, snap))
        else:
            apercu = {"salaries": regles.apercu_export(glpi.export_proposals(session, cfg, snap)),
                      "profil_trouve": (not cfg.profil) or cfg.profil in snap.profils}
        _apercus[sens] = (maintenant, apercu)
        return apercu
