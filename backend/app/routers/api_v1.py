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

"""API d'integration /v1 : un outil externe pousse du materiel et des salaries vers Kikan avec un jeton.

Authentification par jeton d'API uniquement (pas de session). Idempotent (cle : id_externe), jamais de suppression, lots de
100 elements au plus, simulation avec ?dry_run=1. Voir docs/API.md.
"""
import base64
import binascii
from contextlib import contextmanager
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal

from fastapi import APIRouter, BackgroundTasks, Depends, File, HTTPException, Path, Query, Request, Response, UploadFile
from fastapi.responses import JSONResponse
from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StrictBool, StrictInt, StringConstraints, field_validator, model_validator
from sqlalchemy import func
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.orm import defer
from sqlmodel import Session, select

from .. import (acces_api, acces_regles, acces_service, anti_flood, apparence_chartes_api, arrivees, attachments as att_svc, audit_attente,
                besoins_api, confirmation_regles as regles, confirmations, depart_api, depart_regles, depart_service,
                accueil_service, campagnes, correctifs, durees_reglages, edr_propositions, echeance_api, echeance_regles, expediteur_inconnu,
               integration, parametrage_api, parametrage_regles, parametrage_service,
               pdf_template, postes, postes_api, postes_demandes, preparations_api, recherche, referentiels, remise_api, remise_regles,
               plafond_tickets, remise_service, resultats, tickets as tickets_svc, tickets_securite_api, tickets_suivi_api)
from ..accents import echapper_like, replier, sql_replier
from ..asset_catalog import AssetCatalog
from ..docname import jour_local, normaliser_acronyme
from ..apitoken import CONFIRMATION_REQUISE, MAX_BATCH, ApiAuth, api_auth
from ..audit import LECTURE_NON_TRACEE, JournalOccupe, audit, audit_en_file, audit_lecture, audit_scelle, sceller, trace
from ..auth import client_ip
from ..rules import CHAMPS_D_ACCES
from ..besoins_regles import OUVERTS
from ..db import get_session
from .. import lectures_api as lectures, lectures_regles
from .. import audit_revues_api as revues_api, audit_revues_regles as revues_regles, revue_acces, revue_periode
from .. import exploitation_api, exploitation_regles
from .. import connecteurs_api, connecteurs_regles, sso as sso_svc, sso_policy
from .. import exploitation_actions, exploitation_actions_regles as actions_regles
from .. import connecteurs_actions, connecteurs_actions_regles as connecteurs_regles_actions
from .. import revues_rgpd_actions, revues_rgpd_actions_regles as revues_rgpd_regles
from .. import comptes_entites_actions, comptes_entites_regles
from .. import appsettings, duplication_materiel, edr_import, edr_socle, edr_sync, materiel_correction_api, suppressions_api, suppressions_regles, vm_import, vm_service
from .. import certfr_veille_service, conflit_concurrence
from .certfr_veille import AvisProposesOut
from .. import correctifs_import
from .correctifs import ActualisationIn, ApercuCorrectifIn, CorrectifImportIn
from ..lecture_minimisee import voit_service_et_dates
from ..models import (MOTIFS_NON_RESTITUTION, ApiTokenScope, Application, Asset, AssetStatus, Assignment, AssignmentAsset, Besoin,
                      CoutRemplacement, EmployeeStatus, Entite, ExternalLink, HorodatageUTC, PosteDemande, PreparationMouvement,
                      Ticket, TicketComment, TicketCorrectif, TicketNature, User, utcnow)
from ..scope import restreindre_entite
from .arrivee import parcours_arrivee
from . import assets as assets_ui, previsions, renouvellements, reports, stats, tickets as tickets_ui
from . import audit_log, glpi_admin as glpi_ui, revue_periode as revue_periode_ui, revues as revues_ui, rgpd as rgpd_ui
from . import (apropos as apropos_ui, backup_admin as backup_ui, mail_admin as mail_ui, parametres as parametres_ui,
               storage_admin as storage_ui)
from . import glpi_admin as glpi_ui, import_data as import_ui, ldap_admin as ldap_ui, webhooks_api as webhooks_ui
from . import auth as comptes_ui, entites as entites_ui, integrations as jetons_ui
from .parcours import parcours_depart_salarie

router = APIRouter(prefix="/v1", tags=["api-v1"])

# Version du contrat /v1 (docs/api/openapi-v1.json), distincte de la version de l'application. Majeure : rupture
# (champ retire, type change, route retiree) ; mineure : ajout compatible ; correctif : documentation seule.
# La CI (tache "Contrat API v1") refuse une rupture sans montee majeure et un ajout sans montee mineure.
API_V1_VERSION = "1.103.0"


def _verifier_decalage(v: int) -> int:
    # Borne int32 PostgreSQL validee par AfterValidator sur les routes /v1 historiques pour ne pas ajouter `maximum` au
    # schema OpenAPI (ce qu'oasdiff classerait en rupture majeure) tout en renvoyant un 422 propre.
    if v > 2_147_483_647:
        raise ValueError("Le décalage ne peut pas dépasser 2 147 483 647")
    return v


DecalageHistorique = Annotated[int, Query(ge=0), AfterValidator(_verifier_decalage)]


# --- Modeles de sortie : ils decrivent les reponses existantes, sans en changer les champs ---

class Erreur(BaseModel):
    detail: str = Field(description="Message d'erreur en francais, sans donnee personnelle")


RETRY_AFTER = {"Retry-After": {"description": "Secondes a attendre avant de reessayer", "schema": {"type": "integer"}}}
TOTAL_HEADER = {"X-Total-Count": {"description": "Nombre total d'elements avant pagination", "schema": {"type": "integer"}}}


def _erreurs(codes: dict[int, str] | None = None) -> dict:
    """Reponses d'erreur documentees : 401, 429 et 503 pour toute route /v1, plus les codes propres a la route."""
    descriptions = {401: "Jeton d'API absent, invalide, revoque ou expire ; jeton assistant : delegation X-Kikan-Delegation "
                         "absente, invalide ou terminee",
                    429: "Trop de requetes pour ce jeton : reessayez apres le delai Retry-After (une minute)",
                    503: "Service momentanement surcharge (connexions a la base occupees) : reessayez apres le delai Retry-After",
                    **(codes or {})}
    reponses = {code: {"model": Erreur, "description": texte} for code, texte in sorted(descriptions.items())}
    for code in (429, 503):
        reponses[code]["headers"] = RETRY_AFTER
    return reponses


DROIT_INSUFFISANT = "Droit insuffisant pour ce jeton"
# 503 des lectures tracees avant l'envoi (audit.audit_lecture).
LECTURE_503 = ("Service momentanement surcharge, ou lecture impossible a tracer au journal d'audit (aucune donnee rendue) : "
               "reessayez apres le delai Retry-After")
MAX_IDS_TRACES = 50
ECRITURE_REFUSEE = ("Droit insuffisant pour ce jeton ; jeton assistant : confirmation_requise (ecriture sans simulation, "
                    "par lot ou non confirmable)")
TROP_EN_ATTENTE = (f"Trop de requetes pour ce jeton ; jeton assistant : deja {regles.MAX_EN_ATTENTE} confirmations en attente "
                   "pour la personne (une correction de la meme cible reste possible)")
PLAFOND_CREATIONS_TICKETS = ("Trop de requetes pour ce jeton (Retry-After : une minute) ; canal e-mail : plafond de creations par expediteur "
                             "atteint (Retry-After : de 1 a 3600 secondes), ou plafond par source de jeton atteint (60 par heure pour email "
                             "par defaut, reglable ; Retry-After : secondes avant la prochaine place, une heure au plus). "
                             "Rejouer un id_externe deja cree n'est ni compte ni refuse.")
INTROUVABLE = "Introuvable ou hors perimetre du jeton (l'existence n'est jamais revelee)"
# Contrat de PUT /v1/users/{id_externe} : la liaison d'une fiche existante (integration.upsert_user, integration.match_user).
LIER_SALARIE = ("Lie une fiche existante sans creer de doublon : si cet id_externe n'est pas encore lie, Kikan cherche une fiche "
                "par matricule, puis par e-mail, puis par nom et prenom dans le perimetre du jeton (dans ce dernier cas, "
                "envoyer homonyme = lier). La fiche trouvee est rattachee a cet id_externe (resultat lie) et seuls ses champs "
                "vides sont completes : une valeur deja renseignee n'est jamais ecrasee (champs_ignores). Aucune fiche trouvee : "
                "creation (nom et prenom requis). Fiche deja liee a un autre id_externe de ce systeme : conflit ; fiche hors "
                "perimetre : refuse. Une fiche creee a l'ecran ou par import n'a pas d'id_externe : la lier ici la rend "
                "atteignable par les routes par salarie.")
FICHE_NON_LIEE = ("Une fiche creee a l'ecran ou par import n'a pas d'id_externe pour ce jeton : la lier d'abord par "
                  "PUT /v1/users/{id_externe} (droit users_ecriture) avec son matricule ou son e-mail, sans doublon.")
TICKET_SECURITE = ("Droit insuffisant pour ce jeton, ou ticket de securite (niveau signale ou incident) : "
                   "ecriture reservee a l'interface informatique")


def _droit(*droits: str) -> dict:
    """Droit(s) du jeton exige(s) par la route, lisible(s) par machine dans le contrat (x-kikan-droit). Un seul droit :
    chaine (auth.need) ; plusieurs : liste, route ouverte par l'un OU l'autre (auth.need_un, issue #483)."""
    return {"x-kikan-droit": droits[0] if len(droits) == 1 else list(droits)}


def _droits_cumules(*droits: str) -> dict:
    """Droits cumules (ET) : garde x-kikan-droit sur la premiere garde et annonce tous les droits requis."""
    return {"x-kikan-droit": droits[0], "x-kikan-droits-cumules": list(droits)}


class MeOut(BaseModel):
    nom: str
    source: str = Field(description="Systeme d'origine du jeton : cle des identifiants externes")
    droits: list[str]
    expire_le: date
    perimetre: Literal["global"] | list[str] = Field(description="\"global\" ou liste des codes d'entite autorises")
    api_version: str = Field(description="Version du contrat /v1 (semver)")
    usage: Literal["outil", "assistant"] = Field(description=(
        "outil : ecrit directement ; assistant : toute ecriture est simulee puis validee par la personne dans Kikan. "
        "Pour un assistant, droits et perimetre sont deja limites a ceux de la personne qui a delegue la conversation"))


class AssetOut(BaseModel):
    id: int
    id_externe: str | None = Field(description="Identifiant externe pour la source du jeton, null si non lie ; jeton "
                                   "assistant : identifiant propre a la personne qui a delegue la conversation (celui d'un "
                                   "collegue ou d'un autre systeme n'apparait pas)")
    type: str | None
    marque: str | None
    modele: str | None
    numero_serie: str | None
    identifiant_interne: str | None
    statut: str = Field(description="Valeurs : " + ", ".join(s.value for s in AssetStatus))
    entite_code: str | None


class UserOut(BaseModel):
    id: int
    id_externe: str | None = Field(description="Identifiant externe pour la source du jeton, null si non lie ; jeton "
                                   "assistant : identifiant propre a la personne qui a delegue la conversation (celui d'un "
                                   "collegue ou d'un autre systeme n'apparait pas)")
    matricule: str | None
    nom: str
    prenom: str
    email: str | None
    service: str | None
    statut: str = Field(description="Valeurs : " + ", ".join(s.value for s in EmployeeStatus))
    entite_code: str | None
    code_poste: str | None = Field(description="Code du poste (GET /v1/referentiels/postes), null si aucun")


class UserDetailOut(UserOut):
    date_arrivee: date | None
    date_sortie: date | None = Field(description="Date de sortie declaree, null si aucun depart")
    acronyme: str | None = Field(description="3 lettres (nom des documents scelles)")


class EtapeParcoursOut(BaseModel):
    cle: Literal["fiche", "besoins", "preparation", "remise", "acces"]
    titre: str
    qui: str = Field(description="Qui agit : RH, Informatique, RH ou Informatique")
    etat: Literal["fait", "en_cours", "a_faire"]
    detail: str


class ProchaineActionOut(BaseModel):
    etape: str
    qui: Literal["rh", "informatique", "rh_ou_informatique"]
    texte: str


class BesoinParcoursOut(BaseModel):
    id: int
    categorie: str
    gamme: str | None
    quantite: int
    statut: Literal["demande", "en_preparation", "satisfait", "annule"]


class JournalParcoursOut(BaseModel):
    quand: str = Field(description="Horodatage ISO 8601 (UTC)")
    texte: str = Field(description="Evenement, sans nom de compte ni numero de serie")


class ParcoursArriveeOut(BaseModel):
    id_externe: str
    statut: str = Field(description="Valeurs : " + ", ".join(s.value for s in EmployeeStatus))
    date_arrivee: date | None
    etapes: list[EtapeParcoursOut]
    etape_courante: str | None = Field(description="Premiere etape non faite, null si tout est fait")
    prochaine_action: ProchaineActionOut | None
    besoins: list[BesoinParcoursOut]
    journal: list[JournalParcoursOut] = Field(description="12 derniers evenements, du plus recent au plus ancien")


class ChampRecapitulatif(BaseModel):
    champ: str
    libelle: str
    valeur: str | None = Field(description="Valeur normalisee, null si non renseignee")


class ConfirmationProposeeOut(BaseModel):
    id: str = Field(description="Identifiant de la confirmation : relire GET /v1/confirmations/{id} pour connaitre la decision")
    statut: Literal["en_attente"]
    operation: str = Field(description="Valeurs : " + ", ".join(regles.OPERATIONS))
    empreinte: str = Field(description="SHA-256 de l'operation et du contenu normalise : la personne valide exactement ce contenu")
    expire_le: HorodatageUTC = Field(description="UTC ; sans clic avant cette heure, la confirmation expire et rien n'est ecrit")
    recapitulatif: list[ChampRecapitulatif] = Field(description="Tous les champs de l'operation tels que Kikan les montrera")


class RetraitAnomalieRefusOut(BaseModel):
    acces_id: int
    raison: str


class ConfirmationStatutOut(BaseModel):
    id: str
    operation: str = Field(description="Valeurs : " + ", ".join(regles.OPERATIONS))
    statut: Literal["en_attente", "validee", "refusee", "expiree", "annulee"] = Field(description=(
        "validee : ecrit par Kikan au clic ; refusee : decision de la personne ; expiree : pas de clic a temps ; annulee : "
        "remplacee, conversation terminee, droit retire, contenu ou situation change (voir motif). Rien n'est ecrit sauf validee"))
    motif: str | None = Field(description="Annulee seulement. Valeurs : " + ", ".join(regles.MOTIFS_ANNULATION))
    expire_le: HorodatageUTC
    resultat: Literal[resultats.RESULTATS_RELUS] | None = Field(description=(
        "Validee seulement : resultat de l'ecriture ; null aussi pour un effet hors de ces valeurs (retrait : voir effet)"))
    effet: Literal[resultats.EFFETS] | None = Field(default=None, description=(
        "Validee seulement : ce que Kikan a ecrit (supprime : retrait d'un acces applicatif). Contrat 1.12.0"))
    reference: str | None = Field(description="Validee seulement : identifiant Kikan de l'element ecrit (meme valeur a chaque relecture)")
    retires: list[int] | None = Field(default=None, description=(
        "retrait_anomalies validee seulement : identifiants des acces retires (rapport par ligne, null pour les autres "
        "operations). Contrat 1.43.0"))
    refuses: list[RetraitAnomalieRefusOut] | None = Field(default=None, description=(
        "retrait_anomalies validee seulement : acces non retires (deja retires ou sans anomalie) avec leur raison, null "
        "pour les autres operations. Contrat 1.43.0"))


class ResultatElement(BaseModel):
    id_externe: str | None
    resultat: Literal["cree", "modifie", "inchange", "lie", "conflit", "refuse"]
    id: int | None = Field(description="Identifiant Kikan, null en simulation ou si refuse")
    message: str | None = Field(default=None, description="Present seulement si utile (motif de refus ou de conflit)")
    champs_ignores: list[str] | None = Field(default=None, description="Present seulement si des champs ont ete ignores")
    code: Literal["modification_concurrente"] | None = Field(default=None, description=(
        "Present seulement si l'element a ete refuse parce qu'une autre ecriture etait en cours (a renvoyer tel quel)"))
    confirmation: ConfirmationProposeeOut | None = Field(default=None, description=(
        "Jeton assistant seulement, simulation d'un resultat cree, modifie ou lie : confirmation a faire valider par la personne"))


class LotOut(BaseModel):
    simulation: bool
    resume: dict[str, int] = Field(description="Nombre d'elements par resultat")
    resultats: list[ResultatElement]


class NatureOut(BaseModel):
    code: str
    libelle: str
    signale_securite: bool
    suivi_correctif: bool = False


class ElementReferentiel(BaseModel):
    code: str = Field(description="Valeur a envoyer telle quelle dans les ecritures (service, type, nature, entite_code, code_poste)")
    libelle: str
    alias: list[str] = Field(description="Postes : autres noms du poste et anciens codes ; vide pour les autres types")
    gammes: list[str] = Field(description="Categories de besoin : gammes proposees (champ gamme d'un besoin) ; vide sinon")


class ReferentielOut(BaseModel):
    type: str = Field(description="Valeurs : " + ", ".join(referentiels.TYPES))
    version: str = Field(description="Empreinte de la liste : change a chaque modification ; reprise dans l'en-tete ETag")
    elements: list[ElementReferentiel] = Field(description="Valeurs actives ; entites : celles du perimetre du jeton seulement")


class ElementReferentielComplet(BaseModel):
    id: int
    code: str = Field(description="Valeur a envoyer telle quelle dans les ecritures (service, type, code_poste)")
    libelle: str
    actif: bool
    utilise: int = Field(description="Nombre d'elements qui utilisent cette valeur (actifs, salaries ou besoins)")
    alias: list[str] = Field(description="Postes : autres noms du poste et anciens codes ; vide pour les autres types")
    gammes: list[str] = Field(description="Categories de besoin : gammes proposees ; vide sinon")


class ReferentielCompletOut(BaseModel):
    type: str = Field(description="Valeurs : " + ", ".join(referentiels.TYPES_COMPLETS))
    version: str = Field(description="Empreinte de la liste complete : change a chaque modification ; reprise dans l'en-tete ETag")
    elements: list[ElementReferentielComplet] = Field(description="Toutes les valeurs (actives et desactivees) avec leur usage")


class DemandePosteIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    libelle: str = Field(min_length=1, max_length=100, description="Libelle propose ; refuse (409) si un poste actif ou une demande en attente le porte deja")
    motif: str | None = Field(default=None, max_length=200, description="Besoin, jamais le nom d'un salarie (aucune donnee personnelle)")


class DemandePosteOut(BaseModel):
    id: int
    statut: Literal["en_attente"]


class DemandePosteDetailOut(BaseModel):
    id: int
    libelle_propose: str
    statut: Literal["en_attente", "acceptee", "refusee"]
    cree_le: HorodatageUTC
    traite_le: HorodatageUTC | None
    code_poste: str | None = Field(description="Code du poste cree si la demande est acceptee (a envoyer dans code_poste)")
    commentaire: str | None = Field(description="Commentaire de l'informatique (refus ou acceptation), sans donnee personnelle")


class CommentaireOut(BaseModel):
    id: int
    interne: bool
    contenu: str
    cree_le: HorodatageUTC


class TicketCorrectifOut(BaseModel):
    actif: bool
    importance_choisie: str | None = Field(default=None, description="Null tant que l'informatique n'a pas choisi l'importance")
    delai_court_jours: int
    delai_long_jours: int
    alerte_avant_jours: int
    echeance_le: date
    alerte_le: date | None = None
    jours_restants: int
    depasse: bool


class TicketOut(BaseModel):
    id: int
    reference: str
    id_externe: str | None
    entite_code: str | None
    nature_code: str
    criticite: str = Field(description="Valeurs : " + ", ".join(tickets_svc.CRITICITES))
    statut: str = Field(description="Valeurs : " + ", ".join(tickets_svc.STATUTS))
    canal: str = Field(description="Valeurs : " + ", ".join(tickets_svc.CANAUX))
    demandeur_verifie: bool
    niveau_securite: str = Field(description="Valeurs : " + ", ".join(tickets_svc.NIVEAUX_SECURITE))
    nb_mails: int = Field(description="Mails regroupes dans ce ticket (le premier compris) : 1 hors campagne ; une campagne "
                                      "de masse compte pour un seul ticket, les mails suivants n'en creent pas")
    texte_masque: bool = Field(description="Vrai pour un ticket de securite : titre, description et commentaires masques")
    titre: str | None
    description: str | None
    correctif: TicketCorrectifOut | None = Field(default=None, description="Suivi d'echeance d'un ticket de correctif de securite actif ; null pour les autres tickets")
    cree_le: HorodatageUTC
    resolu_le: HorodatageUTC | None
    ferme_le: HorodatageUTC | None
    maj_le: HorodatageUTC
    maj_publique_le: HorodatageUTC | None


class TicketDetailOut(TicketOut):
    commentaires: list[CommentaireOut] = Field(description="Vide pour un ticket de securite ; internes seulement avec tickets_interne")


class TicketEcritureOut(BaseModel):
    simulation: bool
    resultat: Literal["cree", "modifie", "inchange"]
    id: int | None
    reference: str | None = Field(description="Null pour une creation simulee")
    id_externe: str
    canal: str
    demandeur_verifie: bool
    regroupe: bool = Field(default=False, description=(
        "Vrai pour un mail d'une campagne deja ouverte (meme objet, meme domaine d'expediteur, meme entite, dans la fenetre "
        "reglee) : aucun ticket cree, resultat = modifie, id et reference sont ceux du ticket parent"))
    nb_mails: int | None = Field(default=None, description="Mails du ticket parent apres ce mail, seulement si regroupe")


class CommentaireCreeOut(BaseModel):
    id: int
    interne: bool
    cree_le: HorodatageUTC


class PieceJointeOut(BaseModel):
    id: int
    nom: str
    mime_type: str
    taille: int = Field(description="Taille en octets")
    cree_le: HorodatageUTC


class AssetIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id_externe: str = Field(min_length=1, max_length=100)
    type: str = Field(min_length=1, max_length=100)
    marque: str | None = Field(default=None, max_length=100)
    modele: str | None = Field(default=None, max_length=100)
    numero_serie: str | None = Field(default=None, max_length=100)
    identifiant_interne: str | None = Field(default=None, max_length=100)
    date_achat: date | None = None
    fin_garantie: date | None = None
    echeance_renouvellement: date | None = Field(default=None, description=(
        "Ecrite a la creation seulement : ni passee, ni au-dela de l'échéance maximale réglée (5 ans par défaut) (sinon PUT 422, element refuse dans un lot). Sur un "
        "materiel existant, elle n'est jamais ecrite : une valeur differente est signalee dans champs_ignores ; la changer "
        "passe par POST /v1/assets/{id_externe}/report-echeance"))
    entite_code: str | None = Field(default=None, max_length=100)
    notes: str | None = Field(default=None, max_length=500)


class UserIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id_externe: str = Field(min_length=1, max_length=100)
    matricule: str | None = Field(default=None, max_length=50)
    nom: str | None = Field(default=None, max_length=200)
    prenom: str | None = Field(default=None, max_length=200)
    email: str | None = Field(default=None, max_length=200)
    service: str | None = Field(default=None, max_length=100)
    date_arrivee: date | None = None
    entite_code: str | None = Field(default=None, max_length=100)
    code_poste: str | None = Field(default=None, max_length=100, description=(
        "Code d'un poste actif (GET /v1/referentiels/postes) ; un ancien code ou un alias est accepte et enregistre sous le code. "
        "Inconnu ou desactive : resultat refuse avec un jeton strict, champ ignore (champs_ignores) avec un jeton souple"))
    homonyme: str | None = Field(default=None, pattern="^(lier|creer)$")  # decision si un salarie porte deja ce nom


def _acronyme_valide(valeur: str | None) -> str | None:
    try:
        return normaliser_acronyme(valeur)
    except ValueError as exc:
        raise ValueError("acronyme : exactement 3 lettres") from exc


class BesoinSouhaiteIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    categorie: str = Field(min_length=1, max_length=100, description="Categorie de besoin active (GET /v1/referentiels/categories-besoin)")
    gamme: str | None = Field(default=None, max_length=40, description="Gamme proposee pour cette categorie, facultative")
    quantite: int = Field(default=1, ge=1, le=20)
    commentaire: str | None = Field(default=None, max_length=200, description="Precision utile, sans donnee personnelle")
    date_souhaitee: date | None = Field(default=None, description="Par defaut : date d'arrivee")


class ArriveeIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id_externe: str = Field(min_length=1, max_length=100, description="Cle de l'arrivee : la renvoyer ne cree jamais de doublon")
    nom: str = Field(min_length=1, max_length=200)
    prenom: str = Field(min_length=1, max_length=200)
    date_arrivee: date = Field(description="Future : statut prevu ; aujourd'hui ou passee : actif")
    matricule: str | None = Field(default=None, max_length=50)
    email: str | None = Field(default=None, max_length=200)
    service: str | None = Field(default=None, max_length=100)
    entite_code: str | None = Field(default=None, max_length=100, description="Obligatoire pour un jeton limite a des entites")
    code_poste: str | None = Field(default=None, max_length=100, description="Code d'un poste actif (GET /v1/referentiels/postes)")
    acronyme: str | None = Field(default=None, max_length=10, description="3 lettres ; par defaut initiale du prenom et 2 lettres du nom")
    homonyme: Literal["creer"] | None = Field(default=None, description=(
        "creer : creer une autre fiche meme si un salarie du perimetre porte ce nom et ce prenom (sinon 409)"))
    besoins: list[BesoinSouhaiteIn] = Field(default_factory=list, max_length=20, description="Besoins de materiel souhaites")

    @field_validator("acronyme")
    @classmethod
    def _acronyme(cls, valeur: str | None) -> str | None:
        return _acronyme_valide(valeur)


class ArriveeOut(BaseModel):
    simulation: bool
    resultat: Literal["cree", "inchange"] = Field(description="inchange : cet id_externe est deja enregistre, rien n'est ecrit")
    id: int | None = Field(description="Identifiant Kikan du salarie, null en simulation d'une creation")
    id_externe: str
    statut: str = Field(description="Statut de la fiche : prevu ou actif a la creation ; valeur actuelle si inchange")
    besoins: list[int] = Field(description="Identifiants des besoins crees (vide en simulation ou si inchange)")
    champs_ignores: list[str] | None = Field(default=None, description="Present seulement si des champs ont ete ignores (jeton souple)")
    confirmation: ConfirmationProposeeOut | None = Field(default=None, description=(
        "Jeton assistant seulement, simulation d'une creation : confirmation a faire valider par la personne"))


class CorrectionIn(BaseModel):
    """Champs a corriger : chaque champ envoye remplace la valeur de la fiche (null efface un champ facultatif) ; un champ
    absent n'est pas touche."""
    model_config = ConfigDict(extra="forbid")
    nom: str | None = Field(default=None, max_length=200, description="Ne peut pas etre vide")
    prenom: str | None = Field(default=None, max_length=200, description="Ne peut pas etre vide")
    matricule: str | None = Field(default=None, max_length=50)
    email: str | None = Field(default=None, max_length=200)
    service: str | None = Field(default=None, max_length=100)
    entite_code: str | None = Field(default=None, max_length=100)
    code_poste: str | None = Field(default=None, max_length=100)
    date_arrivee: date | None = None
    acronyme: str | None = Field(default=None, max_length=10, description="3 lettres, jamais vide")
    statut: Literal["prevu", "actif"] | None = Field(default=None, description=(
        "Seulement entre prevu et actif ; le depart et la sortie suivent leur propre parcours (409)"))

    @field_validator("acronyme")
    @classmethod
    def _acronyme(cls, valeur: str | None) -> str | None:
        return _acronyme_valide(valeur)


class CorrectionOut(BaseModel):
    simulation: bool
    resultat: Literal["modifie", "inchange"]
    id: int = Field(description="Identifiant Kikan du salarie")
    id_externe: str
    champs: list[str] = Field(description="Noms des champs qui changent (jamais leurs valeurs)")
    champs_ignores: list[str] | None = Field(default=None, description="Present seulement si des champs ont ete ignores (jeton souple)")
    confirmation: ConfirmationProposeeOut | None = Field(default=None, description=(
        "Jeton assistant seulement, simulation d'une modification : confirmation a faire valider par la personne"))


class CorrectionMaterielIn(BaseModel):
    """Champs d'un materiel a corriger : chaque champ envoye remplace la valeur (null efface un champ facultatif) ; un champ
    absent n'est pas touche. Le champ notes reste a l'ecran."""
    model_config = ConfigDict(extra="forbid")
    type: str | None = Field(default=None, max_length=100, description="Type actif du referentiel (jamais vide)")
    marque: str | None = Field(default=None, max_length=100)
    modele: str | None = Field(default=None, max_length=100)
    numero_serie: str | None = Field(default=None, max_length=100)
    identifiant_interne: str | None = Field(default=None, max_length=100)
    date_achat: date | None = None
    fin_garantie: date | None = None
    entite_code: str | None = Field(default=None, max_length=100)
    statut: Literal["stock"] | None = Field(default=None, description=(
        "Remise en stock seulement depuis le statut rendu (409 sinon ; reforme -> stock reste a l'ecran)"))


class CorrectionMaterielOut(BaseModel):
    simulation: bool
    resultat: Literal["modifie", "inchange"]
    id: int = Field(description="Identifiant Kikan du materiel")
    champs: list[str] = Field(description="Noms des champs qui changent (jamais leurs valeurs)")
    confirmation: ConfirmationProposeeOut | None = Field(default=None, description=(
        "Confirmation a faire valider par la personne (presente si resultat = modifie)"))


StatutBesoin = Literal["demande", "en_preparation", "satisfait", "annule"]


class BesoinOut(BaseModel):
    id: int = Field(description="Identifiant Kikan du besoin (changement de statut)")
    id_externe: str | None = Field(description="Identifiant externe du besoin pour ce jeton, null s'il a ete saisi ailleurs")
    salarie_id_externe: str | None = Field(description=(
        "Identifiant externe du salarie pour ce jeton, null s'il n'est pas lie (l'identifiant interne du salarie n'est pas "
        "donne : lier la fiche avec PUT /v1/users/{id_externe})"))
    entite_code: str | None
    categorie: str
    gamme: str | None
    quantite: int
    commentaire: str | None = Field(description=(
        "Precision saisie avec le besoin (interface ou API), sans donnee personnelle par consigne de saisie : ni nom, ni "
        "sante, ni situation personnelle"))
    date_souhaitee: date | None
    statut: StatutBesoin
    cree_le: HorodatageUTC = Field(description="UTC")
    maj_le: HorodatageUTC = Field(description="UTC")


class BesoinCreationIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id_externe: str = Field(min_length=1, max_length=100, description="Cle du besoin : le renvoyer ne cree jamais de doublon")
    salarie_id_externe: str = Field(min_length=1, max_length=100, description="id_externe d'un salarie du perimetre")
    categorie: str = Field(min_length=1, max_length=100, description="Categorie de besoin active (GET /v1/referentiels/categories-besoin)")
    gamme: str | None = Field(default=None, max_length=40, description="Une des gammes de la categorie (referentiel, champ gammes), facultative")
    quantite: int = Field(default=1, ge=1, le=20)
    commentaire: str | None = Field(default=None, max_length=200, description="Precision utile, sans donnee personnelle")
    date_souhaitee: date | None = Field(default=None, description="Par defaut : date d'arrivee du salarie")


class BesoinCreeOut(BaseModel):
    simulation: bool
    resultat: Literal["cree", "inchange"] = Field(description="inchange : cet id_externe est deja enregistre, rien n'est ecrit")
    id: int | None = Field(description="Identifiant Kikan du besoin, null en simulation d'une creation")
    id_externe: str
    statut: StatutBesoin = Field(description="demande a la creation ; valeur actuelle si inchange")
    date_souhaitee: date | None
    confirmation: ConfirmationProposeeOut | None = Field(default=None, description=(
        "Jeton assistant seulement, simulation d'une creation : confirmation a faire valider par la personne"))


class StatutBesoinIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    statut: StatutBesoin = Field(description=(
        "Jeton outil : demande <-> en_preparation, ou annule. Jeton assistant : regles du role de la personne (rh : annule, "
        "et seulement depuis demande). satisfait : toujours 409, il ne resulte que d'une remise"))


class StatutBesoinOut(BaseModel):
    simulation: bool
    resultat: Literal["modifie"]
    id: int = Field(description="Identifiant Kikan du besoin")
    statut: StatutBesoin = Field(description="Statut apres l'ecriture (ou annonce en simulation)")
    statut_precedent: StatutBesoin
    confirmation: ConfirmationProposeeOut | None = Field(default=None, description=(
        "Jeton assistant seulement, simulation : confirmation a faire valider par la personne"))


class BesoinCorrectionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    categorie: str | None = Field(default=None, min_length=1, max_length=100,
                                  description="Categorie de besoin active (GET /v1/referentiels/categories-besoin)")
    gamme: str | None = Field(default=None, max_length=40, description="Gamme de la categorie (null pour effacer)")
    quantite: StrictInt | None = Field(default=None, ge=1, le=20)
    commentaire: str | None = Field(default=None, max_length=200, description="Precision utile, sans donnee personnelle (null pour effacer)")
    date_souhaitee: date | None = Field(default=None, description="Date souhaitee (null pour effacer)")

    @field_validator("categorie", "quantite")
    @classmethod
    def _non_nul(cls, v):
        if v is None:
            raise ValueError("Ce champ ne peut pas etre nul")
        return v

    @model_validator(mode="after")
    def _au_moins_un_champ(self):
        if not self.model_fields_set:
            raise ValueError("Au moins un champ a corriger est requis")
        return self


class BesoinCorrigeOut(BaseModel):
    simulation: bool
    resultat: Literal["modifie", "inchange"]
    id: int = Field(description="Identifiant Kikan du besoin")
    statut: StatutBesoin
    champs: list[str] = Field(description="Noms des champs modifies (vide si inchange)")
    confirmation: ConfirmationProposeeOut | None = Field(default=None, description=(
        "Jeton assistant seulement, simulation d'une modification : confirmation a faire valider par la personne"))


class DepartIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    date_sortie: date = Field(description="Date de sortie ; redeclarer un depart en cours corrige cette date")


class DepartOut(BaseModel):
    simulation: bool
    resultat: Literal["modifie", "inchange"] = Field(description="inchange : depart deja declare a cette date, rien n'est ecrit")
    id_externe: str
    statut: Literal["en_depart"]
    statut_precedent: str = Field(description="Statut avant la declaration. Valeurs : "
                                  + ", ".join(s.value for s in EmployeeStatus))
    date_sortie: date
    nb_materiels_detenus: int = Field(description=(
        "Materiel encore affecte, a recuperer (detail : GET /v1/users/{id_externe}/materiel-detenu)"))
    confirmation: ConfirmationProposeeOut | None = Field(default=None, description=(
        "Jeton assistant seulement, simulation d'une declaration : confirmation a faire valider par la personne"))


class ClotureOut(BaseModel):
    simulation: bool
    resultat: Literal["modifie"]
    id_externe: str
    statut: Literal["sorti"]
    statut_precedent: Literal["en_depart"]
    date_sortie: date | None
    confirmation: ConfirmationProposeeOut | None = Field(default=None, description=(
        "Jeton assistant seulement, simulation d'une cloture : confirmation a faire valider par la personne"))


class MaterielDetenuOut(BaseModel):
    id: int
    id_externe: str | None = Field(description="Identifiant externe du materiel pour ce jeton, null si non lie")
    type: str | None
    marque: str | None
    modele: str | None
    numero_serie: str | None
    identifiant_interne: str | None


class EtapeDepartOut(BaseModel):
    cle: Literal["depart", "materiel", "restitution", "acces", "sorti"]
    titre: str
    qui: str = Field(description="Qui agit : RH ou informatique, ou Automatique")
    etat: Literal["fait", "courante", "a_venir", "sans_objet"]
    detail: str
    retard_jours: int | None = Field(description="Restitution : jours de retard apres la date de sortie, sinon null")


class ParcoursDepartOut(BaseModel):
    id_externe: str
    statut: str = Field(description="Valeurs : " + ", ".join(s.value for s in EmployeeStatus))
    date_sortie: date | None
    etapes: list[EtapeDepartOut]
    etape_courante: str | None = Field(description="Etape en cours, null s'il n'y en a pas")
    prochaine_action: ProchaineActionOut | None
    nb_materiels_detenus: int
    acces_restants: int = Field(description="Acces applicatifs encore ouverts")
    reserves: list[str] = Field(description="Salarie sorti : ce qui reste a faire (acces a retirer, materiel non restitue)")
    journal: list[JournalParcoursOut] = Field(description="12 derniers evenements, du plus recent au plus ancien")


Id = Annotated[int, Field(ge=1, le=2_147_483_647)]


class RemiseIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id_externe: str = Field(min_length=1, max_length=100, description="Cle de la remise : la renvoyer ne cree jamais de doublon")
    salarie_id_externe: str = Field(min_length=1, max_length=100, description="id_externe d'un salarie du perimetre")
    materiel_ids: list[Id] = Field(min_length=1, max_length=50, description=(
        "Identifiants Kikan du materiel a remettre (GET /v1/assets), en stock et dans le perimetre"))
    besoin_ids: list[Id] = Field(default_factory=list, max_length=50, description=(
        "Identifiants Kikan des besoins ouverts de ce salarie que la remise solde (GET /v1/besoins)"))


class RemiseCreeeOut(BaseModel):
    simulation: bool
    resultat: Literal["cree", "inchange"] = Field(description="inchange : cet id_externe est deja enregistre, rien n'est ecrit")
    id: int | None = Field(description="Identifiant Kikan de la remise, null en simulation d'une creation")
    id_externe: str
    signee: bool = Field(description=(
        "cree : toujours false, la remise est a signer par le salarie dans Kikan (jamais par l'API) ; inchange : etat reel de "
        "la remise deja enregistree (true si le salarie l'a signee depuis)"))
    materiel_ids: list[int]
    besoins_soldes: list[int] = Field(description="Besoins passes a satisfait par cette remise")
    charte_jointe: bool = Field(description="Charte qui s'applique a l'entite du salarie, jointe d'office si elle existe")
    confirmation: ConfirmationProposeeOut | None = Field(default=None, description=(
        "Jeton assistant seulement, simulation d'une creation : confirmation a faire valider par la personne"))


class AncienPreparationIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    asset_id: Id
    destination: Literal["rendu", "stock", "reforme"] = "rendu"


class PreparationEchangeIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id_externe: str = Field(min_length=1, max_length=100)
    salarie_id_externe: str = Field(min_length=1, max_length=100)
    nouveaux_ids: list[Id] = Field(min_length=1, max_length=50)
    anciens: list[AncienPreparationIn] = Field(min_length=1, max_length=50)
    besoin_ids: list[Id] = Field(default_factory=list, max_length=50)
    joindre_charte: bool = False
    policy_id: Id | None = None
    note: str | None = Field(default=None, max_length=500)


class PreparationRestitutionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id_externe: str = Field(min_length=1, max_length=100)
    salarie_id_externe: str = Field(min_length=1, max_length=100)
    asset_ids: list[Id] | None = Field(default=None, min_length=1, max_length=50)
    note: str | None = Field(default=None, max_length=500)


class AncienPreparationOut(BaseModel):
    asset_id: int
    destination: Literal["rendu", "stock", "reforme"]


class PreparationOut(BaseModel):
    id: int | None
    id_externe: str | None
    salarie_id_externe: str | None
    entite_code: str | None
    type: Literal["echange", "restitution"]
    statut: Literal["a_signer", "signee", "annulee", "expiree"]
    nouveaux_ids: list[int]
    anciens: list[AncienPreparationOut]
    besoin_ids: list[int]
    charte_jointe: bool
    cree_le: HorodatageUTC
    expire_le: HorodatageUTC
    assignment_id: int | None = None


class PreparationCreeeOut(PreparationOut):
    simulation: bool
    resultat: Literal["cree", "inchange"]
    confirmation: ConfirmationProposeeOut | None = None


class MaterielRemiseOut(BaseModel):
    id: int
    id_externe: str | None = Field(description="Identifiant externe du materiel pour ce jeton, null si non lie")
    type: str | None
    marque: str | None
    modele: str | None
    numero_serie: str | None
    identifiant_interne: str | None
    etat: Literal["detenu", "rendu", "non_restitue"] = Field(description=(
        "Au titre de cette remise : detenu (encore affecte), rendu (restitue, echange ou plus porte par cette remise), "
        "non_restitue (constat)"))


class RemiseOut(BaseModel):
    id: int = Field(description="Identifiant Kikan de la remise")
    id_externe: str | None = Field(description="Identifiant externe de la remise pour ce jeton, null si elle a ete creee ailleurs")
    salarie_id_externe: str | None = Field(description=(
        "Identifiant externe du salarie pour ce jeton, null s'il n'est pas lie (ni nom ni identifiant interne du salarie). "
        + FICHE_NON_LIEE))
    entite_code: str | None
    type: Literal["remise", "echange"]
    statut: Literal["en_cours", "restitue"] = Field(description="restitue : plus aucun materiel detenu au titre de cette remise")
    signee: bool = Field(description="false : a signer par le salarie dans Kikan (jamais par l'API)")
    date_remise: HorodatageUTC = Field(description="UTC, creation de la remise")
    date_signature: HorodatageUTC | None = Field(description="UTC, null tant qu'elle n'est pas signee")
    date_restitution: HorodatageUTC | None = Field(description="UTC, restitution signee de tout le materiel, sinon null")
    charte_jointe: bool
    materiels: list[MaterielRemiseOut]
    besoins_soldes: list[int] = Field(description="Identifiants Kikan des besoins soldes par cette remise")
    documents: list[Literal["remise", "restitution", "echange"]] = Field(description=(
        "Documents scelles disponibles : GET /v1/remises/{id}/document?type=... (droit documents_lecture)"))


class NonRestitutionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    materiel_ids: list[Id] = Field(min_length=1, max_length=50, description=(
        "Identifiants Kikan du materiel de cette remise, encore detenu par le salarie"))
    motif: Literal[MOTIFS_NON_RESTITUTION] = Field(description="Motif du constat")


class NonRestitutionOut(BaseModel):
    simulation: bool
    resultat: Literal["modifie"]
    id: int = Field(description="Identifiant Kikan de la remise")
    materiel_ids: list[int] = Field(description="Materiel constate non restitue (statut non_restitue)")
    statut_salarie_precedent: Literal["en_depart"]
    statut_salarie: Literal["en_depart", "sorti"]
    cloture_du_depart: bool = Field(description=(
        "true : le salarie ne detient plus rien, son depart se cloture (sorti, acces a Kikan coupe)"))
    confirmation: ConfirmationProposeeOut | None = Field(default=None, description=(
        "Jeton assistant seulement, simulation : confirmation a faire valider par la personne"))


class ApplicationOut(BaseModel):
    id: int = Field(description="Identifiant Kikan de l'application (a envoyer dans POST /v1/users/{id_externe}/applications)")
    nom: str
    description: str | None
    entite_code: str | None = Field(description="null : application du catalogue commun")
    actif: bool = Field(description="false : application desactivee (ses acces restent listes)")


class AccesOut(BaseModel):
    id: int = Field(description="Identifiant Kikan de l'acces (DELETE /v1/acces-applicatifs/{id})")
    application_id: int
    application_nom: str | None
    application_active: bool
    acces: bool = Field(description="true : accorde ; false : enregistre comme refuse ou retire (la ligne reste)")
    note: str | None = Field(description="Niveau ou precision saisi par le RH ou l'informatique (texte libre)")
    date_maj: HorodatageUTC = Field(description="UTC, derniere modification de l'acces")


class AccesIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    application_id: Id = Field(description="Identifiant Kikan d'une application du perimetre (GET /v1/applications)")
    acces: bool = Field(default=True, description="false : enregistre l'acces comme refuse ou retire (la ligne reste)")
    note: str | None = Field(default=None, max_length=acces_regles.NOTE_MAX, description=(
        "Niveau ou precision (ex. profil, droits) ; null efface la note. Jamais de mot de passe"))


class AccesEcritOut(BaseModel):
    simulation: bool
    resultat: Literal["cree", "modifie", "inchange"] = Field(description=(
        "Une ligne par salarie et par application : cree (aucune), modifie, inchange (meme acces et meme note, rien n'est ecrit)"))
    id: int | None = Field(description="Identifiant Kikan de l'acces, null en simulation d'une creation")
    id_externe: str = Field(description="id_externe du salarie")
    application_id: int
    acces: bool
    note: str | None
    acces_precedent: bool | None = Field(description="Acces avant l'ecriture, null si aucun n'etait enregistre")
    confirmation: ConfirmationProposeeOut | None = Field(default=None, description=(
        "Jeton assistant seulement, simulation d'une ecriture : confirmation a faire valider par la personne"))


class RetraitAccesOut(BaseModel):
    simulation: bool
    resultat: Literal["supprime"]
    id: int = Field(description="Identifiant Kikan de l'acces retire")
    salarie_id_externe: str | None = Field(description="id_externe du salarie pour ce jeton, null s'il n'est pas lie")
    application_id: int
    acces: bool = Field(description="Etat de l'acces avant son retrait")
    confirmation: ConfirmationProposeeOut | None = Field(default=None, description=(
        "Jeton assistant seulement, simulation : confirmation a faire valider par la personne"))


class ReportEcheanceIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    echeance: date | None = Field(description=(
        "Nouvelle echeance de renouvellement : ni passee, ni au-dela de l'échéance maximale réglée (5 ans par défaut) ; "
        "plus tard (report) ou plus tot (avancement) ; null pour retirer l'echeance (motif obligatoire, assistant sous carte)"))
    motif: str | None = Field(default=None, max_length=200, description=(
        "Facultatif pour un report, obligatoire pour retirer l'echeance (null) ; garde dans l'historique des reports "
        "(jamais dans le journal d'audit)"))

    @field_validator("motif")
    @classmethod
    def _motif(cls, v: str | None) -> str | None:
        return integration.clean(v, 200)

    @model_validator(mode="after")
    def _motif_si_retrait(self) -> "ReportEcheanceIn":
        if self.echeance is None and not self.motif:
            raise ValueError("Le motif est obligatoire pour retirer une échéance de renouvellement")
        return self


class ReportEcheanceOut(BaseModel):
    simulation: bool
    resultat: Literal["modifie"]
    id: int = Field(description="Identifiant Kikan du materiel")
    id_externe: str
    echeance_precedente: date | None
    echeance: date
    confirmation: ConfirmationProposeeOut | None = Field(default=None, description=(
        "Jeton assistant seulement, simulation : confirmation a faire valider par la personne"))


class RetraitEcheanceSimuleOut(BaseModel):
    simulation: Literal[True]
    resultat: Literal["modifie"]
    id: int = Field(description="Identifiant Kikan du materiel")
    id_externe: str
    echeance_precedente: date | None
    confirmation: ConfirmationProposeeOut


# Code a part (202) : rendre ReportEcheanceOut.echeance nullable romprait le contrat /v1.
RETRAIT_ECHEANCE_SIMULE = {202: {"model": RetraitEcheanceSimuleOut,
                                 "description": "Retrait d'echeance (echeance: null) : carte proposee, rien n'est ecrit avant le clic de la personne"}}


MISE_A_JOUR_MATERIEL = (
    "Materiel existant : l'echeance de renouvellement n'est jamais ecrite (champs_ignores, voir report-echeance) ; un "
    "materiel rendu, reforme ou non restitue n'est plus modifie (refuse ; inchange si rien ne change). Creation : une "
    "echeance passee ou au-dela de l'échéance maximale réglée (5 ans par défaut) est refusee (PUT : 422 ; lot : element refuse, le reste du lot passe).")


class AssetPut(AssetIn):
    id_externe: str | None = Field(default=None, max_length=100)   # l'identifiant est dans l'adresse


class UserPut(UserIn):
    id_externe: str | None = Field(default=None, max_length=100)


class AssetBatch(BaseModel):
    items: list[AssetIn] = Field(min_length=1, max_length=MAX_BATCH)


class UserBatch(BaseModel):
    items: list[UserIn] = Field(min_length=1, max_length=MAX_BATCH)


def _refuser_assistant_hors_simulation(auth: ApiAuth, dry_run: bool) -> None:
    """Defense en profondeur : apitoken refuse deja toute ecriture d'un assistant qui n'est pas une simulation ; ce second
    controle tient meme si une route l'appelle autrement."""
    if auth.assistant and not dry_run:
        raise HTTPException(403, CONFIRMATION_REQUISE)


def _run(session: Session, auth: ApiAuth, kind: str, items: list[dict], dry_run: bool, *, unitaire: bool = False) -> dict:
    _refuser_assistant_hors_simulation(auth, dry_run)
    fn = integration.upsert_asset if kind == "asset" else integration.upsert_user
    if kind == "user":
        integration.verrouiller_identifiants(session, items)   # tout le lot d'abord, dans l'ordre : ni doublon ni interblocage
        integration.verrouiller_fiches(session, auth.systeme, items)
    else:
        integration.verrouiller_materiels_du_lot(session, auth.systeme, auth.scope, items)
    results = []
    for item in items:
        try:
            with session.begin_nested():
                results.append(fn(session, auth.systeme, auth.scope, item, strict=auth.token.mode_strict or auth.assistant))
        except Exception as exc:  # noqa: BLE001  (un element en erreur n'arrete pas le lot)
            if unitaire and conflit_concurrence.est_conflit(exc):
                raise   # une seule ecriture : toute la requete repond 409
            results.append({"id_externe": item.get("id_externe"), "resultat": resultats.REFUSE, "id": None,
                            **conflit_concurrence.refus_element(exc)})
    ids_simules = [r.get("id") for r in results]
    summary: dict[str, int] = {}
    for r in results:
        summary[r["resultat"]] = summary.get(r["resultat"], 0) + 1
    detail = ", ".join(f"{k}={v}" for k, v in sorted(summary.items()))
    if dry_run:
        session.rollback()
        for r in results:
            r["id"] = None
        audit(auth.actor, f"api_{kind}s_simulation", detail=detail)
    else:   # trace dans la transaction : journal occupe, 503 et rien n'est ecrit, le connecteur rejoue le meme envoi
        sceller(session, [trace(auth.actor, f"api_{kind}s_import", detail=detail)])
        session.commit()
    lot = {"simulation": dry_run, "resume": summary, "resultats": results}
    if dry_run:
        lot["ids_simules"] = ids_simules   # usage interne (confirmation) ; absent de la reponse (modele de sortie)
    return lot


def _ecrire_unitaire(session: Session, auth: ApiAuth, genre: str, item: dict, dry_run: bool) -> dict:
    """Ecriture unitaire. Jeton assistant (forcement en simulation, voir apitoken) : la simulation enregistre une
    confirmation que seule la personne qui a delegue la conversation peut valider dans Kikan. Le contenu est normalise
    avant la simulation : la personne valide exactement ce que Kikan ecrira."""
    _refuser_assistant_hors_simulation(auth, dry_run)
    if auth.assistant:
        if integration.clean(item.get("id_externe"), 100) != item.get("id_externe"):
            return {"id_externe": integration.clean(item.get("id_externe"), 100), "resultat": resultats.REFUSE, "id": None,
                    "message": "id_externe invalide : 100 caractères au plus, sans espace en bordure ni caractère de contrôle"}
        item, refus = confirmations.normaliser(session, genre, item, scope=auth.scope)
        if refus:
            return {"id_externe": None if "id_externe" in refus else item.get("id_externe"), "resultat": resultats.REFUSE, "id": None,
                    "message": refus}
    lot = _run(session, auth, genre[:-1], [item], dry_run, unitaire=True)
    resultat = lot["resultats"][0]
    if not auth.assistant or resultat["resultat"] not in regles.RESULTATS_ECRITS:
        return resultat
    contenu = (UserIn if genre == "users" else AssetIn).model_validate(item).model_dump(mode="json")
    resultat["confirmation"] = _proposer(session, auth, genre, contenu, resultat["resultat"], lot["ids_simules"][0])
    return resultat


def _proposer(session: Session, auth: ApiAuth, genre: str, contenu: dict, resultat_simule: str, objet_id: int | None,
              etat_attendu: str | None = None, entite_id: int | None = None) -> dict:
    """Confirmation d'une ecriture simulee par un jeton assistant : la personne qui a delegue la valide dans Kikan.
    etat_attendu : situation de la simulation (resultat["etat"] d'arrivees.py), revue au clic. entite_id : besoins."""
    conf = confirmations.proposer(session, token=auth.token, delegation=auth.delegation, account=auth.account, genre=genre,
                                  contenu=contenu, resultat_simule=resultat_simule, objet_id=objet_id,
                                  version_contrat=API_V1_VERSION, etat_attendu=etat_attendu, entite_id=entite_id,
                                  recue_le=auth.recue_le)
    return {"id": conf.id, "statut": conf.statut, "operation": conf.operation, "empreinte": conf.empreinte,
            "expire_le": conf.expire_le, "recapitulatif": regles.recapitulatif(conf.operation, contenu)}


def _id_externe_propre(id_externe: str) -> str:
    """id_externe tel qu'il sera enregistre : refuse (422) plutot que modifie en silence."""
    if integration.clean(id_externe, 100) != id_externe:
        raise HTTPException(422, "id_externe invalide : 100 caractères au plus, sans espace en bordure ni caractère de contrôle")
    return id_externe


def _normaliser_assistant(session: Session, auth: ApiAuth, genre: str, item: dict) -> dict:
    """Jeton assistant : contenu normalise AVANT la simulation (la personne valide exactement ce que Kikan ecrira)."""
    if not auth.assistant:
        return item
    item, refus = confirmations.normaliser(session, genre, item, scope=auth.scope)
    if refus:
        raise HTTPException(422, refus)
    return item


def _appliquer(session: Session, ecrire, dry_run: bool) -> dict:
    """Ecrit (commit) ou simule (tout est annule) ; un refus du service devient la reponse HTTP correspondante."""
    try:
        resultat = ecrire()
    except arrivees.Refus as exc:
        session.rollback()
        raise HTTPException(exc.code, exc.message) from exc
    except IntegrityError as exc:   # valeur prise au meme instant par une autre requete
        session.rollback()
        raise HTTPException(409, "Valeur déjà utilisée") from exc
    if dry_run:
        session.rollback()
    else:
        session.commit()
    return resultat


@router.get("/me", response_model=MeOut, summary="Identite, droits et perimetre du jeton", responses=_erreurs())
def me(auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
    codes = sorted(e.code for e in session.exec(select(Entite)).all() if auth.scope.allows(e.id))
    return {"nom": auth.token.nom, "source": auth.token.source, "droits": sorted(auth.droits),
            "expire_le": auth.token.expire_le, "perimetre": "global" if auth.scope.globale else codes,
            "api_version": API_V1_VERSION, "usage": "assistant" if auth.assistant else "outil"}


@router.get("/referentiels/{type}", response_model=ReferentielOut,
            summary="Valeurs autorisees d'un referentiel (actives seulement), a lire avant d'ecrire",
            description="Envoyer l'ETag recu dans If-None-Match : 304 sans corps tant que la liste n'a pas change.",
            responses={**_erreurs({403: DROIT_INSUFFISANT, 404: "Referentiel inconnu"}),
                       304: {"description": "Liste inchangee depuis l'ETag envoye dans If-None-Match (sans corps)"}},
            openapi_extra=_droit("referentiels_lecture"))
def lire_referentiel(request: Request, response: Response,
                     type: str = Path(description="Valeurs : " + ", ".join(referentiels.TYPES)),
                     auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
    auth.need("referentiels_lecture")
    elements = referentiels.lister(session, type, auth.scope)
    if elements is None:
        raise HTTPException(404, "Referentiel inconnu")
    version = referentiels.version_liste(type, elements)
    etag = referentiels.etag(version)
    if referentiels.etag_correspond(request.headers.get("if-none-match"), etag):
        return Response(status_code=304, headers={"ETag": etag})
    response.headers["ETag"] = etag
    return {"type": type, "version": version, "elements": elements}


@router.get("/referentiels/{type}/complet", response_model=ReferentielCompletOut,
            summary="Liste complete d'un referentiel (actives et desactivees, id, actif, utilise)",
            description=("Informatique, portee globale (droits referentiels_lecture et parametrage_lecture). "
                         "Pour services, types-materiel, categories-besoin et postes ; 422 pour natures-ticket et entites. "
                         "Envoyer l'ETag recu dans If-None-Match : 304 sans corps tant que la liste n'a pas change."),
            responses={**_erreurs({403: DROIT_INSUFFISANT, 404: "Referentiel inconnu",
                                   422: "Mode complet non disponible pour ce referentiel"}),
                       304: {"description": "Liste complete inchangee depuis l'ETag envoye dans If-None-Match (sans corps)"}},
            openapi_extra=_droits_cumules("referentiels_lecture", "parametrage_lecture"))
def lire_referentiel_complet(request: Request, response: Response,
                             type: str = Path(description="Valeurs : " + ", ".join(referentiels.TYPES_COMPLETS)),
                             auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
    auth.need("referentiels_lecture")
    auth.need("parametrage_lecture")
    _exiger_portee_globale(auth)
    if type not in referentiels.TYPES:
        raise HTTPException(404, "Referentiel inconnu")
    elements = referentiels.lister_complet(session, type)
    if elements is None:
        raise HTTPException(422, "Le mode complet s'applique uniquement a : " + ", ".join(referentiels.TYPES_COMPLETS))
    version = referentiels.version_liste(type, elements, complet=True)
    etag = referentiels.etag(version)
    if referentiels.etag_correspond(request.headers.get("if-none-match"), etag):
        return Response(status_code=304, headers={"ETag": etag})
    response.headers["ETag"] = etag
    return {"type": type, "version": version, "elements": elements}


@router.post("/referentiels/postes/demandes", status_code=202, response_model=DemandePosteOut,
             summary="Demander l'ajout d'un poste absent du referentiel (la liste ne change qu'apres validation par l'informatique)",
             responses=_erreurs({403: DROIT_INSUFFISANT, 409: "Poste deja present ou demande deja en attente pour ce libelle",
                                 429: "Trop de requetes pour ce jeton, ou trop de demandes en attente pour ce demandeur "
                                      "(jeton outil, ou personne qui a delegue la conversation a un assistant)"}),
             openapi_extra=_droit("postes_demande"))
def demander_poste(data: DemandePosteIn, auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
    auth.need("postes_demande")
    # Le demandeur rattache est le compte qui a delegue la conversation (assistant) ou celui qui a cree le jeton (outil) : il
    # ne pourra pas valider cette demande lui-meme (confirme par l'utilisateur le 30/11/2026).
    jeton_outil = not auth.assistant
    demandeur = postes_demandes.compte_createur(session, auth.token) if jeton_outil else auth.account
    try:
        demande = postes_demandes.creer(session, data.libelle, data.motif, token_id=auth.token.id,
                                        account_id=demandeur.id if demandeur else None, jeton_outil=jeton_outil)
    except postes_demandes.TropDeDemandes as exc:
        raise HTTPException(429, str(exc)) from exc
    except postes.PosteConflit as exc:
        raise HTTPException(409, str(exc)) from exc
    except postes.PosteInvalide as exc:
        raise HTTPException(422, str(exc)) from exc
    session.commit()
    if jeton_outil:
        pour = f", rattachee a {demandeur.username}" if demandeur else ""
    else:
        pour = f", pour {demandeur.username}, delegation {auth.delegation.id}"
    audit(auth.actor, "poste_demande", target=f"poste_demandes/{demande.id}", detail="demande d'ajout de poste" + pour)
    return {"id": demande.id, "statut": demande.statut}


@router.get("/referentiels/postes/demandes/{demande_id}", response_model=DemandePosteDetailOut,
            summary="Statut d'une demande d'ajout de poste faite par ce jeton (un jeton n'est pas prevenu : il relit)",
            description="Jeton assistant : seulement les demandes faites pour la personne qui a delegue la conversation.",
            responses=_erreurs({403: DROIT_INSUFFISANT, 404: "Demande introuvable ou faite par un autre demandeur", 503: LECTURE_503}),
            openapi_extra=_droit("postes_demande"))
def lire_demande_poste(request: Request, demande_id: int, auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
    auth.need("postes_demande")
    demande = session.get(PosteDemande, demande_id)
    if demande is None or demande.demande_par_token_id != auth.token.id or (
            auth.assistant and demande.demande_par_account_id != auth.account.id):
        raise HTTPException(404, "Demande introuvable")
    reponse = postes_demandes.vue_demandeur(demande)
    _tracer_salaries(auth, request, "api_demande_poste_lue", [], lignes=1, cible=demande.id, objet="poste_demandes")
    return reponse


@router.get("/confirmations/{confirmation_id}", response_model=ConfirmationStatutOut,
            summary="Statut d'une confirmation proposee par ce jeton assistant dans cette conversation (relire apres le clic)",
            description=("Jeton assistant et meme delegation que la simulation. Ne revele jamais qui a clique ni le contenu ; "
                         "une reprise apres coupure relit ce statut (meme reference), jamais de seconde ecriture."),
            responses=_erreurs({404: "Confirmation introuvable, d'un autre jeton ou d'une autre conversation"}))
def lire_confirmation(confirmation_id: str = Path(max_length=32), auth: ApiAuth = Depends(api_auth),
                      session: Session = Depends(get_session)):
    return confirmations.vue_assistant(session, confirmation_id, auth.token, auth.delegation)


@router.get("/assets", response_model=list[AssetOut], summary="Lister le materiel du perimetre (pagine)",
            responses=_erreurs({403: DROIT_INSUFFISANT}), openapi_extra=_droit("assets_lecture"))
def list_assets(limit: int = Query(100, ge=1, le=500), offset: DecalageHistorique = 0,
                auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
    auth.need("assets_lecture")
    stmt = auth.scope.where(select(Asset), Asset.entite_id).order_by(Asset.id).offset(offset).limit(limit)
    assets = session.exec(stmt).all()
    ents = {e.id: e.code for e in session.exec(select(Entite)).all()}
    links = {l.kikan_id: l.externe_id for l in session.exec(select(ExternalLink).where(
        ExternalLink.systeme == auth.systeme, ExternalLink.objet == "asset")).all()}
    return [{"id": a.id, "id_externe": links.get(a.id), "type": a.type, "marque": a.marque, "modele": a.modele,
             "numero_serie": a.numero_serie, "identifiant_interne": a.identifiant_interne, "statut": a.statut.value,
             "entite_code": ents.get(a.entite_id)} for a in assets]


def _user_out(u: User, ents: dict[int, str], id_externe: str | None) -> dict:
    return {"id": u.id, "id_externe": id_externe, "matricule": u.matricule, "nom": u.nom, "prenom": u.prenom,
            "email": u.email, "service": u.service, "statut": u.statut.value, "entite_code": ents.get(u.entite_id),
            "code_poste": u.code_poste}


def _recherche(stmt, texte: str):
    """Nom, prenom, "prenom nom", "nom prenom", matricule ou e-mail contenant le texte, sans accents ni casse ; % et _
    sont des caracteres ordinaires."""
    motif = f"%{echapper_like(replier(texte))}%"
    champs = (User.nom, User.prenom, User.prenom + " " + User.nom, User.nom + " " + User.prenom,
              func.coalesce(User.matricule, ""), func.coalesce(User.email, ""))
    condition = None
    for champ in champs:
        terme = sql_replier(champ).like(motif, escape="!")
        condition = terme if condition is None else condition | terme
    return stmt.where(condition)


@router.get("/users", response_model=list[UserOut], summary="Lister ou rechercher les salaries du perimetre (pagine)",
            description=("recherche : nom, prenom, nom complet, matricule ou e-mail, sans accents ni casse ; plusieurs "
                         "resultats = homonymes, a departager par matricule, e-mail ou entite_code."),
            responses=_erreurs({403: DROIT_INSUFFISANT, 503: LECTURE_503}), openapi_extra=_droit("users_lecture"))
def list_users(request: Request, limit: int = Query(100, ge=1, le=500), offset: DecalageHistorique = 0,
               recherche: str | None = Query(None, min_length=2, max_length=100),
               auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
    auth.need("users_lecture")
    stmt = auth.scope.users(select(User))
    if recherche is not None and recherche.strip():
        stmt = _recherche(stmt, recherche)
    users = session.exec(stmt.order_by(User.id).offset(offset).limit(limit)).all()
    ents = {e.id: e.code for e in session.exec(select(Entite)).all()}
    links = {l.kikan_id: l.externe_id for l in session.exec(select(ExternalLink).where(
        ExternalLink.systeme == auth.systeme, ExternalLink.objet == "user")).all()}
    reponse = [_user_out(u, ents, links.get(u.id)) for u in users]
    _tracer_salaries(auth, request, "api_salaries_lus", [u.id for u in users],
                     filtre=bool(recherche is not None and recherche.strip()))
    return reponse


def _salarie(session: Session, auth: ApiAuth, id_externe: str) -> User:
    try:
        return arrivees.salarie_lie(session, auth.systeme, auth.scope, id_externe)
    except arrivees.Refus as exc:
        raise HTTPException(exc.code, exc.message) from exc


def _code_entite(session: Session, entite_id: int | None) -> dict[int, str]:
    entite = session.get(Entite, entite_id) if entite_id is not None else None
    return {entite.id: entite.code} if entite else {}


@router.get("/users/{id_externe}", response_model=UserDetailOut, summary="Lire un salarie par son id_externe",
            responses=_erreurs({403: DROIT_INSUFFISANT, 404: INTROUVABLE, 503: LECTURE_503}), openapi_extra=_droit("users_lecture"))
def get_user_v1(request: Request, id_externe: str = Path(max_length=100), auth: ApiAuth = Depends(api_auth),
                session: Session = Depends(get_session)):
    auth.need("users_lecture")
    user = _salarie(session, auth, id_externe)
    reponse = {**_user_out(user, _code_entite(session, user.entite_id), id_externe), "date_arrivee": user.date_arrivee,
               "date_sortie": user.date_sortie, "acronyme": user.acronyme}
    _tracer_salaries(auth, request, "api_salarie_lu", [user.id], cible=user.id)
    return reponse


@router.get("/users/{id_externe}/arrivee", response_model=ParcoursArriveeOut,
            summary="Parcours d'arrivee d'un salarie : etapes, prochaine action, besoins, journal",
            responses=_erreurs({403: DROIT_INSUFFISANT, 404: INTROUVABLE, 503: LECTURE_503}), openapi_extra=_droit("users_lecture"))
def get_arrivee_v1(request: Request, id_externe: str = Path(max_length=100), auth: ApiAuth = Depends(api_auth),
                   session: Session = Depends(get_session)):
    auth.need("users_lecture")
    user = _salarie(session, auth, id_externe)
    parcours = parcours_arrivee(session, user)
    prochaine = parcours["prochaine_action"]
    reponse = {"id_externe": id_externe, "statut": user.statut.value, "date_arrivee": user.date_arrivee,
            "etapes": [{c: e[c] for c in ("cle", "titre", "qui", "etat", "detail")} for e in parcours["etapes"]],
            "etape_courante": parcours["etape_courante"],
            "prochaine_action": {c: prochaine[c] for c in ("etape", "qui", "texte")} if prochaine else None,
            "besoins": [{"id": b["id"], "categorie": b["type"], "gamme": b["gamme"], "quantite": b["quantite"],
                         "statut": b["statut"]} for b in parcours["besoins"]],
            "journal": parcours["journal"]}
    _tracer_salaries(auth, request, "api_arrivee_lue", [user.id], cible=user.id)
    return reponse


@router.post("/arrivees", response_model=ArriveeOut, response_model_exclude_unset=True,
             summary="Declarer une arrivee : fiche du salarie et besoins de materiel, en une seule operation",
             description=("Idempotent par id_externe : renvoyer la meme arrivee repond inchange sans rien ecrire. Une personne "
                          "deja connue n'est jamais liee ici (matricule ou e-mail pris : 409 ; meme nom et prenom dans le "
                          "perimetre : 409 sauf homonyme = creer). Jeton assistant : ?dry_run=true seulement, puis confirmation."),
             responses=_erreurs({403: ECRITURE_REFUSEE + " ; entite inconnue ou hors perimetre du jeton",
                                 409: "Identifiant externe, matricule ou e-mail deja utilise, ou homonyme sans homonyme = creer",
                                 422: "Donnees invalides, valeur hors referentiel (service, code_poste, categorie, gamme)",
                                 429: TROP_EN_ATTENTE}),
             openapi_extra=_droit("arrivees_ecriture"))
def creer_arrivee_v1(data: ArriveeIn, dry_run: bool = False, auth: ApiAuth = Depends(api_auth),
                     session: Session = Depends(get_session)):
    auth.need("arrivees_ecriture")
    _refuser_assistant_hors_simulation(auth, dry_run)
    _id_externe_propre(data.id_externe)
    item = _normaliser_assistant(session, auth, "arrivees", data.model_dump())
    strict = auth.token.mode_strict or auth.assistant
    resultat = _appliquer(session, lambda: arrivees.creer_arrivee(session, auth.systeme, auth.scope, item, strict=strict,
                                                                  acteur=auth.actor), dry_run)
    cree = resultat["resultat"] == "cree"
    audit(auth.actor, "api_arrivee_simulation" if dry_run else "api_arrivee", target=None if dry_run else f"users/{resultat['id']}",
          detail=f"{resultat['resultat']}, {len(item.get('besoins') or [])} besoin(s)")
    reponse = {"simulation": dry_run, "resultat": resultat["resultat"], "id": None if dry_run and cree else resultat["id"],
               "id_externe": data.id_externe, "statut": resultat["statut"], "besoins": [] if dry_run else resultat["besoins"]}
    if resultat.get("champs_ignores"):
        reponse["champs_ignores"] = resultat["champs_ignores"]
    if auth.assistant and cree:
        contenu = ArriveeIn.model_validate(item).model_dump(mode="json")
        reponse["confirmation"] = _proposer(session, auth, "arrivees", contenu, resultats.CREE, None, resultat["etat"])
    return reponse


@router.patch("/users/{id_externe}", response_model=CorrectionOut, response_model_exclude_unset=True,
              summary="Corriger une fiche salarie : chaque champ envoye remplace sa valeur, un champ absent n'est pas touche",
              description=("PUT /v1/users/{id_externe} ne fait que completer les champs vides ; PATCH remplace (null efface un "
                           "champ facultatif). Statut seulement entre prevu et actif. Jeton assistant : ?dry_run=true seulement, "
                           "puis confirmation."),
              responses=_erreurs({403: ECRITURE_REFUSEE + " ; entite inconnue ou hors perimetre du jeton", 404: INTROUVABLE,
                                  409: ("Matricule ou e-mail deja utilise, ou d'un salarie qui a un compte Kikan (a modifier "
                                        "dans l'interface), ou changement de statut hors prevu et actif"),
                                  422: "Donnees invalides, aucun champ, nom vide, valeur hors referentiel (service, code_poste)",
                                  429: TROP_EN_ATTENTE}),
              openapi_extra=_droit("users_correction"))
def corriger_user_v1(data: CorrectionIn, id_externe: str = Path(max_length=100), dry_run: bool = False,
                     auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
    auth.need("users_correction")
    _refuser_assistant_hors_simulation(auth, dry_run)
    champs = data.model_dump(exclude_unset=True)
    if not champs:
        raise HTTPException(422, "Aucun champ a corriger")
    if "statut" in champs and champs["statut"] is None:
        raise HTTPException(422, "statut : prevu ou actif")
    if "acronyme" in champs and champs["acronyme"] is None:
        raise HTTPException(422, "acronyme : exactement 3 lettres")
    _id_externe_propre(id_externe)
    contenu = _normaliser_assistant(session, auth, "corrections", {"id_externe": id_externe, **champs})
    champs = {k: v for k, v in contenu.items() if k != "id_externe"}
    strict = auth.token.mode_strict or auth.assistant
    def trace_correction(corrige: dict) -> dict:
        return trace(auth.actor, "api_user_correction_simulation" if dry_run else "api_user_correction",
                     target=f"users/{corrige['id']}",
                     detail=f"{corrige['resultat']}, champs : {', '.join(corrige['champs']) or 'aucun'}")

    def corriger() -> dict:
        corrige = arrivees.corriger_salarie(session, auth.systeme, auth.scope, id_externe, champs, strict=strict)
        if not dry_run and CHAMPS_D_ACCES.intersection(corrige["champs"]):
            sceller(session, [trace_correction(corrige)])
        return corrige

    resultat = _appliquer(session, corriger, dry_run)
    if dry_run or not CHAMPS_D_ACCES.intersection(resultat["champs"]):
        audit(**trace_correction(resultat))
    reponse = {"simulation": dry_run, "resultat": resultat["resultat"], "id": resultat["id"], "id_externe": id_externe,
               "champs": resultat["champs"]}
    if resultat.get("champs_ignores"):
        reponse["champs_ignores"] = resultat["champs_ignores"]
    if auth.assistant and resultat["resultat"] == "modifie":
        stocke = {"id_externe": id_externe, **CorrectionIn.model_validate(champs).model_dump(mode="json", exclude_unset=True)}
        reponse["confirmation"] = _proposer(session, auth, "corrections", stocke, resultats.MODIFIE, resultat["id"], resultat["etat"])
    return reponse


def _liens(session: Session, auth: ApiAuth, objet: str, ids: set[int]) -> dict[int, str]:
    """Identifiants externes de ces elements dans l'espace du jeton (les autres systemes ne sont jamais montres)."""
    if not ids:
        return {}
    return {l.kikan_id: l.externe_id for l in session.exec(select(ExternalLink).where(
        ExternalLink.systeme == auth.systeme, ExternalLink.objet == objet, ExternalLink.kikan_id.in_(ids))).all()}


@router.get("/besoins", response_model=list[BesoinOut], summary="Lister les besoins de materiel du perimetre (pagine, filtres)",
            description=("statut : demande, en_preparation, satisfait, annule, ou ouverts (demande et en_preparation). "
                         "salarie_id_externe : besoins d'un seul salarie (404 s'il est inconnu ou hors perimetre). Ordre : "
                         "identifiant croissant."),
            responses=_erreurs({403: DROIT_INSUFFISANT, 404: INTROUVABLE, 503: LECTURE_503}), openapi_extra=_droit("besoins_lecture"))
def list_besoins_v1(request: Request, limit: int = Query(100, ge=1, le=500), offset: DecalageHistorique = 0,
                    statut: Literal["demande", "en_preparation", "satisfait", "annule", "ouverts"] | None = None,
                    salarie_id_externe: str | None = Query(None, min_length=1, max_length=100),
                    auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
    auth.need("besoins_lecture")
    stmt = auth.scope.users(select(Besoin, User).join(User, User.id == Besoin.user_id))
    if salarie_id_externe is not None:
        stmt = stmt.where(Besoin.user_id == _salarie(session, auth, salarie_id_externe).id)
    if statut == "ouverts":
        stmt = stmt.where(Besoin.statut.in_(OUVERTS))
    elif statut is not None:
        stmt = stmt.where(Besoin.statut == statut)
    lignes = session.exec(stmt.order_by(Besoin.id).offset(offset).limit(limit)).all()
    liens_besoins = _liens(session, auth, besoins_api.OBJET, {b.id for b, _ in lignes})
    liens_salaries = _liens(session, auth, "user", {u.id for _, u in lignes})
    ents = {e.id: e.code for e in session.exec(select(Entite)).all()}
    reponse = [{"id": b.id, "id_externe": liens_besoins.get(b.id), "salarie_id_externe": liens_salaries.get(u.id),
                "entite_code": ents.get(u.entite_id), "categorie": b.type, "gamme": b.gamme, "quantite": b.quantite,
                "commentaire": b.commentaire, "date_souhaitee": b.date_souhaitee, "statut": b.statut, "cree_le": b.cree_le,
                "maj_le": b.maj_le} for b, u in lignes]
    _tracer_salaries(auth, request, "api_besoins_lus", [u.id for _, u in lignes], lignes=len(reponse),
                     filtre=salarie_id_externe is not None or statut is not None)
    return reponse


@router.post("/besoins", response_model=BesoinCreeOut, response_model_exclude_unset=True,
             summary="Declarer un besoin de materiel pour un salarie du perimetre",
             description=("Idempotent par id_externe du besoin : le renvoyer repond inchange sans rien ecrire. Le besoin est cree "
                          "en demande ; une arrivee avec ses besoins passe par POST /v1/arrivees. Jeton assistant : "
                          "?dry_run=true seulement, puis confirmation."),
             responses=_erreurs({403: ECRITURE_REFUSEE, 404: INTROUVABLE + " (salarie)",
                                 409: "Identifiant externe deja utilise hors du perimetre",
                                 422: "Donnees invalides, categorie ou gamme hors referentiel", 429: TROP_EN_ATTENTE}),
             openapi_extra=_droit("besoins_ecriture"))
def creer_besoin_v1(data: BesoinCreationIn, dry_run: bool = False, auth: ApiAuth = Depends(api_auth),
                    session: Session = Depends(get_session)):
    auth.need("besoins_ecriture")
    _refuser_assistant_hors_simulation(auth, dry_run)
    _id_externe_propre(data.id_externe)
    _id_externe_propre(data.salarie_id_externe)
    item = _normaliser_assistant(session, auth, "besoins", data.model_dump())
    resultat = _appliquer(session, lambda: besoins_api.creer_besoin(session, auth.systeme, auth.scope, item, acteur=auth.actor),
                          dry_run)
    cree = resultat["resultat"] == "cree"
    audit(auth.actor, "api_besoin_simulation" if dry_run else "api_besoin",
          target=None if dry_run and cree else f"besoins/{resultat['id']}", detail=resultat["resultat"])
    reponse = {"simulation": dry_run, "resultat": resultat["resultat"], "id": None if dry_run and cree else resultat["id"],
               "id_externe": data.id_externe, "statut": resultat["statut"], "date_souhaitee": resultat["date_souhaitee"]}
    if auth.assistant and cree:
        # La date souhaitee par defaut (arrivee du salarie) est figee dans le contenu : la carte montre ce que Kikan ecrira.
        contenu = BesoinCreationIn.model_validate({**item, "date_souhaitee": resultat["date_souhaitee"]}).model_dump(mode="json")
        reponse["confirmation"] = _proposer(session, auth, "besoins", contenu, resultats.CREE, None, resultat["etat"],
                                            entite_id=resultat["entite_id"])
    return reponse


def _profil(auth: ApiAuth, profil_outil: str) -> str:
    """Regles appliquees : celles du role de la personne qui delegue (jeton assistant), sinon le profil d'un jeton outil."""
    if auth.assistant:   # sans compte delegant (jamais en pratique, voir apitoken) : profil vide, refus par defaut
        return getattr(auth.account.role, "value", auth.account.role) if auth.account is not None else ""
    return profil_outil


@router.post("/besoins/{besoin_id}/statut", response_model=StatutBesoinOut, response_model_exclude_unset=True,
             summary="Changer le statut d'un besoin de materiel",
             description=("Jeton outil : demande <-> en_preparation, ou annule. Jeton assistant : regles du role de la personne "
                          "(rh : annuler un besoin encore en demande seulement). satisfait ne resulte que d'une remise (409). "
                          "Jeton assistant : ?dry_run=true seulement, puis confirmation."),
             responses=_erreurs({403: (ECRITURE_REFUSEE + " ; ou transition refusee au role de la personne (rh : autre "
                                       "chose qu'une annulation), comme a l'ecran Besoins"), 404: INTROUVABLE,
                                 409: ("Refus lie a l'etat du besoin : satisfait, besoin clos, deja ce statut, ou besoin "
                                       "deja pris en charge (rh)"),
                                 429: TROP_EN_ATTENTE}),
             openapi_extra=_droit("besoins_statut"))
def changer_statut_besoin_v1(data: StatutBesoinIn, besoin_id: int = Path(ge=1, le=2_147_483_647), dry_run: bool = False,
                             auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
    auth.need("besoins_statut")
    _refuser_assistant_hors_simulation(auth, dry_run)
    profil = _profil(auth, besoins_api.PROFIL_OUTIL)
    resultat = _appliquer(session, lambda: besoins_api.changer_statut(session, auth.scope, besoin_id, data.statut, profil=profil,
                                                                      acteur=auth.actor), dry_run)
    audit(auth.actor, "api_besoin_statut_simulation" if dry_run else "api_besoin_statut", target=f"besoins/{besoin_id}",
          detail=f"{resultat['statut_precedent']} -> {resultat['statut']}")
    reponse = {"simulation": dry_run, "resultat": resultat["resultat"], "id": besoin_id, "statut": resultat["statut"],
               "statut_precedent": resultat["statut_precedent"]}
    if auth.assistant:
        # Statut de depart montre sur la carte ; la situation (etat) est revue au clic : s'il a change, rien n'est ecrit.
        contenu = {"besoin_id": besoin_id, "statut_precedent": resultat["statut_precedent"], "statut": data.statut}
        reponse["confirmation"] = _proposer(session, auth, "statuts", contenu, resultats.MODIFIE, besoin_id, resultat["etat"],
                                            entite_id=resultat["entite_id"])
    return reponse


@router.put("/besoins/{besoin_id}", response_model=BesoinCorrigeOut, response_model_exclude_unset=True,
            summary="Corriger un besoin de materiel ouvert (categorie, gamme, quantite, commentaire, date souhaitee)",
            description=("Jeton assistant seulement (?dry_run=true, puis confirmation). Jeton outil : 403. "
                         "Regles du role de la personne (rh : besoin encore en demande seulement ; "
                         "informatique : demande ou en_preparation). Besoin clos : 409."),
            responses=_erreurs({403: ECRITURE_REFUSEE + " : correction reservee aux assistants sous confirmation",
                                404: INTROUVABLE,
                                409: "Besoin clos ou deja pris en charge (rh)",
                                422: "Donnees invalides, categorie ou gamme hors referentiel", 429: TROP_EN_ATTENTE}),
            openapi_extra=_droit("besoins_ecriture"))
def corriger_besoin_v1(data: BesoinCorrectionIn, besoin_id: int = Path(ge=1, le=2_147_483_647), dry_run: bool = False,
                       auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
    auth.need("besoins_ecriture")
    if not auth.assistant:
        raise HTTPException(403, ECRITURE_REFUSEE + " : correction reservee aux assistants sous confirmation")
    _refuser_assistant_hors_simulation(auth, dry_run)
    champs = set(data.model_fields_set)
    brut = data.model_dump(include=champs)
    item = _normaliser_assistant(session, auth, "besoins_correction", brut)
    profil = _profil(auth, besoins_api.PROFIL_OUTIL)
    resultat = _appliquer(session, lambda: besoins_api.corriger_besoin(session, auth.scope, besoin_id, item, champs, profil=profil),
                          dry_run)
    detail = ", ".join(resultat["champs"]) or "aucun changement"
    audit(auth.actor, "api_besoin_correction_simulation" if dry_run else "api_besoin_correction",
          target=f"besoins/{besoin_id}", detail=detail)
    reponse = {"simulation": dry_run, "resultat": resultat["resultat"], "id": besoin_id, "statut": resultat["statut"],
               "champs": resultat["champs"]}
    if resultat["resultat"] == resultats.MODIFIE:
        champs_mod = set(resultat["champs"])
        item_json = BesoinCorrectionIn.model_validate({c: resultat[c] for c in champs_mod}).model_dump(mode="json",
                                                                                                      include=champs_mod)
        contenu = {"besoin_id": besoin_id, **{c: item_json[c] for c in resultat["champs"]}}
        reponse["confirmation"] = _proposer(session, auth, "besoins_correction", contenu, resultats.MODIFIE, besoin_id,
                                            resultat["etat"], entite_id=resultat["entite_id"])
    return reponse


@router.post("/users/{id_externe}/depart", response_model=DepartOut, response_model_exclude_unset=True,
             summary="Declarer le depart d'un salarie (ou corriger sa date de sortie)",
             description=("Le salarie passe en_depart. Redeclarer la meme date repond inchange ; une autre date la corrige. "
                          "Salarie deja sorti : 409. Le materiel detenu est a recuperer (restitution signee dans Kikan). "
                          "Jeton assistant : ?dry_run=true seulement, puis confirmation."),
             responses=_erreurs({403: ECRITURE_REFUSEE, 404: INTROUVABLE, 409: "Salarie deja sorti", 429: TROP_EN_ATTENTE}),
             openapi_extra=_droit("depart_ecriture"))
def declarer_depart_v1(data: DepartIn, id_externe: str = Path(max_length=100), dry_run: bool = False,
                       auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
    auth.need("depart_ecriture")
    _refuser_assistant_hors_simulation(auth, dry_run)
    _id_externe_propre(id_externe)
    _normaliser_assistant(session, auth, "departs", {"id_externe": id_externe})   # caractere invisible : 422
    profil = _profil(auth, depart_regles.PROFIL_OUTIL)
    def trace_depart(depart: dict) -> dict:
        return trace(auth.actor, "api_depart_simulation" if dry_run else "api_depart", target=f"users/{depart['id']}",
                     detail=f"{depart['resultat']}, {depart['statut_precedent']} -> {depart['statut']}")

    def declarer() -> dict:
        depart = depart_api.declarer_depart(session, auth.systeme, auth.scope, id_externe, data.date_sortie, profil=profil)
        if not dry_run:
            audit_en_file(session, **trace_depart(depart))
        return depart

    resultat = _appliquer(session, declarer, dry_run)
    if dry_run:
        audit(**trace_depart(resultat))
    reponse = {"simulation": dry_run, "resultat": resultat["resultat"], "id_externe": id_externe, "statut": resultat["statut"],
               "statut_precedent": resultat["statut_precedent"], "date_sortie": resultat["date_sortie"],
               "nb_materiels_detenus": resultat["nb_materiels_detenus"]}
    if auth.assistant and resultat["resultat"] == "modifie":
        # Statut et date de sortie actuels montres sur la carte ; la situation (etat) est revue au clic.
        precedente = resultat["date_sortie_precedente"]
        contenu = {"id_externe": id_externe, "statut_precedent": resultat["statut_precedent"],
                   "date_sortie_precedente": precedente.isoformat() if precedente else None,
                   "date_sortie": data.date_sortie.isoformat()}
        reponse["confirmation"] = _proposer(session, auth, "departs", contenu, resultats.MODIFIE, resultat["id"], resultat["etat"])
    return reponse


@router.post("/users/{id_externe}/depart/cloture", response_model=ClotureOut, response_model_exclude_unset=True,
             summary="Cloturer le depart d'un salarie qui ne detient plus de materiel : il passe sorti",
             description=("Sans retour possible : le salarie passe sorti et son acces a Kikan est coupe. Geste humain : jeton "
                          "assistant seulement (?dry_run=true puis confirmation par la personne) ; un jeton outil recoit 403. "
                          "Le depart se cloture aussi tout seul a la derniere restitution signee."),
             responses=_erreurs({403: ECRITURE_REFUSEE + " ; jeton outil : cloture reservee a une personne", 404: INTROUVABLE,
                                 409: "Salarie pas en depart, ou materiel encore affecte", 429: TROP_EN_ATTENTE}),
             openapi_extra=_droit("depart_ecriture"))
def cloturer_depart_v1(id_externe: str = Path(max_length=100), dry_run: bool = False, auth: ApiAuth = Depends(api_auth),
                       session: Session = Depends(get_session)):
    auth.need("depart_ecriture")
    _refuser_assistant_hors_simulation(auth, dry_run)
    _id_externe_propre(id_externe)
    _normaliser_assistant(session, auth, "clotures", {"id_externe": id_externe})   # caractere invisible : 422
    profil = _profil(auth, depart_regles.PROFIL_OUTIL)
    resultat = _appliquer(session, lambda: depart_api.cloturer_depart(session, auth.systeme, auth.scope, id_externe,
                                                                      profil=profil), dry_run)
    audit(auth.actor, "api_depart_cloture_simulation" if dry_run else "api_depart_cloture", target=f"users/{resultat['id']}",
          detail=f"{resultat['statut_precedent']} -> {resultat['statut']}")
    reponse = {"simulation": dry_run, "resultat": resultat["resultat"], "id_externe": id_externe, "statut": resultat["statut"],
               "statut_precedent": resultat["statut_precedent"], "date_sortie": resultat["date_sortie"]}
    if auth.assistant:
        sortie = resultat["date_sortie"]
        contenu = {"id_externe": id_externe, "date_sortie": sortie.isoformat() if sortie else None,
                   "statut_precedent": resultat["statut_precedent"], "statut": resultat["statut"]}
        reponse["confirmation"] = _proposer(session, auth, "clotures", contenu, resultats.MODIFIE, resultat["id"], resultat["etat"])
    return reponse


@router.get("/users/{id_externe}/materiel-detenu", response_model=list[MaterielDetenuOut],
            summary="Materiel encore affecte a un salarie (a recuperer a son depart)",
            description=("404 si cet id_externe n'est lie a aucune fiche du perimetre. " + FICHE_NON_LIEE),
            responses=_erreurs({403: DROIT_INSUFFISANT, 404: INTROUVABLE, 503: LECTURE_503}), openapi_extra=_droit("assets_lecture"))
def materiel_detenu_v1(request: Request, id_externe: str = Path(max_length=100), auth: ApiAuth = Depends(api_auth),
                       session: Session = Depends(get_session)):
    auth.need("assets_lecture")
    user = _salarie(session, auth, id_externe)
    assets = sorted({a.id: a for a, _ in depart_service.detenus(session, user.id)}.values(), key=lambda a: a.id)
    liens = _liens(session, auth, "asset", {a.id for a in assets})
    reponse = [{"id": a.id, "id_externe": liens.get(a.id), "type": a.type, "marque": a.marque, "modele": a.modele,
                "numero_serie": a.numero_serie, "identifiant_interne": a.identifiant_interne} for a in assets]
    _tracer_salaries(auth, request, "api_materiel_detenu_lu", [user.id], lignes=len(reponse), cible=user.id)
    return reponse


@router.get("/users/{id_externe}/parcours-depart", response_model=ParcoursDepartOut,
            summary="Parcours de depart d'un salarie : etapes, prochaine action, materiel et acces restants, journal",
            responses=_erreurs({403: DROIT_INSUFFISANT, 404: INTROUVABLE, 503: LECTURE_503}), openapi_extra=_droit("users_lecture"))
def parcours_depart_v1(request: Request, id_externe: str = Path(max_length=100), auth: ApiAuth = Depends(api_auth),
                       session: Session = Depends(get_session)):
    auth.need("users_lecture")
    user = _salarie(session, auth, id_externe)
    parcours = parcours_depart_salarie(session, user, None)
    prochaine = parcours["prochaine_action"]
    reponse = {"id_externe": id_externe, "statut": parcours["salarie"]["statut"], "date_sortie": user.date_sortie,
            "etapes": [{c: e.get(c) for c in ("cle", "titre", "qui", "etat", "detail", "retard_jours")}
                       for e in parcours["etapes"]],
            "etape_courante": parcours["etape_courante"],
            "prochaine_action": {c: prochaine[c] for c in ("etape", "qui", "texte")} if prochaine else None,
            "nb_materiels_detenus": len(parcours["materiel_a_recuperer"]), "acces_restants": parcours["acces_restants"],
            "reserves": parcours["reserves"], "journal": parcours["journal"]}
    _tracer_salaries(auth, request, "api_parcours_depart_lu", [user.id], cible=user.id)
    return reponse


def _remise(session: Session, auth: ApiAuth, remise_id: int):
    try:
        return remise_api.remise_visible(session, auth.scope, remise_id)
    except arrivees.Refus as exc:
        raise HTTPException(exc.code, exc.message) from exc


@router.get("/remises", response_model=list[RemiseOut], summary="Lister les remises de materiel du perimetre (pagine, filtres)",
            description=("salarie_id_externe : remises d'un seul salarie (404 s'il est inconnu, hors perimetre ou non lie). "
                         + FICHE_NON_LIEE
                         + " materiel_id : remises qui portent ce materiel (son detenteur : etat detenu) ; statut : en_cours ou "
                           "restitue. Ordre : identifiant croissant."),
            responses=_erreurs({403: DROIT_INSUFFISANT, 404: INTROUVABLE, 503: LECTURE_503}), openapi_extra=_droit("remises_lecture"))
def list_remises_v1(request: Request, limit: int = Query(100, ge=1, le=500), offset: DecalageHistorique = 0,
                    salarie_id_externe: str | None = Query(None, min_length=1, max_length=100),
                    materiel_id: int | None = Query(None, ge=1, le=2_147_483_647),
                    statut: Literal["en_cours", "restitue"] | None = None,
                    auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
    auth.need("remises_lecture")
    stmt = auth.scope.assignments(select(Assignment))
    if salarie_id_externe is not None:
        stmt = stmt.where(Assignment.user_id == _salarie(session, auth, salarie_id_externe).id)
    if materiel_id is not None:
        stmt = stmt.where(Assignment.id.in_(select(AssignmentAsset.assignment_id).where(AssignmentAsset.asset_id == materiel_id)))
    if statut is not None:
        stmt = stmt.where(Assignment.statut == statut)
    remises = session.exec(stmt.order_by(Assignment.id).offset(offset).limit(limit)).all()
    reponse = remise_api.vues(session, auth.systeme, remises)
    _tracer_salaries(auth, request, "api_remises_lues", [r.user_id for r in remises], lignes=len(reponse),
                     filtre=salarie_id_externe is not None or materiel_id is not None or statut is not None)
    return reponse


@router.get("/remises/{remise_id}", response_model=RemiseOut, summary="Lire une remise de materiel",
            responses=_erreurs({403: DROIT_INSUFFISANT, 404: INTROUVABLE, 503: LECTURE_503}), openapi_extra=_droit("remises_lecture"))
def get_remise_v1(request: Request, remise_id: int = Path(ge=1, le=2_147_483_647), auth: ApiAuth = Depends(api_auth),
                  session: Session = Depends(get_session)):
    auth.need("remises_lecture")
    remise, _ = _remise(session, auth, remise_id)
    reponse = remise_api.vues(session, auth.systeme, [remise])[0]
    _tracer_salaries(auth, request, "api_remise_lue", [remise.user_id], lignes=1, cible=remise.id, objet="remises")
    return reponse


@router.get("/remises/{remise_id}/document", response_class=Response,
            summary="PDF scelle d'une remise, de sa restitution ou d'un echange (signe par le salarie dans Kikan)",
            description=("type : remise (par defaut), restitution ou echange (voir documents de la remise). Document signe : "
                         "droit documents_lecture, distinct de la lecture des remises. Chaque lecture est tracee."),
            responses={200: {"content": {"application/pdf": {"schema": {"type": "string", "format": "binary"}}},
                             "description": "PDF scelle, tel que signe"},
                       **_erreurs({403: DROIT_INSUFFISANT, 404: INTROUVABLE + " ; ou aucun document de ce type",
                                   500: "Integrite du document non verifiee (empreinte differente) : stockage altere", 503: LECTURE_503})},
            openapi_extra=_droit("documents_lecture"))
def document_remise_v1(request: Request, remise_id: int = Path(ge=1, le=2_147_483_647),
                       type: Literal["remise", "restitution", "echange"] = "remise",
                       auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
    auth.need("documents_lecture")
    remise, _ = _remise(session, auth, remise_id)
    try:
        data, _ = remise_service.document_scelle(session, remise.id, type)
    except arrivees.Refus as exc:
        raise HTTPException(exc.code, exc.message) from exc
    # Nom neutre : celui du fichier range porte le nom du salarie.
    reponse = Response(content=data, media_type="application/pdf",
                       headers={"Content-Disposition": f'inline; filename="{type}_{remise.id}.pdf"', "Cache-Control": "no-store",
                                "X-Content-Type-Options": "nosniff"})
    _auditer_lecture(auth, "api_remise_document", f"remises/{remise.id}", f"document {type}")
    return reponse


@router.post("/remises", response_model=RemiseCreeeOut, response_model_exclude_unset=True,
             summary="Creer une remise de materiel a signer (la signature du salarie se fait dans Kikan)",
             description=("Le materiel passe affecte, les besoins designes sont soldes, la charte de l'entite est jointe. "
                          "Idempotent par id_externe. Reserve a l'informatique : jeton assistant (?dry_run=true puis "
                          "confirmation par la personne) ; un jeton outil recoit 403."),
             responses=_erreurs({403: ECRITURE_REFUSEE + " ; jeton outil, ou personne qui n'est pas de l'informatique",
                                 404: INTROUVABLE + " (salarie ou materiel)",
                                 409: ("Salarie sorti, materiel deja affecte, reforme ou non restitue, besoin deja clos, ou "
                                       "identifiant externe deja utilise hors du perimetre"),
                                 422: "Donnees invalides, besoin inconnu ou d'un autre salarie", 429: TROP_EN_ATTENTE}),
             openapi_extra=_droit("remises_ecriture"))
def creer_remise_v1(data: RemiseIn, dry_run: bool = False, auth: ApiAuth = Depends(api_auth),
                    session: Session = Depends(get_session)):
    auth.need("remises_ecriture")
    _refuser_assistant_hors_simulation(auth, dry_run)
    _id_externe_propre(data.id_externe)
    _id_externe_propre(data.salarie_id_externe)
    item = _normaliser_assistant(session, auth, "remises", data.model_dump())
    profil = _profil(auth, remise_regles.PROFIL_OUTIL)
    resultat = _appliquer(session, lambda: remise_api.creer_remise(session, auth.systeme, auth.scope, item, profil=profil,
                                                                   acteur=auth.actor), dry_run)
    cree = resultat["resultat"] == "cree"
    audit(auth.actor, "api_remise_simulation" if dry_run else "api_remise",
          target=None if dry_run and cree else f"remises/{resultat['id']}",
          detail=f"{resultat['resultat']}, {len(resultat['materiel_ids'])} materiel(s), {len(resultat['besoins_soldes'])} besoin(s)")
    reponse = {"simulation": dry_run, "resultat": resultat["resultat"], "id": None if dry_run and cree else resultat["id"],
               "id_externe": data.id_externe, "signee": resultat["signee"], "materiel_ids": resultat["materiel_ids"],
               "besoins_soldes": resultat["besoins_soldes"], "charte_jointe": resultat["charte_jointe"]}
    if auth.assistant and cree:
        contenu = {**RemiseIn.model_validate(item).model_dump(mode="json"), "charte_jointe": resultat["charte_jointe"]}
        reponse["confirmation"] = _proposer(session, auth, "remises", contenu, resultats.CREE, None, resultat["etat"],
                                            entite_id=resultat["entite_id"])
    return reponse


@router.post("/remises/{remise_id}/non-restitution", response_model=NonRestitutionOut, response_model_exclude_unset=True,
             summary="Constater la non-restitution de materiel d'une remise (perte, vol, refus...) : definitif",
             description=("Salarie en depart seulement. Le materiel passe non_restitue ; s'il ne detient plus rien, son depart "
                          "se cloture (sorti, acces coupe). Reserve a l'informatique : jeton assistant (?dry_run=true puis "
                          "confirmation par la personne) ; un jeton outil recoit 403."),
             responses=_erreurs({403: ECRITURE_REFUSEE + " ; jeton outil, ou personne qui n'est pas de l'informatique",
                                 404: INTROUVABLE,
                                 409: "Salarie pas en depart, ou materiel non detenu au titre de cette remise (ou deja traite)",
                                 429: TROP_EN_ATTENTE}),
             openapi_extra=_droit("remises_ecriture"))
def constater_non_restitution_v1(data: NonRestitutionIn, remise_id: int = Path(ge=1, le=2_147_483_647), dry_run: bool = False,
                                 auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
    auth.need("remises_ecriture")
    _refuser_assistant_hors_simulation(auth, dry_run)
    profil = _profil(auth, remise_regles.PROFIL_OUTIL)
    item = data.model_dump()
    resultat = _appliquer(session, lambda: remise_api.constater(session, auth.scope, remise_id, item, profil=profil), dry_run)
    audit(auth.actor, "api_non_restitution_simulation" if dry_run else "api_non_restitution", target=f"remises/{resultat['id']}",
          detail=f"{len(resultat['materiel_ids'])} actif(s), motif:{data.motif}, "
                 f"{resultat['statut_salarie_precedent']} -> {resultat['statut_salarie']}")
    reponse = {"simulation": dry_run, "resultat": resultat["resultat"], "id": resultat["id"],
               "materiel_ids": resultat["materiel_ids"], "statut_salarie_precedent": resultat["statut_salarie_precedent"],
               "statut_salarie": resultat["statut_salarie"], "cloture_du_depart": resultat["cloture_du_depart"]}
    if auth.assistant:
        contenu = {"remise_id": remise_id, "materiel_ids": resultat["materiel_ids"], "motif": data.motif,
                   "statut_salarie_precedent": resultat["statut_salarie_precedent"],
                   "cloture_du_depart": resultat["cloture_du_depart"]}
        reponse["confirmation"] = _proposer(session, auth, "non_restitutions", contenu, resultats.MODIFIE, resultat["id"],
                                            resultat["etat"], entite_id=resultat["entite_id"])
    return reponse


@router.post("/echanges/preparations", response_model=PreparationCreeeOut, response_model_exclude_unset=True,
             summary="Preparer un echange de materiel a signer sur tablette dans Kikan",
             description=("Ne modifie ni le stock ni les besoins avant la signature humaine. Reserve a l'informatique : "
                          "jeton assistant (?dry_run=true puis confirmation par la personne) ; un jeton outil recoit 403."),
             responses=_erreurs({403: ECRITURE_REFUSEE + " ; jeton outil, ou personne qui n'est pas de l'informatique",
                                 404: INTROUVABLE + " (salarie ou materiel)",
                                 409: "Salarie sorti, materiel indisponible ou deja dans une preparation active",
                                 422: "Donnees invalides", 429: TROP_EN_ATTENTE}),
             openapi_extra=_droit("remises_ecriture"))
def preparer_echange_v1(data: PreparationEchangeIn, dry_run: bool = False, auth: ApiAuth = Depends(api_auth),
                        session: Session = Depends(get_session)):
    auth.need("remises_ecriture")
    _refuser_assistant_hors_simulation(auth, dry_run)
    _id_externe_propre(data.id_externe)
    _id_externe_propre(data.salarie_id_externe)
    item = _normaliser_assistant(session, auth, "echanges_preparations", data.model_dump())
    profil = _profil(auth, remise_regles.PROFIL_OUTIL)
    resultat = _appliquer(
        session,
        lambda: preparations_api.creer_preparation_echange(
            session, auth.systeme, auth.scope, item, profil=profil, acteur=auth.actor
        ),
        dry_run,
    )
    cree = resultat["resultat"] == "cree"
    audit(auth.actor, "api_preparation_echange_simulation" if dry_run else "api_preparation_echange",
          target=None if dry_run and cree else f"preparations/{resultat['id']}",
          detail=f"{resultat['resultat']}, {len(resultat['nouveaux_ids'])} nouveau(x), {len(resultat['anciens'])} ancien(s)")
    reponse = {
        "simulation": dry_run, "resultat": resultat["resultat"],
        "id": None if dry_run and cree else resultat["id"],
        "id_externe": data.id_externe, "salarie_id_externe": data.salarie_id_externe,
        "entite_code": resultat["entite_code"], "type": resultat["type"], "statut": resultat["statut"],
        "nouveaux_ids": resultat["nouveaux_ids"], "anciens": resultat["anciens"],
        "besoin_ids": resultat["besoin_ids"], "charte_jointe": resultat["charte_jointe"],
        "cree_le": resultat["cree_le"], "expire_le": resultat["expire_le"],
        "assignment_id": resultat["assignment_id"],
    }
    if auth.assistant and cree:
        contenu = PreparationEchangeIn.model_validate(item).model_dump(mode="json")
        reponse["confirmation"] = _proposer(session, auth, "echanges_preparations", contenu, resultats.CREE, None,
                                            resultat["etat"], entite_id=resultat["entite_id"])
    return reponse


@router.post("/restitutions/preparations", response_model=PreparationCreeeOut, response_model_exclude_unset=True,
             summary="Preparer une restitution de materiel a signer sur tablette dans Kikan",
             description=("Ne modifie pas le stock avant la signature humaine. Reserve a l'informatique : "
                          "jeton assistant (?dry_run=true puis confirmation par la personne) ; un jeton outil recoit 403."),
             responses=_erreurs({403: ECRITURE_REFUSEE + " ; jeton outil, ou personne qui n'est pas de l'informatique",
                                 404: INTROUVABLE + " (salarie ou materiel)",
                                 409: "Aucun materiel a restituer ou deja dans une preparation active",
                                 422: "Donnees invalides", 429: TROP_EN_ATTENTE}),
             openapi_extra=_droit("remises_ecriture"))
def preparer_restitution_v1(data: PreparationRestitutionIn, dry_run: bool = False, auth: ApiAuth = Depends(api_auth),
                            session: Session = Depends(get_session)):
    auth.need("remises_ecriture")
    _refuser_assistant_hors_simulation(auth, dry_run)
    _id_externe_propre(data.id_externe)
    _id_externe_propre(data.salarie_id_externe)
    item = _normaliser_assistant(session, auth, "restitutions_preparations", data.model_dump())
    profil = _profil(auth, remise_regles.PROFIL_OUTIL)
    resultat = _appliquer(
        session,
        lambda: preparations_api.creer_preparation_restitution(
            session, auth.systeme, auth.scope, item, profil=profil, acteur=auth.actor
        ),
        dry_run,
    )
    cree = resultat["resultat"] == "cree"
    audit(auth.actor, "api_preparation_restitution_simulation" if dry_run else "api_preparation_restitution",
          target=None if dry_run and cree else f"preparations/{resultat['id']}",
          detail=f"{resultat['resultat']}, {len(resultat['anciens'])} materiel(s)")
    reponse = {
        "simulation": dry_run, "resultat": resultat["resultat"],
        "id": None if dry_run and cree else resultat["id"],
        "id_externe": data.id_externe, "salarie_id_externe": data.salarie_id_externe,
        "entite_code": resultat["entite_code"], "type": resultat["type"], "statut": resultat["statut"],
        "nouveaux_ids": resultat["nouveaux_ids"], "anciens": resultat["anciens"],
        "besoin_ids": resultat["besoin_ids"], "charte_jointe": resultat["charte_jointe"],
        "cree_le": resultat["cree_le"], "expire_le": resultat["expire_le"],
        "assignment_id": resultat["assignment_id"],
    }
    if auth.assistant and cree:
        contenu = PreparationRestitutionIn.model_validate(item).model_dump(mode="json")
        reponse["confirmation"] = _proposer(session, auth, "restitutions_preparations", contenu, resultats.CREE, None,
                                            resultat["etat"], entite_id=resultat["entite_id"])
    return reponse


@router.get("/preparations-signature", response_model=list[PreparationOut],
            summary="Lister les preparations d'echange et de restitution (sans nom du salarie)",
            responses=_erreurs({403: DROIT_INSUFFISANT}),
            openapi_extra=_droit("remises_lecture"))
def lister_preparations_v1(
    request: Request,
    salarie_id_externe: str | None = None,
    statut: Literal["a_signer", "signee", "annulee", "expiree"] | None = None,
    type: Literal["echange", "restitution"] | None = None,
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    auth: ApiAuth = Depends(api_auth),
    session: Session = Depends(get_session),
):
    auth.need("remises_lecture")
    q = select(PreparationMouvement).join(User, User.id == PreparationMouvement.user_id)
    if not auth.scope.globale:
        if not auth.scope.ids:
            return []
        q = q.where(User.entite_id.in_(auth.scope.ids))
    if salarie_id_externe:
        _id_externe_propre(salarie_id_externe)
        lien = integration.get_link(session, auth.systeme, "user", salarie_id_externe)
        if lien is None:
            return []
        q = q.where(PreparationMouvement.user_id == lien.kikan_id)
    if type:
        q = q.where(PreparationMouvement.type == type)
    if statut == "a_signer":
        q = q.where(PreparationMouvement.statut == "a_signer", PreparationMouvement.expire_le > utcnow())
    elif statut == "expiree":
        q = q.where(
            (PreparationMouvement.statut == "expiree")
            | ((PreparationMouvement.statut == "a_signer") & (PreparationMouvement.expire_le <= utcnow()))
        )
    elif statut:
        q = q.where(PreparationMouvement.statut == statut)
    rows = session.exec(q.order_by(PreparationMouvement.id.desc()).offset(offset).limit(limit)).all()
    reponse = preparations_api.vues(session, auth.systeme, rows)
    _tracer_salaries(auth, request, "api_preparations_lecture", [p.user_id for p in rows], lignes=len(reponse),
                     filtre=salarie_id_externe is not None or statut is not None or type is not None)
    return reponse


@router.get("/preparations-signature/{preparation_id}", response_model=PreparationOut,
            summary="Lire une preparation d'echange ou de restitution",
            responses=_erreurs({403: DROIT_INSUFFISANT, 404: "Préparation introuvable"}),
            openapi_extra=_droit("remises_lecture"))
def lire_preparation_v1(request: Request, preparation_id: int = Path(ge=1, le=2_147_483_647),
                        auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
    auth.need("remises_lecture")
    try:
        prep, _ = preparations_api.preparation_visible(session, auth.scope, preparation_id)
    except arrivees.Refus as exc:
        raise HTTPException(exc.code, exc.message) from exc
    reponse = preparations_api.vues(session, auth.systeme, [prep])[0]
    _tracer_salaries(auth, request, "api_preparation_lecture", [prep.user_id], lignes=1,
                     cible=prep.id, objet="preparations-signature")
    return reponse


# --- Acces applicatifs et report d'echeance (lot 0d-5) ---

def _pour(auth: ApiAuth) -> str:
    """Jeton assistant : le compte qui a delegue la conversation et sa delegation, dans le detail de l'audit (lectures et
    ecritures de ce lot, comme la lecture d'un document signe)."""
    return f", pour {auth.account.username}, delegation {auth.delegation.id}" if auth.assistant and auth.account else ""


def _tracer_salaries(auth: ApiAuth, request: Request, action: str, ids: list[int | None], *, lignes: int | None = None,
                     filtre: bool = False, cible: int | None = None, objet: str = "users") -> None:
    """Lecture de donnees personnelles, a appeler reponse prete et juste avant de la rendre : pas de trace, pas de donnee (503).
    ids : les salaries concernes, chacun une fois ; objet et cible : la fiche lue. Le detail ne porte que des identifiants
    internes : ni nom, ni matricule, ni e-mail, ni terme cherche, ni identifiant externe."""
    ids = sorted({i for i in ids if i is not None})
    cites = f"{ids[0]}..{ids[-1]}" if len(ids) > MAX_IDS_TRACES else ",".join(map(str, ids)) or "aucun"
    detail = (f"jeton={auth.token.id} lignes={len(ids) if lignes is None else lignes} filtre={'oui' if filtre else 'non'} "
              f"ids={cites}{_pour(auth)}")
    audit_lecture(auth.actor, action, target=None if cible is None else f"{objet}/{cible}", ip=client_ip(request), detail=detail)


def _application_out(application: Application, entites: dict[int, str]) -> dict:
    return {"id": application.id, "nom": application.nom, "description": application.description,
            "entite_code": entites.get(application.entite_id), "actif": application.actif}


@router.get("/applications", response_model=list[ApplicationOut],
            summary="Catalogue des applications du perimetre (pagine)",
            description="Catalogue commun et applications des entites du perimetre, actives ou non. Ordre : nom.",
            responses=_erreurs({403: DROIT_INSUFFISANT}), openapi_extra=_droit("applications_lecture"))
def list_applications_v1(limit: int = Query(100, ge=1, le=500), offset: DecalageHistorique = 0,
                         actif: bool | None = Query(None, description="true : actives seulement ; false : desactivees"),
                         auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
    auth.need("applications_lecture")
    stmt = acces_service.catalogue_visible(select(Application), auth.scope)
    if actif is not None:
        stmt = stmt.where(Application.actif == actif)
    applications = session.exec(stmt.order_by(func.lower(Application.nom), Application.id).offset(offset).limit(limit)).all()
    entites = {e.id: e.code for e in session.exec(select(Entite)).all()}
    return [_application_out(a, entites) for a in applications]


@router.get("/applications/{application_id}", response_model=ApplicationOut, summary="Lire une application du catalogue",
            responses=_erreurs({403: DROIT_INSUFFISANT, 404: INTROUVABLE}), openapi_extra=_droit("applications_lecture"))
def get_application_v1(application_id: int = Path(ge=1, le=2_147_483_647), auth: ApiAuth = Depends(api_auth),
                       session: Session = Depends(get_session)):
    auth.need("applications_lecture")
    application = session.get(Application, application_id)
    if not acces_service.application_visible(auth.scope, application):
        raise HTTPException(404, acces_service.APPLICATION_INTROUVABLE)
    return _application_out(application, _code_entite(session, application.entite_id))


@router.get("/users/{id_externe}/applications", response_model=list[AccesOut],
            summary="Acces applicatifs d'un salarie (accordes, refuses ou retires)",
            description="Ni le compte qui a attribue l'acces, ni d'autre donnee du salarie. Chaque lecture est tracee.",
            responses=_erreurs({403: DROIT_INSUFFISANT, 404: INTROUVABLE, 503: LECTURE_503}), openapi_extra=_droit("applications_lecture"))
def list_acces_v1(request: Request, id_externe: str = Path(max_length=100), auth: ApiAuth = Depends(api_auth),
                  session: Session = Depends(get_session)):
    auth.need("applications_lecture")
    user = _salarie(session, auth, id_externe)
    acces = acces_api.lister(session, user.id)
    _auditer_lecture(auth, "api_acces_lecture", f"users/{user.id}", f"{len(acces)} acces")
    return acces


@router.post("/users/{id_externe}/applications", response_model=AccesEcritOut, response_model_exclude_unset=True,
             summary="Accorder, modifier ou enregistrer comme refuse l'acces d'un salarie a une application",
             description=("Une ligne par salarie et par application : la renvoyer la modifie ; meme acces et meme note : "
                          "inchange. Salarie sorti : aucun acces accorde (409, comme a l'ecran) ; l'enregistrer comme refuse "
                          "reste permis. RH ou informatique : jeton assistant seulement (?dry_run=true puis confirmation par la "
                          "personne) ; un jeton outil recoit 403."),
             responses=_erreurs({403: ECRITURE_REFUSEE + " ; jeton outil, ou personne ni RH ni informatique",
                                 404: INTROUVABLE + " (salarie ou application)",
                                 409: "Salarie sorti : aucun acces ne peut lui etre accorde",
                                 422: "Donnees invalides", 429: TROP_EN_ATTENTE}),
             openapi_extra=_droit("applications_ecriture"))
def attribuer_acces_v1(request: Request, data: AccesIn, id_externe: str = Path(max_length=100), dry_run: bool = False,
                       auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
    auth.need("applications_ecriture")
    _refuser_assistant_hors_simulation(auth, dry_run)
    _id_externe_propre(id_externe)
    item = _normaliser_assistant(session, auth, "acces", {**data.model_dump(), "salarie_id_externe": id_externe})
    profil = _profil(auth, acces_regles.PROFIL_OUTIL)
    resultat = _appliquer(session, lambda: acces_api.attribuer(session, auth.systeme, auth.scope, id_externe, item,
                                                               profil=profil, acteur=auth.actor), dry_run)
    cree = resultat["resultat"] == "cree"
    audit(auth.actor, "api_acces_applicatif_simulation" if dry_run else "api_acces_applicatif",
          target=None if dry_run and cree else f"acces_applicatifs/{resultat['id']}", ip=client_ip(request),
          detail=f"{resultat['resultat']}, application {data.application_id}, acces {'oui' if data.acces else 'non'}"
                 + _pour(auth))
    reponse = {"simulation": dry_run, "resultat": resultat["resultat"], "id": None if dry_run and cree else resultat["id"],
               "id_externe": id_externe, "application_id": data.application_id, "acces": data.acces, "note": item.get("note"),
               "acces_precedent": resultat["acces_precedent"]}
    if auth.assistant and resultat["resultat"] != "inchange":
        # Acces et niveau actuels montres sur la carte ; la situation (etat) est revue au clic.
        contenu = {"salarie_id_externe": id_externe, "application_id": data.application_id,
                   "acces_precedent": resultat["acces_precedent"], "note_precedente": resultat["note_precedente"],
                   "acces": data.acces, "note": item.get("note")}
        reponse["confirmation"] = _proposer(session, auth, "acces", contenu, resultat["resultat"], resultat["id"],
                                            resultat["etat"], entite_id=resultat["entite_id"])
    return reponse


@router.delete("/acces-applicatifs/{acces_id}", response_model=RetraitAccesOut, response_model_exclude_unset=True,
               summary="Retirer un acces applicatif (la ligne est supprimee)",
               description=("Quel que soit le statut du salarie (un depart se termine par le retrait de ses acces). RH ou "
                            "informatique : jeton assistant seulement (?dry_run=true puis confirmation par la personne) ; un "
                            "jeton outil recoit 403."),
               responses=_erreurs({403: ECRITURE_REFUSEE + " ; jeton outil, ou personne ni RH ni informatique",
                                   404: INTROUVABLE, 429: TROP_EN_ATTENTE}),
               openapi_extra=_droit("applications_ecriture"))
def retirer_acces_v1(request: Request, acces_id: int = Path(ge=1, le=2_147_483_647), dry_run: bool = False,
                     auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
    auth.need("applications_ecriture")
    _refuser_assistant_hors_simulation(auth, dry_run)
    profil = _profil(auth, acces_regles.PROFIL_OUTIL)
    resultat = _appliquer(session, lambda: acces_api.retirer(session, auth.systeme, auth.scope, acces_id, profil=profil),
                          dry_run)
    audit(auth.actor, "api_acces_applicatif_retrait_simulation" if dry_run else "api_acces_applicatif_retrait",
          target=f"acces_applicatifs/{acces_id}", ip=client_ip(request),
          detail=f"application {resultat['application_id']}" + _pour(auth))
    reponse = {"simulation": dry_run, "resultat": resultat["resultat"], "id": acces_id,
               "salarie_id_externe": resultat["salarie_id_externe"], "application_id": resultat["application_id"],
               "acces": resultat["acces"]}
    if auth.assistant:
        contenu = {"acces_id": acces_id, "application_id": resultat["application_id"], "acces": resultat["acces"],
                   "note": resultat["note"]}
        reponse["confirmation"] = _proposer(session, auth, "retraits_acces", contenu, resultats.SUPPRIME, acces_id, resultat["etat"],
                                            entite_id=resultat["entite_id"])
    return reponse


@router.post("/assets/{id_externe}/report-echeance", response_model=ReportEcheanceOut, response_model_exclude_unset=True,
             summary="Reporter, avancer ou retirer l'echeance de renouvellement d'un materiel",
             description=("Materiel en stock ou affecte seulement. L'historique garde l'ancienne echeance et le motif. "
                          "Envoyer `echeance: null` avec un `motif` obligatoire retire l'echeance (plus de suivi de "
                          "renouvellement) et repond 202 (RetraitEcheanceSimuleOut). Un report garde sa reponse 200 "
                          "(ReportEcheanceOut). Reserve a l'informatique : jeton assistant (?dry_run=true puis "
                          "confirmation par la personne) ; un jeton outil recoit 403."),
             responses={**RETRAIT_ECHEANCE_SIMULE,
                        **_erreurs({403: ECRITURE_REFUSEE + " ; jeton outil, ou personne qui n'est pas de l'informatique",
                                    404: INTROUVABLE,
                                    409: "Materiel rendu, reforme ou non restitue, ou echeance deja a cette date",
                                    422: "Echeance passee ou au-dela de l'échéance maximale réglée (5 ans par défaut), motif absent pour un retrait, ou donnees invalides", 429: TROP_EN_ATTENTE})},
             openapi_extra=_droit("assets_ecriture"))
def reporter_echeance_v1(request: Request, data: ReportEcheanceIn, id_externe: str = Path(max_length=100),
                         dry_run: bool = False, auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
    auth.need("assets_ecriture")
    _refuser_assistant_hors_simulation(auth, dry_run)
    _id_externe_propre(id_externe)
    item = _normaliser_assistant(session, auth, "echeances", {**data.model_dump(), "id_externe": id_externe})
    profil = _profil(auth, echeance_regles.PROFIL_OUTIL)
    resultat = _appliquer(session, lambda: echeance_api.reporter(session, auth.systeme, auth.scope, id_externe, item,
                                                                 profil=profil, acteur=auth.actor), dry_run)
    precedente = resultat["echeance_precedente"]
    audit(auth.actor, "api_echeance_report_simulation" if dry_run else "api_echeance_report", target=f"assets/{resultat['id']}",
          ip=client_ip(request), detail=f"{precedente or 'aucune'} -> {resultat['echeance'] or 'aucune'}" + _pour(auth))   # jamais le motif
    reponse = {"simulation": dry_run, "resultat": resultat["resultat"], "id": resultat["id"], "id_externe": id_externe,
               "echeance_precedente": precedente, "echeance": resultat["echeance"]}
    if auth.assistant:
        contenu = {"id_externe": id_externe, "echeance_precedente": precedente.isoformat() if precedente else None,
                   "echeance": data.echeance.isoformat() if data.echeance else None, "motif": item.get("motif")}
        confirmation = _proposer(session, auth, "echeances", contenu, resultats.MODIFIE, resultat["id"], resultat["etat"])
        if data.echeance is None:
            retrait = RetraitEcheanceSimuleOut(
                simulation=True, resultat=resultats.MODIFIE, id=resultat["id"], id_externe=id_externe,
                echeance_precedente=precedente, confirmation=confirmation,
            )
            return JSONResponse(retrait.model_dump(mode="json"), status_code=202)
        reponse["confirmation"] = confirmation
    return reponse


@router.post("/assets/_batch", response_model=LotOut, response_model_exclude_unset=True,
             summary="Creer ou mettre a jour du materiel par lot (100 au plus, idempotent par id_externe)",
             description=MISE_A_JOUR_MATERIEL,
             responses=_erreurs({403: ECRITURE_REFUSEE}), openapi_extra=_droit("assets_ecriture"))
def put_assets(data: AssetBatch, dry_run: bool = False, auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
    auth.need("assets_ecriture")
    return _run(session, auth, "asset", [i.model_dump() for i in data.items], dry_run)


@router.put("/assets/{id_externe}", response_model=ResultatElement, response_model_exclude_unset=True,
            summary="Creer ou mettre a jour un materiel (idempotent par id_externe)",
            description=MISE_A_JOUR_MATERIEL,
            responses=_erreurs({403: ECRITURE_REFUSEE, 429: TROP_EN_ATTENTE}), openapi_extra=_droit("assets_ecriture"))
def put_asset(id_externe: str, data: AssetPut, dry_run: bool = False, auth: ApiAuth = Depends(api_auth),
              session: Session = Depends(get_session)):
    auth.need("assets_ecriture")
    item = data.model_dump()
    item["id_externe"] = id_externe
    resultat = _ecrire_unitaire(session, auth, "assets", item, dry_run)
    if resultat["resultat"] == "refuse" and echeance_regles.est_refus_saisie(resultat.get("message")):
        raise HTTPException(422, resultat["message"])   # echeance d'une creation : refus de saisie (passee ou au-dela du maximum regle)
    return resultat


DUPLICATION_REFUSEE = (
    "Droit insuffisant pour ce jeton ; jeton outil sans assets_ecriture ; "
    "jeton assistant : sans materiel_duplication, sans simulation (?dry_run=true), role autre qu'informatique, "
    "ou copier_notes=true (interdit)"
)


class DuplicationSimuleeOut(BaseModel):
    simulation: Literal[True]
    resultat: Literal["cree"]
    asset_id: int
    nb_exemplaires: int
    confirmation: ConfirmationProposeeOut


DUPLICATION_SIMULEE = {202: {"model": DuplicationSimuleeOut,
                             "description": "Jeton assistant : carte proposee, rien n'est ecrit avant le clic de la personne"}}
_REPONSES_DUPLICATION = {**DUPLICATION_SIMULEE, **_erreurs({
    403: DUPLICATION_REFUSEE,
    404: INTROUVABLE,
    409: "Materiel modele sans type, ou valeur prise au meme instant par une autre requete",
    422: "Donnees invalides, ou lignes refusees (corps : detail et lignes[{ligne, champ, erreur}]) : "
         "rien n'est cree tant qu'une ligne est invalide",
    429: TROP_EN_ATTENTE,
})}
_REPONSES_DUPLICATION[422]["model"] = duplication_materiel.ErreurLignes


def _proposer_duplication(session: Session, request: Request, auth: ApiAuth, asset_id: int,
                          data: duplication_materiel.DuplicationIn, dry_run: bool) -> JSONResponse:
    """Duplication par un jeton assistant : droit dedie materiel_duplication, informatique, ?dry_run=true, notes jamais copiees."""
    auth.need("materiel_duplication")
    _refuser_assistant_hors_simulation(auth, dry_run)
    if data.copier_notes:
        raise HTTPException(403, "Un jeton assistant ne peut jamais copier les notes d'un matériel")
    modele = assets_ui.visible_asset(session, auth.scope, asset_id)
    normalise = _normaliser_assistant(session, auth, "materiel_duplication",
                                      {"exemplaires": [e.model_dump() for e in data.exemplaires]})
    data_propre = duplication_materiel.DuplicationIn(exemplaires=normalise["exemplaires"], copier_notes=False)
    try:
        lignes = duplication_materiel.verifier_duplication(
            session, modele, data_propre, permet=auth.scope.allows,
            nommer_detenteur=auth.has("assets_lecture"),
        )
    except duplication_materiel.LignesInvalides as exc:
        return duplication_materiel.refus_lignes(exc)
    exemplaires_contenu = [{"numero_serie": s, "identifiant_interne": i} for s, i in lignes]
    contenu = {
        "asset_id": modele.id,
        "notes_copiees": False,
        "nb_exemplaires": len(exemplaires_contenu),
        "statut": AssetStatus.stock.value,
        "exemplaires": exemplaires_contenu,
    }
    etat = duplication_materiel.empreinte_modele(modele)
    audit(auth.actor, "api_materiel_duplication_simulation", target=f"assets/{modele.id}", ip=client_ip(request),
          detail=f"simulation : {len(exemplaires_contenu)} exemplaire(s)" + _pour(auth))
    confirmation = _proposer(session, auth, "materiel_duplication", contenu, resultats.CREE, modele.id, etat)
    reponse = DuplicationSimuleeOut(simulation=True, resultat=resultats.CREE, asset_id=modele.id,
                                    nb_exemplaires=len(exemplaires_contenu), confirmation=confirmation)
    return JSONResponse(reponse.model_dump(mode="json"), status_code=202)


@router.post("/materiel/{asset_id}/duplication", response_model=duplication_materiel.DuplicationOut, status_code=201,
             summary="Dupliquer un materiel en 1 a 50 exemplaires (tout ou rien ; jeton assistant : sous confirmation, 202)",
             description=("Copie type, marque, modele, date d'achat, fin de garantie et entite du materiel modele ; les "
                          "exemplaires arrivent en stock. Jamais copies : numero de serie, identifiant interne (a fournir par "
                          "exemplaire : l'un des deux au moins), identifiant externe, echeance de renouvellement, affectation, "
                          "historique, tickets. Jeton outil (droit assets_ecriture) : ecriture directe (201), notes copiees "
                          "seulement si copier_notes est vrai. Jeton assistant (droit dedie materiel_duplication, role "
                          "informatique, ?dry_run=true obligatoire) : 1 carte unique en tout ou rien (202), copier_notes=true "
                          "refuse (403). Une seule transaction : une ligne invalide refuse tout."),
             responses=_REPONSES_DUPLICATION, openapi_extra=_droit("assets_ecriture", "materiel_duplication"))
def dupliquer_materiel_v1(request: Request, data: duplication_materiel.DuplicationIn,
                          asset_id: int = Path(ge=1, le=2_147_483_647),
                          dry_run: bool = Query(False, description=(
                              "Jeton assistant : obligatoire (true), rien n'est écrit avant le clic de la personne. "
                              "Ignoré pour un jeton outil, qui écrit directement.")),
                          auth: ApiAuth = Depends(api_auth),
                          session: Session = Depends(get_session)):
    auth.need_un("assets_ecriture", "materiel_duplication")
    if auth.assistant:
        return _proposer_duplication(session, request, auth, asset_id, data, dry_run)
    auth.need("assets_ecriture")
    modele = assets_ui.visible_asset(session, auth.scope, asset_id)
    try:
        crees = duplication_materiel.dupliquer(session, modele, data, permet=auth.scope.allows, source=auth.systeme)
        session.commit()
    except duplication_materiel.LignesInvalides as exc:
        session.rollback()
        return duplication_materiel.refus_lignes(exc)
    except IntegrityError as exc:
        session.rollback()
        raise HTTPException(409, "Valeur déjà utilisée") from exc
    audit(auth.actor, "api_materiel_duplication", target=f"assets/{modele.id}", ip=client_ip(request),
          detail=duplication_materiel.trace(modele, crees, data.copier_notes))
    return {"crees": [{"id": a.id, "numero_serie": a.numero_serie, "identifiant_interne": a.identifiant_interne} for a in crees]}


@router.post("/users/_batch", response_model=LotOut, response_model_exclude_unset=True,
             summary="Creer ou mettre a jour des salaries par lot (100 au plus, idempotent par id_externe)",
             responses=_erreurs({403: ECRITURE_REFUSEE}), openapi_extra=_droit("users_ecriture"))
def put_users(data: UserBatch, dry_run: bool = False, auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
    auth.need("users_ecriture")
    return _run(session, auth, "user", [i.model_dump() for i in data.items], dry_run)


@router.put("/users/{id_externe}", response_model=ResultatElement, response_model_exclude_unset=True,
            summary="Creer ou mettre a jour un salarie (idempotent par id_externe)",
            description=LIER_SALARIE,
            responses=_erreurs({403: ECRITURE_REFUSEE, 429: TROP_EN_ATTENTE}), openapi_extra=_droit("users_ecriture"))
def put_user(id_externe: str, data: UserPut, dry_run: bool = False, auth: ApiAuth = Depends(api_auth),
             session: Session = Depends(get_session)):
    auth.need("users_ecriture")
    item = data.model_dump()
    item["id_externe"] = id_externe
    return _ecrire_unitaire(session, auth, "users", item, dry_run)


# --- Tickets (/v1/tickets*, lot G7) ---

class TicketPut(BaseModel):
    model_config = ConfigDict(extra="forbid")
    nature_code: str = Field(min_length=1, max_length=40)
    titre: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=5000)
    criticite: str = Field(default="moyenne", max_length=20)
    canal: str = Field(default="api", pattern="^(api|email)$")
    signaler_securite: bool = False
    suspicion_securite: Literal["aucune", "phishing", "vol"] = Field(
        default="aucune",
        description="Canal email, creation seulement : suspicion relevee par l'analyse du mail. Elle compte dans « Securite a qualifier » "
                    "sans appliquer de niveau (ni alerte, ni masquage) ; seule l'informatique l'efface ou la qualifie. Ignoree sur un "
                    "ticket existant ; refusee (422) sur le canal api.")
    demandeur_email: str | None = Field(default=None, max_length=200)
    demandeur_matricule: str | None = Field(default=None, max_length=50)
    demandeur_id_externe: str | None = Field(default=None, max_length=100)
    asset_id_externe: str | None = Field(default=None, max_length=100)
    asset_identifiant: str | None = Field(default=None, max_length=100)
    materiel_hors_affectation: bool = False
    entite_code: str | None = Field(default=None, max_length=100)


class TicketStatutIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    statut: str = Field(min_length=1, max_length=20)


class TicketCommentIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    contenu: str = Field(min_length=1, max_length=4000)
    interne: bool = False
    auteur_type: Literal["demandeur", "it"] = "demandeur"


def _ticket_by_ref(session: Session, auth: ApiAuth, reference: str) -> Ticket:
    ref = (reference or "").strip().upper()
    ticket = session.exec(
        select(Ticket).where(func.upper(Ticket.reference) == ref, Ticket.anonymise_le.is_(None))
    ).first()
    if not ticket or not auth.scope.allows(ticket.entite_id):
        raise HTTPException(404, "Ticket introuvable")
    return ticket


def _ticket_v1_dict(
    ticket: Ticket,
    *,
    ents: dict[int, str],
    id_externe: str | None = None,
    comments: list[TicketComment] | None = None,
    correctif: TicketCorrectif | None = None,
) -> dict:
    sensible = ticket.niveau_securite in lectures_regles.TICKET_SENSIBLE
    out = {
        "id": ticket.id,
        "reference": ticket.reference,
        "id_externe": id_externe,
        "entite_code": ents.get(ticket.entite_id) if ticket.entite_id is not None else None,
        "nature_code": ticket.nature_code,
        "criticite": ticket.criticite,
        "statut": ticket.statut,
        "canal": ticket.canal,
        "demandeur_verifie": ticket.demandeur_verifie,
        "niveau_securite": ticket.niveau_securite,
        "nb_mails": ticket.nb_mails,
        "texte_masque": sensible,
        "titre": None if sensible else ticket.titre,
        "description": None if sensible else ticket.description,
        "correctif": tickets_svc.serialiser_correctif(correctif, ticket=ticket),
        "cree_le": ticket.cree_le,
        "resolu_le": ticket.resolu_le,
        "ferme_le": ticket.ferme_le,
        "maj_le": ticket.maj_le,
        "maj_publique_le": ticket.maj_publique_le,
    }
    if comments is not None:
        out["commentaires"] = (
            []
            if sensible
            else [
                {"id": c.id, "interne": c.interne, "contenu": c.contenu, "cree_le": c.cree_le}
                for c in comments
            ]
        )
    return out


def _resolve_v1_demandeur(session: Session, auth: ApiAuth, data: TicketPut) -> User | None:
    provided = sum(1 for v in (data.demandeur_email, data.demandeur_matricule, data.demandeur_id_externe) if v)
    if provided == 0:
        return None
    if provided > 1:
        raise HTTPException(422, "Indiquez un seul identifiant de demandeur (email, matricule ou id_externe)")
    if data.demandeur_email:
        email = expediteur_inconnu.normaliser_adresse(data.demandeur_email)
        if not expediteur_inconnu.est_cherchable(email):
            raise HTTPException(422, "Adresse e-mail invalide")
        matches = session.exec(
            auth.scope.users(
                select(User).where(func.lower(User.email) == email, User.statut == EmployeeStatus.actif)
            )
        ).all()
        if not matches and data.canal == "email" and expediteur_inconnu.est_une_adresse(email):
            return None  # absent, inactif ou hors perimetre : meme reponse, rien ne revele lequel
        if len(matches) != 1:
            raise HTTPException(422, "Salarié actif introuvable ou ambigu pour cette adresse e-mail")
        return matches[0]
    if data.demandeur_matricule:
        mat = data.demandeur_matricule.strip().lower()
        user = session.exec(
            auth.scope.users(
                select(User).where(func.lower(User.matricule) == mat, User.statut == EmployeeStatus.actif)
            )
        ).first()
        if not user:
            raise HTTPException(422, "Salarié actif introuvable dans le périmètre")
        return user
    link = integration.get_link(session, auth.systeme, "user", data.demandeur_id_externe.strip())
    user = session.get(User, link.kikan_id) if link else None
    if not user or user.statut != EmployeeStatus.actif or not auth.scope.allows(user.entite_id):
        raise HTTPException(422, "Salarié actif introuvable dans le périmètre")
    return user


MATERIEL_HORS_PERIMETRE = "Matériel introuvable dans le périmètre"


@contextmanager
def _materiel_retenu_v1(auth: ApiAuth, asset: Asset | None):
    """Le service relit le materiel en le verrouillant : supprime ou sorti du perimetre depuis _resolve_v1_asset, meme refus."""
    try:
        yield
    except tickets_svc.MaterielDisparu as exc:
        raise HTTPException(422, MATERIEL_HORS_PERIMETRE) from exc
    if asset is not None and not auth.scope.allows(asset.entite_id):
        raise HTTPException(422, MATERIEL_HORS_PERIMETRE)


def _resolve_v1_asset(session: Session, auth: ApiAuth, data: TicketPut) -> Asset | None:
    if data.asset_id_externe and data.asset_identifiant:
        raise HTTPException(422, "Indiquez un seul identifiant de matériel")
    if data.asset_id_externe:
        link = integration.get_link(session, auth.systeme, "asset", data.asset_id_externe.strip())
        asset = session.get(Asset, link.kikan_id) if link else None
        if not asset or not auth.scope.allows(asset.entite_id):
            raise HTTPException(422, MATERIEL_HORS_PERIMETRE)
        return asset
    if data.asset_identifiant:
        ident = data.asset_identifiant.strip().lower()
        asset = session.exec(
            auth.scope.where(select(Asset), Asset.entite_id).where(func.lower(Asset.identifiant_interne) == ident)
        ).first()
        if not asset:
            raise HTTPException(422, MATERIEL_HORS_PERIMETRE)
        return asset
    return None


def _entite_unique_du_jeton(session: Session, auth: ApiAuth) -> int | None:
    """Entite d'un ticket d'expediteur inconnu quand rien ne la designe : celle du jeton s'il n'en declare qu'une (aucun droit
    de plus, il pouvait la nommer par entite_code) ; sinon aucune, et la creation est refusee hors perimetre (404)."""
    declarees = session.exec(select(ApiTokenScope.entite_id).where(ApiTokenScope.token_id == auth.token.id)).all()
    return declarees[0] if len(declarees) == 1 else None


@router.get("/tickets/natures", response_model=list[NatureOut], summary="Natures de ticket actives",
            responses=_erreurs({403: DROIT_INSUFFISANT}), openapi_extra=_droit("tickets_lecture"))
def list_ticket_natures(auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
    auth.need("tickets_lecture")
    rows = session.exec(
        select(TicketNature).where(TicketNature.actif == True).order_by(TicketNature.ordre, TicketNature.id)  # noqa: E712
    ).all()
    return [
        {"code": n.code, "libelle": n.libelle, "signale_securite": n.signale_securite, "suivi_correctif": n.suivi_correctif}
        for n in rows
    ]


@router.get("/tickets", response_model=list[TicketOut], summary="Lister les tickets du perimetre (pagine, filtres)",
            responses=_erreurs({403: DROIT_INSUFFISANT, 503: LECTURE_503}), openapi_extra=_droit("tickets_lecture"))
def list_tickets(
    request: Request,
    statut: str | None = None,
    nature: str | None = None,
    criticite: str | None = None,
    type_ticket: Literal["demande", "correctif"] | None = None,
    modifie_depuis: datetime | None = None,
    limit: int = Query(100, ge=1, le=500),
    offset: DecalageHistorique = 0,
    auth: ApiAuth = Depends(api_auth),
    session: Session = Depends(get_session),
):
    auth.need("tickets_lecture")
    stmt = auth.scope.where(select(Ticket), Ticket.entite_id).where(Ticket.anonymise_le.is_(None))
    if statut:
        if statut not in tickets_svc.STATUTS:
            raise HTTPException(422, "Statut invalide")
        stmt = stmt.where(Ticket.statut == statut)
    if nature:
        stmt = stmt.where(Ticket.nature_code == nature.strip().lower())
    if criticite:
        if criticite not in tickets_svc.CRITICITES:
            raise HTTPException(422, "Criticité invalide")
        stmt = stmt.where(Ticket.criticite == criticite)
    if modifie_depuis is not None:
        stmt = stmt.where(Ticket.maj_le >= tickets_svc._to_utc_naive(modifie_depuis))
    if type_ticket is not None:
        stmt = stmt.where(tickets_svc.clause_ticket_correctif(type_ticket))
    rows = session.exec(stmt.order_by(Ticket.id).offset(offset).limit(limit)).all()
    ents = {e.id: e.code for e in session.exec(select(Entite)).all()}
    links = {
        l.kikan_id: l.externe_id
        for l in session.exec(
            select(ExternalLink).where(ExternalLink.systeme == auth.systeme, ExternalLink.objet == "ticket")
        ).all()
    }
    t_ids = [t.id for t in rows if t.id is not None]
    cors = {
        c.ticket_id: c
        for c in session.exec(
            select(TicketCorrectif).options(defer(TicketCorrectif.avis_copie)).where(TicketCorrectif.ticket_id.in_(t_ids))
        ).all()
    } if t_ids else {}
    reponse = [_ticket_v1_dict(t, ents=ents, id_externe=links.get(t.id), correctif=cors.get(t.id)) for t in rows]
    _tracer_salaries(auth, request, "api_tickets_lus", [t.user_id for t in rows], lignes=len(reponse),
                     filtre=any((statut, nature, criticite, modifie_depuis, type_ticket)))
    return reponse


@router.get("/tickets/compteurs", response_model=lectures.CompteursTicketsOut,
            summary="Compter les tickets du perimetre par etat",
            responses=_erreurs({403: DROIT_INSUFFISANT}), openapi_extra=_droit("compteurs_tickets_lecture"))
def compteurs_tickets_v1(auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
    auth.need("compteurs_tickets_lecture")
    return tickets_ui.compter_tickets(session, auth.scope)


@router.get("/tickets/{reference}", response_model=TicketDetailOut, summary="Lire un ticket et ses commentaires",
            responses=_erreurs({403: DROIT_INSUFFISANT, 404: INTROUVABLE, 503: LECTURE_503}), openapi_extra=_droit("tickets_lecture"))
def get_ticket_v1(request: Request, reference: str, auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
    auth.need("tickets_lecture")
    ticket = _ticket_by_ref(session, auth, reference)
    ents = {e.id: e.code for e in session.exec(select(Entite)).all()}
    link = integration.link_of(session, auth.systeme, "ticket", ticket.id)
    include_internal = auth.has("tickets_interne")
    c_stmt = select(TicketComment).where(TicketComment.ticket_id == ticket.id)
    if not include_internal:
        c_stmt = c_stmt.where(TicketComment.interne == False)  # noqa: E712
    comments = session.exec(c_stmt.order_by(TicketComment.cree_le, TicketComment.id)).all()
    cor = session.get(TicketCorrectif, ticket.id)
    reponse = _ticket_v1_dict(ticket, ents=ents, id_externe=link.externe_id if link else None, comments=comments, correctif=cor)
    _tracer_salaries(auth, request, "api_ticket_lu", [ticket.user_id], lignes=1, cible=ticket.id, objet="tickets")
    return reponse


def _reponse_parent_v1(parent: Ticket, ext_id: str, resultat: str, dry_run: bool, *, regroupe: bool = False) -> dict:
    return {"simulation": dry_run, "resultat": resultat, "id": None if dry_run else parent.id, "reference": parent.reference,
            "id_externe": ext_id, "canal": parent.canal, "demandeur_verifie": parent.demandeur_verifie,
            "regroupe": regroupe, "nb_mails": parent.nb_mails if regroupe else None}


def _mail_deja_regroupe_v1(session: Session, auth: ApiAuth, deja, ext_id: str, dry_run: bool) -> dict:
    """Rejeu d'un mail deja regroupe : rien n'est ecrit (ni compteur, ni note). Parent anonymise ou hors perimetre : 404."""
    parent = session.get(Ticket, deja.ticket_id)
    if not parent or parent.anonymise_le is not None or not auth.scope.allows(parent.entite_id):
        raise HTTPException(404, "Ticket introuvable")
    return _reponse_parent_v1(parent, ext_id, resultats.INCHANGE, dry_run)


def _regrouper_mail_v1(session: Session, auth: ApiAuth, data: TicketPut, user: User | None, asset: Asset | None, ext_id: str,
                       empreinte: str, dry_run: bool) -> dict | None:
    """Regroupe le mail dans le parent de sa campagne (aucun ticket cree) ; None si aucune campagne ouverte : l'appelant cree
    alors le ticket parent, sous le meme verrou (le verrou tient jusqu'au commit de l'appelant). Les controles de la creation
    (texte, materiel d'un autre salarie) valent aussi pour un mail regroupe : le resultat ne depend pas de l'etat de la campagne."""
    tickets_svc.nettoyer_texte(data.description, 5000, champ="description")
    tickets_svc.verifier_materiel_salarie(session, user.id if user else None, asset.id if asset else None,
                                          materiel_hors_affectation=data.materiel_hors_affectation)
    campagnes.verrouiller(session, empreinte)
    # Relecture sous verrou : un rejeu simultane du meme mail ne doit ni creer deux parents ni compter deux fois.
    deja = campagnes.mail_deja_regroupe(session, auth.systeme, ext_id)
    if deja is not None:
        return _mail_deja_regroupe_v1(session, auth, deja, ext_id, dry_run)
    lien = integration.get_link(session, auth.systeme, "ticket", ext_id)
    if lien is not None:
        parent = session.get(Ticket, lien.kikan_id)
        if not parent or parent.anonymise_le is not None or not auth.scope.allows(parent.entite_id):
            raise HTTPException(404, "Ticket introuvable")
        return _reponse_parent_v1(parent, ext_id, resultats.INCHANGE, dry_run)
    now = utcnow()
    parent = campagnes.trouver_parent(session, empreinte, now)
    if parent is None:
        return None
    try:
        with session.begin_nested():
            campagnes.regrouper(session, parent, systeme=auth.systeme, externe_id=ext_id, nature_code=data.nature_code,
                                criticite=data.criticite, suspicion=data.suspicion_securite, now=now)
    except IntegrityError:  # meme id_externe envoye en meme temps avec un autre objet : la cle unique le compte une seule fois
        deja = campagnes.mail_deja_regroupe(session, auth.systeme, ext_id)
        if deja is None:
            raise
        return _mail_deja_regroupe_v1(session, auth, deja, ext_id, dry_run)
    reponse = _reponse_parent_v1(parent, ext_id, resultats.MODIFIE, dry_run, regroupe=True)
    if dry_run:
        session.rollback()
        return reponse
    session.commit()
    audit(auth.actor, "ticket_regroupement", target=parent.reference, detail=f"canal={parent.canal} nb_mails={reponse['nb_mails']}")
    return reponse


@router.put("/tickets/{id_externe}", response_model=TicketEcritureOut,
            summary="Creer un ticket ou modifier sa nature, sa criticite ou son materiel (idempotent par id_externe)",
            description="Un ticket existant ferme, annule ou de securite (signale, incident) n'est pas modifie : "
                        "resultat inchange. Canal e-mail : creations plafonnees par heure et par expediteur (20 par defaut, "
                        "KIKAN_TICKETS_EMAIL_MAX_PAR_HEURE) et par source de jeton (60 par defaut, "
                        "KIKAN_TICKETS_PLAFOND_EMAIL_PAR_HEURE ; canal api : aucun plafond par defaut, "
                        "KIKAN_TICKETS_PLAFOND_API_PAR_HEURE) ; au-dela, 429 avec Retry-After (secondes), sans creation. "
                        "Canal e-mail, demandeur_email sans salarie correspondant : ticket sans demandeur (aucun compte ni accuse), "
                        "plafonne a part (KIKAN_TICKETS_PLAFOND_INCONNUS_PAR_HEURE, 20 par heure, toutes sources). "
                        "Un mail regroupe dans une campagne ouverte ne cree aucun ticket : il n'est pas compte. "
                        "suspicion_securite (canal e-mail, creation seulement) : le ticket compte dans « Securite a qualifier » "
                        "sans niveau de securite, ni alerte, ni masquage. "
                        "Modification d'un ticket existant : droit tickets_ecriture requis (tickets_creation seul suffit a la creation).",
            responses=_erreurs({403: DROIT_INSUFFISANT, 404: INTROUVABLE,
                                409: "Materiel affecte a un autre salarie : envoyer materiel_hors_affectation pour confirmer",
                                429: PLAFOND_CREATIONS_TICKETS}),
            openapi_extra=_droit("tickets_ecriture", "tickets_creation"))
def put_ticket_v1(
    id_externe: str,
    data: TicketPut,
    background: BackgroundTasks,
    dry_run: bool = False,
    auth: ApiAuth = Depends(api_auth),
    session: Session = Depends(get_session),
):
    auth.need_un("tickets_ecriture", "tickets_creation")
    ext_id = (id_externe or "").strip()
    if not ext_id or len(ext_id) > 100:
        raise HTTPException(422, "id_externe invalide (1 à 100 caractères)")

    deja = campagnes.mail_deja_regroupe(session, auth.systeme, ext_id)  # le rejeu d'un mail regroupe est inchange, quel que soit le canal
    if deja is not None:
        return _mail_deja_regroupe_v1(session, auth, deja, ext_id, dry_run)

    existing_link = integration.get_link(session, auth.systeme, "ticket", ext_id)
    if existing_link is not None:
        ticket = session.get(Ticket, existing_link.kikan_id)
        if not ticket or ticket.anonymise_le is not None or not auth.scope.allows(ticket.entite_id):
            raise HTTPException(404, "Ticket introuvable")
        # tickets_creation seul : cree, jamais ne modifie un ticket deja cree (meme id_externe rejoue avec d'autres
        # valeurs) ; refus par defaut avant toute lecture de l'etat du ticket, memes garanties que l'etat ferme ci-dessous.
        auth.need("tickets_ecriture")

        def inchange() -> dict:
            return {
                "simulation": dry_run, "resultat": resultats.INCHANGE, "id": None if dry_run else ticket.id,
                "reference": ticket.reference, "id_externe": ext_id,
                "canal": ticket.canal, "demandeur_verifie": ticket.demandeur_verifie,
            }

        if ticket.statut in tickets_svc.STATUTS_FINAUX or ticket.niveau_securite in ("signale", "incident"):
            return inchange()
        asset_upd = _resolve_v1_asset(session, auth, data)
        asset_fourni = bool(data.asset_id_externe or data.asset_identifiant)
        asset_changed = asset_fourni and ((asset_upd.id if asset_upd else None) != ticket.asset_id)
        crit_fournie = "criticite" in data.model_fields_set
        crit_changed = crit_fournie and (data.criticite != ticket.criticite)
        changed = (data.nature_code != ticket.nature_code) or crit_changed or asset_changed
        if not changed:
            return inchange()
        niveau_avant = ticket.niveau_securite
        suspicion_avant = ticket.suspicion_securite
        hors_aff_upd = False
        if asset_changed and asset_upd is not None and ticket.user_id is not None:
            from ..detentions import detenteur_actuel_actif
            det = detenteur_actuel_actif(session, asset_upd.id)
            hors_aff_upd = bool(det is not None and det != ticket.user_id and data.materiel_hors_affectation)
        audit_out: dict[str, str] = {}
        with session.begin_nested(), _materiel_retenu_v1(auth, asset_upd if asset_changed else None):
            # Materiel puis ticket (ordre des verrous) : clos ou signale pendant l'attente, plus rien ne se modifie.
            if asset_changed and asset_upd is not None:
                tickets_svc.retenir_materiel(session, asset_upd.id)
            statut, niveau, anonymise_le = session.exec(select(Ticket.statut, Ticket.niveau_securite, Ticket.anonymise_le)
                                                        .where(Ticket.id == ticket.id).with_for_update()).one()
            # Anonymise : laisse au service, qui repond 404 comme avant l'attente.
            if anonymise_le is None and (statut in tickets_svc.STATUTS_FINAUX or niveau in ("signale", "incident")):
                return inchange()
            tickets_svc.modifier_ticket(
                session, None, ticket.id,
                nature_code=data.nature_code,
                criticite=data.criticite if crit_changed else None,
                asset_id=asset_upd.id if asset_upd else None,
                asset_fourni=asset_changed,
                materiel_hors_affectation=data.materiel_hors_affectation,
                actor_name=auth.actor, commit=False,
                audit_out=audit_out,
            )
        if dry_run:
            session.rollback()
        else:
            if suspicion_avant != ticket.suspicion_securite:
                audit_en_file(
                    session, auth.actor, "ticket_suspicion_effacee", target=ticket.reference,
                    detail=tickets_svc.detail_suspicion_effacee(suspicion_avant, ticket.suspicion_securite),
                )
            session.commit()
            session.refresh(ticket)
            audit(auth.actor, "ticket_maj", target=ticket.reference, detail=f"id_externe={ext_id}")
            audit_imp = audit_out.get("ticket_correctif_importance")
            if audit_imp:
                audit(
                    auth.actor,
                    "ticket_correctif_importance",
                    target=ticket.reference,
                    detail=audit_imp,
                )
            if hors_aff_upd and ticket.asset_id is not None and ticket.user_id is not None:
                tickets_svc.auditer_materiel_hors_affectation(auth.actor, ticket.reference, ticket.asset_id, ticket.user_id)
            if niveau_avant == "aucun" and ticket.niveau_securite == "signale":
                dests = tickets_svc.destinataires_alerte_securite(session)
                if dests:
                    background.add_task(
                        tickets_svc.alerter_securite_en_fond,
                        ticket.id, ticket.reference, ticket.criticite, "Signalement sécurité (API)", dests,
                    )
        return {
            "simulation": dry_run, "resultat": resultats.MODIFIE, "id": None if dry_run else ticket.id,
            "reference": ticket.reference, "id_externe": ext_id,
            "canal": ticket.canal, "demandeur_verifie": ticket.demandeur_verifie,
        }

    user = _resolve_v1_demandeur(session, auth, data)
    asset = _resolve_v1_asset(session, auth, data)
    ent_override: int | None = None
    if data.entite_code:
        ent = session.exec(select(Entite).where(func.lower(Entite.code) == data.entite_code.strip().lower())).first()
        if not ent or not auth.scope.allows(ent.id):
            raise HTTPException(404, "Entité introuvable")
        ent_override = ent.id

    inconnu = expediteur_inconnu.normaliser_adresse(data.demandeur_email) if data.demandeur_email and user is None else None
    if inconnu and ent_override is None and asset is None and not auth.scope.globale:
        ent_override = _entite_unique_du_jeton(session, auth)

    effective_ent = (
        (user.entite_id if user and user.entite_id is not None else None)
        or (asset.entite_id if asset and asset.entite_id is not None else None)
        or ent_override
    )
    if not auth.scope.allows(effective_ent):
        raise HTTPException(404, "Entité hors périmètre du jeton")

    if data.canal == "email" and user is not None:
        anti_flood.verifier_plafond_tickets_email(session, user.id, auth.actor)
    identite = plafond_tickets.identite(auth)  # lue avant un rollback, qui expire le jeton de la session
    demandeur_verifie = data.canal == "api"
    try:
        empreinte = campagnes.empreinte_du_mail(
            session, canal=data.canal, signaler_securite=data.signaler_securite, nature_code=data.nature_code,
            criticite=data.criticite, titre=tickets_svc.nettoyer_texte(data.titre, 200, champ="titre"),
            adresse_demandeur=user.email if user else inconnu, entite_id=effective_ent, expediteur_inconnu=inconnu is not None)
        if empreinte is not None:
            regroupe = _regrouper_mail_v1(session, auth, data, user, asset, ext_id, empreinte, dry_run)
            if regroupe is not None:
                return regroupe  # un mail regroupe ne cree aucun ticket : il n'est ni compte ni refuse par le plafond
        hors_aff_crea = False
        if user is not None and asset is not None and data.materiel_hors_affectation:
            from ..detentions import detenteur_actuel_actif
            det = detenteur_actuel_actif(session, asset.id)
            hors_aff_crea = bool(det is not None and det != user.id)
        # Apres les controles de perimetre (un 404 ou un 422 reste un 404 ou un 422), apres le regroupement et avant toute ecriture.
        if inconnu:  # avant le plafond global, comme pour un salarie ; la place est rendue si la creation est refusee ensuite
            anti_flood.reserver_place_expediteur_inconnu(session, inconnu, auth.actor)
        plafond_tickets.controler(session, auth, data.canal, inconnu=user is None)
        with session.begin_nested():
            with _materiel_retenu_v1(auth, asset):
                ticket = tickets_svc.creer_ticket(
                    session, None,
                    nature_code=data.nature_code,
                    titre=data.titre,
                    description=data.description,
                    criticite=data.criticite,
                    user_id=user.id if user else None,
                    asset_id=asset.id if asset else None,
                    canal=data.canal,
                    demandeur_verifie=demandeur_verifie,
                    signaler_securite=data.signaler_securite,
                    materiel_hors_affectation=data.materiel_hors_affectation,
                    entite_id_override=ent_override,
                    empreinte_campagne=empreinte,
                    suspicion_securite=data.suspicion_securite,
                    actor_name=auth.actor,
                    commit=False,
                )
            if not auth.scope.allows(ticket.entite_id):  # salarie relu sous verrou : il a pu changer d'entite
                raise HTTPException(404, "Entité hors périmètre du jeton")
            session.add(ExternalLink(systeme=auth.systeme, objet="ticket", externe_id=ext_id, kikan_id=ticket.id))
            if inconnu:
                expediteur_inconnu.noter(session, ticket.id, inconnu)
            session.flush()
            # Relecture apres la numerotation (verrou du compteur annuel) : deux creations simultanees ne depassent pas le plafond.
            plafond_tickets.controler(session, auth, data.canal, inconnu=user is None, creation_en_cours=True)
    except plafond_tickets.PlafondCreationsAtteint as refus:
        session.rollback()   # libere les verrous (compteur de tickets, campagne) avant d'ecrire la trace d'audit
        plafond_tickets.tracer(identite, refus)
        raise
    if dry_run:
        session.rollback()
        return {
            "simulation": True, "resultat": resultats.CREE, "id": None, "reference": None,
            "id_externe": ext_id, "canal": data.canal, "demandeur_verifie": demandeur_verifie,
        }
    audit_en_file(
        session, auth.actor, "ticket_creation", target=ticket.reference,
        detail=tickets_svc.detail_creation(ticket.canal, ticket.nature_code, ticket.suspicion_securite, data.suspicion_securite),
    )
    session.commit()
    session.refresh(ticket)
    if hors_aff_crea and asset is not None and user is not None:
        tickets_svc.auditer_materiel_hors_affectation(auth.actor, ticket.reference, asset.id, user.id)
    if user and user.email:
        background.add_task(
            tickets_svc.envoyer_notification_ticket,
            ticket.id, ticket.reference, ticket.criticite, "Ticket créé", user.email,
            categorie=anti_flood.ACCUSE,
        )
    if ticket.niveau_securite == "signale":
        dests = tickets_svc.destinataires_alerte_securite(session)
        if dests:
            background.add_task(
                tickets_svc.alerter_securite_en_fond,
                ticket.id, ticket.reference, ticket.criticite, "Signalement sécurité (API)", dests,
            )
    return {
        "simulation": False, "resultat": resultats.CREE, "id": ticket.id, "reference": ticket.reference,
        "id_externe": ext_id, "canal": ticket.canal, "demandeur_verifie": ticket.demandeur_verifie,
    }


def _refuser_si_securite(ticket: Ticket) -> None:
    if ticket.niveau_securite in ("signale", "incident"):
        raise HTTPException(403, "Ticket sécurité réservé à l'interface informatique")


# --- Suivi d'un ticket par un assistant, sous carte de confirmation (#743) ---

COMMENTAIRE_ASSISTANT_PUBLIC = "Un assistant ne peut proposer qu'un commentaire public de l'informatique"
SUIVI_DRY_RUN = ("Jeton assistant : obligatoire (true), rien n'est écrit avant le clic de la personne. "
                 "Ignoré pour un jeton outil, qui écrit directement.")
SUIVI_REFUS = (TICKET_SECURITE + " ; jeton outil sans tickets_ecriture ; jeton assistant : sans tickets_suivi_ecriture, sans "
               "simulation, note interne ou commentaire au nom du demandeur")


class TicketSuiviSimuleOut(BaseModel):
    simulation: Literal[True]
    resultat: Literal["modifie"]
    reference: str
    confirmation: ConfirmationProposeeOut


# Code a part (202) : un second schema sous le 200/201 des jetons outil romprait le contrat /v1.
SUIVI_SIMULE = {202: {"model": TicketSuiviSimuleOut,
                      "description": "Jeton assistant : carte proposee, rien n'est ecrit avant le clic de la personne"}}


def _proposer_suivi(session: Session, auth: ApiAuth, genre: str, reference: str, saisie: dict, dry_run: bool) -> JSONResponse:
    """Simulation et carte : ni titre, ni salarie, ni texte ; seul le statut actuel est rendu (recapitulatif, 409 de transition),
    l'assistant n'ayant pas forcement le droit de lire le ticket."""
    auth.need("tickets_suivi_ecriture")
    _refuser_assistant_hors_simulation(auth, dry_run)
    ticket = _ticket_by_ref(session, auth, reference)
    _refuser_si_securite(ticket)
    reference = ticket.reference
    item = _normaliser_assistant(session, auth, genre, {**saisie, "reference": reference})
    scope_appareils = auth.scope if auth.has("correctifs_lecture") else None
    contenu, etat = _appliquer(session, lambda: tickets_suivi_api.simuler(session, genre, ticket.id, item, scope_appareils),
                               dry_run=True)
    audit(auth.actor, f"api_{genre}_simulation", target=reference, detail="simulation" + _pour(auth))
    confirmation = _proposer(session, auth, genre, contenu, resultats.MODIFIE, ticket.id, etat)
    reponse = TicketSuiviSimuleOut(simulation=True, resultat=resultats.MODIFIE, reference=reference,
                                   confirmation=confirmation)
    return JSONResponse(reponse.model_dump(mode="json"), status_code=202)


class TicketEditionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    nature_code: str | None = Field(default=None, min_length=1, max_length=40)
    criticite: str | None = Field(default=None, max_length=20)
    asset_id_externe: str | None = Field(default=None, max_length=100)
    asset_identifiant: str | None = Field(default=None, max_length=100)
    materiel_hors_affectation: bool = False


class TicketEditionOut(BaseModel):
    simulation: bool
    resultat: Literal["modifie", "inchange"]
    id: int | None
    reference: str
    confirmation: ConfirmationProposeeOut | None = None


def _resolve_edition_asset(session: Session, auth: ApiAuth, data: TicketEditionIn) -> Asset | None:
    if (data.asset_id_externe is not None and not data.asset_id_externe.strip()) or (
        data.asset_identifiant is not None and not data.asset_identifiant.strip()
    ):
        raise HTTPException(422, "Identifiant de matériel vide (utilisez null pour détacher)")
    if data.asset_id_externe and data.asset_identifiant:
        raise HTTPException(422, "Indiquez un seul identifiant de matériel")
    if data.asset_id_externe:
        link = integration.get_link(session, auth.systeme, "asset", data.asset_id_externe.strip())
        asset = session.get(Asset, link.kikan_id) if link else None
        if not asset or not auth.scope.allows(asset.entite_id):
            raise HTTPException(404, "Matériel introuvable")
        return asset
    if data.asset_identifiant:
        ident = data.asset_identifiant.strip().lower()
        asset = session.exec(
            auth.scope.where(select(Asset), Asset.entite_id).where(func.lower(Asset.identifiant_interne) == ident)
        ).first()
        if not asset:
            raise HTTPException(404, "Matériel introuvable")
        return asset
    return None


@router.patch("/tickets/{reference}", response_model=TicketEditionOut, response_model_exclude_unset=True,
              summary="Modifier la nature, la criticite ou le materiel d'un ticket par sa reference",
              description="Ticket clos, annule ou de securite (signale, incident) refuse (409 / 403). "
                          "Creation, titre et demandeur hors perimetre (422). "
                          "Jeton assistant seulement : droit dedie tickets_edition, ?dry_run=true obligatoire, puis confirmation dans Kikan ; jeton outil : 403.",
              responses=_erreurs({403: DROIT_INSUFFISANT + " ; jeton outil refuse (assistant avec tickets_edition seulement) ; ou ticket de securite", 404: INTROUVABLE,
                                  409: "Ticket ferme ou annule, ou materiel affecte a un autre salarie sans confirmation",
                                  422: "Champ inconnu, nature ou criticite invalide", 429: TROP_EN_ATTENTE}),
              openapi_extra=_droit("tickets_edition"))
def patch_ticket_v1(
    request: Request,
    reference: str,
    data: TicketEditionIn,
    background: BackgroundTasks,
    dry_run: bool = False,
    auth: ApiAuth = Depends(api_auth),
    session: Session = Depends(get_session),
):
    auth.need("tickets_edition")
    if not auth.assistant:
        raise HTTPException(403, "Édition d'un ticket réservée aux assistants sous confirmation")
    _refuser_assistant_hors_simulation(auth, dry_run)
    fournis = data.model_fields_set
    if not (fournis & {"nature_code", "criticite", "asset_identifiant", "asset_id_externe"}):
        raise HTTPException(422, "Indiquez au moins un champ a modifier (nature_code, criticite ou materiel)")
    if "nature_code" in fournis:
        if data.nature_code is None:
            raise HTTPException(422, "Nature de ticket inconnue ou inactive")
        nat = session.exec(select(TicketNature).where(TicketNature.code == data.nature_code)).first()
        if nat is not None and nat.signale_securite:
            raise HTTPException(403, "Nature sécurité réservée à l'interface informatique")
    if "criticite" in fournis and data.criticite is None:
        raise HTTPException(422, "Criticité invalide")

    ticket = _ticket_by_ref(session, auth, reference)
    _refuser_si_securite(ticket)
    if ticket.statut in tickets_svc.STATUTS_FINAUX:
        raise HTTPException(409, "Un ticket fermé ou annulé ne peut plus être modifié")

    asset_fourni = bool(fournis & {"asset_identifiant", "asset_id_externe"})
    asset_upd = _resolve_edition_asset(session, auth, data) if asset_fourni else None
    asset_changed = asset_fourni and ((asset_upd.id if asset_upd else None) != ticket.asset_id)
    nature_changed = "nature_code" in fournis and data.nature_code != ticket.nature_code
    crit_changed = "criticite" in fournis and data.criticite != ticket.criticite
    if not (nature_changed or crit_changed or asset_changed):
        return {"simulation": True, "resultat": resultats.INCHANGE, "id": None, "reference": ticket.reference}

    cor_avant = session.get(TicketCorrectif, ticket.id)
    etat = confirmations.etat_ticket_edition(ticket, cor_avant)
    suivi_avant = bool(cor_avant and cor_avant.actif)
    ech_avant = cor_avant.echeance_le.isoformat() if (suivi_avant and cor_avant.echeance_le) else None
    ancien_asset = session.get(Asset, ticket.asset_id) if asset_changed and ticket.asset_id is not None else None
    hors_aff_upd = False
    if asset_changed and asset_upd is not None and ticket.user_id is not None:
        from ..detentions import detenteur_actuel_actif
        det = detenteur_actuel_actif(session, asset_upd.id)
        hors_aff_upd = bool(det is not None and det != ticket.user_id and data.materiel_hors_affectation)
    contenu: dict = {"reference": ticket.reference}
    champs_modifies: list[str] = []
    if nature_changed:
        champs_modifies.append("nature_code")
        contenu["nature_precedente"] = ticket.nature_code
        contenu["nature_code"] = data.nature_code
    if crit_changed:
        champs_modifies.append("criticite")
        contenu["criticite_precedente"] = ticket.criticite
        contenu["criticite"] = data.criticite
    if asset_changed:
        champs_modifies.append("materiel")
        if ancien_asset is None:
            contenu["materiel_precedent"] = "aucun"
        elif not auth.scope.allows(ancien_asset.entite_id):
            contenu["materiel_precedent"] = "materiel hors perimetre"
        else:
            contenu["materiel_precedent"] = ancien_asset.identifiant_interne
        contenu["asset_id"] = asset_upd.id if asset_upd else None
        contenu["materiel"] = asset_upd.identifiant_interne if asset_upd else "aucun"
        if hors_aff_upd:
            contenu["materiel_hors_affectation"] = True
    contenu["champs_modifies"] = champs_modifies

    acteur, pour, ip = auth.actor, _pour(auth), client_ip(request)
    audit_out: dict[str, str] = {}
    effets_correctif: dict[str, str | bool | None] = {}

    def appliquer() -> Ticket:
        with _materiel_retenu_v1(auth, asset_upd if asset_changed else None):
            if asset_changed and asset_upd is not None:
                tickets_svc.retenir_materiel(session, asset_upd.id)
            res = tickets_svc.modifier_ticket(
                session, None, ticket.id,
                nature_code=data.nature_code if nature_changed else None,
                criticite=data.criticite if crit_changed else None,
                asset_id=asset_upd.id if asset_upd else None,
                asset_fourni=asset_changed,
                materiel_hors_affectation=data.materiel_hors_affectation,
                actor_name=acteur, commit=False, audit_out=audit_out,
            )
            cor_apres = session.get(TicketCorrectif, ticket.id)
            suivi_apres = bool(cor_apres and cor_apres.actif)
            effets_correctif["suivi_apres"] = suivi_apres
            effets_correctif["ech_apres"] = (
                cor_apres.echeance_le.isoformat() if (suivi_apres and cor_apres.echeance_le) else None
            )
            return res

    _appliquer(session, appliquer, True)
    if effets_correctif["suivi_apres"] != suivi_avant:
        contenu["suivi_correctif_precedent"] = "actif" if suivi_avant else "inactif"
        contenu["suivi_correctif"] = "actif" if effets_correctif["suivi_apres"] else "inactif"
    if effets_correctif["ech_apres"] != ech_avant:
        contenu["echeance_precedente"] = ech_avant or "aucune"
        contenu["echeance"] = effets_correctif["ech_apres"] or "aucune"
    contenu = _normaliser_assistant(session, auth, "ticket_edition", contenu)
    audit(acteur, "api_ticket_edition_simulation", target=ticket.reference, ip=ip,
          detail=f"champs={','.join(champs_modifies)}" + pour)
    return {
        "simulation": True, "resultat": resultats.MODIFIE, "id": None, "reference": ticket.reference,
        "confirmation": _proposer(session, auth, "ticket_edition", contenu, resultats.MODIFIE, ticket.id, etat),
    }


@router.post("/tickets/{reference}/statut", response_model=TicketOut,
             summary="Changer le statut d'un ticket (jeton assistant : sous confirmation, 202 TicketSuiviSimuleOut)",
             responses={**SUIVI_SIMULE, **_erreurs({403: SUIVI_REFUS, 404: INTROUVABLE,
                                                    409: "Transition de statut interdite", 429: TROP_EN_ATTENTE})},
             openapi_extra=_droit("tickets_ecriture", "tickets_suivi_ecriture"))
def change_ticket_statut_v1(
    reference: str,
    data: TicketStatutIn,
    background: BackgroundTasks,
    dry_run: bool = Query(False, description=SUIVI_DRY_RUN),
    auth: ApiAuth = Depends(api_auth),
    session: Session = Depends(get_session),
):
    auth.need_un("tickets_ecriture", "tickets_suivi_ecriture")
    if auth.assistant:
        return _proposer_suivi(session, auth, "ticket_statut", reference, {"statut": data.statut}, dry_run)
    auth.need("tickets_ecriture")
    ticket = _ticket_by_ref(session, auth, reference)
    _refuser_si_securite(ticket)
    updated = tickets_svc.changer_statut(session, None, ticket.id, data.statut, actor_name=auth.actor,
                                         scope_appareils=auth.scope if auth.has("correctifs_lecture") else None)
    if avis := tickets_svc.avis_resolution(session, updated):
        background.add_task(avis)
    ents = {e.id: e.code for e in session.exec(select(Entite)).all()}
    link = integration.link_of(session, auth.systeme, "ticket", updated.id)
    cor = session.get(TicketCorrectif, updated.id)
    return _ticket_v1_dict(updated, ents=ents, id_externe=link.externe_id if link else None, correctif=cor)


@router.post("/tickets/{reference}/commentaires", status_code=201, response_model=CommentaireCreeOut,
             summary=("Ajouter un commentaire (interne : droit tickets_interne en plus ; jeton assistant : public, sous confirmation, "
                      "202 TicketSuiviSimuleOut)"),
             description="Jeton outil : droit tickets_ecriture requis ; commentaire interne : droit tickets_interne en plus.",
             responses={**SUIVI_SIMULE, **_erreurs({403: SUIVI_REFUS, 404: INTROUVABLE, 409: "Ticket ferme ou annule",
                                                    429: TROP_EN_ATTENTE})},
             openapi_extra=_droit("tickets_ecriture", "tickets_suivi_ecriture"))
def add_ticket_comment_v1(
    reference: str,
    data: TicketCommentIn,
    background: BackgroundTasks,
    dry_run: bool = Query(False, description=SUIVI_DRY_RUN),
    auth: ApiAuth = Depends(api_auth),
    session: Session = Depends(get_session),
):
    auth.need_un("tickets_ecriture", "tickets_suivi_ecriture")
    if auth.assistant:
        if data.interne or ("auteur_type" in data.model_fields_set and data.auteur_type != "it"):
            raise HTTPException(403, COMMENTAIRE_ASSISTANT_PUBLIC)
        return _proposer_suivi(session, auth, "ticket_commentaire", reference, {"contenu": data.contenu}, dry_run)
    auth.need("tickets_ecriture")
    if data.interne:
        auth.need("tickets_interne")
    ticket = _ticket_by_ref(session, auth, reference)
    _refuser_si_securite(ticket)
    est_reponse_it = (not data.interne) and (data.auteur_type == "it")
    est_reponse_demandeur = (not data.interne) and (data.auteur_type == "demandeur")
    updated, comment = tickets_svc.ajouter_commentaire(
        session, None, ticket.id, contenu=data.contenu, interne=data.interne,
        actor_name=auth.actor, compter_premiere_reponse=est_reponse_it,
        reprendre_si_en_attente=est_reponse_demandeur,
    )
    if not comment.interne:
        if data.auteur_type == "it" and updated.user_id:
            user = session.get(User, updated.user_id)
            if user and user.email:
                background.add_task(
                    tickets_svc.envoyer_notification_ticket,
                    updated.id, updated.reference, updated.criticite, "Nouvelle réponse de l'informatique", user.email,
                )
        elif data.auteur_type == "demandeur":
            dests = tickets_svc.destinataires_reponse_salarie(session, updated)
            if dests:
                background.add_task(
                    tickets_svc.notifier_it_en_fond,
                    updated.id, updated.reference, updated.criticite, "Nouvelle réponse du salarié", dests,
                )
    return {"id": comment.id, "interne": comment.interne, "cree_le": comment.cree_le}


@router.get("/tickets/{reference}/pieces-jointes", response_model=list[PieceJointeOut],
            summary="Lister les pieces jointes d'un ticket (liste vide pour un ticket de securite)",
            responses=_erreurs({403: DROIT_INSUFFISANT, 404: INTROUVABLE, 503: LECTURE_503}), openapi_extra=_droit("tickets_lecture"))
def list_ticket_attachments_v1(request: Request, reference: str, auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
    auth.need("tickets_lecture")
    ticket = _ticket_by_ref(session, auth, reference)
    # Ticket de securite : aucune piece rendue, la lecture reste tracee.
    rows = [] if ticket.niveau_securite in ("signale", "incident") else att_svc.lister_pieces_jointes(session, "ticket", ticket.id)
    reponse = [
        {"id": a.id, "nom": a.display_name, "mime_type": a.mime_type, "taille": a.size_bytes, "cree_le": a.cree_le}
        for a in rows
    ]
    _tracer_salaries(auth, request, "api_ticket_pieces_lues", [ticket.user_id], lignes=len(reponse), cible=ticket.id,
                     objet="tickets")
    return reponse


@router.get("/tickets/{reference}/pieces-jointes/{pj_id}", response_class=Response,
            summary="Telecharger une piece jointe de ticket et tracer la lecture",
            description="Nom de fichier neutre. Les pieces jointes des tickets sensibles sont introuvables par cette route.",
            responses={200: {
                "description": "Piece jointe avec nom de fichier neutre",
                "content": {"application/octet-stream": {"schema": {"type": "string", "format": "binary"}}},
                "headers": {"Content-Disposition": {"schema": {"type": "string"}},
                            "X-Content-Type-Options": {"schema": {"type": "string", "const": "nosniff"}}},
            }, **_erreurs({403: DROIT_INSUFFISANT, 404: INTROUVABLE, 503: LECTURE_503})},
            openapi_extra=_droit("pieces_jointes_tickets_lecture"))
def lire_piece_jointe_v1(reference: str, pj_id: int = Path(ge=1, le=2_147_483_647),
                        auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
    auth.need("pieces_jointes_tickets_lecture")
    ticket = _ticket_by_ref(session, auth, reference)
    reponse = tickets_ui.lire_piece_jointe(ticket, pj_id, session, neutre=True)
    _auditer_lecture(auth, "api_piece_jointe_ticket_lue", f"tickets/{ticket.id}/pieces-jointes/{pj_id}")
    return reponse


@router.post("/tickets/{reference}/pieces-jointes", status_code=201, response_model=PieceJointeOut,
             summary="Joindre un fichier a un ticket",
             responses=_erreurs({403: TICKET_SECURITE, 404: INTROUVABLE,
                                 409: "Ticket ferme ou annule, ou nombre maximal de pieces jointes atteint",
                                 413: "Fichier trop volumineux"}),
             openapi_extra=_droit("tickets_ecriture"))
def upload_ticket_attachment_v1(
    reference: str,
    file: UploadFile = File(...),
    auth: ApiAuth = Depends(api_auth),
    session: Session = Depends(get_session),
):
    auth.need("tickets_ecriture")
    ticket = _ticket_by_ref(session, auth, reference)
    locked = session.exec(select(Ticket).where(Ticket.id == ticket.id).with_for_update()).first()
    if not locked or locked.anonymise_le is not None:
        raise HTTPException(404, "Ticket introuvable")
    _refuser_si_securite(locked)
    if locked.statut in tickets_svc.STATUTS_FINAUX:
        raise HTTPException(409, "Impossible d'ajouter une pièce jointe à un ticket fermé ou annulé")
    max_bytes = att_svc.taille_max_mio(session) * 1024 * 1024
    raw = file.file.read(max_bytes + 1)
    locked.maj_le = locked.maj_publique_le = utcnow()   # valide avec la piece : le ticket est encore tenu
    session.add(locked)
    att = att_svc.ajouter_piece_jointe(
        session, None, entity_type="ticket", entity_id=locked.id,
        filename=file.filename, data=raw, target_audit=locked.reference, actor_name=auth.actor,
    )
    return {"id": att.id, "nom": att.display_name, "mime_type": att.mime_type, "taille": att.size_bytes, "cree_le": att.cree_le}


# --- Parametrage et catalogues (lot 1a, partie 1) ---

ADMIN_PARAMETRAGE = ("Reserve a l'informatique (portee globale), avec un jeton assistant seulement "
                     "(?dry_run=true puis validation humaine) ; un jeton outil recoit 403.")
LECTURE_PARAMETRAGE = DROIT_INSUFFISANT + " ; ou jeton a portee limitee (portee globale requise)"
ECRITURE_PARAMETRAGE = (ECRITURE_REFUSEE + " ; ou jeton outil, role autre qu'informatique, ou portee limitee")


def _exiger_portee_globale(auth: ApiAuth) -> None:
    if not auth.scope.globale:
        raise HTTPException(403, parametrage_regles.PORTEE_GLOBALE_REQUISE)


class ApplicationIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    nom: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=2000)
    entite_code: str | None = Field(default=None, max_length=100)
    actif: bool = True


class ApplicationModificationIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    nom: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=2000)
    entite_code: str | None = Field(default=None, max_length=100)
    actif: bool | None = None


class ApplicationEcriteOut(BaseModel):
    simulation: bool
    resultat: str
    id: int | None = None
    nom: str
    description: str | None = None
    entite_code: str | None = None
    actif: bool
    confirmation: ConfirmationProposeeOut | None = None


class ApplicationSupprimeeOut(BaseModel):
    simulation: bool
    resultat: str
    id: int
    nom: str
    entite_code: str | None = None
    confirmation: ConfirmationProposeeOut | None = None


class NatureCreationIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    code: str = Field(min_length=2, max_length=50)
    libelle: str = Field(min_length=1, max_length=100)
    signale_securite: bool = False
    suivi_correctif: bool = False
    actif: bool = True
    ordre: int = Field(default=100, ge=0, le=9999)


class NatureModificationIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    libelle: str | None = Field(default=None, min_length=1, max_length=100)
    signale_securite: bool | None = None
    suivi_correctif: bool | None = None
    actif: bool | None = None
    ordre: int | None = Field(default=None, ge=0, le=9999)


class NatureEcriteOut(BaseModel):
    simulation: bool
    resultat: str
    id: int | None = None
    code: str
    libelle: str
    signale_securite: bool
    suivi_correctif: bool = False
    actif: bool
    ordre: int
    confirmation: ConfirmationProposeeOut | None = None


class ParametresTicketsIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    cloture_auto_jours: int | None = Field(default=None, ge=0, le=tickets_svc.CLOTURE_AUTO_MAX)
    delais_cibles_heures: dict[str, int] | None = None
    pj_taille_max_mio: int | None = Field(default=None, ge=att_svc.TAILLE_MAX_MIN_MIO, le=att_svc.TAILLE_MAX_MAX_MIO)
    pj_plafond_global_mio: int | None = Field(default=None, ge=att_svc.PLAFOND_GLOBAL_MIN_MIO,
                                              le=att_svc.PLAFOND_GLOBAL_MAX_MIO)
    pj_max_par_ticket: int | None = Field(default=None, ge=att_svc.MAX_FICHIERS_MIN, le=att_svc.MAX_FICHIERS_MAX,
                                          description="Nombre maximal de pieces jointes par ticket ; 5 par defaut")
    correctif_delai_court_jours: int | None = Field(
        default=None, ge=tickets_svc.CORRECTIF_DELAI_COURT_MIN, le=tickets_svc.CORRECTIF_DELAI_COURT_MAX,
    )
    correctif_delai_long_jours: int | None = Field(
        default=None, ge=tickets_svc.CORRECTIF_DELAI_COURT_MIN, le=tickets_svc.CORRECTIF_DELAI_LONG_MAX,
    )
    correctif_alerte_avant_jours: int | None = Field(
        default=None, ge=0, le=tickets_svc.CORRECTIF_DELAI_COURT_MAX - 1,
    )
    correctif_import_certfr: StrictBool | None = Field(default=None, description="Appel sortant vers le CERT-FR ; desactive par defaut")
    correctif_certfr_hote: str | None = Field(default=None, max_length=253,
                                              description="Nom d'hote public seul ; cert.cyber.gouv.fr par defaut")
    correctif_veille_certfr: StrictBool | None = Field(
        default=None, description="Lecture planifiee des flux CERT-FR ; 422 si l'import est desactive")
    correctif_veille_mots: list[str] | None = Field(
        default=None, description="Produits suivis par la veille : 0 a 50 mots de 2 a 60 caracteres, sans virgule ; "
                                  "liste vide = tous les avis")
    correctif_veille_intervalle_heures: int | None = Field(
        default=None, ge=tickets_svc.VEILLE_INTERVALLE_MIN, le=tickets_svc.VEILLE_INTERVALLE_MAX,
        description="Heures entre deux lectures des flux CERT-FR ; 6 par defaut")
    correctif_veille_alerte_heures: int | None = Field(
        default=None, ge=tickets_svc.VEILLE_ALERTE_MIN, le=tickets_svc.VEILLE_ALERTE_MAX,
        description="Heures sans lecture reussie avant le signalement sur l'accueil ; 48 par defaut, toujours superieur "
                    "a l'intervalle")
    correctif_veille_conservation_jours: int | None = Field(
        default=None, ge=tickets_svc.VEILLE_CONSERVATION_MIN, le=tickets_svc.VEILLE_CONSERVATION_MAX,
        description="Jours de conservation des avis traites ; 90 par defaut. Allonger seulement : une baisse efface des "
                    "avis et se fait a l'ecran (422)")

    @field_validator("pj_max_par_ticket", "correctif_delai_court_jours", "correctif_delai_long_jours", "correctif_alerte_avant_jours",
                     *tickets_svc.CLES_DUREES_VEILLE, mode="before")
    @classmethod
    def _refuser_booleen(cls, v):
        if isinstance(v, bool):
            raise ValueError("entier attendu, pas un booléen")
        return v


class ParametresTicketsOut(BaseModel):
    cloture_auto_jours: int
    delais_cibles_heures: dict[str, int]
    pj_taille_max_mio: int
    pj_plafond_global_mio: int
    pj_max_par_ticket: int
    correctif_delai_court_jours: int
    correctif_delai_long_jours: int
    correctif_alerte_avant_jours: int
    correctif_import_certfr: bool
    correctif_certfr_hote: str
    correctif_veille_certfr: bool
    correctif_veille_mots: list[str]
    correctif_veille_intervalle_heures: int
    correctif_veille_alerte_heures: int
    correctif_veille_conservation_jours: int


class ParametresTicketsLuOut(ParametresTicketsOut):
    correctif_veille_mots: list[str] | None = Field(description="null sans le droit parametrage_ecriture : les mots nomment "
                                                                "des produits du parc")
    campagne_fenetre_heures: int = Field(description="Fenetre de regroupement des mails d'une campagne : 48 par defaut, 0 = desactive, "
                                                     "sinon 24 a 72 heures depuis le premier mail ; reglage par l'ecran, sans ecriture par /v1")
    campagne_seuil: int = Field(description="Nombre de tickets d'une campagne (meme objet, meme domaine, meme entite, dans la fenetre) "
                                            "a partir duquel les mails suivants sont regroupes dans le premier ticket : 5 par defaut, 1 a 50")


class ParametresTicketsEcritsOut(ParametresTicketsOut):
    simulation: bool
    resultat: str
    confirmation: ConfirmationProposeeOut | None = None


class BornesDureeOut(BaseModel):
    min: int
    max: int
    defaut: int


class ParametresPrevisionsIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    previsions_max_mois: StrictInt = Field(ge=durees_reglages.PREVISIONS_MAX_MIN,
                                           le=durees_reglages.PREVISIONS_MAX_MAX,
                                           description="Periode maximale des previsions (12 a 120 mois)")
    fenetre_defaut_mois: StrictInt = Field(ge=durees_reglages.FENETRE_DEFAUT_MIN,
                                           le=durees_reglages.FENETRE_DEFAUT_MAX,
                                           description="Fenetre par defaut sans dates (1 a 60 mois)")


class ParametresPrevisionsOut(BaseModel):
    previsions_max_mois: int
    fenetre_defaut_mois: int


class ParametresPrevisionsLuOut(ParametresPrevisionsOut):
    bornes: dict[str, BornesDureeOut]


class ParametresPrevisionsEcritsOut(ParametresPrevisionsOut):
    simulation: bool
    resultat: str
    confirmation: ConfirmationProposeeOut | None = None


class ParametresRenouvellementsIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    echeance_max_mois: StrictInt = Field(ge=durees_reglages.ECHEANCE_MAX_MIN,
                                         le=durees_reglages.ECHEANCE_MAX_MAX,
                                         description="Echeance maximale de renouvellement (12 a 120 mois)")
    horizon_defaut_mois: StrictInt = Field(ge=durees_reglages.HORIZON_DEFAUT_MIN,
                                           le=durees_reglages.HORIZON_DEFAUT_MAX,
                                           description="Horizon par defaut de la liste (1 a 12 mois)")
    horizon_max_mois: StrictInt = Field(ge=durees_reglages.HORIZON_MAX_MIN,
                                        le=durees_reglages.HORIZON_MAX_MAX,
                                        description="Horizon maximal de la liste (12 a 60 mois)")


class ParametresRenouvellementsOut(BaseModel):
    echeance_max_mois: int
    horizon_defaut_mois: int
    horizon_max_mois: int


class ParametresRenouvellementsLuOut(ParametresRenouvellementsOut):
    bornes: dict[str, BornesDureeOut]


class ParametresRenouvellementsEcritsOut(ParametresRenouvellementsOut):
    simulation: bool
    resultat: str
    confirmation: ConfirmationProposeeOut | None = None


class ParametresAccueilIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    jours_sortis_recents: StrictInt = Field(
        ge=accueil_service.JOURS_SORTIS_RECENTS_MIN, le=accueil_service.JOURS_SORTIS_RECENTS_MAX,
        description="Duree des sortis recents de la page d'accueil, en jours (7 a 365, 90 par defaut)",
    )


class ParametresAccueilOut(BaseModel):
    jours_sortis_recents: int = Field(description="Duree des sortis recents de la page d'accueil, en jours")


class ParametresAccueilLuOut(ParametresAccueilOut):
    min: int = Field(description="Borne minimale : 7 jours")
    max: int = Field(description="Borne maximale : 365 jours")
    defaut: int = Field(description="Valeur par defaut : 90 jours")


class ParametresAccueilEcritsOut(ParametresAccueilOut):
    simulation: bool
    resultat: str
    confirmation: ConfirmationProposeeOut | None = None


class ListeElementIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    nom: str = Field(min_length=1, max_length=100)
    actif: bool = True


class ListeElementEcritOut(BaseModel):
    simulation: bool
    resultat: str
    id: int | None = None
    nom: str
    actif: bool
    utilise: int
    mis_a_jour: int = 0
    confirmation: ConfirmationProposeeOut | None = None


class ListeElementSupprimeOut(BaseModel):
    simulation: bool
    resultat: str
    id: int
    nom: str
    couts_supprimes: int = 0
    confirmation: ConfirmationProposeeOut | None = None


class GammesIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    gammes: list[str] = Field(default_factory=list, max_length=10)


class GammesEcritesOut(BaseModel):
    simulation: bool
    resultat: str
    id: int
    nom: str
    gammes: list[str]
    confirmation: ConfirmationProposeeOut | None = None


class CatalogueGroupeOut(BaseModel):
    nom: str
    count: int


SourceFusion = Annotated[str, StringConstraints(min_length=1, max_length=100)]


class FusionMarquesIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    sources: list[SourceFusion] = Field(min_length=1, max_length=200)
    cible: str = Field(min_length=1, max_length=100)


class FusionModelesIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    marque: str = Field(min_length=1, max_length=100)
    sources: list[SourceFusion] = Field(min_length=1, max_length=200)
    cible: str = Field(min_length=1, max_length=100)


class FusionOut(BaseModel):
    simulation: bool
    resultat: str
    catalogue: Literal["marques", "modeles"]
    marque: str | None = None
    sources: list[str]
    cible: str
    materiels: int
    confirmation: ConfirmationProposeeOut | None = None


class CoutRemplacementIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    type: str = Field(min_length=1, max_length=100)
    marque: str | None = Field(default=None, max_length=100)
    modele: str | None = Field(default=None, max_length=100)
    montant: Decimal = Field(ge=0, le=Decimal("1000000"), max_digits=9, decimal_places=2)


class CoutRemplacementOut(BaseModel):
    id: int
    type: str
    marque: str | None = None
    modele: str | None = None
    montant: float
    utilise: int


class CoutRemplacementEcritOut(BaseModel):
    simulation: bool
    resultat: str
    id: int | None = None
    type: str
    marque: str | None = None
    modele: str | None = None
    montant: float
    utilise: int
    confirmation: ConfirmationProposeeOut | None = None


class CoutRemplacementSupprimeOut(BaseModel):
    simulation: bool
    resultat: str
    id: int
    type: str
    marque: str | None = None
    modele: str | None = None
    montant: float
    confirmation: ConfirmationProposeeOut | None = None


@router.get("/materiel/catalogue/marques", response_model=list[str],
            summary="Marques distinctes du materiel visible dans le perimetre",
            responses=_erreurs({403: DROIT_INSUFFISANT}), openapi_extra=_droit("assets_lecture"))
def catalogue_marques_v1(q: str | None = Query(default=None, max_length=100),
                         limit: int = Query(default=20, ge=1, le=50),
                         auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
    auth.need("assets_lecture")
    return [i["nom"] for i in AssetCatalog(session, auth.scope).suggest_marques(q, limit)]


@router.get("/materiel/catalogue/modeles", response_model=list[str],
            summary="Modeles distincts du materiel visible dans le perimetre (filtre marque facultatif)",
            responses=_erreurs({403: DROIT_INSUFFISANT}), openapi_extra=_droit("assets_lecture"))
def catalogue_modeles_v1(marque: str | None = Query(default=None, max_length=100),
                         type: str | None = Query(default=None, max_length=100),
                         q: str | None = Query(default=None, max_length=100),
                         limit: int = Query(default=20, ge=1, le=50),
                         auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
    auth.need("assets_lecture")
    return [i["nom"] for i in AssetCatalog(session, auth.scope).suggest_modeles(marque, type, q, limit)]


@router.post("/applications", response_model=ApplicationEcriteOut, response_model_exclude_unset=True,
             summary="Creer une application au catalogue",
             description=ADMIN_PARAMETRAGE,
             responses=_erreurs({403: ECRITURE_PARAMETRAGE, 409: "Application deja presente dans cette portee",
                                 422: "Donnees invalides ou entite inconnue", 429: TROP_EN_ATTENTE}),
             openapi_extra=_droit("parametrage_ecriture"))
def creer_application_v1(request: Request, data: ApplicationIn, dry_run: bool = False,
                         auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
    auth.need("parametrage_ecriture")
    _refuser_assistant_hors_simulation(auth, dry_run)
    item = _normaliser_assistant(session, auth, "application_creation", data.model_dump())
    profil = _profil(auth, parametrage_regles.PROFIL_OUTIL)
    resultat = _appliquer(session, lambda: parametrage_api.creer_application(session, auth.scope, item, profil=profil), dry_run)
    audit(auth.actor, "api_application_creation_simulation" if dry_run else "api_application_creation",
          target=None if dry_run else f"applications/{resultat['id']}", ip=client_ip(request),
          detail=f"{resultat['nom']}" + _pour(auth))
    reponse = {"simulation": dry_run, "resultat": resultat["resultat"], "id": None if dry_run else resultat["id"],
               "nom": resultat["nom"], "description": resultat["description"], "entite_code": resultat["entite_code"],
               "actif": resultat["actif"]}
    if auth.assistant:
        contenu = {"nom": resultat["nom"], "description": resultat["description"], "entite_code": resultat["entite_code"],
                   "actif": resultat["actif"]}
        reponse["confirmation"] = _proposer(session, auth, "application_creation", contenu, resultats.CREE, None,
                                            resultat["etat"])
    return reponse


@router.put("/applications/{application_id}", response_model=ApplicationEcriteOut, response_model_exclude_unset=True,
            summary="Modifier une application du catalogue (les champs omis sont conserves)",
            description=ADMIN_PARAMETRAGE,
            responses=_erreurs({403: ECRITURE_PARAMETRAGE, 404: INTROUVABLE,
                                409: "Application deja presente dans cette portee",
                                422: "Donnees invalides ou entite inconnue", 429: TROP_EN_ATTENTE}),
            openapi_extra=_droit("parametrage_ecriture"))
def modifier_application_v1(request: Request, data: ApplicationModificationIn,
                            application_id: int = Path(ge=1, le=2_147_483_647), dry_run: bool = False,
                            auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
    auth.need("parametrage_ecriture")
    _refuser_assistant_hors_simulation(auth, dry_run)
    item = _normaliser_assistant(session, auth, "application_modification", data.model_dump(exclude_unset=True))
    profil = _profil(auth, parametrage_regles.PROFIL_OUTIL)
    resultat = _appliquer(session, lambda: parametrage_api.modifier_application(
        session, auth.scope, application_id, item, profil=profil), dry_run)
    audit(auth.actor, "api_application_modification_simulation" if dry_run else "api_application_modification",
          target=f"applications/{application_id}", ip=client_ip(request), detail=f"{resultat['nom']}" + _pour(auth))
    reponse = {"simulation": dry_run, "resultat": resultat["resultat"], "id": application_id,
               "nom": resultat["nom"], "description": resultat["description"], "entite_code": resultat["entite_code"],
               "actif": resultat["actif"]}
    if auth.assistant:
        contenu = {"application_id": application_id, "nom_precedent": resultat["nom_precedent"], "nom": resultat["nom"],
                   "description_precedente": resultat["description_precedente"], "description": resultat["description"],
                   "entite_code_precedent": resultat["entite_code_precedent"], "entite_code": resultat["entite_code"],
                   "actif_precedent": resultat["actif_precedent"], "actif": resultat["actif"]}
        reponse["confirmation"] = _proposer(session, auth, "application_modification", contenu, resultats.MODIFIE,
                                            application_id, resultat["etat"])
    return reponse


@router.delete("/applications/{application_id}", response_model=ApplicationSupprimeeOut, response_model_exclude_unset=True,
               summary="Supprimer une application du catalogue (seulement si aucun acces n'y est attribue)",
               description=ADMIN_PARAMETRAGE,
               responses=_erreurs({403: ECRITURE_PARAMETRAGE, 404: INTROUVABLE,
                                   409: "Des acces sont encore attribues a cette application", 429: TROP_EN_ATTENTE}),
               openapi_extra=_droit("parametrage_suppression"))
def supprimer_application_v1(request: Request, application_id: int = Path(ge=1, le=2_147_483_647), dry_run: bool = False,
                             auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
    auth.need("parametrage_suppression")
    _refuser_assistant_hors_simulation(auth, dry_run)
    profil = _profil(auth, parametrage_regles.PROFIL_OUTIL)
    resultat = _appliquer(session, lambda: parametrage_api.supprimer_application(
        session, auth.scope, application_id, profil=profil), dry_run)
    audit(auth.actor, "api_application_suppression_simulation" if dry_run else "api_application_suppression",
          target=f"applications/{application_id}", ip=client_ip(request), detail=f"{resultat['nom']}" + _pour(auth))
    reponse = {"simulation": dry_run, "resultat": resultat["resultat"], "id": application_id,
               "nom": resultat["nom"], "entite_code": resultat["entite_code"]}
    if auth.assistant:
        contenu = {"application_id": application_id, "nom": resultat["nom"], "entite_code": resultat["entite_code"]}
        reponse["confirmation"] = _proposer(session, auth, "application_suppression", contenu, resultats.SUPPRIME,
                                            application_id, resultat["etat"])
    return reponse


@router.post("/tickets/natures", response_model=NatureEcriteOut, response_model_exclude_unset=True,
             summary="Creer une nature de ticket",
             description=ADMIN_PARAMETRAGE,
             responses=_erreurs({403: ECRITURE_PARAMETRAGE, 409: "Code de nature deja present",
                                 422: "Donnees invalides", 429: TROP_EN_ATTENTE}),
             openapi_extra=_droit("parametrage_ecriture"))
def creer_nature_ticket_v1(request: Request, data: NatureCreationIn, dry_run: bool = False,
                           auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
    auth.need("parametrage_ecriture")
    _refuser_assistant_hors_simulation(auth, dry_run)
    item = _normaliser_assistant(session, auth, "nature_creation", data.model_dump())
    profil = _profil(auth, parametrage_regles.PROFIL_OUTIL)
    resultat = _appliquer(session, lambda: parametrage_api.creer_nature_ticket(session, auth.scope, item, profil=profil), dry_run)
    audit(auth.actor, "api_nature_ticket_creation_simulation" if dry_run else "api_nature_ticket_creation",
          target=None if dry_run else f"natures_ticket/{resultat['id']}", ip=client_ip(request),
          detail=f"{resultat['code']} suivi_correctif={resultat['suivi_correctif']}" + _pour(auth))
    reponse = {"simulation": dry_run, "resultat": resultat["resultat"], "id": None if dry_run else resultat["id"],
               "code": resultat["code"], "libelle": resultat["libelle"], "signale_securite": resultat["signale_securite"],
               "suivi_correctif": resultat["suivi_correctif"], "actif": resultat["actif"], "ordre": resultat["ordre"]}
    if auth.assistant:
        contenu = {"code": resultat["code"], "libelle": resultat["libelle"], "signale_securite": resultat["signale_securite"],
                   "suivi_correctif": resultat["suivi_correctif"], "actif": resultat["actif"], "ordre": resultat["ordre"]}
        reponse["confirmation"] = _proposer(session, auth, "nature_creation", contenu, resultats.CREE, None, resultat["etat"])
    return reponse


@router.put("/tickets/natures/{nature_id}", response_model=NatureEcriteOut, response_model_exclude_unset=True,
            summary="Modifier une nature de ticket",
            description=ADMIN_PARAMETRAGE,
            responses=_erreurs({403: ECRITURE_PARAMETRAGE, 404: INTROUVABLE, 422: "Donnees invalides",
                                429: TROP_EN_ATTENTE}),
            openapi_extra=_droit("parametrage_ecriture"))
def modifier_nature_ticket_v1(request: Request, data: NatureModificationIn,
                              nature_id: int = Path(ge=1, le=2_147_483_647), dry_run: bool = False,
                              auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
    auth.need("parametrage_ecriture")
    _refuser_assistant_hors_simulation(auth, dry_run)
    item = _normaliser_assistant(session, auth, "nature_modification", data.model_dump(exclude_unset=True))
    profil = _profil(auth, parametrage_regles.PROFIL_OUTIL)
    resultat = _appliquer(session, lambda: parametrage_api.modifier_nature_ticket(
        session, auth.scope, nature_id, item, profil=profil), dry_run)
    suivi_avant = resultat.get("suivi_correctif_precedent")
    suivi_apres = resultat["suivi_correctif"]
    detail_suivi = f" suivi_correctif={suivi_avant}->{suivi_apres}" if suivi_avant is not None and suivi_avant != suivi_apres else ""
    audit(auth.actor, "api_nature_ticket_modification_simulation" if dry_run else "api_nature_ticket_modification",
          target=f"natures_ticket/{nature_id}", ip=client_ip(request),
          detail=f"{resultat['code']}{detail_suivi}" + _pour(auth))
    reponse = {"simulation": dry_run, "resultat": resultat["resultat"], "id": nature_id, "code": resultat["code"],
               "libelle": resultat["libelle"], "signale_securite": resultat["signale_securite"],
               "suivi_correctif": resultat["suivi_correctif"], "actif": resultat["actif"], "ordre": resultat["ordre"]}
    if auth.assistant:
        contenu = {"nature_id": nature_id, "code": resultat["code"], "libelle_precedent": resultat["libelle_precedent"],
                   "libelle": resultat["libelle"], "signale_securite": resultat["signale_securite"],
                   "suivi_correctif_precedent": suivi_avant,
                   "suivi_correctif": resultat["suivi_correctif"], "actif": resultat["actif"], "ordre": resultat["ordre"]}
        reponse["confirmation"] = _proposer(session, auth, "nature_modification", contenu, resultats.MODIFIE, nature_id,
                                            resultat["etat"])
    return reponse


@router.get("/parametres/tickets", response_model=ParametresTicketsLuOut,
            summary="Lire les parametres globaux des tickets (cloture auto, delais cibles, quotas PJ, correctifs)",
            responses=_erreurs({403: LECTURE_PARAMETRAGE}), openapi_extra=_droit("parametrage_lecture"))
def lire_parametres_tickets_v1(auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
    auth.need("parametrage_lecture")
    _exiger_portee_globale(auth)
    parametres = tickets_svc.charger_parametres(session)
    if not auth.has("parametrage_ecriture"):
        parametres["correctif_veille_mots"] = None
    return parametres


@router.put("/parametres/tickets", response_model=ParametresTicketsEcritsOut, response_model_exclude_unset=True,
            summary="Modifier les parametres globaux des tickets",
            description=ADMIN_PARAMETRAGE,
            responses=_erreurs({403: ECRITURE_PARAMETRAGE, 422: "Parametre hors bornes", 429: TROP_EN_ATTENTE}),
            openapi_extra=_droit("parametrage_ecriture"))
def modifier_parametres_tickets_v1(request: Request, data: ParametresTicketsIn, dry_run: bool = False,
                                   auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
    auth.need("parametrage_ecriture")
    _refuser_assistant_hors_simulation(auth, dry_run)
    item = data.model_dump(exclude_unset=True)
    profil = _profil(auth, parametrage_regles.PROFIL_OUTIL)
    resultat = _appliquer(session, lambda: parametrage_api.modifier_parametres_tickets(
        session, auth.scope, item, profil=profil), dry_run)
    detail_audit = resultat.get("diffs") or f"cloture_auto={resultat['cloture_auto_jours']}j"
    audit(auth.actor, "api_parametres_tickets_simulation" if dry_run else "api_parametres_tickets",
          target="parametres/tickets", ip=client_ip(request),
          detail=detail_audit + _pour(auth))
    reponse = {"simulation": dry_run, "resultat": resultat["resultat"],
               "cloture_auto_jours": resultat["cloture_auto_jours"],
               "delais_cibles_heures": resultat["delais_cibles_heures"],
               "pj_taille_max_mio": resultat["pj_taille_max_mio"],
               "pj_plafond_global_mio": resultat["pj_plafond_global_mio"],
               "pj_max_par_ticket": resultat["pj_max_par_ticket"],
               "correctif_delai_court_jours": resultat["correctif_delai_court_jours"],
               "correctif_delai_long_jours": resultat["correctif_delai_long_jours"],
               "correctif_alerte_avant_jours": resultat["correctif_alerte_avant_jours"],
               "correctif_import_certfr": resultat["correctif_import_certfr"],
               "correctif_certfr_hote": resultat["correctif_certfr_hote"],
               "correctif_veille_certfr": resultat["correctif_veille_certfr"],
               "correctif_veille_mots": resultat["correctif_veille_mots"],
               **{cle: resultat[cle] for cle in tickets_svc.CLES_DUREES_VEILLE}}
    if auth.assistant:
        contenu = {"cloture_auto_jours": resultat["cloture_auto_jours"],
                   "delais_cibles_heures": resultat["delais_cibles_heures"],
                   "pj_taille_max_mio": resultat["pj_taille_max_mio"],
                   "pj_plafond_global_mio": resultat["pj_plafond_global_mio"],
                   "pj_max_par_ticket": resultat["pj_max_par_ticket"],
                   "correctif_delai_court_jours": resultat["correctif_delai_court_jours"],
                   "correctif_delai_long_jours": resultat["correctif_delai_long_jours"],
                   "correctif_alerte_avant_jours": resultat["correctif_alerte_avant_jours"],
                   "correctif_import_certfr": resultat["correctif_import_certfr"],
                   "correctif_certfr_hote": resultat["correctif_certfr_hote"],
                   "correctif_veille_certfr": resultat["correctif_veille_certfr"],
                   "correctif_veille_mots": resultat["correctif_veille_mots"],
                   **{cle: resultat[cle] for cle in tickets_svc.CLES_DUREES_VEILLE}}
        reponse["confirmation"] = _proposer(session, auth, "parametres_tickets", contenu, resultats.MODIFIE, 0,
                                            resultat["etat"])
    return reponse


@router.get("/parametres/previsions", response_model=ParametresPrevisionsLuOut,
            summary="Lire les durees de previsions et de statistiques",
            responses=_erreurs({403: LECTURE_PARAMETRAGE}), openapi_extra=_droit("parametrage_lecture"))
def lire_parametres_previsions_v1(auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
    auth.need("parametrage_lecture")
    _exiger_portee_globale(auth)
    return durees_reglages.reglages_previsions(session)


@router.put("/parametres/previsions", response_model=ParametresPrevisionsEcritsOut, response_model_exclude_unset=True,
            summary="Modifier les durees de previsions et de statistiques",
            description=ADMIN_PARAMETRAGE,
            responses=_erreurs({403: ECRITURE_PARAMETRAGE, 422: "Parametre hors bornes", 429: TROP_EN_ATTENTE}),
            openapi_extra=_droit("parametrage_ecriture"))
def modifier_parametres_previsions_v1(request: Request, data: ParametresPrevisionsIn, dry_run: bool = False,
                                      auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
    auth.need("parametrage_ecriture")
    _refuser_assistant_hors_simulation(auth, dry_run)
    item = data.model_dump(exclude_unset=True)
    profil = _profil(auth, parametrage_regles.PROFIL_OUTIL)

    def ecrire() -> dict:
        resultat = parametrage_api.modifier_parametres_previsions(session, auth.scope, item, profil=profil)
        if not dry_run:
            detail = resultat.get("diffs") or f"previsions_max_mois={resultat['previsions_max_mois']}"
            audit_scelle(session, auth.actor, "api_parametres_previsions", target="parametres/previsions",
                         ip=client_ip(request), detail=detail + _pour(auth))
        return resultat

    resultat = _appliquer(session, ecrire, dry_run)
    detail_audit = resultat.get("diffs") or f"previsions_max_mois={resultat['previsions_max_mois']}"
    if dry_run:
        audit(auth.actor, "api_parametres_previsions_simulation", target="parametres/previsions",
              ip=client_ip(request), detail=detail_audit + _pour(auth))
    reponse = {"simulation": dry_run, "resultat": resultat["resultat"],
               "previsions_max_mois": resultat["previsions_max_mois"],
               "fenetre_defaut_mois": resultat["fenetre_defaut_mois"]}
    if auth.assistant:
        contenu = {"previsions_max_mois": resultat["previsions_max_mois"],
                   "fenetre_defaut_mois": resultat["fenetre_defaut_mois"]}
        reponse["confirmation"] = _proposer(session, auth, "parametres_previsions", contenu,
                                            resultats.MODIFIE, 0, resultat["etat"])
    return reponse


@router.get("/parametres/renouvellements", response_model=ParametresRenouvellementsLuOut,
            summary="Lire les durees de renouvellement",
            responses=_erreurs({403: LECTURE_PARAMETRAGE}), openapi_extra=_droit("parametrage_lecture"))
def lire_parametres_renouvellements_v1(auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
    auth.need("parametrage_lecture")
    _exiger_portee_globale(auth)
    return durees_reglages.reglages_renouvellements(session)


@router.put("/parametres/renouvellements", response_model=ParametresRenouvellementsEcritsOut,
            response_model_exclude_unset=True,
            summary="Modifier les durees de renouvellement",
            description=ADMIN_PARAMETRAGE,
            responses=_erreurs({403: ECRITURE_PARAMETRAGE, 422: "Parametre hors bornes", 429: TROP_EN_ATTENTE}),
            openapi_extra=_droit("parametrage_ecriture"))
def modifier_parametres_renouvellements_v1(request: Request, data: ParametresRenouvellementsIn,
                                           dry_run: bool = False,
                                           auth: ApiAuth = Depends(api_auth),
                                           session: Session = Depends(get_session)):
    auth.need("parametrage_ecriture")
    _refuser_assistant_hors_simulation(auth, dry_run)
    item = data.model_dump(exclude_unset=True)
    profil = _profil(auth, parametrage_regles.PROFIL_OUTIL)

    def ecrire() -> dict:
        resultat = parametrage_api.modifier_parametres_renouvellements(session, auth.scope, item, profil=profil)
        if not dry_run:
            detail = resultat.get("diffs") or f"echeance_max_mois={resultat['echeance_max_mois']}"
            audit_scelle(session, auth.actor, "api_parametres_renouvellements",
                         target="parametres/renouvellements", ip=client_ip(request), detail=detail + _pour(auth))
        return resultat

    resultat = _appliquer(session, ecrire, dry_run)
    detail_audit = resultat.get("diffs") or f"echeance_max_mois={resultat['echeance_max_mois']}"
    if dry_run:
        audit(auth.actor, "api_parametres_renouvellements_simulation", target="parametres/renouvellements",
              ip=client_ip(request), detail=detail_audit + _pour(auth))
    reponse = {"simulation": dry_run, "resultat": resultat["resultat"],
               "echeance_max_mois": resultat["echeance_max_mois"],
               "horizon_defaut_mois": resultat["horizon_defaut_mois"],
               "horizon_max_mois": resultat["horizon_max_mois"]}
    if auth.assistant:
        contenu = {"echeance_max_mois": resultat["echeance_max_mois"],
                   "horizon_defaut_mois": resultat["horizon_defaut_mois"],
                   "horizon_max_mois": resultat["horizon_max_mois"]}
        reponse["confirmation"] = _proposer(session, auth, "parametres_renouvellements", contenu,
                                            resultats.MODIFIE, 0, resultat["etat"])
    return reponse


@router.get("/parametres/accueil", response_model=ParametresAccueilLuOut,
            summary="Lire la duree des sortis recents de la page d'accueil",
            responses=_erreurs({403: LECTURE_PARAMETRAGE}), openapi_extra=_droit("parametrage_lecture"))
def lire_parametres_accueil_v1(auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
    auth.need("parametrage_lecture")
    _exiger_portee_globale(auth)
    return parametrage_service.reglage_accueil(session)


@router.put("/parametres/accueil", response_model=ParametresAccueilEcritsOut, response_model_exclude_unset=True,
            summary="Modifier la duree des sortis recents de la page d'accueil",
            description=ADMIN_PARAMETRAGE,
            responses=_erreurs({403: ECRITURE_PARAMETRAGE, 422: "Parametre hors bornes", 429: TROP_EN_ATTENTE}),
            openapi_extra=_droit("parametrage_ecriture"))
def modifier_parametres_accueil_v1(request: Request, data: ParametresAccueilIn, dry_run: bool = False,
                                   auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
    auth.need("parametrage_ecriture")
    _refuser_assistant_hors_simulation(auth, dry_run)
    item = data.model_dump(exclude_unset=True)
    profil = _profil(auth, parametrage_regles.PROFIL_OUTIL)

    def ecrire() -> dict:
        resultat = parametrage_api.modifier_parametres_accueil(session, auth.scope, item, profil=profil)
        if not dry_run:
            detail = resultat.get("diffs") or f"jours_sortis_recents={resultat['jours_sortis_recents']}j"
            audit_scelle(session, auth.actor, "api_parametres_accueil", target="parametres/accueil",
                         ip=client_ip(request), detail=detail + _pour(auth))
        return resultat

    resultat = _appliquer(session, ecrire, dry_run)
    detail_audit = resultat.get("diffs") or f"jours_sortis_recents={resultat['jours_sortis_recents']}j"
    if dry_run:
        audit(auth.actor, "api_parametres_accueil_simulation", target="parametres/accueil",
              ip=client_ip(request), detail=detail_audit + _pour(auth))
    reponse = {"simulation": dry_run, "resultat": resultat["resultat"],
               "jours_sortis_recents": resultat["jours_sortis_recents"]}
    if auth.assistant:
        contenu = {"jours_sortis_recents": resultat["jours_sortis_recents"]}
        reponse["confirmation"] = _proposer(session, auth, "parametres_accueil", contenu, resultats.MODIFIE, 0,
                                            resultat["etat"])
    return reponse


def _enregistrer_liste_v1(kind: str, singulier: str, pluriel: str) -> None:
    slug = kind.replace("-", "_")

    @router.post(f"/parametres/{kind}", response_model=ListeElementEcritOut, response_model_exclude_unset=True,
                 summary=f"Ajouter un element au referentiel {pluriel}",
                 description=ADMIN_PARAMETRAGE,
                 responses=_erreurs({403: ECRITURE_PARAMETRAGE, 409: "Element deja present",
                                     422: "Nom invalide", 429: TROP_EN_ATTENTE}),
                 openapi_extra=_droit("parametrage_ecriture"), name=f"creer_{slug}_v1")
    def _creer(request: Request, data: ListeElementIn, dry_run: bool = False,
               auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
        auth.need("parametrage_ecriture")
        _refuser_assistant_hors_simulation(auth, dry_run)
        item = _normaliser_assistant(session, auth, "liste_creation", data.model_dump())
        profil = _profil(auth, parametrage_regles.PROFIL_OUTIL)
        resultat = _appliquer(session, lambda: parametrage_api.creer_liste(session, auth.scope, kind, item, profil=profil), dry_run)
        audit(auth.actor, f"api_parametrage_{slug}_creation_simulation" if dry_run else f"api_parametrage_{slug}_creation",
              target=None if dry_run else f"{kind}/{resultat['id']}", ip=client_ip(request),
              detail=f"{resultat['nom']}" + _pour(auth))
        reponse = {"simulation": dry_run, "resultat": resultat["resultat"], "id": None if dry_run else resultat["id"],
                   "nom": resultat["nom"], "actif": resultat["actif"], "utilise": resultat["utilise"], "mis_a_jour": 0}
        if auth.assistant:
            contenu = {"liste": kind, "nom": resultat["nom"], "actif": resultat["actif"]}
            reponse["confirmation"] = _proposer(session, auth, "liste_creation", contenu, resultats.CREE, None, resultat["etat"])
        return reponse

    @router.put(f"/parametres/{kind}/{{item_id}}", response_model=ListeElementEcritOut, response_model_exclude_unset=True,
                summary=f"Modifier ou renommer un {singulier} (renommage en cascade)",
                description=ADMIN_PARAMETRAGE,
                responses=_erreurs({403: ECRITURE_PARAMETRAGE, 404: INTROUVABLE, 409: "Nom deja present",
                                    422: "Nom invalide", 429: TROP_EN_ATTENTE}),
                openapi_extra=_droit("parametrage_ecriture"), name=f"modifier_{slug}_v1")
    def _modifier(request: Request, data: ListeElementIn, item_id: int = Path(ge=1, le=2_147_483_647), dry_run: bool = False,
                  auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
        auth.need("parametrage_ecriture")
        _refuser_assistant_hors_simulation(auth, dry_run)
        item = _normaliser_assistant(session, auth, "liste_modification", data.model_dump())
        profil = _profil(auth, parametrage_regles.PROFIL_OUTIL)
        resultat = _appliquer(session, lambda: parametrage_api.modifier_liste(
            session, auth.scope, kind, item_id, item, profil=profil), dry_run)
        audit(auth.actor, f"api_parametrage_{slug}_modification_simulation" if dry_run else f"api_parametrage_{slug}_modification",
              target=f"{kind}/{item_id}", ip=client_ip(request),
              detail=f"{resultat['nom_precedent']} -> {resultat['nom']}, maj={resultat['mis_a_jour']}" + _pour(auth))
        reponse = {"simulation": dry_run, "resultat": resultat["resultat"], "id": item_id, "nom": resultat["nom"],
                   "actif": resultat["actif"], "utilise": resultat["utilise"], "mis_a_jour": resultat["mis_a_jour"]}
        if auth.assistant:
            contenu = {"liste": kind, "item_id": item_id, "nom_precedent": resultat["nom_precedent"], "nom": resultat["nom"],
                       "actif_precedent": resultat["actif_precedent"], "actif": resultat["actif"],
                       "mis_a_jour": resultat["mis_a_jour"]}
            reponse["confirmation"] = _proposer(session, auth, "liste_modification", contenu, resultats.MODIFIE, item_id,
                                                resultat["etat"])
        return reponse

    @router.delete(f"/parametres/{kind}/{{item_id}}", response_model=ListeElementSupprimeOut, response_model_exclude_unset=True,
                   summary=f"Supprimer un {singulier} non utilise",
                   description=ADMIN_PARAMETRAGE,
                   responses=_erreurs({403: ECRITURE_PARAMETRAGE, 404: INTROUVABLE,
                                       409: "Element encore utilise : desactivez-le plutot", 429: TROP_EN_ATTENTE}),
                   openapi_extra=_droit("parametrage_suppression"), name=f"supprimer_{slug}_v1")
    def _supprimer(request: Request, item_id: int = Path(ge=1, le=2_147_483_647), dry_run: bool = False,
                   auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
        auth.need("parametrage_suppression")
        _refuser_assistant_hors_simulation(auth, dry_run)
        profil = _profil(auth, parametrage_regles.PROFIL_OUTIL)
        resultat = _appliquer(session, lambda: parametrage_api.supprimer_liste(
            session, auth.scope, kind, item_id, profil=profil), dry_run)
        audit(auth.actor, f"api_parametrage_{slug}_suppression_simulation" if dry_run else f"api_parametrage_{slug}_suppression",
              target=f"{kind}/{item_id}", ip=client_ip(request),
              detail=f"{resultat['nom']}" + (f", couts_supprimes={resultat['couts_supprimes']}" if kind == "types" else "")
              + _pour(auth))
        reponse = {"simulation": dry_run, "resultat": resultat["resultat"], "id": item_id, "nom": resultat["nom"],
                   "couts_supprimes": resultat["couts_supprimes"]}
        if auth.assistant:
            contenu = {"liste": kind, "item_id": item_id, "nom": resultat["nom"],
                       "couts_supprimes": resultat["couts_supprimes"] if kind == "types" else None}
            reponse["confirmation"] = _proposer(session, auth, "liste_suppression", contenu, resultats.SUPPRIME, item_id,
                                                resultat["etat"])
        return reponse


_enregistrer_liste_v1("types", "type de materiel", "types de materiel")
_enregistrer_liste_v1("services", "service", "services")
_enregistrer_liste_v1("categories-besoin", "categorie de besoin", "categories de besoin")


@router.put("/parametres/categories-besoin/{item_id}/gammes", response_model=GammesEcritesOut,
            response_model_exclude_unset=True,
            summary="Definir les gammes proposees pour une categorie de besoin",
            description=ADMIN_PARAMETRAGE,
            responses=_erreurs({403: ECRITURE_PARAMETRAGE, 404: INTROUVABLE, 422: "Gamme invalide",
                                429: TROP_EN_ATTENTE}),
            openapi_extra=_droit("parametrage_ecriture"))
def definir_gammes_v1(request: Request, data: GammesIn, item_id: int = Path(ge=1, le=2_147_483_647), dry_run: bool = False,
                      auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
    auth.need("parametrage_ecriture")
    _refuser_assistant_hors_simulation(auth, dry_run)
    item = _normaliser_assistant(session, auth, "categorie_gammes", data.model_dump())
    profil = _profil(auth, parametrage_regles.PROFIL_OUTIL)
    resultat = _appliquer(session, lambda: parametrage_api.definir_gammes(
        session, auth.scope, item_id, item["gammes"], profil=profil), dry_run)
    audit(auth.actor, "api_categorie_gammes_simulation" if dry_run else "api_categorie_gammes",
          target=f"categories-besoin/{item_id}", ip=client_ip(request),
          detail=f"{len(resultat['gammes'])} gamme(s)" + _pour(auth))
    reponse = {"simulation": dry_run, "resultat": resultat["resultat"], "id": item_id,
               "nom": resultat["nom"], "gammes": resultat["gammes"]}
    if auth.assistant:
        contenu = {"item_id": item_id, "nom": resultat["nom"], "gammes_precedentes": resultat["gammes_precedentes"],
                   "gammes": resultat["gammes"]}
        reponse["confirmation"] = _proposer(session, auth, "categorie_gammes", contenu, resultats.MODIFIE, item_id,
                                            resultat["etat"])
    return reponse


@router.get("/parametres/marques", response_model=list[CatalogueGroupeOut],
            summary="Lister les marques du parc et le nombre de materiels associes (portee globale)",
            responses=_erreurs({403: LECTURE_PARAMETRAGE}), openapi_extra=_droit("parametrage_lecture"))
def lister_marques_param_v1(auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
    auth.need("parametrage_lecture")
    _exiger_portee_globale(auth)
    return parametrage_service.groupes_catalogue(session, Asset.marque)


@router.post("/parametres/marques/fusion", response_model=FusionOut, response_model_exclude_unset=True,
             summary="Fusionner des marques du catalogue materiel vers une marque cible (irreversible)",
             description=ADMIN_PARAMETRAGE,
             responses=_erreurs({403: ECRITURE_PARAMETRAGE, 422: "Parametres de fusion invalides", 429: TROP_EN_ATTENTE}),
             openapi_extra=_droit("parametrage_fusion"))
def fusionner_marques_v1(request: Request, data: FusionMarquesIn, dry_run: bool = False,
                         auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
    auth.need("parametrage_fusion")
    _refuser_assistant_hors_simulation(auth, dry_run)
    item = _normaliser_assistant(session, auth, "fusion_catalogue", {**data.model_dump(), "catalogue": "marques", "marque": None})
    profil = _profil(auth, parametrage_regles.PROFIL_OUTIL)
    resultat = _appliquer(session, lambda: parametrage_api.fusionner_catalogue(
        session, auth.scope, "marques", item, profil=profil), dry_run)
    audit(auth.actor, "api_fusion_marques_simulation" if dry_run else "api_fusion_marques",
          target="catalogue/marques", ip=client_ip(request),
          detail=f"{len(resultat['sources'])} source(s) -> {resultat['cible']}, {resultat['materiels']} materiel(s)" + _pour(auth))
    reponse = {"simulation": dry_run, "resultat": resultat["resultat"], "catalogue": "marques", "marque": None,
               "sources": resultat["sources"], "cible": resultat["cible"], "materiels": resultat["materiels"]}
    if auth.assistant and resultat["resultat"] == resultats.MODIFIE:
        contenu = {"catalogue": "marques", "marque": None, "sources": resultat["sources"], "cible": resultat["cible"],
                   "materiels": resultat["materiels"]}
        reponse["confirmation"] = _proposer(session, auth, "fusion_catalogue", contenu, resultats.MODIFIE, 0, resultat["etat"])
    return reponse


@router.get("/parametres/modeles", response_model=list[CatalogueGroupeOut],
            summary="Lister les modeles d'une marque et le nombre de materiels associes (portee globale)",
            responses=_erreurs({403: LECTURE_PARAMETRAGE}), openapi_extra=_droit("parametrage_lecture"))
def lister_modeles_param_v1(marque: str = Query(..., min_length=1, max_length=100),
                            auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
    auth.need("parametrage_lecture")
    _exiger_portee_globale(auth)
    return parametrage_service.groupes_catalogue(session, Asset.modele, Asset.marque == marque)


@router.post("/parametres/modeles/fusion", response_model=FusionOut, response_model_exclude_unset=True,
             summary="Fusionner des modeles d'une marque vers un modele cible (irreversible)",
             description=ADMIN_PARAMETRAGE,
             responses=_erreurs({403: ECRITURE_PARAMETRAGE, 422: "Parametres de fusion invalides", 429: TROP_EN_ATTENTE}),
             openapi_extra=_droit("parametrage_fusion"))
def fusionner_modeles_v1(request: Request, data: FusionModelesIn, dry_run: bool = False,
                         auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
    auth.need("parametrage_fusion")
    _refuser_assistant_hors_simulation(auth, dry_run)
    item = _normaliser_assistant(session, auth, "fusion_catalogue", {**data.model_dump(), "catalogue": "modeles"})
    profil = _profil(auth, parametrage_regles.PROFIL_OUTIL)
    resultat = _appliquer(session, lambda: parametrage_api.fusionner_catalogue(
        session, auth.scope, "modeles", item, profil=profil), dry_run)
    audit(auth.actor, "api_fusion_modeles_simulation" if dry_run else "api_fusion_modeles",
          target="catalogue/modeles", ip=client_ip(request),
          detail=f"{resultat['marque']}: {len(resultat['sources'])} source(s) -> {resultat['cible']}, "
                 f"{resultat['materiels']} materiel(s)" + _pour(auth))
    reponse = {"simulation": dry_run, "resultat": resultat["resultat"], "catalogue": "modeles",
               "marque": resultat["marque"], "sources": resultat["sources"], "cible": resultat["cible"],
               "materiels": resultat["materiels"]}
    if auth.assistant and resultat["resultat"] == resultats.MODIFIE:
        contenu = {"catalogue": "modeles", "marque": resultat["marque"], "sources": resultat["sources"],
                   "cible": resultat["cible"], "materiels": resultat["materiels"]}
        reponse["confirmation"] = _proposer(session, auth, "fusion_catalogue", contenu, resultats.MODIFIE, 0, resultat["etat"])
    return reponse


@router.get("/parametres/couts", response_model=list[CoutRemplacementOut],
            summary="Lister les couts de remplacement estimes (portee globale)",
            responses=_erreurs({403: LECTURE_PARAMETRAGE}), openapi_extra=_droit("parametrage_lecture"))
def lister_couts_v1(auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
    auth.need("parametrage_lecture")
    _exiger_portee_globale(auth)
    rows = session.exec(select(CoutRemplacement)).all()
    rows.sort(key=lambda c: (c.type.lower(), (c.marque or "").lower(), (c.modele or "").lower()))
    return [parametrage_service.cout_sortie(session, c) for c in rows]


@router.put("/parametres/couts", response_model=CoutRemplacementEcritOut, response_model_exclude_unset=True,
            summary="Creer ou mettre a jour un cout de remplacement estime (par type, ou type + marque + modele)",
            description=ADMIN_PARAMETRAGE,
            responses=_erreurs({403: ECRITURE_PARAMETRAGE, 409: "Cout deja present (conflit concurrent)",
                                422: "Type inconnu, montant invalide ou couple marque/modele incomplet",
                                429: TROP_EN_ATTENTE}),
            openapi_extra=_droit("parametrage_ecriture"))
def enregistrer_cout_v1(request: Request, data: CoutRemplacementIn, dry_run: bool = False,
                        auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
    auth.need("parametrage_ecriture")
    _refuser_assistant_hors_simulation(auth, dry_run)
    item = _normaliser_assistant(session, auth, "cout_remplacement", data.model_dump())
    profil = _profil(auth, parametrage_regles.PROFIL_OUTIL)
    resultat = _appliquer(session, lambda: parametrage_api.enregistrer_cout(
        session, auth.scope, item, profil=profil, acteur=auth.actor), dry_run)
    cree = resultat["resultat"] == resultats.CREE
    audit(auth.actor, "api_cout_remplacement_simulation" if dry_run else "api_cout_remplacement",
          target=None if dry_run and cree else f"couts/{resultat['id']}", ip=client_ip(request),
          detail=f"{resultat['type']}, {resultat['montant']} EUR" + _pour(auth))
    reponse = {"simulation": dry_run, "resultat": resultat["resultat"], "id": None if dry_run and cree else resultat["id"],
               "type": resultat["type"], "marque": resultat["marque"], "modele": resultat["modele"],
               "montant": resultat["montant"], "utilise": resultat["utilise"]}
    if auth.assistant:
        contenu = {"type": resultat["type"], "marque": resultat["marque"], "modele": resultat["modele"],
                   "montant": f"{resultat['montant']:.2f}"}
        reponse["confirmation"] = _proposer(
            session, auth, "cout_remplacement", contenu,
            resultats.CREE if resultat["resultat"] == resultats.CREE else resultats.MODIFIE,
            None if cree else resultat["id"], resultat["etat"],
        )
    return reponse


@router.delete("/parametres/couts/{cout_id}", response_model=CoutRemplacementSupprimeOut, response_model_exclude_unset=True,
               summary="Supprimer un cout de remplacement estime",
               description=ADMIN_PARAMETRAGE,
               responses=_erreurs({403: ECRITURE_PARAMETRAGE, 404: INTROUVABLE, 429: TROP_EN_ATTENTE}),
               openapi_extra=_droit("parametrage_suppression"))
def supprimer_cout_v1(request: Request, cout_id: int = Path(ge=1, le=2_147_483_647), dry_run: bool = False,
                      auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
    auth.need("parametrage_suppression")
    _refuser_assistant_hors_simulation(auth, dry_run)
    profil = _profil(auth, parametrage_regles.PROFIL_OUTIL)
    resultat = _appliquer(session, lambda: parametrage_api.supprimer_cout(session, auth.scope, cout_id, profil=profil), dry_run)
    audit(auth.actor, "api_cout_remplacement_suppression_simulation" if dry_run else "api_cout_remplacement_suppression",
          target=f"couts/{cout_id}", ip=client_ip(request), detail=f"{resultat['type']}" + _pour(auth))
    reponse = {"simulation": dry_run, "resultat": resultat["resultat"], "id": cout_id, "type": resultat["type"],
               "marque": resultat["marque"], "modele": resultat["modele"], "montant": resultat["montant"]}
    if auth.assistant:
        contenu = {"cout_id": cout_id, "type": resultat["type"], "marque": resultat["marque"], "modele": resultat["modele"],
                   "montant": resultat["montant"]}
        reponse["confirmation"] = _proposer(session, auth, "cout_suppression", contenu, resultats.SUPPRIME, cout_id,
                                            resultat["etat"])
    return reponse


# --- Lot 1a (2/3) : postes et demandes de postes ---

_POSTE_TEXTE = 400


class PosteDemandeValidateurOut(BaseModel):
    id: int
    libelle_propose: str
    statut: str
    cree_le: HorodatageUTC | None = None
    traite_le: HorodatageUTC | None = None
    code_poste: str | None = None
    commentaire: str | None = None
    motif: str | None = None
    demande_par: str
    la_mienne: bool
    traite_par: str | None = None


class PostesDemandesListeOut(BaseModel):
    en_attente: list[PosteDemandeValidateurOut]
    traitees: list[PosteDemandeValidateurOut]


class PosteAcceptationIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    libelle: str = Field(min_length=1, max_length=_POSTE_TEXTE)
    code: str | None = Field(default=None, max_length=_POSTE_TEXTE)
    alias: list[str] = Field(default_factory=list, max_length=postes.MAX_NB_ALIAS)
    commentaire: str | None = Field(default=None, max_length=_POSTE_TEXTE)


class PosteRefusIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    commentaire: str | None = Field(default=None, max_length=_POSTE_TEXTE)


class PosteDemandeTraiteeOut(BaseModel):
    simulation: bool
    resultat: str
    demande_id: int
    code_poste: str | None = None
    demande: PosteDemandeValidateurOut
    confirmation: ConfirmationProposeeOut | None = None


class PosteCreationIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    libelle: str = Field(min_length=1, max_length=_POSTE_TEXTE)
    code: str | None = Field(default=None, max_length=_POSTE_TEXTE)
    alias: list[str] = Field(default_factory=list, max_length=postes.MAX_NB_ALIAS)


class PosteModificationIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    libelle: str = Field(min_length=1, max_length=_POSTE_TEXTE)
    alias: list[str] = Field(default_factory=list, max_length=postes.MAX_NB_ALIAS)
    actif: bool = True


class PosteVueOut(BaseModel):
    id: int
    code: str
    libelle: str
    alias: list[str]
    actif: bool
    salaries: int


class PosteEcritOut(BaseModel):
    simulation: bool
    resultat: str
    id: int | None = None
    code: str
    libelle: str
    alias: list[str]
    actif: bool
    salaries: int
    confirmation: ConfirmationProposeeOut | None = None


class PosteCodeIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    code: str = Field(min_length=1, max_length=_POSTE_TEXTE)
    salaries: int | None = Field(default=None, ge=0)


class PosteCodeOut(BaseModel):
    simulation: bool
    resultat: str
    id: int
    ancien: str
    nouveau: str
    salaries: int
    poste: PosteVueOut
    confirmation: ConfirmationProposeeOut | None = None


class PosteImportIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    fichier: str | None = Field(default=None, max_length=postes.IMPORT_MAX_BASE64)
    contenu: str | None = Field(default=None, max_length=postes.IMPORT_MAX_CARACTERES)


class PosteImportLigneOut(BaseModel):
    ligne: int
    code: str
    libelle: str
    resultat: str
    message: str | None = None


class PosteImportOut(BaseModel):
    simulation: bool
    resultat: str
    empreinte: str
    resume: dict[str, int]
    lignes: list[PosteImportLigneOut]
    encodage: str | None = None
    mention_encodage: str | None = None
    confirmation: ConfirmationProposeeOut | None = None


class PostesReglagesV1In(BaseModel):
    model_config = ConfigDict(extra="forbid")
    max_demandes_en_attente: int | None = Field(
        default=None,
        ge=postes_demandes.MAX_EN_ATTENTE_MIN,
        le=postes_demandes.MAX_EN_ATTENTE_MAX,
        description="Nombre maximal de demandes de poste en attente par demandeur ou jeton outil (1 a 50, defaut 10)",
    )

    @field_validator("max_demandes_en_attente", mode="before")
    @classmethod
    def _valider_entier_strict(cls, v):
        if v is None:
            return None
        if isinstance(v, bool) or not isinstance(v, int):
            raise ValueError("entier attendu")
        return v


class PostesReglagesLuOut(BaseModel):
    max_demandes_en_attente: int


class PostesReglagesEcritsOut(PostesReglagesLuOut):
    simulation: bool
    resultat: str
    confirmation: ConfirmationProposeeOut | None = None


@router.get("/parametres/postes/reglages", response_model=PostesReglagesLuOut,
            summary="Lire les reglages des demandes de poste (plafond en attente)",
            responses=_erreurs({403: LECTURE_PARAMETRAGE}), openapi_extra=_droit("parametrage_lecture"))
def lire_reglages_postes_v1(auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
    auth.need("parametrage_lecture")
    _exiger_portee_globale(auth)
    return {"max_demandes_en_attente": postes_demandes.max_en_attente(session)}


@router.put("/parametres/postes/reglages", response_model=PostesReglagesEcritsOut, response_model_exclude_unset=True,
            summary="Modifier le plafond de demandes de poste en attente",
            description=ADMIN_PARAMETRAGE,
            responses=_erreurs({403: ECRITURE_PARAMETRAGE, 422: "Parametre hors bornes", 429: TROP_EN_ATTENTE}),
            openapi_extra=_droit("parametrage_ecriture"))
def modifier_reglages_postes_v1(request: Request, data: PostesReglagesV1In, dry_run: bool = False,
                                auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
    auth.need("parametrage_ecriture")
    _refuser_assistant_hors_simulation(auth, dry_run)
    item = data.model_dump(exclude_unset=True)
    profil = _profil(auth, parametrage_regles.PROFIL_OUTIL)
    resultat = _appliquer(session, lambda: postes_api.modifier_reglages(
        session, auth.scope, item, profil=profil, acteur=auth.actor, ecrire_audit=not dry_run), dry_run)
    detail_audit = resultat.get("diffs") or f"max_demandes_en_attente={resultat['max_demandes_en_attente']}"
    audit(auth.actor, "api_postes_reglages_simulation" if dry_run else "api_postes_reglages",
          target="parametres/postes/reglages", ip=client_ip(request),
          detail=detail_audit + _pour(auth))
    reponse = {"simulation": dry_run, "resultat": resultat["resultat"],
               "max_demandes_en_attente": resultat["max_demandes_en_attente"]}
    if auth.assistant:
        contenu = {"max_demandes_en_attente": resultat["max_demandes_en_attente"]}
        reponse["confirmation"] = _proposer(session, auth, "postes_reglages", contenu, resultat["resultat"], 0,
                                            resultat["etat"])
    return reponse


@router.get("/parametres/postes/demandes", response_model=PostesDemandesListeOut,
            summary="Lister les demandes de creation de poste en attente et traitees (assistant informatique, portee globale)",
            description="Reserve a un jeton assistant delegue par un compte informatique en portee globale (jeton outil refuse 403).",
            responses=_erreurs({403: ECRITURE_PARAMETRAGE, 503: LECTURE_503}), openapi_extra=_droit("postes_validation"))
def lister_demandes_postes_v1(request: Request, auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
    auth.need("postes_validation")
    profil = _profil(auth, parametrage_regles.PROFIL_OUTIL)
    try:
        reponse = postes_api.lister_demandes(session, auth.scope, profil=profil, account=auth.account)
    except arrivees.RefusDeRole as exc:
        raise HTTPException(403, exc.message) from exc
    _tracer_salaries(auth, request, "api_demandes_postes_lues", [], lignes=sum(map(len, reponse.values())))
    return reponse


@router.post("/parametres/postes/demandes/{demande_id}/accepter", response_model=PosteDemandeTraiteeOut,
             response_model_exclude_unset=True,
             summary="Accepter une demande de poste et creer le poste associe (jamais sa propre demande)",
             description=ADMIN_PARAMETRAGE,
             responses=_erreurs({403: ECRITURE_PARAMETRAGE, 404: INTROUVABLE,
                                 409: "Demande deja traitee ou poste deja existant",
                                 422: "Donnees invalides", 429: TROP_EN_ATTENTE}),
             openapi_extra=_droit("postes_validation"))
def accepter_demande_poste_v1(request: Request, data: PosteAcceptationIn,
                              demande_id: int = Path(ge=1, le=2_147_483_647), dry_run: bool = False,
                              auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
    auth.need("postes_validation")
    _refuser_assistant_hors_simulation(auth, dry_run)
    if not auth.assistant:
        raise HTTPException(403, parametrage_regles.ECRITURE_HUMAINE)
    item = _normaliser_assistant(session, auth, "poste_demande_acceptation", data.model_dump())
    profil = _profil(auth, parametrage_regles.PROFIL_OUTIL)
    resultat = _appliquer(session, lambda: postes_api.accepter_demande(
        session, auth.scope, demande_id, item, profil=profil, account=auth.account, acteur=auth.actor), True)
    audit(auth.actor, "api_poste_demande_acceptee_simulation",
          target=f"poste_demandes/{demande_id}", ip=client_ip(request),
          detail=f"poste {resultat['code_poste']}" + _pour(auth))
    contenu = {"demande_id": demande_id, "code": resultat["code_poste"], "libelle": resultat["libelle"],
               "alias": resultat["alias"], "commentaire": resultat["commentaire"]}
    return {"simulation": True, "resultat": resultat["resultat"], "demande_id": demande_id,
            "code_poste": resultat["code_poste"], "demande": resultat["demande"],
            "confirmation": _proposer(session, auth, "poste_demande_acceptation", contenu, resultats.CREE, None,
                                      resultat["etat"])}


@router.post("/parametres/postes/demandes/{demande_id}/refuser", response_model=PosteDemandeTraiteeOut,
             response_model_exclude_unset=True,
             summary="Refuser une demande de poste (jamais sa propre demande)",
             description=ADMIN_PARAMETRAGE,
             responses=_erreurs({403: ECRITURE_PARAMETRAGE, 404: INTROUVABLE,
                                 409: "Demande deja traitee", 422: "Donnees invalides", 429: TROP_EN_ATTENTE}),
             openapi_extra=_droit("postes_validation"))
def refuser_demande_poste_v1(request: Request, data: PosteRefusIn,
                             demande_id: int = Path(ge=1, le=2_147_483_647), dry_run: bool = False,
                             auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
    auth.need("postes_validation")
    _refuser_assistant_hors_simulation(auth, dry_run)
    if not auth.assistant:
        raise HTTPException(403, parametrage_regles.ECRITURE_HUMAINE)
    item = _normaliser_assistant(session, auth, "poste_demande_refus", data.model_dump())
    profil = _profil(auth, parametrage_regles.PROFIL_OUTIL)
    resultat = _appliquer(session, lambda: postes_api.refuser_demande(
        session, auth.scope, demande_id, item, profil=profil, account=auth.account, acteur=auth.actor), True)
    audit(auth.actor, "api_poste_demande_refusee_simulation",
          target=f"poste_demandes/{demande_id}", ip=client_ip(request), detail="demande refusee" + _pour(auth))
    contenu = {"demande_id": demande_id, "libelle_propose": resultat["libelle_propose"],
               "commentaire": resultat["commentaire"]}
    return {"simulation": True, "resultat": resultat["resultat"], "demande_id": demande_id,
            "code_poste": None, "demande": resultat["demande"],
            "confirmation": _proposer(session, auth, "poste_demande_refus", contenu, resultats.MODIFIE, demande_id,
                                      resultat["etat"])}


@router.post("/parametres/postes", response_model=PosteEcritOut, response_model_exclude_unset=True,
             summary="Creer un poste directement au referentiel (liste fermee)",
             description=ADMIN_PARAMETRAGE,
             responses=_erreurs({403: ECRITURE_PARAMETRAGE, 409: "Code, libelle ou alias deja utilise",
                                 422: "Donnees invalides", 429: TROP_EN_ATTENTE}),
             openapi_extra=_droit("parametrage_ecriture"))
def creer_poste_v1(request: Request, data: PosteCreationIn, dry_run: bool = False,
                   auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
    auth.need("parametrage_ecriture")
    _refuser_assistant_hors_simulation(auth, dry_run)
    if not auth.assistant:
        raise HTTPException(403, parametrage_regles.ECRITURE_HUMAINE)
    item = _normaliser_assistant(session, auth, "poste_creation", data.model_dump())
    profil = _profil(auth, parametrage_regles.PROFIL_OUTIL)
    resultat = _appliquer(session, lambda: postes_api.creer_poste(
        session, auth.scope, item, profil=profil, acteur=auth.actor), True)
    audit(auth.actor, "api_poste_creation_simulation",
          target=None, ip=client_ip(request), detail=f"{resultat['code']}" + _pour(auth))
    contenu = {"code": resultat["code"], "libelle": resultat["libelle"], "alias": resultat["alias"]}
    return {"simulation": True, "resultat": resultat["resultat"], "id": None,
            "code": resultat["code"], "libelle": resultat["libelle"], "alias": resultat["alias"],
            "actif": resultat["actif"], "salaries": resultat["salaries"],
            "confirmation": _proposer(session, auth, "poste_creation", contenu, resultats.CREE, None,
                                      resultat["etat"])}


@router.put("/parametres/postes/{poste_id}", response_model=PosteEcritOut, response_model_exclude_unset=True,
            summary="Modifier le libelle, les alias ou l'activation d'un poste",
            description=ADMIN_PARAMETRAGE,
            responses=_erreurs({403: ECRITURE_PARAMETRAGE, 404: INTROUVABLE,
                                409: "Libelle ou alias deja utilise", 422: "Donnees invalides", 429: TROP_EN_ATTENTE}),
            openapi_extra=_droit("parametrage_ecriture"))
def modifier_poste_v1(request: Request, data: PosteModificationIn,
                      poste_id: int = Path(ge=1, le=2_147_483_647), dry_run: bool = False,
                      auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
    auth.need("parametrage_ecriture")
    _refuser_assistant_hors_simulation(auth, dry_run)
    if not auth.assistant:
        raise HTTPException(403, parametrage_regles.ECRITURE_HUMAINE)
    item = _normaliser_assistant(session, auth, "poste_modification", data.model_dump())
    profil = _profil(auth, parametrage_regles.PROFIL_OUTIL)
    resultat = _appliquer(session, lambda: postes_api.modifier_poste(
        session, auth.scope, poste_id, item, profil=profil, acteur=auth.actor), True)
    audit(auth.actor, "api_poste_modification_simulation",
          target=f"postes/{poste_id}", ip=client_ip(request), detail=f"{resultat['code']}" + _pour(auth))
    reponse = {"simulation": True, "resultat": resultat["resultat"], "id": poste_id,
               "code": resultat["code"], "libelle": resultat["libelle"], "alias": resultat["alias"],
               "actif": resultat["actif"], "salaries": resultat["salaries"]}
    if resultat["resultat"] == resultats.MODIFIE:
        contenu = {"poste_id": poste_id, "code": resultat["code"], "libelle_precedent": resultat["libelle_precedent"],
                   "libelle": resultat["libelle"], "alias": resultat["alias"],
                   "actif_precedent": resultat["actif_precedent"], "actif": resultat["actif"]}
        reponse["confirmation"] = _proposer(session, auth, "poste_modification", contenu, resultats.MODIFIE, poste_id,
                                            resultat["etat"])
    return reponse


@router.put("/parametres/postes/{poste_id}/code", response_model=PosteCodeOut, response_model_exclude_unset=True,
            summary="Changer le code d'un poste (risque eleve : cascade sur les salaries, ancien code garde en alias)",
            description=ADMIN_PARAMETRAGE,
            responses=_erreurs({403: ECRITURE_PARAMETRAGE, 404: INTROUVABLE,
                                409: "Nouveau code deja pris ou nombre de salaries modifie",
                                422: "Code invalide ou identique", 429: TROP_EN_ATTENTE}),
            openapi_extra=_droit("postes_code_ecriture"))
def changer_code_poste_v1(request: Request, data: PosteCodeIn,
                          poste_id: int = Path(ge=1, le=2_147_483_647), dry_run: bool = False,
                          auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
    auth.need("postes_code_ecriture")
    _refuser_assistant_hors_simulation(auth, dry_run)
    if not auth.assistant:
        raise HTTPException(403, parametrage_regles.ECRITURE_HUMAINE)
    item = _normaliser_assistant(session, auth, "poste_code", data.model_dump())
    profil = _profil(auth, parametrage_regles.PROFIL_OUTIL)
    resultat = _appliquer(session, lambda: postes_api.changer_code_poste(
        session, auth.scope, poste_id, item, profil=profil, acteur=auth.actor), True)
    audit(auth.actor, "api_poste_code_change_simulation",
          target=f"postes/{poste_id}", ip=client_ip(request),
          detail=f"{resultat['ancien']} -> {resultat['nouveau']} ({resultat['salaries']} salarie(s))" + _pour(auth))
    contenu = {"poste_id": poste_id, "ancien": resultat["ancien"], "nouveau": resultat["nouveau"],
               "salaries": resultat["salaries"]}
    return {"simulation": True, "resultat": resultat["resultat"], "id": poste_id,
            "ancien": resultat["ancien"], "nouveau": resultat["nouveau"],
            "salaries": resultat["salaries"], "poste": resultat["poste"],
            "confirmation": _proposer(session, auth, "poste_code", contenu, resultats.MODIFIE, poste_id,
                                      resultat["etat"])}


@router.post("/parametres/postes/import", response_model=PosteImportOut, response_model_exclude_unset=True,
             summary="Importer des postes depuis un CSV (creation seulement, simulation puis confirmation)",
             description=ADMIN_PARAMETRAGE,
             responses=_erreurs({403: ECRITURE_PARAMETRAGE, 409: "Fichier modifie depuis la simulation",
                                 422: "CSV invalide ou trop volumineux", 429: TROP_EN_ATTENTE}),
             openapi_extra=_droit("parametrage_ecriture"))
def importer_postes_v1(request: Request, data: PosteImportIn, dry_run: bool = False,
                       auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
    auth.need("parametrage_ecriture")
    _refuser_assistant_hors_simulation(auth, dry_run)
    if not auth.assistant:
        raise HTTPException(403, parametrage_regles.ECRITURE_HUMAINE)
    profil = _profil(auth, parametrage_regles.PROFIL_OUTIL)
    refus = parametrage_regles.refus_admin(profil, portee_globale=bool(auth.scope.globale))
    if refus:
        raise HTTPException(refus[0], refus[1])
    try:
        texte, meta = postes_api.preparer_csv_import(data.fichier, data.contenu)
    except arrivees.Refus as exc:
        raise HTTPException(exc.code, exc.message) from exc
    resultat = _appliquer(session, lambda: postes_api.importer_postes(
        session, auth.scope, texte, profil=profil, acteur=auth.actor, simulation=True), True)
    audit(auth.actor, "api_postes_import_simulation",
          target="postes", ip=client_ip(request),
          detail=f"a_creer={resultat['a_creer']} ignores={resultat['ignores']} refuses={resultat['refuses']}" + _pour(auth))
    reponse = {"simulation": True, "resultat": resultat["resultat"], "empreinte": resultat["empreinte"],
               "resume": resultat["resume"], "lignes": resultat["lignes"], **meta}
    if resultat["resultat"] == resultats.CREE:
        contenu = {"empreinte": resultat["empreinte"], "a_creer": resultat["a_creer"],
                   "ignores": resultat["ignores"], "refuses": resultat["refuses"],
                   "creations": resultat["creations"], "refus_details": resultat["refus_details"],
                   "texte": texte}
        reponse["confirmation"] = _proposer(session, auth, "postes_import", contenu, resultats.CREE, None,
                                            resultat["etat"])
    return reponse


# --- Identite visuelle, modele PDF et chartes informatiques (lot 1a, partie 3) ---

class BrandingOut(BaseModel):
    icone: str | None = Field(description="Empreinte courte SHA-256 de l'icone ou null si aucune icone definie")
    langue: Literal["fr", "en"] = Field(description="Langue de l'instance (interface et mails) : fr par defaut")


class ImageParametreIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    image: str = Field(min_length=1, max_length=pdf_template.MAX_B64_CHARS,
                       description="Image PNG ou JPEG en base64 ou data URL (300 Ko max, 1000x400 px max)")


class ImageParametreOut(BaseModel):
    simulation: bool
    resultat: str
    largeur: int
    hauteur: int
    octets: int
    sha256: str
    confirmation: ConfirmationProposeeOut | None = None


class LangueParametreIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    langue: Literal["fr", "en"] = Field(description="Langue de toute l'instance : fr (defaut) ou en (en-GB)")


class LangueParametreOut(BaseModel):
    simulation: bool
    resultat: str
    langue: Literal["fr", "en"]
    confirmation: ConfirmationProposeeOut | None = None


class SuppressionImageOut(BaseModel):
    simulation: bool
    resultat: str
    confirmation: ConfirmationProposeeOut | None = None


class ModelePdfOut(BaseModel):
    organisation: str
    mentions: str
    pied: str
    logo: bool
    sha256: str
    inclure_acces: bool


class ModelePdfIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    organisation: str = Field(default="", max_length=120)
    mentions: str = Field(default="", max_length=1500)
    pied: str = Field(default="", max_length=300)
    inclure_acces: bool | None = None


class ModelePdfEcritOut(ModelePdfOut):
    simulation: bool
    resultat: str
    confirmation: ConfirmationProposeeOut | None = None


class CharteOut(BaseModel):
    id: int | None
    titre: str
    version: str
    statut: Literal["active", "archivee"]
    entite_id: int | None
    entite_code: str | None
    portee: str
    format_source: str
    source_nom: str | None
    nb_pages: int
    sha256: str
    depose_le: HorodatageUTC | None
    date_version: date | None
    en_attente_depot: bool


class CharteDepotIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    titre: str = Field(default="Charte informatique", max_length=120)
    entite_code: str | None = Field(default=None, max_length=40)
    nom_fichier: str = Field(min_length=1, max_length=200)
    contenu_base64: str = Field(min_length=1, max_length=apparence_chartes_api.CHARTE_MAX_B64,
                                description="Fichier PDF, DOCX ou Markdown encode en base64")


class CharteEcriteOut(CharteOut):
    simulation: bool
    resultat: str
    confirmation: ConfirmationProposeeOut | None = None


@router.get("/branding", response_model=BrandingOut,
            summary="Empreinte courte de l'icone de l'application (tout jeton authentifie)",
            responses=_erreurs())
def branding_v1(auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
    return apparence_chartes_api.lire_branding(session)


@router.get("/branding/icone", response_class=Response,
            summary="Image PNG de l'icone de l'application (tout jeton authentifie)",
            responses={200: {"content": {"image/png": {"schema": {"type": "string", "format": "binary"}}},
                             "description": "Image PNG de l'icone"},
                       **_erreurs({404: "Aucune icone definie"})})
def branding_icone_v1(auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
    try:
        png = apparence_chartes_api.lire_icone(session)
    except arrivees.Refus as exc:
        raise HTTPException(exc.code, exc.message) from exc
    return Response(content=png, media_type="image/png")


@router.put("/parametres/icone", response_model=ImageParametreOut, response_model_exclude_unset=True,
            summary="Definir ou remplacer l'icone de l'application (PNG ou JPEG nettoye en PNG)",
            description=ADMIN_PARAMETRAGE,
            responses=_erreurs({403: ECRITURE_PARAMETRAGE, 422: "Image invalide ou trop volumineuse",
                                429: TROP_EN_ATTENTE}),
            openapi_extra=_droit("parametrage_ecriture"))
def definir_icone_v1(request: Request, data: ImageParametreIn, dry_run: bool = False,
                     auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
    auth.need("parametrage_ecriture")
    _refuser_assistant_hors_simulation(auth, dry_run)
    profil = _profil(auth, parametrage_regles.PROFIL_OUTIL)
    resultat = _appliquer(session, lambda: apparence_chartes_api.definir_icone(
        session, auth.scope, data.image, profil=profil, acteur=auth.actor), dry_run)
    audit(auth.actor, "api_icone_modification_simulation" if dry_run else "api_icone_modification",
          target="parametres/icone", ip=client_ip(request),
          detail=f"{resultat['largeur']}x{resultat['hauteur']} sha256={resultat['sha256'][:12]}" + _pour(auth))
    reponse = {"simulation": dry_run, "resultat": resultat["resultat"], "largeur": resultat["largeur"],
               "hauteur": resultat["hauteur"], "octets": resultat["octets"], "sha256": resultat["sha256"]}
    if auth.assistant and resultat["resultat"] == resultats.MODIFIE:
        contenu = {"largeur": resultat["largeur"], "hauteur": resultat["hauteur"], "octets": resultat["octets"],
                   "sha256": resultat["sha256"], "image": data.image}
        reponse["confirmation"] = _proposer(session, auth, "icone_modification", contenu, resultats.MODIFIE, None,
                                            resultat["etat"])
    return reponse


@router.put("/parametres/langue", response_model=LangueParametreOut, response_model_exclude_unset=True,
            summary="Definir la langue de l'instance (fr ou en : interface et mails ; PDF et chartes restent en francais)",
            description=ADMIN_PARAMETRAGE,
            responses=_erreurs({403: ECRITURE_PARAMETRAGE, 422: "Langue hors liste (fr, en)", 429: TROP_EN_ATTENTE}),
            openapi_extra=_droit("parametrage_ecriture"))
def definir_langue_v1(request: Request, data: LangueParametreIn, dry_run: bool = False,
                      auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
    auth.need("parametrage_ecriture")
    _refuser_assistant_hors_simulation(auth, dry_run)
    profil = _profil(auth, parametrage_regles.PROFIL_OUTIL)
    resultat = _appliquer(session, lambda: apparence_chartes_api.definir_langue(
        session, auth.scope, data.langue, profil=profil, acteur=auth.actor), dry_run)
    audit(auth.actor, "api_langue_modification_simulation" if dry_run else "api_langue_modification",
          target="parametres/langue", ip=client_ip(request), detail=resultat["resultat"] + _pour(auth))
    reponse = {"simulation": dry_run, "resultat": resultat["resultat"], "langue": resultat["langue"]}
    if auth.assistant and resultat["resultat"] == resultats.MODIFIE:
        reponse["confirmation"] = _proposer(session, auth, "langue_modification", {"langue": resultat["langue"]},
                                            resultats.MODIFIE, None, resultat["etat"])
    return reponse


@router.delete("/parametres/icone", response_model=SuppressionImageOut, response_model_exclude_unset=True,
               summary="Supprimer l'icone de l'application",
               description=ADMIN_PARAMETRAGE,
               responses=_erreurs({403: ECRITURE_PARAMETRAGE, 429: TROP_EN_ATTENTE}),
               openapi_extra=_droit("parametrage_suppression"))
def supprimer_icone_v1(request: Request, dry_run: bool = False,
                       auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
    auth.need("parametrage_suppression")
    _refuser_assistant_hors_simulation(auth, dry_run)
    profil = _profil(auth, parametrage_regles.PROFIL_OUTIL)
    resultat = _appliquer(session, lambda: apparence_chartes_api.supprimer_icone(
        session, auth.scope, profil=profil, acteur=auth.actor), dry_run)
    audit(auth.actor, "api_icone_suppression_simulation" if dry_run else "api_icone_suppression",
          target="parametres/icone", ip=client_ip(request), detail=resultat["resultat"] + _pour(auth))
    reponse = {"simulation": dry_run, "resultat": resultat["resultat"]}
    if auth.assistant and resultat["resultat"] == resultats.SUPPRIME:
        contenu = {"sha256_precedent": resultat["sha256_precedent"]}
        reponse["confirmation"] = _proposer(session, auth, "icone_suppression", contenu, resultats.SUPPRIME, None,
                                            resultat["etat"])
    return reponse


@router.get("/parametres/pdf", response_model=ModelePdfOut,
            summary="Lire le modele PDF courant des accuses de remise (portee globale)",
            responses=_erreurs({403: DROIT_INSUFFISANT}), openapi_extra=_droit("parametrage_lecture"))
def lire_modele_pdf_v1(auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
    auth.need("parametrage_lecture")
    profil = _profil(auth, parametrage_regles.PROFIL_OUTIL)
    try:
        return apparence_chartes_api.lire_modele_pdf(session, auth.scope, profil=profil)
    except arrivees.RefusDeRole as exc:
        raise HTTPException(403, exc.message) from exc


@router.put("/parametres/pdf", response_model=ModelePdfEcritOut, response_model_exclude_unset=True,
            summary="Modifier les textes du modele PDF et l'inclusion des acces applicatifs",
            description=ADMIN_PARAMETRAGE,
            responses=_erreurs({403: ECRITURE_PARAMETRAGE, 422: "Textes invalides", 429: TROP_EN_ATTENTE}),
            openapi_extra=_droit("parametrage_ecriture"))
def modifier_modele_pdf_v1(request: Request, data: ModelePdfIn, dry_run: bool = False,
                           auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
    auth.need("parametrage_ecriture")
    _refuser_assistant_hors_simulation(auth, dry_run)
    item = _normaliser_assistant(session, auth, "pdf_modele", data.model_dump())
    profil = _profil(auth, parametrage_regles.PROFIL_OUTIL)
    resultat = _appliquer(session, lambda: apparence_chartes_api.modifier_modele_pdf(
        session, auth.scope, item, profil=profil, acteur=auth.actor), dry_run)
    audit(auth.actor, "api_pdf_modele_simulation" if dry_run else "api_pdf_modele",
          target="parametres/pdf", ip=client_ip(request), detail=resultat["resultat"] + _pour(auth))
    reponse = {"simulation": dry_run, "resultat": resultat["resultat"], "organisation": resultat["organisation"],
               "mentions": resultat["mentions"], "pied": resultat["pied"], "logo": resultat["logo"],
               "sha256": resultat["sha256"], "inclure_acces": resultat["inclure_acces"]}
    if auth.assistant and resultat["resultat"] == resultats.MODIFIE:
        contenu = {"organisation": resultat["organisation"], "mentions": resultat["mentions"],
                   "pied": resultat["pied"], "inclure_acces": resultat["inclure_acces"]}
        reponse["confirmation"] = _proposer(session, auth, "pdf_modele", contenu, resultats.MODIFIE, None,
                                            resultat["etat"])
    return reponse


@router.get("/parametres/pdf/apercu", response_class=Response,
            summary="Apercu factice (PNG ou PDF, non signe) du modele PDF courant",
            responses={200: {"content": {"image/png": {"schema": {"type": "string", "format": "binary"}},
                                         "application/pdf": {"schema": {"type": "string", "format": "binary"}}},
                             "description": "Image PNG (premiere page) ou document PDF factice"},
                       **_erreurs({403: DROIT_INSUFFISANT})},
            openapi_extra=_droit("parametrage_lecture"))
def apercu_modele_pdf_v1(format: Literal["png", "pdf"] = "png",
                         auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
    auth.need("parametrage_lecture")
    profil = _profil(auth, parametrage_regles.PROFIL_OUTIL)
    try:
        contenu, media = apparence_chartes_api.apercu_modele_pdf(session, auth.scope, format, profil=profil)
    except arrivees.RefusDeRole as exc:
        raise HTTPException(403, exc.message) from exc
    headers = {"Content-Disposition": 'inline; filename="apercu.pdf"'} if format == "pdf" else {}
    return Response(content=contenu, media_type=media, headers=headers)


@router.get("/parametres/pdf/logo", response_class=Response,
            summary="Image PNG du logo du modele PDF (portee globale)",
            responses={200: {"content": {"image/png": {"schema": {"type": "string", "format": "binary"}}},
                             "description": "Image PNG du logo PDF"},
                       **_erreurs({403: DROIT_INSUFFISANT, 404: "Aucun logo defini"})},
            openapi_extra=_droit("parametrage_lecture"))
def lire_logo_pdf_v1(auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
    auth.need("parametrage_lecture")
    profil = _profil(auth, parametrage_regles.PROFIL_OUTIL)
    try:
        logo = apparence_chartes_api.lire_logo_pdf(session, auth.scope, profil=profil)
    except arrivees.Refus as exc:
        raise HTTPException(exc.code, exc.message) from exc
    return Response(content=logo, media_type="image/png")


@router.post("/parametres/pdf/logo", response_model=ImageParametreOut, response_model_exclude_unset=True,
             summary="Definir ou remplacer le logo du modele PDF (PNG ou JPEG nettoye en PNG)",
             description=ADMIN_PARAMETRAGE,
             responses=_erreurs({403: ECRITURE_PARAMETRAGE, 422: "Image invalide ou trop volumineuse",
                                 429: TROP_EN_ATTENTE}),
             openapi_extra=_droit("parametrage_ecriture"))
def definir_logo_pdf_v1(request: Request, data: ImageParametreIn, dry_run: bool = False,
                        auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
    auth.need("parametrage_ecriture")
    _refuser_assistant_hors_simulation(auth, dry_run)
    profil = _profil(auth, parametrage_regles.PROFIL_OUTIL)
    resultat = _appliquer(session, lambda: apparence_chartes_api.definir_logo_pdf(
        session, auth.scope, data.image, profil=profil, acteur=auth.actor), dry_run)
    audit(auth.actor, "api_pdf_logo_modification_simulation" if dry_run else "api_pdf_logo_modification",
          target="parametres/pdf", ip=client_ip(request),
          detail=f"{resultat['largeur']}x{resultat['hauteur']} sha256={resultat['sha256'][:12]}" + _pour(auth))
    reponse = {"simulation": dry_run, "resultat": resultat["resultat"], "largeur": resultat["largeur"],
               "hauteur": resultat["hauteur"], "octets": resultat["octets"], "sha256": resultat["sha256"]}
    if auth.assistant and resultat["resultat"] == resultats.MODIFIE:
        contenu = {"largeur": resultat["largeur"], "hauteur": resultat["hauteur"], "octets": resultat["octets"],
                   "sha256": resultat["sha256"], "image": data.image}
        reponse["confirmation"] = _proposer(session, auth, "pdf_logo_modification", contenu, resultats.MODIFIE, None,
                                            resultat["etat"])
    return reponse


@router.delete("/parametres/pdf/logo", response_model=SuppressionImageOut, response_model_exclude_unset=True,
               summary="Supprimer le logo du modele PDF",
               description=ADMIN_PARAMETRAGE,
               responses=_erreurs({403: ECRITURE_PARAMETRAGE, 429: TROP_EN_ATTENTE}),
               openapi_extra=_droit("parametrage_suppression"))
def supprimer_logo_pdf_v1(request: Request, dry_run: bool = False,
                          auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
    auth.need("parametrage_suppression")
    _refuser_assistant_hors_simulation(auth, dry_run)
    profil = _profil(auth, parametrage_regles.PROFIL_OUTIL)
    resultat = _appliquer(session, lambda: apparence_chartes_api.supprimer_logo_pdf(
        session, auth.scope, profil=profil, acteur=auth.actor), dry_run)
    audit(auth.actor, "api_pdf_logo_suppression_simulation" if dry_run else "api_pdf_logo_suppression",
          target="parametres/pdf", ip=client_ip(request), detail=resultat["resultat"] + _pour(auth))
    reponse = {"simulation": dry_run, "resultat": resultat["resultat"]}
    if auth.assistant and resultat["resultat"] == resultats.SUPPRIME:
        contenu = {"sha256_precedent": resultat["sha256_precedent"]}
        reponse["confirmation"] = _proposer(session, auth, "pdf_logo_suppression", contenu, resultats.SUPPRIME, None,
                                            resultat["etat"])
    return reponse


@router.get("/chartes", response_model=list[CharteOut],
            summary="Lister les chartes informatiques visibles dans le perimetre (sans nom du deposant)",
            responses=_erreurs({403: DROIT_INSUFFISANT}), openapi_extra=_droit("chartes_lecture"))
def lister_chartes_v1(auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
    auth.need("chartes_lecture")
    return apparence_chartes_api.lister_chartes(session, auth.scope)


@router.post("/chartes", response_model=CharteEcriteOut, response_model_exclude_unset=True,
             summary="Deposer une nouvelle charte informatique (PDF, DOCX ou Markdown ; archive la precedente active)",
             description=("Reserve au role informatique, avec un jeton assistant sous confirmation prouvee (0c). "
                          "Un jeton outil recoit 403. Charte globale : portee globale requise ; charte d'entite : "
                          "entite dans le perimetre."),
             responses=_erreurs({403: ECRITURE_PARAMETRAGE, 404: INTROUVABLE,
                                 422: "Fichier invalide ou trop volumineux", 429: TROP_EN_ATTENTE,
                                 503: "Stockage de documents indisponible"}),
             openapi_extra=_droit("chartes_ecriture"))
def deposer_charte_v1(request: Request, data: CharteDepotIn, dry_run: bool = False,
                      auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
    auth.need("chartes_ecriture")
    _refuser_assistant_hors_simulation(auth, dry_run)
    item = _normaliser_assistant(session, auth, "charte_depot", data.model_dump())
    profil = _profil(auth, parametrage_regles.PROFIL_OUTIL)
    resultat = _appliquer(session, lambda: apparence_chartes_api.deposer_charte(
        session, auth.scope, item, profil=profil, account=auth.account, acteur=auth.actor, simulation=dry_run), dry_run)
    audit(auth.actor, "api_charte_depot_simulation" if dry_run else "api_charte_depot",
          target=None if dry_run else f"chartes/{resultat['id']}", ip=client_ip(request),
          detail=f"version={resultat['version']} format={resultat['format_source']}" + _pour(auth))
    reponse = {
        "simulation": dry_run, "resultat": resultat["resultat"], "id": resultat["id"],
        "titre": resultat["titre"], "version": resultat["version"], "statut": resultat["statut"],
        "entite_id": resultat["entite_id"], "entite_code": resultat["entite_code"], "portee": resultat["portee"],
        "format_source": resultat["format_source"], "source_nom": resultat["source_nom"],
        "nb_pages": resultat["nb_pages"], "sha256": resultat["sha256"], "depose_le": resultat["depose_le"],
        "date_version": resultat["date_version"], "en_attente_depot": resultat["en_attente_depot"],
    }
    if auth.assistant:
        contenu = {"titre": resultat["titre"], "entite_code": resultat["entite_code"], "portee": resultat["portee"],
                   "version": resultat["version"], "nom_fichier": resultat["source_nom"],
                   "format_source": resultat["format_source"], "nb_pages": resultat["nb_pages"],
                   "sha256": resultat["sha256"], "contenu_base64": data.contenu_base64}
        reponse["confirmation"] = _proposer(session, auth, "charte_depot", contenu, resultats.CREE, None,
                                            resultat["etat"])
    return reponse


@router.post("/chartes/{policy_id}/archiver", response_model=CharteEcriteOut, response_model_exclude_unset=True,
             summary="Archiver une charte informatique active",
             description=("Reserve au role informatique, avec un jeton assistant sous confirmation prouvee (0c). "
                          "Un jeton outil recoit 403."),
             responses=_erreurs({403: ECRITURE_PARAMETRAGE, 404: INTROUVABLE, 409: "Charte deja archivee",
                                 429: TROP_EN_ATTENTE}),
             openapi_extra=_droit("chartes_ecriture"))
def archiver_charte_v1(request: Request, policy_id: int = Path(ge=1, le=2_147_483_647), dry_run: bool = False,
                       auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
    auth.need("chartes_ecriture")
    _refuser_assistant_hors_simulation(auth, dry_run)
    profil = _profil(auth, parametrage_regles.PROFIL_OUTIL)
    resultat = _appliquer(session, lambda: apparence_chartes_api.archiver_charte(
        session, auth.scope, policy_id, profil=profil, acteur=auth.actor), dry_run)
    audit(auth.actor, "api_charte_archivage_simulation" if dry_run else "api_charte_archivage",
          target=f"chartes/{policy_id}", ip=client_ip(request), detail=f"version={resultat['version']}" + _pour(auth))
    reponse = {
        "simulation": dry_run, "resultat": resultat["resultat"], "id": resultat["id"],
        "titre": resultat["titre"], "version": resultat["version"], "statut": resultat["statut"],
        "entite_id": resultat["entite_id"], "entite_code": resultat["entite_code"], "portee": resultat["portee"],
        "format_source": resultat["format_source"], "source_nom": resultat["source_nom"],
        "nb_pages": resultat["nb_pages"], "sha256": resultat["sha256"], "depose_le": resultat["depose_le"],
        "date_version": resultat["date_version"], "en_attente_depot": resultat["en_attente_depot"],
    }
    if auth.assistant:
        contenu = {"policy_id": policy_id, "titre": resultat["titre"], "version": resultat["version"],
                   "portee": resultat["portee"]}
        reponse["confirmation"] = _proposer(session, auth, "charte_archivage", contenu, resultats.MODIFIE, policy_id,
                                            resultat["etat"])
    return reponse


@router.get("/chartes/{policy_id}/fichier", response_class=Response,
            summary="Telecharger le PDF normalise d'une charte informatique (lecture tracee)",
            responses={200: {"content": {"application/pdf": {"schema": {"type": "string", "format": "binary"}}},
                             "description": "PDF normalise de la charte"},
                       **_erreurs({403: DROIT_INSUFFISANT, 404: INTROUVABLE,
                                   500: "Integrite de la charte compromise",
                                   503: "Stockage de documents indisponible, ou lecture impossible a tracer"})},
            openapi_extra=_droit("chartes_lecture"))
def fichier_charte_v1(request: Request, policy_id: int = Path(ge=1, le=2_147_483_647),
                      auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
    auth.need("chartes_lecture")
    try:
        data, p = apparence_chartes_api.lire_fichier_charte(session, auth.scope, policy_id)
    except arrivees.Refus as exc:
        raise HTTPException(exc.code, exc.message) from exc
    reponse = Response(content=data, media_type="application/pdf",
                       headers={"Content-Disposition": f'attachment; filename="charte_{p.id}_{p.version}.pdf"'})
    _auditer_lecture(auth, "api_charte_lecture", f"chartes/{p.id}", f"fichier pdf version={p.version}")
    return reponse


@router.get("/chartes/{policy_id}/source", response_class=Response,
            summary="Telecharger le fichier d'origine d'une charte informatique (assistant informatique ; lecture tracee)",
            description=("Reserve au role informatique via un jeton assistant (le fichier d'origine PDF, Markdown ou DOCX "
                         "n'est pas nettoye). Les jetons outil et le role rh recoivent 403 et doivent utiliser "
                         "GET /v1/chartes/{policy_id}/fichier (PDF normalise)."),
            responses={200: {"content": {
                "application/pdf": {"schema": {"type": "string", "format": "binary"}},
                "text/markdown": {"schema": {"type": "string", "format": "binary"}},
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document": {
                    "schema": {"type": "string", "format": "binary"}},
                "application/octet-stream": {"schema": {"type": "string", "format": "binary"}},
            }, "description": "Fichier d'origine de la charte"},
                       **_erreurs({403: "Reserve a un assistant informatique (utiliser /fichier pour le PDF normalise)",
                                   404: INTROUVABLE,
                                   500: "Integrite du fichier compromise",
                                   503: "Stockage de documents indisponible, ou lecture impossible a tracer"})},
            openapi_extra=_droit("chartes_lecture"))
def source_charte_v1(request: Request, policy_id: int = Path(ge=1, le=2_147_483_647),
                     auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
    auth.need("chartes_lecture")
    profil = _profil(auth, parametrage_regles.PROFIL_OUTIL)
    try:
        data, media, ext, p = apparence_chartes_api.lire_source_charte(session, auth.scope, policy_id, profil=profil)
    except arrivees.Refus as exc:
        raise HTTPException(exc.code, exc.message) from exc
    reponse = Response(content=data, media_type=media,
                       headers={"Content-Disposition": f'attachment; filename="charte_{p.id}_{p.version}_origine.{ext}"'})
    _auditer_lecture(auth, "api_charte_lecture", f"chartes/{p.id}", f"source {p.format_source} version={p.version}")
    return reponse

# Lectures complémentaires du parc et recherche transversale.
IdEntiteLecture = Annotated[int | None, Query(ge=1, le=2_147_483_647)]
DateStatistiques = Annotated[date | None, Query(ge=date(2, 1, 1), le=date(9998, 12, 31))]
CHAMPS_DATES_MATERIEL = {"date_achat", "fin_garantie", "echeance_renouvellement"}

# --- Dossier de securite des tickets (lot 1c-tickets-securite) ---

ECRITURE_TICKET_SECURITE = (ECRITURE_REFUSEE + " ; ou jeton outil, ou role autre qu'informatique")


class TicketSecuriteOut(BaseModel):
    ticket_id: int
    reference: str
    niveau_securite: Literal["aucun", "signale", "incident", "sans_suite"]
    dossier_present: bool = Field(description="Vrai si un dossier d'investigation securite existe sur ce ticket")
    signale_le: HorodatageUTC | None = None
    signale_par: Literal["demandeur", "informatique"] | None = None
    qualifie_le: HorodatageUTC | None = None
    qualification_sec: int | None = Field(default=None, description="Delai de qualification en secondes")
    sous_categorie: str | None = None
    escalade_le: HorodatageUTC | None = None
    violation_donnees_potentielle: bool = False
    date_decouverte_violation: HorodatageUTC | None = None
    notification_dpo_le: HorodatageUTC | None = None
    notification_cnil_requise: Literal["a_evaluer", "oui", "non"] | None = None
    confine_le: HorodatageUTC | None = None
    cause_racine: str | None = None
    actions_correctives: str | None = None
    nb_retrogradations: int = 0


class TicketSecuriteNiveauIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    niveau_securite: Literal["aucun", "signale", "incident", "sans_suite"]
    sous_categorie: str | None = Field(default=None, max_length=50)


class TicketSecuriteDossierIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    sous_categorie: str | None = Field(default=None, max_length=50)
    violation_donnees_potentielle: bool | None = None
    date_decouverte_violation: datetime | None = None
    notification_dpo_le: datetime | None = None
    notification_cnil_requise: str | None = Field(default=None, max_length=30)
    confine_le: datetime | None = None
    cause_racine: str | None = Field(default=None, max_length=3000)
    actions_correctives: str | None = Field(default=None, max_length=3000)


class TicketSecuriteEcritOut(TicketSecuriteOut):
    simulation: bool
    resultat: Literal["modifie"]
    id: int | None
    niveau_precedent: str | None = None
    sous_categorie_precedente: str | None = None
    confirmation: ConfirmationProposeeOut | None = None


@router.get("/tickets/{reference}/securite", response_model=TicketSecuriteOut,
            summary="Lire le dossier d'investigation securite d'un ticket (lecture tracee, sans identite d'operateur)",
            description=("Exige le droit dedie tickets_securite_lecture (distinct de tickets_lecture, jamais accorde au role rh). "
                         "Minimisation RGPD : aucun identifiant de compte operateur ni texte libre du ticket n'est expose."),
            responses=_erreurs({403: DROIT_INSUFFISANT, 404: INTROUVABLE, 503: LECTURE_503}),
            openapi_extra=_droit("tickets_securite_lecture"))
def get_ticket_securite_v1(request: Request, reference: str = Path(max_length=40),
                           auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
    auth.need("tickets_securite_lecture")
    try:
        vue, ticket = tickets_securite_api.lire_securite(session, auth.scope, reference)
    except arrivees.Refus as exc:
        raise HTTPException(exc.code, exc.message) from exc
    _auditer_lecture(auth, "api_ticket_securite_lecture", ticket.reference, f"niveau={ticket.niveau_securite}")
    return vue


@router.post("/tickets/{reference}/securite/niveau", response_model=TicketSecuriteEcritOut,
             response_model_exclude_unset=True,
             summary="Qualifier ou changer le niveau de securite d'un ticket",
             description=("Reserve au role informatique, avec un jeton assistant sous confirmation prouvee (0c, "
                          "droit tickets_securite_ecriture). Un jeton outil recoit 403, meme en simulation."),
             responses=_erreurs({403: ECRITURE_TICKET_SECURITE, 404: INTROUVABLE,
                                 409: "Ticket ferme/annule, transition interdite ou retrogradation refusee (violation cochee)",
                                 422: "Niveau ou sous-categorie invalide", 429: TROP_EN_ATTENTE}),
             openapi_extra=_droit("tickets_securite_ecriture"))
def post_ticket_securite_niveau_v1(request: Request, data: TicketSecuriteNiveauIn,
                                   reference: str = Path(max_length=40), dry_run: bool = False,
                                   auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
    auth.need("tickets_securite_ecriture")
    _refuser_assistant_hors_simulation(auth, dry_run)
    item = _normaliser_assistant(session, auth, "ticket_securite_niveau",
                                 {**data.model_dump(), "reference": reference.strip().upper()})
    profil = _profil(auth, parametrage_regles.PROFIL_OUTIL)
    resultat = _appliquer(session, lambda: tickets_securite_api.qualifier_niveau(
        session, auth.scope, reference, item, profil=profil, account=auth.account, acteur=auth.actor), dry_run)
    audit(auth.actor, "api_ticket_securite_niveau_simulation" if dry_run else "api_ticket_securite_niveau",
          target=resultat["reference"], ip=client_ip(request),
          detail=f"{resultat['niveau_precedent']}->{resultat['niveau_securite']}" + _pour(auth))
    reponse = {
        "simulation": dry_run, "resultat": resultat["resultat"], "id": None if dry_run else resultat["id"],
        "ticket_id": resultat["ticket_id"], "reference": resultat["reference"],
        "niveau_precedent": resultat["niveau_precedent"], "niveau_securite": resultat["niveau_securite"],
        "sous_categorie_precedente": resultat["sous_categorie_precedente"],
        "dossier_present": resultat["dossier_present"], "signale_le": resultat["signale_le"],
        "signale_par": resultat["signale_par"], "qualifie_le": resultat["qualifie_le"],
        "qualification_sec": resultat["qualification_sec"], "sous_categorie": resultat["sous_categorie"],
        "escalade_le": resultat["escalade_le"],
        "violation_donnees_potentielle": resultat["violation_donnees_potentielle"],
        "date_decouverte_violation": resultat["date_decouverte_violation"],
        "notification_dpo_le": resultat["notification_dpo_le"],
        "notification_cnil_requise": resultat["notification_cnil_requise"],
        "confine_le": resultat["confine_le"], "cause_racine": resultat["cause_racine"],
        "actions_correctives": resultat["actions_correctives"],
        "nb_retrogradations": resultat["nb_retrogradations"],
    }
    if auth.assistant:
        contenu = {
            "reference": resultat["reference"],
            "niveau_precedent": resultat["niveau_precedent"],
            "niveau_securite": resultat["niveau_securite"],
            "sous_categorie_precedente": resultat["sous_categorie_precedente"],
            "sous_categorie": item.get("sous_categorie"),
        }
        reponse["confirmation"] = _proposer(session, auth, "ticket_securite_niveau", contenu, resultats.MODIFIE,
                                            resultat["id"], resultat["etat"])
    return reponse


class TicketSuspicionEcarteeOut(BaseModel):
    simulation: bool
    resultat: Literal["modifie", "inchange"]
    ticket_id: int
    reference: str
    suspicion_precedente: str
    suspicion_securite: str
    confirmation: ConfirmationProposeeOut | None = None


@router.delete("/tickets/{reference}/securite/suspicion", response_model=TicketSuspicionEcarteeOut,
               summary="Ecarter la suspicion de securite d'un ticket, sans le qualifier",
               description=("Reserve au role informatique, avec un jeton assistant sous confirmation prouvee (0c, droit "
                            "tickets_securite_ecriture) : la suspicion posee par l'analyse d'un mail passe a « ecartee » au "
                            "clic de la personne. Sans suspicion active : resultat inchange, sans confirmation. Pour confirmer "
                            "une alerte reelle, qualifier le ticket (POST .../securite/niveau). Un jeton outil recoit 403."),
               responses=_erreurs({403: ECRITURE_TICKET_SECURITE, 404: INTROUVABLE, 429: TROP_EN_ATTENTE}),
               openapi_extra=_droit("tickets_securite_ecriture"))
def delete_ticket_suspicion_v1(request: Request, reference: str = Path(max_length=40), dry_run: bool = False,
                               auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
    auth.need("tickets_securite_ecriture")
    _refuser_assistant_hors_simulation(auth, dry_run)
    profil = _profil(auth, parametrage_regles.PROFIL_OUTIL)
    resultat = _appliquer(session, lambda: tickets_securite_api.ecarter_suspicion(
        session, auth.scope, reference, profil=profil, account=auth.account), dry_run)
    audit(auth.actor, "api_ticket_securite_suspicion_simulation" if dry_run else "api_ticket_securite_suspicion",
          target=resultat["reference"], ip=client_ip(request),
          detail=f"{resultat['suspicion_precedente']}->{resultat['suspicion_securite']}" + _pour(auth))
    reponse = {"simulation": dry_run, "resultat": resultat["resultat"], "ticket_id": resultat["id"],
               "reference": resultat["reference"], "suspicion_precedente": resultat["suspicion_precedente"],
               "suspicion_securite": resultat["suspicion_securite"]}
    if auth.assistant and resultat["resultat"] == resultats.MODIFIE:
        contenu = {champ: resultat[champ] for champ in ("reference", "suspicion_precedente", "suspicion_securite")}
        reponse["confirmation"] = _proposer(session, auth, "ticket_securite_suspicion", contenu, resultats.MODIFIE,
                                            resultat["id"], resultat["etat"])
    return reponse


@router.put("/tickets/{reference}/securite", response_model=TicketSecuriteEcritOut,
            response_model_exclude_unset=True,
            summary="Mettre a jour le dossier d'investigation securite d'un ticket",
            description=("Reserve au role informatique, avec un jeton assistant sous confirmation prouvee (0c, "
                         "droit tickets_securite_ecriture). Un jeton outil recoit 403, meme en simulation."),
            responses=_erreurs({403: ECRITURE_TICKET_SECURITE,
                                404: INTROUVABLE + " ; ou aucun dossier de securite sur ce ticket",
                                409: "Ticket ferme/annule, ou violation potentielle sur un ticket non qualifie en incident",
                                422: "Donnees invalides (ex. violation cochee sans date_decouverte_violation)",
                                429: TROP_EN_ATTENTE}),
            openapi_extra=_droit("tickets_securite_ecriture"))
def put_ticket_securite_v1(request: Request, data: TicketSecuriteDossierIn,
                           reference: str = Path(max_length=40), dry_run: bool = False,
                           auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
    auth.need("tickets_securite_ecriture")
    _refuser_assistant_hors_simulation(auth, dry_run)
    brut = {c: getattr(data, c) for c in data.model_fields_set}
    item = _normaliser_assistant(session, auth, "ticket_securite_dossier",
                                 {**brut, "reference": reference.strip().upper()})
    profil = _profil(auth, parametrage_regles.PROFIL_OUTIL)
    resultat = _appliquer(session, lambda: tickets_securite_api.modifier_dossier(
        session, auth.scope, reference, item, set(data.model_fields_set),
        profil=profil, account=auth.account, acteur=auth.actor), dry_run)
    audit(auth.actor, "api_ticket_securite_maj_simulation" if dry_run else "api_ticket_securite_maj",
          target=resultat["reference"], ip=client_ip(request),
          detail=f"violation={resultat['violation_donnees_potentielle']}" + _pour(auth))
    reponse = {
        "simulation": dry_run, "resultat": resultat["resultat"], "id": None if dry_run else resultat["id"],
        "ticket_id": resultat["ticket_id"], "reference": resultat["reference"],
        "niveau_securite": resultat["niveau_securite"], "dossier_present": resultat["dossier_present"],
        "signale_le": resultat["signale_le"], "signale_par": resultat["signale_par"],
        "qualifie_le": resultat["qualifie_le"], "qualification_sec": resultat["qualification_sec"],
        "sous_categorie": resultat["sous_categorie"], "escalade_le": resultat["escalade_le"],
        "violation_donnees_potentielle": resultat["violation_donnees_potentielle"],
        "date_decouverte_violation": resultat["date_decouverte_violation"],
        "notification_dpo_le": resultat["notification_dpo_le"],
        "notification_cnil_requise": resultat["notification_cnil_requise"],
        "confine_le": resultat["confine_le"], "cause_racine": resultat["cause_racine"],
        "actions_correctives": resultat["actions_correctives"],
        "nb_retrogradations": resultat["nb_retrogradations"],
    }
    if auth.assistant:
        def _dt_iso(val: datetime | None) -> str | None:
            return val.isoformat() if val is not None else None

        contenu = {
            "reference": resultat["reference"],
            "niveau_securite": resultat["niveau_securite"],
            "sous_categorie": resultat["sous_categorie"],
            "violation_donnees_potentielle": resultat["violation_donnees_potentielle"],
            "date_decouverte_violation": _dt_iso(resultat["date_decouverte_violation"]),
            "notification_dpo_le": _dt_iso(resultat["notification_dpo_le"]),
            "notification_cnil_requise": resultat["notification_cnil_requise"],
            "confine_le": _dt_iso(resultat["confine_le"]),
            "cause_racine": resultat["cause_racine"],
            "actions_correctives": resultat["actions_correctives"],
        }
        reponse["confirmation"] = _proposer(session, auth, "ticket_securite_dossier", contenu, resultats.MODIFIE,
                                            resultat["id"], resultat["etat"])
    return reponse


# --- Fiche du correctif d'un ticket (etape 2 du suivi de correctif) ---

# PostgreSQL refuse un NUL dans un texte : 422 ici plutot qu'une erreur 500.
ReferenceSansNul = Path(max_length=40, pattern=r"^[^\x00]*$")


class LienAvisOut(BaseModel):
    titre: str
    url: str
    cliquable: bool = Field(description="Faux pour un lien non https ou trop long : a afficher en texte")


class AvisEditeurOut(LienAvisOut):
    date_publication: str


class RevisionAvisOut(BaseModel):
    date: str
    description: str


class CopieAvisOut(BaseModel):
    """Avis du CERT-FR (Licence ouverte 2.0) : texte externe non fiable, sans le champ content."""
    titre: str
    resume: str = Field(description="Peut contenir du HTML ou du Markdown : a afficher en texte brut")
    date_publication: str
    date_revision: str
    date_cloture: str | None
    cves: list[str]
    cves_total: int | None = Field(default=None, description="Nombre total de CVE distinctes dans l'avis d'origine ; null pour une copie anterieure")
    produits: list[str]
    produits_total: int | None = Field(default=None, description="Nombre total de produits distincts dans l'avis d'origine ; null pour une copie anterieure")
    risques: list[str]
    liens: list[LienAvisOut]
    avis_editeurs: list[AvisEditeurOut]
    revisions: list[RevisionAvisOut]
    champs_manquants: list[str]
    url_source: str = Field(description="Page officielle, sur l'adresse reglee")


class ImportanceProposeeOut(BaseModel):
    valeur: Literal["critique"]
    raison: Literal["exploitation_active"]


class TicketCorrectifFicheOut(TicketCorrectifOut):
    reference: str
    texte_masque: bool = Field(description="Vrai pour un ticket de securite : lien, titre, analyse et contournement masques")
    lien: str | None = Field(description="Adresse https de l'avis, jamais appelee par Kikan")
    titre: str | None
    applicabilite: str = Field(description="Valeurs : " + ", ".join(correctifs.APPLICABILITES))
    analyse: str | None = Field(description="Analyse d'applicabilite ; motif quand le ticket est non_concerne")
    contournement: str | None
    correctif_disponible: bool | None = Field(description="Correctif publie par l'editeur ; null = non renseigne")
    en_attente_correctif: bool = Field(description="Aucun correctif disponible et contournement en place ; l'echeance ne change pas")
    exploitation: str | None = Field(description="Valeurs : " + ", ".join(correctifs.EXPLOITATIONS) + " ; null = non renseignee")
    importance_proposee: ImportanceProposeeOut | None = Field(description="Proposition seulement : l'importance choisie reste")
    reference_certfr: str | None
    avis: CopieAvisOut | None = Field(description="Copie de l'avis ; null tant qu'il n'a pas ete importe")
    avis_copie_le: HorodatageUTC | None
    import_certfr_actif: bool


class TicketCorrectifEcritOut(BaseModel):
    simulation: bool
    resultat: Literal["modifie"] = Field(description="Toujours modifie, meme si les valeurs envoyees etaient deja en place")
    id: int | None
    reference: str
    confirmation: ConfirmationProposeeOut | None = None


@router.get("/tickets/{reference}/correctif", response_model=TicketCorrectifFicheOut,
            summary="Lire la fiche du correctif d'un ticket en suivi de correctif (lecture tracee)",
            description="404 aussi quand le ticket n'est pas (ou plus) en suivi de correctif.",
            responses=_erreurs({403: DROIT_INSUFFISANT, 404: INTROUVABLE, 503: LECTURE_503}), openapi_extra=_droit("correctifs_lecture"))
def get_ticket_correctif_v1(reference: str = ReferenceSansNul, auth: ApiAuth = Depends(api_auth),
                            session: Session = Depends(get_session)):
    auth.need("correctifs_lecture")
    ticket = _ticket_by_ref(session, auth, reference)
    masque = ticket.niveau_securite in lectures_regles.TICKET_SENSIBLE
    fiche = correctifs.lire_fiche(session, ticket, masquer=masque)
    reponse = {**fiche, "texte_masque": masque}
    _auditer_lecture(auth, "api_ticket_correctif_lecture", ticket.reference)
    return reponse


@router.put("/tickets/{reference}/correctif", response_model=TicketCorrectifEcritOut, response_model_exclude_unset=True,
            summary="Modifier la fiche du correctif d'un ticket en suivi de correctif",
            description=("Modification partielle : un champ absent garde sa valeur, null l'efface. La reponse ne rend aucune valeur "
                         "de la fiche. Jeton assistant : ?dry_run=true seulement, puis confirmation. "
                         "Passer a non_concerne resout le ticket : droit tickets_ecriture en plus, refuse a un jeton assistant."),
            responses=_erreurs({403: ECRITURE_REFUSEE + " ; ou ticket de securite ; ou droit de changer le statut manquant", 404: INTROUVABLE,
                                409: "Ticket ferme ou annule, ou appareils restant a traiter", 422: "Lien non https, motif absent ou texte trop long",
                                429: TROP_EN_ATTENTE}),
            openapi_extra=_droit("correctifs_ecriture"))
def put_ticket_correctif_v1(request: Request, data: tickets_ui.CorrectifFicheUpdate, background: BackgroundTasks,
                            reference: str = ReferenceSansNul, dry_run: bool = False, auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
    auth.need("correctifs_ecriture")
    _refuser_assistant_hors_simulation(auth, dry_run)
    champs = _normaliser_assistant(session, auth, "ticket_correctif", data.model_dump(exclude_unset=True))
    # Lus avant le commit : le jeton ou le compte peuvent disparaitre aussitot apres.
    acteur, pour, assistant = auth.actor, _pour(auth), auth.assistant

    def appliquer() -> dict:
        ecrit = correctifs.modifier_par_reference(
            session, auth.scope, reference, champs, account=auth.account, acteur=acteur,
            peut_resoudre=auth.has("tickets_ecriture") and not assistant,
            scope_appareils=auth.scope if auth.has("correctifs_lecture") else None)
        correctifs.tracer(session, acteur, ecrit["traces"])   # une simulation les annule avec le reste
        return ecrit

    resultat = _appliquer(session, appliquer, dry_run)
    if not dry_run and resultat["avis_resolution"]:
        background.add_task(resultat["avis_resolution"])
    audit(acteur, "api_ticket_correctif_maj_simulation" if dry_run else "api_ticket_correctif_maj",
          target=resultat["reference"], ip=client_ip(request), detail=f"champs={','.join(sorted(champs))}" + pour)
    reponse = {"simulation": dry_run, "resultat": resultat["resultat"], "id": None if dry_run else resultat["id"],
               "reference": resultat["reference"]}
    if assistant:
        contenu = {**champs, "reference": resultat["reference"], "champs_modifies": sorted(champs)}
        reponse["confirmation"] = _proposer(session, auth, "ticket_correctif", contenu, resultats.MODIFIE, resultat["id"],
                                            resultat["etat"])
    return reponse


# --- Import d'un avis CERT-FR (etape 3 du suivi de correctif) ---

class ApercuAvisOut(BaseModel):
    reference: str
    type: Literal["avis", "alerte"]
    lien: str
    import_actif: bool
    avis: CopieAvisOut | None
    erreur: str | None = Field(description="introuvable, injoignable, redirection_hote, format ou adresse_refusee")


class CorrectifImporteOut(BaseModel):
    simulation: bool
    resultat: Literal["cree", "inchange"]
    id: int | None
    reference: str | None
    id_externe: str
    avis_importe: bool
    erreur: str | None
    confirmation: ConfirmationProposeeOut | None = None


class DifferenceAvisOut(BaseModel):
    champ: str
    avant: str | list | None
    apres: str | list | None


class ActualisationAvisOut(BaseModel):
    reference_certfr: str
    differences: list[DifferenceAvisOut]
    empreinte: str | None = Field(description="A renvoyer avec appliquer pour ecrire exactement ce qui est montre")
    applique: bool
    erreur: str | None
    confirmation: ConfirmationProposeeOut | None = Field(
        default=None, description="Jeton assistant : la carte a valider, null s'il n'y a rien a ecrire (avis identique ou illisible)")


def _cle_jeton(auth: ApiAuth) -> str:
    return f"jeton:{auth.token.id}"


@router.post("/correctifs/apercu", response_model=ApercuAvisOut,
             summary="Voir ce qu'un avis CERT-FR importerait, sans rien ecrire",
             description="Import desactive : aucun appel sortant, avis null. Jeton outil ou assistant (lecture par POST).",
             responses=_erreurs({403: DROIT_INSUFFISANT, 422: "Reference hors format ou autre hote (aucun appel)",
                                 429: "Trop d'appels au CERT-FR"}),
             openapi_extra=_droit("correctifs_lecture"))
def apercu_correctif_v1(data: ApercuCorrectifIn, auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
    auth.need("correctifs_lecture")
    return correctifs_import.apercu(session, data.reference, cle=_cle_jeton(auth))


def _droit_creation_correctif_assistant(auth: ApiAuth) -> None:
    auth.need("correctifs_creation")


@router.put("/correctifs/{id_externe}", response_model=CorrectifImporteOut,
            summary="Creer un ticket de correctif depuis un avis CERT-FR (idempotent par id_externe)",
            description="Ticket de la premiere nature active avec suivi, sans entite : portee globale requise. Avis non lu : "
                        "ticket cree avec le lien, avis_importe faux. dry_run : controles seuls, aucun appel sortant. "
                        "Jeton outil : correctifs_ecriture ; jeton assistant : correctifs_creation sous confirmation (?dry_run=true).",
            responses=_erreurs({403: DROIT_INSUFFISANT + " (jeton outil : correctifs_ecriture requis ; correctifs_creation refuse)",
                                404: INTROUVABLE, 409: "Aucune nature active avec suivi",
                                422: "Reference hors format ou autre hote (aucun appel)", 429: PLAFOND_CREATIONS_TICKETS}),
            openapi_extra=_droit("correctifs_ecriture", "correctifs_creation"))
def put_correctif_certfr_v1(request: Request, id_externe: str, data: CorrectifImportIn, dry_run: bool = False,
                            auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
    auth.need_un("correctifs_ecriture", "correctifs_creation")
    if auth.assistant:
        _droit_creation_correctif_assistant(auth)
    else:
        auth.need("correctifs_ecriture")
    _refuser_assistant_hors_simulation(auth, dry_run)
    ext_id = _id_externe_propre(id_externe)
    if not auth.scope.allows(None):   # un ticket de correctif n'a pas d'entite
        raise HTTPException(404, "Entité hors périmètre du jeton")

    lien_existant = integration.get_link(session, auth.systeme, "ticket", ext_id)
    if lien_existant is not None:
        return _correctif_deja_cree_v1(session, auth, data, lien_existant.kikan_id, ext_id, dry_run)

    identite = plafond_tickets.identite(auth)
    try:
        plafond_tickets.controler(session, auth, "api")
        if dry_run:
            ref = correctifs_import.verifier_creation(session, data.reference)
            reponse = {"simulation": True, "resultat": resultats.CREE, "id": None, "reference": None, "id_externe": ext_id,
                       "avis_importe": False, "erreur": None}
            if auth.assistant:
                contenu = {"id_externe": ext_id, "reference": ref.reference, "lien": correctifs_import.lien_pour(session, ref)}
                if data.titre is not None:
                    contenu["titre"] = data.titre
                contenu = _normaliser_assistant(session, auth, "ticket_correctif_creation", contenu)
                if not contenu.get("titre"):
                    contenu.pop("titre", None)
                reponse["confirmation"] = _proposer(session, auth, "ticket_correctif_creation", contenu, resultats.CREE, None)
            return reponse
        # Lus avant l'appel reseau : la transaction se termine, le jeton peut disparaitre pendant l'attente.
        acteur, cle = auth.actor, _cle_jeton(auth)
        preparation = correctifs_import.preparer(session, data.reference, cle=cle)
        ticket = correctifs_import.creer_ticket_certfr(session, None, preparation, titre=data.titre, canal="api", actor_name=acteur)
        session.add(ExternalLink(systeme=identite.systeme, objet="ticket", externe_id=ext_id, kikan_id=ticket.id))
        session.flush()
        # Relecture apres la numerotation : des creations passees pendant l'appel reseau comptent dans le plafond.
        plafond_tickets.controler(session, identite, "api", creation_en_cours=True)
        session.commit()
    except plafond_tickets.PlafondCreationsAtteint as refus:
        session.rollback()
        plafond_tickets.tracer(identite, refus)
        raise
    except IntegrityError as exc:   # meme id_externe cree au meme instant
        session.rollback()
        raise HTTPException(409, "Valeur déjà utilisée") from exc
    session.refresh(ticket)
    correctifs_import.tracer_creation(acteur, ticket, preparation)
    return {"simulation": False, "resultat": resultats.CREE, "id": ticket.id, "reference": ticket.reference,
            "id_externe": ext_id, "avis_importe": preparation.copie is not None, "erreur": preparation.erreur}


def _correctif_deja_cree_v1(session: Session, auth: ApiAuth, data: CorrectifImportIn, ticket_id: int, ext_id: str,
                            dry_run: bool) -> dict:
    """Rejeu d'un id_externe. Cet espace est partage avec PUT /v1/tickets : un autre ticket n'est pas « inchange »."""
    ticket = session.get(Ticket, ticket_id)
    if not ticket or ticket.anonymise_le is not None or not auth.scope.allows(ticket.entite_id):
        raise HTTPException(404, "Ticket introuvable")
    correctif = session.get(TicketCorrectif, ticket.id)
    if correctif is None or correctif.reference_certfr != correctifs_import.analyser(session, data.reference).reference:
        raise HTTPException(409, "Valeur déjà utilisée")
    return {"simulation": dry_run, "resultat": resultats.INCHANGE, "id": None if dry_run else ticket.id,
            "reference": ticket.reference, "id_externe": ext_id, "avis_importe": correctif.avis_copie is not None, "erreur": None}


@router.post("/tickets/{reference}/correctif/actualisation", response_model=ActualisationAvisOut,
             summary="Relire l'avis d'un ticket de correctif, puis l'appliquer sur accord",
             description="appliquer faux : differences et empreinte, rien d'ecrit. appliquer vrai : ecrit la copie si l'avis est "
                         "toujours celui de l'empreinte (409 sinon) ; avec dry_run, rien n'est ecrit. Les saisies ne sont jamais "
                         "touchees. La reference de l'avis est celle de la fiche du ticket : le corps n'en accepte aucune. Jeton "
                         "assistant (informatique) : dry_run=true et appliquer faux obligatoires ; s'il y a des differences, la "
                         "reponse porte une confirmation, et l'avis, relu au clic de la personne, n'est ecrit que s'il est "
                         "toujours celui de la carte (409 sinon).",
             responses=_erreurs({403: ECRITURE_REFUSEE + " ; ou ticket de securite", 404: INTROUVABLE,
                                 409: "Ticket clos, sans reference CERT-FR, import desactive ou avis change",
                                 429: "Trop d'appels au CERT-FR ; jeton assistant : " + TROP_EN_ATTENTE}),
             openapi_extra=_droit("correctifs_ecriture"))
def actualiser_correctif_v1(request: Request, data: ActualisationIn, reference: str = ReferenceSansNul, dry_run: bool = False,
                            auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
    auth.need("correctifs_ecriture")
    _refuser_assistant_hors_simulation(auth, dry_run and not data.appliquer)
    ticket = _ticket_by_ref(session, auth, reference)
    rendu = correctifs.actualiser(session, ticket.id, appliquer=data.appliquer and not dry_run, empreinte=data.empreinte,
                                  acteur=auth.actor, cle=_cle_jeton(auth), securite_refusee=True)
    if not auth.assistant:
        return rendu
    carte = correctifs.carte_actualisation(session, ticket.id, rendu)
    audit(auth.actor, "api_ticket_correctif_avis_actualisation_simulation", target=ticket.reference, ip=client_ip(request),
          detail=f"{rendu['reference_certfr']}, champs={','.join(d['champ'] for d in rendu['differences'])}" + _pour(auth))
    if carte is not None:
        contenu, etat = carte
        rendu["confirmation"] = _proposer(session, auth, "ticket_correctif_avis", contenu, resultats.MODIFIE, ticket.id, etat)
    return rendu


def _auditer_lecture(auth: ApiAuth, action: str, cible: str | None = None, detail: str | None = None, *,
                     perte_admise: bool = False) -> None:
    """Lecture tracee avant l'envoi, a appeler reponse prete : pas de trace, pas de donnee (503). Jeton, adresse et, pour un
    assistant, compte delegant et delegation (la delegation est purgee apres la conservation reglee, 24 h par defaut : sans le compte, la trace ne dirait plus
    qui a lu)."""
    detail = f"jeton={auth.token.id}" + (f" {detail}" if detail else "") + _pour(auth)
    audit_lecture(auth.actor, action, target=cible, ip=auth.ip, detail=detail, perte_admise=perte_admise)


@router.get("/materiel/retours-stock", response_model=list[lectures.RetourStockOut], response_model_exclude_unset=True,
            summary="Lister les materiels en stock apres restitution",
            description="Date du dernier retour visible pour les assistants informatique et RH.",
            responses=_erreurs({403: DROIT_INSUFFISANT}), openapi_extra=_droit("retours_stock_lecture"))
def retours_stock_v1(auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
    auth.need("retours_stock_lecture")
    lignes = assets_ui.retours_stock(session, auth.scope)
    if not voit_service_et_dates(_profil(auth, "lecture")):
        return [{"asset_id": ligne["asset_id"]} for ligne in lignes]
    return lignes


@router.get("/materiel/{asset_id}", response_model=lectures.FicheMaterielOut, response_model_exclude_unset=True,
            summary="Lire une fiche materiel et tracer la lecture",
            description="Identifiant Kikan du materiel. Dates pour les assistants informatique et RH.",
            responses=_erreurs({403: DROIT_INSUFFISANT, 404: INTROUVABLE, 503: LECTURE_503}),
            openapi_extra=_droit("fiche_materiel_lecture"))
def fiche_materiel_v1(asset_id: int = Path(ge=1, le=2_147_483_647),
                     auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
    auth.need("fiche_materiel_lecture")
    asset = assets_ui.visible_asset(session, auth.scope, asset_id)
    champs = set(lectures.FicheMaterielOut.model_fields)
    if not voit_service_et_dates(_profil(auth, "lecture")):
        champs -= CHAMPS_DATES_MATERIEL
    reponse = asset.model_dump(include=champs)
    _auditer_lecture(auth, "api_fiche_materiel_lue", f"assets/{asset.id}")
    return reponse


@router.get("/renouvellements", response_model=lectures.RenouvellementsOut,
            summary="Lister les materiels a renouveler",
            description="Informatique. Echeances depassees ou dans l'horizon en mois, sans historique de report ni detenteur.",
            responses=_erreurs({403: DROIT_INSUFFISANT, 404: INTROUVABLE}),
            openapi_extra=_droit("renouvellements_lecture"))
def renouvellements_v1(horizon_mois: int | None = Query(None, ge=0, le=durees_reglages.HORIZON_MAX_MAX,
                                                         description="Absent : horizon par défaut réglé ; au plus l'horizon maximal réglé."),
                      entite_id: IdEntiteLecture = None,
                      auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
    auth.need("renouvellements_lecture")
    horizon = renouvellements.resoudre_horizon(session, horizon_mois)
    return renouvellements.lire_renouvellements(session, auth.scope, horizon, entite_id, avec_historique=False)


@router.get("/stats", response_model=lectures.StatistiquesParcOut, response_model_exclude_unset=True,
            summary="Lire les statistiques agregees du parc",
            description="Agregats uniquement. Repartition par service visible pour les assistants informatique et RH.",
            responses=_erreurs({403: DROIT_INSUFFISANT, 404: INTROUVABLE}),
            openapi_extra=_droit("stats_parc_lecture"))
def stats_parc_v1(entite_id: IdEntiteLecture = None, du: DateStatistiques = None,
                  au: DateStatistiques = None, auth: ApiAuth = Depends(api_auth),
                  session: Session = Depends(get_session)):
    auth.need("stats_parc_lecture")
    role = _profil(auth, "lecture")
    avec_service = voit_service_et_dates(role)
    resultat = stats.calculer(session, auth.scope, entite_id, du, au, seuil_service=not avec_service)
    return lectures_regles.statistiques_parc(resultat, role, avec_service=avec_service)


@router.get("/stats/tickets", response_model=lectures.StatistiquesTicketsOut,
            summary="Lire les statistiques agregees des tickets",
            responses=_erreurs({403: DROIT_INSUFFISANT, 404: INTROUVABLE}),
            openapi_extra=_droit("stats_tickets_lecture"))
def stats_tickets_v1(entite_id: IdEntiteLecture = None, du: DateStatistiques = None,
                     au: DateStatistiques = None, nature: str | None = Query(None, max_length=40),
                     criticite: str | None = Query(None, max_length=40), auth: ApiAuth = Depends(api_auth),
                     session: Session = Depends(get_session)):
    auth.need("stats_tickets_lecture")
    return stats.calculer_tickets(session, auth.scope, entite_id, du, au, nature, criticite)


@router.get("/previsions", response_model=lectures.PrevisionsOut,
            summary="Lire les previsions budgetaires agregees de renouvellement",
            responses=_erreurs({403: DROIT_INSUFFISANT, 404: INTROUVABLE}),
            openapi_extra=_droit("previsions_lecture"))
def previsions_v1(entite_id: IdEntiteLecture = None, du: DateStatistiques = None,
                  au: DateStatistiques = None, auth: ApiAuth = Depends(api_auth),
                  session: Session = Depends(get_session)):
    auth.need("previsions_lecture")
    return previsions.calculer(session, auth.scope, entite_id, du, au)


@router.get("/rapports/detentions", response_model=lectures.DetentionsOut,
            summary="Lire le rapport de detention du materiel et tracer la lecture",
            description="Noms des detenteurs et identification du materiel. Les deux doivent etre dans le perimetre.",
            responses=_erreurs({403: DROIT_INSUFFISANT, 404: INTROUVABLE, 503: LECTURE_503}),
            openapi_extra=_droit("detentions_lecture"))
def detentions_v1(entite_id: IdEntiteLecture = None, auth: ApiAuth = Depends(api_auth),
                  session: Session = Depends(get_session)):
    auth.need("detentions_lecture")
    restreindre_entite(session, auth.scope, entite_id)
    lignes = reports.lignes_detention(session, entite_id, None, auth.scope, scope_materiel=auth.scope)
    reponse = {"count": len(lignes), "rows": lignes}
    _auditer_lecture(auth, "api_rapport_detentions_lu", f"entites/{entite_id}" if entite_id is not None else None)
    return reponse


@router.post(lectures_regles.RECHERCHE_V1.removeprefix("/v1"),
             response_model=lectures.RechercheV1Out, response_model_exclude_unset=True,
             summary="Rechercher dans le materiel, les salaries et les tickets du perimetre",
             description="Lecture sans confirmation. Le terme q est dans le corps. Tickets non sensibles avec tickets_lecture.",
             responses=_erreurs({403: DROIT_INSUFFISANT, 503: LECTURE_503}), openapi_extra=_droit("recherche_lecture"))
def rechercher_v1(request: Request, data: lectures.RechercheV1In, auth: ApiAuth = Depends(api_auth),
                  session: Session = Depends(get_session)):
    auth.need("recherche_lecture")
    role = _profil(auth, "informatique") if auth.has("tickets_lecture") else "lecture"
    reponse = recherche.rechercher(session, auth.scope, role, recherche.termes_de(data.q), data.limit,
                                   masquer_tickets_sensibles=True)
    _tracer_salaries(auth, request, "api_recherche_lue", [u["id"] for u in reponse["utilisateurs"]], filtre=True,
                     lignes=sum(len(reponse.get(groupe, ())) for groupe in ("materiel", "utilisateurs", "tickets")))
    return reponse


# --- Journal d'audit et revues d'acces en lecture (lot 1f, partie 1) ---
# Memes fonctions que l'ecran (routers/audit_log.py, routers/revues.py, routers/revue_periode.py), puis minimisation
# (audit_revues_regles). Les routes nominatives sont tracees ; lire le journal d'audit l'est toujours.
LimiteLecture = Annotated[int, Query(ge=1, le=1000)]
DecalageLecture = Annotated[int, Query(ge=0, le=2_147_483_647)]
RangApres = Annotated[int | None, Query(ge=0, le=9_223_372_036_854_775_807,
                                 description="Lecture incrementale : entrees de rang de chaine superieur, par rang croissant")]


def _refuser_parametres_incompatibles_avec_apres_seq(parametres) -> None:
    """Avec apres_seq l'ordre est toujours croissant par rang : tri, sens et offset sont refuses (422), jamais ignores."""
    if "apres_seq" in parametres:
        for nom in ("tri", "sens", "offset"):
            if nom in parametres:
                raise HTTPException(422, f"apres_seq est incompatible avec {nom} : l'ordre est croissant par rang de chaine")


@router.get("/audit", response_model=revues_api.JournalOut,
            summary="Lire le journal d'audit et tracer la lecture (portee globale)",
            description=("Informatique. Sans adresse IP ni detail (texte libre), qui restent a l'ecran Journal ; pas de filtre "
                         "par compte dans l'adresse. Tout pseudonyme de compte demandeur (dem-<id>) est masque en valeur fixe "
                         "non correlable 'demandeur' dans actor, target et lors du tri tri=actor (sans reveler d'ordre "
                         "relatif). action filtre sur le debut de l'action. Lecture incrementale : avec apres_seq (rang de chaine), "
                         "les entrees de rang superieur sont rendues par rang croissant (tri, sens et offset sont alors refuses), "
                         "avec chaine_seq et chaine_empreinte, dernier_seq pour continuer et a_suite ; dedoublonner sur chaine_seq. "
                         "Sans filtre action, la premiere entree rendue doit avoir le rang apres_seq + 1 : un rang superieur "
                         "signale un trou (purge RGPD du journal ou perte), que le collecteur doit signaler. "
                         "Chaque lecture est tracee."),
            responses=_erreurs({403: LECTURE_PARAMETRAGE, 503: LECTURE_503}), openapi_extra=_droit("audit_lecture"))
def journal_audit_v1(request: Request,
                     action: str | None = Query(None, max_length=80, description="Debut de l'action, par exemple api_"),
                     confirmees: bool = Query(False, description="Seulement les ecritures validees par une personne (0c)"),
                     limit: LimiteLecture = 200, offset: DecalageLecture = 0,
                     tri: Literal["id", "ts", "actor", "action", "status"] = "id", sens: Literal["asc", "desc"] = "desc",
                     apres_seq: RangApres = None,
                     auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
    auth.need("audit_lecture")
    _exiger_portee_globale(auth)
    if apres_seq is not None:
        _refuser_parametres_incompatibles_avec_apres_seq(request.query_params)
        total, lignes, a_suite = audit_log.lire_journal_apres(session, apres_seq=apres_seq, action=action,
                                                              confirmees=confirmees, limit=limit)
        entrees = [revues_regles.entree_journal(ligne) for ligne in lignes]
        reponse = {"total": total, "entrees": entrees, "a_suite": a_suite,
                   "dernier_seq": entrees[-1]["chaine_seq"] if entrees else None}
        _auditer_lecture(auth, "api_journal_audit_lu")
        return reponse
    total, lignes = audit_log.lire_journal(session, actor=None, action=action, confirme_par=None, confirmees=confirmees,
                                           limit=limit, offset=offset, tri=tri, sens=sens, masquer_demandeurs=True)
    reponse = {"total": total, "entrees": [revues_regles.entree_journal(ligne) for ligne in lignes]}
    _auditer_lecture(auth, "api_journal_audit_lu")
    return reponse


@router.get("/audit/integrite", response_model=revues_api.IntegriteAuditOut,
            summary="Verifier l'integrite de la chaine du journal d'audit (portee globale)",
            description=("Informatique. Controle la chaine HMAC-SHA-256 et les ancres de purge RGPD sans exposer "
                         "aucune donnee personnelle (compteurs, etat global, identifiant de la premiere rupture et "
                         "compteurs de l'export SIEM). Chaque verification est tracee."),
            responses=_erreurs({403: LECTURE_PARAMETRAGE}), openapi_extra=_droit("audit_lecture"))
def journal_audit_integrite_v1(auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
    auth.need("audit_lecture")
    _exiger_portee_globale(auth)
    audit_attente.borner(session)   # le rapport compte la file : verrouillee, il est refuse au lieu d'etre attendu
    try:
        rapport = audit_log.integrite_audit(session)
    except DBAPIError as exc:
        if getattr(exc.orig, "pgcode", None) != audit_attente.VERROU_REFUSE:
            raise   # une panne reste une panne : l'outil de diagnostic ne la deguise pas en journal occupe
        raise JournalOccupe(LECTURE_NON_TRACEE) from None
    # exception assumee (lectures_regles.py) : le rapport sert justement quand le journal va mal
    _auditer_lecture(auth, "api_journal_audit_integrite_lue", perte_admise=True)
    return rapport


@router.get("/revues", response_model=list[revues_api.RevueResumeOut],
            summary="Lister les revues d'acces du perimetre avec leurs compteurs",
            description="Compteurs limites aux lignes du perimetre, sans le compte qui a lance ou cloture la revue.",
            responses=_erreurs({403: DROIT_INSUFFISANT}), openapi_extra=_droit("revues_lecture"))
def revues_v1(auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
    auth.need("revues_lecture")
    return [revues_regles.revue(r) for r in revues_ui.lister_revues(session, auth.scope)]


@router.get("/revues/acces", response_model=revues_api.RapportAccesOut, response_model_exclude_unset=True,
            summary="Lire le rapport des acces applicatifs du perimetre et tracer la lecture",
            description=("Qui a acces a quoi, pagine (count = total correspondant aux filtres), sans precision ni compte qui a "
                         "attribue l'acces. Service du salarie visible pour les assistants informatique et RH. "
                         "Export CSV ou Excel a l'ecran seulement."),
            responses=_erreurs({403: DROIT_INSUFFISANT, 404: INTROUVABLE, 503: LECTURE_503}), openapi_extra=_droit("revues_acces_lecture"))
def revues_acces_v1(entite_id: IdEntiteLecture = None, application_id: IdEntiteLecture = None,
                    limit: LimiteLecture = 200, offset: DecalageLecture = 0,
                    auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
    auth.need("revues_acces_lecture")
    total, lignes = revues_ui.lire_acces(session, auth.scope, _profil(auth, "lecture"), entite_id, application_id,
                                         limit=limit, offset=offset)
    reponse = {"date": jour_local(), "count": total, "rows": [revues_regles.acces(ligne) for ligne in lignes]}
    _auditer_lecture(auth, "api_revue_acces_lu", f"entites/{entite_id}" if entite_id is not None else None)
    return reponse


@router.get("/revues/anomalies", response_model=revues_api.AnomaliesOut,
            summary="Lister les acces actifs qui posent probleme dans le perimetre et tracer la lecture",
            description="Salarie sorti, date de sortie depassee ou application desactivee.",
            responses=_erreurs({403: DROIT_INSUFFISANT, 503: LECTURE_503}), openapi_extra=_droit("revues_acces_lecture"))
def revues_anomalies_v1(auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
    auth.need("revues_acces_lecture")
    lignes = revue_acces.anomalies(session, auth.scope)
    reponse = {"count": len(lignes), "anomalies": lignes}
    _auditer_lecture(auth, "api_revue_anomalies_lues")
    return reponse


@router.get("/revues/periodique", response_model=revues_api.SituationPeriodiqueOut,
            summary="Lire la situation de la revue periodique des acces",
            description="Periode, derniere revue complete, echeance et echeances des applications visibles. Aucune donnee personnelle.",
            responses=_erreurs({403: DROIT_INSUFFISANT}), openapi_extra=_droit("revues_lecture"))
def revue_periodique_v1(auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
    auth.need("revues_lecture")
    return revue_acces.situation_periodique(session, scope=auth.scope)


@router.get("/revues/retraits", response_model=list[revues_api.RetraitOut],
            summary="Lister les retraits d'acces a faire dans les applications et tracer la lecture",
            description="Informatique. Lignes des revues cloturees du perimetre decidees a retirer, sans commentaire du reviseur.",
            responses=_erreurs({403: DROIT_INSUFFISANT, 503: LECTURE_503}), openapi_extra=_droit("revues_retraits_lecture"))
def revues_retraits_v1(auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
    auth.need("revues_retraits_lecture")
    lignes = revue_acces.retraits(session, auth.scope)
    reponse = [revues_regles.retrait(ligne) for ligne in lignes]
    _auditer_lecture(auth, "api_revue_retraits_lus")
    return reponse


@router.get("/revues/{revue_id}", response_model=revues_api.RevueDetailOut,
            summary="Lire une revue d'acces et ses compteurs du perimetre",
            responses=_erreurs({403: DROIT_INSUFFISANT, 404: INTROUVABLE}), openapi_extra=_droit("revues_lecture"))
def revue_v1(revue_id: int = Path(ge=1, le=2_147_483_647), auth: ApiAuth = Depends(api_auth),
             session: Session = Depends(get_session)):
    auth.need("revues_lecture")
    r, compteurs = revues_ui.revue_visible(session, auth.scope, revue_id)
    return {"id": r.id, "titre": r.titre, "statut": r.statut, "cree_le": r.cree_le, "echeance": r.echeance,
            "cloture_le": r.cloture_le, "perimetre": revue_acces.perimetre_public(r.perimetre), "rapport": bool(r.rapport_ref),
            "empreinte": r.rapport_empreinte, **compteurs}


@router.post(revues_regles.RECHERCHE_LIGNES_V1.removeprefix("/v1"), response_model=revues_api.LignesRevueOut,
             summary="Rechercher les lignes d'une revue d'acces du perimetre et tracer la lecture",
             description=("Lecture sans confirmation. Terme q dans le corps (nom, prenom, matricule ou application). "
                          "Sans precision, commentaire ni compte du reviseur."),
             responses=_erreurs({403: DROIT_INSUFFISANT, 404: INTROUVABLE, 503: LECTURE_503}), openapi_extra=_droit("revues_lecture"))
def revue_lignes_v1(data: revues_ui.RechercheLignesIn, revue_id: int = Path(ge=1, le=2_147_483_647),
                    auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
    auth.need("revues_lecture")
    revues_ui.revue_visible(session, auth.scope, revue_id)
    total, lignes = revues_ui.chercher_lignes(session, auth.scope, revue_id, data)
    reponse = {"total": total, "lignes": [revues_regles.ligne_revue(ligne, revues_ui.libelle_salarie(u)) for ligne, u in lignes]}
    _auditer_lecture(auth, "api_revue_lignes_lues", f"revues/{revue_id}")
    return reponse


@router.get("/parametres/revue-acces", response_model=revues_api.ReglageRevueOut,
            summary="Lire le reglage de la periode de la revue des acces (portee globale)",
            description="Informatique. Historique des changements sans le compte qui les a faits.",
            responses=_erreurs({403: LECTURE_PARAMETRAGE}), openapi_extra=_droit("revues_periode_lecture"))
def reglage_revue_v1(auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
    auth.need("revues_periode_lecture")
    _exiger_portee_globale(auth)
    return revues_regles.reglage(revue_periode_ui.vue_reglage(session))


@router.get("/parametres/revue-acces/applications/{application_id}", response_model=revues_api.ReglageApplicationOut,
            summary="Lire la periode de revue propre a une application (portee globale)",
            responses=_erreurs({403: LECTURE_PARAMETRAGE, 404: INTROUVABLE}), openapi_extra=_droit("revues_periode_lecture"))
def reglage_revue_application_v1(application_id: int = Path(ge=1, le=2_147_483_647), auth: ApiAuth = Depends(api_auth),
                                 session: Session = Depends(get_session)):
    auth.need("revues_periode_lecture")
    _exiger_portee_globale(auth)
    return revue_periode_ui.vue_application(session, application_id)


# --- Rapport de revue et lectures RGPD (lot 1f, partie 2) ---
# Memes fonctions que l'ecran (routers/revues.py, routers/rgpd.py), puis minimisation (audit_revues_regles). Toutes tracees,
# avec des identifiants techniques seulement. Aucune ecriture : la previsualisation de purge ne fait que compter.


def _verifier_rapport_scelle(r, session: Session, auth: ApiAuth) -> None:
    """Integrite du PDF scelle, sans rien divulguer : une revue non cloturee recoit le meme 404 qu'une revue inconnue ou
    hors perimetre, et une panne de stockage un 503 sans le detail du moteur (chemin, serveur, code de retour)."""
    if not r.rapport_ref:
        raise HTTPException(404, "Revue introuvable")
    try:
        revues_ui.rapport_verifie(r, session, auth.actor, _pour(auth).removeprefix(", ") or None)
    except HTTPException as exc:
        if exc.status_code == 503:
            raise HTTPException(503, "Rapport momentanément indisponible") from None
        raise


@router.get("/revues/{revue_id}/rapport", response_model=revues_api.RapportRevueOut,
            summary="Lire le rapport d'une revue cloturee, verifie contre l'empreinte du PDF scelle, et tracer la lecture",
            description=("Informatique. Lignes du perimetre, paginees, designees par matricule comme le PDF, sans nom, "
                         "commentaire ni compte du reviseur. Le PDF scelle reste a l'ecran. 404 avant la cloture."),
            responses=_erreurs({403: DROIT_INSUFFISANT, 404: INTROUVABLE,
                                409: "Le rapport stocke ne correspond plus a son empreinte (document altere)",
                                503: ("Service momentanement surcharge (connexions a la base occupees) : reessayez apres le delai "
                                      "Retry-After ; ou stockage du rapport indisponible (sans Retry-After), reessayez plus tard, ou lecture impossible a tracer")}),
            openapi_extra=_droit("revues_rapport_lecture"))
def rapport_revue_v1(revue_id: int = Path(ge=1, le=2_147_483_647), limit: LimiteLecture = 200,
                     offset: DecalageLecture = 0, auth: ApiAuth = Depends(api_auth),
                     session: Session = Depends(get_session)):
    auth.need("revues_rapport_lecture")
    r, _ = revues_ui.revue_visible(session, auth.scope, revue_id)
    _verifier_rapport_scelle(r, session, auth)
    total, lignes = revues_ui.chercher_lignes(session, auth.scope, revue_id,
                                              revues_ui.RechercheLignesIn(limit=limit, offset=offset))
    reponse = {"id": r.id, "titre": r.titre, "cloture_le": r.cloture_le, "empreinte": r.rapport_empreinte,
               "integrite": "verifiee", "total": total,
               "lignes": [revues_regles.ligne_rapport(ligne) for ligne, _ in lignes]}
    _auditer_lecture(auth, "api_revue_rapport_lu", f"revues/{revue_id}")
    return reponse


@router.get("/rgpd/retention", response_model=revues_api.ConservationOut,
            summary="Lire les durees de conservation RGPD (portee globale)",
            description="Informatique. Durees en mois et delai de grace en jours ; 0 pour le journal d'audit = illimitee.",
            responses=_erreurs({403: LECTURE_PARAMETRAGE, 503: LECTURE_503}), openapi_extra=_droit("rgpd_lecture"))
def rgpd_retention_v1(auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
    auth.need("rgpd_lecture")
    _exiger_portee_globale(auth)
    reponse = rgpd_ui.reglages(session)
    _auditer_lecture(auth, "api_rgpd_retention_lue")
    return reponse


@router.get("/rgpd/etat", response_model=revues_api.EtatRgpdOut,
            summary="Lire l'etat de la purge RGPD : reglages et compteurs (portee globale)",
            description="Informatique. Comptes seulement, aucune donnee nominative.",
            responses=_erreurs({403: LECTURE_PARAMETRAGE, 503: LECTURE_503}), openapi_extra=_droit("rgpd_lecture"))
def rgpd_etat_v1(auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
    auth.need("rgpd_lecture")
    _exiger_portee_globale(auth)
    reponse = rgpd_ui.etat_purge(session)
    _auditer_lecture(auth, "api_rgpd_etat_lu")
    return reponse


@router.get("/rgpd/purge-audit/etat", response_model=revues_api.EtatPurgeAuditOut,
            summary="Lire l'etat de la purge du journal d'audit : derniere execution et prochaine echeance",
            description=("Informatique, portee globale, lecture tracee. Derniere execution (date, manuelle ou planifiee, "
                         "lignes purgees, issue et motif d'arret) et prochaine execution prevue ; aucune donnee personnelle. "
                         "Droit insuffisant ou portee limitee : 404 neutre."),
            responses=_erreurs({404: INTROUVABLE, 503: LECTURE_503}), openapi_extra=_droit("rgpd_lecture"))
def rgpd_purge_audit_etat_v1(auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
    if not auth.has("rgpd_lecture") or not auth.scope.globale:
        raise HTTPException(404, "Not Found")
    reponse = rgpd_ui.etat_purge_audit(session)
    _auditer_lecture(auth, "api_rgpd_purge_audit_etat_lu")
    return reponse


@router.get("/rgpd/purge-preview", response_model=revues_api.ApercuPurgeOut,
            summary="Previsualiser la purge RGPD sans rien purger : reglages et comptes par categorie (portee globale)",
            description=("Informatique. Lecture pure, sans aucun effet. Comptes de salaries, de tickets clos, de tickets "
                         "statistiques et d'entrees du journal a purger ; jamais de nom, matricule ni reference."),
            responses=_erreurs({403: LECTURE_PARAMETRAGE, 503: LECTURE_503}), openapi_extra=_droit("rgpd_lecture"))
def rgpd_apercu_purge_v1(auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
    auth.need("rgpd_lecture")
    _exiger_portee_globale(auth)
    reponse = revues_regles.apercu_purge(rgpd_ui.apercu_purge(session))
    _auditer_lecture(auth, "api_rgpd_apercu_purge_lu")
    return reponse


@router.get("/rgpd/documents", response_model=revues_api.DocumentsPurgeOut,
            summary="Lister les documents de salaries purges en attente de suppression (portee globale)",
            description=("Informatique. Statut, moteur, echeance et empreinte, pagines ; sans la reference de stockage, dont le "
                         "nom de fichier contient le nom du salarie (elle reste a l'ecran RGPD)."),
            responses=_erreurs({403: LECTURE_PARAMETRAGE, 503: LECTURE_503}), openapi_extra=_droit("rgpd_lecture"))
def rgpd_documents_v1(limit: LimiteLecture = 200, offset: DecalageLecture = 0, auth: ApiAuth = Depends(api_auth),
                      session: Session = Depends(get_session)):
    auth.need("rgpd_lecture")
    _exiger_portee_globale(auth)
    vue = rgpd_ui.lister_documents(session, limit=limit, offset=offset)
    reponse = {"aujourdhui": vue["aujourdhui"], "total": vue["total"],
               "documents": [revues_regles.document(doc) for doc in vue["documents"]]}
    _auditer_lecture(auth, "api_rgpd_documents_lus")
    return reponse


# --- Exploitation en lecture (lot 1h, partie 1) ---
# Memes fonctions que les ecrans Parametrage, Stockage, E-mails, Sauvegardes et A propos, puis minimisation
# (exploitation_regles) : ni secret, ni adresse, ni chemin, ni message d'erreur libre. Informatique, portee globale,
# lectures tracees avant l'envoi. Aucune action (test, envoi, sauvegarde, mise a jour) ni ecriture.

@router.get("/parametres/etat", response_model=exploitation_api.EtatParametresOut,
            summary="Lire l'etat du certificat de scellement, de la chaine et des limites (portee globale)",
            description=("Informatique. Validite et empreinte du certificat, sans sujet ni emetteurs ; certificat_etat absent "
                         "(certificat null) tant qu'aucun certificat n'existe : la lecture n'en cree jamais. Autorite de temps "
                         "configuree ou non, sans son adresse. Horloge du serveur : etat du controle de derive SNTP (facultatif), ecart, "
                         "seuil et date de la derniere mesure, sans nom ni adresse de serveur."),
            responses=_erreurs({403: LECTURE_PARAMETRAGE, 503: LECTURE_503}), openapi_extra=_droit("exploitation_lecture"))
def etat_parametres_v1(auth: ApiAuth = Depends(api_auth)):
    auth.need("exploitation_lecture")
    _exiger_portee_globale(auth)
    reponse = exploitation_regles.etat_parametres(parametres_ui.etat_scellement())
    _auditer_lecture(auth, "api_etat_certificat_lu")
    return reponse


@router.get("/stockage/etat", response_model=exploitation_api.StockageOut,
            summary="Lire l'etat du stockage des documents et des pieces jointes (portee globale)",
            description="Informatique. Moteurs et comptes, sans reglages de connexion (site, partage, chemin).",
            responses=_erreurs({403: LECTURE_PARAMETRAGE, 503: LECTURE_503}), openapi_extra=_droit("exploitation_lecture"))
def etat_stockage_v1(auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
    auth.need("exploitation_lecture")
    _exiger_portee_globale(auth)
    reponse = exploitation_regles.stockage(storage_ui.status(session))
    _auditer_lecture(auth, "api_etat_stockage_lu")
    return reponse


@router.get("/sauvegardes/etat", response_model=exploitation_api.SauvegardeOut,
            summary="Lire l'etat de la derniere sauvegarde (portee globale)",
            description="Informatique. Dates, taille, conservation et alerte, sans nom de fichier, destination ni message d'erreur.",
            responses=_erreurs({403: LECTURE_PARAMETRAGE, 503: LECTURE_503}), openapi_extra=_droit("exploitation_lecture"))
def etat_sauvegarde_v1(auth: ApiAuth = Depends(api_auth)):
    auth.need("exploitation_lecture")
    _exiger_portee_globale(auth)
    reponse = exploitation_regles.sauvegarde(backup_ui.status())
    _auditer_lecture(auth, "api_etat_sauvegarde_lu")
    return reponse


@router.get("/emails/config", response_model=exploitation_api.ConfigEmailsOut,
            summary="Lire les reglages des e-mails et des rappels (portee globale)",
            description=("Informatique. Sans serveur, compte, expediteur ni adresse de liste ; mot de passe et lien publics "
                         "seulement signales comme definis ; derniere erreur seulement signalee (elle peut citer une adresse)."),
            responses=_erreurs({403: LECTURE_PARAMETRAGE, 503: LECTURE_503}), openapi_extra=_droit("emails_lecture"))
def config_emails_v1(auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
    auth.need("emails_lecture")
    _exiger_portee_globale(auth)
    reponse = exploitation_regles.config_emails(mail_ui.vue_config(session))
    _auditer_lecture(auth, "api_config_emails_lue")
    return reponse


@router.get("/emails/apercu", response_model=exploitation_api.ApercuEmailsOut,
            summary="Compter ce que le prochain cycle de rappels enverrait, sans rien envoyer (portee globale)",
            description="Informatique. Nombres de destinataires et d'elements par type de rappel, jamais les adresses.",
            responses=_erreurs({403: LECTURE_PARAMETRAGE, 503: LECTURE_503}), openapi_extra=_droit("emails_lecture"))
def apercu_emails_v1(auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
    auth.need("emails_lecture")
    _exiger_portee_globale(auth)
    reponse = exploitation_regles.apercu_emails(mail_ui.preview(session))
    _auditer_lecture(auth, "api_apercu_emails_lu")
    return reponse


@router.get("/apropos", response_model=exploitation_api.AProposOut,
            summary="Lire la version de Kikan, sa licence et ses liens (portee globale)",
            description="Informatique. Sans version de Python ni des composants.",
            responses=_erreurs({403: LECTURE_PARAMETRAGE, 503: LECTURE_503}), openapi_extra=_droit("exploitation_lecture"))
def apropos_v1(auth: ApiAuth = Depends(api_auth)):
    auth.need("exploitation_lecture")
    _exiger_portee_globale(auth)
    reponse = exploitation_regles.apropos(apropos_ui.a_propos())
    _auditer_lecture(auth, "api_apropos_lu")
    return reponse


@router.get("/apropos/mise-a-jour", response_model=exploitation_api.MiseAJourOut,
            summary="Lire l'etat en cache de la verification de mise a jour (portee globale)",
            description=("Informatique. Lecture du cache seul : aucune requete sortante n'est declenchee par l'API. "
                         "Si le cache est vide ou perime, renvoie etat='inconnu' sans appel reseau ; si la verification "
                         "est desactivee, renvoie etat='desactive'. Aucune mise a jour n'est lancee."),
            responses=_erreurs({403: LECTURE_PARAMETRAGE, 503: LECTURE_503}), openapi_extra=_droit("exploitation_lecture"))
def mise_a_jour_v1(auth: ApiAuth = Depends(api_auth)):
    auth.need("exploitation_lecture")
    _exiger_portee_globale(auth)
    reponse = apropos_ui.lire_mise_a_jour_cache()
    _auditer_lecture(auth, "api_mise_a_jour_lue")
    return reponse


# --- Import et connecteurs en lecture (lot 1g, partie 1) ---
# Memes fonctions que les ecrans Import, GLPI, Annuaire LDAP et Connexion Microsoft 365, puis minimisation
# (connecteurs_regles). Aucune de ces routes ne joint LDAP, GLPI ni Microsoft 365, ni ne resout un nom. Informatique ;
# portee globale sauf pour la description des fichiers d'import (statique) ; lectures tracees sans detail.

def _lecture_connecteur(auth: ApiAuth, action: str, cible: str | None = None) -> None:
    """Apres auth.need dans la route : portee globale exigee, puis lecture tracee (sans donnee personnelle ni secret :
    attente bornee, 2 s par lecture, davantage si plusieurs lectures attendent ensemble, et entree comptee perdue si
    journal et file sont indisponibles)."""
    _exiger_portee_globale(auth)
    audit_lecture(auth.actor, action, target=cible, detail=_pour(auth).removeprefix(", ") or None, perte_admise=True)


@router.get("/import/specs", response_model=list[connecteurs_api.SpecImportOut],
            summary="Decrire les fichiers d'import CSV : ordre conseille, colonnes, aide et exemples fictifs",
            description="Informatique. Decrit les colonnes et exemples ; les fichiers prets a remplir sont sur GET /v1/import/modeles/{kind}.",
            responses=_erreurs({403: DROIT_INSUFFISANT}), openapi_extra=_droit("import_lecture"))
def import_specs_v1(auth: ApiAuth = Depends(api_auth)):
    auth.need("import_lecture")
    return import_ui.import_specs()


@router.get("/import/modeles/{kind}", response_class=Response,
            summary="Telecharger le modele CSV ou Excel pret a remplir pour un type d'import",
            description="Informatique (droit import_lecture). Memes colonnes et exemples fictifs que GET /v1/import/specs.",
            responses={200: {"content": {"text/csv; charset=utf-8": {"schema": {"type": "string", "format": "binary"}},
                                         "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": {
                                             "schema": {"type": "string", "format": "binary"}}},
                             "description": "Fichier modele CSV ou Excel"},
                       **_erreurs({403: DROIT_INSUFFISANT, 404: "Type d'import inconnu"})},
            openapi_extra=_droit("import_lecture"))
def import_modele_v1(kind: str, format: Literal["csv", "xlsx"] = Query("csv"),
                     auth: ApiAuth = Depends(api_auth)):
    auth.need("import_lecture")
    return import_ui.import_template(kind, format=format)


@router.get("/import/lots", response_model=list[connecteurs_api.LotImportOut],
            summary="Lister les derniers imports reels (portee globale)",
            description="Informatique. Sans le compte qui a importe ni celui qui a annule.",
            responses=_erreurs({403: LECTURE_PARAMETRAGE}), openapi_extra=_droit("import_lecture"))
def import_lots_v1(limit: int = Query(30, ge=1, le=200), auth: ApiAuth = Depends(api_auth),
                   session: Session = Depends(get_session)):
    auth.need("import_lecture")
    _lecture_connecteur(auth, "api_imports_lus")
    return [connecteurs_regles.lot_import(lot) for lot in import_ui.list_lots(limit, session)]


@router.get("/import/lots/{lot_id}/annulation", response_model=connecteurs_api.AnnulationImportOut,
            summary="Simuler l'annulation d'un import, sans rien supprimer (portee globale)",
            description="Informatique. Comptes de ce qui serait supprime et motifs de blocage, sans aucune ecriture.",
            responses=_erreurs({403: LECTURE_PARAMETRAGE, 404: INTROUVABLE, 503: LECTURE_503}), openapi_extra=_droit("import_lecture"))
def import_annulation_v1(lot_id: int = Path(ge=1, le=2_147_483_647), auth: ApiAuth = Depends(api_auth),
                         session: Session = Depends(get_session)):
    auth.need("import_lecture")
    _exiger_portee_globale(auth)
    plan = import_ui.simulate_undo(lot_id, session, auth.scope)
    _auditer_lecture(auth, "api_import_annulation_simulee", f"lot/{lot_id}")
    return plan


@router.get("/sso/etat", response_model=connecteurs_api.EtatSsoOut,
            summary="Lire l'etat de la connexion Microsoft 365 (portee globale)",
            description=("Informatique. Sans tenant, client, adresses ni compte qui a fait le dernier test ; secret seulement "
                         "signale comme present. Aucun appel a Microsoft."),
            responses=_erreurs({403: LECTURE_PARAMETRAGE}), openapi_extra=_droit("connecteurs_lecture"))
def sso_etat_v1(auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
    auth.need("connecteurs_lecture")
    _lecture_connecteur(auth, "api_etat_sso_lu")
    return connecteurs_regles.etat_sso(sso_svc.config_summary(), sso_policy.read(session), sso_policy.breakglass_count(session),
                                       sso_policy.secret_expiry_warning(session), sso_policy.TEST_VALIDITY_SEC)


@router.get("/glpi/config", response_model=connecteurs_api.ConfigGlpiOut,
            summary="Lire les reglages du connecteur GLPI (portee globale)",
            description=("Informatique. Sans l'adresse du serveur ; jetons seulement signales comme definis. Aucune "
                         "connexion ni resolution DNS : configure dit seulement que les reglages sont complets."),
            responses=_erreurs({403: LECTURE_PARAMETRAGE}), openapi_extra=_droit("connecteurs_lecture"))
def glpi_config_v1(auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
    auth.need("connecteurs_lecture")
    _lecture_connecteur(auth, "api_config_glpi_lue")
    return connecteurs_regles.config_glpi(glpi_ui.vue_config(session, verifier_adresse=False))


@router.get("/glpi/historique", response_model=list[connecteurs_api.PassageGlpiOut],
            summary="Lister les 50 dernieres synchronisations GLPI (portee globale)",
            description="Informatique. Comptes par resultat, sans le compte qui a lance ni le texte de l'erreur.",
            responses=_erreurs({403: LECTURE_PARAMETRAGE}), openapi_extra=_droit("connecteurs_lecture"))
def glpi_historique_v1(auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
    auth.need("connecteurs_lecture")
    _lecture_connecteur(auth, "api_historique_glpi_lu")
    return [connecteurs_regles.passage_glpi(passage) for passage in glpi_ui.history(session)]


@router.get("/ldap/etat", response_model=connecteurs_api.EtatLdapOut,
            summary="Lire l'etat de l'annuaire LDAP (portee globale)",
            description=("Informatique. Sans serveurs, base, DN de service, mot de passe, chemin du certificat ni DN du "
                         "groupe. Aucune connexion a l'annuaire."),
            responses=_erreurs({403: LECTURE_PARAMETRAGE}), openapi_extra=_droit("connecteurs_lecture"))
def ldap_etat_v1(auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
    auth.need("connecteurs_lecture")
    _lecture_connecteur(auth, "api_etat_ldap_lu")
    return connecteurs_regles.etat_ldap(ldap_ui.get_ldap_state(session))


@router.get("/webhooks/etat", response_model=connecteurs_api.EtatWebhooksOut,
            summary="Lire l'etat de l'envoi des evenements sortants (portee globale)",
            description=("Informatique. Compteurs depuis le demarrage, jamais l'hote, l'URL, son chemin ni le secret ; "
                         "destination et secret seulement signales comme definis. Aucun envoi."),
            responses=_erreurs({403: LECTURE_PARAMETRAGE}), openapi_extra=_droit("connecteurs_lecture"))
def webhooks_etat_v1(auth: ApiAuth = Depends(api_auth)):
    auth.need("connecteurs_lecture")
    _lecture_connecteur(auth, "api_etat_webhooks_lu")
    return connecteurs_regles.etat_webhooks(webhooks_ui.etat_expediteur())


# --- Actions d'exploitation sous confirmation prouvee (lot 1h, partie 2) ---
# Jeton assistant seulement, delegue par un compte informatique de portee globale : ?dry_run=true decrit l'action sans
# aucun effet et ouvre une confirmation ; Kikan agit au clic, apres avoir relu la situation sous verrou (409 sinon).
# Un jeton outil recoit 403, meme en simulation. Jamais de serveur, de chemin, d'adresse ni de texte d'erreur.
ACTION_EXPLOITATION = (ECRITURE_REFUSEE + " ; ou jeton outil, role autre qu'informatique, ou portee limitee")
ACTION_REFUSEE_409 = ("Rien a faire ou action impossible en l'etat (e-mails non configures, compte sans adresse e-mail, "
                      "reglage refuse)")


class ActionExploitationOut(BaseModel):
    simulation: bool
    resultat: str = Field(description="modifie : une confirmation est ouverte ; inchange : rien a faire, aucune confirmation")
    operation: str
    apercu: dict[str, int | str | bool | None] = Field(
        description="Contenu de la carte, minimise : moteur et comptes en attente, reglages des rappels, options et nombre de destinataires du cycle")
    confirmation: ConfirmationProposeeOut | None = None


class ReglagesRappelsIn(BaseModel):
    """Reglages des rappels et du rapport ; un champ absent reste inchange. Serveur, compte, adresses et verification du
    certificat restent a l'ecran."""
    model_config = ConfigDict(extra="forbid")
    actif: bool | None = None
    heure: int | None = Field(default=None, ge=0, le=23)
    renouv: bool | None = None
    renouv_jours: int | None = Field(default=None, ge=1, le=730)
    relance_renouv_jours: StrictInt | None = Field(default=None, ge=1, le=180)
    depart: bool | None = None
    depart_jours: int | None = Field(default=None, ge=1, le=90)
    relance_jours: StrictInt | None = Field(default=None, ge=1, le=30)
    securite_dpo_heures: StrictInt | None = Field(default=None, ge=1, le=12)
    nonrestit: bool | None = None
    nonrestit_sem: int | None = Field(default=None, ge=1, le=12)
    purge: bool | None = None
    purge_sem: int | None = Field(default=None, ge=1, le=12)
    revue: bool | None = None
    besoins: bool | None = None
    besoins_jours: int | None = Field(default=None, ge=1, le=90)
    rapport: bool | None = None
    rapport_jour: int | None = Field(default=None, ge=1, le=28)
    rapport_pj: Literal["aucune", "xlsx", "pdf"] | None = None

    @model_validator(mode="after")
    def _relances_non_nulles(self) -> "ReglagesRappelsIn":
        for champ in ("relance_renouv_jours", "relance_jours", "securite_dpo_heures"):
            if champ in self.model_fields_set and getattr(self, champ) is None:
                raise ValueError(f"{champ} doit être un entier valide")
        return self


class CycleEmailsIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    rappels: bool = True
    rapport: bool = False


def _preparer_action(request: Request, session: Session, auth: ApiAuth, genre: str, item: dict, dry_run: bool) -> dict:
    """Apres auth.need dans la route : assistant seulement, simulation, puis confirmation a valider dans Kikan."""
    if not auth.assistant:
        raise HTTPException(403, ACTION_EXPLOITATION)
    _refuser_assistant_hors_simulation(auth, dry_run)
    _exiger_portee_globale(auth)
    profil = _profil(auth, parametrage_regles.PROFIL_OUTIL)
    try:
        if genre in connecteurs_regles_actions.GENRES:
            prep = connecteurs_actions.preparer(session, genre, item, auth.scope, profil=profil, account=auth.account,
                                                acteur=auth.actor)
        else:
            prep = exploitation_actions.preparer(session, genre, item, auth.scope, profil=profil, account=auth.account)
    except arrivees.Refus as exc:
        session.rollback()
        raise HTTPException(exc.code, exc.message, headers=exc.headers) from exc
    session.rollback()   # la simulation n'ecrit rien
    audit(auth.actor, f"api_{genre}_simulation", target=regles.cible_de(genre, prep["contenu"]), ip=client_ip(request),
          detail=_pour(auth).removeprefix(", ") or None)
    reponse = {"simulation": True, "resultat": prep["resultat"], "operation": regles.operation_de(genre, prep["resultat"]),
               "apercu": prep.get("apercu", prep["contenu"])}
    if prep["resultat"] in resultats.ECRITS:
        reponse["confirmation"] = _proposer(session, auth, genre, prep["contenu"], prep["resultat"], prep["id"], prep["etat"])
    return reponse


@router.post("/stockage/test", response_model=ActionExploitationOut, response_model_exclude_unset=True,
             summary="Tester le stockage des documents (ecrire, relire et supprimer un fichier de test), apres validation",
             description="Jeton assistant, ?dry_run=true puis validation humaine. Aucun effet avant le clic.",
             responses=_erreurs({403: ACTION_EXPLOITATION, 429: TROP_EN_ATTENTE}), openapi_extra=_droit("exploitation_action"))
def tester_stockage_v1(request: Request, dry_run: bool = False, auth: ApiAuth = Depends(api_auth),
                       session: Session = Depends(get_session)):
    auth.need("exploitation_action")
    return _preparer_action(request, session, auth, actions_regles.STOCKAGE_TEST, {}, dry_run)


@router.post("/parametres/horodatage/essai", response_model=ActionExploitationOut, response_model_exclude_unset=True,
             summary="Tester l'autorite de temps (horodater une empreinte aleatoire), apres validation",
             description=("Jeton assistant, ?dry_run=true (409 sans autorite configuree) puis validation humaine. Aucun effet avant le clic ; l'essai part apres, en tache de fond. Aucun document "
                          "n'est envoye : une empreinte aleatoire est horodatee ; l'adresse de l'autorite n'est jamais rendue."),
             responses=_erreurs({403: ACTION_EXPLOITATION, 409: "Simulation : aucune autorite de temps configuree (rien a tester)",
                                 429: TROP_EN_ATTENTE}), openapi_extra=_droit("exploitation_action"))
def tester_horodatage_v1(request: Request, dry_run: bool = False, auth: ApiAuth = Depends(api_auth),
                         session: Session = Depends(get_session)):
    auth.need("exploitation_action")
    return _preparer_action(request, session, auth, actions_regles.HORODATAGE_TEST, {}, dry_run)


@router.post("/stockage/pieces-jointes/test", response_model=ActionExploitationOut, response_model_exclude_unset=True,
             summary="Tester le stockage des pieces jointes, apres validation",
             description="Jeton assistant, ?dry_run=true puis validation humaine. Aucun effet avant le clic.",
             responses=_erreurs({403: ACTION_EXPLOITATION, 429: TROP_EN_ATTENTE}), openapi_extra=_droit("exploitation_action"))
def tester_stockage_pj_v1(request: Request, dry_run: bool = False, auth: ApiAuth = Depends(api_auth),
                          session: Session = Depends(get_session)):
    auth.need("exploitation_action")
    return _preparer_action(request, session, auth, actions_regles.STOCKAGE_PJ_TEST, {}, dry_run)


@router.post("/stockage/sync", response_model=ActionExploitationOut, response_model_exclude_unset=True,
             summary="Deposer sur le stockage les documents et pieces jointes en attente, apres validation",
             description=("Jeton assistant, ?dry_run=true puis validation humaine. Le depot part apres le clic ; son bilan se "
                          "lit ensuite dans l'etat du stockage. inchange (sans confirmation) s'il n'y a rien a deposer."),
             responses=_erreurs({403: ACTION_EXPLOITATION, 429: TROP_EN_ATTENTE}), openapi_extra=_droit("exploitation_action"))
def deposer_stockage_v1(request: Request, dry_run: bool = False, auth: ApiAuth = Depends(api_auth),
                        session: Session = Depends(get_session)):
    auth.need("exploitation_action")
    return _preparer_action(request, session, auth, actions_regles.STOCKAGE_SYNC, {}, dry_run)


@router.post("/stockage/pieces-jointes/sync", response_model=ActionExploitationOut, response_model_exclude_unset=True,
             summary="Deposer sur le stockage les pieces jointes en attente, apres validation",
             description=("Jeton assistant, ?dry_run=true puis validation humaine. Le depot part apres le clic. inchange (sans "
                          "confirmation) s'il n'y a rien a deposer."),
             responses=_erreurs({403: ACTION_EXPLOITATION, 429: TROP_EN_ATTENTE}), openapi_extra=_droit("exploitation_action"))
def deposer_stockage_pj_v1(request: Request, dry_run: bool = False, auth: ApiAuth = Depends(api_auth),
                           session: Session = Depends(get_session)):
    auth.need("exploitation_action")
    return _preparer_action(request, session, auth, actions_regles.STOCKAGE_PJ_SYNC, {}, dry_run)


@router.put("/emails/config", response_model=ActionExploitationOut, response_model_exclude_unset=True,
            summary="Modifier les reglages des rappels et du rapport par e-mail, apres validation",
            description=("Jeton assistant, ?dry_run=true puis validation humaine. Seuls les champs envoyes changent. Le serveur, "
                         "le compte, les adresses et la verification du certificat ne se reglent qu'a l'ecran ; le mot de passe "
                         "n'est jamais manipule par Kikan."),
            responses=_erreurs({403: ACTION_EXPLOITATION, 409: ACTION_REFUSEE_409, 429: TROP_EN_ATTENTE}),
            openapi_extra=_droit("emails_action"))
def reglages_emails_v1(request: Request, data: ReglagesRappelsIn, dry_run: bool = False, auth: ApiAuth = Depends(api_auth),
                       session: Session = Depends(get_session)):
    auth.need("emails_action")
    return _preparer_action(request, session, auth, actions_regles.EMAILS_REGLAGES,
                            data.model_dump(exclude_none=True), dry_run)


@router.post("/emails/test", response_model=ActionExploitationOut, response_model_exclude_unset=True,
             summary="Envoyer un e-mail de test a l'adresse du compte qui valide, apres validation",
             description=("Jeton assistant, ?dry_run=true puis validation humaine. Aucune adresse n'est fournie par l'API : "
                          "l'e-mail part a l'adresse du compte de la personne qui valide la carte."),
             responses=_erreurs({403: ACTION_EXPLOITATION, 409: ACTION_REFUSEE_409, 429: TROP_EN_ATTENTE}),
             openapi_extra=_droit("emails_action"))
def test_emails_v1(request: Request, dry_run: bool = False, auth: ApiAuth = Depends(api_auth),
                   session: Session = Depends(get_session)):
    auth.need("emails_action")
    return _preparer_action(request, session, auth, actions_regles.EMAILS_TEST, {}, dry_run)


@router.post("/emails/executer", response_model=ActionExploitationOut, response_model_exclude_unset=True,
             summary="Lancer tout de suite un cycle d'envoi des rappels (et du rapport), apres validation",
             description=("Jeton assistant, ?dry_run=true puis validation humaine. La carte montre le nombre de destinataires, "
                          "jamais les adresses. Le cycle part apres le clic ; son bilan se lit dans les reglages des e-mails."),
             responses=_erreurs({403: ACTION_EXPLOITATION, 409: ACTION_REFUSEE_409, 429: TROP_EN_ATTENTE}),
             openapi_extra=_droit("emails_action"))
def cycle_emails_v1(request: Request, data: CycleEmailsIn, dry_run: bool = False, auth: ApiAuth = Depends(api_auth),
                    session: Session = Depends(get_session)):
    auth.need("emails_action")
    return _preparer_action(request, session, auth, actions_regles.EMAILS_CYCLE, data.model_dump(), dry_run)


# --- Import et connecteurs : actions sous confirmation prouvee (lot 1g, partie 2) ---
# Meme modele que les actions d'exploitation : jeton assistant delegue par l'informatique de portee globale, ?dry_run=true
# sans effet, carte, clic. Les reglages qui changent la connexion des personnes (annuaire LDAP, Microsoft 365) restent a
# l'ecran. Jamais de secret, de serveur, de DN, de tenant ni de texte d'erreur.
ApercuAction = dict[str, int | str | bool | list[int] | list[str] | None]


class ActionConnecteurOut(BaseModel):
    simulation: bool
    resultat: str = Field(description="cree, modifie ou supprime : une confirmation est ouverte ; inchange : rien a faire "
                                      "(ou import tout-ou-rien avec des lignes refusees), aucune confirmation")
    operation: str
    apercu: ApercuAction = Field(description="Comptes et situations, sans donnee nominative ni secret")
    confirmation: ConfirmationProposeeOut | None = None


class ImportFichierIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    fichier: str = Field(min_length=1, max_length=2_900_000,
                         description="Fichier CSV ou Excel en base64, 2 Mo au plus (colonnes : GET /v1/import/specs)")
    strict: bool = Field(default=False, description="Tout ou rien : rien n'est importe si une ligne est refusee")


class ReglagesGlpiIn(BaseModel):
    """Correspondances et activation ; un champ absent reste inchange. L'adresse du serveur et la verification du
    certificat restent a l'ecran ; les jetons GLPI viennent de l'environnement."""
    model_config = ConfigDict(extra="forbid")
    actif: bool | None = None
    types_computer: list[Annotated[str, StringConstraints(max_length=100)]] | None = Field(default=None, max_length=10)
    types_phone: list[Annotated[str, StringConstraints(max_length=100)]] | None = Field(default=None, max_length=10)
    entites: dict[str, int] | None = Field(default=None, max_length=200)
    champs: dict[str, str] | None = Field(default=None, max_length=20)
    entite_kikan: int | None = None
    entite_glpi: int | None = Field(default=None, ge=0)
    profil: str | None = Field(default=None, max_length=60)


class ApercuImportGlpiOut(BaseModel):
    actifs: list[dict[str, str | int | bool | None]]
    salaries: list[dict[str, str | int | bool | None]]


class ApercuExportGlpiOut(BaseModel):
    salaries: list[dict[str, str | int | bool | None | list[dict[str, str | int | None]]]]
    profil_trouve: bool


def _connecteur_assistant(auth: ApiAuth) -> str:
    """Apres auth.need dans la route : assistant delegue par l'informatique de portee globale ; profil de la personne."""
    if not auth.assistant:
        raise HTTPException(403, ACTION_EXPLOITATION)
    _exiger_portee_globale(auth)
    return _profil(auth, parametrage_regles.PROFIL_OUTIL)


def _apercu_glpi(request: Request, session: Session, auth: ApiAuth, sens: str) -> dict:
    profil = _connecteur_assistant(auth)
    try:
        apercu = connecteurs_actions.apercu_glpi(session, sens, auth.scope, profil=profil)
    except arrivees.Refus as exc:
        raise HTTPException(exc.code, exc.message) from exc
    _auditer_lecture(auth, f"api_glpi_{sens}_apercu", f"connecteurs/glpi_{sens}")
    return apercu


@router.post("/import/lots/{lot_id}/annuler", response_model=ActionConnecteurOut, response_model_exclude_unset=True,
             summary="Annuler un import (supprimer ce qu'il a cree), apres validation",
             description=("Jeton assistant, ?dry_run=true puis validation humaine. inchange (sans confirmation) si un element "
                          "est deja utilise ailleurs : les motifs sont dans apercu.bloquants."),
             responses=_erreurs({403: ACTION_EXPLOITATION, 404: INTROUVABLE, 429: TROP_EN_ATTENTE}),
             openapi_extra=_droit("import_action"))
def annuler_import_v1(request: Request, lot_id: int = Path(ge=1, le=2_147_483_647), dry_run: bool = False,
                      auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
    auth.need("import_action")
    return _preparer_action(request, session, auth, connecteurs_regles_actions.IMPORT_ANNULATION, {"lot_id": lot_id}, dry_run)


@router.post("/import/{kind}", response_model=ActionConnecteurOut, response_model_exclude_unset=True,
             summary="Importer un fichier CSV ou Excel, apres validation",
             description=("Jeton assistant, ?dry_run=true puis validation humaine. La simulation est celle de l'ecran ; la carte "
                          "montre les comptes (lues, creees, ignorees, refusees), jamais le contenu. Le clic importe exactement "
                          "le fichier simule (empreinte SHA-256). Les numeros des lignes refusees sont dans l'apercu."),
             responses=_erreurs({403: ACTION_EXPLOITATION, 404: "Type d'import inconnu", 409: "Import refuse en l'etat",
                                 413: "Fichier trop volumineux ou trop de lignes", 429: TROP_EN_ATTENTE}),
             openapi_extra=_droit("import_action"))
def importer_fichier_v1(request: Request, data: ImportFichierIn, kind: str = Path(max_length=40), dry_run: bool = False,
                        auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
    auth.need("import_action")
    return _preparer_action(request, session, auth, connecteurs_regles_actions.IMPORT_FICHIER,
                            {"kind": kind, **data.model_dump()}, dry_run)


@router.put("/glpi/config", response_model=ActionConnecteurOut, response_model_exclude_unset=True,
            summary="Modifier les correspondances et l'activation du connecteur GLPI, apres validation",
            description=("Jeton assistant, ?dry_run=true puis validation humaine. Seuls les champs envoyes changent ; l'adresse "
                         "du serveur et la verification du certificat (422 s'ils sont envoyes) restent a l'ecran."),
            responses=_erreurs({403: ACTION_EXPLOITATION, 409: "Reglage refuse (entite inconnue, type en double...)",
                                429: TROP_EN_ATTENTE}),
            openapi_extra=_droit("connecteurs_action"))
def reglages_glpi_v1(request: Request, data: ReglagesGlpiIn, dry_run: bool = False, auth: ApiAuth = Depends(api_auth),
                     session: Session = Depends(get_session)):
    auth.need("connecteurs_action")
    return _preparer_action(request, session, auth, connecteurs_regles_actions.GLPI_REGLAGES,
                            data.model_dump(exclude_unset=True), dry_run)


@router.post("/glpi/tester", response_model=ActionConnecteurOut, response_model_exclude_unset=True,
             summary="Tester la connexion a GLPI, apres validation",
             description="Jeton assistant, ?dry_run=true puis validation humaine. La connexion n'a lieu qu'au clic.",
             responses=_erreurs({403: ACTION_EXPLOITATION, 409: "Adresse du serveur non renseignee", 429: TROP_EN_ATTENTE}),
             openapi_extra=_droit("connecteurs_action"))
def tester_glpi_v1(request: Request, dry_run: bool = False, auth: ApiAuth = Depends(api_auth),
                   session: Session = Depends(get_session)):
    auth.need("connecteurs_action")
    return _preparer_action(request, session, auth, connecteurs_regles_actions.GLPI_TEST, {}, dry_run)


@router.post("/glpi/import/apercu", response_model=ApercuImportGlpiOut,
             summary="Lire ce que GLPI propose a l'import (lecture, sans confirmation)",
             description=("Jeton assistant. Lit GLPI comme l'ecran : etats et identifiants techniques, sans nom, identifiant "
                          "de connexion, e-mail ni matricule. Choisir ensuite les externe_id a importer."),
             responses=_erreurs({403: ACTION_EXPLOITATION, 409: connecteurs_actions.GLPI_INJOIGNABLE,
                                 502: connecteurs_actions.GLPI_INJOIGNABLE, 503: LECTURE_503}),
             openapi_extra=_droit("connecteurs_action"))
def apercu_import_glpi_v1(request: Request, auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
    auth.need("connecteurs_action")
    return _apercu_glpi(request, session, auth, "import")


@router.post("/glpi/import/appliquer", response_model=ActionConnecteurOut, response_model_exclude_unset=True,
             summary="Importer depuis GLPI les elements choisis, apres validation",
             description=("Jeton assistant, ?dry_run=true puis validation humaine. La simulation relit GLPI (comme l'apercu de "
                          "l'ecran) ; la carte compte les situations. L'import part juste apres le clic ; son bilan va dans "
                          "l'historique GLPI."),
             responses=_erreurs({403: ACTION_EXPLOITATION, 409: connecteurs_actions.GLPI_INJOIGNABLE,
                                 502: connecteurs_actions.GLPI_INJOIGNABLE, 429: TROP_EN_ATTENTE}),
             openapi_extra=_droit("connecteurs_action"))
def importer_glpi_v1(request: Request, data: glpi_ui.ImportIn, dry_run: bool = False, auth: ApiAuth = Depends(api_auth),
                     session: Session = Depends(get_session)):
    auth.need("connecteurs_action")
    return _preparer_action(request, session, auth, connecteurs_regles_actions.GLPI_IMPORT, data.model_dump(), dry_run)


@router.post("/glpi/export/apercu", response_model=ApercuExportGlpiOut,
             summary="Lire ce qui serait exporte vers GLPI (lecture, sans confirmation)",
             description="Jeton assistant. Lit GLPI comme l'ecran : etats et identifiants Kikan, sans nom, e-mail ni matricule.",
             responses=_erreurs({403: ACTION_EXPLOITATION, 409: connecteurs_actions.GLPI_INJOIGNABLE,
                                 502: connecteurs_actions.GLPI_INJOIGNABLE, 503: LECTURE_503}),
             openapi_extra=_droit("connecteurs_action"))
def apercu_export_glpi_v1(request: Request, auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
    auth.need("connecteurs_action")
    return _apercu_glpi(request, session, auth, "export")


@router.post("/glpi/export/appliquer", response_model=ActionConnecteurOut, response_model_exclude_unset=True,
             summary="Exporter vers GLPI les salaries choisis et leur materiel, apres validation",
             description=("Jeton assistant, ?dry_run=true puis validation humaine. Envoie a GLPI exactement ce que l'ecran "
                          "envoie. L'export part juste apres le clic ; son bilan va dans l'historique GLPI."),
             responses=_erreurs({403: ACTION_EXPLOITATION, 409: connecteurs_actions.GLPI_INJOIGNABLE,
                                 502: connecteurs_actions.GLPI_INJOIGNABLE, 429: TROP_EN_ATTENTE}),
             openapi_extra=_droit("connecteurs_action"))
def exporter_glpi_v1(request: Request, data: glpi_ui.ExportIn, dry_run: bool = False, auth: ApiAuth = Depends(api_auth),
                     session: Session = Depends(get_session)):
    auth.need("connecteurs_action")
    return _preparer_action(request, session, auth, connecteurs_regles_actions.GLPI_EXPORT, data.model_dump(), dry_run)


@router.post("/ldap/test", response_model=ActionConnecteurOut, response_model_exclude_unset=True,
             summary="Tester la connexion de service a l'annuaire LDAP, apres validation",
             description="Jeton assistant, ?dry_run=true puis validation humaine. La connexion n'a lieu qu'au clic.",
             responses=_erreurs({403: ACTION_EXPLOITATION, 409: "Configuration incomplete", 429: TROP_EN_ATTENTE}),
             openapi_extra=_droit("connecteurs_action"))
def tester_ldap_v1(request: Request, dry_run: bool = False, auth: ApiAuth = Depends(api_auth),
                   session: Session = Depends(get_session)):
    auth.need("connecteurs_action")
    return _preparer_action(request, session, auth, connecteurs_regles_actions.LDAP_TEST, {}, dry_run)


@router.post("/sso/tester-config", response_model=ActionConnecteurOut, response_model_exclude_unset=True,
             summary="Verifier que Microsoft 365 est joignable avec la configuration, apres validation",
             description="Jeton assistant, ?dry_run=true puis validation humaine. La connexion n'a lieu qu'au clic.",
             responses=_erreurs({403: ACTION_EXPLOITATION, 409: "Configuration incomplete", 429: TROP_EN_ATTENTE}),
             openapi_extra=_droit("connecteurs_action"))
def tester_sso_v1(request: Request, dry_run: bool = False, auth: ApiAuth = Depends(api_auth),
                  session: Session = Depends(get_session)):
    auth.need("connecteurs_action")
    return _preparer_action(request, session, auth, connecteurs_regles_actions.SSO_TEST, {}, dry_run)


@router.post("/webhooks/test", response_model=ActionConnecteurOut, response_model_exclude_unset=True,
             summary="Envoyer un evenement de test aux webhooks, apres validation",
             description=("Jeton assistant, ?dry_run=true puis validation humaine. L'envoi n'a lieu qu'au clic : un evenement "
                          "test.ping sans donnee reelle, un test par minute au plus pour toute l'instance, comme a l'ecran."),
             responses=_erreurs({403: ACTION_EXPLOITATION, 409: "Envoi des evenements desactive ou configuration refusee",
                                 429: "Trop de requetes pour ce jeton ; ou un test d'envoi vient d'etre fait (un par minute)"}),
             openapi_extra=_droit("connecteurs_action"))
def tester_webhooks_v1(request: Request, dry_run: bool = False, auth: ApiAuth = Depends(api_auth),
                       session: Session = Depends(get_session)):
    auth.need("connecteurs_action")
    return _preparer_action(request, session, auth, connecteurs_regles_actions.WEBHOOKS_TEST, {}, dry_run)


# --- Revues d'acces et RGPD : ecritures sous confirmation prouvee (lot 1f, partie 3) ---
# Jeton assistant delegue par l'informatique de portee globale ; ?dry_run=true sans ecriture ; carte ; Kikan ecrit au clic
# apres avoir relu la situation sous verrou (409 sinon). Restent a l'ecran : purges, quarantaine, GED, cloture scellee,
# retraits, decisions de revue, baisse d'une duree de conservation. Aucun texte libre de l'assistant n'est enregistre.
ECRITURE_REVUES_RGPD = (ECRITURE_REFUSEE + " ; ou jeton outil, role autre qu'informatique, ou portee limitee")
# Retrait direct depuis Anomalies : agit dans la portee du jeton, donc pas de refus pour portee limitee.
ECRITURE_RETRAIT_ANOMALIES = (ECRITURE_REFUSEE + " ; ou jeton outil, ou role autre qu'informatique")


class EcritureRevueRgpdOut(BaseModel):
    simulation: bool
    resultat: str = Field(description="cree ou modifie : une confirmation est ouverte ; inchange : rien a faire")
    operation: str
    apercu: dict[str, int | str | bool | None] = Field(description="Contenu de la carte, sans nom ni texte libre")
    confirmation: ConfirmationProposeeOut | None = None


class RevueCreationIn(BaseModel):
    """Perimetre de la revue (vide = tout). Le titre est fixe par Kikan, jamais fourni par l'API."""
    model_config = ConfigDict(extra="forbid")
    echeance: date | None = None
    entite_ids: list[Annotated[int, Field(ge=1, le=2_147_483_647)]] = Field(default_factory=list, max_length=200)
    application_ids: list[Annotated[int, Field(ge=1, le=2_147_483_647)]] = Field(default_factory=list, max_length=200)


class RetraitAnomaliesLotIn(BaseModel):
    """Identifiants des acces (UserApplication) a retirer, un ou plusieurs (GET /v1/revues/anomalies)."""
    model_config = ConfigDict(extra="forbid")
    acces_ids: list[Annotated[int, Field(ge=1, le=2_147_483_647)]] = Field(min_length=1, max_length=500)


class PeriodeRevueIn(BaseModel):
    """Periode de la revue en mois et/ou delais associes. Pas de reference SMSI par l'API (texte libre) : a saisir a l'ecran si besoin."""
    model_config = ConfigDict(extra="forbid")
    # Facultatif sans accepter null : garder le schema enum entier sans anyOf null (compatibilite oasdiff /v1).
    periode_mois: Literal[1, 3, 6, 12] = None  # type: ignore[assignment]
    preavis_jours: StrictInt | None = Field(default=None, ge=revue_periode.PREAVIS_BORNES[0],
                                            le=revue_periode.PREAVIS_BORNES[1])
    retrait_delai_jours: StrictInt | None = Field(default=None, ge=revue_periode.RETRAIT_DELAI_BORNES[0],
                                                  le=revue_periode.RETRAIT_DELAI_BORNES[1])
    delai_date_limite_jours: StrictInt | None = Field(default=None, ge=revue_periode.DELAI_DATE_LIMITE_BORNES[0],
                                                      le=revue_periode.DELAI_DATE_LIMITE_BORNES[1])
    allongement_signale_jours: StrictInt | None = Field(default=None, ge=revue_periode.ALLONGEMENT_SIGNALE_BORNES[0],
                                                        le=revue_periode.ALLONGEMENT_SIGNALE_BORNES[1])
    rapport_alerte_heures: StrictInt | None = Field(default=None, ge=revue_periode.RAPPORT_ALERTE_BORNES[0],
                                                    le=revue_periode.RAPPORT_ALERTE_BORNES[1])

    @model_validator(mode="after")
    def _au_moins_un_champ(self) -> "PeriodeRevueIn":
        champs = ("periode_mois", *revue_periode.CLES_DELAIS)
        for champ in champs:
            if champ in self.model_fields_set and getattr(self, champ) is None:
                raise ValueError(f"{champ} ne peut pas être vide")
        if not any(champ in self.model_fields_set for champ in champs):
            raise ValueError("Indiquez la période ou au moins un délai à modifier")
        return self


class PeriodeApplicationRevueIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    periode_mois: Literal[1, 3, 6, 12] | None = Field(description="null : la periode globale s'applique")


class ConservationIn(BaseModel):
    """Durees a ALLONGER (un champ absent reste inchange) ; toute baisse se fait a l'ecran RGPD (422)."""
    model_config = ConfigDict(extra="forbid")
    mois: int | None = Field(default=None, ge=0)
    delai_grace_jours: int | None = Field(default=None, ge=0)
    retention_tickets_clos_mois: int | None = Field(default=None, ge=0)
    retention_violations_mois: int | None = Field(default=None, ge=0)
    retention_stats_tickets_mois: int | None = Field(default=None, ge=0)
    retention_vm_disparues_mois: int | None = Field(default=None, ge=0)
    retention_audit_mois: int | None = Field(
        default=None, ge=0,
        description=(
            f"Duree bornee en mois ({revues_rgpd_regles.AUDIT_RETENTION_MIN} a "
            f"{revues_rgpd_regles.AUDIT_RETENTION_MAX}) ; 0 (illimitee) est toujours refuse par l'API (422)"
        ),
    )
    retention_reprise_audit_mois: int | None = Field(
        default=None, ge=revues_rgpd_regles.REPRISE_RETENTION_BORNES[0], le=revues_rgpd_regles.REPRISE_RETENTION_BORNES[1],
        description="Trace d'une reprise du journal d'audit, en mois ; la purge applique au moins la duree du journal",
    )
    retention_demandes_poste_mois: int | None = Field(
        default=None, ge=postes_demandes.RETENTION_MIN_MOIS, le=postes_demandes.RETENTION_MAX_MOIS,
        description="Conservation des demandes de poste en mois (1 a 60, defaut 12) ; allongement seulement par /v1",
    )
    purge_audit_heure: int | None = Field(
        default=None, ge=0, le=23,
        description="Heure locale (0 a 23, defaut 3) de la purge planifiee du journal d'audit",
    )

    @field_validator(
        "mois", "delai_grace_jours", "retention_tickets_clos_mois", "retention_violations_mois",
        "retention_stats_tickets_mois", "retention_vm_disparues_mois", "retention_audit_mois",
        "retention_reprise_audit_mois", "retention_demandes_poste_mois", "purge_audit_heure",
        mode="before",
    )
    @classmethod
    def _valider_entier_strict(cls, v):
        if v is None:
            return None
        if isinstance(v, bool) or not isinstance(v, int):
            raise ValueError("entier attendu")
        return v


def _preparer_revue_rgpd(request: Request, session: Session, auth: ApiAuth, genre: str, item: dict, dry_run: bool) -> dict:
    """Apres auth.need dans la route : assistant seulement, simulation sans ecriture, puis confirmation."""
    if not auth.assistant:
        raise HTTPException(403, ECRITURE_REVUES_RGPD)
    _refuser_assistant_hors_simulation(auth, dry_run)
    # Le retrait direct depuis Anomalies agit dans la portee du jeton (comme l'ecran) ; les autres genres (lancer une
    # revue, regler une periode, allonger une conservation) restent reserves a une portee globale.
    if genre != revues_rgpd_regles.RETRAIT_ANOMALIES:
        _exiger_portee_globale(auth)
    try:
        prep = revues_rgpd_actions.preparer(session, genre, item, auth.scope,
                                            profil=_profil(auth, parametrage_regles.PROFIL_OUTIL))
    except arrivees.Refus as exc:
        session.rollback()
        if genre == revues_rgpd_regles.RGPD_CONSERVATION and exc.code == 422:
            motif = revues_rgpd_regles.motif_refus_conservation(exc.message)
            audit(auth.actor, revues_rgpd_regles.ACTION_REFUS_CONSERVATION, target=regles.cible_de(genre, {}),
                  status=422, ip=client_ip(request), detail=motif + _pour(auth))
        raise HTTPException(exc.code, exc.message) from exc
    session.rollback()   # la simulation n'ecrit rien
    audit(auth.actor, f"api_{genre}_simulation", target=regles.cible_de(genre, prep["contenu"]), ip=client_ip(request),
          detail=_pour(auth).removeprefix(", ") or None)
    reponse = {"simulation": True, "resultat": prep["resultat"], "operation": regles.operation_de(genre, prep["resultat"]),
               "apercu": prep["apercu"]}
    if prep["resultat"] in resultats.ECRITS:
        reponse["confirmation"] = _proposer(session, auth, genre, prep["contenu"], prep["resultat"], prep["id"], prep["etat"])
    return reponse


@router.post("/revues", response_model=EcritureRevueRgpdOut, response_model_exclude_unset=True,
             summary="Lancer une revue des droits d'acces, apres validation",
             description=("Jeton assistant, ?dry_run=true puis validation humaine. Titre fixe par Kikan ; la carte montre le "
                          "perimetre et le nombre d'acces a revoir. Les decisions et la cloture restent a l'ecran."),
             responses=_erreurs({403: ECRITURE_REVUES_RGPD, 404: "Entite ou application introuvable",
                                 409: "Revue deja en cours ou aucun acces a revoir", 429: TROP_EN_ATTENTE}),
             openapi_extra=_droit("revues_action"))
def lancer_revue_v1(request: Request, data: RevueCreationIn, dry_run: bool = False, auth: ApiAuth = Depends(api_auth),
                    session: Session = Depends(get_session)):
    auth.need("revues_action")
    return _preparer_revue_rgpd(request, session, auth, revues_rgpd_regles.REVUE_CREATION, data.model_dump(mode="json"),
                                dry_run)


@router.post("/revues/anomalies/retirer", response_model=EcritureRevueRgpdOut, response_model_exclude_unset=True,
             summary="Retirer un ou plusieurs acces en anomalie, apres validation",
             description=("Jeton assistant, ?dry_run=true puis validation humaine. Reserve au role informatique (comme a "
                          "l'ecran) : rh et lecture sont refuses. Agit dans la portee du jeton (seul genre de cette "
                          "famille a ne pas exiger une portee globale) : un identifiant inexistant ou hors de la portee "
                          "refuse tout le lot avec le meme 404 neutre ; un acces deja retire ou actif sans anomalie est "
                          "liste dans la carte sans bloquer le reste du lot."),
             responses=_erreurs({403: ECRITURE_RETRAIT_ANOMALIES, 404: "Accès introuvable", 429: TROP_EN_ATTENTE}),
             openapi_extra=_droit("revues_action"))
def retirer_anomalies_v1(request: Request, data: RetraitAnomaliesLotIn, dry_run: bool = False, auth: ApiAuth = Depends(api_auth),
                         session: Session = Depends(get_session)):
    auth.need("revues_action")
    return _preparer_revue_rgpd(request, session, auth, revues_rgpd_regles.RETRAIT_ANOMALIES, data.model_dump(mode="json"),
                                dry_run)


@router.put("/parametres/revue-acces", response_model=EcritureRevueRgpdOut, response_model_exclude_unset=True,
            summary="Modifier la periode ou les delais de la revue des acces, apres validation",
            description="Jeton assistant, ?dry_run=true puis validation humaine. La carte signale un allongement de periode.",
            responses=_erreurs({403: ECRITURE_REVUES_RGPD, 429: TROP_EN_ATTENTE}), openapi_extra=_droit("revues_action"))
def periode_revue_v1(request: Request, data: PeriodeRevueIn, dry_run: bool = False, auth: ApiAuth = Depends(api_auth),
                     session: Session = Depends(get_session)):
    auth.need("revues_action")
    return _preparer_revue_rgpd(request, session, auth, revues_rgpd_regles.REVUE_PERIODE,
                                data.model_dump(exclude_unset=True), dry_run)


@router.put("/parametres/revue-acces/applications/{application_id}", response_model=EcritureRevueRgpdOut,
            response_model_exclude_unset=True,
            summary="Modifier la periode de revue propre a une application, apres validation",
            description="Jeton assistant, ?dry_run=true puis validation humaine. null : la periode globale s'applique.",
            responses=_erreurs({403: ECRITURE_REVUES_RGPD, 404: INTROUVABLE, 429: TROP_EN_ATTENTE}),
            openapi_extra=_droit("revues_action"))
def periode_revue_application_v1(request: Request, data: PeriodeApplicationRevueIn,
                                 application_id: int = Path(ge=1, le=2_147_483_647), dry_run: bool = False,
                                 auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
    auth.need("revues_action")
    return _preparer_revue_rgpd(request, session, auth, revues_rgpd_regles.REVUE_PERIODE_APPLICATION,
                                {"application_id": application_id, "periode_mois": data.periode_mois}, dry_run)


@router.put("/rgpd/retention", response_model=EcritureRevueRgpdOut, response_model_exclude_unset=True,
            summary="Allonger des durees de conservation RGPD, apres validation",
            description=("Jeton assistant, ?dry_run=true puis validation humaine. Allongement seulement : une baisse rendrait "
                         "des donnees purgeables plus tot et se fait a l'ecran RGPD (422). La retention du journal d'audit "
                         "(retention_audit_mois) ne peut jamais etre reglee sur 0 (illimitee) par l'API (422) : seules des "
                         f"durees bornees ({revues_rgpd_regles.AUDIT_RETENTION_MIN} a {revues_rgpd_regles.AUDIT_RETENTION_MAX} "
                         "mois) sont acceptees. Toute tentative refusee (422) est tracee dans le journal d'audit sans donnee "
                         "personnelle. Aucune purge par l'API."),
            responses=_erreurs({403: ECRITURE_REVUES_RGPD,
                                422: "Baisse d'une duree, journal d'audit illimite (0) ou valeur hors bornes",
                                429: TROP_EN_ATTENTE}),
            openapi_extra=_droit("rgpd_action"))
def allonger_conservation_v1(request: Request, data: ConservationIn, dry_run: bool = False, auth: ApiAuth = Depends(api_auth),
                             session: Session = Depends(get_session)):
    auth.need("rgpd_action")
    return _preparer_revue_rgpd(request, session, auth, revues_rgpd_regles.RGPD_CONSERVATION,
                                data.model_dump(exclude_none=True), dry_run)


# --- Comptes, jetons et entites (lot 1e, partie 1) ---
# Memes fonctions que les ecrans Comptes, Integrations et Entites, puis listes blanches (comptes_entites_regles) : ni
# identifiant de connexion, nom, e-mail, MFA, hash ni derniere connexion d'un compte ; ni secret, prefixe ni empreinte d'un
# jeton. Comptes et jetons : portee globale (ecrans de l'informatique, non filtres). Entites : perimetre du jeton. Lectures
# tracees. Seule ecriture : creer une entite, sous confirmation prouvee. Aucune route ne cree un jeton ni ne change des
# droits, un role, une portee ou un compte (restent a l'ecran).
ECRITURE_ENTITES = (ECRITURE_REFUSEE + " ; ou jeton outil, role autre qu'informatique, ou portee limitee")


class CompteOut(BaseModel):
    id: int = Field(description="Identifiant technique du compte (ni identifiant de connexion, ni nom, ni e-mail)")
    role: str
    actif: bool
    portee_globale: bool
    entites: list[int] = Field(description="Entites de la portee (identifiants) ; vide pour une portee globale")


class JetonOut(BaseModel):
    id: int
    nom: str = Field(description="Libelle donne a la creation")
    usage: Literal["outil", "assistant"]
    mode_strict: bool
    droits: list[str]
    expire_le: date
    revoque: bool = Field(description="Desactive a l'ecran Integrations (une echeance passee se lit dans expire_le)")
    cree_le: HorodatageUTC
    cree_par_account_id: int | None = Field(description="Identifiant technique du compte createur (null pour un ancien jeton)")
    hebergement: Literal["local", "externe"] = Field(description="local : serveur d'IA de l'organisation ; externe sinon")
    restreint_par_ip: bool = Field(description="Le jeton n'est accepte que depuis certaines adresses (la liste ne sort jamais)")


class EntiteOut(BaseModel):
    id: int
    code: str
    nom: str
    code_parent: str | None
    actif: bool


class EntiteCreationIn(BaseModel):
    """Entite a creer ; les memes controles que l'ecran s'appliquent (code libre, parente existante et sans boucle)."""
    model_config = ConfigDict(extra="forbid")
    code: str = Field(min_length=1, max_length=50)
    nom: str = Field(min_length=1, max_length=200)
    code_parent: str | None = Field(default=None, max_length=50)
    actif: bool = True


class EcritureEntiteOut(BaseModel):
    simulation: bool
    resultat: str = Field(description="cree : une confirmation est ouverte")
    operation: str
    apercu: dict[str, str | bool | None] = Field(description="Contenu de la carte")
    confirmation: ConfirmationProposeeOut | None = None


@router.get("/comptes", response_model=list[CompteOut],
            summary="Lister les comptes hors portail demandeur, minimises et pagines (portee globale)",
            description=("Informatique. Comptes informatique, rh et lecture uniquement : les comptes du portail demandeur "
                         "sont exclus de la liste et de X-Total-Count. Identifiant technique, role, actif et portee ; ni "
                         "identifiant de connexion, nom, e-mail, MFA, mot de passe ni derniere connexion. Pagine en SQL par "
                         "id croissant (limit 1 a 1000, defaut 200 ; offset ; total dans l'en-tete X-Total-Count). Creer ou "
                         "modifier un compte reste a l'ecran."),
            responses={200: {"headers": TOTAL_HEADER}, **_erreurs({403: LECTURE_PARAMETRAGE, 503: LECTURE_503})},
            openapi_extra=_droit("comptes_lecture"))
def comptes_v1(response: Response, limit: LimiteLecture = 200, offset: DecalageLecture = 0,
               auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
    auth.need("comptes_lecture")
    _exiger_portee_globale(auth)
    total, lignes = comptes_ui.lister_comptes_pagine(session, limit=limit, offset=offset)
    reponse = [comptes_entites_regles.compte(c.model_dump()) for c in lignes]
    _auditer_lecture(auth, "api_comptes_lus")
    response.headers["X-Total-Count"] = str(total)
    return reponse


@router.get("/jetons", response_model=list[JetonOut],
            summary="Lister les jetons d'API, metadonnees seulement et pagines (portee globale)",
            description=("Informatique. Jamais le secret, le prefixe ni l'empreinte ; createur en identifiant technique. "
                         "Pagine en SQL par id decroissant (limit 1 a 1000, defaut 200 ; offset ; total dans l'en-tete "
                         "X-Total-Count). Creer, revoquer ou changer les droits d'un jeton reste a l'ecran Integrations."),
            responses={200: {"headers": TOTAL_HEADER}, **_erreurs({403: LECTURE_PARAMETRAGE, 503: LECTURE_503})},
            openapi_extra=_droit("jetons_lecture"))
def jetons_v1(response: Response, limit: LimiteLecture = 200, offset: DecalageLecture = 0,
              auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
    auth.need("jetons_lecture")
    _exiger_portee_globale(auth)
    total, lignes = jetons_ui.lister_jetons_pagine(session, limit=limit, offset=offset)
    reponse = [comptes_entites_regles.jeton(vue) for vue in lignes]
    _auditer_lecture(auth, "api_jetons_lus")
    response.headers["X-Total-Count"] = str(total)
    return reponse


@router.get("/entites", response_model=list[EntiteOut],
            summary="Lister les entites du perimetre du jeton",
            description="Informatique. Entites que le perimetre du jeton (et de la personne qui delegue) laisse voir.",
            responses=_erreurs({403: DROIT_INSUFFISANT, 503: LECTURE_503}), openapi_extra=_droit("entites_lecture"))
def entites_v1(auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
    auth.need("entites_lecture")
    entites = comptes_entites_regles.entites_triees(entites_ui.lister_entites(session, auth.scope))
    _auditer_lecture(auth, "api_entites_lues")
    return entites


@router.get("/entites/{entite_id}", response_model=EntiteOut,
            summary="Lire une entite du perimetre du jeton",
            description="Informatique. 404 identique pour une entite inexistante et une entite hors perimetre.",
            responses=_erreurs({403: DROIT_INSUFFISANT, 404: INTROUVABLE, 503: LECTURE_503}), openapi_extra=_droit("entites_lecture"))
def entite_v1(entite_id: int = Path(ge=1, le=2_147_483_647), auth: ApiAuth = Depends(api_auth),
              session: Session = Depends(get_session)):
    auth.need("entites_lecture")
    try:
        entite = entites_ui.entite_visible(session, auth.scope, entite_id)
    except HTTPException as exc:
        raise HTTPException(404, INTROUVABLE) from exc
    reponse = comptes_entites_regles.entite(entite)
    _auditer_lecture(auth, "api_entite_lue", f"entites/{entite.id}")
    return reponse


@router.post("/entites", response_model=EcritureEntiteOut, response_model_exclude_unset=True,
             summary="Creer une entite, apres validation",
             description=("Jeton assistant delegue par l'informatique de portee globale, ?dry_run=true puis validation "
                          "humaine. Memes controles que l'ecran. Deplacer ou supprimer une entite reste a l'ecran."),
             responses=_erreurs({403: ECRITURE_ENTITES, 409: "Code d'entite deja utilise",
                                 422: "Parente inconnue ou boucle dans la hierarchie", 429: TROP_EN_ATTENTE}),
             openapi_extra=_droit("entites_action"))
def creer_entite_v1(request: Request, data: EntiteCreationIn, dry_run: bool = False, auth: ApiAuth = Depends(api_auth),
                    session: Session = Depends(get_session)):
    auth.need("entites_action")
    if not auth.assistant:
        raise HTTPException(403, ECRITURE_ENTITES)
    _refuser_assistant_hors_simulation(auth, dry_run)
    _exiger_portee_globale(auth)
    genre = comptes_entites_regles.ENTITE_CREATION
    item = _normaliser_assistant(session, auth, genre, data.model_dump())
    try:
        prep = comptes_entites_actions.preparer(session, item, auth.scope,
                                                profil=_profil(auth, parametrage_regles.PROFIL_OUTIL))
    except arrivees.Refus as exc:
        session.rollback()
        raise HTTPException(exc.code, exc.message) from exc
    session.rollback()   # la simulation n'ecrit rien
    audit(auth.actor, f"api_{genre}_simulation", target=regles.cible_de(genre, prep["contenu"]), ip=client_ip(request),
          detail=_pour(auth).removeprefix(", ") or None)
    return {"simulation": True, "resultat": prep["resultat"], "operation": regles.operation_de(genre, prep["resultat"]),
            "apercu": prep["apercu"],
            "confirmation": _proposer(session, auth, genre, prep["contenu"], prep["resultat"], prep["id"], prep["etat"])}


# --- Suppressions et reforme sous confirmation prouvee (lot 1b) ---
# Toutes ces routes sont reservees au role informatique (dans son perimetre), avec un jeton assistant uniquement
# (?dry_run=true puis clic humain sur une carte 0c) : un jeton outil recoit 403 meme en simulation.
# Pour les lots, si un seul identifiant est inexistant ou hors perimetre, tout le lot est refuse avec le meme 404 uniforme.
ACTION_SUPPRESSION = (
    "Droit insuffisant, role autre qu'informatique, ou jeton outil (reserve a un jeton assistant avec ?dry_run=true "
    "puis validation humaine dans Kikan)"
)
IdPositif = Annotated[int, Field(ge=1, le=2_147_483_647)]


class LotIdsIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ids: list[IdPositif] = Field(
        min_length=1,
        max_length=suppressions_regles.MAX_LOT,
        description="Identifiants Kikan a traiter (500 au plus, dedoublonnes)",
    )


class LotRefusOut(BaseModel):
    id: int
    raison: str
    identifiant: str | None = None


class SuppressionSalarieOut(BaseModel):
    simulation: bool
    resultat: str
    operation: str
    user_id: int
    statut: str
    entite_code: str | None = None
    tickets_a_purger: int
    confirmation: ConfirmationProposeeOut | None = None


class SuppressionSalariesLotOut(BaseModel):
    simulation: bool
    resultat: str
    operation: str
    supprimes: list[int]
    refuses: list[LotRefusOut]
    a_supprimer: int
    tickets_a_purger: int
    confirmation: ConfirmationProposeeOut | None = None


class SuppressionMaterielOut(BaseModel):
    simulation: bool
    resultat: str
    operation: str
    asset_id: int
    identifiant_interne: str | None = None
    type: str
    statut: str
    entite_code: str | None = None
    confirmation: ConfirmationProposeeOut | None = None


class SuppressionMaterielLotOut(BaseModel):
    simulation: bool
    resultat: str
    operation: str
    supprimes: list[int]
    refuses: list[LotRefusOut]
    a_supprimer: int
    confirmation: ConfirmationProposeeOut | None = None


class ReformeMaterielLotOut(BaseModel):
    simulation: bool
    resultat: str
    operation: str
    reformes: list[int]
    refuses: list[LotRefusOut]
    a_reformer: int
    confirmation: ConfirmationProposeeOut | None = None


class SuppressionPieceJointeOut(BaseModel):
    simulation: bool
    resultat: str
    operation: str
    reference: str
    pj_id: int
    mime_type: str
    taille: int
    sha256: str
    confirmation: ConfirmationProposeeOut | None = None


def _preparer_suppression(request: Request, session: Session, auth: ApiAuth, genre: str, item: dict, dry_run: bool) -> dict:
    """Apres auth.need dans la route : assistant informatique seulement, simulation dans le perimetre, puis carte 0c."""
    if not auth.assistant:
        raise HTTPException(403, suppressions_regles.RESERVE_INFORMATIQUE)
    _refuser_assistant_hors_simulation(auth, dry_run)
    profil = _profil(auth, parametrage_regles.PROFIL_OUTIL)
    try:
        prep = suppressions_api.preparer(session, genre, item, auth.scope, profil=profil)
    except arrivees.Refus as exc:
        session.rollback()
        raise HTTPException(exc.code, exc.message) from exc
    session.rollback()   # la simulation n'ecrit rien
    audit(auth.actor, f"api_{genre}_simulation", target=regles.cible_de(genre, prep["contenu"]), ip=client_ip(request),
          detail=_pour(auth).removeprefix(", ") or None)
    reponse = {
        "simulation": True,
        "resultat": prep["resultat"],
        "operation": regles.operation_de(genre, prep["resultat"]),
        **prep["apercu"],
    }
    if prep["resultat"] == resultats.SUPPRIME:
        reponse["confirmation"] = _proposer(
            session, auth, genre, prep["contenu"], resultats.SUPPRIME, prep["id"], prep["etat"]
        )
    elif prep["resultat"] == resultats.MODIFIE:
        reponse["confirmation"] = _proposer(
            session, auth, genre, prep["contenu"], resultats.MODIFIE, prep["id"], prep["etat"]
        )
    return reponse


@router.post("/salaries/suppression-lot", response_model=SuppressionSalariesLotOut, response_model_exclude_unset=True,
             summary="Supprimer definitivement plusieurs salaries en lot, apres validation",
             description=("Jeton assistant (informatique), ?dry_run=true puis validation humaine. Si un seul identifiant est "
                          "inexistant ou hors perimetre, tout le lot est refuse avec 404. Les salaries ayant un historique "
                          "(affectations, acces, besoins) sont listes dans refuses ; s'il ne reste rien a supprimer, resultat "
                          "= inchange sans confirmation. Carte sans nom ni prenom."),
             responses=_erreurs({403: ACTION_SUPPRESSION, 404: INTROUVABLE, 429: TROP_EN_ATTENTE}),
             openapi_extra=_droit("salaries_suppression"))
def supprimer_salaries_lot_v1(request: Request, data: LotIdsIn, dry_run: bool = False,
                              auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
    auth.need("salaries_suppression")
    return _preparer_suppression(request, session, auth, suppressions_regles.SALARIES_SUPPRESSION_LOT,
                                 data.model_dump(), dry_run)


@router.delete("/salaries/{user_id}", response_model=SuppressionSalarieOut, response_model_exclude_unset=True,
               summary="Supprimer definitivement un salarie sans historique, apres validation",
               description=("Jeton assistant (informatique), ?dry_run=true puis validation humaine. Refuse (409) si le salarie "
                            "a un historique (affectations, acces applicatifs, besoins). Carte minimisee (identifiant, statut, "
                            "entite, tickets purges en cascade, sans nom ni prenom)."),
               responses=_erreurs({403: ACTION_SUPPRESSION, 404: INTROUVABLE,
                                   409: "Salarie utilise par des affectations, acces ou besoins", 429: TROP_EN_ATTENTE}),
               openapi_extra=_droit("salaries_suppression"))
def supprimer_salarie_v1(request: Request, user_id: int = Path(ge=1, le=2_147_483_647), dry_run: bool = False,
                         auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
    auth.need("salaries_suppression")
    return _preparer_suppression(request, session, auth, suppressions_regles.SALARIE_SUPPRESSION,
                                 {"user_id": user_id}, dry_run)


@router.post("/materiel/suppression-lot", response_model=SuppressionMaterielLotOut, response_model_exclude_unset=True,
             summary="Supprimer definitivement plusieurs materiels jamais remis en lot, apres validation",
             description=("Jeton assistant (informatique), ?dry_run=true puis validation humaine. Si un seul identifiant est "
                          "inexistant ou hors perimetre, tout le lot est refuse avec 404. Les materiels deja remis ou non "
                          "restitues sont listes dans refuses ; s'il ne reste rien a supprimer, resultat = inchange sans "
                          "confirmation."),
             responses=_erreurs({403: ACTION_SUPPRESSION, 404: INTROUVABLE, 429: TROP_EN_ATTENTE}),
             openapi_extra=_droit("materiel_suppression"))
def supprimer_materiel_lot_v1(request: Request, data: LotIdsIn, dry_run: bool = False,
                              auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
    auth.need("materiel_suppression")
    return _preparer_suppression(request, session, auth, suppressions_regles.MATERIEL_SUPPRESSION_LOT,
                                 data.model_dump(), dry_run)


@router.post("/materiel/reforme-lot", response_model=ReformeMaterielLotOut, response_model_exclude_unset=True,
             summary="Passer plusieurs materiels au statut reforme en lot, apres validation",
             description=("Jeton assistant (informatique), ?dry_run=true puis validation humaine. Si un seul identifiant est "
                          "inexistant ou hors perimetre, tout le lot est refuse avec 404. Les materiels affectes, deja "
                          "reformes ou non restitues sont listes dans refuses ; s'il ne reste rien a reformer, resultat = "
                          "inchange sans confirmation."),
             responses=_erreurs({403: ACTION_SUPPRESSION, 404: INTROUVABLE, 429: TROP_EN_ATTENTE}),
             openapi_extra=_droit("materiel_reforme"))
def reformer_materiel_lot_v1(request: Request, data: LotIdsIn, dry_run: bool = False,
                             auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
    auth.need("materiel_reforme")
    return _preparer_suppression(request, session, auth, suppressions_regles.MATERIEL_REFORME_LOT,
                                 data.model_dump(), dry_run)


@router.patch("/materiel/{asset_id}", response_model=CorrectionMaterielOut, response_model_exclude_unset=True,
              summary="Corriger une fiche materiel et remettre en stock un materiel rendu, apres validation",
              description=("Jeton assistant (informatique), ?dry_run=true puis validation humaine (carte avant/apres). "
                           "Chaque champ envoye remplace la valeur (null efface un champ facultatif) ; un champ absent "
                           "n'est pas touche. Remise en stock autorisee seulement depuis le statut rendu (reforme -> stock "
                           "reste a l'ecran). Les fiches reformees ou non restituees sont refusees (409). Le champ notes "
                           "reste a l'ecran. PUT /v1/assets/{id_externe} et sa protection anti-ecrasement restent inchanges."),
              responses=_erreurs({403: ECRITURE_REFUSEE + " ; jeton outil refuse ; ou entite cible hors perimetre",
                                  404: INTROUVABLE,
                                  409: ("Fiche reformee ou non restituee, remise en stock hors statut rendu, "
                                        "ou numero de serie / identifiant interne deja utilise"),
                                  422: ("Donnees invalides, aucun champ, champ interdit (notes, echeance_renouvellement...), "
                                        "type hors referentiel ou suppression du dernier identifiant"),
                                  429: TROP_EN_ATTENTE}),
              openapi_extra=_droit("materiel_correction"))
def corriger_materiel_v1(data: CorrectionMaterielIn, asset_id: int = Path(ge=1, le=2_147_483_647), dry_run: bool = False,
                         auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
    auth.need("materiel_correction")
    if not auth.assistant:
        raise HTTPException(403, ECRITURE_REFUSEE)
    _refuser_assistant_hors_simulation(auth, dry_run)
    champs = data.model_dump(exclude_unset=True)
    if not champs:
        raise HTTPException(422, "Aucun champ à corriger")
    if "statut" in champs and champs["statut"] is None:
        raise HTTPException(422, "statut : stock uniquement")
    contenu = _normaliser_assistant(session, auth, "materiel_correction", {"asset_id": asset_id, **champs})
    champs = {k: v for k, v in contenu.items() if k != "asset_id"}
    resultat = _appliquer(
        session,
        lambda: materiel_correction_api.corriger_materiel(session, auth.scope, asset_id, champs, strict=True),
        True,
    )
    audit(auth.actor, "api_materiel_correction_simulation", target=f"assets/{resultat['id']}",
          detail=f"{resultat['resultat']}, champs : {', '.join(resultat['champs']) or 'aucun'}")
    reponse = {"simulation": True, "resultat": resultat["resultat"], "id": resultat["id"], "champs": resultat["champs"]}
    if resultat["resultat"] == resultats.MODIFIE:
        stocke = {"asset_id": asset_id, **CorrectionMaterielIn.model_validate(champs).model_dump(mode="json", exclude_unset=True)}
        reponse["confirmation"] = _proposer(
            session, auth, "materiel_correction", stocke, resultats.MODIFIE, resultat["id"], resultat["etat"]
        )
    return reponse


@router.delete("/materiel/{asset_id}", response_model=SuppressionMaterielOut, response_model_exclude_unset=True,
               summary="Supprimer definitivement un materiel jamais remis, apres validation",
               description=("Jeton assistant (informatique), ?dry_run=true puis validation humaine. Refuse (409) si le materiel "
                            "a deja ete remis ou est non restitue."),
               responses=_erreurs({403: ACTION_SUPPRESSION, 404: INTROUVABLE,
                                   409: "Materiel deja remis ou non restitue", 429: TROP_EN_ATTENTE}),
               openapi_extra=_droit("materiel_suppression"))
def supprimer_materiel_v1(request: Request, asset_id: int = Path(ge=1, le=2_147_483_647), dry_run: bool = False,
                          auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
    auth.need("materiel_suppression")
    return _preparer_suppression(request, session, auth, suppressions_regles.MATERIEL_SUPPRESSION,
                                 {"asset_id": asset_id}, dry_run)


@router.delete("/tickets/{reference}/pieces-jointes/{pj_id}", response_model=SuppressionPieceJointeOut,
               response_model_exclude_unset=True,
               summary="Supprimer definitivement une piece jointe de ticket, apres validation",
               description=("Jeton assistant (informatique), ?dry_run=true puis validation humaine. Les pieces jointes des "
                            "tickets sensibles (signale, incident) sont introuvables (404). Refuse (409) sur un ticket ferme "
                            "ou annule. Carte minimisee (sans nom de fichier). Le fichier n'est supprime qu'apres le clic."),
               responses=_erreurs({403: ACTION_SUPPRESSION, 404: INTROUVABLE,
                                   409: "Ticket ferme ou annule", 429: TROP_EN_ATTENTE}),
               openapi_extra=_droit("pieces_jointes_tickets_suppression"))
def supprimer_piece_jointe_ticket_v1(request: Request, reference: str = Path(max_length=40),
                                     pj_id: int = Path(ge=1, le=2_147_483_647), dry_run: bool = False,
                                     auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
    auth.need("pieces_jointes_tickets_suppression")
    return _preparer_suppression(request, session, auth, suppressions_regles.PIECE_JOINTE_SUPPRESSION,
                                 {"reference": reference, "pj_id": pj_id}, dry_run)


# --- Comptes, jetons et entites : actions qui retirent un acces ou n'en changent aucun (lot 1e, partie 2) ---
# Jeton assistant delegue par l'informatique de portee globale ; ?dry_run=true sans ecriture ; carte ; Kikan ecrit au clic
# apres avoir relu la situation sous verrou (409 sinon). Jamais par l'API : reactiver un compte, changer un role ou une
# portee, creer un jeton ou elargir ses droits, changer le code ou la parente d'une entite (restent a l'ecran).
ECRITURE_COMPTES_ENTITES = (ECRITURE_REFUSEE + " ; ou jeton outil, role autre qu'informatique, ou portee limitee")


class ActionCompteEntiteOut(BaseModel):
    simulation: bool
    resultat: str = Field(description="modifie : une confirmation est ouverte ; inchange : rien a faire")
    operation: str
    apercu: dict[str, int | str | bool | None] = Field(
        description="Contenu de la carte : identifiants techniques, nom du jeton ou code d'entite, jamais un nom de personne")
    confirmation: ConfirmationProposeeOut | None = None


class EntiteModificationIn(BaseModel):
    """Nom et etat seulement (un champ absent reste inchange) : le code et la parente changent des perimetres, ils restent a
    l'ecran Entites. Desactiver une entite ne retire ni n'elargit la visibilite de personne (la portee ne lit pas l'etat)."""
    model_config = ConfigDict(extra="forbid")
    nom: str | None = Field(default=None, min_length=1, max_length=200)
    actif: bool | None = None


def _preparer_compte_entite(request: Request, session: Session, auth: ApiAuth, genre: str, item: dict,
                            dry_run: bool) -> dict:
    """Apres auth.need dans la route : assistant seulement, simulation sans ecriture, puis confirmation."""
    if not auth.assistant:
        raise HTTPException(403, ECRITURE_COMPTES_ENTITES)
    _refuser_assistant_hors_simulation(auth, dry_run)
    _exiger_portee_globale(auth)
    item = _normaliser_assistant(session, auth, genre, item)
    try:
        prep = comptes_entites_actions.preparer_partie2(session, genre, item, auth.scope,
                                                        profil=_profil(auth, parametrage_regles.PROFIL_OUTIL),
                                                        delegant=auth.account, appelant=auth.token)
    except arrivees.Refus as exc:
        session.rollback()
        raise HTTPException(exc.code, exc.message) from exc
    session.rollback()   # la simulation n'ecrit rien
    audit(auth.actor, f"api_{genre}_simulation", target=regles.cible_de(genre, prep["contenu"]), ip=client_ip(request),
          detail=_pour(auth).removeprefix(", ") or None)
    reponse = {"simulation": True, "resultat": prep["resultat"], "operation": regles.operation_de(genre, prep["resultat"]),
               "apercu": prep["apercu"]}
    if prep["resultat"] in resultats.ECRITS:
        reponse["confirmation"] = _proposer(session, auth, genre, prep["contenu"], prep["resultat"], prep["id"], prep["etat"])
    return reponse


@router.post("/jetons/{token_id}/revoquer", response_model=ActionCompteEntiteOut, response_model_exclude_unset=True,
             summary="Revoquer un jeton d'API (definitif), apres validation",
             description=("Jeton assistant, ?dry_run=true puis validation humaine. La revocation est definitive (aucune route ne "
                          "reactive un jeton) ; les delegations du jeton sont terminees. Un jeton ne se revoque pas lui-meme "
                          "(409) : cela terminerait la delegation qui porte la confirmation ; le faire a l'ecran."),
             responses=_erreurs({403: ECRITURE_COMPTES_ENTITES, 404: INTROUVABLE,
                                 409: "Jeton deja revoque, ou jeton appelant", 429: TROP_EN_ATTENTE}),
             openapi_extra=_droit("jetons_action"))
def revoquer_jeton_v1(request: Request, token_id: int = Path(ge=1, le=2_147_483_647), dry_run: bool = False,
                      auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
    auth.need("jetons_action")
    return _preparer_compte_entite(request, session, auth, comptes_entites_regles.JETON_REVOCATION,
                                   {"token_id": token_id}, dry_run)


@router.post("/comptes/{account_id}/desactiver", response_model=ActionCompteEntiteOut, response_model_exclude_unset=True,
             summary="Desactiver un compte Kikan, apres validation",
             description=("Jeton assistant, ?dry_run=true puis validation humaine. Jamais son propre compte, jamais le dernier "
                          "compte informatique actif ni le dernier compte de secours (409), pas un compte du portail (404 neutre). "
                          "Sessions revoquees et delegations terminees. La reactivation reste a l'ecran Comptes."),
             responses=_erreurs({403: ECRITURE_COMPTES_ENTITES, 404: INTROUVABLE,
                                 409: "Compte deja desactive, son propre compte ou dernier compte informatique",
                                 422: "Parametre invalide", 429: TROP_EN_ATTENTE}),
             openapi_extra=_droit("comptes_action"))
def desactiver_compte_v1(request: Request, account_id: int = Path(ge=1, le=2_147_483_647), dry_run: bool = False,
                         auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
    auth.need("comptes_action")
    return _preparer_compte_entite(request, session, auth, comptes_entites_regles.COMPTE_DESACTIVATION,
                                   {"account_id": account_id}, dry_run)


@router.patch("/entites/{entite_id}", response_model=ActionCompteEntiteOut, response_model_exclude_unset=True,
              summary="Renommer, activer ou desactiver une entite, apres validation",
              description=("Jeton assistant, ?dry_run=true puis validation humaine. Nom et etat seulement : ni code ni parente "
                           "(ils changent des perimetres, a l'ecran Entites). L'etat d'une entite ne change la visibilite de "
                           "personne."),
              responses=_erreurs({403: ECRITURE_COMPTES_ENTITES, 404: INTROUVABLE, 429: TROP_EN_ATTENTE}),
              openapi_extra=_droit("entites_action"))
def modifier_entite_v1(request: Request, data: EntiteModificationIn, entite_id: int = Path(ge=1, le=2_147_483_647),
                       dry_run: bool = False, auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
    auth.need("entites_action")
    return _preparer_compte_entite(request, session, auth, comptes_entites_regles.ENTITE_MODIFICATION,
                                   {"entite_id": entite_id, **data.model_dump(exclude_none=True)}, dry_run)
# --- Machines virtuelles : reservees aux jetons a portee globale (aucune entite), sans aucune suppression par /v1 ---

@router.get("/vm", response_model=list[vm_service.VmOut], summary="Lister les machines virtuelles (pagine)",
            description="Jeton outil ou assistant informatique a portee globale (lecture tracee). Ordre : nom. La note n'est rendue que par la fiche.",
            responses=_erreurs({403: DROIT_INSUFFISANT, 503: LECTURE_503}), openapi_extra=_droit("vm_lecture"))
def list_vm_v1(request: Request, limit: int = Query(100, ge=1, le=500), offset: int = Query(0, ge=0, le=2_147_483_647),
               source_id: int | None = Query(None, ge=1, le=2_147_483_647),
               disparue: bool | None = Query(None, description="true : disparues seulement ; false : presentes"),
               auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
    auth.need("vm_lecture")
    _exiger_portee_globale(auth)
    reponse = vm_service.lister(session, source_id, disparue, limit, offset)
    _tracer_salaries(auth, request, "api_vm_liste_lue", [], lignes=len(reponse),
                     filtre=any((source_id is not None, disparue is not None)), objet="vm")
    return reponse


@router.get("/vm/sources", response_model=list[vm_service.VmSourceOut], summary="Sources des machines virtuelles",
            description="Jeton outil ou assistant informatique a portee globale (lecture tracee). Nombres de machines et de disparues par source.",
            responses=_erreurs({403: DROIT_INSUFFISANT, 503: LECTURE_503}), openapi_extra=_droit("vm_lecture"))
def list_vm_sources_v1(request: Request, auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
    auth.need("vm_lecture")
    _exiger_portee_globale(auth)
    reponse = vm_service.lister_sources(session)
    _tracer_salaries(auth, request, "api_vm_sources_lues", [], lignes=len(reponse), objet="vm")
    return reponse


@router.get("/vm/reglages", response_model=vm_service.RetentionVmOut,
            summary="Duree de conservation des machines virtuelles disparues",
            description="Jeton outil ou assistant informatique a portee globale (lecture tracee).",
            responses=_erreurs({403: DROIT_INSUFFISANT, 503: LECTURE_503}), openapi_extra=_droit("vm_lecture"))
def get_reglages_vm_v1(request: Request, auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
    auth.need("vm_lecture")
    _exiger_portee_globale(auth)
    reponse = {"mois": vm_service.retention_mois(session)}
    _tracer_salaries(auth, request, "api_vm_reglages_lus", [], lignes=1, objet="vm")
    return reponse


class ImportVmIn(vm_import.Demande):
    model_config = ConfigDict(extra="forbid")
    fichier: str = Field(min_length=1, max_length=2_900_000,
                         description="Export VMware (.xlsx, onglet vInfo) ou CSV au modele Kikan, en base64, 2 Mo au plus")


def _fichier_vm(data: ImportVmIn) -> bytes:
    try:
        brut = base64.b64decode(data.fichier, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise HTTPException(422, vm_import.BASE64_INVALIDE) from exc
    if len(brut) > vm_import.MAX_OCTETS_API:
        raise HTTPException(413, "Fichier de machines virtuelles trop volumineux (maximum 2 Mo)")
    return brut


_REPONSES_IMPORT_VM = {400: "Fichier refuse (illisible, a macros, sans colonne VM...)", 403: ECRITURE_REFUSEE,
                       404: INTROUVABLE, 409: "Source, apercu ou confirmation a revoir", 413: "Fichier trop volumineux",
                       422: "Donnees invalides"}
_DESCRIPTION_IMPORT_VM = ("Jeton outil a portee globale, avec vm_ecriture ET vm_lecture : l'apercu nomme les machines de "
                          "l'inventaire. Les avertissements sur le materiel restent a l'ecran.")


def _sans_materiel(resultat: dict) -> dict:
    """/v1 : jamais d'avertissement sur le materiel (autre droit)."""
    return {**resultat, "avertissements_materiel": []}


@router.post("/vm/import/apercu", response_model=vm_import.ImportVmOut,
             summary="Apercu de l'import d'un fichier de machines virtuelles (rien n'est ecrit)", description=_DESCRIPTION_IMPORT_VM,
             responses=_erreurs(_REPONSES_IMPORT_VM), openapi_extra=_droits_cumules("vm_ecriture", "vm_lecture"))
def apercu_import_vm_v1(request: Request, data: ImportVmIn, auth: ApiAuth = Depends(api_auth),
                        session: Session = Depends(get_session)):
    auth.need("vm_ecriture")
    auth.need("vm_lecture")  # l'apercu laisse lire les machines presentes : ecrire ne suffit pas
    _exiger_portee_globale(auth)
    resultat = vm_import.apercu(session, _fichier_vm(data), data, auth.scope)
    audit(auth.actor, "api_vm_import_simulation", target="vm", ip=client_ip(request))
    return _sans_materiel(resultat)


@router.post("/vm/import", response_model=vm_import.ImportVmOut, summary="Importer un fichier de machines virtuelles apres apercu",
             description=_DESCRIPTION_IMPORT_VM + " `attendu` = empreinte rendue par l'apercu ; aucune suppression.",
             responses=_erreurs(_REPONSES_IMPORT_VM), openapi_extra=_droits_cumules("vm_ecriture", "vm_lecture"))
def importer_vm_v1(request: Request, data: ImportVmIn, auth: ApiAuth = Depends(api_auth),
                   session: Session = Depends(get_session)):
    auth.need("vm_ecriture")
    auth.need("vm_lecture")  # l'apercu laisse lire les machines presentes : ecrire ne suffit pas
    _exiger_portee_globale(auth)
    resultat = vm_import.importer(session, _fichier_vm(data), data, auth.scope, auth.actor)
    audit(auth.actor, "api_vm_import", target=f"vm_sources/{resultat['source']['id']}", ip=client_ip(request),
          detail=vm_import.detail_trace(resultat["compte"]))
    return _sans_materiel(resultat)


@router.get("/vm/{vm_id}", response_model=vm_service.VmDetailOut, summary="Lire une machine virtuelle",
            description="Jeton outil ou assistant informatique a portee globale (lecture tracee).",
            responses=_erreurs({403: DROIT_INSUFFISANT, 404: INTROUVABLE, 503: LECTURE_503}), openapi_extra=_droit("vm_lecture"))
def get_vm_v1(request: Request, vm_id: int = Path(ge=1, le=2_147_483_647), auth: ApiAuth = Depends(api_auth),
              session: Session = Depends(get_session)):
    auth.need("vm_lecture")
    _exiger_portee_globale(auth)
    reponse = vm_service.fiche(session, vm_service.trouver(session, vm_id))
    _tracer_salaries(auth, request, "api_vm_lue", [], lignes=1, cible=vm_id, objet="vm")
    return reponse


@router.put("/vm/{vm_id}", response_model=vm_service.VmNoteOut, summary="Ecrire la note d'une machine virtuelle",
            description=("Note seule : tout autre champ est refuse (422). Jeton outil a portee globale ; jeton assistant : "
                         "refuse. ?dry_run=true simule sans ecrire. La reponse ne porte que id, note et simulation."),
            responses=_erreurs({403: ECRITURE_REFUSEE, 404: INTROUVABLE, 422: "Donnees invalides"}),
            openapi_extra=_droit("vm_ecriture"))
def noter_vm_v1(request: Request, data: vm_service.NoteVmIn, vm_id: int = Path(ge=1, le=2_147_483_647),
                dry_run: bool = False, auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
    auth.need("vm_ecriture")
    _exiger_portee_globale(auth)
    vm = vm_service.trouver(session, vm_id, verrou=not dry_run)
    if not dry_run:
        vm.note = data.note
        session.add(vm)
        session.commit()
    audit(auth.actor, "api_vm_note_simulation" if dry_run else "api_vm_note", target=f"vm/{vm_id}", ip=client_ip(request))
    return {"id": vm_id, "note": data.note, "simulation": dry_run}


# --- Veille CERT-FR : lecture seule ; valider ou ecarter un avis reste un geste humain a l'ecran ---

@router.get("/correctifs/avis", response_model=AvisProposesOut,
            summary="Lister les avis CERT-FR proposes par la veille (a valider ou ecartes)",
            description=("Droit correctifs_lecture. Avis publics du CERT-FR (Licence ouverte 2.0) : aucune portee d'entite et "
                         "aucun compte dans la reponse. Titre et resume sont du texte non fiable venu de l'exterieur."),
            responses=_erreurs({403: DROIT_INSUFFISANT, 422: "Parametre invalide"}),
            openapi_extra=_droit("correctifs_lecture"))
def list_avis_certfr_v1(statut: Literal["a_valider", "ecarte"] = "a_valider", limit: int = Query(50, ge=1, le=200),
                        offset: int = Query(0, ge=0, le=1_000_000), auth: ApiAuth = Depends(api_auth),
                        session: Session = Depends(get_session)):
    auth.need("correctifs_lecture")
    return certfr_veille_service.lister(session, statut, limit=limit, offset=offset)


# --- Source d'inventaire et de vulnerabilites (EDR, lot E2a) : jeton outil a portee globale, sans export de matrice ---

class ImportEdrIn(edr_import.DemandeImportEdr):
    model_config = ConfigDict(extra="forbid")
    fichier: str = Field(min_length=1, max_length=2_900_000,
                         description="Fichier CSV EDR en base64, 2 Mo au plus")


def _fichier_edr(data: ImportEdrIn) -> bytes:
    try:
        brut = base64.b64decode(data.fichier, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise HTTPException(422, edr_import.BASE64_INVALIDE) from exc
    if len(brut) > edr_import.MAX_OCTETS_API:
        raise HTTPException(422, edr_import.FICHIER_TROP_VOLUMINEUX)
    return brut


_REPONSES_IMPORT_EDR = {403: ECRITURE_REFUSEE, 404: INTROUVABLE, 409: "Source, apercu ou confirmation a revoir",
                        422: "Fichier ou donnees invalides", 503: LECTURE_503}
_DESCRIPTION_IMPORT_EDR = ("Jeton outil a portee globale, avec edr_ecriture ET edr_lecture. "
                           "Aucune matrice machines x CVE n'est exposee sur /v1.")


@router.get("/edr/reglages", response_model=edr_import.ReglagesEdrOut,
            response_model_exclude={"comptes_ignores"},
            summary="Lire les reglages globaux de la source EDR",
            description="Jeton outil a portee globale, droit edr_lecture. La liste comptes_ignores n'est pas renvoyee sur /v1 (consultable a l'ecran uniquement).",
            responses=_erreurs({403: DROIT_INSUFFISANT}), openapi_extra=_droit("edr_lecture"))
def get_reglages_edr_v1(auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
    auth.need("edr_lecture")
    _exiger_portee_globale(auth)
    return edr_socle.lire_reglages(session)


@router.put("/edr/reglages", response_model=edr_import.ReglagesEdrV1Out,
            response_model_exclude={"comptes_ignores"},
            summary="Modifier les reglages globaux de la source EDR",
            description="Jeton outil a portee globale, droit edr_ecriture. ?dry_run=true valide sans ecrire. "
                        "conservation_jours et conservation_sans_lecture_jours : allongement seulement par /v1 "
                        "(une baisse se fait a l'ecran, 422). suivre_dernier_utilisateur : coupure (false) seulement "
                        "par /v1 (l'activation se fait a l'ecran apres confirmation d'information des salaries, 422). "
                        "comptes_ignores reste accepte en entree (absent de la requete : liste inchangee) mais n'est "
                        "pas renvoye dans la reponse /v1, simulation comprise.",
            responses=_erreurs({403: ECRITURE_REFUSEE, 422: "Reglages invalides, baisse de conservation ou activation dernier utilisateur refusee", 503: LECTURE_503}),
            openapi_extra=_droit("edr_ecriture"))
def put_reglages_edr_v1(request: Request, data: edr_import.ReglagesEdrIn, dry_run: bool = False,
                        auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
    auth.need("edr_ecriture")
    _exiger_portee_globale(auth)
    valeurs = data.model_dump(exclude_unset=True)
    if valeurs.get("suivre_dernier_utilisateur") is True:
        raise HTTPException(
            422,
            "L'activation du suivi du dernier utilisateur se fait uniquement à l'écran, après confirmation de l'information préalable des salariés.",
        )
    if "correspondance_ou" in valeurs or "suivre_dernier_utilisateur" in valeurs:
        edr_socle.verrouiller_brique(session)
    appsettings.verrouiller(session, edr_socle.CLES_REGLAGES)
    avant = edr_socle.lire_reglages(session)
    reglages = edr_socle.enregistrer_reglages(session, valeurs)
    if any(champ in valeurs and reglages[champ] < avant[champ] for champ in edr_socle.DUREES_CONSERVATION):
        session.rollback()
        raise HTTPException(422, edr_import.BAISSE_CONSERVATION_A_L_ECRAN)
    if dry_run:
        session.rollback()
        return {**reglages, "simulation": True}
    detail = edr_import.detail_reglages(avant, reglages)
    if detail is None:
        session.rollback()
        return {**reglages, "simulation": False}
    try:
        audit_scelle(session, auth.actor, "api_edr_reglages", target="edr/reglages", ip=client_ip(request),
                     detail=detail)
        session.commit()
    except Exception:
        session.rollback()
        raise
    return {**reglages, "simulation": False}


@router.get("/edr/sources", response_model=list[edr_import.SourceEdrOut],
            summary="Lister les sources EDR et leurs compteurs",
            responses=_erreurs({403: DROIT_INSUFFISANT}), openapi_extra=_droit("edr_lecture"))
def list_sources_edr_v1(auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
    auth.need("edr_lecture")
    _exiger_portee_globale(auth)
    return edr_import.lister_sources(session)


@router.post("/edr/import/apercu", response_model=edr_import.ImportEdrOut,
             summary="Apercu de l'import d'un fichier CSV EDR (rien n'est ecrit)",
             description=_DESCRIPTION_IMPORT_EDR,
             responses=_erreurs(_REPONSES_IMPORT_EDR), openapi_extra=_droits_cumules("edr_ecriture", "edr_lecture"))
def apercu_import_edr_v1(request: Request, data: ImportEdrIn, auth: ApiAuth = Depends(api_auth),
                         session: Session = Depends(get_session)):
    auth.need("edr_ecriture")
    auth.need("edr_lecture")
    _exiger_portee_globale(auth)
    resultat = edr_import.apercu(session, _fichier_edr(data), data, max_octets=edr_import.MAX_OCTETS_API)
    audit(auth.actor, "api_edr_import_simulation", target="edr", ip=client_ip(request))
    return resultat


@router.post("/edr/import", response_model=edr_import.ImportEdrOut,
             summary="Importer un fichier CSV EDR apres apercu",
             description=_DESCRIPTION_IMPORT_EDR + " attendu = empreinte rendue par l'apercu.",
             responses=_erreurs(_REPONSES_IMPORT_EDR), openapi_extra=_droits_cumules("edr_ecriture", "edr_lecture"))
def importer_edr_v1(request: Request, data: ImportEdrIn, auth: ApiAuth = Depends(api_auth),
                    session: Session = Depends(get_session)):
    auth.need("edr_ecriture")
    auth.need("edr_lecture")
    _exiger_portee_globale(auth)
    return edr_import.importer(session, _fichier_edr(data), data, auth.actor,
                               max_octets=edr_import.MAX_OCTETS_API, action_audit="api_edr_import",
                               ip=client_ip(request))


@router.get("/edr/api/etat", response_model=edr_sync.EtatApiEdrOut,
            summary="Lire l'etat de la synchronisation API EDR",
            description="Jeton outil a portee globale, droit edr_lecture. Aucun secret ni liste de machines/CVE.",
            responses=_erreurs({403: DROIT_INSUFFISANT}), openapi_extra=_droit("edr_lecture"))
def get_etat_api_edr_v1(auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
    auth.need("edr_lecture")
    _exiger_portee_globale(auth)
    return edr_sync.lire_etat_api(session)


@router.post("/edr/api/synchroniser", status_code=202, response_model=edr_sync.LancementSynchroEdrOut,
             summary="Lancer une synchronisation API EDR en arriere-plan",
             description="Jeton outil a portee globale, droits edr_ecriture et edr_lecture. "
                         "Renvoie 202 immediatement (12 par heure par jeton) ; 409 si une synchronisation est deja en cours ou si l'alerte confirmee a change ; "
                         "422 si source desactivee, mode non API ou configuration incomplete ; 503 si le verrou est indisponible ; "
                         "l'adresse API reste modifiable uniquement a l'ecran.",
             responses=_erreurs({403: ECRITURE_REFUSEE, 409: "Synchronisation deja en cours ou alerte confirmee modifiee",
                                 422: "Source EDR desactivee, mode non API ou configuration incomplete",
                                 429: "Trop de synchronisations API EDR dans l'heure",
                                 503: "Service de synchronisation API EDR momentaneement indisponible"}),
             openapi_extra=_droits_cumules("edr_ecriture", "edr_lecture"))
def synchroniser_api_edr_v1(request: Request, data: edr_sync.SynchroniserEdrIn | None = None,
                            auth: ApiAuth = Depends(api_auth), session: Session = Depends(get_session)):
    auth.need("edr_ecriture")
    auth.need("edr_lecture")
    _exiger_portee_globale(auth)
    if not anti_flood.consommer(f"edr_api_sync:token:{auth.token.id}", edr_sync.SYNCHROS_PAR_HEURE):
        raise HTTPException(429, edr_sync.TROP_DE_SYNCHROS_MSG)
    confirmer = bool(data.confirmer_disparitions) if data is not None else False
    alerte_confirmee = (
        data.alerte_confirmee.model_dump()
        if data is not None and data.alerte_confirmee is not None
        else None
    )
    return edr_sync.lancer_synchro_arriere_plan(
        session,
        acteur=auth.actor,
        confirmer_disparitions=confirmer,
        alerte_confirmee=alerte_confirmee,
        action_audit="api_edr_sync",
        ip=client_ip(request),
    )


@router.get("/tickets/{reference}/correctif/propositions-edr", response_model=edr_propositions.PropositionsEdrOut,
            summary="Lister les propositions EDR d'un ticket de correctif (assistant informatique, lecture tracee)",
            description=("Assistant informatique uniquement (droit dedie edr_propositions_lecture, absent par defaut ; "
                         "jeton outil : 403). Refuse en 404 si le droit manque ou si le compte responsable du jeton "
                         "perd le role informatique ou est desactive. Kikan controle le jeton, pas la personne qui "
                         "parle a l'assistant : ce jeton est reserve a l'assistant du service informatique et ne doit "
                         "jamais etre mis dans l'assistant general."),
            responses=_erreurs({403: DROIT_INSUFFISANT + " ; jeton outil refuse (assistant informatique seulement) ; ou ticket de securite",
                                404: INTROUVABLE, 503: LECTURE_503}),
            openapi_extra=_droit("edr_propositions_lecture"))
def get_propositions_edr_v1(
    reference: str = ReferenceSansNul,
    page: int = Query(1, ge=1, le=10_000),
    par_page: int = Query(edr_propositions.PAR_PAGE_DEFAUT, ge=1, le=edr_propositions.PAR_PAGE_MAX),
    niveau: Literal["concerne_cve", "a_verifier_produit"] | None = Query(None),
    auth: ApiAuth = Depends(api_auth),
    session: Session = Depends(get_session),
):
    if not auth.assistant:
        raise HTTPException(403, "Lecture des propositions EDR réservée aux assistants informatique")
    if not auth.has("edr_propositions_lecture"):
        raise HTTPException(404, INTROUVABLE)
    responsable = postes_demandes.compte_createur(session, auth.token)
    if responsable is None or not responsable.actif or getattr(responsable.role, "value", responsable.role) != "informatique":
        raise HTTPException(404, INTROUVABLE)
    ticket = _ticket_by_ref(session, auth, reference)
    _refuser_si_securite(ticket)
    out = edr_propositions.lister_propositions(
        session,
        auth.account,
        ticket.id,
        scope=auth.scope,
        page=page,
        par_page=par_page,
        niveau_filtre=niveau,
        ip=auth.ip,
        acteur=auth.actor,
        tracer=False,
    )
    _auditer_lecture(
        auth,
        "edr_propositions_lecture",
        ticket.reference,
        detail=f"lignes={len(out.propositions)} total={out.total_propositions}",
    )
    return out


# Appareils d'un ticket de correctif : module a part, memes routeur et gardes (en fin de fichier, il reutilise les aides ci-dessus).
from . import api_v1_correctifs_appareils  # noqa: E402,F401
from . import api_v1_propositions  # noqa: E402,F401
from . import api_v1_edr_changements  # noqa: E402,F401
