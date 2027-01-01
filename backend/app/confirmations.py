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

Parcours : la personne connectee confie une conversation a un jeton assistant (delegation, 30 min par defaut, reglable de 5 a 240 min, liee a sa session) ;
l'assistant simule une ecriture /v1 (?dry_run=true) et Kikan enregistre une confirmation (5 min par defaut, reglable de 1 a 60 min) ; la personne clique dans
Kikan et c'est Kikan qui ecrit, apres avoir tout relu (compte, session, delegation, empreinte, droits, perimetre), sous verrou
de ligne (usage unique). Aucun jeton ne valide jamais. Le contenu est efface des que la confirmation n'est plus en attente.
Regles pures : confirmation_regles.py.
"""
import hashlib
import hmac
import logging
import secrets
from collections.abc import Collection
from contextlib import nullcontext
from dataclasses import dataclass
from datetime import datetime, timedelta

from fastapi import HTTPException
from sqlalchemy import and_, event, func, inspect, or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session as SessionOrm
from sqlmodel import Session, select

from . import (ordre_verrous, conflit_concurrence, acces_api, apparence_chartes_api, arrivees, besoins_api, besoins_service, depart_api,
               confirmation_regles as regles, correctifs, correctifs_import, duplication_materiel, durees_jetons_assistant, echeance_api,
               plafond_tickets, resultats,
               integration, mailer, parametrage_api, postes, postes_api, postes_demandes, remise_api,
               tickets as tickets_svc, tickets_securite_api, tickets_suivi_api, correctifs_appareils_api)
from .asset_catalog import AssetCatalog
from .audit import ATTENTE_LOT_SEC, audit, audit_en_file, audit_scelle, porter_jeton, ranger_dans_la_transaction, sceller, trace, traces_reportees
from .catalogs import nom_actif
from .charte import resolve_policy
from .detentions import conditions_detention
from .docname import acronyme_defaut, jour_local
from .filestore import delete_document, identifiant_journal
from .models import (Account, ApiDelegation, ApiToken, Application, Asset, AssetType, Assignment, AssignmentAsset, Besoin, BesoinCategorie,
                     Confirmation, CoutRemplacement, Entite, ExternalLink, ImportLot, Policy, Poste, PosteDemande, PreparationMouvement, RevokedToken, Service,
                     Ticket, TicketCorrectif, TicketNature, User, UserApplication, utcnow)
from .scope import Scope, compute_scope

log = logging.getLogger("kikan.confirmations")

PREFIXE_DELEGATION = "kdg_"
DELEGATION_INVALIDE = "Délégation absente, invalide ou terminée (en-tête X-Kikan-Delegation) : jeton assistant"
INTROUVABLE = "Confirmation introuvable"
MESSAGES = {
    409: "Cette demande a déjà été traitée : rien de plus n'a été écrit",
    410: "Cette demande a expiré : demandez à l'assistant de la préparer à nouveau",
    "session_fermee": "Cette demande a été préparée dans une autre session : demandez à l'assistant de la préparer à nouveau",
    "delegation_terminee": "La conversation avec l'assistant est terminée : demandez-lui de préparer à nouveau la demande",
    "empreinte_differente": "Le contenu a changé depuis son affichage : rien n'a été écrit, demandez à l'assistant de la préparer à nouveau",
    "droit_retire": "Vous n'avez plus le droit de faire cette action : rien n'a été écrit",
    "perimetre_retire": "Élément hors de votre périmètre : rien n'a été écrit",
    "situation_modifiee": "La situation a changé depuis la préparation : rien n'a été écrit, demandez à l'assistant de la préparer à nouveau",
    "action_echouee": "L'action a échoué (stockage ou serveur d'e-mails injoignable, par exemple) : vérifiez la configuration à l'écran",
}
OBJET = {"users": "user", "assets": "asset", "arrivees": "user", "corrections": "user",
         "materiel_correction": "asset", "besoins": "besoin", "besoins_correction": "besoin", "statuts": "besoin",
         "departs": "user", "clotures": "user", "remises": "remise", "non_restitutions": "remise",
         "echanges_preparations": "preparation_mouvement", "restitutions_preparations": "preparation_mouvement", "acces": "acces_applicatif",
         "retraits_acces": "acces_applicatif", "echeances": "asset",
         "application_creation": "application", "application_modification": "application", "application_suppression": "application",
         "nature_creation": "nature_ticket", "nature_modification": "nature_ticket", "parametres_tickets": "parametre_ticket",
         "parametres_accueil": "parametre_accueil", "parametres_previsions": "parametre_prevision",
         "parametres_renouvellements": "parametre_renouvellement",
         "liste_creation": "referentiel", "liste_modification": "referentiel", "liste_suppression": "referentiel",
         "categorie_gammes": "categorie_besoin", "fusion_catalogue": "catalogue",
         "cout_remplacement": "cout", "cout_suppression": "cout",
         "poste_demande_acceptation": "poste", "poste_demande_refus": "poste_demande",
         "poste_creation": "poste", "poste_modification": "poste", "poste_code": "poste", "postes_import": "poste", "postes_reglages": "parametre_poste",
         "icone_modification": "parametre", "icone_suppression": "parametre", "langue_modification": "parametre",
         "pdf_modele": "parametre",
         "pdf_logo_modification": "parametre", "pdf_logo_suppression": "parametre",
         "charte_depot": "charte", "charte_archivage": "charte",
         "ticket_securite_niveau": "ticket", "ticket_securite_dossier": "ticket", "ticket_correctif": "ticket",
         "ticket_correctif_creation": "ticket",
         "ticket_securite_suspicion": "ticket", "ticket_correctif_avis": "ticket",
         "ticket_statut": "ticket", "ticket_commentaire": "ticket", "ticket_edition": "ticket",
         **{g: "ticket" for g in regles.GENRES_CORRECTIF_APPAREILS},
         "salarie_suppression": "user", "salaries_suppression_lot": "user",
         "materiel_suppression": "asset", "materiel_suppression_lot": "asset",
         "materiel_reforme_lot": "asset", "materiel_duplication": "asset", "piece_jointe_suppression": "piece_jointe",
         **{g: "exploitation" for g in regles.GENRES_EXPLOITATION}, **{g: "connecteur" for g in regles.GENRES_CONNECTEURS},
         **{g: "revue_rgpd" for g in regles.GENRES_REVUES_RGPD}, **regles.comptes_entites.OBJET_DU_GENRE}
MODELE = {"users": User, "assets": Asset, "arrivees": User, "corrections": User,
          "materiel_correction": Asset, "besoins": Besoin, "besoins_correction": Besoin, "statuts": Besoin,
          "departs": User, "clotures": User, "remises": Assignment, "non_restitutions": Assignment,
          "echanges_preparations": PreparationMouvement, "restitutions_preparations": PreparationMouvement, "acces": UserApplication,
          "retraits_acces": UserApplication, "echeances": Asset,
          "application_creation": Application, "application_modification": Application, "application_suppression": Application,
          "nature_creation": TicketNature, "nature_modification": TicketNature, "parametres_tickets": None,
          "parametres_accueil": None, "parametres_previsions": None, "parametres_renouvellements": None,
          "liste_creation": None, "liste_modification": None, "liste_suppression": None,
          "categorie_gammes": BesoinCategorie, "fusion_catalogue": None,
          "cout_remplacement": CoutRemplacement, "cout_suppression": CoutRemplacement,
          "poste_demande_acceptation": PosteDemande, "poste_demande_refus": PosteDemande,
          "poste_creation": Poste, "poste_modification": Poste, "poste_code": Poste, "postes_import": None, "postes_reglages": None,
          "icone_modification": None, "icone_suppression": None, "langue_modification": None, "pdf_modele": None,
          "pdf_logo_modification": None, "pdf_logo_suppression": None,
          "charte_depot": Policy, "charte_archivage": Policy,
          "ticket_securite_niveau": Ticket, "ticket_securite_dossier": Ticket, "ticket_correctif": Ticket,
          "ticket_correctif_creation": Ticket,
          "ticket_securite_suspicion": Ticket, "ticket_correctif_avis": Ticket,
          "ticket_statut": Ticket, "ticket_commentaire": Ticket, "ticket_edition": Ticket,
          **{g: Ticket for g in regles.GENRES_CORRECTIF_APPAREILS},
          **{g: None for g in regles.GENRES_ACTIONS + regles.GENRES_REVUES_RGPD}, **{g: None for g in regles.GENRES_COMPTES_ENTITES},
          "salarie_suppression": User, "salaries_suppression_lot": None,
          "materiel_suppression": Asset, "materiel_suppression_lot": None,
          "materiel_reforme_lot": None, "materiel_duplication": Asset, "piece_jointe_suppression": None}
# Essais d'un service externe au clic : l'effet (fichier, mail, connexion) a deja eu lieu quand la trace s'ecrit, un 503 le
# nierait ; leurs traces passent donc par la file d'attente.
ESSAIS_EXTERNES = frozenset({regles.exploitation.STOCKAGE_TEST, regles.exploitation.STOCKAGE_PJ_TEST,
                             regles.exploitation.EMAILS_TEST, regles.connecteurs.GLPI_TEST, regles.connecteurs.LDAP_TEST,
                             regles.connecteurs.SSO_TEST, regles.connecteurs.WEBHOOKS_TEST})
# Ecritures longues : attendre le journal plus longtemps plutot que de les refaire.
GENRES_LONGS = frozenset({regles.connecteurs.IMPORT_FICHIER, regles.connecteurs.IMPORT_ANNULATION})
ATTENTE_GENRES_LONGS_SEC = ATTENTE_LOT_SEC
TROP_EN_ATTENTE = "Trop de demandes en attente de validation : attendez que la personne les traite ou les refuse"
# Cle du contenu stocke : empreinte de la situation vue a la simulation (arrivees.etat_arrivee, arrivees.etat_fiche), couverte
# par l'empreinte de la confirmation, effacee avec le contenu, jamais montree ni transmise a l'ecriture.
ETAT_ATTENDU = "etat_attendu"
def _empreinte_secret(secret: str) -> str:
    return hashlib.sha256(secret.encode()).hexdigest()


def _role(account: Account) -> str:
    return getattr(account.role, "value", account.role)


# --- Delegations ---

def delegation_active(session: Session, d: ApiDelegation, maintenant: datetime | None = None) -> bool:
    """Non terminee, non expiree, la session qui l'a ouverte n'est pas fermee (deconnexion), le compte est actif et ses
    sessions n'ont pas ete revoquees depuis (version de session)."""
    maintenant = maintenant or utcnow()
    if d.terminee_le is not None or maintenant >= d.expire_le or session.get(RevokedToken, d.jti) is not None:
        return False
    account = session.get(Account, d.account_id)
    return account is not None and account.actif and account.token_epoch == d.token_epoch


def _delegation_en_cours(session: Session, d: ApiDelegation | None, maintenant: datetime) -> bool:
    """Delegation active ET jeton toujours un assistant utilisable par ce compte (actif, non expire, role delegant)."""
    if d is None or not delegation_active(session, d, maintenant):
        return False
    return jeton_assistant_utilisable(session.get(ApiToken, d.token_id), session.get(Account, d.account_id))


def delegation_valide(session: Session, token: ApiToken, secret: str | None) -> tuple[ApiDelegation, Account] | None:
    """Delegation presentee par un jeton assistant : elle doit etre la sienne, active, et le compte encore habilite."""
    if not secret or not secret.startswith(PREFIXE_DELEGATION):
        return None
    empreinte = _empreinte_secret(secret)
    d = session.exec(select(ApiDelegation).where(ApiDelegation.secret_hash == empreinte)).first()
    if (d is None or not hmac.compare_digest(d.secret_hash, empreinte)
            or d.token_id != token.id or not delegation_active(session, d)):
        return None
    account = session.get(Account, d.account_id)
    if _role(account) not in regles.roles_de(token.roles_delegants):
        return None
    return d, account


def jeton_assistant_utilisable(token: ApiToken | None, account: Account) -> bool:
    return (token is not None and token.actif and token.confirmation_requise and token.expire_le >= jour_local(utcnow())
            and _role(account) in regles.roles_de(token.roles_delegants) and _role(account) in regles.ROLES_DELEGANTS)


def creer_delegation(session: Session, account: Account, jti: str, fin_session: datetime, token_id: int) -> tuple[ApiDelegation, str]:
    """Nouvelle delegation (la precedente du meme compte pour le meme jeton est terminee). 404 si le jeton n'est pas un
    assistant utilisable par ce compte : meme reponse qu'un jeton inconnu."""
    # Meme ordre que la revocation d'un jeton : ApiToken -> Account -> Confirmation.
    token = session.exec(select(ApiToken).where(ApiToken.id == token_id).with_for_update()
                         .execution_options(populate_existing=True)).first()
    if not jeton_assistant_utilisable(token, account):
        session.rollback()
        raise HTTPException(404, "Assistant introuvable")
    # Verrou du compte : deux ouvertures simultanees passent l'une apres l'autre, une seule delegation reste active.
    account = session.exec(select(Account).where(Account.id == account.id).with_for_update()
                           .execution_options(populate_existing=True)).one()
    if not account.actif or not jeton_assistant_utilisable(token, account):
        session.rollback()
        raise HTTPException(404, "Assistant introuvable")
    for ancienne in session.exec(select(ApiDelegation).where(
            ApiDelegation.account_id == account.id, ApiDelegation.token_id == token.id,
            ApiDelegation.terminee_le.is_(None)).order_by(ApiDelegation.id)).all():
        _terminer_delegation(session, ancienne, fin="remplacee")
    maintenant = utcnow()
    secret = PREFIXE_DELEGATION + secrets.token_urlsafe(32)
    d = ApiDelegation(secret_hash=_empreinte_secret(secret), token_id=token.id, account_id=account.id, jti=jti,
                      token_epoch=account.token_epoch, cree_le=maintenant,
                      expire_le=min(maintenant + timedelta(minutes=durees_jetons_assistant.delegation_duree_max_min(session)), fin_session))
    session.add(d)
    session.flush()   # l'identifiant, cible de la trace
    audit_scelle(session, account.username, "delegation_creee", target=f"delegations/{d.id}",
                 detail=f"jeton {token.nom}, expire {d.expire_le:%H:%M:%S}")
    session.commit()
    session.refresh(d)
    return d, secret


def _terminer_delegation(session: Session, d: ApiDelegation, *, fin: str, motif: str = "delegation_terminee") -> int:
    """Termine la delegation et annule ses confirmations en attente. Retourne le nombre de confirmations annulees.
    fin : pourquoi (terminee, coupee, remplacee), gardee pour que la personne la relise apres un rechargement ; une
    delegation deja arrivee a echeance se lit "expiree" quoi qu'il arrive ensuite."""
    d.terminee_le = utcnow()
    d.motif_fin = "expiree" if fin != "remplacee" and d.expire_le <= d.terminee_le else fin
    session.add(d)
    annulees = 0
    for conf in session.execute(select(Confirmation).where(Confirmation.delegation_id == d.id,
                                                          Confirmation.statut == "en_attente")
                                .order_by(Confirmation.id).with_for_update()).scalars().all():
        _terminer(session, conf, "annulee", motif)
        annulees += 1
    return annulees


def _a_change(obj, attribut: str) -> bool:
    return inspect(obj).attrs[attribut].history.has_changes()


def _terminer_delegations_visees(session, *, jtis: Collection[str] = frozenset(), comptes: Collection[int] = frozenset(),
                                 jetons: Collection[int] = frozenset()) -> None:
    """Termine les delegations actives correspondant aux jti/comptes/jetons vises, dans l'ordre canonique des verrous."""
    if not (jtis or comptes or jetons):
        return
    criteres = []
    if jtis:
        criteres.append(ApiDelegation.jti.in_(jtis))
    if comptes:
        criteres.append(ApiDelegation.account_id.in_(comptes))
    if jetons:
        criteres.append(ApiDelegation.token_id.in_(jetons))
    filtre = or_(*criteres) if len(criteres) > 1 else criteres[0]
    with session.no_autoflush:
        visees = session.execute(select(ApiDelegation).where(ApiDelegation.terminee_le.is_(None), filtre)
                                 .order_by(ApiDelegation.id)).scalars().all()
        if not visees:
            return
        # Meme ordre de verrous que proposer et creer_delegation : le compte, puis ses confirmations ;
        # plusieurs comptes toujours verrouilles dans le meme ordre (identifiant), sinon deux revocations s'interbloquent.
        session.execute(select(Account.id).where(Account.id.in_({d.account_id for d in visees}))
                        .order_by(Account.id).with_for_update()).all()
        # Relecture des delegations (populate_existing) une fois le compte verrouille : une deconnexion concurrente a pu
        # deja les terminer ; le compte lui-meme n'est pas relu ici (seul son verrou compte).
        visees = session.execute(select(ApiDelegation).where(ApiDelegation.terminee_le.is_(None), filtre)
                                 .order_by(ApiDelegation.id).execution_options(populate_existing=True)).scalars().all()
        for d in visees:
            jeton_revoque = d.token_id in jetons
            annulees = _terminer_delegation(session, d, fin="coupee",
                                            motif="delegation_terminee" if jeton_revoque else "session_fermee")
            audit_en_file(session, "systeme", "delegation_terminee", target=f"delegations/{d.id}",
                          detail=f"{'jeton revoque' if jeton_revoque else 'session fermee'}, "
                                 f"{annulees} confirmation(s) en attente annulee(s)")


def fermer_delegations_pour_jti(session: Session, jti: str) -> None:
    """Termine dans la transaction courante les delegations ouvertes avec ce jeton de session."""
    _terminer_delegations_visees(session, jtis={jti})


@event.listens_for(SessionOrm, "before_flush")
def _fin_automatique_des_delegations(session, _contexte, _instances) -> None:
    """Quel que soit le chemin (deconnexion, revocation des sessions ou du jeton, compte desactive, connexion SSO ou LDAP...),
    les delegations concernees sont terminees dans la meme transaction et le contenu de leurs confirmations efface tout de
    suite : il ne reste pas lisible jusqu'a l'expiration."""
    jtis = {o.jti for o in session.new if isinstance(o, RevokedToken)}
    comptes = {o.id for o in session.dirty if isinstance(o, Account)
               and (_a_change(o, "token_epoch") or (_a_change(o, "actif") and not o.actif))}
    jetons = {o.id for o in session.dirty if isinstance(o, ApiToken) and _a_change(o, "actif") and not o.actif}
    _terminer_delegations_visees(session, jtis=jtis, comptes=comptes, jetons=jetons)


def terminer_delegation(session: Session, account: Account, delegation_id: int) -> None:
    d = session.get(ApiDelegation, delegation_id)
    if d is None or d.account_id != account.id:
        raise HTTPException(404, "Délégation introuvable")
    session.exec(select(Account.id).where(Account.id == account.id).with_for_update()).one()
    session.refresh(d)
    if d.terminee_le is None:
        annulees = _terminer_delegation(session, d, fin="terminee")
        audit_en_file(session, account.username, "delegation_terminee", target=f"delegations/{d.id}",
                      detail=f"{annulees} confirmation(s) en attente annulee(s)")
        session.commit()


def _en_cours(account: Account, maintenant: datetime) -> tuple:
    """Conditions SQL d'une delegation en cours du compte et de son jeton (ApiDelegation joint a ApiToken) : meme regle que
    _delegation_en_cours, le role delegant etant verifie ensuite par jeton_assistant_utilisable."""
    return (ApiDelegation.account_id == account.id, ApiDelegation.terminee_le.is_(None), ApiDelegation.expire_le > maintenant,
            ApiDelegation.token_epoch == account.token_epoch, ApiDelegation.jti.not_in(select(RevokedToken.jti)),
            ApiToken.actif.is_(True), ApiToken.confirmation_requise.is_(True), ApiToken.expire_le >= jour_local(maintenant))


def delegations_en_cours(session: Session, account: Account) -> list[dict]:
    """Delegations en cours du compte, vue reduite : identifiant, assistant (id, nom) et heure de fin. Jamais le secret,
    dont seule l'empreinte est stockee."""
    if not account.actif:
        return []
    lignes = session.exec(select(ApiDelegation, ApiToken).join(ApiToken, ApiDelegation.token_id == ApiToken.id)
                          .where(*_en_cours(account, utcnow())).order_by(ApiDelegation.expire_le, ApiDelegation.id)).all()
    return [{"id": d.id, "assistant": {"id": token.id, "nom": token.nom}, "expire_le": d.expire_le}
            for d, token in lignes if jeton_assistant_utilisable(token, account)]


def fins_recentes(session: Session, account: Account) -> list[dict]:
    """Delegations du compte finies depuis peu (delai reglable, 10 min par defaut, 1 a 60 min), la plus recente d'abord : identifiant, assistant (id,
    nom), motif (terminee, expiree, coupee) et heure de fin. De quoi redire « la delegation a pris fin » apres un
    rechargement. Jamais le secret, l'empreinte ni la session ; une delegation remplacee par une nouvelle n'est pas une fin.
    Sans motif enregistre (ligne anterieure a la colonne), la lecture la plus prudente : coupee."""
    if not account.actif:
        return []
    maintenant = utcnow()
    limite = maintenant - timedelta(minutes=durees_jetons_assistant.delegation_fin_visible_min(session))
    echue = and_(ApiDelegation.terminee_le.is_(None), ApiDelegation.expire_le <= maintenant, ApiDelegation.expire_le >= limite)
    terminee = and_(ApiDelegation.terminee_le >= limite,
                    or_(ApiDelegation.motif_fin.is_(None), ApiDelegation.motif_fin != "remplacee"))
    lignes = session.exec(select(ApiDelegation, ApiToken).join(ApiToken, ApiDelegation.token_id == ApiToken.id)
                          .where(ApiDelegation.account_id == account.id, or_(echue, terminee))).all()
    fins = []
    for d, token in lignes:
        motif = "expiree" if d.terminee_le is None else (d.motif_fin or "coupee")
        fin_le = d.expire_le if motif == "expiree" else d.terminee_le
        if fin_le < limite:   # une echeance ancienne puis une coupure : la ligne est recente, la fin ne l'est pas
            continue
        fins.append({"id": d.id, "assistant": {"id": token.id, "nom": token.nom}, "motif": motif, "fin_le": fin_le})
    return sorted(fins, key=lambda f: (f["fin_le"], f["id"]), reverse=True)


def delegations_actives(session: Session, account: Account) -> int:
    return len(delegations_en_cours(session, account))


def assistants_disponibles(session: Session, account: Account) -> list[dict]:
    """Les assistants a qui ce compte peut confier sa conversation : identifiant et nom seulement (ni droits, ni entites,
    ni echeance, ni empreinte). Meme regle que creer_delegation, via jeton_assistant_utilisable."""
    if not account.actif:
        return []
    jetons = session.exec(select(ApiToken).where(ApiToken.actif.is_(True), ApiToken.confirmation_requise.is_(True),
                                                 ApiToken.expire_le >= jour_local(utcnow()))
                          .order_by(ApiToken.nom, ApiToken.id)).all()
    return [{"id": token.id, "nom": token.nom} for token in jetons if jeton_assistant_utilisable(token, account)]


# --- Creation par la simulation d'un jeton assistant ---

def entite_de(session: Session, genre: str, contenu: dict, objet_id: int | None) -> int | None:
    """Entite affichee dans la liste "A valider" : celle demandee, sinon celle de l'element existant designe par la
    simulation (deja lie, ou retrouve et a lier)."""
    if contenu.get("entite_code"):
        entite = session.exec(select(Entite).where(Entite.code == contenu["entite_code"])).first()
        return entite.id if entite else None
    if genre == "materiel_duplication" and contenu.get("asset_id") is not None:
        objet = session.get(Asset, int(contenu["asset_id"]))
        return getattr(objet, "entite_id", None) if objet is not None else None
    modele = MODELE.get(genre)
    objet = session.get(modele, objet_id) if (modele is not None and objet_id is not None) else None
    return getattr(objet, "entite_id", None) if objet is not None else None


def _systeme(token: ApiToken, conf: Confirmation) -> str:
    return regles.espace_liens(token.source, conf.account_id)


# Champs texte d'une operation et longueur gardee (memes limites que integration.py).
_TEXTES_SALARIE = {"id_externe": 100, "nom": 200, "prenom": 200, "matricule": 50, "email": 200, "service": 100,
                   "code_poste": 100, "entite_code": 100}
TEXTES = {"users": {**_TEXTES_SALARIE, "homonyme": 10},
          "arrivees": {**_TEXTES_SALARIE, "acronyme": 10, "homonyme": 10},
          "corrections": {**_TEXTES_SALARIE, "acronyme": 10},
          "assets": {"id_externe": 100, "type": 100, "marque": 100, "modele": 100, "numero_serie": 100,
                     "identifiant_interne": 100, "notes": 500, "entite_code": 100},
          "materiel_correction": {"type": 100, "marque": 100, "modele": 100, "numero_serie": 100,
                                  "identifiant_interne": 100, "entite_code": 100},
          "besoins": {"id_externe": 100, "salarie_id_externe": 100, "categorie": 100, "gamme": 40, "commentaire": 200},
          "besoins_correction": {"categorie": 100, "gamme": 40, "commentaire": 200},
          "statuts": {}, "departs": {"id_externe": 100}, "clotures": {"id_externe": 100},
          "remises": {"id_externe": 100, "salarie_id_externe": 100}, "non_restitutions": {},
          "echanges_preparations": {"id_externe": 100, "salarie_id_externe": 100, "note": 500},
          "restitutions_preparations": {"id_externe": 100, "salarie_id_externe": 100, "note": 500},
          "acces": {"salarie_id_externe": 100, "note": 200}, "retraits_acces": {}, "echeances": {"id_externe": 100, "motif": 200},
          "application_creation": {"nom": 200, "description": 2000, "entite_code": 100},
          "application_modification": {"nom": 200, "description": 2000, "entite_code": 100},
          "application_suppression": {},
          "nature_creation": {"code": 50, "libelle": 100},
          "nature_modification": {"libelle": 100},
          "parametres_tickets": {}, "parametres_accueil": {}, "parametres_previsions": {}, "parametres_renouvellements": {},
          "liste_creation": {"nom": 100},
          "liste_modification": {"nom": 100},
          "liste_suppression": {},
          "categorie_gammes": {},
          "fusion_catalogue": {"marque": 100, "cible": 100},
          "cout_remplacement": {"type": 100, "marque": 100, "modele": 100},
          "cout_suppression": {},
          "poste_demande_acceptation": {"libelle": 100, "code": 30, "commentaire": 200},
          "poste_demande_refus": {"commentaire": 200},
          "poste_creation": {"libelle": 100, "code": 30},
          "poste_modification": {"libelle": 100},
          "poste_code": {"code": 30},
          "postes_import": {}, "postes_reglages": {},
          "icone_modification": {},
          "icone_suppression": {},
          "langue_modification": {},
          "pdf_modele": {"organisation": 120, "pied": 300},
          "pdf_logo_modification": {},
          "pdf_logo_suppression": {},
          "charte_depot": {"titre": 120, "nom_fichier": 200, "entite_code": 40},
          "charte_archivage": {},
          "ticket_securite_niveau": {"reference": 40, "niveau_securite": 30, "sous_categorie": 50},
          "ticket_securite_suspicion": {"reference": 40},
          "ticket_correctif_avis": {"reference": 40},   # le reste est le texte de l'avis, relu et borne par certfr.py
          "ticket_securite_dossier": {"reference": 40, "sous_categorie": 50, "notification_cnil_requise": 30,
                                      "cause_racine": 3000, "actions_correctives": 3000},
          "ticket_correctif": {"reference": 40, "lien": correctifs.LIEN_MAX, **correctifs.TEXTES_MAX},
          "ticket_correctif_creation": {"id_externe": 100, "reference": 40, "lien": correctifs.LIEN_MAX,
                                        "titre": correctifs_import.TITRE_TICKET_MAX},
          "ticket_statut": {"reference": 40, "statut_precedent": 20, "statut": 20},
          "ticket_commentaire": {"reference": 40},   # le commentaire garde ses sauts de ligne : traite a part
          "ticket_edition": {"reference": 40, "nature_precedente": 40, "nature_code": 40,
                             "criticite_precedente": 20, "criticite": 20, "materiel_precedent": 100, "materiel": 100,
                             "suivi_correctif_precedent": 20, "suivi_correctif": 20,
                             "echeance_precedente": 20, "echeance": 20},
          "ticket_correctif_appareils_ajout": {"reference": 40, "libelle": 200},
          "ticket_correctif_appareil_maj": {"reference": 40},   # action et motif gardent leurs sauts de ligne
          "ticket_correctif_deploiement": {"reference": 40, "outil": 100},
          "materiel_duplication": {},
          **{g: {} for g in regles.GENRES_ACTIONS + regles.GENRES_REVUES_RGPD + regles.GENRES_SUPPRESSIONS},
          **regles.comptes_entites.TEXTES_DU_GENRE}


TEXTES_BESOIN = {"categorie": 100, "gamme": 40, "commentaire": 200}


def _textes_propres(contenu: dict, limites: dict) -> str | None:
    """Espaces et sauts de ligne reduits sur place ; motif de refus si un caractere invisible ou de controle subsiste."""
    for champ, limite in limites.items():
        valeur = contenu.get(champ)
        if not isinstance(valeur, str):
            continue
        propre = integration.clean(valeur, limite)
        if propre and regles.invisible(propre):
            return f"Caractères invisibles ou de contrôle refusés : {champ}"
        contenu[champ] = propre
    return None


def _liste_textes_propres(valeurs: list, limite: int, champ: str) -> tuple[list, str | None]:
    propres = []
    for v in valeurs:
        if not isinstance(v, str):
            propres.append(v)
            continue
        propre = integration.clean(v, limite)
        if propre and regles.invisible(propre):
            return valeurs, f"Caractères invisibles ou de contrôle refusés : {champ}"
        propres.append(propre or "")
    return propres, None


def _verifier_sources_fusion(valeurs: list, limite: int = 100) -> tuple[list, str | None]:
    """Les sources d'une fusion sont comparees a l'identique en base (ex. 'Dell  ') : ne pas ecraser les espaces."""
    for v in valeurs:
        if not isinstance(v, str):
            continue
        if len(v) > limite:
            return valeurs, f"Une valeur source ne peut pas dépasser {limite} caractères"
        if regles.invisible(v):
            return valeurs, "Caractères invisibles ou de contrôle refusés : sources"
    return valeurs, None


def _categorie_lue(session: Session, nom: str | None) -> str | None:
    """Graphie de la liste pour une categorie de besoin active ; la valeur telle quelle sinon (refusee par la simulation)."""
    try:
        return besoins_service.categorie_active(session, nom) if nom else nom
    except besoins_service.BesoinInvalide:
        return nom


def _gamme_lue(session: Session, categorie: str | None, gamme: str | None) -> str | None:
    try:
        return besoins_service.gamme_de(session, categorie, gamme) if categorie else gamme
    except besoins_service.BesoinInvalide:
        return gamme


def normaliser(session: Session, genre: str, item: dict, *, scope: Scope | None = None) -> tuple[dict, str | None]:
    """Contenu qu'une personne validera : espaces et sauts de ligne reduits, caracteres invisibles refuses, valeurs de liste
    sous la graphie du referentiel. Calcule AVANT la simulation, l'empreinte, le stockage et le recapitulatif : la
    personne voit exactement ce que Kikan ecrira. Retourne (contenu, motif de refus ou None)."""
    contenu = dict(item)
    if genre == "ticket_correctif" and "lien" in contenu:   # avant la reduction des blancs, qui accepterait un saut de ligne
        contenu["lien"] = correctifs.valider_lien(contenu["lien"])
    refus = _textes_propres(contenu, TEXTES[genre])
    if refus:
        return contenu, refus
    if genre in ("users", "arrivees", "corrections"):
        # Correction : seuls les champs envoyes sont normalises (un champ absent n'est pas touche).
        if "service" in contenu or genre != "corrections":
            contenu["service"] = nom_actif(session, Service, contenu.get("service")) or contenu.get("service")
        if "code_poste" in contenu or genre != "corrections":
            poste = postes.resoudre(session, contenu.get("code_poste"))
            contenu["code_poste"] = poste.code if poste is not None else contenu.get("code_poste")
        if genre == "arrivees":
            # Valeurs par defaut calculees ici : la carte montre ce que Kikan ecrira, pas un champ vide.
            if not contenu.get("acronyme") and contenu.get("prenom") and contenu.get("nom"):
                contenu["acronyme"] = acronyme_defaut(contenu["prenom"], contenu["nom"])
            contenu["besoins"] = [dict(b) for b in contenu.get("besoins") or []]
            for besoin in contenu["besoins"]:
                refus = _textes_propres(besoin, TEXTES_BESOIN)
                if refus:
                    return contenu, refus
                besoin["categorie"] = _categorie_lue(session, besoin.get("categorie"))
                besoin["gamme"] = _gamme_lue(session, besoin["categorie"], besoin.get("gamme"))
                besoin["date_souhaitee"] = besoin.get("date_souhaitee") or contenu.get("date_arrivee")
    elif genre == "besoins":   # la date souhaitee par defaut (arrivee du salarie) est deja calculee par la route
        contenu["categorie"] = _categorie_lue(session, contenu.get("categorie"))
        contenu["gamme"] = _gamme_lue(session, contenu["categorie"], contenu.get("gamme"))
    elif genre == "assets":
        contenu["type"] = nom_actif(session, AssetType, contenu.get("type")) or contenu.get("type")
        catalogue = AssetCatalog(session)
        contenu["marque"] = catalogue.canon_marque(contenu.get("marque"))
        contenu["modele"] = catalogue.canon_modele(contenu.get("marque"), contenu.get("modele"))
    elif genre == "materiel_correction":
        if "type" in contenu:
            contenu["type"] = nom_actif(session, AssetType, contenu.get("type")) or contenu.get("type")
        if "marque" in contenu or "modele" in contenu:
            catalogue = AssetCatalog(session)
            if "marque" in contenu:
                contenu["marque"] = catalogue.canon_marque(contenu.get("marque"))
            if "modele" in contenu:
                if "marque" in contenu:
                    marque = contenu.get("marque")
                else:
                    stmt = scope.where(select(Asset.marque).where(Asset.id == contenu["asset_id"]), Asset.entite_id) if scope is not None and contenu.get("asset_id") else None
                    marque = session.exec(stmt).first() if stmt is not None else None
                contenu["modele"] = catalogue.canon_modele(marque, contenu.get("modele"))
    elif genre == "categorie_gammes":
        propres, refus = _liste_textes_propres(list(contenu.get("gammes") or []), 40, "gammes")
        if refus:
            return contenu, refus
        contenu["gammes"] = propres
    elif genre == "fusion_catalogue":
        propres, refus = _verifier_sources_fusion(list(contenu.get("sources") or []))
        if refus:
            return contenu, refus
        contenu["sources"] = propres
    elif genre == "materiel_duplication":
        exemplaires = []
        for ex in list(contenu.get("exemplaires") or []):
            ligne = dict(ex)
            refus = _textes_propres(ligne, {"numero_serie": 100, "identifiant_interne": 100})
            if refus:
                return contenu, refus
            exemplaires.append(ligne)
        contenu["exemplaires"] = exemplaires
    elif genre in ("poste_demande_acceptation", "poste_creation", "poste_modification"):
        propres, refus = _liste_textes_propres(list(contenu.get("alias") or []), postes.MAX_ALIAS, "alias")
        if refus:
            return contenu, refus
        contenu["alias"] = [a for a in propres if a]
    elif genre == "ticket_commentaire":
        texte = contenu["contenu"].replace("\r\n", "\n").replace("\r", "\n")
        if regles.invisible(texte.replace("\n", "")):
            return contenu, "Caractères invisibles ou de contrôle refusés : contenu"
        contenu["contenu"] = tickets_svc.nettoyer_texte(texte, 4000, requis=True, champ="contenu")
    elif genre == "ticket_correctif_appareil_maj":
        for champ in ("action", "motif"):
            if contenu.get(champ) is None:
                continue
            texte = contenu[champ].replace("\r\n", "\n").replace("\r", "\n")
            if regles.invisible(texte.replace("\n", "")):
                return contenu, f"Caractères invisibles ou de contrôle refusés : {champ}"
            contenu[champ] = tickets_svc.nettoyer_texte(texte, 1000, champ=champ) or None
    elif genre == "pdf_modele":
        mentions = contenu.get("mentions")
        if isinstance(mentions, str) and regles.invisible(mentions.replace("\n", "")):
            return contenu, "Caractère invisible refusé dans le champ mentions"
    return contenu, None


def _relire(session: Session, modele, ident):
    """Ligne relue en base (populate_existing) : jamais l'etat garde en memoire depuis le debut de la requete."""
    return session.exec(select(modele).where(modele.id == ident).execution_options(populate_existing=True)).first()


def _encore_valide(session: Session, token: ApiToken, delegation: ApiDelegation, account: Account,
                   maintenant: datetime) -> bool:
    """Apres le verrou du compte : la delegation, le jeton et le compte vus par api_auth le sont-ils encore ? Une revocation
    (fin de conversation, jeton revoque, sessions fermees, compte desactive) verrouille aussi le compte : elle est soit
    deja visible ici, soit en attente de ce commit, et annulera alors la confirmation creee."""
    d = _relire(session, ApiDelegation, delegation.id)
    t = _relire(session, ApiToken, token.id)
    return (d is not None and t is not None and d.token_id == t.id and d.account_id == account.id
            and _delegation_en_cours(session, d, maintenant))


def _en_attente_actives(session: Session, account: Account, maintenant: datetime, *,
                        operation: str | None = None) -> int:
    """Confirmations en attente du compte qui comptent dans le plafond : non echues, d'une delegation en cours dont le jeton
    est actif et non expire (meme regle que la liste "A valider")."""
    q = (select(func.count()).select_from(Confirmation)
         .join(ApiDelegation, ApiDelegation.id == Confirmation.delegation_id)
         .join(ApiToken, ApiToken.id == ApiDelegation.token_id)
         .where(*_en_cours(account, maintenant), Confirmation.account_id == account.id,
                Confirmation.statut == "en_attente", Confirmation.expire_le > maintenant))
    if operation is not None:
        q = q.where(Confirmation.operation == operation)
    return session.exec(q).one()


def proposer(session: Session, *, token: ApiToken, delegation: ApiDelegation, account: Account, genre: str, contenu: dict,
             resultat_simule: str, objet_id: int | None, version_contrat: str, etat_attendu: str | None = None,
             entite_id: int | None = None, recue_le: datetime | None = None) -> Confirmation:
    """Enregistre la confirmation d'une ecriture simulee. Une nouvelle proposition sur le meme element (meme objet metier,
    meme cible, meme delegation, meme espace de cibles regles.ESPACE_CIBLE) remplace la precedente, quelle que soit la route :
    un PUT et un PATCH de la meme fiche ne s'empilent pas. objet_id : element existant que la simulation a designe (completer, lier, modifier) ; le clic doit viser
    le meme. etat_attendu : situation vue a la simulation, revue au clic sous verrou (sinon 409 situation_modifiee).
    entite_id : besoins et remises seulement, entite du salarie (ni un besoin ni une remise n'a d'entite propre).
    recue_le : arrivee de la requete ; une proposition identique encore en attente, enregistree apres cette arrivee (requete
    recue avant l'enregistrement de la premiere), est rendue telle quelle. L'objet rendu est detache : il reste tel qu'enregistre, meme remplace avant la reponse.
    401 si la delegation, le jeton ou le compte ont ete revoques depuis l'authentification de la requete."""
    maintenant = utcnow()
    if etat_attendu is not None:
        contenu = {**contenu, ETAT_ATTENDU: etat_attendu}
    cible = regles.cible_de(genre, contenu)
    if resultat_simule not in regles.RESULTATS_ECRITS:   # jamais une confirmation que le contrat ne saurait relire
        raise ValueError(f"resultat hors du contrat /v1 : {resultat_simule}")
    operation = regles.operation_de(genre, resultat_simule)
    objet_id = None if resultat_simule == resultats.CREE else objet_id
    # Verrou du compte : le plafond est compte sans course entre deux simulations simultanees, et une revocation concurrente
    # passe avant ou apres, jamais au milieu.
    account = session.exec(select(Account).where(Account.id == account.id).with_for_update()
                           .execution_options(populate_existing=True)).one()
    if not _encore_valide(session, token, delegation, account, maintenant):
        session.rollback()
        raise HTTPException(401, DELEGATION_INVALIDE)
    remplacees = [c for c in session.exec(select(Confirmation).where(
        Confirmation.delegation_id == delegation.id, Confirmation.cible == cible,
        Confirmation.statut == "en_attente").order_by(Confirmation.id).with_for_update()).all()
        if regles.meme_espace(regles.genre_de(c.operation), genre)]
    empreinte = regles.empreinte(operation, cible, contenu, version_contrat)
    if recue_le is not None:
        jumelle = next((c for c in remplacees if c.operation == operation and c.empreinte == empreinte and c.cree_le >= recue_le),
                       None)
        if jumelle is not None:
            session.expunge(jumelle)
            session.commit()
            if cible.startswith("tickets/"):
                _annuler_si_ticket_anonymise(session, jumelle)
            return jumelle
    # Seule une remplacee encore valable libere une place ; une echue (pas encore purgee) n'est deja plus comptee.
    liberees = sum(1 for c in remplacees if c.expire_le > maintenant)
    if _en_attente_actives(session, account, maintenant) - liberees >= regles.MAX_EN_ATTENTE:
        session.rollback()
        raise HTTPException(429, TROP_EN_ATTENTE)
    if genre == "charte_depot":
        liberees_op = sum(1 for c in remplacees if c.expire_le > maintenant and c.operation == operation)
        if _en_attente_actives(session, account, maintenant, operation=operation) - liberees_op >= regles.MAX_CHARTES_EN_ATTENTE:
            session.rollback()
            raise HTTPException(429, TROP_EN_ATTENTE)
    for ancienne in remplacees:
        _terminer(session, ancienne, "annulee", "remplacee")
    cree_le = utcnow()   # apres l'attente du verrou : une jumelle en attente derriere nous est arrivee avant cet instant
    conf = Confirmation(
        id=secrets.token_hex(16), token_id=token.id, delegation_id=delegation.id, account_id=account.id, jti=delegation.jti,
        operation=operation, cible=cible,
        entite_id=entite_id if genre in regles.GENRES_ENTITE_DU_SALARIE else entite_de(session, genre, contenu, objet_id),
        contenu=contenu,
        empreinte=empreinte, version_contrat=version_contrat,
        resultat=resultat_simule, objet_id=objet_id, cree_le=cree_le, expire_le=cree_le + timedelta(minutes=durees_jetons_assistant.confirmation_validite_min(session)))
    session.add(conf)
    session.flush()
    session.expunge(conf)   # ni relue ni reecrite : une simulation suivante peut la remplacer des le commit
    audit_en_file(session, f"api:{token.nom}", "confirmation_creee", target=f"confirmations/{conf.id}",
                  detail=f"operation {operation}, pour {account.username}, empreinte {conf.empreinte[:8]}, "
                         f"expire {conf.expire_le:%H:%M:%S}")
    session.commit()
    if cible.startswith("tickets/"):
        _annuler_si_ticket_anonymise(session, conf)
    return conf


def _annuler_si_ticket_anonymise(session: Session, conf: Confirmation) -> None:
    """Une anonymisation commencee avant l'enregistrement de la confirmation ne l'a pas vue. Appele apres le commit : attendre
    le ticket sans tenir aucun verrou ne peut pas creer d'interblocage."""
    reference = conf.cible.split("/")[1]
    present = session.exec(select(Ticket.id).where(Ticket.reference == reference).with_for_update(read=True)).first()
    session.commit()
    if present is None:
        annuler_pour_ticket(session, reference)
        session.commit()
        raise HTTPException(404, "Ticket introuvable")


# --- Etats ---

def _effacer(conf: Confirmation) -> None:
    """Fin de l'attente : contenu et cible (identifiant externe, parfois nominatif) effaces tout de suite ; seul reste
    l'enregistrement technique (operation, statut, empreinte)."""
    conf.contenu, conf.cible, conf.termine_le = None, "", utcnow()


def _terminer(session: Session, conf: Confirmation, statut: str, motif: str | None = None) -> None:
    conf.statut, conf.motif = statut, motif
    _effacer(conf)
    session.add(conf)
    if statut == "expiree":
        audit_en_file(session, "systeme", "confirmation_expiree", target=f"confirmations/{conf.id}", detail=f"operation {conf.operation}, contenu efface")
    elif statut == "annulee":
        audit_en_file(session, "systeme", "confirmation_annulee", target=f"confirmations/{conf.id}", detail=f"operation {conf.operation}, motif {motif}")


def annuler_suivi_pour_ticket(session: Session, reference: str) -> None:
    """Ticket passe en securite : les demandes de statut, de commentaire et d'appareils tombent, pas la qualification en cours."""
    cibles = [regles.cible_suivi(reference, genre) for genre in regles.GENRES_TICKETS_SUIVI]
    _annuler_non_tenues(session, or_(Confirmation.cible.in_(cibles),
                                     Confirmation.cible.startswith(regles.prefixe_appareils(reference))))


def annuler_pour_ticket(session: Session, reference: str) -> None:
    """Annule et vide les confirmations en attente qui visent ce ticket, dans la transaction de l'appelant, qui tient deja le
    ticket. SKIP LOCKED : un clic prend sa confirmation puis le ticket, l'attendre ici serait un interblocage ; la confirmation
    sautee est videe par ce clic, qui ne trouve plus le ticket."""
    _annuler_non_tenues(session, Confirmation.cible.startswith(f"tickets/{reference.upper()}/"))


def _annuler_non_tenues(session: Session, visees) -> None:
    for conf in session.exec(select(Confirmation).where(Confirmation.statut == "en_attente", visees)
            .order_by(Confirmation.id).with_for_update(skip_locked=True).execution_options(populate_existing=True)).all():
        _terminer(session, conf, "annulee", "situation_modifiee")


def _a_jour(session: Session, conf: Confirmation) -> None:
    """Applique a la lecture ce que le temps ou la fin de la conversation ont deja decide (expiree, annulee)."""
    if conf.statut != "en_attente":
        return
    maintenant = utcnow()
    if maintenant < conf.expire_le and _delegation_en_cours(session, session.get(ApiDelegation, conf.delegation_id), maintenant):
        return
    # Un clic peut etre en cours : attendre son verrou et relire avant de decider, pour ne jamais ecraser "validee".
    conf = session.exec(select(Confirmation).where(Confirmation.id == conf.id).with_for_update()
                        .execution_options(populate_existing=True)).first()
    if conf is not None and conf.statut == "en_attente":
        _terminer(session, conf, "expiree" if maintenant >= conf.expire_le else "annulee",
                  None if maintenant >= conf.expire_le else "delegation_terminee")
    session.commit()


def _de_ce_compte(session: Session, conf_id: str, account: Account, *, verrou: bool = False) -> Confirmation:
    """La confirmation n'existe que pour son delegant : 404 identique pour un autre compte et pour un identifiant inconnu.
    Le compte fait partie de la requete (verrouillee ou non) : rien n'est lu ni verrouille pour un autre compte."""
    stmt = select(Confirmation).where(Confirmation.id == conf_id, Confirmation.account_id == account.id)
    if verrou:
        stmt = stmt.with_for_update().execution_options(populate_existing=True)
    conf = session.exec(stmt).first()
    if conf is None:
        if session.exec(select(Confirmation.id).where(Confirmation.id == conf_id)).first() is not None:
            audit(account.username, "confirmation_acces_refuse", target=f"confirmations/{conf_id}", status=404,
                  detail="confirmation d'un autre compte")
        raise HTTPException(404, INTROUVABLE)
    return conf


# --- Vues ---

def _avant(session: Session, conf: Confirmation, token: ApiToken | None, account: Account) -> dict | None:
    """Valeurs actuelles de l'element que la simulation a designe (fiche liee ou retrouvee), dans le perimetre du compte ;
    None pour une creation."""
    genre = regles.genre_de(conf.operation)
    if conf.objet_id is None or (genre in regles.GENRES_CONTEXTE and genre != "besoins_correction"):
        return None
    if genre == "besoins_correction":
        besoin = session.get(Besoin, conf.objet_id)
        user = session.get(User, besoin.user_id) if besoin else None
        if besoin is None or user is None or not compute_scope(session, account).allows(user.entite_id):
            return None
        return {"categorie": besoin.type, "gamme": besoin.gamme, "quantite": besoin.quantite,
                "commentaire": besoin.commentaire, "date_souhaitee": besoin.date_souhaitee}
    objet = session.get(MODELE[genre], conf.objet_id)
    if objet is None or not compute_scope(session, account).allows(objet.entite_id):
        return None
    entite = session.get(Entite, objet.entite_id) if objet.entite_id else None
    lien = integration.link_of(session, _systeme(token, conf), OBJET[genre], objet.id) if token is not None else None
    valeurs = {champ: getattr(getattr(objet, champ, None), "value", getattr(objet, champ, None))
               for champ, _ in regles.CHAMPS[genre]}
    valeurs.update(id_externe=lien.externe_id if lien else None, entite_code=entite.code if entite else None, homonyme=None)
    return valeurs


def _pris(session: Session, conf: Confirmation, avant: dict | None) -> dict[str, str]:
    """E-mail propose pour remplir l'e-mail vide de la fiche mais deja porte par une autre : _fill_user ne l'ecrira pas (#280).
    Motif neutre (meme texte que le refus de l'ecran), sans rien dire de la fiche qui le porte ni de son entite."""
    if avant is None or regles.EFFETS.get(conf.operation) != "remplir" or avant.get("email"):
        return {}
    email = integration.clean((conf.contenu or {}).get("email"))
    return ({"email": integration.DEJA_UTILISE["email"]}
            if integration.identifiant_pris(session, "email", email, sauf=conf.objet_id) else {})


def _formater_materiel(asset: Asset) -> str:
    nom = " ".join(v for v in (asset.type, asset.marque, asset.modele) if v)
    return f"{asset.id} : {nom} ({asset.identifiant_interne or asset.numero_serie or 'sans identifiant'})"


def _materiel_lu(session: Session, genre: str, contenu: dict, portee, user: User | None = None) -> str | None:
    """Materiel designe par ses numeros, decrit pour la personne (type, marque, modele, identifiant) : une remise ne vise que
    du materiel de son perimetre ; un constat vise du materiel detenu par un salarie de son perimetre, quelle que soit
    l'entite du materiel (comme le materiel detenu)."""
    if genre == "echanges_preparations":
        ids = contenu.get("nouveaux_ids") or []
    elif genre == "restitutions_preparations":
        ids = contenu.get("asset_ids") or []
        if not ids and user is not None:
            detenus = session.exec(
                select(Asset)
                .join(AssignmentAsset, AssignmentAsset.asset_id == Asset.id)
                .join(Assignment, Assignment.id == AssignmentAsset.assignment_id)
                .where(Assignment.user_id == user.id, *conditions_detention())
                .order_by(Asset.id)
            ).all()
            return (
                "Tout le matériel détenu : "
                + " ; ".join(_formater_materiel(a) if portee.allows(a.entite_id) else f"{a.id} : introuvable" for a in detenus)
            ) if detenus else "Aucun matériel détenu"
    else:
        ids = contenu.get("materiel_ids") or []
    lignes = []
    for asset_id in ids:
        asset = session.get(Asset, asset_id)
        if asset is None or (genre in ("remises", "echeances", "echanges_preparations", "restitutions_preparations") and not portee.allows(asset.entite_id)):
            lignes.append(f"{asset_id} : introuvable")
            continue
        lignes.append(_formater_materiel(asset))
    return " ; ".join(lignes) or None


def _anciens_echanges_lus(session: Session, contenu: dict, portee) -> str | None:
    lignes = []
    for item in contenu.get("anciens") or []:
        asset_id = item.get("asset_id") if isinstance(item, dict) else item
        code = item.get("destination", "rendu") if isinstance(item, dict) else "rendu"
        dest = regles.DESTINATIONS_LISIBLES.get(code, code)
        asset = session.get(Asset, asset_id)
        if asset is None or not portee.allows(asset.entite_id):
            lignes.append(f"{asset_id} : introuvable -> {dest}")
        else:
            lignes.append(f"{_formater_materiel(asset)} -> {dest}")
    return " ; ".join(lignes) or None


def _charte_echange_lue(session: Session, contenu: dict, user: User, portee=None) -> str:
    if not contenu.get("joindre_charte"):
        return "Non jointe"
    policy_id = contenu.get("policy_id")
    if policy_id is not None:
        policy = session.get(Policy, policy_id)
        if policy is None or (portee is not None and policy.entite_id is not None and not portee.allows(policy.entite_id)):
            return "introuvable"
    else:
        policy = resolve_policy(session, user.entite_id)
        if policy is None:
            return "Aucune charte applicable"
    return f"{policy.titre} (v{policy.version})"


def _besoins_lus(session: Session, contenu: dict, user: User) -> str | None:
    lignes = []
    for besoin_id in contenu.get("besoin_ids") or []:
        besoin = session.get(Besoin, besoin_id)
        lignes.append(f"{besoin_id} : " + (regles.ligne_besoin({
            "categorie": besoin.type, "gamme": besoin.gamme, "quantite": besoin.quantite, "date_souhaitee": besoin.date_souhaitee,
            "commentaire": besoin.commentaire}) if besoin is not None and besoin.user_id == user.id else "introuvable"))
    return " ; ".join(lignes) or None


def _application_lue(session: Session, application_id, portee) -> str | None:
    """Nom de l'application visee, relu dans le perimetre de la personne ; introuvable sinon."""
    application = session.get(Application, application_id) if application_id else None
    if application is None or (application.entite_id is not None and not portee.allows(application.entite_id)):
        return "introuvable"
    return application.nom + ("" if application.actif else " (désactivée)")


def _contexte_duplication_materiel(session: Session, conf: Confirmation, token: ApiToken | None, account: Account) -> dict:
    """Champs du materiel modele relus dans le perimetre de la personne (jamais stockes dans contenu ni renvoyes en 202)."""
    from .apitoken import token_scope

    asset_id = (conf.contenu or {}).get("asset_id")
    modele = session.get(Asset, int(asset_id)) if asset_id is not None else None
    portee = compute_scope(session, account)
    if token is not None:
        portee = regles.intersection_portee(token_scope(session, token), portee)
    if modele is None or not portee.allows(modele.entite_id):
        return {}
    entite = session.get(Entite, modele.entite_id) if modele.entite_id is not None else None
    modele_resume = f"#{modele.id} - {modele.identifiant_interne}" if modele.identifiant_interne else f"#{modele.id}"
    return {
        "modele_resume": modele_resume,
        "type": modele.type,
        "marque": modele.marque,
        "modele": modele.modele,
        "date_achat": modele.date_achat.isoformat() if modele.date_achat else None,
        "fin_garantie": modele.fin_garantie.isoformat() if modele.fin_garantie else None,
        "entite_code": entite.code if entite is not None else None,
    }


def _contexte(session: Session, conf: Confirmation, token: ApiToken | None, account: Account) -> dict | None:
    """Carte d'un besoin, d'un depart, d'une remise, d'un acces applicatif ou d'un report d'echeance : le salarie (et, selon
    l'operation, le besoin vise, le materiel, les besoins soldes, l'application), ou le materiel seul, relus dans le perimetre
    du compte ; salarie null hors perimetre ou introuvable (le clic sera refuse). None pour les autres operations."""
    genre = regles.genre_de(conf.operation)
    if genre not in regles.GENRES_CONTEXTE:
        return None
    if (genre in regles.GENRES_PARAMETRAGE or genre in regles.GENRES_TICKETS_SECURITE or genre in regles.GENRES_ACTIONS
            or genre in regles.GENRES_REVUES_RGPD or genre in regles.GENRES_COMPTES_ENTITES
            or genre in regles.GENRES_SUPPRESSIONS):
        return {}
    if genre == "materiel_duplication":
        return _contexte_duplication_materiel(session, conf, token, account)
    if genre == "ticket_edition":
        portee = compute_scope(session, account)
        ticket = session.exec(select(Ticket).where(Ticket.reference == (conf.contenu or {}).get("reference"),
                                                   Ticket.anonymise_le.is_(None))).first()
        if ticket is None or not portee.allows(ticket.entite_id):
            return {}
        return {"ticket": ticket.titre, "statut_ticket": ticket.statut}
    if genre in regles.GENRES_TICKETS_SUIVI:
        return tickets_suivi_api.contexte(session, genre, conf.contenu or {}, compute_scope(session, account))
    if genre in regles.GENRES_CORRECTIF_APPAREILS:
        from .apitoken import token_scope

        # Perimetre du clic, jeton compris : les nombres de la carte ne sortent pas de la delegation.
        portee = compute_scope(session, account)
        if token is not None:
            portee = regles.intersection_portee(token_scope(session, token), portee)
        return correctifs_appareils_api.contexte(session, genre, conf.contenu or {}, portee, account)
    if genre == "echeances":   # le materiel que la simulation a designe
        return {"materiel": _materiel_lu(session, genre, {"materiel_ids": [conf.objet_id] if conf.objet_id else []},
                                         compute_scope(session, account))}
    acces = session.get(UserApplication, conf.objet_id) if genre == "retraits_acces" and conf.objet_id else None
    besoin = session.get(Besoin, conf.objet_id) if genre in ("statuts", "besoins_correction") and conf.objet_id else None
    if genre in regles.GENRES_DEPART:   # la fiche que la simulation a designee (un lien refait depuis : clic refuse)
        user = session.get(User, conf.objet_id) if conf.objet_id else None
    elif genre == "non_restitutions":   # le salarie de la remise visee
        remise = session.get(Assignment, conf.objet_id) if conf.objet_id else None
        user = session.get(User, remise.user_id) if remise else None
    elif genre in ("statuts", "besoins_correction"):
        user = session.get(User, besoin.user_id) if besoin else None
    elif genre == "retraits_acces":   # le salarie de l'acces vise
        user = session.get(User, acces.user_id) if acces else None
    else:
        ext = (conf.contenu or {}).get("salarie_id_externe")
        lien = integration.get_link(session, _systeme(token, conf), "user", ext) if token is not None and ext else None
        user = session.get(User, lien.kikan_id) if lien else None
    if user is None or not compute_scope(session, account).allows(user.entite_id):
        return {"salarie": None}
    contexte = {"salarie": f"{user.prenom} {user.nom}"}
    if genre in regles.GENRES_REMISE:
        portee = compute_scope(session, account)
        contenu = conf.contenu or {}
        if genre == "echanges_preparations":
            contexte["nouveaux_materiels"] = _materiel_lu(session, genre, contenu, portee, user=user)
            contexte["anciens_materiels"] = _anciens_echanges_lus(session, contenu, portee)
            contexte["besoins"] = _besoins_lus(session, contenu, user)
            contexte["charte"] = _charte_echange_lue(session, contenu, user, portee)
        elif genre == "restitutions_preparations":
            contexte["materiel"] = _materiel_lu(session, genre, contenu, portee, user=user)
            if not contenu.get("asset_ids"):
                contexte["apres"] = {"asset_ids": "Tout le matériel détenu"}
        else:
            contexte["materiel"] = _materiel_lu(session, genre, contenu, portee, user=user)
            contexte["besoins"] = _besoins_lus(session, contenu, user)
    if genre in regles.GENRES_ACCES:
        contexte["application"] = _application_lue(session, (conf.contenu or {}).get("application_id"),
                                                   compute_scope(session, account))
    if genre == "statuts" and besoin is not None:
        contexte.update(besoin=regles.ligne_besoin({
            "categorie": besoin.type, "gamme": besoin.gamme, "quantite": besoin.quantite,
            "date_souhaitee": besoin.date_souhaitee, "commentaire": besoin.commentaire}))
    return contexte


def vue_carte(session: Session, conf_id: str, account: Account) -> dict:
    """Carte rendue par Kikan pour le delegant : le recapitulatif stocke (jamais le texte de l'assistant), avec l'effet reel
    sur l'element existant (champs ecrits, propositions ignorees). Hors attente, sans le detail des champs (efface)."""
    conf = _de_ce_compte(session, conf_id, account)
    _a_jour(session, conf)
    token = session.get(ApiToken, conf.token_id)
    entite = session.get(Entite, conf.entite_id) if conf.entite_id else None
    recap = None
    detail = (conf.effet_detail or {}) if conf.statut == "validee" else {}
    if conf.statut == "en_attente":
        avant = _avant(session, conf, token, account)
        recap = regles.recapitulatif(conf.operation, conf.contenu or {}, avant, pris=_pris(session, conf, avant),
                                     contexte=_contexte(session, conf, token, account))
    return {
        "id": conf.id, "numero": regles.numero(conf.id), "statut": conf.statut, "motif": conf.motif,
        "operation": conf.operation, "libelle": regles.libelle(conf.operation, recap),
        "propose_par": token.nom if token else None, "entite": entite.nom if entite else None,
        "cree_le": conf.cree_le, "expire_le": conf.expire_le, "termine_le": conf.termine_le,
        "empreinte": conf.empreinte, "empreinte_courte": regles.forme_courte(conf.empreinte),
        "recapitulatif": recap,
        "resultat": conf.resultat if conf.statut == "validee" else None,
        "reference": conf.reference if conf.statut == "validee" else None,
        "retires": detail.get("retires"), "refuses": detail.get("refuses"),
    }


def a_valider(session: Session, account: Account) -> list[dict]:
    """Liste personnelle "A valider" : operation, entite, assistant, heures ; aucune donnee de salarie."""
    if not account.actif:
        return []
    maintenant = utcnow()
    lignes = session.exec(
        select(Confirmation, ApiToken, Entite.nom)
        .join(ApiDelegation, ApiDelegation.id == Confirmation.delegation_id)
        .join(ApiToken, ApiToken.id == ApiDelegation.token_id)
        .outerjoin(Entite, Entite.id == Confirmation.entite_id)
        .where(*_en_cours(account, maintenant), Confirmation.account_id == account.id, Confirmation.statut == "en_attente",
               Confirmation.expire_le > maintenant)
        .order_by(Confirmation.cree_le)).all()
    return [{"id": conf.id, "numero": regles.numero(conf.id), "operation": conf.operation,
             "libelle": regles.OPERATIONS.get(conf.operation, conf.operation), "entite": entite_nom,
             "propose_par": token.nom, "cree_le": conf.cree_le, "expire_le": conf.expire_le}
            for conf, token, entite_nom in lignes if jeton_assistant_utilisable(token, account)]


def vue_assistant(session: Session, conf_id: str, token: ApiToken, delegation: ApiDelegation | None) -> dict:
    """Statut pour l'assistant : jamais le compte qui a clique ni le contenu ; reference de l'element si validee.
    retrait_anomalies (seul genre a le remplir) : rapport par ligne (retires, refuses) tant que validee, meme longtemps
    apres (effet_detail n'est jamais efface, contrairement a contenu)."""
    conf = session.get(Confirmation, conf_id)
    if conf is None or delegation is None or conf.token_id != token.id or conf.delegation_id != delegation.id:
        raise HTTPException(404, "Confirmation introuvable ou d'une autre conversation")
    _a_jour(session, conf)
    validee = conf.statut == "validee"
    detail = (conf.effet_detail or {}) if validee else {}
    return {"id": conf.id, "operation": conf.operation, "statut": conf.statut, "motif": conf.motif, "expire_le": conf.expire_le,
            **(resultats.relu(conf.resultat) if validee else resultats.relu(None)),
            "reference": conf.reference if validee else None,
            "retires": detail.get("retires"), "refuses": detail.get("refuses")}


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
        session.commit()
    message = MESSAGES.get(verdict.motif) or MESSAGES.get(verdict.code, INTROUVABLE)
    raise HTTPException(verdict.code, message)


def _ecrire_parametrage(session: Session, genre: str, contenu: dict, portee, profil: str, acteur: str) -> dict:
    from .routers.api_v1 import (ApplicationIn, ApplicationModificationIn, CoutRemplacementIn, FusionMarquesIn,
                                 FusionModelesIn, GammesIn, ListeElementIn, NatureCreationIn, NatureModificationIn,
                                 ParametresAccueilIn, ParametresPrevisionsIn, ParametresRenouvellementsIn,
                                 ParametresTicketsIn)

    if genre == "application_creation":
        item = ApplicationIn.model_validate({c: contenu.get(c) for c in ApplicationIn.model_fields}).model_dump()
        return parametrage_api.creer_application(session, portee, item, profil=profil)
    if genre == "application_modification":
        champs = {c: contenu[c] for c in ApplicationModificationIn.model_fields if c in contenu}
        item = ApplicationModificationIn.model_validate(champs).model_dump(exclude_unset=True)
        return parametrage_api.modifier_application(session, portee, int(contenu["application_id"]), item, profil=profil)
    if genre == "application_suppression":
        return parametrage_api.supprimer_application(session, portee, int(contenu["application_id"]), profil=profil)
    if genre == "nature_creation":
        champs = {c: contenu[c] for c in NatureCreationIn.model_fields if c in contenu}
        item = NatureCreationIn.model_validate(champs).model_dump()
        return parametrage_api.creer_nature_ticket(session, portee, item, profil=profil)
    if genre == "nature_modification":
        champs = {c: contenu[c] for c in NatureModificationIn.model_fields if c in contenu}
        item = NatureModificationIn.model_validate(champs).model_dump()
        return parametrage_api.modifier_nature_ticket(session, portee, int(contenu["nature_id"]), item, profil=profil)
    if genre == "parametres_tickets":
        champs = {c: contenu[c] for c in ParametresTicketsIn.model_fields if c in contenu}
        item = ParametresTicketsIn.model_validate(champs).model_dump(exclude_unset=True)
        return parametrage_api.modifier_parametres_tickets(session, portee, item, profil=profil)
    if genre == "parametres_accueil":
        champs = {c: contenu[c] for c in ParametresAccueilIn.model_fields if c in contenu}
        item = ParametresAccueilIn.model_validate(champs).model_dump(exclude_unset=True)
        return parametrage_api.modifier_parametres_accueil(session, portee, item, profil=profil)
    if genre == "parametres_previsions":
        champs = {c: contenu[c] for c in ParametresPrevisionsIn.model_fields if c in contenu}
        item = ParametresPrevisionsIn.model_validate(champs).model_dump(exclude_unset=True)
        return parametrage_api.modifier_parametres_previsions(session, portee, item, profil=profil)
    if genre == "parametres_renouvellements":
        champs = {c: contenu[c] for c in ParametresRenouvellementsIn.model_fields if c in contenu}
        item = ParametresRenouvellementsIn.model_validate(champs).model_dump(exclude_unset=True)
        return parametrage_api.modifier_parametres_renouvellements(session, portee, item, profil=profil)
    if genre == "liste_creation":
        item = ListeElementIn.model_validate({c: contenu.get(c) for c in ListeElementIn.model_fields}).model_dump()
        return parametrage_api.creer_liste(session, portee, contenu["liste"], item, profil=profil)
    if genre == "liste_modification":
        item = ListeElementIn.model_validate({c: contenu.get(c) for c in ListeElementIn.model_fields}).model_dump()
        return parametrage_api.modifier_liste(session, portee, contenu["liste"], int(contenu["item_id"]), item, profil=profil)
    if genre == "liste_suppression":
        return parametrage_api.supprimer_liste(session, portee, contenu["liste"], int(contenu["item_id"]), profil=profil)
    if genre == "categorie_gammes":
        item = GammesIn.model_validate({"gammes": contenu.get("gammes") or []}).model_dump()
        return parametrage_api.definir_gammes(session, portee, int(contenu["item_id"]), item["gammes"], profil=profil)
    if genre == "fusion_catalogue":
        cat = contenu["catalogue"]
        modele = FusionMarquesIn if cat == "marques" else FusionModelesIn
        item = modele.model_validate({c: contenu.get(c) for c in modele.model_fields}).model_dump()
        return parametrage_api.fusionner_catalogue(session, portee, cat, item, profil=profil)
    if genre == "cout_remplacement":
        item = CoutRemplacementIn.model_validate({c: contenu.get(c) for c in CoutRemplacementIn.model_fields}).model_dump()
        return parametrage_api.enregistrer_cout(session, portee, item, profil=profil, acteur=acteur)
    return parametrage_api.supprimer_cout(session, portee, int(contenu["cout_id"]), profil=profil)


def _ecrire_postes(session: Session, genre: str, contenu: dict, portee, account: Account, profil: str, acteur: str) -> dict:
    from .routers.api_v1 import (
        PosteAcceptationIn, PosteCodeIn, PosteCreationIn, PosteModificationIn, PosteRefusIn, PostesReglagesV1In,
    )

    if genre == "postes_reglages":
        champs = {c: contenu[c] for c in PostesReglagesV1In.model_fields if c in contenu}
        item = PostesReglagesV1In.model_validate(champs).model_dump(exclude_unset=True)
        return postes_api.modifier_reglages(session, portee, item, profil=profil, acteur=acteur, ecrire_audit=True)
    if genre == "poste_demande_acceptation":
        item = PosteAcceptationIn.model_validate({c: contenu.get(c) for c in PosteAcceptationIn.model_fields}).model_dump()
        return postes_api.accepter_demande(session, portee, int(contenu["demande_id"]), item,
                                           profil=profil, account=account, acteur=acteur, ecrire_audit=True)
    if genre == "poste_demande_refus":
        item = PosteRefusIn.model_validate({c: contenu.get(c) for c in PosteRefusIn.model_fields}).model_dump()
        return postes_api.refuser_demande(session, portee, int(contenu["demande_id"]), item,
                                          profil=profil, account=account, acteur=acteur, ecrire_audit=True)
    if genre == "poste_creation":
        item = PosteCreationIn.model_validate({c: contenu.get(c) for c in PosteCreationIn.model_fields}).model_dump()
        return postes_api.creer_poste(session, portee, item, profil=profil, acteur=acteur, ecrire_audit=True)
    if genre == "poste_modification":
        item = PosteModificationIn.model_validate({c: contenu.get(c) for c in PosteModificationIn.model_fields}).model_dump()
        return postes_api.modifier_poste(session, portee, int(contenu["poste_id"]), item,
                                         profil=profil, acteur=acteur, ecrire_audit=True)
    if genre == "poste_code":
        item = PosteCodeIn.model_validate({"code": contenu.get("nouveau"), "salaries": contenu.get("salaries")}).model_dump()
        return postes_api.changer_code_poste(session, portee, int(contenu["poste_id"]), item,
                                             profil=profil, acteur=acteur, ecrire_audit=True)
    return postes_api.importer_postes(session, portee, str(contenu.get("texte") or ""), profil=profil, acteur=acteur,
                                      simulation=False, empreinte_attendue=contenu.get("empreinte"), ecrire_audit=True)


def _nettoyer_refs_stockees(session: Session) -> None:
    """Supprime du stockage les fichiers ecrits pendant une tentative annulee (TOCTOU, rollback, echec commit).
    Relit la base dans une session neuve : si le commit a reussi avant une coupure, ou si la relecture echoue,
    les fichiers sont gardes (purger_chartes_orphelines retirera les orphelins apres 24 h)."""
    from .filestore import refs_charte_en_base

    refs = session.info.pop("refs_stockees_confirmation", [])
    if not refs:
        return
    en_base = refs_charte_en_base(session, refs)
    if en_base is None:
        return
    for ref in refs:
        if ref in en_base:
            continue
        try:
            delete_document(ref)
        except Exception as exc:  # noqa: BLE001
            log.warning("Nettoyage impossible pour la reference stockee %s (%s)",
                        identifiant_journal(ref), type(exc).__name__)


def _ecrire_apparence_chartes(session: Session, genre: str, contenu: dict, portee, account: Account, profil: str,
                              acteur: str, *, etat_attendu: str | None = None) -> dict:
    from .routers.api_v1 import CharteDepotIn, ImageParametreIn, LangueParametreIn, ModelePdfIn

    if genre == "icone_modification":
        item = ImageParametreIn.model_validate({"image": contenu.get("image")}).model_dump()
        return apparence_chartes_api.definir_icone(session, portee, item["image"], profil=profil, acteur=acteur,
                                                   ecrire_audit=True)
    if genre == "icone_suppression":
        return apparence_chartes_api.supprimer_icone(session, portee, profil=profil, acteur=acteur, ecrire_audit=True)
    if genre == "langue_modification":
        item = LangueParametreIn.model_validate({"langue": contenu.get("langue")}).model_dump()
        return apparence_chartes_api.definir_langue(session, portee, item["langue"], profil=profil, acteur=acteur,
                                                    ecrire_audit=True)
    if genre == "pdf_modele":
        item = ModelePdfIn.model_validate({c: contenu.get(c) for c in ModelePdfIn.model_fields}).model_dump()
        return apparence_chartes_api.modifier_modele_pdf(session, portee, item, profil=profil, acteur=acteur,
                                                         ecrire_audit=True)
    if genre == "pdf_logo_modification":
        item = ImageParametreIn.model_validate({"image": contenu.get("image")}).model_dump()
        return apparence_chartes_api.definir_logo_pdf(session, portee, item["image"], profil=profil, acteur=acteur,
                                                      ecrire_audit=True)
    if genre == "pdf_logo_suppression":
        return apparence_chartes_api.supprimer_logo_pdf(session, portee, profil=profil, acteur=acteur, ecrire_audit=True)
    if genre == "charte_depot":
        item = CharteDepotIn.model_validate({c: contenu.get(c) for c in CharteDepotIn.model_fields}).model_dump()
        return apparence_chartes_api.deposer_charte(session, portee, item, profil=profil, account=account,
                                                    acteur=acteur, simulation=False, ecrire_audit=True,
                                                    etat_attendu=etat_attendu)
    return apparence_chartes_api.archiver_charte(session, portee, int(contenu["policy_id"]), profil=profil,
                                                 acteur=acteur, ecrire_audit=True)


def _ecrire_tickets_securite(session: Session, genre: str, contenu: dict, portee, account: Account, profil: str,
                             acteur: str) -> dict:
    from .routers.api_v1 import TicketSecuriteDossierIn, TicketSecuriteNiveauIn

    ref = str(contenu.get("reference") or "")
    if genre == "ticket_securite_niveau":
        item = TicketSecuriteNiveauIn.model_validate(
            {c: contenu.get(c) for c in TicketSecuriteNiveauIn.model_fields}
        ).model_dump()
        return tickets_securite_api.qualifier_niveau(
            session, portee, ref, item, profil=profil, account=account, acteur=acteur, ecrire_audit=True
        )
    if genre == "ticket_securite_suspicion":
        return tickets_securite_api.ecarter_suspicion(session, portee, ref, profil=profil, account=account)
    champs = {c: contenu.get(c) for c in TicketSecuriteDossierIn.model_fields}
    valide = TicketSecuriteDossierIn.model_validate(champs)
    return tickets_securite_api.modifier_dossier(
        session,
        portee,
        ref,
        valide.model_dump(),
        set(TicketSecuriteDossierIn.model_fields),
        profil=profil,
        account=account,
        acteur=acteur,
        ecrire_audit=True,
    )


def _ecrire_ticket_correctif(session: Session, contenu: dict, portee, account: Account, acteur: str) -> dict:
    from .routers.tickets import CorrectifFicheUpdate

    champs = CorrectifFicheUpdate.model_validate({c: contenu.get(c) for c in contenu["champs_modifies"]})
    return correctifs.modifier_par_reference(session, portee, str(contenu.get("reference") or ""), champs.model_dump(exclude_unset=True),
                                             account=account, acteur=acteur)


def _ecrire_ticket_correctif_creation(session: Session, systeme: str, contenu: dict, portee, token: ApiToken,
                                      account: Account, acteur: str, preparation) -> dict:
    if not portee.allows(None):
        raise arrivees.Refus(404, "hors perimetre")
    ext_id = contenu["id_externe"]
    if preparation is None or integration.get_link(session, systeme, "ticket", ext_id) is not None:
        return {"resultat": resultats.INCHANGE, "id": None}
    identite = plafond_tickets.Identite(systeme=systeme, actor=acteur, token_id=token.id)
    plafond_tickets.controler(session, identite, "api")
    ticket = correctifs_import.creer_ticket_certfr(session, account, preparation, titre=contenu.get("titre"),
                                                   canal="api", actor_name=acteur)
    session.add(ExternalLink(systeme=systeme, objet="ticket", externe_id=ext_id, kikan_id=ticket.id))
    session.flush()
    plafond_tickets.controler(session, identite, "api", creation_en_cours=True)
    traces = [("ticket_creation", ticket.reference,
               f"nature={ticket.nature_code} criticite={ticket.criticite} avis={preparation.reference}")]
    if preparation.copie:
        traces.append(("ticket_correctif_avis_import", ticket.reference, preparation.reference))
    return {"resultat": resultats.CREE, "id": ticket.id, "reference": ticket.reference, "traces": traces}


def etat_ticket_edition(ticket: Ticket, cor: TicketCorrectif | None) -> str:
    """Empreinte d'etat d'un ticket edite, incluant son suivi correctif et son echeance."""
    suivi = bool(cor and cor.actif)
    return regles.empreinte_etat({
        "statut": ticket.statut,
        "niveau_securite": ticket.niveau_securite,
        "entite_id": ticket.entite_id,
        "nature_code": ticket.nature_code,
        "criticite": ticket.criticite,
        "asset_id": ticket.asset_id,
        "user_id": ticket.user_id,
        "suivi_correctif": suivi,
        "correctif_echeance_le": cor.echeance_le.isoformat() if (suivi and cor.echeance_le) else None,
        "correctif_importance": cor.importance_choisie if suivi else None,
    })


def _ecrire_ticket_edition(session: Session, contenu: dict, portee, account: Account, acteur: str) -> dict:
    ref = str(contenu.get("reference") or "")
    asset_fourni = "asset_id" in contenu
    asset_id = int(contenu["asset_id"]) if asset_fourni and contenu["asset_id"] is not None else None
    if asset_id is not None:
        materiel = tickets_svc.retenir_materiel(session, asset_id)
        if materiel is None or not portee.allows(materiel.entite_id):
            raise arrivees.Refus(404, "Matériel introuvable")
    ticket = session.exec(select(Ticket).where(Ticket.reference == ref, Ticket.anonymise_le.is_(None))
                          .with_for_update().execution_options(populate_existing=True)).first()
    if ticket is None or not portee.allows(ticket.entite_id):
        raise arrivees.Refus(404, "Ticket introuvable")
    if ticket.niveau_securite in ("signale", "incident"):
        raise arrivees.Refus(403, "Ticket sécurité réservé à l'interface informatique")
    if contenu.get("nature_code"):
        nat = session.exec(select(TicketNature).where(TicketNature.code == contenu["nature_code"])).first()
        if nat is not None and nat.signale_securite:
            raise arrivees.RefusDeRole(403, "Nature sécurité réservée à l'interface informatique")
    etat = etat_ticket_edition(ticket, session.get(TicketCorrectif, ticket.id))
    hors_aff_upd = False
    if asset_fourni and asset_id is not None and ticket.user_id is not None and bool(contenu.get("materiel_hors_affectation")):
        from .detentions import detenteur_actuel_actif
        det = detenteur_actuel_actif(session, asset_id)
        hors_aff_upd = bool(det is not None and det != ticket.user_id)
    audit_out: dict[str, str] = {}
    tickets_svc.modifier_ticket(
        session, account, ticket.id,
        nature_code=contenu.get("nature_code"),
        criticite=contenu.get("criticite"),
        asset_id=asset_id,
        asset_fourni=asset_fourni,
        materiel_hors_affectation=bool(contenu.get("materiel_hors_affectation")),
        commit=False,
        audit_out=audit_out,
    )
    traces = []
    if audit_out.get("ticket_correctif_importance"):
        traces.append(("ticket_correctif_importance", ticket.reference, audit_out["ticket_correctif_importance"]))
    if hors_aff_upd and ticket.asset_id is not None and ticket.user_id is not None:
        traces.append(("ticket_materiel_hors_affectation", ticket.reference,
                       f"asset_id={ticket.asset_id} user_id={ticket.user_id}"))
    return {"resultat": resultats.MODIFIE, "id": ticket.id, "reference": ticket.reference, "etat": etat,
            "traces": traces}


def _ecrire(session: Session, conf: Confirmation, token: ApiToken, account: Account, portee) -> dict:
    """Ecriture de l'operation stockee, par la fonction que la route /v1 appelle elle-meme (jamais de mode souple). Un
    changement de statut de besoin, un depart et sa cloture, une remise et un constat de non-restitution, un acces applicatif,
    un report d'echeance et le parametrage suivent les regles du role de la personne, relu au moment du clic."""
    # import tardif : le routeur /v1 depend de ce module
    from .routers.api_v1 import (AccesIn, ArriveeIn, AssetIn, BesoinCorrectionIn, BesoinCreationIn, CorrectionIn,
                                 CorrectionMaterielIn, DepartIn,
                                 NonRestitutionIn, RemiseIn, ReportEcheanceIn, StatutBesoinIn, UserIn)

    genre, systeme, contenu = regles.genre_de(conf.operation), _systeme(token, conf), dict(conf.contenu or {})
    etat_attendu = contenu.pop(ETAT_ATTENDU, None)
    acteur = f"api:{token.nom}"
    if genre in regles.GENRES_TICKETS_SECURITE:
        return _ecrire_tickets_securite(session, genre, contenu, portee, account, _role(account), acteur)
    if genre == "ticket_correctif":
        return _ecrire_ticket_correctif(session, contenu, portee, account, acteur)
    if genre == "ticket_correctif_creation":
        return _ecrire_ticket_correctif_creation(session, systeme, contenu, portee, token, account, acteur,
                                                 session.info.pop("preparation_correctif", None))
    if genre == "ticket_edition":
        return _ecrire_ticket_edition(session, contenu, portee, account, acteur)
    if genre == "ticket_correctif_avis":
        return correctifs.appliquer_avis_relu(session, portee, contenu, session.info.pop(AVIS_RELU, None))
    if genre in regles.GENRES_TICKETS_SUIVI:
        return tickets_suivi_api.ecrire(session, genre, contenu, portee, account)
    if genre in regles.GENRES_CORRECTIF_APPAREILS:
        return correctifs_appareils_api.ecrire(session, genre, contenu, portee, account)
    if genre in regles.GENRES_COMPTES_ENTITES:
        from . import comptes_entites_actions   # import tardif : la brique s'appuie sur le routeur de l'ecran
        return comptes_entites_actions.executer(session, genre, contenu, portee, profil=_role(account), account=account,
                                                token=token, acteur=acteur, etat_attendu=etat_attendu)
    if genre in regles.GENRES_REVUES_RGPD:
        from . import revues_rgpd_actions   # import tardif : la brique s'appuie sur les routeurs de l'ecran
        return revues_rgpd_actions.executer(session, genre, contenu, portee, profil=_role(account), account=account,
                                            acteur=acteur, etat_attendu=etat_attendu)
    if genre in regles.GENRES_ACTIONS:
        from . import connecteurs_actions, exploitation_actions   # import tardif : ces briques s'appuient sur les routeurs
        service = connecteurs_actions if genre in regles.GENRES_CONNECTEURS else exploitation_actions
        return service.executer(session, genre, contenu, portee, profil=_role(account), account=account,
                                             acteur=acteur, etat_attendu=etat_attendu)
    if genre in regles.GENRES_SUPPRESSIONS:
        from . import suppressions_api
        return suppressions_api.executer(session, genre, contenu, portee, profil=_role(account),
                                         etat_attendu=etat_attendu)
    if genre == "materiel_duplication":
        if _role(account) != "informatique":
            raise arrivees.RefusDeRole(403, "Compte informatique requis")
        asset_id = int(contenu["asset_id"])
        modele = session.exec(
            select(Asset).where(Asset.id == asset_id).with_for_update(key_share=True).execution_options(
                populate_existing=True)
        ).first()
        if modele is None or not portee.allows(modele.entite_id):
            raise arrivees.Refus(404, "hors perimetre")
        etat = duplication_materiel.empreinte_modele(modele)
        if not duplication_materiel._propre(modele.type) or etat != etat_attendu:
            raise arrivees.Refus(409, "situation modifiee")
        data = duplication_materiel.DuplicationIn(exemplaires=contenu["exemplaires"], copier_notes=False)
        try:
            crees = duplication_materiel.dupliquer(session, modele, data, permet=portee.allows, source=systeme,
                                                   nommer_detenteur=False)
        except (duplication_materiel.LignesInvalides, IntegrityError) as exc:
            raise arrivees.Refus(409, "situation modifiee") from exc
        return {
            "resultat": resultats.CREE,
            "id": modele.id,
            "etat": etat,
            "journal": duplication_materiel.trace(modele, crees, False),
        }
    if genre in regles.GENRES_APPARENCE_CHARTES:
        return _ecrire_apparence_chartes(session, genre, contenu, portee, account, _role(account), acteur,
                                         etat_attendu=etat_attendu)
    if genre in regles.GENRES_POSTES:
        return _ecrire_postes(session, genre, contenu, portee, account, _role(account), acteur)
    if genre in regles.GENRES_PARAMETRAGE:
        return _ecrire_parametrage(session, genre, contenu, portee, _role(account), acteur)
    if genre == "besoins":
        item = BesoinCreationIn.model_validate(contenu).model_dump()
        return besoins_api.creer_besoin(session, systeme, portee, item, acteur=acteur)
    if genre == "besoins_correction":
        champs = set(contenu) & set(BesoinCorrectionIn.model_fields)
        item = BesoinCorrectionIn.model_validate({c: contenu[c] for c in champs}).model_dump()
        resultat = besoins_api.corriger_besoin(session, portee, int(contenu["besoin_id"]), item, champs, profil=_role(account))
        champs_mod = set(resultat["champs"])
        ecrit = (BesoinCorrectionIn.model_validate({c: resultat[c] for c in champs_mod}).model_dump(mode="json",
                                                                                                    include=champs_mod)
                 if champs_mod else {})
        attendu = {c: v for c, v in contenu.items() if c in BesoinCorrectionIn.model_fields}
        if ecrit != attendu:
            raise ValueError("besoins_correction: ecart entre la carte et l'ecriture")
        return resultat
    if genre == "statuts":
        statut = StatutBesoinIn.model_validate({"statut": contenu.get("statut")}).statut
        return besoins_api.changer_statut(session, portee, int(contenu["besoin_id"]), statut, profil=_role(account),
                                          acteur=acteur)
    if genre == "departs":
        date_sortie = DepartIn.model_validate({"date_sortie": contenu.get("date_sortie")}).date_sortie
        return depart_api.declarer_depart(session, systeme, portee, contenu["id_externe"], date_sortie, profil=_role(account))
    if genre == "clotures":
        return depart_api.cloturer_depart(session, systeme, portee, contenu["id_externe"], profil=_role(account))
    if genre == "remises":
        item = RemiseIn.model_validate({c: contenu.get(c) for c in RemiseIn.model_fields}).model_dump()
        return remise_api.creer_remise(session, systeme, portee, item, profil=_role(account), acteur=acteur)
    if genre == "echanges_preparations":
        from . import preparations_api
        from .routers.api_v1 import PreparationEchangeIn
        item = PreparationEchangeIn.model_validate({c: contenu.get(c) for c in PreparationEchangeIn.model_fields}).model_dump()
        return preparations_api.creer_preparation_echange(session, systeme, portee, item, profil=_role(account), acteur=acteur)
    if genre == "restitutions_preparations":
        from . import preparations_api
        from .routers.api_v1 import PreparationRestitutionIn
        item = PreparationRestitutionIn.model_validate({c: contenu.get(c) for c in PreparationRestitutionIn.model_fields}).model_dump()
        return preparations_api.creer_preparation_restitution(session, systeme, portee, item, profil=_role(account), acteur=acteur)
    if genre == "non_restitutions":
        item = NonRestitutionIn.model_validate({c: contenu.get(c) for c in NonRestitutionIn.model_fields}).model_dump()
        return remise_api.constater(session, portee, int(contenu["remise_id"]), item, profil=_role(account))
    if genre == "acces":
        item = AccesIn.model_validate({c: contenu.get(c) for c in AccesIn.model_fields}).model_dump()
        return acces_api.attribuer(session, systeme, portee, contenu["salarie_id_externe"], item, profil=_role(account),
                                   acteur=acteur)
    if genre == "retraits_acces":
        return acces_api.retirer(session, systeme, portee, int(contenu["acces_id"]), profil=_role(account))
    if genre == "echeances":
        item = ReportEcheanceIn.model_validate({c: contenu.get(c) for c in ReportEcheanceIn.model_fields}).model_dump()
        return echeance_api.reporter(session, systeme, portee, contenu["id_externe"], item, profil=_role(account),
                                     acteur=acteur)
    if genre == "arrivees":
        item = ArriveeIn.model_validate(contenu).model_dump()
        return arrivees.creer_arrivee(session, systeme, portee, item, strict=True, acteur=f"api:{token.nom}")
    if genre == "corrections":
        ext = contenu.pop("id_externe", None)
        champs = CorrectionIn.model_validate(contenu).model_dump(exclude_unset=True)
        return arrivees.corriger_salarie(session, systeme, portee, ext, champs, strict=True)
    if genre == "materiel_correction":
        from . import materiel_correction_api
        asset_id = int(contenu.pop("asset_id"))
        champs = CorrectionMaterielIn.model_validate(contenu).model_dump(exclude_unset=True)
        return materiel_correction_api.corriger_materiel(session, portee, asset_id, champs, strict=True, verifier_valeurs=True)
    item = (UserIn if genre == "users" else AssetIn).model_validate(contenu).model_dump()
    if genre == "users":
        integration.verrouiller_identifiants(session, [item])
    ecrire = integration.upsert_user if genre == "users" else integration.upsert_asset
    return ecrire(session, systeme, portee, item, strict=True)


def _executer(session: Session, conf: Confirmation, token: ApiToken, account: Account) -> dict:
    """Execute l'operation stockee dans un point de sauvegarde ; annule tout si le resultat n'est pas celui affiche, ou si la
    situation relue sous verrou (statut a la creation, valeurs de la fiche) n'est plus celle de la simulation."""
    from .apitoken import token_scope

    portee = regles.intersection_portee(token_scope(session, token), compute_scope(session, account))
    session.info["refs_stockees_confirmation"] = []
    point = session.begin_nested()
    from .exploitation_actions import ActionEchouee

    try:
        resultat = _ecrire(session, conf, token, account, portee)
        session.flush()
    except ActionEchouee:   # action tentee au clic et echouee : rien n'est ecrit, motif neutre (jamais le texte d'erreur)
        point.rollback()
        _refuser(session, conf, regles.Verdict(502, "annulee", regles.exploitation.ACTION_ECHOUEE))
    except arrivees.RefusDeRole:   # permis a la simulation : le role de la personne a change depuis
        point.rollback()
        _nettoyer_refs_stockees(session)
        _refuser(session, conf, regles.Verdict(403, "annulee", "droit_retire"))
    except arrivees.Refus as exc:   # perimetre retire, valeur prise entre-temps... : rien n'est ecrit
        point.rollback()
        _nettoyer_refs_stockees(session)
        motif = "hors perimetre" if exc.code in (403, 404) else exc.message
        _refuser(session, conf, regles.verdict_execution(conf.resultat or "", "refuse", motif))
    except plafond_tickets.PlafondCreationsAtteint:
        point.rollback()
        _nettoyer_refs_stockees(session)
        raise
    except Exception as exc:  # noqa: BLE001  (une valeur prise entre-temps, par exemple : rien n'est ecrit)
        point.rollback()
        _nettoyer_refs_stockees(session)
        if conflit_concurrence.est_conflit(exc):
            raise   # la demande n'est pas en cause : 409 reessayable, la confirmation reste en attente
        return {"resultat": resultats.REFUSE, "id": None}
    verdict = regles.verdict_execution(conf.resultat or "", resultat["resultat"], resultat.get("message"),
                                       id_attendu=conf.objet_id, id_reel=resultat.get("id"),
                                       etat_attendu=(conf.contenu or {}).get(ETAT_ATTENDU), etat_reel=resultat.get("etat"))
    if verdict.code != 200:
        point.rollback()
        _nettoyer_refs_stockees(session)
        _refuser(session, conf, verdict)
    point.commit()
    return resultat


def _audit_clic(genre: str, conf: Confirmation, contenu_avant: dict, resultat: dict, court: str) -> tuple[str, str, str]:
    base = (f"{conf.resultat}=1 via {regles.numero(conf.id)}, operation {conf.operation}, "
            f"empreinte {court}, delegation {conf.delegation_id}")
    if genre in regles.GENRES_REVUES_RGPD or genre in regles.GENRES_COMPTES_ENTITES:
        return regles.action_clic(genre), regles.cible_de(genre, contenu_avant), base
    if genre == "ticket_securite_niveau":
        cible = str(contenu_avant.get("reference") or f"tickets/{conf.reference}")
        return ("api_ticket_securite_niveau", cible,
                f"{contenu_avant.get('niveau_precedent')}->{contenu_avant.get('niveau_securite')} ; {base}")
    if genre == "ticket_securite_suspicion":
        return (regles.action_clic(genre), str(contenu_avant.get("reference")),
                f"{contenu_avant.get('suspicion_precedente')}->{contenu_avant.get('suspicion_securite')} ; {base}")
    if genre == "ticket_securite_dossier":
        cible = str(contenu_avant.get("reference") or f"tickets/{conf.reference}")
        return ("api_ticket_securite_maj", cible,
                f"violation={bool(contenu_avant.get('violation_donnees_potentielle'))} ; {base}")
    if genre == "ticket_correctif_creation":
        return (regles.action_clic(genre), str(resultat.get("reference") or contenu_avant.get("id_externe")),
                f"avis={contenu_avant.get('reference')} ; {base}")
    if genre == "ticket_edition":
        return (regles.action_clic(genre), str(contenu_avant.get("reference")),
                f"champs={','.join(contenu_avant.get('champs_modifies') or ())} ; {base}")
    if genre in ("ticket_correctif", "ticket_correctif_avis"):
        detail = f"champs={','.join(contenu_avant['champs_modifies'])} ; {base}"
        if genre == "ticket_correctif_avis":
            detail = f"{contenu_avant.get('reference_certfr')}, {detail}"
        return regles.action_clic(genre), str(contenu_avant.get("reference")), detail
    if genre == "besoins_correction":
        return regles.action_clic(genre), regles.cible_de(genre, contenu_avant), f"champs={','.join(resultat.get('champs') or [])} ; {base}"
    if genre in regles.GENRES_ACTIONS or genre in regles.GENRES_SUPPRESSIONS:
        return regles.action_clic(genre), regles.cible_de(genre, contenu_avant), base
    if genre == "materiel_duplication":
        detail = f"{resultat['journal']} ; {base}"
        return regles.action_clic(genre), f"assets/{contenu_avant['asset_id']}", detail
    if genre in regles.GENRES_TICKETS_SUIVI:
        detail = f"{resultat['journal']} ; {base}"
        return regles.action_clic(genre), str(contenu_avant.get("reference")), detail
    if genre in regles.GENRES_CORRECTIF_APPAREILS:
        return regles.action_clic(genre), str(contenu_avant.get("reference")), base
    if genre == "fusion_catalogue":
        cat = contenu_avant.get("catalogue", "")
        sources = contenu_avant.get("sources") or []
        cible = contenu_avant.get("cible", "")
        marque = contenu_avant.get("marque")
        materiels = resultat.get("materiels", 0)
        prefixe = f"{marque}: " if marque else ""
        apercu = ", ".join(sources[:5]) + (f" (+{len(sources) - 5})" if len(sources) > 5 else "")
        return (f"api_fusion_{cat}", f"catalogue/{cat}",
                f"{prefixe}{len(sources)} source(s) [{apercu}] -> {cible}, {materiels} materiel(s) ; {base}")
    if genre in ("liste_creation", "liste_modification", "liste_suppression"):
        kind = contenu_avant.get("liste", "")
        slug = kind.replace("-", "_")
        suffix = genre.split("_", 1)[1]
        infos = [contenu_avant.get("nom", "")]
        if genre == "liste_modification":
            infos.append(f"maj={resultat.get('mis_a_jour', 0)}")
        elif genre == "liste_suppression" and kind == "types":
            infos.append(f"couts_supprimes={resultat.get('couts_supprimes', 0)}")
        return (f"api_parametrage_{slug}_{suffix}", f"{kind}/{conf.reference}",
                f"{', '.join(i for i in infos if i)} ; {base}")
    if genre == "parametres_tickets":
        diffs = resultat.get("diffs") or f"cloture_auto={resultat.get('cloture_auto_jours')}j"
        return ("api_parametres_tickets", "parametres/tickets", f"{diffs} ; {base}")
    if genre == "postes_reglages":
        diffs = resultat.get("diffs") or f"max_demandes_en_attente={resultat.get('max_demandes_en_attente')}"
        return ("api_postes_reglages", "parametres/postes/reglages", f"{diffs} ; {base}")
    if genre == "parametres_previsions":
        diffs = resultat.get("diffs") or f"previsions_max_mois={resultat.get('previsions_max_mois')}"
        return ("api_parametres_previsions", "parametres/previsions", f"{diffs} ; {base}")
    if genre == "parametres_renouvellements":
        diffs = resultat.get("diffs") or f"echeance_max_mois={resultat.get('echeance_max_mois')}"
        return ("api_parametres_renouvellements", "parametres/renouvellements", f"{diffs} ; {base}")
    if genre == "parametres_accueil":
        diffs = resultat.get("diffs") or f"jours_sortis_recents={resultat.get('jours_sortis_recents')}j"
        return ("api_parametres_accueil", "parametres/accueil", f"{diffs} ; {base}")
    if genre == "nature_creation":
        return (regles.action_clic(genre), f"natures_ticket/{conf.reference}",
                f"{contenu_avant.get('code', '')} suivi_correctif={bool(resultat.get('suivi_correctif'))} ; {base}")
    if genre == "nature_modification":
        avant_cor = resultat.get("suivi_correctif_precedent", contenu_avant.get("suivi_correctif_precedent"))
        apres_cor = resultat.get("suivi_correctif")
        detail_cor = (
            f" suivi_correctif={avant_cor}->{apres_cor}"
            if avant_cor is not None and apres_cor is not None and avant_cor != apres_cor else ""
        )
        return (regles.action_clic(genre), f"natures_ticket/{conf.reference}",
                f"{contenu_avant.get('code', '')}{detail_cor} ; {base}")
    if genre == "categorie_gammes":
        return (regles.action_clic(genre), f"categories-besoin/{conf.reference}",
                f"{len(resultat.get('gammes') or [])} gamme(s) ; {base}")
    if genre in ("cout_remplacement", "cout_suppression"):
        return (regles.action_clic(genre), f"couts/{conf.reference}",
                f"{contenu_avant.get('type', '')}, {contenu_avant.get('montant')} EUR ; {base}")
    if genre == "materiel_correction":
        champs = ", ".join(resultat.get("champs") or ()) or "aucun"
        return ("api_materiel_correction", f"assets/{conf.reference}", f"champs : {champs} ; {base}")
    return (regles.action_clic(genre), f"{OBJET[genre]}s/{conf.reference}", base)


def _verrou_du_clic(genre: str):
    """Verrou non bloquant fourni par la brique du genre, tenu jusqu'apres le commit (vrai si seul) ; sans verrou : seul."""
    if genre in regles.GENRES_REVUES_RGPD:
        from . import revues_rgpd_actions   # import tardif : la brique s'appuie sur les routeurs de l'ecran
        return revues_rgpd_actions.verrou_du_clic(genre)
    return nullcontext(True)


def _salaries_vises(session: Session, genre: str, conf: Confirmation) -> list[int]:
    """Salaries dont l'action de ce genre peut desactiver ou supprimer le compte de connexion, ou dont une ligne User est
    relue par l'ecriture elle-meme (retrait_anomalies) : dans tous les cas, verrouilles AVANT la ligne Confirmation pour
    respecter l'ordre unique de app/ordre_verrous.py (rang 3 avant rang 6). Lecture SANS verrou : la ligne Confirmation
    n'est pas encore prise, et chaque action relit et recontrole l'etat une fois les verrous acquis."""
    contenu = conf.contenu or {}
    if genre == regles.revues_rgpd.RETRAIT_ANOMALIES:
        ids = [int(i) for i in contenu.get("acces_ids") or ()]
        return list(session.exec(select(UserApplication.user_id).where(UserApplication.id.in_(ids))).all()) if ids else []
    if genre in regles.GENRES_DEPART:
        return [conf.objet_id] if conf.objet_id else []
    if genre == "non_restitutions":
        remise = session.get(Assignment, conf.objet_id) if conf.objet_id else None
        return [remise.user_id] if remise is not None else []
    if genre in ("remises", "echanges_preparations", "restitutions_preparations"):
        token = session.get(ApiToken, conf.token_id)
        ext = contenu.get("salarie_id_externe")
        lien = integration.get_link(session, _systeme(token, conf), "user", ext) if token is not None and ext else None
        return [lien.kikan_id] if lien is not None else []
    if genre == regles.suppressions.SALARIE_SUPPRESSION:
        return [int(contenu.get("user_id") or 0)]
    if genre == regles.suppressions.SALARIES_SUPPRESSION_LOT:
        return [int(i) for i in contenu.get("ids") or ()]
    if genre == regles.connecteurs.IMPORT_ANNULATION:   # salaries crees ou porteurs d'une affectation : avant la confirmation
        from . import import_undo
        lot = session.get(ImportLot, int(contenu.get("lot_id") or 0))
        return import_undo.salaries_du_lot(session, lot) if lot is not None else []
    return []


def _verrouiller_avant_confirmation(session: Session, genre: str, conf: Confirmation, account: Account) -> None:
    """Pour les operations qui touchent aux comptes ou aux jetons, prend les verrous du domaine, du salarie et des comptes (par
    identifiant croissant) AVANT la ligne Confirmation, dans l'ordre unique de app/ordre_verrous.py : l'ecran et le crochet
    _fin_automatique_des_delegations prennent le compte, puis les confirmations. La fiche correctif, le niveau de securite d'un
    ticket et la decision sur une demande de poste prennent le compte de la personne (FOR KEY SHARE) ; les autres genres ne le
    prennent pas avant (ce qui reste a aligner : app/ordre_verrous.py)."""
    if genre in regles.GENRES_COMPTES_ENTITES:
        from . import comptes_entites_actions
        comptes_entites_actions.verrouiller_avant_clic(session, genre, conf.contenu, account)
        return
    # Commentaire, qualification ou decision signes : le compte se prend avant la confirmation et la ligne ecrite.
    if genre in ("ticket_correctif", "ticket_correctif_creation", "ticket_edition", "ticket_securite_niveau",
                 "poste_demande_acceptation", "poste_demande_refus", *regles.GENRES_TICKETS_SUIVI,
                 "ticket_correctif_appareil_maj", "ticket_correctif_deploiement"):
        tickets_svc.retenir_comptes(session, account.id)
        return
    salaries = _salaries_vises(session, genre, conf)
    if salaries:   # le delegant et le compte du salarie ensemble, car une desactivation annule les confirmations du delegant
        ordre_verrous.verrouiller_salaries_et_comptes(session, salaries, comptes_ids=[account.id])


RAPPORT_PAR_LIGNE = ("retires", "refuses")   # retrait_anomalies : jamais de donnee personnelle (ids techniques, raisons neutres)


def _traces_du_clic(conf: Confirmation, token: ApiToken, account: Account, contenu_avant: dict, resultat: dict,
                    ip: str | None) -> list[dict]:
    """Ce que le journal garde d'un clic reussi : les traces metier, la trace de l'ecriture, puis la validation."""
    genre, acteur = regles.genre_de(conf.operation), f"api:{token.nom}"
    court, personne = conf.empreinte[:8], account.username
    action, cible, detail = _audit_clic(genre, conf, contenu_avant, resultat, court)
    if genre in regles.GENRES_ACCES:
        detail = f"{resultat['journal']} ; {detail}"
    metier = [trace(acteur, a, target=c, confirme_par=personne, detail=d) for a, c, d in resultat.get("traces") or ()]
    return metier + [
        trace(acteur, action, target=cible, ip=ip, confirme_par=personne, detail=detail),
        trace(acteur, "confirmation_validee", target=f"confirmations/{conf.id}", status=200, ip=ip, confirme_par=personne,
              detail=f"reference {conf.reference}, operation {conf.operation}, empreinte {court}")]


AVIS_RELU = "avis_relu_avant_verrous"
AVIS_INJOIGNABLE = "Service CERT-FR injoignable : rien n'a été écrit, réessayez"


def _relire_avis_avant_verrous(session: Session, conf: Confirmation, account: Account) -> None:
    """Carte d'actualisation d'un avis : l'avis se relit ici, avant tout verrou (aucun appel externe sous verrou ; la relecture
    termine la transaction). L'ecriture, sous verrou, le compare a l'empreinte de la carte. Aucun appel pour une carte qui
    n'est plus en attente, un compte sans le droit ou un import coupe : le clic sera refuse sans cela."""
    session.info.pop(AVIS_RELU, None)
    token = session.get(ApiToken, conf.token_id)
    droits = regles.droits_effectifs(token.droits, _role(account), token.roles_delegants) \
        if token is not None and jeton_assistant_utilisable(token, account) else frozenset()
    if (regles.statut_lu(conf.statut, conf.expire_le, utcnow()) != "en_attente"
            or regles.DROIT_ECRITURE["ticket_correctif_avis"] not in droits or not tickets_svc.correctif_import_certfr(session)):
        return
    reference, cle = str((conf.contenu or {}).get("reference_certfr") or ""), f"compte:{account.id}"
    copie, erreur = correctifs_import.relire(session, reference, cle=cle)
    if erreur is not None or copie is None:
        raise HTTPException(503, AVIS_INJOIGNABLE)
    session.info[AVIS_RELU] = copie


def _executer_et_valider(session: Session, conf: Confirmation, token: ApiToken, account: Account, contenu_avant: dict,
                         ip: str | None) -> dict:
    """Execute l'operation sous verrou deja acquis le cas echeant, marque la confirmation validee et valide en base, action et
    traces ensemble. Journal occupe : JournalOccupe (503), rien n'est ecrit et la confirmation reste a valider."""
    genre = regles.genre_de(conf.operation)
    with traces_reportees(session) as ecrites_par_les_services:
        resultat = _executer(session, conf, token, account)
    if resultat.get("id") is None:
        _nettoyer_refs_stockees(session)
        _refuser(session, conf, regles.Verdict(409, "annulee", "situation_modifiee"))
    conf.statut, conf.resultat, conf.reference = "validee", resultat["resultat"], str(resultat["id"])
    # Rapport par ligne (retires/refuses) : contrairement a `contenu`, effet_detail survit a _effacer pour que la
    # relecture /v1 et le recu du clic le montrent aussi longtemps apres l'ecriture (revue PR #571).
    conf.effet_detail = {c: resultat[c] for c in RAPPORT_PAR_LIGNE if c in resultat} or None
    _effacer(conf)
    session.add(conf)
    try:
        traces = ecrites_par_les_services + _traces_du_clic(conf, token, account, contenu_avant, resultat, ip)
        if genre in ESSAIS_EXTERNES:
            ranger_dans_la_transaction(session, traces)
        elif genre in GENRES_LONGS:
            sceller(session, traces, attente_sec=ATTENTE_GENRES_LONGS_SEC)
        else:
            sceller(session, traces)
        session.commit()
    except Exception as exc:
        session.rollback()
        if getattr(exc, "connection_invalidated", False):
            if session.info.pop("refs_stockees_confirmation", None):
                log.warning("Connexion perdue au commit (%s) : fichiers de charte conserves", type(exc).__name__)
        else:
            _nettoyer_refs_stockees(session)
        raise
    return resultat


def valider(session: Session, conf_id: str, clic: Clic, taches=None) -> dict:
    """Clic = ecriture par Kikan, sous verrous ordonnes (brique -> comptes -> ligne Confirmation) : un second clic ou une
    revocation concurrente passent avant ou apres, jamais en interblocage, et le perdant recoit 409."""
    account = clic.account
    conf_initiale = _de_ce_compte(session, conf_id, account, verrou=False)
    porter_jeton(conf_initiale.token_id)   # la requete est une session de personne : les traces `api:` sont celles de ce jeton
    genre = regles.genre_de(conf_initiale.operation)
    preparation = None
    if genre == "ticket_correctif_creation":
        from .apitoken import token_scope
        token_init = session.get(ApiToken, conf_initiale.token_id)
        deleg_init = session.get(ApiDelegation, conf_initiale.delegation_id)
        maintenant_init = utcnow()
        droits_init = regles.droits_effectifs(token_init.droits, _role(account), token_init.roles_delegants) \
            if jeton_assistant_utilisable(token_init, account) else frozenset()
        verdict_init = regles.verdict_clic(
            statut=conf_initiale.statut, expire_le=conf_initiale.expire_le, maintenant=maintenant_init,
            jti_confirmation=conf_initiale.jti, jti_session=clic.jti,
            delegation_active=deleg_init is not None and delegation_active(session, deleg_init, maintenant_init),
            empreinte_stockee=conf_initiale.empreinte, empreinte_envoyee=clic.empreinte,
            empreinte_recalculee=regles.empreinte(conf_initiale.operation, conf_initiale.cible,
                                                  conf_initiale.contenu or {}, conf_initiale.version_contrat),
            droit_present=regles.DROIT_ECRITURE[genre] in droits_init)
        contenu_init = dict(conf_initiale.contenu or {})
        portee_init = regles.intersection_portee(token_scope(session, token_init), compute_scope(session, account))
        if (verdict_init.code == 200 and portee_init.allows(None)
                and integration.get_link(session, _systeme(token_init, conf_initiale), "ticket",
                                         contenu_init["id_externe"]) is None):
            preparation = correctifs_import.preparer(session, contenu_init["reference"],
                                                     cle=f"jeton:{conf_initiale.token_id}")
    if genre == "ticket_correctif_avis":
        _relire_avis_avant_verrous(session, conf_initiale, account)
    _verrouiller_avant_confirmation(session, genre, conf_initiale, account)
    conf = _de_ce_compte(session, conf_id, account, verrou=True)
    token = session.get(ApiToken, conf.token_id)
    delegation = session.get(ApiDelegation, conf.delegation_id)
    maintenant = utcnow()
    genre = regles.genre_de(conf.operation)
    droits = regles.droits_effectifs(token.droits, _role(account), token.roles_delegants) \
        if jeton_assistant_utilisable(token, account) else frozenset()
    verdict = regles.verdict_clic(
        statut=conf.statut, expire_le=conf.expire_le, maintenant=maintenant, jti_confirmation=conf.jti, jti_session=clic.jti,
        delegation_active=delegation is not None and delegation_active(session, delegation, maintenant),
        empreinte_stockee=conf.empreinte, empreinte_envoyee=clic.empreinte,
        empreinte_recalculee=regles.empreinte(conf.operation, conf.cible, conf.contenu or {}, conf.version_contrat),
        droit_present=regles.DROIT_ECRITURE[genre] in droits)
    if verdict.code != 200:
        _refuser(session, conf, verdict)
    contenu_avant = dict(conf.contenu or {})
    with _verrou_du_clic(genre) as seul:
        if not seul:   # meme ecriture deja en cours ailleurs (ecran ou /v1) : refus immediat, rien d'ecrit ni de trace
            _refuser(session, conf, regles.Verdict(409, "annulee", "situation_modifiee"))
        if preparation is not None:
            session.info["preparation_correctif"] = preparation
        try:
            resultat = _executer_et_valider(session, conf, token, account, contenu_avant, clic.ip)
        except plafond_tickets.PlafondCreationsAtteint as refus:
            session.rollback()
            plafond_tickets.tracer(plafond_tickets.Identite(systeme=_systeme(token, conf), actor=f"api:{token.nom}",
                                                            token_id=token.id), refus)
            raise
        finally:
            session.info.pop("preparation_correctif", None)
    session.info.pop("refs_stockees_confirmation", None)
    if resultat.get("piece_jointe_a_supprimer"):
        from . import attachments as att_svc
        pj = resultat["piece_jointe_a_supprimer"]
        att_svc.supprimer_fichier_piece_jointe_apres_commit(session, pj["storage_ref"], pj["sha256"])
    if resultat.get("deplacer_quarantaine"):
        from . import purge as purge_svc
        purge_svc.deplacer_en_attente(session, account.username)
    if taches is not None and resultat.get("demande_mail_id"):
        taches.add_task(postes_demandes.envoyer_mail_traitement, int(resultat["demande_mail_id"]))
    if taches is not None and resultat.get("alerte_securite"):
        alerte = resultat["alerte_securite"]
        taches.add_task(
            tickets_svc.alerter_securite_en_fond,
            int(alerte["ticket_id"]),
            str(alerte["reference"]),
            str(alerte["criticite"]),
            str(alerte["evenement"]),
            list(alerte["destinataires"]),
        )
    if taches is not None and resultat.get("avis_ticket"):
        taches.add_task(resultat["avis_ticket"])
    if taches is not None and resultat.get("tache_exploitation"):
        from . import connecteurs_actions, exploitation_actions
        service = connecteurs_actions if genre in regles.GENRES_CONNECTEURS else exploitation_actions
        taches.add_task(service.executer_tache, resultat["tache_exploitation"], resultat.get("options") or {},
                        f"api:{token.nom}", account.username)
    return {"id": conf.id, "numero": regles.numero(conf.id), "statut": conf.statut, "operation": conf.operation,
            "libelle": regles.OPERATIONS.get(conf.operation, conf.operation), "resultat": conf.resultat,
            "reference": conf.reference, "valide_par": account.username, "valide_le": conf.termine_le,
            "propose_par": token.nom, "empreinte": conf.empreinte, "empreinte_courte": regles.forme_courte(conf.empreinte),
            "retires": resultat.get("retires"), "refuses": resultat.get("refuses")}


def refuser(session: Session, conf_id: str, account: Account, *, signaler: bool, ip: str | None = None) -> dict:
    """Refus par la personne (sans motif saisi). signaler : "je n'ai pas demande cette action", alerte l'informatique."""
    conf = _de_ce_compte(session, conf_id, account, verrou=True)
    if regles.statut_lu(conf.statut, conf.expire_le, utcnow()) == "expiree":
        _refuser(session, conf, regles.Verdict(410, "expiree" if conf.statut == "en_attente" else None))
    if conf.statut != "en_attente":
        _refuser(session, conf, regles.Verdict(409))
    token = session.get(ApiToken, conf.token_id)
    porter_jeton(conf.token_id)
    _terminer(session, conf, "refusee")
    action = "confirmation_signalee" if signaler else "confirmation_refusee"
    detail = f"operation {conf.operation}, empreinte {conf.empreinte[:8]}"
    audit_en_file(session, f"api:{token.nom}" if token else "api", action, target=f"confirmations/{conf.id}", status=200, ip=ip,
                  confirme_par=account.username,
                  detail=detail + (", refus avec \"je n'ai pas demande cette action\", alerte envoyee a l'informatique"
                                   if signaler else ""))
    session.commit()
    return vue_carte(session, conf.id, account)


def alerter_signalement(conf_id: str, username: str, jeton: str, operation: str) -> bool:
    """E-mail a l'informatique (comptes informatique et adresse de liste) : aucune donnee de salarie ; tache de fond."""
    from .db import engine_annexe   # import tardif : la configuration (secret) n'est pas exigee par les tests unitaires
    from .i18n import tr
    from .langue import LANGUE_DEFAUT, langue_instance
    from .reminders import report_recipients
    try:
        # Tache de fond : la requete tient encore sa connexion. Lecture courte sur le pool annexe, envoi SMTP sans connexion.
        with Session(engine_annexe) as session:
            cfg = mailer.load_config(session)
            destinataires = report_recipients(session, cfg) if cfg.actif and cfg.pret else []
            langue = langue_instance(session) if destinataires else LANGUE_DEFAUT
        if not destinataires:
            return False
        sujet = tr("mails_securite.assistant_signalement.sujet", langue)
        corps = tr("mails_securite.assistant_signalement.corps", langue, echappement=mailer.echapper_parametre,
                   username=username, jeton=jeton, numero=regles.numero(conf_id), operation=operation)
        for adresse in destinataires:
            mailer.send(cfg, [adresse], sujet, corps)
        return True
    except Exception as exc:  # noqa: BLE001  (une alerte en echec ne change pas le refus, deja trace)
        log.warning("Alerte de confirmation signalee non envoyee : %s", type(exc).__name__)
        return False


# --- Compteur et purge ---

def compteur(session: Session, account: Account) -> dict:
    return {"en_attente": len(a_valider(session, account)), "delegations_actives": delegations_actives(session, account),
            "assistants_disponibles": len(assistants_disponibles(session, account))}


def purger(session: Session, maintenant: datetime | None = None) -> dict:
    """Planificateur (toutes les 5 minutes) : expire les confirmations echues (contenu efface), supprime les lignes
    expirees au-dela de la conservation technique (A4) et les delegations expirees hors fenetre de relecture (A3) et
    au-dela de A4. Ne supprime jamais une ligne encore valide ni encore lisible au titre d'A3."""
    maintenant = maintenant or utcnow()
    expirees = 0
    for conf in session.exec(select(Confirmation).where(Confirmation.statut == "en_attente",
                                                       Confirmation.expire_le <= maintenant).with_for_update(skip_locked=True)).all():
        _terminer(session, conf, "expiree")
        expirees += 1
    conservation = timedelta(hours=durees_jetons_assistant.conservation_technique_heures(session))
    fenetre_fin = timedelta(minutes=durees_jetons_assistant.delegation_fin_visible_min(session))
    limite = maintenant - conservation
    limite_fin = maintenant - fenetre_fin
    limite_delegation = min(limite, limite_fin)
    supprimees = 0
    for conf in session.exec(
        select(Confirmation).where(
            Confirmation.statut != "en_attente",
            Confirmation.expire_le <= maintenant,
            Confirmation.cree_le < limite,
        )
    ).all():
        session.delete(conf)
        supprimees += 1
    session.flush()
    from . import preparations_service
    preparations_service.expirer_et_purger(session, maintenant=maintenant)
    delegations_restantes = set(session.exec(select(Confirmation.delegation_id).distinct()).all())
    for d in session.exec(
        select(ApiDelegation).where(
            ApiDelegation.expire_le < limite_delegation,
            or_(ApiDelegation.terminee_le.is_(None), ApiDelegation.terminee_le < limite_fin),
        )
    ).all():
        if d.id not in delegations_restantes:
            session.delete(d)
    session.commit()
    return {"expirees": expirees, "supprimees": supprimees}
