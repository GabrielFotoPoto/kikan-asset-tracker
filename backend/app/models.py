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

from datetime import date, datetime, timedelta, timezone
from enum import Enum
from typing import Annotated, Optional

from pydantic import NaiveDatetime, PlainSerializer, field_validator
from sqlalchemy import BigInteger, Boolean, CheckConstraint, Date, ForeignKey, Index, Integer, String, Text, UniqueConstraint, event, func, literal_column, select, text, update
from sqlalchemy import inspect as sa_inspect
from sqlalchemy.orm import Session as SASession, object_session
from sqlalchemy.orm.attributes import set_committed_value
from sqlmodel import JSON, Column, Field, SQLModel

from . import jetons_duree


def utcnow() -> datetime:
    """Heure UTC naive (stockage sans fuseau, coherent avec la base)."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _iso_utc_z(v: datetime):
    """Heure UTC (stockee sans fuseau) en ISO 8601 avec le suffixe Z ; jamais +00:00, que frontend/src/support.js:84
    ne reconnait pas et auquel il ajouterait un second suffixe.

    Pas de `return_type` : le serialiseur renvoie un texte, et declarer `datetime` ferait journaliser un
    `PydanticSerializationUnexpectedValue` a chaque reponse ; le champ reste `datetime` dans le contrat OpenAPI."""
    return (v.astimezone(timezone.utc) if v.tzinfo else v.replace(tzinfo=timezone.utc)).isoformat().replace("+00:00", "Z")


# Type de sortie commun des horodatages de l'API /v1 : le stockage et les entrees restent en UTC sans fuseau
# (NaiveDatetime), seule la reponse porte le suffixe Z. Le schema OpenAPI reste "date-time".
HorodatageUTC = Annotated[datetime, PlainSerializer(_iso_utc_z, when_used="json")]


# --- Longueurs maximales (validation a la saisie ; la base reste non bornee pour ne jamais rejeter une donnee existante) ---

def _borne(value, champ: str, limites: dict):
    """Refuse (422) une chaine plus longue que la limite du champ ; None et non-chaines passent."""
    limite = limites.get(champ)
    if isinstance(value, str) and limite and len(value) > limite:
        raise ValueError(f"{champ} : {limite} caractères maximum")
    return value


# --- Enumerations ---

class EmployeeStatus(str, Enum):
    prevu = "prevu"
    actif = "actif"
    en_depart = "en_depart"
    sorti = "sorti"


class AssetStatus(str, Enum):
    stock = "stock"
    affecte = "affecte"
    rendu = "rendu"
    reforme = "reforme"
    non_restitue = "non_restitue"


MOTIFS_NON_RESTITUTION = (
    "perte",
    "vol",
    "refus_de_restituer",
    "salarie_injoignable",
    "autre",
)


class Role(str, Enum):
    rh = "rh"
    informatique = "informatique"
    lecture = "lecture"
    demandeur = "demandeur"


# --- Entites (filiales) ---

class EntiteBase(SQLModel):
    code: str = Field(index=True)
    nom: str
    code_parent: Optional[str] = None
    actif: bool = True

    @field_validator("code", "nom", "code_parent")
    @classmethod
    def _longueurs(cls, v, info):
        return _borne(v, info.field_name, {"code": 50, "nom": 200, "code_parent": 50})


class Entite(EntiteBase, table=True):
    __table_args__ = (Index("uq_entite_code", "code", unique=True),)
    id: Optional[int] = Field(default=None, primary_key=True)


# --- Utilisateurs (salaries) ---

class UserBase(SQLModel):
    matricule: Optional[str] = Field(default=None, index=True)
    nom: str
    prenom: str
    entite_id: Optional[int] = Field(default=None, index=True, foreign_key="entite.id")
    email: Optional[str] = None
    service: Optional[str] = None
    statut: EmployeeStatus = EmployeeStatus.actif
    date_arrivee: Optional[date] = None
    date_sortie: Optional[date] = None
    acronyme: Optional[str] = None    # 3 lettres (nom des PDF scelles) ; propose a partir du prenom et du nom, modifiable

    @field_validator("matricule", "nom", "prenom", "email", "service")
    @classmethod
    def _longueurs(cls, v, info):
        return _borne(v, info.field_name, {"matricule": 50, "nom": 200, "prenom": 200, "email": 200, "service": 100})

    @field_validator("acronyme", mode="before")
    @classmethod
    def _acronyme(cls, v):
        from .docname import normaliser_acronyme
        return normaliser_acronyme(v)


JOURS_PREMIERE_LIAISON = 90
LIAISONS_ANNULEES = "premieres_liaisons_annulees"   # session.info : fiches dont la trace reste a ecrire


def _premiere_liaison_depuis(arrivee: date | None, jours: int | None = None) -> date:
    """Duree initiale de premiere connexion (90 jours par defaut), comptee depuis l'arrivee si elle est a venir."""
    from .docname import jour_local
    delai = timedelta(days=JOURS_PREMIERE_LIAISON if jours is None else jours)
    return min(max(jour_local(), arrivee or date.min), date.max - delai) + delai


def _premiere_liaison_initiale(contexte) -> date | None:
    """Valeur posee a l'insertion, quel que soit le chemin (ecran, import, connecteur, /v1). Aucune pour une fiche creee en
    depart ou sortie."""
    from . import durees_connexion
    valeurs = contexte.get_current_parameters()
    if valeurs["statut"] in (EmployeeStatus.en_depart, EmployeeStatus.sorti):
        return None
    jours = durees_connexion.premiere_liaison_initiale_jours_connexion(getattr(contexte, "connection", None))
    return _premiere_liaison_depuis(valeurs.get("date_arrivee"), jours=jours)


class User(UserBase, table=True):
    __tablename__ = "users"
    __table_args__ = (Index("uq_users_matricule_lower", func.lower(literal_column("matricule")), unique=True,
                            postgresql_where=text("matricule IS NOT NULL AND matricule <> ''")),)
    id: Optional[int] = Field(default=None, primary_key=True)
    compteur_documents: int = 0       # numero du dernier document scelle de ce salarie (jamais reutilise)
    # Poste occupe (lot 0b-2) : code de la liste fermee `postes`, facultatif. La cle etrangere suit un changement de code.
    code_poste: Optional[str] = Field(default=None, sa_column=Column(
        String(30), ForeignKey("postes.code", onupdate="CASCADE", ondelete="RESTRICT"), index=True, nullable=True))
    # Regle de premiere connexion (premiere_liaison.py). exclude : jamais dans une reponse, quel que soit le role.
    premiere_liaison_jusqu_au: Optional[date] = Field(
        default=None, exclude=True, sa_column=Column(Date, default=_premiere_liaison_initiale, nullable=True))
    # Vrai : la date vient d'une autorisation de l'informatique, donnee pour l'e-mail et le matricule verifies.
    premiere_liaison_autorisee: bool = Field(
        default=False, exclude=True, sa_column=Column(Boolean, nullable=False, server_default=text("false")))
    cree_le: NaiveDatetime = Field(default_factory=utcnow)
    maj_le: NaiveDatetime = Field(default_factory=utcnow)


def _meme_identifiant(avant: str | None, apres: str | None) -> bool:
    return (avant or "").strip().lower() == (apres or "").strip().lower()


@event.listens_for(User, "before_update")
def _premiere_liaison_suit_la_fiche(_mapper, connexion, cible: User) -> None:
    """Quel que soit le chemin d'ecriture, tant que la date limite n'est ni absente ni depassee (jamais rouverte ici) :
    - autorisation de l'informatique : valable pour l'e-mail et le matricule verifies, annulee si l'un d'eux change ;
    - delai normal : arrete (fiche a valider) si un e-mail ou un matricule deja rempli change ou est vide, ou si l'un d'eux est
      rempli alors que la fiche a deja un compte du portail ;
    - delai normal d'une fiche encore prevue : la date suit l'arrivee ; passee, du jour ou retiree, elle ne l'allonge jamais."""
    from .docname import jour_local
    etat = sa_inspect(cible).attrs
    if (not any(getattr(etat, champ).history.has_changes() for champ in ("email", "matricule", "date_arrivee"))
            or etat.premiere_liaison_jusqu_au.history.has_changes()):
        return
    # Valeurs enregistrees, relues sous le verrou de la fiche : l'objet peut dater d'avant une autorisation ou une connexion.
    table, aujourd_hui = User.__table__, jour_local()
    avant = connexion.execute(select(table.c.statut, table.c.date_arrivee, table.c.email, table.c.matricule,
                                     table.c.premiere_liaison_jusqu_au, table.c.premiere_liaison_autorisee).where(
        table.c.id == cible.id).with_for_update(key_share=True)).one()
    limite = avant.premiere_liaison_jusqu_au
    if limite is None or limite < aujourd_hui:
        return
    autorisee = avant.premiere_liaison_autorisee
    # Sans autorisation, un champ vide rempli pour la premiere fois ne compte que si la fiche a deja un compte du portail.
    ecarts = [ancien for ancien, recu in ((avant.email, cible.email), (avant.matricule, cible.matricule))
              if not _meme_identifiant(ancien, recu)]
    crees = [o.id for o in object_session(cible).new if isinstance(o, Account) and o.id is not None]   # ecrits avec la fiche : pas "deja" la
    if ecarts and (autorisee or any((ancien or "").strip() for ancien in ecarts) or connexion.execute(select(Account.id).where(
            Account.user_id == cible.id, Account.role == Role.demandeur,
            Account.id.notin_(crees)).limit(1)).first()):
        nouvelle = None
        object_session(cible).info.setdefault(LIAISONS_ANNULEES, set()).add(cible.id)   # tracee a la validation
    elif not autorisee and avant.statut == EmployeeStatus.prevu and avant.date_arrivee != cible.date_arrivee:
        from . import durees_connexion
        jours = durees_connexion.premiere_liaison_initiale_jours_connexion(connexion)
        suivie = _premiere_liaison_depuis(cible.date_arrivee, jours=jours)
        a_venir = cible.date_arrivee is not None and cible.date_arrivee > aujourd_hui
        nouvelle = suivie if a_venir else min(limite, suivie)
    else:
        return
    # Ecriture directe : sur un objet lu plus tot, une valeur identique a l'ancienne ne serait pas envoyee.
    valeurs = {"premiere_liaison_jusqu_au": nouvelle, "premiere_liaison_autorisee": False}
    connexion.execute(update(table).where(table.c.id == cible.id).values(**valeurs))
    for champ, valeur in valeurs.items():
        set_committed_value(cible, champ, valeur)


@event.listens_for(SASession, "before_commit")
def _tracer_les_liaisons_annulees(session: SASession) -> None:
    """Dans la meme transaction, en dernier (rang 8). Une ecriture abandonnee entre-temps (point de sauvegarde, simulation) a garde
    son autorisation : pas de trace."""
    if session.in_nested_transaction():
        return
    session.flush()
    for user_id in sorted(session.info.pop(LIAISONS_ANNULEES, ())):
        if session.scalar(select(User.id).where(User.id == user_id, User.premiere_liaison_jusqu_au.is_(None))):
            from .audit_chaine import ecrire_entree
            ecrire_entree(session, "systeme", "premiere_liaison_annulee", target=f"users/{user_id}", detail="e-mail ou matricule modifie")


# --- Actifs (materiel) ---

class AssetBase(SQLModel):
    identifiant_interne: Optional[str] = Field(default=None, index=True)
    type: Optional[str] = None
    marque: Optional[str] = Field(default=None, index=True)
    modele: Optional[str] = Field(default=None, index=True)
    numero_serie: Optional[str] = Field(default=None, index=True)
    date_achat: Optional[date] = None
    fin_garantie: Optional[date] = None
    echeance_renouvellement: Optional[date] = None
    statut: AssetStatus = AssetStatus.stock
    source: str = "manuel"
    id_externe: Optional[str] = None
    entite_id: Optional[int] = Field(default=None, index=True, foreign_key="entite.id")
    notes: Optional[str] = None

    @field_validator("identifiant_interne", "type", "marque", "modele", "numero_serie", "source", "id_externe", "notes")
    @classmethod
    def _longueurs(cls, v, info):
        return _borne(v, info.field_name, {"identifiant_interne": 100, "type": 100, "marque": 100, "modele": 100,
                                           "numero_serie": 100, "source": 50, "id_externe": 100, "notes": 2000})


class Asset(AssetBase, table=True):
    __tablename__ = "assets"
    __table_args__ = (
        Index("uq_assets_numero_serie_lower", func.lower(literal_column("numero_serie")), unique=True,
              postgresql_where=text("numero_serie IS NOT NULL AND numero_serie <> ''")),
        Index("uq_assets_identifiant_interne_lower", func.lower(literal_column("identifiant_interne")), unique=True,
              postgresql_where=text("identifiant_interne IS NOT NULL AND identifiant_interne <> ''")),
    )
    id: Optional[int] = Field(default=None, primary_key=True)
    cree_le: NaiveDatetime = Field(default_factory=utcnow)
    maj_le: NaiveDatetime = Field(default_factory=utcnow)


# --- Applications ---

class ApplicationBase(SQLModel):
    nom: str = Field(index=True)
    description: Optional[str] = None
    entite_id: Optional[int] = Field(default=None, index=True, foreign_key="entite.id")
    actif: bool = True

    @field_validator("nom", "description")
    @classmethod
    def _longueurs(cls, v, info):
        return _borne(v, info.field_name, {"nom": 200, "description": 2000})


class Application(ApplicationBase, table=True):
    __tablename__ = "applications"
    __table_args__ = (CheckConstraint("revue_periode_mois IN (1, 3, 6, 12)", name="ck_applications_revue_periode_mois"),)
    id: Optional[int] = Field(default=None, primary_key=True)
    # Periode de revue propre (#238, etape 2) : vide = periode globale. Hors d'ApplicationBase : elle ne se change que par
    # PUT /parametres/revue-acces/applications/{id} (informatique, confirmation, audit), jamais par le formulaire du catalogue.
    revue_periode_mois: Optional[int] = None


# --- Acces applicatifs (relation plusieurs-a-plusieurs) ---

class UserApplication(SQLModel, table=True):
    __tablename__ = "user_applications"
    id: Optional[int] = Field(default=None, primary_key=True)
    user_id: int = Field(foreign_key="users.id", index=True)
    application_id: int = Field(foreign_key="applications.id", index=True)
    acces: bool = True
    note: Optional[str] = None
    attribue_par: Optional[str] = None
    date_maj: NaiveDatetime = Field(default_factory=utcnow)


# --- Affectations / remises ---

class Assignment(SQLModel, table=True):
    __tablename__ = "assignments"
    id: Optional[int] = Field(default=None, primary_key=True)
    user_id: int = Field(foreign_key="users.id", index=True)
    date_remise: NaiveDatetime = Field(default_factory=utcnow)
    date_restitution: Optional[NaiveDatetime] = None
    policy_id: Optional[int] = Field(default=None, index=True, foreign_key="policies.id")
    statut: str = "en_cours"
    cree_par: Optional[str] = None
    type: str = "remise"          # remise | echange (renouvellement : remise du nouveau materiel et restitution de l'ancien)


class AssignmentAsset(SQLModel, table=True):
    __tablename__ = "assignment_assets"
    assignment_id: int = Field(foreign_key="assignments.id", primary_key=True)
    asset_id: int = Field(index=True, foreign_key="assets.id", primary_key=True)
    date_retour: Optional[NaiveDatetime] = None   # restitution de cet actif (l'affectation, elle, ne se cloture que lorsque tout est rendu)
    non_restitue_le: Optional[NaiveDatetime] = None   # constat d'impossibilite de restitution (lot 1bis)
    motif_non_restitution: Optional[str] = None      # motif parmi MOTIFS_NON_RESTITUTION


class EcheanceReport(SQLModel, table=True):
    """Historique des reports (ou avancements) d'echeance de renouvellement d'un materiel : l'informatique decide quand renouveler."""
    __tablename__ = "echeance_reports"
    id: Optional[int] = Field(default=None, primary_key=True)
    asset_id: int = Field(foreign_key="assets.id", index=True)
    ancienne: Optional[date] = None
    nouvelle: Optional[date] = None   # vide : plus de renouvellement prevu
    motif: Optional[str] = None
    par: Optional[str] = None
    le: NaiveDatetime = Field(default_factory=utcnow)


class EchangeRetour(SQLModel, table=True):
    """Materiel ancien restitue lors d'un echange (renouvellement) : rattache a l'affectation de l'echange, avec son devenir."""
    __tablename__ = "echange_retours"
    assignment_id: int = Field(foreign_key="assignments.id", primary_key=True)
    asset_id: int = Field(index=True, foreign_key="assets.id", primary_key=True)
    destination: str = "rendu"    # rendu | stock | reforme


class Signature(SQLModel, table=True):
    __tablename__ = "signatures"
    id: Optional[int] = Field(default=None, primary_key=True)
    assignment_id: int = Field(foreign_key="assignments.id", index=True)
    signataire: Optional[str] = None
    methode: Optional[str] = None
    horodatage: Optional[NaiveDatetime] = None
    empreinte_doc: Optional[str] = None
    audit_json: Optional[dict] = Field(default=None, sa_column=Column(JSON))
    ged_reference: Optional[str] = None


class PreparationMouvement(SQLModel, table=True):
    """Preparation d'un echange ou d'une restitution en attente de signature humaine sur tablette (#745).
    Ne mute aucun materiel ni besoin avant la signature."""
    __tablename__ = "preparations_mouvement"
    id: Optional[int] = Field(default=None, primary_key=True)
    type: str = Field(index=True)                       # echange | restitution
    statut: str = Field(default="a_signer", index=True) # a_signer | signee | annulee | expiree
    user_id: int = Field(foreign_key="users.id", index=True)
    nouveaux_ids_json: list[int] = Field(default_factory=list, sa_column=Column(JSON, nullable=False))
    anciens_json: list[dict] = Field(default_factory=list, sa_column=Column(JSON, nullable=False))
    besoin_ids_json: list[int] = Field(default_factory=list, sa_column=Column(JSON, nullable=False))
    joindre_charte: bool = False
    policy_id: Optional[int] = Field(default=None, foreign_key="policies.id", index=True)
    note: Optional[str] = None
    empreinte_etat: str
    cree_par: str
    cree_le: NaiveDatetime = Field(default_factory=utcnow)
    expire_le: NaiveDatetime = Field(index=True)
    traite_le: Optional[NaiveDatetime] = None
    traite_par: Optional[str] = None
    assignment_id: Optional[int] = Field(default=None, foreign_key="assignments.id", index=True)


class PreparationActif(SQLModel, table=True):
    """Actifs impliques dans une preparation de mouvement (indexation des doublons et badge 'Prepare pour un echange')."""
    __tablename__ = "preparation_actifs"
    preparation_id: int = Field(foreign_key="preparations_mouvement.id", primary_key=True)
    asset_id: int = Field(foreign_key="assets.id", primary_key=True, index=True)
    role: str                                           # nouveau | ancien
    destination: Optional[str] = None                   # rendu | stock | reforme (pour ancien)


# --- Parametrage ---

class Policy(SQLModel, table=True):
    """Charte informatique deposee (PDF, Markdown ou Word). Portee : globale (entite_id vide) ou propre
    a une entite. Une seule version active par portee ; les anciennes sont archivees, jamais supprimees."""
    __tablename__ = "policies"
    __table_args__ = (
        Index("uq_policy_active_scope", func.coalesce(literal_column("entite_id"), 0), unique=True,
              postgresql_where=text("statut = 'active'")),
    )
    id: Optional[int] = Field(default=None, primary_key=True)
    version: str
    texte: Optional[str] = None  # ancien format (texte brut), conserve pour compatibilite
    date_version: Optional[date] = None
    titre: Optional[str] = None
    entite_id: Optional[int] = Field(default=None, index=True, foreign_key="entite.id")
    format_source: Optional[str] = None   # pdf | markdown | docx
    statut: str = "active"                # active | archivee
    fichier_ref: Optional[str] = None     # PDF normalise (reference de stockage)
    sha256: Optional[str] = None          # empreinte du PDF normalise
    source_ref: Optional[str] = None      # fichier d'origine tel que depose
    source_sha256: Optional[str] = None
    source_nom: Optional[str] = None
    nb_pages: Optional[int] = None
    depose_par: Optional[str] = None
    depose_le: Optional[NaiveDatetime] = None


class AssetType(SQLModel, table=True):
    """Type d'actif (liste de parametrage) : propose dans les menus, enrichie automatiquement."""
    __tablename__ = "asset_types"
    __table_args__ = (Index("uq_asset_types_nom_lower", func.lower(literal_column("nom")), unique=True),)
    id: Optional[int] = Field(default=None, primary_key=True)
    nom: str = Field(index=True)
    actif: bool = True


class CoutRemplacement(SQLModel, table=True):
    """Cout de remplacement estime (C3) : par type de materiel, avec exception possible pour une marque et un modele.

    Le montant est en centimes d'euro (entier : pas d'arrondi flottant). Une ligne sans marque ni modele vaut pour tout le type ;
    une ligne avec marque et modele l'emporte sur elle pour ce modele precis."""
    __tablename__ = "couts_remplacement"
    __table_args__ = (Index("uq_couts_remplacement_cle", func.lower(literal_column("type")),
                            func.lower(func.coalesce(literal_column("marque"), "")),
                            func.lower(func.coalesce(literal_column("modele"), "")), unique=True),)
    id: Optional[int] = Field(default=None, primary_key=True)
    type: str = Field(index=True)
    marque: Optional[str] = None
    modele: Optional[str] = None
    montant_centimes: int
    maj_le: NaiveDatetime = Field(default_factory=utcnow)
    maj_par: Optional[str] = None


class BesoinCategorie(SQLModel, table=True):
    """Categorie de besoin (liste de parametrage, geree par l'informatique) : ce que les RH cochent a l'arrivee d'un salarie.

    Une categorie decrit un usage (ex. "PC portable avec pave numerique", "Smartphone Apple"), jamais une marque ni un modele :
    l'informatique choisit le materiel precis, selon le stock, au moment de la remise."""
    __tablename__ = "besoin_categories"
    __table_args__ = (Index("uq_besoin_categories_nom_lower", func.lower(literal_column("nom")), unique=True),)
    id: Optional[int] = Field(default=None, primary_key=True)
    nom: str = Field(index=True)
    actif: bool = True
    # Gammes proposees aux RH pour cette categorie (ex. Normal, Pro, XL) : liste geree par l'informatique ; vide = aucune.
    gammes: Optional[list] = Field(default=None, sa_column=Column(JSON))


class Service(SQLModel, table=True):
    """Service ou departement (liste globale de parametrage)."""
    __tablename__ = "services"
    __table_args__ = (Index("uq_services_nom_lower", func.lower(literal_column("nom")), unique=True),)
    id: Optional[int] = Field(default=None, primary_key=True)
    nom: str = Field(index=True)
    actif: bool = True


class Poste(SQLModel, table=True):
    """Poste de la liste fermee (lot 0b-2) : gere par le role informatique, jamais cree a la saisie ni par l'API.

    code : cle des echanges (API, script AD, guide LLM), [A-Z0-9-] ; un changement de code garde l'ancien en alias.
    alias : autres noms du poste et anciens codes, acceptes a la recherche et en ecriture. Desactive plutot que supprime."""
    __tablename__ = "postes"
    id: Optional[int] = Field(default=None, primary_key=True)
    code: str = Field(sa_column=Column(String(30), unique=True, index=True, nullable=False))
    libelle: str = Field(max_length=100)
    alias: Optional[list] = Field(default=None, sa_column=Column(JSON))
    actif: bool = True
    cree_le: NaiveDatetime = Field(default_factory=utcnow)
    maj_le: NaiveDatetime = Field(default_factory=utcnow)


class PosteDemande(SQLModel, table=True):
    """Demande d'ajout de poste (lot 0b-2) : venue d'un compte ou d'un jeton d'API, traitee par le role informatique.

    Ne memorise aucun salarie. statut : en_attente | acceptee | refusee | annulee (retiree par le demandeur). vu_le : le compte demandeur a ete prevenu du
    traitement (notification dans l'application). Demandes traitees purgees apres la duree reglee N (12 mois par defaut,
    postes_demandes.purger) ; en attente : max(N, 12) mois apres cree_le."""
    __tablename__ = "poste_demandes"
    # Une seule demande en attente par libelle (casse ignoree) : filet de securite du controle applicatif (sans accents ni casse).
    __table_args__ = (Index("uq_poste_demandes_en_attente", func.lower(literal_column("libelle_propose")), unique=True,
                            postgresql_where=text("statut = 'en_attente'")),)
    id: Optional[int] = Field(default=None, primary_key=True)
    libelle_propose: str = Field(max_length=100)
    motif: Optional[str] = Field(default=None, max_length=200)
    statut: str = Field(default="en_attente", index=True, max_length=16)
    demande_par_account_id: Optional[int] = Field(
        default=None, sa_column=Column(Integer, ForeignKey("accounts.id", ondelete="SET NULL"), index=True, nullable=True))
    demande_par_token_id: Optional[int] = Field(
        default=None, sa_column=Column(Integer, ForeignKey("api_tokens.id", ondelete="SET NULL"), index=True, nullable=True))
    cree_le: NaiveDatetime = Field(default_factory=utcnow)
    traite_par_account_id: Optional[int] = Field(
        default=None, sa_column=Column(Integer, ForeignKey("accounts.id", ondelete="SET NULL"), index=True, nullable=True))
    traite_le: Optional[NaiveDatetime] = None
    commentaire: Optional[str] = Field(default=None, max_length=200)
    code_poste_cree: Optional[str] = Field(default=None, max_length=30)
    vu_le: Optional[NaiveDatetime] = None


class Account(SQLModel, table=True):
    __tablename__ = "accounts"
    __table_args__ = (
        Index("uq_accounts_username_lower", func.lower(literal_column("username")), unique=True),
        Index("uq_accounts_user_id", "user_id", unique=True),
        Index("ix_accounts_external_uid", "external_uid", unique=True),
    )
    id: Optional[int] = Field(default=None, primary_key=True)
    username: str = Field(index=True)
    role: Role = Role.informatique
    actif: bool = True
    hashed_password: str = ""
    nom_affiche: Optional[str] = None            # compte nominatif : nom de la personne
    email: Optional[str] = None
    must_change_password: bool = False           # mot de passe provisoire a remplacer
    token_epoch: int = 0                         # incremente pour revoquer les sessions ouvertes
    derniere_connexion: Optional[NaiveDatetime] = None
    source_auth: str = "local"                   # local | sso (Microsoft 365) | ldap (Active Directory)
    sso_oid: Optional[str] = Field(default=None, unique=True)  # identifiant stable Entra (jamais l'e-mail)
    sso_upn: Optional[str] = None                # nom d'utilisateur Microsoft (liaison ou dernier connu)
    external_uid: Optional[str] = Field(default=None, max_length=255)  # identifiant stable AD/LDAP (objectGUID)
    secours: bool = False                        # compte local de secours (connexion par mot de passe autorisee)
    # Portee (comptes RH et lecture) : globale, ou limitee aux entites de `account_scopes` et a leurs sous-entites.
    # Les comptes informatique sont TOUJOURS globaux (administrateurs), quelle que soit cette valeur.
    portee_globale: bool = True
    user_id: Optional[int] = Field(
        default=None,
        sa_column=Column(Integer, ForeignKey("users.id", name="fk_accounts_user_id_users", ondelete="SET NULL"), nullable=True),
    )  # obligatoire pour demandeur

    @property
    def sso_lie(self) -> bool:
        return bool(self.sso_oid)


class AccountScope(SQLModel, table=True):
    """Entites auxquelles un compte RH ou lecture est limite (leurs sous-entites sont incluses)."""
    __tablename__ = "account_scopes"
    account_id: int = Field(foreign_key="accounts.id", primary_key=True)
    entite_id: int = Field(index=True, foreign_key="entite.id", primary_key=True)


class RevokedToken(SQLModel, table=True):
    """Jeton de session ferme a la deconnexion : refuse jusqu'a son expiration naturelle, puis la ligne est purgee.
    Seul l'identifiant aleatoire du jeton (jti) est conserve : aucune donnee personnelle."""
    __tablename__ = "revoked_tokens"
    jti: str = Field(primary_key=True)
    expire_le: NaiveDatetime = Field(index=True)


class PasswordResetToken(SQLModel, table=True):
    """Lien de reinitialisation du mot de passe : usage unique, duree reglable (30 minutes par defaut) ; seule l'empreinte SHA-256 est stockee."""
    __tablename__ = "password_reset_tokens"
    id: Optional[int] = Field(default=None, primary_key=True)
    account_id: int = Field(foreign_key="accounts.id", index=True)
    token_hash: str = Field(index=True, unique=True)
    cree_le: NaiveDatetime = Field(default_factory=utcnow)
    expire_le: NaiveDatetime
    utilise_le: Optional[NaiveDatetime] = None


class RevueAcces(SQLModel, table=True):
    """Campagne de revue des droits d'acces (ISO 27001 A.5.18) : lancee a la demande par l'informatique, cloturee par un rapport PDF scelle."""
    __tablename__ = "revues_acces"
    id: Optional[int] = Field(default=None, primary_key=True)
    titre: str
    statut: str = "en_cours"                      # en_cours | cloturee
    cree_le: NaiveDatetime = Field(default_factory=utcnow)
    cree_par: Optional[str] = None
    echeance: Optional[date] = None
    perimetre: Optional[dict] = Field(default=None, sa_column=Column(JSON))   # {"entites": [id...], "applications": [id...]} (vide = tout)
    cloture_le: Optional[NaiveDatetime] = None
    cloture_par: Optional[str] = None
    rapport_ref: Optional[str] = None             # reference de stockage du PDF scelle
    rapport_empreinte: Optional[str] = None       # SHA-256 du PDF scelle


class RevueLigne(SQLModel, table=True):
    """Un acces a revoir. Sans cle etrangere vers le salarie ni l'acces : la purge RGPD supprime les lignes d'un salarie sans bloquer ;
    le rapport scelle ne reprend que le matricule (pas de nom)."""
    __tablename__ = "revue_lignes"
    id: Optional[int] = Field(default=None, primary_key=True)
    revue_id: int = Field(foreign_key="revues_acces.id", index=True)
    user_id: int = Field(index=True)
    user_application_id: Optional[int] = None
    entite_id: Optional[int] = Field(default=None, index=True)   # entite du salarie au lancement (cloisonnement)
    matricule: Optional[str] = None
    application: str
    note: Optional[str] = None
    anomalie: Optional[str] = None
    decision: str = Field(default="a_traiter", index=True)       # a_traiter | maintenu | a_retirer
    commentaire: Optional[str] = None
    decide_par: Optional[str] = None
    decide_le: Optional[NaiveDatetime] = None
    retrait: Optional[str] = None                 # None | a_faire | fait (retrait confirme dans le systeme concerne)
    retrait_par: Optional[str] = None
    retrait_le: Optional[NaiveDatetime] = None


class ImportLot(SQLModel, table=True):
    """Un import reel (page Import) : ce qu'il a cree, pour pouvoir l'annuler tant que rien n'en depend."""
    __tablename__ = "import_lots"
    id: Optional[int] = Field(default=None, primary_key=True)
    kind: str
    cree_le: NaiveDatetime = Field(default_factory=utcnow)
    cree_par: Optional[str] = None
    sha256: Optional[str] = None
    nb_creees: int = 0
    elements: Optional[dict] = Field(default=None, sa_column=Column(JSON))   # {"ids": {type: [id...]}, "statuts_actifs": {id: statut}}
    statut: str = "actif"                                                    # actif | annule
    annule_le: Optional[NaiveDatetime] = None
    annule_par: Optional[str] = None


class PurgeDocument(SQLModel, table=True):
    """PDF d'un salarie purge : suivi jusqu'a sa suppression definitive (aucune donnee du salarie en base, seulement la reference technique).

    statut : a_deplacer (deplacement vers la quarantaine a reessayer), quarantaine (dossier A_PURGER du partage, supprime a l'echeance),
    ged_a_supprimer (SharePoint / DocuWare : a supprimer par l'equipe de la GED, puis a confirmer)."""
    __tablename__ = "purge_documents"
    id: Optional[int] = Field(default=None, primary_key=True)
    reference: str                                    # reference d'origine (moteur:cle)
    reference_quarantaine: Optional[str] = None
    moteur: str
    statut: str = Field(index=True)
    type_doc: str = Field(default="pdf_scelle", index=True, max_length=24)  # pdf_scelle | piece_jointe
    empreinte: Optional[str] = None                   # SHA-256 du PDF (preuve de l'existence sans donnee personnelle)
    cree_le: NaiveDatetime = Field(default_factory=utcnow)
    echeance: date


class ApiToken(SQLModel, table=True):
    """Jeton d'acces de l'API d'integration (/v1) : stocke uniquement sous forme d'empreinte SHA-256."""
    __tablename__ = "api_tokens"
    id: Optional[int] = Field(default=None, primary_key=True)
    nom: str
    token_hash: str = Field(index=True, unique=True)
    prefixe: str                       # debut du jeton, pour le reconnaitre dans la liste (jamais le jeton entier)
    source: str                        # etiquette du systeme d'origine (ex. glpi) : cle des liens d'identifiants externes
    droits: str                        # assets_lecture, assets_ecriture, users_lecture, users_ecriture (separes par des virgules)
    portee_globale: bool = False
    # Mode strict : une valeur hors referentiel (service, type) est refusee au lieu d'etre ajoutee a la liste. Faux pour les jetons
    # d'avant la migration 0031 ; vrai par defaut a la creation d'un jeton neuf (routers/integrations.py).
    mode_strict: bool = False
    # Usage "assistant" (lot 0c) : toute ecriture attend le clic de la personne qui a delegue la conversation (confirmation
    # prouvee cote serveur). Faux pour les jetons d'avant la migration 0034 (usage "outil", aucune rupture) ; passage
    # outil -> assistant possible, jamais l'inverse. roles_delegants : roles autorises a confier une conversation.
    confirmation_requise: bool = False
    roles_delegants: Optional[str] = Field(default=None, max_length=50)
    # Hebergement (migration 0038) : "local" = brique d'IA de l'organisation, acceptee seulement depuis ips_autorisees
    # (obligatoire) ; "externe" (defaut, jetons d'avant la migration) : ips_autorisees facultative, refus hors liste si
    # elle existe. Liste CIDR normalisee, separee par des virgules (jetons_reseau). Modifiable seulement pour restreindre.
    hebergement: str = Field(default="externe", max_length=10, sa_column_kwargs={"server_default": "externe"})
    ips_autorisees: Optional[str] = Field(default=None, max_length=1000)
    expire_le: date
    actif: bool = True
    cree_par: Optional[str] = None
    cree_par_account_id: Optional[int] = Field(
        default=None, sa_column=Column(Integer, ForeignKey("accounts.id", ondelete="SET NULL"), index=True, nullable=True),
    )
    cree_le: NaiveDatetime = Field(default_factory=utcnow)
    derniere_utilisation: Optional[NaiveDatetime] = None
    utilisations: int = 0


# Filet de securite : quelle que soit la route (ecran, /integrations, /v1 a venir), aucune ecriture ne porte l'echeance
# d'un jeton au-dela de 365 jours apres sa creation. La route de creation refuse avant (422 neutre) ; ici, une erreur.
@event.listens_for(ApiToken, "before_insert")
def _borne_echeance_creation(_mapper, _connexion, cible: ApiToken) -> None:
    if not jetons_duree.echeance_acceptable(cible.cree_le, cible.expire_le):
        raise jetons_duree.EcheanceInterdite(jetons_duree.DUREE_HORS_BORNES)


@event.listens_for(ApiToken, "before_update")
def _borne_echeance_modification(_mapper, connexion, cible: ApiToken) -> None:
    etat = sa_inspect(cible)
    if not (etat.attrs.expire_le.history.has_changes() or etat.attrs.cree_le.history.has_changes()):
        return   # revocation, mode, usage, compteurs : l'echeance ne bouge pas (meme en delai de grace)
    # Valeurs enregistrees relues en base : apres un commit, l'historique de l'objet ne garde pas l'ancienne valeur.
    table = ApiToken.__table__
    cree_avant, expire_avant = connexion.execute(
        select(table.c.cree_le, table.c.expire_le).where(table.c.id == cible.id)).one()
    if not jetons_duree.echeance_acceptable(min(cree_avant, cible.cree_le), cible.expire_le, expire_avant):
        raise jetons_duree.EcheanceInterdite(jetons_duree.DUREE_HORS_BORNES)


class ApiTokenScope(SQLModel, table=True):
    __tablename__ = "api_token_scopes"
    token_id: int = Field(foreign_key="api_tokens.id", primary_key=True)
    entite_id: int = Field(index=True, foreign_key="entite.id", primary_key=True)


class ExternalLink(SQLModel, table=True):
    """Lien entre un element de Kikan et son identifiant dans un systeme externe (GLPI, API...)."""
    __tablename__ = "external_links"
    __table_args__ = (
        Index("uq_external_by_ext", "systeme", "objet", "externe_id", unique=True),
        Index("uq_external_by_kikan", "systeme", "objet", "kikan_id", unique=True),
    )
    id: Optional[int] = Field(default=None, primary_key=True)
    systeme: str
    objet: str                          # asset ou user
    kikan_id: int
    externe_id: str
    synchro_le: NaiveDatetime = Field(default_factory=utcnow)
    empreinte: Optional[str] = None     # empreinte des champs tels qu'ecrits a la derniere synchronisation (detecte les modifications locales)


class IntegrationRun(SQLModel, table=True):
    """Historique des synchronisations avec un systeme externe (GLPI) : resume chiffre, sans donnees personnelles."""
    __tablename__ = "integration_runs"
    id: Optional[int] = Field(default=None, primary_key=True)
    systeme: str = Field(index=True)
    sens: str                           # import ou export
    lance_par: Optional[str] = None
    debut: NaiveDatetime = Field(default_factory=utcnow)
    fin: Optional[NaiveDatetime] = None
    resume: Optional[str] = None        # JSON : compteurs par resultat
    erreurs: Optional[str] = None


class Besoin(SQLModel, table=True):
    """Besoin de materiel declare par les RH pour un salarie (arrivee), traite par l'informatique."""
    __tablename__ = "besoins"
    id: Optional[int] = Field(default=None, primary_key=True)
    user_id: int = Field(foreign_key="users.id", index=True)
    type: str
    gamme: Optional[str] = None       # gamme souhaitee, parmi celles de la categorie (facultatif)
    quantite: int = 1
    commentaire: Optional[str] = None
    date_souhaitee: Optional[date] = None
    statut: str = Field(default="demande", index=True)   # demande, en_preparation, satisfait, annule
    cree_par: Optional[str] = None
    traite_par: Optional[str] = None
    assignment_id: Optional[int] = Field(default=None, index=True, foreign_key="assignments.id")  # remise qui a solde le besoin
    cree_le: NaiveDatetime = Field(default_factory=utcnow)
    maj_le: NaiveDatetime = Field(default_factory=utcnow)


class ReminderSent(SQLModel, table=True):
    """Rappels deja envoyes (par type, element et destinataire) : evite les doublons et fixe le rythme des relances."""
    __tablename__ = "reminder_sent"
    id: Optional[int] = Field(default=None, primary_key=True)
    kind: str = Field(index=True)
    cle: str = Field(index=True)
    destinataire: str = Field(index=True)
    envoye_le: NaiveDatetime = Field(default_factory=utcnow)


class Setting(SQLModel, table=True):
    __tablename__ = "settings"
    key: str = Field(primary_key=True)
    value: Optional[str] = None


# --- Journal d'audit (append-only : aucun endpoint de modification/suppression) ---

class AuditLog(SQLModel, table=True):
    __tablename__ = "audit_log"
    id: Optional[int] = Field(default=None, primary_key=True)
    ts: NaiveDatetime = Field(default_factory=utcnow, index=True)
    actor: str = Field(index=True)
    action: str = Field(index=True)
    target: Optional[str] = None
    status: Optional[int] = None
    ip: Optional[str] = None
    detail: Optional[str] = None
    # Ecriture confirmee (lot 0c) : compte qui a clique, rempli uniquement par Kikan depuis la session ; actor = api:<jeton>.
    confirme_par: Optional[str] = Field(default=None, index=True)
    # Chainage HMAC-SHA-256 (issue #164, migration 0040) : nullables pour les lignes anterieures a la mise a jour.
    chaine_seq: Optional[int] = Field(default=None, sa_column=Column(BigInteger, nullable=True, index=True))
    chaine_precedent: Optional[str] = Field(default=None, max_length=64)
    chaine_empreinte: Optional[str] = Field(default=None, max_length=64)


class AuditAttente(SQLModel, table=True):
    """Entree d'audit pas encore versee au journal (audit_attente.py) : memes donnees que `audit_log`, effacee au versement."""
    __tablename__ = "audit_attente"
    id: Optional[int] = Field(default=None, primary_key=True)
    ts: NaiveDatetime
    actor: str
    action: str
    target: Optional[str] = None
    status: Optional[int] = None
    ip: Optional[str] = None
    detail: Optional[str] = None
    confirme_par: Optional[str] = None
    signature: str = Field(max_length=64)
    alteree: bool = False


class AuditAncre(SQLModel, table=True):
    """Point d'ancrage signe d'une purge RGPD du journal d'audit (issue #164, aucune donnee personnelle)."""
    __tablename__ = "audit_ancres"
    id: Optional[int] = Field(default=None, primary_key=True)
    ts: NaiveDatetime = Field(default_factory=utcnow)
    motif: str = Field(max_length=40)
    date_limite: Optional[str] = Field(default=None, max_length=10)
    nb_supprimees: int
    dernier_seq_purge: int = Field(sa_column=Column(BigInteger, nullable=False))
    dernier_empreinte_purgee: str = Field(max_length=64)
    prochain_seq: int = Field(sa_column=Column(BigInteger, nullable=False))
    ancre_precedente: str = Field(max_length=64)
    ancre_empreinte: str = Field(max_length=64)


# --- Gestion de tickets native (lot G1) ---

class TicketNature(SQLModel, table=True):
    __tablename__ = "ticket_natures"
    __table_args__ = (
        UniqueConstraint("code"),
        CheckConstraint("NOT (signale_securite AND suivi_correctif)", name="ck_ticket_natures_pas_cumul_securite_correctif"),
    )
    id: Optional[int] = Field(default=None, primary_key=True)
    code: str = Field(index=True, unique=True, max_length=40)
    libelle: str = Field(max_length=100)
    signale_securite: bool = False
    suivi_correctif: bool = Field(default=False, sa_column=Column(Boolean, nullable=False, server_default=text("false")))
    actif: bool = True
    ordre: int = 0


class TicketCompteur(SQLModel, table=True):
    """Compteur annuel dedie a la numerotation TKT-AAAA-NNNN (verrouille par SELECT FOR UPDATE)."""
    __tablename__ = "ticket_compteurs"
    annee: int = Field(primary_key=True)
    dernier_numero: int = 0


# --- Anti-inondation des notifications persiste (lot 3 bis, chantier phishing de masse) : voir anti_flood.py ---

class EcheanceNotification(SQLModel, table=True):
    """Fin de fenetre de deduplication d'une notification (ticket/campagne, accuse par salarie, emplacement de seau).

    Cle opaque : condensat HMAC-SHA-256 (clé secrète applicative), jamais une adresse ou un contenu de mail en clair (contrairement a un simple SHA-256, devinable par dictionnaire d'adresses) : voir anti_flood.cle_echeance.
    Survit a un redemarrage et vaut pour toutes les instances (contrairement aux anciens compteurs en memoire)."""
    __tablename__ = "echeance_notification"
    cle: str = Field(primary_key=True, max_length=64)
    expire_le: NaiveDatetime = Field(index=True)


class CompteurEnvoi(SQLModel, table=True):
    """Seau horaire des notifications par categorie (lot 3 bis), persiste : nombre d'envois dans la fenetre d'une heure
    en cours (fenetre fixe alignee sur l'epoque, pas glissante : voir docs/TICKETS.md)."""
    __tablename__ = "compteur_envoi"
    categorie: str = Field(primary_key=True, max_length=40)
    fenetre_debut: NaiveDatetime = Field(primary_key=True, index=True)
    nombre: int = 0


class Ticket(SQLModel, table=True):
    __tablename__ = "tickets"
    __table_args__ = (UniqueConstraint("reference"),
                      Index("ix_tickets_empreinte_campagne", "empreinte_campagne",
                            postgresql_where=text("empreinte_campagne IS NOT NULL")),
                      Index("ix_tickets_suspicion_securite", "suspicion_securite",
                            postgresql_where=text("suspicion_securite <> 'aucune'")))
    id: Optional[int] = Field(default=None, primary_key=True)
    reference: str = Field(index=True, unique=True, max_length=20)
    entite_id: Optional[int] = Field(
        default=None, sa_column=Column(Integer, ForeignKey("entite.id", ondelete="SET NULL"), index=True, nullable=True),
    )
    user_id: Optional[int] = Field(
        default=None, sa_column=Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), index=True, nullable=True),
    )
    cree_par_account_id: Optional[int] = Field(
        default=None, sa_column=Column(Integer, ForeignKey("accounts.id", ondelete="SET NULL"), index=True, nullable=True),
    )
    assigne_a_account_id: Optional[int] = Field(
        default=None, sa_column=Column(Integer, ForeignKey("accounts.id", ondelete="SET NULL"), index=True, nullable=True),
    )
    asset_id: Optional[int] = Field(
        default=None, sa_column=Column(Integer, ForeignKey("assets.id", ondelete="SET NULL"), index=True, nullable=True),
    )
    assignment_id: Optional[int] = Field(
        default=None, sa_column=Column(Integer, ForeignKey("assignments.id", ondelete="SET NULL"), index=True, nullable=True),
    )
    materiel_type: Optional[str] = Field(default=None, max_length=100)
    materiel_marque: Optional[str] = Field(default=None, max_length=100)
    materiel_modele: Optional[str] = Field(default=None, max_length=100)
    nature_code: str = Field(index=True, foreign_key="ticket_natures.code", max_length=40)
    criticite_demandeur: str = Field(default="moyenne", max_length=16)
    criticite: str = Field(default="moyenne", max_length=16)
    statut: str = Field(default="nouveau", index=True, max_length=20)
    titre: Optional[str] = Field(default=None, max_length=200)
    description: Optional[str] = Field(default=None, max_length=5000)
    canal: str = Field(default="it", index=True, max_length=16)
    demandeur_verifie: bool = True
    niveau_securite: str = Field(default="aucun", index=True, max_length=16)
    # Suspicion posee a la creation par l'analyse d'un mail (aucune, phishing, vol) : distincte du niveau de securite, elle ne declenche
    # ni alerte ni masquage. Comptee dans « Securite a qualifier » tant que l'informatique ne l'a ni effacee ni qualifiee.
    suspicion_securite: str = Field(default="aucune", sa_column=Column(String(16), nullable=False, server_default="aucune"))
    cree_le: NaiveDatetime = Field(default_factory=utcnow, index=True)
    premiere_reponse_le: Optional[NaiveDatetime] = None
    en_attente_depuis: Optional[NaiveDatetime] = None
    duree_attente_sec: int = 0
    resolu_le: Optional[NaiveDatetime] = None
    ferme_le: Optional[NaiveDatetime] = None
    nb_reouvertures: int = 0
    mtta_sec: Optional[int] = None
    mttr_sec: Optional[int] = None
    anonymise_le: Optional[NaiveDatetime] = None
    maj_le: NaiveDatetime = Field(default_factory=utcnow)
    maj_publique_le: NaiveDatetime = Field(default_factory=utcnow)
    # Regroupement de campagne (mails identiques recus en nombre) : HMAC hexadecimal, jamais l'objet ni l'adresse en clair ;
    # efface avec le ticket (anonymiser_ticket). nb_mails : mails regroupes, le premier compris.
    empreinte_campagne: Optional[str] = Field(default=None, max_length=64)
    nb_mails: int = Field(default=1, sa_column=Column(Integer, nullable=False, server_default="1"))


class TicketMailRegroupe(SQLModel, table=True):
    """Un mail de plus d'une campagne, regroupe dans le ticket parent sans creer de ticket. Ne garde ni expediteur, ni objet, ni
    texte : la cle d'idempotence (id_externe, deja un hache du Message-ID cote passerelle) et la date de reception."""
    __tablename__ = "ticket_mails_regroupes"
    __table_args__ = (UniqueConstraint("systeme", "externe_id"),)
    id: Optional[int] = Field(default=None, primary_key=True)
    ticket_id: int = Field(sa_column=Column(Integer, ForeignKey("tickets.id", ondelete="CASCADE"), index=True, nullable=False))
    systeme: str = Field(max_length=100)
    externe_id: str = Field(max_length=100)
    recu_le: NaiveDatetime = Field(default_factory=utcnow)


class TicketComment(SQLModel, table=True):
    __tablename__ = "ticket_comments"
    id: Optional[int] = Field(default=None, primary_key=True)
    ticket_id: int = Field(sa_column=Column(Integer, ForeignKey("tickets.id", ondelete="CASCADE"), index=True, nullable=False))
    auteur_account_id: Optional[int] = Field(
        default=None, sa_column=Column(Integer, ForeignKey("accounts.id", ondelete="SET NULL"), index=True, nullable=True),
    )
    interne: bool = False
    contenu: str = Field(max_length=4000)
    cree_le: NaiveDatetime = Field(default_factory=utcnow)


class TicketCorrectif(SQLModel, table=True):
    """Suivi d'echeance d'un ticket de correctif de securite (1-1 avec tickets, reserve au role informatique)."""
    __tablename__ = "ticket_correctifs"
    __table_args__ = (
        Index("ix_ticket_correctifs_actif_echeance", "actif", "echeance_le"),
    )
    ticket_id: int = Field(sa_column=Column(Integer, ForeignKey("tickets.id", ondelete="CASCADE"), primary_key=True))
    actif: bool = Field(default=True, sa_column=Column(Boolean, nullable=False, server_default=text("true")))
    importance_choisie: Optional[str] = Field(default=None, max_length=16)
    delai_court_jours: int
    delai_long_jours: int
    alerte_avant_jours: int
    echeance_le: date
    # Fiche saisie a la main (0049). correctif_disponible : None tant que l'informatique ne l'a pas renseigne.
    lien: Optional[str] = Field(default=None, max_length=500)
    titre: Optional[str] = Field(default=None, max_length=200)
    applicabilite: str = Field(default="a_analyser", sa_column=Column(String(16), nullable=False, server_default="a_analyser"))
    analyse: Optional[str] = Field(default=None, sa_column=Column(Text, nullable=True))
    contournement: Optional[str] = Field(default=None, sa_column=Column(Text, nullable=True))
    correctif_disponible: Optional[bool] = None
    # Import CERT-FR (0051) : reference, copie datee de l'avis (JSON de texte normalise) et exploitation constatee.
    reference_certfr: Optional[str] = Field(default=None, max_length=30)
    avis_copie: Optional[str] = Field(default=None, sa_column=Column(Text, nullable=True))
    avis_copie_le: Optional[NaiveDatetime] = None
    exploitation: Optional[str] = Field(default=None, max_length=16)
    # Deploiement (0052) : outil du dernier deploiement general ; nombres gardes quand l'anonymisation efface les lignes.
    outil: Optional[str] = Field(default=None, max_length=100)
    nb_appareils: Optional[int] = None
    nb_corriges: Optional[int] = None
    nb_corriges_a_temps: Optional[int] = None


class TicketCorrectifAppareil(SQLModel, table=True):
    """Appareil a corriger sur un ticket de correctif : un materiel du parc ou une ligne libre. Aucun nom de salarie recopie.
    Une ligne sans materiel ni libelle est celle d'un materiel supprime depuis : elle reste comptee."""
    __tablename__ = "ticket_correctif_appareils"
    __table_args__ = (
        CheckConstraint("asset_id IS NULL OR libelle IS NULL", name="ck_correctif_appareils_materiel_ou_libelle"),
        CheckConstraint("etat IN ('a_faire', 'en_echec', 'regression', 'relance', 'a_la_main', 'corrige', 'non_concerne', "
                        "'exception')", name="ck_correctif_appareils_etat"),
        Index("uq_correctif_appareils_materiel", "ticket_id", "asset_id", unique=True,
              postgresql_where=text("asset_id IS NOT NULL"), sqlite_where=text("asset_id IS NOT NULL")),
    )
    id: Optional[int] = Field(default=None, primary_key=True)
    ticket_id: int = Field(sa_column=Column(Integer, ForeignKey("tickets.id", ondelete="CASCADE"), index=True, nullable=False))
    asset_id: Optional[int] = Field(
        default=None, sa_column=Column(Integer, ForeignKey("assets.id", ondelete="SET NULL"), index=True, nullable=True))
    libelle: Optional[str] = Field(default=None, max_length=200)
    pilote: bool = Field(default=False, sa_column=Column(Boolean, nullable=False, server_default=text("false")))
    etat: str = Field(default="a_faire", sa_column=Column(String(16), nullable=False, server_default="a_faire"))
    technicien_account_id: Optional[int] = Field(
        default=None, sa_column=Column(Integer, ForeignKey("accounts.id", ondelete="SET NULL"), index=True, nullable=True))
    resultat_le: Optional[date] = None
    relance_le: Optional[date] = None          # posee une fois pour toutes : une seule relance par appareil
    cause: Optional[str] = Field(default=None, max_length=24)
    action: Optional[str] = Field(default=None, max_length=1000)
    motif: Optional[str] = Field(default=None, max_length=1000)
    date_revue: Optional[date] = None
    antecedent: Optional[str] = Field(default=None, max_length=16)   # "en_echec" ou "regression" : survit a « a faire »


class TicketPropositionIA(SQLModel, table=True):
    """Proposition de l'IA locale (une par ticket) : texte non fiable, sans effet tant qu'une personne ne l'applique pas."""
    __tablename__ = "ticket_propositions_ia"
    ticket_id: int = Field(sa_column=Column(Integer, ForeignKey("tickets.id", ondelete="CASCADE"), primary_key=True))
    version: int = 1
    statut: str = Field(max_length=16)   # a_verifier | appliquee | ecartee | indisponible
    nature_code: Optional[str] = Field(default=None, max_length=40)
    nature_securite_code: Optional[str] = Field(default=None, max_length=40)
    criticite: Optional[str] = Field(default=None, max_length=16)
    titre: Optional[str] = Field(default=None, max_length=200)
    modele: Optional[str] = Field(default=None, max_length=80)
    recue_le: NaiveDatetime = Field(default_factory=utcnow)
    traitee_par_account_id: Optional[int] = Field(
        default=None, sa_column=Column(Integer, ForeignKey("accounts.id", ondelete="SET NULL"), index=True, nullable=True))
    traitee_le: Optional[NaiveDatetime] = None
    champs_appliques: str = Field(default="", max_length=64)
    titre_precedent: Optional[str] = Field(default=None, max_length=200)


class CertfrAvisPropose(SQLModel, table=True):
    """Avis du CERT-FR lu par la veille et propose a l'informatique : donnees publiques, plus le compte qui a decide."""
    __tablename__ = "certfr_avis_proposes"
    __table_args__ = (
        UniqueConstraint("reference", name="uq_certfr_avis_proposes_reference"),
        Index("ix_certfr_avis_proposes_statut", "statut", "publie_le"),
    )
    id: Optional[int] = Field(default=None, primary_key=True)
    reference: str = Field(max_length=30)
    type: str = Field(max_length=8)
    titre: str = Field(max_length=300)
    resume: str = Field(default="", max_length=500)
    publie_le: date
    lu_le: NaiveDatetime
    statut: str = Field(default="a_valider", max_length=16)   # a_valider | ecarte | ticket_cree
    traite_par_account_id: Optional[int] = Field(
        default=None, sa_column=Column(Integer, ForeignKey("accounts.id", ondelete="SET NULL"), index=True, nullable=True),
    )
    traite_le: Optional[NaiveDatetime] = None
    ticket_id: Optional[int] = Field(
        default=None, sa_column=Column(Integer, ForeignKey("tickets.id", ondelete="SET NULL"), index=True, nullable=True),
    )
    fiche_cves: Optional[str] = Field(default=None, sa_column=Column(Text, nullable=True))
    fiche_produits: Optional[str] = Field(default=None, sa_column=Column(Text, nullable=True))
    fiche_tronquee: bool = False
    fiche_lue_le: Optional[NaiveDatetime] = None
    fiche_essais: int = 0


class TicketSecurityDetail(SQLModel, table=True):
    """Dossier d'investigation securite (1-1 avec tickets, reserve au role informatique)."""
    __tablename__ = "ticket_security_details"
    ticket_id: int = Field(sa_column=Column(Integer, ForeignKey("tickets.id", ondelete="CASCADE"), primary_key=True))
    signale_le: NaiveDatetime = Field(default_factory=utcnow)
    signale_par: str = Field(max_length=16)  # demandeur | informatique
    qualifie_le: Optional[NaiveDatetime] = None
    qualification_sec: Optional[int] = None
    qualifie_par_account_id: Optional[int] = Field(
        default=None, sa_column=Column(Integer, ForeignKey("accounts.id", ondelete="SET NULL"), index=True, nullable=True),
    )
    sous_categorie: Optional[str] = Field(default=None, max_length=40)
    escalade_le: Optional[NaiveDatetime] = None
    escalade_par_account_id: Optional[int] = Field(
        default=None, sa_column=Column(Integer, ForeignKey("accounts.id", ondelete="SET NULL"), index=True, nullable=True),
    )
    violation_donnees_potentielle: bool = False
    date_decouverte_violation: Optional[NaiveDatetime] = None
    notification_dpo_le: Optional[NaiveDatetime] = None
    notification_cnil_requise: Optional[str] = Field(default=None, max_length=16)  # a_evaluer | oui | non
    confine_le: Optional[NaiveDatetime] = None
    cause_racine: Optional[str] = Field(default=None, max_length=3000)
    actions_correctives: Optional[str] = Field(default=None, max_length=3000)
    nb_retrogradations: int = 0


class Attachment(SQLModel, table=True):
    """Piece jointe transversale (tickets en G3, reutilisable pour actifs en C5)."""
    __tablename__ = "attachments"
    __table_args__ = (Index("ix_attachments_entity", "entity_type", "entity_id"),)
    id: Optional[int] = Field(default=None, primary_key=True)
    entity_type: str = Field(max_length=24)
    entity_id: int
    storage_ref: str = Field(max_length=255)
    sha256: str = Field(max_length=64)
    mime_type: str = Field(max_length=80)
    size_bytes: int
    display_name: str = Field(max_length=180)
    uploaded_by_account_id: Optional[int] = Field(
        default=None, sa_column=Column(Integer, ForeignKey("accounts.id", ondelete="SET NULL"), index=True, nullable=True),
    )
    cree_le: NaiveDatetime = Field(default_factory=utcnow)


# --- Confirmation prouvee cote serveur (lot 0c) ---

class ApiDelegation(SQLModel, table=True):
    """Delegation d'une conversation a un jeton assistant : liee au compte, a sa session (jti, version de session) et a un
    seul jeton. Le secret (en-tete X-Kikan-Delegation) n'est stocke que sous forme d'empreinte SHA-256. 30 minutes au plus
    par defaut (reglable de 5 a 240 min), jamais au-dela de la session ; terminee par la personne, la deconnexion ou
    l'expiration. Purgee apres la conservation reglee (24 h par defaut, 1 a 168 h)."""
    __tablename__ = "api_delegations"
    id: Optional[int] = Field(default=None, primary_key=True)
    secret_hash: str = Field(index=True, unique=True, max_length=64)
    token_id: int = Field(sa_column=Column(Integer, ForeignKey("api_tokens.id", ondelete="CASCADE"), index=True, nullable=False))
    account_id: int = Field(sa_column=Column(Integer, ForeignKey("accounts.id", ondelete="CASCADE"), index=True, nullable=False))
    jti: str = Field(max_length=64)
    token_epoch: int = 0
    cree_le: NaiveDatetime = Field(default_factory=utcnow)
    expire_le: NaiveDatetime = Field(index=True)
    terminee_le: Optional[NaiveDatetime] = None
    # Pourquoi elle a fini, sans detail : terminee (la personne), coupee (Kikan : session, compte, jeton), remplacee (par une
    # nouvelle delegation du meme jeton) ou expiree (terminee apres son echeance). Vide tant qu'elle court et apres une simple
    # expiration (alors l'heure de fin suffit).
    motif_fin: Optional[str] = Field(default=None, max_length=20)


class Confirmation(SQLModel, table=True):
    """Ecriture proposee par un jeton assistant, en attente du clic de la personne qui a delegue la conversation.

    Identifiant aleatoire (128 bits). contenu : operation normalisee (peut contenir des donnees de salarie), efface des que la
    confirmation n'est plus en attente ; le reste (operation, cible = id_externe, empreinte, statut, reference) ne contient
    aucune donnee personnelle. Ligne purgee apres la conservation reglee (24 h par defaut, 1 a 168 h ; confirmations.purger).
    statut : en_attente | validee | refusee | expiree | annulee (motif : remplacee, delegation_terminee, session_fermee,
    empreinte_differente, droit_retire, perimetre_retire, situation_modifiee, action_echouee)."""
    __tablename__ = "confirmations"
    id: str = Field(primary_key=True, max_length=32)
    token_id: int = Field(sa_column=Column(Integer, ForeignKey("api_tokens.id", ondelete="CASCADE"), index=True, nullable=False))
    delegation_id: int = Field(sa_column=Column(Integer, ForeignKey("api_delegations.id", ondelete="CASCADE"), index=True, nullable=False))
    account_id: int = Field(sa_column=Column(Integer, ForeignKey("accounts.id", ondelete="CASCADE"), index=True, nullable=False))
    jti: str = Field(max_length=64)
    operation: str = Field(max_length=40)
    cible: str = Field(max_length=100)
    entite_id: Optional[int] = Field(
        default=None, sa_column=Column(Integer, ForeignKey("entite.id", ondelete="SET NULL"), index=True, nullable=True))
    contenu: Optional[dict] = Field(default=None, sa_column=Column(JSON))
    empreinte: str = Field(max_length=64)
    version_contrat: str = Field(max_length=20)
    statut: str = Field(default="en_attente", index=True, max_length=16)
    motif: Optional[str] = Field(default=None, max_length=30)
    resultat: Optional[str] = Field(default=None, max_length=16)
    objet_id: Optional[int] = None   # element existant designe par la simulation (salarie ou materiel), None pour une creation
    reference: Optional[str] = Field(default=None, max_length=50)
    # Rapport par ligne de l'ecriture (retrait_anomalies : "retires"/"refuses"), jamais de donnee personnelle (identifiants
    # techniques et raisons neutres seulement) ; contrairement a `contenu`, persiste apres l'effacement (_effacer) pour que
    # la relecture /v1 (vue_assistant) et le recu du clic montrent le meme rapport qu'au moment de l'ecriture.
    effet_detail: Optional[dict] = Field(default=None, sa_column=Column(JSON))
    cree_le: NaiveDatetime = Field(default_factory=utcnow, index=True)
    expire_le: NaiveDatetime
    termine_le: Optional[NaiveDatetime] = None


class LoginAttempt(SQLModel, table=True):
    """Tentative d'authentification en echec pour le limiteur partage entre instances.

    Aucune donnee personnelle en clair : `cle` est un condensat HMAC-SHA256 (cle serveur)
    de la portee, du type de compteur (compte+IP, IP ou compte global) et de la valeur.
    Purgee automatiquement a l'expiration de la fenetre (reminders.tick).
    """
    __tablename__ = "login_attempts"
    __table_args__ = (Index("ix_login_attempts_cle_horodatage", "cle", "horodatage"),)
    id: Optional[int] = Field(default=None, primary_key=True)
    cle: str = Field(max_length=64)
    horodatage: NaiveDatetime
    expire_le: NaiveDatetime = Field(index=True)


# --- Machines virtuelles (inventaire reserve a l'informatique : pas d'entite, portee toujours globale) ---

class VmSource(SQLModel, table=True):
    """D'ou vient une liste de VM (vCenter, grappe, fichier) ; les disparues ne se calculent qu'au sein d'une source."""
    __tablename__ = "vm_sources"
    __table_args__ = (CheckConstraint("genre IN ('fichier', 'proxmox', 'vcenter')", name="ck_vm_sources_genre"),)
    id: Optional[int] = Field(default=None, primary_key=True)
    nom: str = Field(max_length=120, unique=True)
    genre: str = Field(default="fichier", max_length=12)
    ref_externe: Optional[str] = Field(default=None, max_length=100)
    cree_le: NaiveDatetime = Field(default_factory=utcnow)
    dernier_import_le: Optional[NaiveDatetime] = None


class MachineVirtuelle(SQLModel, table=True):
    __tablename__ = "machines_virtuelles"
    __table_args__ = (
        UniqueConstraint("source_id", "id_externe", name="uq_machines_virtuelles_source_externe"),
        CheckConstraint("genre IN ('vm', 'conteneur')", name="ck_machines_virtuelles_genre"),
        CheckConstraint("etat IN ('marche', 'arret', 'suspendue', 'inconnu')", name="ck_machines_virtuelles_etat"),
    )
    id: Optional[int] = Field(default=None, primary_key=True)
    source_id: int = Field(sa_column=Column(Integer, ForeignKey("vm_sources.id", ondelete="CASCADE"), nullable=False))
    id_externe: str = Field(max_length=100)
    uuid_materiel: Optional[str] = Field(default=None, max_length=100)
    nom: str = Field(max_length=200)
    genre: str = Field(default="vm", max_length=12)
    etat: str = Field(default="inconnu", max_length=12)
    systeme: Optional[str] = Field(default=None, max_length=200)
    vcpu: Optional[int] = None
    ram_mo: Optional[int] = None
    hote: Optional[str] = Field(default=None, max_length=200)
    grappe: Optional[str] = Field(default=None, max_length=200)
    note: Optional[str] = Field(default=None, max_length=2000)
    cree_le: NaiveDatetime = Field(default_factory=utcnow)
    vue_le: NaiveDatetime = Field(default_factory=utcnow)
    disparue_le: Optional[NaiveDatetime] = None


# --- Source d'inventaire et de vulnerabilites (EDR, lot E1 : tables tampons minimisees) ---

class EdrSource(SQLModel, table=True):
    """Source d'inventaire et de vulnerabilites (mode CSV ou API en lecture seule)."""
    __tablename__ = "edr_sources"
    __table_args__ = (
        CheckConstraint("mode IN ('csv', 'api')", name="ck_edr_sources_mode"),
        CheckConstraint("dernier_statut IS NULL OR dernier_statut IN ('ok', 'erreur')", name="ck_edr_sources_statut"),
    )
    id: Optional[int] = Field(default=None, primary_key=True)
    nom: str = Field(max_length=120, unique=True)
    mode: str = Field(default="csv", max_length=12)
    cree_le: NaiveDatetime = Field(default_factory=utcnow)
    derniere_lecture_le: Optional[NaiveDatetime] = None
    dernier_statut: Optional[str] = Field(default=None, max_length=16)
    dernier_motif: Optional[str] = Field(default=None, max_length=200)


class EdrMachine(SQLModel, table=True):
    """Machine lue depuis une source EDR (ni IP, ni MAC, ni utilisateur)."""
    __tablename__ = "edr_machines"
    __table_args__ = (
        UniqueConstraint("source_id", "id_edr", name="uq_edr_machines_source_id_edr"),
    )
    id: Optional[int] = Field(default=None, primary_key=True)
    source_id: int = Field(sa_column=Column(Integer, ForeignKey("edr_sources.id", ondelete="CASCADE"), nullable=False, index=True))
    id_edr: str = Field(max_length=120)
    nom_hote: str = Field(max_length=200)
    numero_serie: Optional[str] = Field(default=None, max_length=120)
    uuid_materiel: Optional[str] = Field(default=None, max_length=64)
    os_nom: Optional[str] = Field(default=None, max_length=200)
    os_type: Optional[str] = Field(default=None, max_length=64)
    os_version: Optional[str] = Field(default=None, max_length=120)
    type_propose_id: Optional[int] = Field(
        default=None,
        sa_column=Column(Integer, ForeignKey("asset_types.id", ondelete="SET NULL"), nullable=True, index=True),
    )
    derniere_vue_le: NaiveDatetime = Field(default_factory=utcnow, index=True)
    disparue_le: Optional[NaiveDatetime] = Field(default=None, index=True)
    cree_le: NaiveDatetime = Field(default_factory=utcnow)


class EdrMachineCve(SQLModel, table=True):
    """CVE detectee sur une machine EDR (passe 1 du rapprochement)."""
    __tablename__ = "edr_machine_cves"
    __table_args__ = (
        UniqueConstraint("machine_id", "cve_id", name="uq_edr_machine_cves_machine_cve"),
    )
    id: Optional[int] = Field(default=None, primary_key=True)
    machine_id: int = Field(sa_column=Column(Integer, ForeignKey("edr_machines.id", ondelete="CASCADE"), nullable=False, index=True))
    cve_id: str = Field(max_length=32, index=True)


class EdrMachineLogiciel(SQLModel, table=True):
    """Logiciel installe sur une machine EDR (passe 2 du rapprochement)."""
    __tablename__ = "edr_machine_logiciels"
    id: Optional[int] = Field(default=None, primary_key=True)
    machine_id: int = Field(sa_column=Column(Integer, ForeignKey("edr_machines.id", ondelete="CASCADE"), nullable=False, index=True))
    editeur: Optional[str] = Field(default=None, max_length=160)
    produit: str = Field(max_length=200)
    version: Optional[str] = Field(default=None, max_length=100)


class EdrSuivi(SQLModel, table=True):
    """Suivi persistant d'une machine EDR (indexe par id_edr pour survivre a la purge d'edr_machines)."""
    __tablename__ = "edr_suivi"
    __table_args__ = (
        UniqueConstraint("source_id", "id_edr", name="uq_edr_suivi_source_id_edr"),
    )
    id: Optional[int] = Field(default=None, primary_key=True)
    source_id: int = Field(sa_column=Column(Integer, ForeignKey("edr_sources.id", ondelete="CASCADE"), nullable=False, index=True))
    id_edr: str = Field(max_length=120)
    asset_id: Optional[int] = Field(
        default=None,
        sa_column=Column(Integer, ForeignKey("assets.id", ondelete="SET NULL"), nullable=True, index=True),
    )
    nom_reference: Optional[str] = Field(default=None, max_length=200)
    serie_reference: Optional[str] = Field(default=None, max_length=120)
    rattache_le: Optional[NaiveDatetime] = None
    derniere_vue_edr_le: Optional[NaiveDatetime] = Field(default=None, index=True)
    dernier_utilisateur_id: Optional[int] = Field(
        default=None,
        sa_column=Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True),
    )
    dernier_utilisateur_premiere_vue_le: Optional[NaiveDatetime] = None
    dernier_utilisateur_derniere_vue_le: Optional[NaiveDatetime] = Field(default=None, index=True)
    cree_le: NaiveDatetime = Field(default_factory=utcnow)
    maj_le: NaiveDatetime = Field(default_factory=utcnow)


class EdrDecision(SQLModel, table=True):
    """Decision informatique (ignore / plus tard) sur une proposition EDR, indexee par (source_id, id_edr, genre)."""
    __tablename__ = "edr_decisions"
    __table_args__ = (
        UniqueConstraint("source_id", "id_edr", "genre", name="uq_edr_decisions_source_id_edr_genre"),
        CheckConstraint(
            "genre IN ('nouvelle_machine', 'nom_change', 'serie_changee', 'rattachement', "
            "'serie_double', 'plus_vue', 'utilisateur_different')",
            name="ck_edr_decisions_genre",
        ),
        CheckConstraint("decision IN ('ignore', 'plus_tard')", name="ck_edr_decisions_decision"),
    )
    id: Optional[int] = Field(default=None, primary_key=True)
    source_id: int = Field(sa_column=Column(Integer, ForeignKey("edr_sources.id", ondelete="CASCADE"), nullable=False, index=True))
    id_edr: str = Field(max_length=120)
    genre: str = Field(max_length=32)
    empreinte: str = Field(max_length=64)
    decision: str = Field(max_length=16)
    jusqu_au: Optional[NaiveDatetime] = Field(default=None, index=True)
    auteur_account_id: Optional[int] = Field(
        default=None,
        sa_column=Column(Integer, ForeignKey("accounts.id", ondelete="SET NULL"), nullable=True, index=True),
    )
    derniere_vue_edr_le: Optional[NaiveDatetime] = Field(default=None, index=True)
    decide_le: NaiveDatetime = Field(default_factory=utcnow)


# --- Veille fuites fournisseurs (lot FB.2) ---

class FuiteFournisseurSuivi(SQLModel, table=True):
    """Fournisseur ou prestataire suivi localement par l'informatique (ne sort jamais de Kikan)."""
    __tablename__ = "fuites_fournisseurs_suivis"
    __table_args__ = (
        UniqueConstraint("nom_cle", name="uq_fuites_fournisseurs_suivis_nom_cle"),
    )
    id: Optional[int] = Field(default=None, primary_key=True)
    nom: str = Field(max_length=80)
    nom_cle: str = Field(max_length=160)
    alias_json: str = Field(default="[]", sa_column=Column(Text, nullable=False, server_default="[]"))
    cree_le: NaiveDatetime = Field(default_factory=utcnow)
    maj_le: NaiveDatetime = Field(default_factory=utcnow)


class FuiteProposition(SQLModel, table=True):
    """Proposition issue de la veille locale FrenchBreaches (aucun corps d'article, aucun HTML ni image)."""
    __tablename__ = "fuites_propositions"
    __table_args__ = (
        UniqueConstraint("empreinte", name="uq_fuites_propositions_empreinte"),
        CheckConstraint("statut IN ('a_valider', 'ecarte', 'ticket_cree')", name="ck_fuites_propositions_statut"),
        Index("ix_fuites_propositions_statut_publie", "statut", "publie_le"),
        Index("ix_fuites_propositions_statut_traite", "statut", "traite_le"),
        Index("ix_fuites_propositions_lu_le", "lu_le"),
    )
    id: Optional[int] = Field(default=None, primary_key=True)
    empreinte: str = Field(max_length=64)
    titre: str = Field(max_length=300)
    niveau: str = Field(max_length=32)
    confirme: bool = Field(default=False, sa_column=Column(Boolean, nullable=False, server_default="false"))
    publie_le: NaiveDatetime
    lien: Optional[str] = Field(default=None, max_length=500)
    fournisseur_touche: str = Field(max_length=120)
    fournisseur_id: Optional[int] = Field(
        default=None,
        sa_column=Column(Integer, ForeignKey("fuites_fournisseurs_suivis.id", ondelete="SET NULL"), index=True, nullable=True),
    )
    lu_le: NaiveDatetime = Field(default_factory=utcnow)
    statut: str = Field(default="a_valider", max_length=16)
    traite_par_account_id: Optional[int] = Field(
        default=None,
        sa_column=Column(Integer, ForeignKey("accounts.id", ondelete="SET NULL"), index=True, nullable=True),
    )
    traite_le: Optional[NaiveDatetime] = None
    ticket_id: Optional[int] = Field(
        default=None,
        sa_column=Column(Integer, ForeignKey("tickets.id", ondelete="SET NULL"), index=True, nullable=True),
    )


class FuiteTicketAction(SQLModel, table=True):
    """Case a cocher d'action sur un ticket cree depuis une proposition de fuite fournisseur (lot FB.3)."""
    __tablename__ = "fuites_tickets_actions"
    __table_args__ = (
        UniqueConstraint("ticket_id", "code", name="uq_fuites_tickets_actions_ticket_code"),
    )
    id: Optional[int] = Field(default=None, primary_key=True)
    ticket_id: int = Field(
        sa_column=Column(Integer, ForeignKey("tickets.id", ondelete="CASCADE"), index=True, nullable=False),
    )
    code: str = Field(max_length=40)
    ordre: int
    fait: bool = Field(default=False, sa_column=Column(Boolean, nullable=False, server_default="false"))
    fait_le: Optional[NaiveDatetime] = None
    fait_par_account_id: Optional[int] = Field(
        default=None,
        sa_column=Column(Integer, ForeignKey("accounts.id", ondelete="SET NULL"), index=True, nullable=True),
    )
