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

"""Demandes d'ajout de poste (lot 0b-2).

- Demandent : les roles rh et informatique (interface) et les jetons d'API ayant le droit postes_demande ; la demande
  n'ajoute rien a la liste. Doublon (poste actif ou demande en attente du meme libelle, sans accents ni casse) : refuse (409).
  Une demande faite par un jeton est rattachee a un compte, qui en est le demandeur : celui qui lui a delegue la conversation
  (jeton assistant, et seul son assistant la relit) ou celui qui l'a cree (jeton outil) ; ce compte ne peut donc pas la
  valider lui-meme (confirme par l'utilisateur le 30/11/2026). Createur supprime : demande sans compte, comme avant. Au plus
  MAX_EN_ATTENTE demandes en attente par compte, ou par jeton outil (429, message neutre).
- Valide : le role informatique seulement ; personne ne traite sa propre demande (controle cote serveur). Accepter cree le
  poste (libelle corrigeable, code propose, alias) ; refuser accepte un commentaire court, visible du demandeur.
- Prevenir : le compte demandeur voit le traitement dans l'application (notification a sa prochaine page) et recoit un e-mail
  minimal si l'envoi est configure ; un jeton n'est pas prevenu, il lit le statut par l'API (ses demandes seulement).
- RGPD : libelle, motif (200 caracteres, texte libre pouvant contenir un nom malgre la consigne), compte ou jeton
  demandeur. Purge automatique des demandes traitees (statut != en_attente) N mois apres traite_le (defaut 12 mois,
  reglable 1 a 60 mois ; repli sur cree_le si traite_le est vide), et des demandes en attente (statut == en_attente)
  max(N, 12) mois apres cree_le. Le journal d'audit ne garde ni le motif ni le commentaire.
"""
import logging
from datetime import datetime

from sqlalchemy import and_, delete, func, or_
from sqlmodel import Session, select

from . import appsettings, mailer, postes, purge
from .audit import audit_scelle
from .i18n import tr
from .langue import LANGUE_DEFAUT, langue_instance
from .models import Account, ApiToken, PosteDemande, utcnow

log = logging.getLogger("kikan.postes")

MAX_MOTIF = 200
MAX_EN_ATTENTE = 10        # valeur par defaut : demandes en attente par compte demandeur (ou par jeton outil)
MAX_EN_ATTENTE_KEY = "postes_demandes_max_en_attente"
MAX_EN_ATTENTE_MIN = 1
MAX_EN_ATTENTE_MAX = 50
VERROU_POSTES_REGLAGES = 4_100_823
RETENTION_KEY = "retention_demandes_poste_mois"
RETENTION_DEFAUT_MOIS = 12
RETENTION_MIN_MOIS = 1
RETENTION_MAX_MOIS = 60
STATUTS = ("en_attente", "acceptee", "refusee", "annulee")


def max_en_attente(session: Session) -> int:
    """Nombre maximal de demandes en attente par demandeur ou jeton outil (1 a 50, defaut 10, illisible -> 10)."""
    return appsettings.lire_entier(
        appsettings.get(session, MAX_EN_ATTENTE_KEY),
        MAX_EN_ATTENTE, MAX_EN_ATTENTE_MIN, MAX_EN_ATTENTE_MAX,
        illisible=MAX_EN_ATTENTE,
    )


def retention_mois(session: Session) -> int:
    """Duree de conservation des demandes de poste en mois (1 a 60, defaut 12, illisible -> 12)."""
    return appsettings.lire_entier(
        appsettings.get(session, RETENTION_KEY),
        RETENTION_DEFAUT_MOIS, RETENTION_MIN_MOIS, RETENTION_MAX_MOIS,
        illisible=RETENTION_DEFAUT_MOIS,
    )


class DemandeInterdite(postes.RefusPrevu, PermissionError):
    """Traitement refuse a ce compte (sa propre demande) : 403."""


class DemandeIntrouvable(LookupError):
    """Demande inconnue ou d'un autre demandeur : 404 identique dans les deux cas."""


class TropDeDemandes(postes.RefusPrevu, ValueError):
    """Plafond de demandes en attente atteint pour ce demandeur : 429, sans detail."""


TROP_DE_DEMANDES = "Trop de demandes en attente : attendez leur traitement avant d'en faire une autre"


def nettoyer_texte_court(valeur, champ: str) -> str | None:
    """Motif ou commentaire : facultatif, 200 caracteres au plus, sans caractere de controle ; espaces reduits."""
    if valeur is None:
        return None
    if not isinstance(valeur, str):
        raise postes.PosteInvalide(f"{champ} : texte attendu")
    if postes.a_controle(valeur):
        raise postes.PosteInvalide(f"{champ} : caractères de contrôle refusés")
    texte = " ".join(valeur.split())
    if len(texte) > MAX_MOTIF:
        raise postes.PosteInvalide(f"{champ} : {MAX_MOTIF} caractères maximum")
    return texte or None


def _poste_existant(session: Session, libelle: str):
    voulu = postes.cle(libelle)
    for poste in postes.actifs(session):
        if voulu in postes.noms(poste.code, poste.libelle, poste.alias):
            return poste
    return None


def _demande_en_attente(session: Session, libelle: str) -> PosteDemande | None:
    voulu = postes.cle(libelle)
    for d in session.exec(select(PosteDemande).where(PosteDemande.statut == "en_attente")).all():
        if postes.cle(d.libelle_propose) == voulu:
            return d
    return None


def _en_attente_du_plafond(session: Session, account_id: int | None, token_id: int | None, jeton_outil: bool) -> int:
    """Demandes en attente qui comptent dans le plafond : celles du jeton outil (meme rattachees a son createur), sinon celles
    du compte demandeur, y compris par son assistant, mais pas celles de ses jetons outil (chacun a son propre plafond)."""
    stmt = (select(func.count()).select_from(PosteDemande)
            .outerjoin(ApiToken, ApiToken.id == PosteDemande.demande_par_token_id)
            .where(PosteDemande.statut == "en_attente"))
    if jeton_outil:
        stmt = stmt.where(PosteDemande.demande_par_token_id == token_id)
    else:
        stmt = stmt.where(PosteDemande.demande_par_account_id == account_id,
                          or_(ApiToken.id.is_(None), ApiToken.confirmation_requise.is_(True)))
    return session.exec(stmt).one()


def compte_createur(session: Session, token: ApiToken) -> Account | None:
    """Compte qui a cree le jeton, d'apres sa cle etrangere stable cree_par_account_id.

    Les jetons anterieurs a la migration 0036 ont ete rattaches une seule fois lors de la migration. On ne se replie pas sur
    l'identifiant textuel cree_par : si le compte createur a ete supprime (ON DELETE SET NULL -> NULL) puis son identifiant
    reutilise par une autre personne, la demande ne doit pas etre rattachee au nouveau compte."""
    if token.cree_par_account_id is None:
        return None
    return session.get(Account, token.cree_par_account_id)


def creer(session: Session, libelle, motif, *, account_id: int | None = None, token_id: int | None = None,
          jeton_outil: bool = False) -> PosteDemande:
    """Nouvelle demande en attente. account_id : compte demandeur, ou compte rattache a la demande d'un jeton (token_id) ;
    jeton_outil : le plafond est celui du jeton, pas celui de son createur.
    429 au-dela du plafond, 422 si invalide, 409 si le poste existe deja ou si une demande est deja en attente."""
    # Verrou de qui porte le plafond (jeton outil, sinon compte) : deux demandes simultanees sont comptees l'une apres l'autre.
    if jeton_outil:
        session.exec(select(ApiToken.id).where(ApiToken.id == token_id).with_for_update()).one()
    else:
        session.exec(select(Account.id).where(Account.id == account_id).with_for_update()).one()
    if _en_attente_du_plafond(session, account_id, token_id, jeton_outil) >= max_en_attente(session):
        raise TropDeDemandes(TROP_DE_DEMANDES)
    libelle = postes.nettoyer_libelle(libelle)
    motif = nettoyer_texte_court(motif, "Motif")
    existant = _poste_existant(session, libelle)
    if existant is not None:
        raise postes.PosteConflit(f"Ce poste existe déjà : {existant.libelle} ({existant.code})")
    if _demande_en_attente(session, libelle) is not None:
        raise postes.PosteConflit("Une demande est déjà en attente pour ce libellé")
    demande = PosteDemande(libelle_propose=libelle, motif=motif, demande_par_account_id=account_id, demande_par_token_id=token_id)
    session.add(demande)
    session.flush()
    return demande


def _a_traiter(demande: PosteDemande, account: Account) -> None:
    if demande.statut != "en_attente":
        raise postes.PosteConflit("Demande déjà traitée")
    if demande.demande_par_account_id is not None and demande.demande_par_account_id == account.id:
        raise DemandeInterdite("Vous ne pouvez pas traiter votre propre demande (y compris celle d'un jeton que vous avez créé "
                               "ou délégué) : un autre compte informatique doit le faire")


def accepter(session: Session, demande: PosteDemande, account: Account, *, libelle, code=None, alias=None,
             commentaire=None) -> PosteDemande:
    """Cree le poste (libelle corrigeable) et clot la demande ; rien n'est ecrit si le poste est refuse (409, 422)."""
    _a_traiter(demande, account)
    commentaire = nettoyer_texte_court(commentaire, "Commentaire")
    poste = postes.creer(session, libelle, code, alias)
    demande.statut, demande.code_poste_cree = "acceptee", poste.code
    demande.traite_par_account_id, demande.traite_le, demande.commentaire = account.id, utcnow(), commentaire
    session.add(demande)
    session.flush()
    return demande


def refuser(session: Session, demande: PosteDemande, account: Account, commentaire=None) -> PosteDemande:
    _a_traiter(demande, account)
    demande.statut, demande.commentaire = "refusee", nettoyer_texte_court(commentaire, "Commentaire")
    demande.traite_par_account_id, demande.traite_le = account.id, utcnow()
    session.add(demande)
    session.flush()
    return demande


def annuler(session: Session, demande_id: int, account: Account) -> PosteDemande:
    """Le compte demandeur retire sa demande en attente, y compris celle faite pour lui par son assistant : elle ne compte
    plus dans son plafond. Toute autre demande : 404 comme une inconnue ; deja traitee : 409."""
    demande = session.exec(select(PosteDemande).where(PosteDemande.id == demande_id,
                                                      PosteDemande.demande_par_account_id == account.id)
                           .with_for_update()).first()
    if demande is None:
        raise DemandeIntrouvable("Demande introuvable")
    if demande.statut != "en_attente":
        raise postes.PosteConflit("Demande déjà traitée")
    maintenant = utcnow()
    demande.statut, demande.traite_par_account_id, demande.traite_le = "annulee", account.id, maintenant
    demande.vu_le = maintenant   # retiree par le demandeur lui-meme : rien a lui signaler
    session.add(demande)
    session.flush()
    return demande


def _limite_purge(mois: int, now: datetime | None = None) -> datetime:
    maintenant = now or utcnow()
    return datetime.combine(purge.add_months(maintenant.date(), -mois), maintenant.time())


def _filtre_traitees(mois: int, now: datetime | None = None):
    """Demandes traitees purgeables : N mois apres traite_le (repli sur cree_le si traite_le est vide)."""
    limite = _limite_purge(mois, now)
    return and_(
        PosteDemande.statut != "en_attente",
        func.coalesce(PosteDemande.traite_le, PosteDemande.cree_le) < limite,
    )


def _filtre_en_attente(mois: int, now: datetime | None = None):
    """Demandes en attente purgeables : max(N, 12) mois apres cree_le."""
    limite_attente = _limite_purge(max(mois, RETENTION_DEFAUT_MOIS), now)
    return and_(
        PosteDemande.statut == "en_attente",
        PosteDemande.cree_le < limite_attente,
    )


def _filtre_purge(mois: int, now: datetime | None = None):
    """Filtre des demandes de poste purgeables (traitees apres N mois, en attente apres max(N, 12) mois)."""
    return or_(_filtre_traitees(mois, now), _filtre_en_attente(mois, now))


def compter_a_purger_detail(session: Session, mois: int, now: datetime | None = None) -> dict[str, int]:
    """Detail des demandes qui seraient effacees si la conservation etait reglee a `mois` mois."""
    traitees = int(session.exec(select(func.count()).select_from(PosteDemande).where(_filtre_traitees(mois, now))).one() or 0)
    en_attente = int(session.exec(select(func.count()).select_from(PosteDemande).where(_filtre_en_attente(mois, now))).one() or 0)
    return {"total": traitees + en_attente, "traitees": traitees, "en_attente": en_attente}


def compter_a_purger(session: Session, mois: int, now: datetime | None = None) -> int:
    """Nombre total de demandes qui seraient effacees si la conservation etait reglee a `mois` mois."""
    return compter_a_purger_detail(session, mois, now)["total"]


def purger(session: Session, now: datetime | None = None) -> int:
    """Efface les demandes de poste au-dela de la duree de conservation reglee (defaut 12 mois ; en attente : max(N, 12))."""
    mois = retention_mois(session)
    res = session.exec(delete(PosteDemande).where(_filtre_purge(mois, now)))
    purgees = res.rowcount or 0
    if purgees:
        audit_scelle(session, "systeme", "postes_demandes_purge", detail=f"{purgees} demande(s)")
    session.commit()
    return purgees


# --- Vues ---

def _noms_comptes(session: Session, ids: set[int]) -> dict[int, str]:
    if not ids:
        return {}
    return {a.id: a.username for a in session.exec(select(Account).where(Account.id.in_(ids))).all()}


def _noms_jetons(session: Session, ids: set[int]) -> dict[int, str]:
    if not ids:
        return {}
    return {t.id: t.nom for t in session.exec(select(ApiToken).where(ApiToken.id.in_(ids))).all()}


def vue_demandeur(d: PosteDemande) -> dict:
    """Ce que voit le demandeur (compte ou jeton) : sa demande, la decision et le commentaire ; ni motif d'autrui ni validateur."""
    return {"id": d.id, "libelle_propose": d.libelle_propose, "statut": d.statut, "cree_le": d.cree_le, "traite_le": d.traite_le,
            "code_poste": d.code_poste_cree, "commentaire": d.commentaire}


def vues_validateur(session: Session, demandes: list[PosteDemande], account: Account) -> list[dict]:
    """Table du role informatique : demandeur (identifiant du compte, ou nom du jeton, jamais sa valeur), validateur, motif."""
    comptes = _noms_comptes(session, {i for d in demandes for i in (d.demande_par_account_id, d.traite_par_account_id) if i})
    jetons = _noms_jetons(session, {d.demande_par_token_id for d in demandes if d.demande_par_token_id})
    vues = []
    for d in demandes:
        if d.demande_par_token_id:
            par = "jeton : " + jetons.get(d.demande_par_token_id, "supprimé")
            if d.demande_par_account_id:
                par += " pour " + comptes.get(d.demande_par_account_id, "compte supprimé")
        else:
            par = comptes.get(d.demande_par_account_id, "compte supprimé")
        vues.append({**vue_demandeur(d), "motif": d.motif, "demande_par": par,
                     "la_mienne": d.demande_par_account_id is not None and d.demande_par_account_id == account.id,
                     "traite_par": comptes.get(d.traite_par_account_id) if d.traite_par_account_id else None})
    return vues


# --- Prevenir le compte demandeur ---

def message_traitement(d: PosteDemande, langue: str = LANGUE_DEFAUT) -> str:
    """Texte minimal (notification et e-mail) : libelle, decision, commentaire eventuel ; aucune donnee de salarie."""
    if d.statut == "acceptee":
        texte = tr("mails_exploitation.poste.msg_acceptee", langue, libelle=d.libelle_propose, code=d.code_poste_cree)
    elif d.statut == "annulee":
        return tr("mails_exploitation.poste.msg_annulee", langue, libelle=d.libelle_propose)
    else:
        texte = tr("mails_exploitation.poste.msg_refusee", langue, libelle=d.libelle_propose)
    return texte + (tr("mails_exploitation.poste.commentaire", langue, commentaire=d.commentaire) if d.commentaire else "")


def envoyer_mail_traitement(demande_id: int) -> bool:
    """E-mail au compte demandeur si l'envoi est configure et que le compte a une adresse ; tache de fond, jamais bloquante."""
    from .db import engine_annexe   # import tardif : la configuration (secret) n'est pas exigee par les tests unitaires
    try:
        # Tache de fond : la requete tient encore sa connexion. Lecture courte sur le pool annexe, envoi SMTP sans connexion.
        with Session(engine_annexe) as session:
            d = session.get(PosteDemande, demande_id)
            if d is None or d.statut == "en_attente" or not d.demande_par_account_id:
                return False
            compte = session.get(Account, d.demande_par_account_id)
            if compte is None or not compte.actif or not mailer.valid_address((compte.email or "").strip()):
                return False
            cfg = mailer.load_config(session)
            if not cfg.actif or not cfg.pret:
                return False
            langue = langue_instance(session)
            base = (mailer.public_url() or "").strip().rstrip("/")
            corps = "\n".join([
                message_traitement(d, langue=langue),
                "",
                tr("mails_exploitation.poste.consulter", langue, base=base) if base else "",
                tr("mails_exploitation.poste.pied", langue),
            ])
            cle_sujet = "mails_exploitation.poste.sujet_acceptee" if d.statut == "acceptee" else "mails_exploitation.poste.sujet_refusee"
            sujet = tr(cle_sujet, langue)
            adresse = compte.email.strip()
        mailer.send(cfg, [adresse], sujet, corps)
        return True
    except Exception as exc:  # noqa: BLE001  (un e-mail en echec ne change pas la decision)
        log.warning("E-mail de demande de poste %s non envoye : %s", demande_id, type(exc).__name__)
        return False
