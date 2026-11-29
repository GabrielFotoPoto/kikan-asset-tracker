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

"""Confirmation prouvee cote serveur (lot 0c-1) : delegations, confirmations, clic, purge.

Parcours : la personne connectee confie une conversation a un jeton assistant (delegation, 30 min au plus, liee a sa session) ;
l'assistant simule une ecriture /v1 (?dry_run=true) et Kikan enregistre une confirmation (5 min) ; la personne clique dans
Kikan et c'est Kikan qui ecrit, apres avoir tout relu (compte, session, delegation, empreinte, droits, perimetre), sous verrou
de ligne (usage unique). Aucun jeton ne valide jamais. Le contenu est efface des que la confirmation n'est plus en attente.
Regles pures : confirmation_regles.py.
"""
import hashlib
import logging
import secrets
from dataclasses import dataclass
from datetime import date, datetime

from fastapi import HTTPException
from sqlmodel import Session, select

from . import confirmation_regles as regles, integration, mailer
from .audit import audit
from .models import Account, ApiDelegation, ApiToken, Asset, Confirmation, Entite, RevokedToken, User, utcnow
from .scope import compute_scope

log = logging.getLogger("kikan.confirmations")

PREFIXE_DELEGATION = "kdg_"
INTROUVABLE = "Confirmation introuvable"
MESSAGES = {
    409: "Cette demande a deja ete traitee : rien de plus n'a ete ecrit",
    410: "Cette demande a expire : demandez a l'assistant de la preparer a nouveau",
    "session_fermee": "Cette demande a ete preparee dans une autre session : demandez a l'assistant de la preparer a nouveau",
    "delegation_terminee": "La conversation avec l'assistant est terminee : demandez-lui de preparer a nouveau la demande",
    "empreinte_differente": "Le contenu a change depuis son affichage : rien n'a ete ecrit, demandez a l'assistant de la preparer a nouveau",
    "droit_retire": "Vous n'avez plus le droit de faire cette action : rien n'a ete ecrit",
    "perimetre_retire": "Element hors de votre perimetre : rien n'a ete ecrit",
    "situation_modifiee": "La situation a change depuis la preparation : rien n'a ete ecrit, demandez a l'assistant de la preparer a nouveau",
}
OBJET = {"users": "user", "assets": "asset"}


def _differer(session: Session, *args, **kw) -> None:
    """Ligne d'audit ecrite seulement apres le commit de ce qu'elle decrit (jamais pour un changement annule)."""
    session.info.setdefault("audits_confirmation", []).append((args, kw))


def _valider_transaction(session: Session) -> None:
    try:
        session.commit()
    except Exception:
        session.info.pop("audits_confirmation", None)
        raise
    for args, kw in session.info.pop("audits_confirmation", []):
        audit(*args, **kw)


def _empreinte_secret(secret: str) -> str:
    return hashlib.sha256(secret.encode()).hexdigest()


def _role(account: Account) -> str:
    return getattr(account.role, "value", account.role)


# --- Delegations ---

def delegation_active(session: Session, d: ApiDelegation, maintenant: datetime | None = None) -> bool:
    """Non terminee, non expiree, et la session qui l'a ouverte n'est pas fermee (deconnexion)."""
    maintenant = maintenant or utcnow()
    if d.terminee_le is not None or maintenant >= d.expire_le:
        return False
    return session.get(RevokedToken, d.jti) is None


def delegation_valide(session: Session, token: ApiToken, secret: str | None) -> tuple[ApiDelegation, Account] | None:
    """Delegation presentee par un jeton assistant : elle doit etre la sienne, active, et le compte encore habilite."""
    if not secret or not secret.startswith(PREFIXE_DELEGATION):
        return None
    d = session.exec(select(ApiDelegation).where(ApiDelegation.secret_hash == _empreinte_secret(secret))).first()
    if d is None or d.token_id != token.id or not delegation_active(session, d):
        return None
    account = session.get(Account, d.account_id)
    if account is None or not account.actif or account.token_epoch != d.token_epoch:
        return None
    if _role(account) not in regles.roles_de(token.roles_delegants):
        return None
    return d, account


def jeton_assistant_utilisable(token: ApiToken | None, account: Account) -> bool:
    return (token is not None and token.actif and token.confirmation_requise and token.expire_le >= date.today()
            and _role(account) in regles.roles_de(token.roles_delegants) and _role(account) in regles.ROLES_DELEGANTS)


def creer_delegation(session: Session, account: Account, jti: str, fin_session: datetime, token_id: int) -> tuple[ApiDelegation, str]:
    """Nouvelle delegation (la precedente du meme compte pour le meme jeton est terminee). 404 si le jeton n'est pas un
    assistant utilisable par ce compte : meme reponse qu'un jeton inconnu."""
    token = session.get(ApiToken, token_id)
    if not jeton_assistant_utilisable(token, account):
        raise HTTPException(404, "Assistant introuvable")
    for ancienne in session.exec(select(ApiDelegation).where(
            ApiDelegation.account_id == account.id, ApiDelegation.token_id == token.id,
            ApiDelegation.terminee_le.is_(None))).all():
        _terminer_delegation(session, ancienne)
    maintenant = utcnow()
    secret = PREFIXE_DELEGATION + secrets.token_urlsafe(32)
    d = ApiDelegation(secret_hash=_empreinte_secret(secret), token_id=token.id, account_id=account.id, jti=jti,
                      token_epoch=account.token_epoch, cree_le=maintenant,
                      expire_le=min(maintenant + regles.DUREE_DELEGATION, fin_session))
    session.add(d)
    _valider_transaction(session)
    session.refresh(d)
    audit(account.username, "delegation_creee", target=f"delegations/{d.id}",
          detail=f"jeton {token.nom}, expire {d.expire_le:%H:%M:%S}")
    return d, secret


def _terminer_delegation(session: Session, d: ApiDelegation) -> int:
    """Termine la delegation et annule ses confirmations en attente. Retourne le nombre de confirmations annulees."""
    d.terminee_le = utcnow()
    session.add(d)
    annulees = 0
    for conf in session.exec(select(Confirmation).where(Confirmation.delegation_id == d.id,
                                                       Confirmation.statut == "en_attente").with_for_update()).all():
        _terminer(session, conf, "annulee", "delegation_terminee")
        annulees += 1
    return annulees


def terminer_delegation(session: Session, account: Account, delegation_id: int) -> None:
    d = session.get(ApiDelegation, delegation_id)
    if d is None or d.account_id != account.id:
        raise HTTPException(404, "Delegation introuvable")
    if d.terminee_le is None:
        annulees = _terminer_delegation(session, d)
        _valider_transaction(session)
        audit(account.username, "delegation_terminee", target=f"delegations/{d.id}",
              detail=f"{annulees} confirmation(s) en attente annulee(s)")


def delegations_actives(session: Session, account: Account) -> int:
    maintenant = utcnow()
    return sum(1 for d in session.exec(select(ApiDelegation).where(
        ApiDelegation.account_id == account.id, ApiDelegation.terminee_le.is_(None), ApiDelegation.expire_le > maintenant)).all()
        if delegation_active(session, d, maintenant))


# --- Creation par la simulation d'un jeton assistant ---

def entite_de(session: Session, genre: str, systeme: str, contenu: dict) -> int | None:
    """Entite affichee dans la liste "A valider" : celle demandee, sinon celle de l'element deja lie."""
    if contenu.get("entite_code"):
        entite = session.exec(select(Entite).where(Entite.code == contenu["entite_code"])).first()
        return entite.id if entite else None
    objet = _objet_lie(session, genre, systeme, contenu.get("id_externe") or "")
    return objet.entite_id if objet is not None else None


def _objet_lie(session: Session, genre: str, systeme: str, cible: str):
    lien = integration.get_link(session, systeme, OBJET[genre], cible)
    if lien is None:
        return None
    return session.get(User if genre == "users" else Asset, lien.kikan_id)


def proposer(session: Session, *, token: ApiToken, delegation: ApiDelegation, account: Account, genre: str, contenu: dict,
             resultat_simule: str, objet_id: int | None, version_contrat: str) -> Confirmation:
    """Enregistre la confirmation d'une ecriture simulee. Une correction (meme cible, meme delegation) remplace la precedente.
    objet_id : element existant que la simulation a designe (completer, lier, modifier) ; le clic doit viser le meme."""
    maintenant = utcnow()
    cible = contenu["id_externe"]
    operation = regles.operation_de(genre, resultat_simule)
    for ancienne in session.exec(select(Confirmation).where(
            Confirmation.delegation_id == delegation.id, Confirmation.cible == cible,
            Confirmation.statut == "en_attente").with_for_update()).all():
        if regles.genre_de(ancienne.operation) == genre:
            _terminer(session, ancienne, "annulee", "remplacee")
    conf = Confirmation(
        id=secrets.token_hex(16), token_id=token.id, delegation_id=delegation.id, account_id=account.id, jti=delegation.jti,
        operation=operation, cible=cible, entite_id=entite_de(session, genre, token.source, contenu), contenu=contenu,
        empreinte=regles.empreinte(operation, cible, contenu, version_contrat), version_contrat=version_contrat,
        resultat=resultat_simule, objet_id=None if resultat_simule == "cree" else objet_id, cree_le=maintenant,
        expire_le=maintenant + regles.DUREE_CONFIRMATION)
    session.add(conf)
    _valider_transaction(session)
    session.refresh(conf)
    audit(f"api:{token.nom}", "confirmation_creee", target=f"confirmations/{conf.id}",
          detail=f"operation {operation}, pour {account.username}, empreinte {conf.empreinte[:8]}, expire {conf.expire_le:%H:%M:%S}")
    return conf


# --- Etats ---

def _terminer(session: Session, conf: Confirmation, statut: str, motif: str | None = None) -> None:
    """Fin de l'attente : le contenu (donnees de salarie) est efface tout de suite, seul reste l'enregistrement technique."""
    conf.statut, conf.motif, conf.contenu, conf.termine_le = statut, motif, None, utcnow()
    session.add(conf)
    if statut == "expiree":
        _differer(session, "systeme", "confirmation_expiree", target=f"confirmations/{conf.id}", detail=f"operation {conf.operation}, contenu efface")
    elif statut == "annulee":
        _differer(session, "systeme", "confirmation_annulee", target=f"confirmations/{conf.id}", detail=f"operation {conf.operation}, motif {motif}")


def _a_jour(session: Session, conf: Confirmation) -> None:
    """Applique a la lecture ce que le temps ou la fin de la conversation ont deja decide (expiree, annulee)."""
    if conf.statut != "en_attente":
        return
    maintenant = utcnow()
    d = session.get(ApiDelegation, conf.delegation_id)
    if maintenant < conf.expire_le and d is not None and delegation_active(session, d, maintenant):
        return
    # Un clic peut etre en cours : attendre son verrou et relire avant de decider, pour ne jamais ecraser "validee".
    conf = session.exec(select(Confirmation).where(Confirmation.id == conf.id).with_for_update()
                        .execution_options(populate_existing=True)).first()
    if conf is not None and conf.statut == "en_attente":
        _terminer(session, conf, "expiree" if maintenant >= conf.expire_le else "annulee",
                  None if maintenant >= conf.expire_le else "delegation_terminee")
    _valider_transaction(session)


def _de_ce_compte(session: Session, conf_id: str, account: Account, *, verrou: bool = False) -> Confirmation:
    """La confirmation n'existe que pour son delegant : 404 identique pour un autre compte et pour un identifiant inconnu."""
    stmt = select(Confirmation).where(Confirmation.id == conf_id)
    conf = session.exec(stmt.with_for_update() if verrou else stmt).first()
    if conf is None or conf.account_id != account.id:
        if conf is not None:
            audit(account.username, "confirmation_acces_refuse", target=f"confirmations/{conf.id}", status=404,
                  detail="confirmation d'un autre compte")
        raise HTTPException(404, INTROUVABLE)
    return conf


# --- Vues ---

def _avant(session: Session, conf: Confirmation, token: ApiToken | None, account: Account) -> dict | None:
    """Valeurs actuelles de l'element que la simulation a designe (fiche liee ou retrouvee), dans le perimetre du compte ;
    None pour une creation."""
    if conf.objet_id is None:
        return None
    genre = regles.genre_de(conf.operation)
    objet = session.get(User if genre == "users" else Asset, conf.objet_id)
    if objet is None or not compute_scope(session, account).allows(objet.entite_id):
        return None
    entite = session.get(Entite, objet.entite_id) if objet.entite_id else None
    valeurs = {champ: getattr(objet, champ, None) for champ, _ in regles.CHAMPS[genre]}
    valeurs.update(id_externe=conf.cible, entite_code=entite.code if entite else None, homonyme=None)
    return valeurs


def vue_carte(session: Session, conf_id: str, account: Account) -> dict:
    """Carte rendue par Kikan pour le delegant : le recapitulatif stocke (jamais le texte de l'assistant). Hors attente, sans
    le detail des champs (efface)."""
    conf = _de_ce_compte(session, conf_id, account)
    _a_jour(session, conf)
    token = session.get(ApiToken, conf.token_id)
    entite = session.get(Entite, conf.entite_id) if conf.entite_id else None
    en_attente = conf.statut == "en_attente"
    return {
        "id": conf.id, "numero": regles.numero(conf.id), "statut": conf.statut, "motif": conf.motif,
        "operation": conf.operation, "libelle": regles.OPERATIONS.get(conf.operation, conf.operation),
        "propose_par": token.nom if token else None, "entite": entite.nom if entite else None,
        "cree_le": conf.cree_le, "expire_le": conf.expire_le, "termine_le": conf.termine_le,
        "empreinte": conf.empreinte, "empreinte_courte": regles.forme_courte(conf.empreinte),
        "recapitulatif": regles.recapitulatif(conf.operation, conf.contenu or {}, _avant(session, conf, token, account))
        if en_attente else None,
        "resultat": conf.resultat if conf.statut == "validee" else None,
        "reference": conf.reference if conf.statut == "validee" else None,
    }


def a_valider(session: Session, account: Account) -> list[dict]:
    """Liste personnelle "A valider" : operation, entite, assistant, heures ; aucune donnee de salarie."""
    maintenant = utcnow()
    lignes = []
    for conf in session.exec(select(Confirmation).where(Confirmation.account_id == account.id, Confirmation.statut == "en_attente",
                                                        Confirmation.expire_le > maintenant).order_by(Confirmation.cree_le)).all():
        d = session.get(ApiDelegation, conf.delegation_id)
        if d is None or not delegation_active(session, d, maintenant):
            continue
        token = session.get(ApiToken, conf.token_id)
        entite = session.get(Entite, conf.entite_id) if conf.entite_id else None
        lignes.append({"id": conf.id, "numero": regles.numero(conf.id), "operation": conf.operation,
                       "libelle": regles.OPERATIONS.get(conf.operation, conf.operation), "entite": entite.nom if entite else None,
                       "propose_par": token.nom if token else None, "cree_le": conf.cree_le, "expire_le": conf.expire_le})
    return lignes


def vue_assistant(session: Session, conf_id: str, token: ApiToken, delegation: ApiDelegation | None) -> dict:
    """Statut pour l'assistant : jamais le compte qui a clique ni le contenu ; reference de l'element si validee."""
    conf = session.get(Confirmation, conf_id)
    if conf is None or delegation is None or conf.token_id != token.id or conf.delegation_id != delegation.id:
        raise HTTPException(404, "Confirmation introuvable ou d'une autre conversation")
    _a_jour(session, conf)
    validee = conf.statut == "validee"
    return {"id": conf.id, "operation": conf.operation, "statut": conf.statut, "motif": conf.motif, "expire_le": conf.expire_le,
            "resultat": conf.resultat if validee else None, "reference": conf.reference if validee else None}


# --- Clic de la personne ---

@dataclass(frozen=True)
class Clic:
    account: Account
    jti: str
    empreinte: str
    ip: str | None = None


def _refuser(session: Session, conf: Confirmation, verdict: regles.Verdict) -> None:
    if verdict.statut:
        _terminer(session, conf, verdict.statut, verdict.motif)
        _valider_transaction(session)
    message = MESSAGES.get(verdict.motif) or MESSAGES.get(verdict.code, INTROUVABLE)
    raise HTTPException(verdict.code, message)


def _executer(session: Session, conf: Confirmation, token: ApiToken, account: Account) -> dict:
    """Execute l'operation stockee dans un point de sauvegarde ; annule tout si le resultat n'est pas celui affiche."""
    from .apitoken import token_scope
    from .routers.api_v1 import AssetIn, UserIn   # import tardif : le routeur /v1 depend de ce module

    genre = regles.genre_de(conf.operation)
    item = (UserIn if genre == "users" else AssetIn).model_validate(conf.contenu or {}).model_dump()
    portee = regles.intersection_portee(token_scope(session, token), compute_scope(session, account))
    ecrire = integration.upsert_user if genre == "users" else integration.upsert_asset
    point = session.begin_nested()
    try:
        resultat = ecrire(session, token.source, portee, item, strict=True)   # jamais de mode souple pour un assistant
    except Exception:  # noqa: BLE001  (une valeur prise entre-temps, par exemple : rien n'est ecrit)
        point.rollback()
        return {"resultat": "refuse", "id": None}
    verdict = regles.verdict_execution(conf.resultat or "", resultat["resultat"], resultat.get("message"),
                                       id_attendu=conf.objet_id, id_reel=resultat.get("id"))
    if verdict.code != 200:
        point.rollback()
        _refuser(session, conf, verdict)
    point.commit()
    return resultat


def valider(session: Session, conf_id: str, clic: Clic) -> dict:
    """Clic = ecriture par Kikan, sous verrou de ligne : un second clic simultane attend puis recoit 409 (usage unique)."""
    account = clic.account
    conf = _de_ce_compte(session, conf_id, account, verrou=True)
    token = session.get(ApiToken, conf.token_id)
    delegation = session.get(ApiDelegation, conf.delegation_id)
    maintenant = utcnow()
    genre = regles.genre_de(conf.operation)
    droits = regles.droits_effectifs(token.droits, _role(account), token.roles_delegants) \
        if jeton_assistant_utilisable(token, account) else frozenset()
    verdict = regles.verdict_clic(
        statut=conf.statut, expire_le=conf.expire_le, maintenant=maintenant, jti_confirmation=conf.jti, jti_session=clic.jti,
        delegation_active=delegation is not None and delegation_active(session, delegation, maintenant)
        and delegation.token_epoch == account.token_epoch,
        empreinte_stockee=conf.empreinte, empreinte_envoyee=clic.empreinte,
        empreinte_recalculee=regles.empreinte(conf.operation, conf.cible, conf.contenu or {}, conf.version_contrat),
        droit_present=regles.DROIT_ECRITURE[genre] in droits)
    if verdict.code != 200:
        _refuser(session, conf, verdict)
    resultat = _executer(session, conf, token, account)
    if resultat.get("id") is None:
        _refuser(session, conf, regles.Verdict(409, "annulee", "situation_modifiee"))
    conf.statut, conf.resultat, conf.reference = "validee", resultat["resultat"], str(resultat["id"])
    conf.contenu, conf.termine_le = None, utcnow()
    session.add(conf)
    _valider_transaction(session)
    acteur, court = f"api:{token.nom}", conf.empreinte[:8]
    audit(acteur, f"api_{genre}_import", target=f"{genre}/{conf.reference}", ip=clic.ip, confirme_par=account.username,
          detail=f"{conf.resultat}=1 via {regles.numero(conf.id)}, operation {conf.operation}, empreinte {court}")
    audit(acteur, "confirmation_validee", target=f"confirmations/{conf.id}", status=200, ip=clic.ip, confirme_par=account.username,
          detail=f"reference {conf.reference}, operation {conf.operation}, empreinte {court}")
    return {"id": conf.id, "numero": regles.numero(conf.id), "statut": conf.statut, "operation": conf.operation,
            "libelle": regles.OPERATIONS.get(conf.operation, conf.operation), "resultat": conf.resultat,
            "reference": conf.reference, "valide_par": account.username, "valide_le": conf.termine_le,
            "propose_par": token.nom, "empreinte": conf.empreinte, "empreinte_courte": regles.forme_courte(conf.empreinte)}


def refuser(session: Session, conf_id: str, account: Account, *, signaler: bool, ip: str | None = None) -> dict:
    """Refus par la personne (sans motif saisi). signaler : "je n'ai pas demande cette action", alerte l'informatique."""
    conf = _de_ce_compte(session, conf_id, account, verrou=True)
    if regles.statut_lu(conf.statut, conf.expire_le, utcnow()) == "expiree":
        _refuser(session, conf, regles.Verdict(410, "expiree" if conf.statut == "en_attente" else None))
    if conf.statut != "en_attente":
        _refuser(session, conf, regles.Verdict(409))
    token = session.get(ApiToken, conf.token_id)
    _terminer(session, conf, "refusee")
    _valider_transaction(session)
    action = "confirmation_signalee" if signaler else "confirmation_refusee"
    detail = f"operation {conf.operation}, empreinte {conf.empreinte[:8]}"
    audit(f"api:{token.nom}" if token else "api", action, target=f"confirmations/{conf.id}", status=200, ip=ip,
          confirme_par=account.username,
          detail=detail + (", refus avec \"je n'ai pas demande cette action\", alerte envoyee a l'informatique" if signaler else ""))
    return vue_carte(session, conf.id, account)


def alerter_signalement(conf_id: str, username: str, jeton: str, operation: str) -> bool:
    """E-mail a l'informatique (comptes informatique et adresse de liste) : aucune donnee de salarie ; tache de fond."""
    from .db import engine   # import tardif : la configuration (secret) n'est pas exigee par les tests unitaires
    from .reminders import report_recipients
    try:
        with Session(engine) as session:
            cfg = mailer.load_config(session)
            if not cfg.actif or not cfg.pret:
                return False
            destinataires = report_recipients(session, cfg)
            if not destinataires:
                return False
            corps = "\n".join([
                f"Le compte {username} a refuse une action proposee par l'assistant \"{jeton}\" en indiquant ne pas l'avoir demandee.",
                f"Confirmation {regles.numero(conf_id)}, operation {operation}. Rien n'a ete ecrit.",
                "Signe possible d'une consigne injectee dans l'assistant : verifier le journal d'audit (confirmation_signalee) "
                "et, si besoin, revoquer le jeton dans Parametrage > Integrations.",
                "", "Cet e-mail ne contient aucune donnee de salarie."])
            for adresse in destinataires:
                mailer.send(cfg, [adresse], "[Kikan] Action d'assistant signalee", corps)
        return True
    except Exception as exc:  # noqa: BLE001  (une alerte en echec ne change pas le refus, deja trace)
        log.warning("Alerte de confirmation signalee non envoyee : %s", type(exc).__name__)
        return False


# --- Compteur et purge ---

def compteur(session: Session, account: Account) -> dict:
    return {"en_attente": len(a_valider(session, account)), "delegations_actives": delegations_actives(session, account)}


def purger(session: Session, maintenant: datetime | None = None) -> dict:
    """Planificateur (toutes les 5 minutes) : expire les confirmations echues (contenu efface), supprime les lignes de plus
    de 24 h et les delegations expirees depuis plus de 24 h. Retourne les nombres (jamais de contenu)."""
    maintenant = maintenant or utcnow()
    expirees = 0
    for conf in session.exec(select(Confirmation).where(Confirmation.statut == "en_attente",
                                                       Confirmation.expire_le <= maintenant).with_for_update(skip_locked=True)).all():
        _terminer(session, conf, "expiree")
        expirees += 1
    limite = maintenant - regles.CONSERVATION
    supprimees = 0
    for conf in session.exec(select(Confirmation).where(Confirmation.cree_le < limite)).all():
        session.delete(conf)
        supprimees += 1
    session.flush()
    for d in session.exec(select(ApiDelegation).where(ApiDelegation.expire_le < limite)).all():
        session.delete(d)
    _valider_transaction(session)
    return {"expirees": expirees, "supprimees": supprimees}
