# Kikan - suivi des actifs et remise de materiel signee
# Copyright (C) 2026 Gabriel Chollet
# Developpe avec l'assistance d'une IA (ChatGPT, OpenAI).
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

"""Droits et minimisation des lectures /v1 du journal d'audit, des revues d'acces et du RGPD (lot 1f, parties 1 et 2).

Fonctions pures, testees sans base (backend/tests/test_audit_revues_regles.py) : les routes /v1 appellent les memes
fonctions que l'ecran, puis retirent ici ce qu'une machine n'a pas besoin de lire (texte libre, comptes des operateurs,
adresse IP, pseudonymes stables dem-<id> des comptes demandeurs).
"""
import re

# Lisibles par un assistant de tout role qui voit les revues a l'ecran (rh, informatique, lecture), dans son perimetre.
DROITS_COMMUNS = frozenset({"revues_lecture", "revues_acces_lecture"})
# Reserves au role informatique, comme a l'ecran : journal d'audit, retraits a faire, reglage de la periode, rapport scelle
# d'une revue et lectures RGPD (conservation, etat et apercu de la purge, documents a supprimer).
DROITS_INFORMATIQUE = frozenset({"audit_lecture", "revues_retraits_lecture", "revues_periode_lecture",
                                 "revues_rapport_lecture", "rgpd_lecture"})
DROITS = DROITS_COMMUNS | DROITS_INFORMATIQUE

RECHERCHE_LIGNES_V1 = "/v1/revues/{revue_id}/lignes/recherche"

# Pseudonymes des comptes du portail demandeur (dem-<id>, dem-<oid>) : remplaces par une valeur fixe non correlable
# sur /v1 (decision DPO) afin de ne reveler ni l'existence ni l'activite individuelle d'un demandeur ni son identifiant.
PREFIXE_PSEUDONYME_DEMANDEUR = "dem-"
PSEUDONYME_DEMANDEUR_MASQUE = "demandeur"
_RE_PSEUDONYME_DEMANDEUR = re.compile(r"(?<![A-Za-z0-9_:])dem-[A-Za-z0-9_-]+", re.IGNORECASE)

# Journal : ni detail (texte libre, compte delegant) ni adresse IP, qui restent a l'ecran Journal.
# Le rang et l'empreinte de chaine (HMAC, non reversible) servent a la lecture incrementale et a la verification.
CHAMPS_JOURNAL = ("id", "ts", "actor", "action", "target", "status", "confirme_par", "chaine_seq", "chaine_empreinte")
# Revue : sans le compte qui l'a lancee ou cloturee.
COMPTES_REVUE = ("cree_par", "cloture_par")
# Ligne de revue : sans precision ni commentaire (texte libre) ni compte du reviseur.
CHAMPS_LIGNE = ("id", "matricule", "salarie", "application", "anomalie", "decision", "decide_le", "retrait")
# Rapport des acces : sans precision (texte libre) ni compte qui a attribue l'acces.
CHAMPS_RETIRES_ACCES = ("note", "attribue_par")


def masquer_pseudonyme_demandeur(valeur: str | None) -> str | None:
    """Remplace tout pseudonyme dem-* par la valeur fixe non correlable 'demandeur'."""
    if not valeur:
        return valeur
    return _RE_PSEUDONYME_DEMANDEUR.sub(PSEUDONYME_DEMANDEUR_MASQUE, valeur)


def entree_journal(ligne) -> dict:
    sortie = {champ: getattr(ligne, champ) for champ in CHAMPS_JOURNAL}
    for champ in ("actor", "target", "confirme_par"):
        sortie[champ] = masquer_pseudonyme_demandeur(sortie[champ])
    return sortie


def revue(donnees: dict) -> dict:
    return {cle: valeur for cle, valeur in donnees.items() if cle not in COMPTES_REVUE}


def ligne_revue(ligne, libelle: str | None) -> dict:
    valeurs = {"salarie": libelle, **{c: getattr(ligne, c) for c in CHAMPS_LIGNE if c != "salarie"}}
    return {c: valeurs[c] for c in CHAMPS_LIGNE}


def acces(ligne: dict) -> dict:
    return {cle: valeur for cle, valeur in ligne.items() if cle not in CHAMPS_RETIRES_ACCES}


def retrait(ligne: dict) -> dict:
    return {cle: valeur for cle, valeur in ligne.items() if cle != "commentaire"}


def reglage(vue: dict) -> dict:
    """Historique du reglage sans le compte qui a change la periode."""
    return {**vue, "historique": [{c: v for c, v in h.items() if c != "compte"} for h in vue["historique"]]}


# Rapport d'une revue : matricule (comme le PDF scelle), sans nom, commentaire ni compte du reviseur.
CHAMPS_LIGNE_RAPPORT = ("matricule", "application", "entite_id", "anomalie", "decision", "decide_le")
# Apercu de la purge : reglages et comptes seulement, jamais les listes (noms, matricules, references de tickets).
CHAMPS_APERCU_PURGE = ("retention_mois", "delai_grace_jours", "retention_tickets_clos_mois", "retention_stats_tickets_mois",
                       "retention_audit_mois", "audit_count", "audit_date_limite", "count", "tickets_clos_count",
                       "tickets_stats_count")
# Document a supprimer : sans la reference de stockage, dont le nom de fichier contient le nom du salarie.
CHAMPS_DOCUMENT = ("id", "statut", "type_doc", "moteur", "echeance", "echu", "empreinte")


def ligne_rapport(ligne) -> dict:
    return {c: getattr(ligne, c) for c in CHAMPS_LIGNE_RAPPORT}


def apercu_purge(apercu: dict) -> dict:
    return {c: apercu[c] for c in CHAMPS_APERCU_PURGE}


def document(doc: dict) -> dict:
    return {c: doc[c] for c in CHAMPS_DOCUMENT}
