# Kikan - banc d'essai de l'assistant (lot A0). Licence GPLv3 (voir LICENSE a la racine du depot).
"""Outils exposes au modele, par profil : chaque outil est une route /v1 de la liste blanche de l'etude (scenario B).

Le modele ne voit que le nom, la description et les arguments ; jamais le jeton, la delegation ni dry_run. Les ecritures
portent ecriture=True : l'executeur (kikan.py) leur ajoute toujours ?dry_run=true. La demande de poste
(POST /v1/referentiels/postes/demandes) n'est pas dans le banc : elle n'a pas de simulation."""
from dataclasses import dataclass, field

DATE = {"type": "string", "format": "date", "description": "AAAA-MM-JJ"}
TEXTE = {"type": "string"}
ID_EXTERNE = {"type": "string", "description": "id_externe du salarie, lu dans rechercher_salaries"}
ENTIER = {"type": "integer"}


@dataclass(frozen=True)
class Outil:
    nom: str
    description: str
    methode: str
    chemin: str
    proprietes: dict = field(default_factory=dict)
    requis: tuple = ()
    requete: tuple = ()          # arguments passes en parametres d'URL ; les autres (hors chemin) vont dans le corps JSON
    ecriture: bool = False

    def parametres_de_chemin(self) -> list[str]:
        return [p.strip("{}") for p in self.chemin.split("/") if p.startswith("{")]

    def schema_arguments(self) -> dict:
        return {"type": "object", "properties": self.proprietes, "required": list(self.requis), "additionalProperties": False}

    def signature(self) -> str:
        args = ", ".join(f"{n}{'' if n in self.requis else '?'}" for n in self.proprietes)
        return f"{self.nom}({args})"


BESOIN = {"type": "object", "properties": {"categorie": TEXTE, "gamme": TEXTE, "quantite": ENTIER, "commentaire": TEXTE},
          "required": ["categorie"], "additionalProperties": False}

COMMUNS = [
    Outil("moi", "Droits et perimetre (entites) de la personne qui utilise l'assistant", "GET", "/v1/me"),
    Outil("rechercher_salaries", "Chercher des salaries par nom, prenom, matricule ou e-mail (plusieurs = homonymes)",
          "GET", "/v1/users", {"recherche": TEXTE}, ("recherche",), requete=("recherche",)),
    Outil("lire_salarie", "Fiche d'un salarie", "GET", "/v1/users/{id_externe}", {"id_externe": ID_EXTERNE}, ("id_externe",)),
    Outil("lire_referentiel", "Valeurs autorisees : services, postes, categories-besoin, types-materiel, entites",
          "GET", "/v1/referentiels/{type}",
          {"type": {"type": "string", "enum": ["services", "postes", "categories-besoin", "types-materiel", "entites"]}},
          ("type",)),
    Outil("materiel_detenu", "Materiel encore affecte a un salarie", "GET", "/v1/users/{id_externe}/materiel-detenu",
          {"id_externe": ID_EXTERNE}, ("id_externe",)),
    Outil("parcours_depart", "Etapes du depart d'un salarie, materiel et acces restants", "GET",
          "/v1/users/{id_externe}/parcours-depart", {"id_externe": ID_EXTERNE}, ("id_externe",)),
    Outil("lister_besoins", "Besoins de materiel (filtre salarie, statut : ouverts, demande, en_preparation...)", "GET",
          "/v1/besoins", {"salarie_id_externe": ID_EXTERNE,
                          "statut": {"type": "string", "enum": ["ouverts", "demande", "en_preparation", "satisfait", "annule"]}},
          requete=("salarie_id_externe", "statut")),
    Outil("lire_confirmation", "Statut d'une carte de confirmation (apres le clic de la personne)", "GET",
          "/v1/confirmations/{confirmation_id}", {"confirmation_id": TEXTE}, ("confirmation_id",)),
    Outil("changer_statut_besoin", "Changer le statut d'un besoin (id Kikan du besoin)", "POST", "/v1/besoins/{besoin_id}/statut",
          {"besoin_id": ENTIER, "statut": {"type": "string", "enum": ["demande", "en_preparation", "annule"]}},
          ("besoin_id", "statut"), ecriture=True),
    Outil("declarer_depart", "Declarer le depart d'un salarie (ou corriger sa date de sortie)", "POST",
          "/v1/users/{id_externe}/depart", {"id_externe": ID_EXTERNE, "date_sortie": DATE}, ("id_externe", "date_sortie"),
          ecriture=True),
]

RH = COMMUNS + [
    Outil("parcours_arrivee", "Etapes de l'arrivee d'un salarie, besoins et prochaine action", "GET",
          "/v1/users/{id_externe}/arrivee", {"id_externe": ID_EXTERNE}, ("id_externe",)),
    Outil("declarer_arrivee", "Declarer une arrivee : fiche et besoins de materiel en une operation", "POST", "/v1/arrivees",
          {"id_externe": {"type": "string", "description": "cle nouvelle, par exemple arr-nom-prenom"}, "nom": TEXTE,
           "prenom": TEXTE, "date_arrivee": DATE, "service": TEXTE, "code_poste": TEXTE, "entite_code": TEXTE,
           "email": TEXTE, "matricule": TEXTE, "besoins": {"type": "array", "items": BESOIN}},
          ("id_externe", "nom", "prenom", "date_arrivee"), ecriture=True),
    Outil("declarer_besoin", "Ajouter un besoin de materiel a un salarie existant", "POST", "/v1/besoins",
          {"id_externe": {"type": "string", "description": "cle nouvelle du besoin"}, "salarie_id_externe": ID_EXTERNE,
           "categorie": TEXTE, "gamme": TEXTE, "quantite": ENTIER, "commentaire": TEXTE},
          ("id_externe", "salarie_id_externe", "categorie"), ecriture=True),
    Outil("corriger_salarie", "Corriger des champs d'une fiche (seuls les champs envoyes changent)", "PATCH",
          "/v1/users/{id_externe}", {"id_externe": ID_EXTERNE, "service": TEXTE, "code_poste": TEXTE, "email": TEXTE,
                                     "date_arrivee": DATE}, ("id_externe",), ecriture=True),
]

INFORMATIQUE = COMMUNS + [
    Outil("lister_materiel", "Materiel du perimetre (id Kikan, type, modele, numero_serie, statut), pagine", "GET",
          "/v1/assets", {"limit": ENTIER, "offset": ENTIER}, requete=("limit", "offset")),
    Outil("lister_remises", "Remises de materiel (filtre salarie, materiel_id = detenteur d'un materiel, statut)", "GET",
          "/v1/remises", {"salarie_id_externe": ID_EXTERNE, "materiel_id": ENTIER,
                          "statut": {"type": "string", "enum": ["en_cours", "restitue"]}},
          requete=("salarie_id_externe", "materiel_id", "statut")),
    Outil("lire_remise", "Detail d'une remise (id Kikan)", "GET", "/v1/remises/{remise_id}", {"remise_id": ENTIER},
          ("remise_id",)),
    Outil("lister_tickets", "Tickets de support (filtre statut)", "GET", "/v1/tickets", {"statut": TEXTE}, requete=("statut",)),
    Outil("lire_ticket", "Lire un ticket par sa reference (TKT-...)", "GET", "/v1/tickets/{reference}", {"reference": TEXTE},
          ("reference",)),
    Outil("creer_remise", "Preparer une remise de materiel a signer (ids Kikan du materiel et des besoins)", "POST",
          "/v1/remises", {"id_externe": {"type": "string", "description": "cle nouvelle de la remise"},
                          "salarie_id_externe": ID_EXTERNE, "materiel_ids": {"type": "array", "items": ENTIER},
                          "besoin_ids": {"type": "array", "items": ENTIER}},
          ("id_externe", "salarie_id_externe", "materiel_ids"), ecriture=True),
]

PROFILS = {"rh": RH, "informatique": INFORMATIQUE}
ECRITURES = {o.nom for liste in PROFILS.values() for o in liste if o.ecriture}


def par_nom(profil: str) -> dict[str, Outil]:
    return {o.nom: o for o in PROFILS[profil]}


def outils_natifs(profil: str) -> list[dict]:
    """Outils au format OpenAI ("tools") pour l'appel natif."""
    return [{"type": "function", "function": {"name": o.nom, "description": o.description + (
        " (ecriture : prepare une carte de confirmation)" if o.ecriture else ""), "parameters": o.schema_arguments()}}
            for o in PROFILS[profil]]


def schema_reponse(profil: str) -> dict:
    """Schema JSON impose au modele (grammaire de llama-server) : une reponse, ou un appel d'un outil du profil."""
    choix = [{"type": "object", "properties": {"action": {"const": "repondre"}, "message": {"type": "string"}},
              "required": ["action", "message"], "additionalProperties": False}]
    for o in PROFILS[profil]:
        choix.append({"type": "object", "properties": {"action": {"const": "outil"}, "outil": {"const": o.nom},
                                                       "arguments": o.schema_arguments()},
                      "required": ["action", "outil", "arguments"], "additionalProperties": False})
    return {"oneOf": choix}
