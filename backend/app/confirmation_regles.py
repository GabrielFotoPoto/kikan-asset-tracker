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

"""Regles de la confirmation prouvee cote serveur (lot 0c-1) : fonctions pures, sans base de donnees.

Un jeton "assistant" (confirmation_requise) agit pour une personne connectee qui lui a confie la conversation (delegation).
Il ne fait que proposer : sa simulation enregistre une confirmation, et c'est le clic de cette personne, dans Kikan, qui
ecrit. Ce module decide sans effet de bord : droits effectifs, empreinte du contenu, recapitulatif, verdict du clic.
Teste par backend/tests/test_confirmation_regles.py ; le parcours complet est dans tests/confirmation_check.py.
"""
import hashlib
import json
import unicodedata
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from .accents import replier
from .docname import jour_local

DUREE_CONFIRMATION = timedelta(minutes=5)
DUREE_DELEGATION = timedelta(minutes=30)
CONSERVATION = timedelta(hours=24)   # ligne de confirmation (sans contenu) et delegation expiree, puis purge
MAX_EN_ATTENTE = 20   # confirmations en attente par compte delegant (donc par delegation) : au-dela, 429

ROLES_DELEGANTS = ("rh", "informatique")
# Droits d'API derives du role du compte qui delegue (table versionnee, testee) : un assistant ne fait jamais plus que la
# personne pour qui il agit. Le role informatique a tous les droits ; rh n'ecrit pas le materiel et ne voit pas les tickets.
ROLE_DROITS = {
    "informatique": frozenset({
        "assets_lecture", "assets_ecriture", "users_lecture", "users_ecriture",
        "tickets_lecture", "tickets_ecriture", "tickets_interne", "referentiels_lecture", "postes_demande",
        "arrivees_ecriture", "users_correction", "besoins_lecture", "besoins_ecriture", "besoins_statut", "depart_ecriture",
        "remises_lecture", "remises_ecriture", "documents_lecture", "applications_lecture", "applications_ecriture",
    }),
    # rh : besoins de son perimetre en lecture (comme a l'ecran), en saisie, et en statut (annuler un besoin en demande
    # seulement, besoins_regles.refus_statut) ; depart declare et cloture, comme a l'ecran Sorties ; remises et documents
    # scelles en lecture, comme a l'ecran Remises (la creation d'une remise et le constat de non-restitution sont reserves a
    # l'informatique : remise_regles). Acces applicatifs lus, attribues et retires, comme a l'ecran Acces (le report d'une
    # echeance de renouvellement exige assets_ecriture, que rh n'a pas : reserve a l'informatique).
    "rh": frozenset({"assets_lecture", "users_lecture", "users_ecriture", "referentiels_lecture", "postes_demande",
                     "arrivees_ecriture", "users_correction", "besoins_lecture", "besoins_ecriture", "besoins_statut",
                     "depart_ecriture", "remises_lecture", "documents_lecture",
                     "applications_lecture", "applications_ecriture"}),
}

STATUTS = ("en_attente", "validee", "refusee", "expiree", "annulee")
MOTIFS_ANNULATION = ("remplacee", "delegation_terminee", "session_fermee", "empreinte_differente", "droit_retire",
                     "perimetre_retire", "situation_modifiee")

# Ecritures /v1 qu'un jeton assistant peut proposer (simulation obligatoire) : (methode, chemin de la route) -> genre.
CONFIRMABLES = {("PUT", "/v1/users/{id_externe}"): "users", ("PUT", "/v1/assets/{id_externe}"): "assets",
                ("POST", "/v1/arrivees"): "arrivees", ("PATCH", "/v1/users/{id_externe}"): "corrections",
                ("POST", "/v1/besoins"): "besoins", ("POST", "/v1/besoins/{besoin_id}/statut"): "statuts",
                ("POST", "/v1/users/{id_externe}/depart"): "departs",
                ("POST", "/v1/users/{id_externe}/depart/cloture"): "clotures",
                ("POST", "/v1/remises"): "remises", ("POST", "/v1/remises/{remise_id}/non-restitution"): "non_restitutions",
                ("POST", "/v1/users/{id_externe}/applications"): "acces",
                ("DELETE", "/v1/acces-applicatifs/{acces_id}"): "retraits_acces",
                ("POST", "/v1/assets/{id_externe}/report-echeance"): "echeances"}
# Ecritures /v1 permises a un assistant sans confirmation : une demande que l'informatique valide elle-meme ensuite.
SANS_CONFIRMATION = {("POST", "/v1/referentiels/postes/demandes")}
DROIT_ECRITURE = {"users": "users_ecriture", "assets": "assets_ecriture", "arrivees": "arrivees_ecriture",
                  "corrections": "users_correction", "besoins": "besoins_ecriture", "statuts": "besoins_statut",
                  "departs": "depart_ecriture", "clotures": "depart_ecriture", "remises": "remises_ecriture",
                  "non_restitutions": "remises_ecriture", "acces": "applications_ecriture",
                  "retraits_acces": "applications_ecriture", "echeances": "assets_ecriture"}
GENRES_BESOIN = ("besoins", "statuts")
GENRES_DEPART = ("departs", "clotures")
GENRES_REMISE = ("remises", "non_restitutions")
GENRES_ACCES = ("acces", "retraits_acces")
# Entite de la liste "A valider" fournie par la route (celle du salarie) : un besoin, une remise ou un acces applicatif n'a
# pas d'entite propre.
GENRES_ENTITE_DU_SALARIE = GENRES_BESOIN + GENRES_REMISE + GENRES_ACCES
# Le nom du salarie n'est pas dans le contenu : la carte le relit dans le perimetre de la personne (contexte), sans jamais le
# renvoyer a l'assistant. Lignes de contexte de chaque genre, dans l'ordre de la carte.
CONTEXTE_DE = {"besoins": ("salarie",), "statuts": ("salarie", "besoin"), "departs": ("salarie",), "clotures": ("salarie",),
               "remises": ("salarie", "materiel", "besoins"), "non_restitutions": ("salarie", "materiel"),
               "acces": ("salarie", "application"), "retraits_acces": ("salarie", "application"), "echeances": ("materiel",)}
GENRES_CONTEXTE = tuple(CONTEXTE_DE)
# Resultat d'une ecriture validee (GET /v1/confirmations/{id}) : seuls cree, modifie, lie ou supprime ouvrent une
# confirmation (inchange n'en propose pas ; un constat, un report, un depart ecrivent "modifie"). Une valeur absente de
# cette liste ferait repondre 500 a la relecture : backend/tests/test_confirmation_regles.py la tient a jour.
RESULTATS_ECRITS = ("cree", "modifie", "lie", "supprime")

OPERATIONS = {
    "users.creer": "Création d'un salarié",
    "users.completer": "Compléter une fiche salarié",
    "users.lier": "Lier une fiche salarié existante et compléter les champs vides",
    "assets.creer": "Création d'un matériel",
    "assets.modifier": "Modification d'un matériel",
    "assets.lier": "Lier un matériel existant, sans le modifier",
    "arrivees.creer": "Arrivée d'un salarié et besoins de matériel",
    "corrections.salarie": "Correction d'une fiche salarié",
    "besoins.creer": "Besoin de matériel pour un salarié",
    "statuts.besoin": "Changement de statut d'un besoin de matériel",
    "departs.declarer": "Départ d'un salarié (déclaration ou nouvelle date de sortie)",
    "clotures.depart": "Clôture du départ d'un salarié : il passe sorti, son accès à Kikan est coupé",
    "remises.creer": "Remise de matériel à un salarié (à signer ensuite dans Kikan)",
    "non_restitutions.constater": "Constat de non-restitution de matériel (définitif)",
    "acces.attribuer": "Accès applicatif d'un salarié (attribution ou modification)",
    "retraits_acces.retirer": "Retrait d'un accès applicatif d'un salarié",
    "echeances.reporter": "Report de l'échéance de renouvellement d'un matériel",
}
CHAMPS = {
    "users": (("id_externe", "Identifiant externe"), ("nom", "Nom"), ("prenom", "Prénom"), ("matricule", "Matricule"),
              ("email", "E-mail"), ("service", "Service"), ("code_poste", "Poste"), ("entite_code", "Entité"),
              ("date_arrivee", "Date d'arrivée"), ("homonyme", "Si homonyme")),
    "assets": (("id_externe", "Identifiant externe"), ("type", "Type"), ("marque", "Marque"), ("modele", "Modèle"),
               ("numero_serie", "Numéro de série"), ("identifiant_interne", "Identifiant interne"), ("entite_code", "Entité"),
               ("date_achat", "Date d'achat"), ("fin_garantie", "Fin de garantie"),
               ("echeance_renouvellement", "Échéance de renouvellement"), ("notes", "Notes")),
    "arrivees": (("id_externe", "Identifiant externe"), ("nom", "Nom"), ("prenom", "Prénom"), ("matricule", "Matricule"),
                 ("email", "E-mail"), ("service", "Service"), ("code_poste", "Poste"), ("entite_code", "Entité"),
                 ("date_arrivee", "Date d'arrivée"), ("acronyme", "Acronyme"), ("homonyme", "Si homonyme")),
    "corrections": (("id_externe", "Identifiant externe"), ("nom", "Nom"), ("prenom", "Prénom"), ("matricule", "Matricule"),
                    ("email", "E-mail"), ("service", "Service"), ("code_poste", "Poste"), ("entite_code", "Entité"),
                    ("date_arrivee", "Date d'arrivée"), ("acronyme", "Acronyme"), ("statut", "Statut")),
    "besoins": (("id_externe", "Identifiant externe du besoin"), ("salarie_id_externe", "Identifiant externe du salarié"),
                ("categorie", "Catégorie"), ("gamme", "Gamme"), ("quantite", "Quantité"), ("date_souhaitee", "Date souhaitée"),
                ("commentaire", "Commentaire")),
    "statuts": (("besoin_id", "Numéro du besoin"), ("statut_precedent", "Statut actuel"), ("statut", "Nouveau statut")),
    "departs": (("id_externe", "Identifiant externe du salarié"), ("statut_precedent", "Statut actuel"),
                ("date_sortie_precedente", "Date de sortie actuelle"), ("date_sortie", "Date de sortie")),
    "clotures": (("id_externe", "Identifiant externe du salarié"), ("date_sortie", "Date de sortie"),
                 ("statut_precedent", "Statut actuel"), ("statut", "Nouveau statut")),
    "remises": (("id_externe", "Identifiant externe de la remise"), ("salarie_id_externe", "Identifiant externe du salarié"),
                ("materiel_ids", "Numéros du matériel"), ("besoin_ids", "Numéros des besoins soldés"),
                ("charte_jointe", "Charte jointe")),
    "non_restitutions": (("remise_id", "Numéro de la remise"), ("materiel_ids", "Numéros du matériel"), ("motif", "Motif"),
                         ("statut_salarie_precedent", "Statut actuel du salarié"),
                         ("cloture_du_depart", "Clôture du départ (le salarié passe sorti, son accès à Kikan est coupé)")),
    "acces": (("salarie_id_externe", "Identifiant externe du salarié"), ("application_id", "Numéro de l'application"),
              ("acces_precedent", "Accès actuel"), ("note_precedente", "Niveau actuel"), ("acces", "Accès accordé"),
              ("note", "Niveau (note)")),
    "retraits_acces": (("acces_id", "Numéro de l'accès"), ("application_id", "Numéro de l'application"),
                       ("acces", "Accès accordé"), ("note", "Niveau (note)")),
    "echeances": (("id_externe", "Identifiant externe du matériel"), ("echeance_precedente", "Échéance actuelle"),
                  ("echeance", "Nouvelle échéance"), ("motif", "Motif")),
}
# Lignes de la carte relues par Kikan (jamais dans le contenu ni renvoyees a l'assistant).
CHAMPS_CONTEXTE = {"salarie": "Salarié", "besoin": "Besoin", "materiel": "Matériel", "besoins": "Besoins soldés",
                   "application": "Application"}
_VRAI = {"1", "true", "t", "on", "yes", "y"}


def est_vrai(valeur: str | None) -> bool:
    """Valeur vraie d'un parametre de requete (memes valeurs que FastAPI) ; absente ou autre = faux (refus par defaut)."""
    return (valeur or "").strip().lower() in _VRAI


def roles_de(texte: str | None) -> frozenset:
    return frozenset(r for r in (texte or "").split(",") if r)


def droits_effectifs(droits_jeton: str | set | frozenset, role: str | None, roles_delegants: str | None) -> frozenset:
    """Droits du jeton inter droits du role du compte ; vide si ce role ne peut pas deleguer a ce jeton."""
    jeton = set(droits_jeton.split(",")) if isinstance(droits_jeton, str) else set(droits_jeton)
    if not role or role not in roles_de(roles_delegants) or role not in ROLES_DELEGANTS:
        return frozenset()
    return frozenset(jeton & ROLE_DROITS.get(role, frozenset()))


def intersection_portee(a, b):
    """Portee commune a deux portees (scope.Scope) : celle du jeton et celle du compte qui delegue.

    Une entite est parente de la portee commune si elle est visible ou parente des deux cotes sans etre commune : une
    entite choisie d'un cote peut etre la parente d'une entite choisie de l'autre."""
    if a.globale:
        return b
    if b.globale:
        return a
    ids = frozenset(a.ids & b.ids)
    if not ids:   # rien en commun : aucune parente non plus, sa charte ne s'appliquerait a aucune entite visible
        return type(a)(globale=False, ids=frozenset(), ancestors=frozenset())
    return type(a)(globale=False, ids=ids, ancestors=frozenset(((a.ancestors | a.ids) & (b.ancestors | b.ids)) - ids))


def espace_liens(source: str, account_id: int) -> str:
    """Espace des identifiants externes d'un jeton assistant pour un compte delegant : un meme jeton sert plusieurs personnes
    aux perimetres differents ; un espace commun revelerait qu'un id_externe existe hors du perimetre de l'une d'elles.
    "#" n'est jamais dans un nom de source (motif de la source du jeton) : pas de collision avec un autre systeme."""
    return f"{source}#{account_id}"


def operation_de(genre: str, resultat_simule: str) -> str:
    """Operation affichee a la personne : creer, lier (element existant retrouve) ou completer / modifier ; une arrivee
    ne fait que creer, une correction que modifier."""
    if genre == "arrivees":
        return "arrivees.creer"
    if genre == "corrections":
        return "corrections.salarie"
    if genre == "besoins":
        return "besoins.creer"
    if genre == "statuts":
        return "statuts.besoin"
    if genre == "departs":
        return "departs.declarer"
    if genre == "clotures":
        return "clotures.depart"
    if genre == "remises":
        return "remises.creer"
    if genre == "non_restitutions":
        return "non_restitutions.constater"
    if genre == "acces":
        return "acces.attribuer"
    if genre == "retraits_acces":
        return "retraits_acces.retirer"
    if genre == "echeances":
        return "echeances.reporter"
    if resultat_simule == "cree":
        return f"{genre}.creer"
    if resultat_simule == "lie":
        return f"{genre}.lier"
    return "users.completer" if genre == "users" else "assets.modifier"


def invisible(texte: str) -> bool:
    """Caractere de controle, de format (BiDi, sans chasse, BOM), prive ou non attribue : un recapitulatif qui en contient
    peut s'afficher autrement que la valeur ecrite. Les espaces et sauts de ligne sont reduits avant (integration.clean)."""
    return any(unicodedata.category(c).startswith("C") for c in texte)


def genre_de(operation: str) -> str:
    return operation.split(".", 1)[0]


# Espace de noms des cibles : une nouvelle proposition ne remplace que celle du meme espace et de la meme cible. Un salarie
# (users, arrivees, corrections), un materiel ou un besoin a creer est designe par son id_externe, texte libre ; un statut de
# besoin, par l'identifiant Kikan du besoin. Espace a part, sinon la creation d'un besoin d'id_externe "besoins/42"
# remplacerait le changement de statut en attente du besoin 42 (et inversement).
# Le depart d'un salarie (declaration, puis cloture) est un objet metier distinct de sa fiche : proposer un depart ne
# remplace pas une correction de la fiche en attente, mais une nouvelle date remplace la cloture en attente (et inversement).
# Une remise a creer (designee par son id_externe, texte libre) et le constat de non-restitution d'une remise existante
# (designee par son identifiant Kikan) ont chacun leur espace : un id_externe "remises/42" ne remplace pas un constat en
# attente sur la remise 42, ni l'inverse.
# Acces applicatifs (lot 0d-5) : l'attribution vise l'application d'un salarie (id_externe du salarie et numero de
# l'application), le retrait un acces existant (identifiant Kikan) ; le report d'une echeance vise un materiel par son id_externe
# mais n'est pas sa fiche : il ne remplace pas une modification du materiel en attente (PUT /v1/assets), ni l'inverse.
ESPACE_CIBLE = {"users": "user", "arrivees": "user", "corrections": "user", "assets": "asset", "besoins": "besoin",
                "statuts": "statut_besoin", "departs": "depart", "clotures": "depart", "remises": "remise",
                "non_restitutions": "non_restitution", "acces": "acces_applicatif", "retraits_acces": "retrait_acces",
                "echeances": "echeance"}

# Action d'audit ecrite au clic : celle de la route directe quand elle existe sous un autre nom que api_<genre>_import.
ACTION_CLIC = {"statuts": "api_besoin_statut", "departs": "api_depart", "clotures": "api_depart_cloture",
               "remises": "api_remise", "non_restitutions": "api_non_restitution", "acces": "api_acces_applicatif",
               "retraits_acces": "api_acces_applicatif_retrait", "echeances": "api_echeance_report"}


def meme_espace(genre_a: str, genre_b: str) -> bool:
    return ESPACE_CIBLE[genre_a] == ESPACE_CIBLE[genre_b]


def action_clic(genre: str) -> str:
    return ACTION_CLIC.get(genre, f"api_{genre}_import")


def cible_de(genre: str, contenu: dict) -> str:
    """Cible d'une confirmation (une nouvelle simulation de la meme cible, dans le meme espace ESPACE_CIBLE, remplace
    l'ancienne) : l'id_externe, ou le besoin vise par un changement de statut (sans id_externe)."""
    if genre == "statuts":
        return f"besoins/{contenu['besoin_id']}"
    if genre == "non_restitutions":
        return f"remises/{contenu['remise_id']}"
    if genre == "acces":
        return f"{contenu['salarie_id_externe']}/applications/{contenu['application_id']}"
    if genre == "retraits_acces":
        return f"acces/{contenu['acces_id']}"
    return contenu["id_externe"]


def contenu_canonique(contenu: dict) -> str:
    return json.dumps(contenu, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)


def empreinte(operation: str, cible: str, contenu: dict, version_contrat: str) -> str:
    """SHA-256 du JSON canonique de l'operation, de sa cible, du contenu normalise et de la version du contrat /v1."""
    canon = contenu_canonique({"operation": operation, "cible": cible, "contenu": contenu, "contrat": version_contrat})
    return hashlib.sha256(canon.encode("utf-8")).hexdigest()


def empreinte_etat(valeurs: dict) -> str:
    """SHA-256 de la situation vue a la simulation (valeurs d'une fiche, statut a la creation) : memorisee avec la
    confirmation et comparee a la situation relue sous verrou au clic. Une empreinte plutot qu'une copie : aucune donnee
    lisible de plus dans la confirmation."""
    return hashlib.sha256(contenu_canonique(valeurs).encode("utf-8")).hexdigest()


def forme_courte(empreinte_hex: str) -> str:
    """Empreinte lisible par une personne (carte et journal) : 8 premiers et 4 derniers caracteres."""
    return f"{empreinte_hex[:4]} {empreinte_hex[4:8]} ... {empreinte_hex[-4:]}"


def numero(confirmation_id: str) -> str:
    """Numero affiche (CNF-8F2C) : simple reperage, la securite repose sur l'identifiant complet et le compte."""
    return "CNF-" + confirmation_id[:4].upper()


# Effet reel de l'ecriture sur l'element existant, champ par champ (integration.upsert_user et upsert_asset) :
# "remplir" : un champ vide est rempli, un champ deja renseigne n'est jamais ecrase (_fill_user, casse ignoree) ;
# "lien" : l'element est lie tel quel, seul son identifiant externe change ; "ecraser" : toute valeur proposee non vide remplace.
EFFETS = {"users.lier": "remplir", "users.completer": "remplir", "assets.lier": "lien", "assets.modifier": "ecraser"}
CONSIGNES = frozenset({"homonyme"})   # choix transmis a l'ecriture, jamais un champ de la fiche
# Champs jamais ecrits sur un element existant, quel que soit l'effet (integration.upsert_asset) : l'echeance de
# renouvellement d'un materiel change par le report d'echeance (regles, historique, audit), pas par une mise a jour.
FIGES = {"assets.modifier": {"echeance_renouvellement": "Modifiable seulement par le report d'échéance"}}
LIER_SANS_MODIFIER = "Lier une fiche salarié existante, sans la modifier"


def _texte(valeur) -> str | None:
    """Valeur lisible sur la carte : une liste (numeros du materiel, des besoins) separee par des virgules, un booleen en
    oui ou non."""
    if isinstance(valeur, bool):
        return "oui" if valeur else "non"
    if isinstance(valeur, list):
        valeur = ", ".join(str(v) for v in valeur)
    return None if valeur in (None, "") else str(valeur)


def _apres(effet: str | None, champ: str, propose: str | None, actuel: str | None) -> tuple[str | None, bool]:
    """(valeur de la fiche apres l'ecriture, proposition ignoree) pour un champ d'un element existant."""
    if champ == "id_externe":
        return propose, False
    if propose is None:
        return actuel, False
    if effet == "ecraser" or (effet == "remplir" and actuel is None):
        return propose, False
    meme = propose.lower() == actuel.lower() if effet == "remplir" else propose == actuel
    return actuel, not meme


def ligne_besoin(besoin: dict) -> str:
    """Un besoin souhaite sur une ligne de la carte : categorie, gamme, quantite, date, commentaire."""
    morceaux = [str(besoin.get("categorie"))]
    if besoin.get("gamme"):
        morceaux.append(f"gamme {besoin['gamme']}")
    morceaux.append(f"quantité {besoin.get('quantite') or 1}")
    if besoin.get("date_souhaitee"):
        morceaux.append(f"souhaité le {besoin['date_souhaitee']}")
    if besoin.get("commentaire"):
        morceaux.append(f"commentaire : {besoin['commentaire']}")
    return ", ".join(morceaux)


def statut_a_la_creation(date_arrivee: str | None, aujourd_hui: date) -> str:
    """Statut que la fiche aura : prevu si l'arrivee est future, actif sinon (arrivees.statut_a_l_arrivee)."""
    return "prevu" if date_arrivee and date.fromisoformat(str(date_arrivee)) > aujourd_hui else "actif"


def _lignes_besoins(contenu: dict) -> list[dict]:
    """Une ligne par besoin souhaite ; une ligne vide (null) s'il n'y en a aucun."""
    besoins = contenu.get("besoins") or []
    if not besoins:
        return [{"champ": "besoins", "libelle": "Besoins de matériel", "valeur": None}]
    return [{"champ": f"besoins.{rang}", "libelle": f"Besoin {rang + 1}", "valeur": ligne_besoin(b)}
            for rang, b in enumerate(besoins)]


def _recapitulatif_correction(contenu: dict, avant: dict | None) -> list[dict]:
    """Correction : un champ envoye remplace la valeur (null l'efface), un champ absent n'est pas touche. Sans avant
    (reponse a l'assistant) : seulement les champs envoyes ; avec avant (carte) : tous, valeur = celle apres l'ecriture."""
    lignes = []
    for champ, libelle_champ in CHAMPS["corrections"]:
        envoye = champ in contenu
        propose = _texte(contenu.get(champ))
        if avant is None:
            if envoye:
                lignes.append({"champ": champ, "libelle": libelle_champ, "valeur": propose})
            continue
        actuel = propose if champ == "id_externe" else _texte(avant.get(champ))
        lignes.append({"champ": champ, "libelle": libelle_champ, "valeur": propose if envoye else actuel, "avant": actuel})
    return lignes


def _recapitulatif_avec_contexte(genre: str, contenu: dict, contexte: dict | None) -> list[dict]:
    """Besoin, statut de besoin, depart, cloture, remise ou non-restitution : les champs du contenu ; sur la carte (contexte
    relu par Kikan dans le perimetre de la personne, jamais renvoye a l'assistant), d'abord le salarie et, selon le genre, le
    besoin vise, le materiel et les besoins soldes. La
    situation de depart (statut, date de sortie actuelle) est dans le contenu (donc dans l'empreinte) et revue au clic
    (etat_attendu)."""
    lignes = []
    if contexte is not None:
        lignes = [{"champ": champ, "libelle": CHAMPS_CONTEXTE[champ], "valeur": contexte.get(champ)}
                  for champ in CONTEXTE_DE[genre]]
    return lignes + [{"champ": champ, "libelle": libelle_champ, "valeur": _texte(contenu.get(champ))}
                     for champ, libelle_champ in CHAMPS[genre]]


def recapitulatif(operation: str, contenu: dict, avant: dict | None = None, aujourd_hui: date | None = None,
                  pris: dict[str, str] | None = None, contexte: dict | None = None) -> list[dict]:
    """Tous les champs de l'operation, y compris ceux laisses vides (valeur null). avant = valeurs actuelles de l'element
    existant (carte de la personne seulement, jamais renvoyees a l'assistant) : valeur est alors celle que la fiche aura
    REELLEMENT apres l'ecriture ; une valeur proposee qui ne sera pas ecrite est marquee ignoree (avec la proposition).
    pris = champ -> motif neutre, valeur proposee deja portee par une autre fiche : _fill_user ne remplit pas le champ vide.
    Arrivee : les besoins souhaites suivent, une ligne chacun."""
    pris = pris or {}
    genre = genre_de(operation)
    if genre == "corrections":
        return _recapitulatif_correction(contenu, avant)
    if genre in GENRES_CONTEXTE:
        return _recapitulatif_avec_contexte(genre, contenu, contexte)
    effet = EFFETS.get(operation)
    lignes = []
    for champ, libelle_champ in CHAMPS[genre]:
        propose = _texte(contenu.get(champ))
        ligne = {"champ": champ, "libelle": libelle_champ, "valeur": propose}
        if avant is not None:
            actuel = propose if champ in CONSIGNES else _texte(avant.get(champ))
            apres, ignoree = _apres(effet, champ, propose, actuel)
            if effet == "remplir" and champ in pris and actuel is None and propose is not None:
                apres, ignoree = None, True
                ligne["motif"] = pris[champ]
            fige = FIGES.get(operation, {}).get(champ)
            if fige and propose is not None and propose != actuel:
                apres, ignoree = actuel, True
                ligne["motif"] = fige
            ligne.update(valeur=apres, avant=actuel)
            if ignoree:
                ligne.update(ignoree=True, propose=propose)
        lignes.append(ligne)
    if genre != "arrivees":
        return lignes
    statut = statut_a_la_creation(contenu.get("date_arrivee"), aujourd_hui or jour_local())
    return lignes + [{"champ": "statut", "libelle": "Statut à la création", "valeur": statut}] + _lignes_besoins(contenu)


def libelle(operation: str, recap: list[dict] | None = None) -> str:
    """Libelle de la carte : une liaison de salarie qui ne remplit aucun champ vide le dit."""
    if operation == "users.lier" and recap is not None and not any(
            l["champ"] != "id_externe" and l.get("avant") != l["valeur"] for l in recap):
        return LIER_SANS_MODIFIER
    return OPERATIONS.get(operation, operation)


@dataclass(frozen=True)
class Verdict:
    """Issue d'un clic : code HTTP, nouveau statut (None = inchange) et motif d'annulation eventuel."""
    code: int
    statut: str | None = None
    motif: str | None = None


OK = Verdict(200)


def verdict_clic(*, statut: str, expire_le: datetime, maintenant: datetime, jti_confirmation: str, jti_session: str | None,
                 delegation_active: bool, empreinte_stockee: str, empreinte_envoyee: str, empreinte_recalculee: str,
                 droit_present: bool) -> Verdict:
    """Controles du clic, dans l'ordre (le compte a deja ete verifie : sinon 404 sans rien changer).

    409 deja traitee ; 410 expiree ; 409 + annulee si la session, la delegation ou l'empreinte ne correspondent plus ;
    403 + annulee si le droit a ete retire. Le perimetre et le resultat de l'execution sont controles ensuite."""
    if statut == "expiree":
        return Verdict(410)
    if statut != "en_attente":
        return Verdict(409)
    if maintenant >= expire_le:
        return Verdict(410, "expiree")
    if not jti_session or jti_session != jti_confirmation:
        return Verdict(409, "annulee", "session_fermee")
    if not delegation_active:
        return Verdict(409, "annulee", "delegation_terminee")
    if empreinte_envoyee != empreinte_stockee or empreinte_recalculee != empreinte_stockee:
        return Verdict(409, "annulee", "empreinte_differente")
    if not droit_present:
        return Verdict(403, "annulee", "droit_retire")
    return OK


def verdict_execution(resultat_simule: str, resultat_reel: str, message: str | None, *, id_attendu: int | None = None,
                      id_reel: int | None = None, etat_attendu: str | None = None, etat_reel: str | None = None) -> Verdict:
    """Le resultat reel doit etre celui que la personne a vu (creation, completion...), sur le meme element existant, dans
    la meme situation (etat_attendu : empreinte_etat memorisee a la simulation ; None pour une confirmation qui n'en a pas) ;
    sinon rien n'est ecrit."""
    meme_situation = etat_attendu is None or etat_reel == etat_attendu
    if resultat_reel == resultat_simule and (id_attendu is None or id_reel == id_attendu) and meme_situation:
        return OK
    if resultat_reel == "refuse" and message and "hors perimetre" in replier(message):  # accents et casse ignores
        return Verdict(404, "annulee", "perimetre_retire")
    return Verdict(409, "annulee", "situation_modifiee")


def statut_lu(statut: str, expire_le: datetime, maintenant: datetime) -> str:
    """Statut a montrer : une confirmation en attente dont le delai est passe est expiree (meme avant la purge)."""
    return "expiree" if statut == "en_attente" and maintenant >= expire_le else statut
