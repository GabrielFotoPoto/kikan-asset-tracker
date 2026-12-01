# Kikan - suivi des actifs et remise de materiel signee
# Copyright (C) 2026 Gabriel Chollet
# Developpe avec l'assistance d'une IA (Gemini, Google).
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

"""Droits, genres de confirmation et minimisation des suppressions et de la reforme /v1 (lot 1b).

Fonctions pures, testees sans base (backend/tests/test_suppressions_regles.py). Toute action de ce lot est reservee au role
informatique, exige un droit dedie (jamais coche par defaut) et passe par la confirmation prouvee (0c) : un jeton outil est
refuse (403), meme en simulation. Aucun nom, prenom, e-mail, matricule ni nom de fichier n'est affiche sur la carte.
"""
import hashlib

DROIT_SALARIES_SUPPRESSION = "salaries_suppression"
DROIT_MATERIEL_SUPPRESSION = "materiel_suppression"
DROIT_MATERIEL_REFORME = "materiel_reforme"
DROIT_PJ_SUPPRESSION = "pieces_jointes_tickets_suppression"
DROITS = frozenset({
    DROIT_SALARIES_SUPPRESSION,
    DROIT_MATERIEL_SUPPRESSION,
    DROIT_MATERIEL_REFORME,
    DROIT_PJ_SUPPRESSION,
})

SALARIE_SUPPRESSION = "salarie_suppression"
SALARIES_SUPPRESSION_LOT = "salaries_suppression_lot"
MATERIEL_SUPPRESSION = "materiel_suppression"
MATERIEL_SUPPRESSION_LOT = "materiel_suppression_lot"
MATERIEL_REFORME_LOT = "materiel_reforme_lot"
PIECE_JOINTE_SUPPRESSION = "piece_jointe_suppression"

GENRES = (
    SALARIE_SUPPRESSION,
    SALARIES_SUPPRESSION_LOT,
    MATERIEL_SUPPRESSION,
    MATERIEL_SUPPRESSION_LOT,
    MATERIEL_REFORME_LOT,
    PIECE_JOINTE_SUPPRESSION,
)
GENRES_LOTS = frozenset({
    SALARIES_SUPPRESSION_LOT,
    MATERIEL_SUPPRESSION_LOT,
    MATERIEL_REFORME_LOT,
})

DROIT_DU_GENRE = {
    SALARIE_SUPPRESSION: DROIT_SALARIES_SUPPRESSION,
    SALARIES_SUPPRESSION_LOT: DROIT_SALARIES_SUPPRESSION,
    MATERIEL_SUPPRESSION: DROIT_MATERIEL_SUPPRESSION,
    MATERIEL_SUPPRESSION_LOT: DROIT_MATERIEL_SUPPRESSION,
    MATERIEL_REFORME_LOT: DROIT_MATERIEL_REFORME,
    PIECE_JOINTE_SUPPRESSION: DROIT_PJ_SUPPRESSION,
}

OPERATIONS = {
    f"{SALARIE_SUPPRESSION}.supprimer": "Suppression définitive d'un salarié",
    f"{SALARIES_SUPPRESSION_LOT}.supprimer": "Suppression définitive de salariés en lot",
    f"{MATERIEL_SUPPRESSION}.supprimer": "Suppression définitive d'un matériel",
    f"{MATERIEL_SUPPRESSION_LOT}.supprimer": "Suppression définitive de matériels en lot",
    f"{MATERIEL_REFORME_LOT}.reformer": "Réforme de matériels en lot",
    f"{PIECE_JOINTE_SUPPRESSION}.supprimer": "Suppression définitive d'une pièce jointe de ticket",
}
OPERATION_DU_GENRE = {op.split(".", 1)[0]: op for op in OPERATIONS}

CHAMPS = {
    SALARIE_SUPPRESSION: (
        ("user_id", "Numéro du salarié"),
        ("statut", "Statut actuel"),
        ("entite_code", "Entité"),
        ("tickets_a_purger", "Tickets du salarié purgés en cascade"),
    ),
    SALARIES_SUPPRESSION_LOT: (
        ("a_supprimer", "Salariés à supprimer"),
        ("refuses", "Salariés refusés"),
        ("tickets_a_purger", "Tickets purgés en cascade"),
    ),
    MATERIEL_SUPPRESSION: (
        ("asset_id", "Numéro du matériel"),
        ("identifiant_interne", "Identifiant interne"),
        ("type", "Type"),
        ("statut", "Statut actuel"),
        ("entite_code", "Entité"),
    ),
    MATERIEL_SUPPRESSION_LOT: (
        ("a_supprimer", "Matériels à supprimer"),
        ("refuses", "Matériels refusés"),
    ),
    MATERIEL_REFORME_LOT: (
        ("a_reformer", "Matériels à réformer"),
        ("refuses", "Matériels refusés"),
    ),
    PIECE_JOINTE_SUPPRESSION: (
        ("reference", "Référence du ticket"),
        ("pj_id", "Numéro de la pièce jointe"),
        ("mime_type", "Type MIME"),
        ("taille", "Taille (octets)"),
        ("sha256", "Empreinte SHA-256"),
    ),
}

ACTION_CLIC = {g: f"api_{g}" for g in GENRES}

MAX_LOT = 500
LOT_APERCU_MAX = 25
RESERVE_INFORMATIQUE = "Action réservée au rôle informatique, avec un jeton assistant sous validation humaine"


def refus_role(profil: str) -> tuple[int, str] | None:
    """Seul le role informatique peut supprimer ou reformer (dans son perimetre)."""
    if profil != "informatique":
        return 403, RESERVE_INFORMATIQUE
    return None


def ids_uniques(ids: list[int]) -> list[int]:
    """Dedoublonne les identifiants en preservant l'ordre de la requete."""
    return list(dict.fromkeys(int(i) for i in ids))


def empreinte_ids(ids: list[int]) -> str:
    """Empreinte courte et deterministe d'un ensemble d'identifiants de lot."""
    canon = ",".join(str(i) for i in sorted(set(int(x) for x in ids)))
    return hashlib.sha256(canon.encode("utf-8")).hexdigest()[:12]


def cible_de(genre: str, contenu: dict) -> str:
    """Cible stable et sans donnee personnelle pour une confirmation de suppression ou reforme."""
    if genre == SALARIE_SUPPRESSION:
        return f"salaries/{contenu['user_id']}"
    if genre == SALARIES_SUPPRESSION_LOT:
        return f"salaries/suppression-lot/{empreinte_ids(contenu.get('ids') or [])}"
    if genre == MATERIEL_SUPPRESSION:
        return f"materiel/{contenu['asset_id']}"
    if genre == MATERIEL_SUPPRESSION_LOT:
        return f"materiel/suppression-lot/{empreinte_ids(contenu.get('ids') or [])}"
    if genre == MATERIEL_REFORME_LOT:
        return f"materiel/reforme-lot/{empreinte_ids(contenu.get('ids') or [])}"
    if genre == PIECE_JOINTE_SUPPRESSION:
        return f"tickets/{str(contenu['reference']).upper()}/pieces-jointes/{contenu['pj_id']}"
    raise ValueError(f"Genre inconnu : {genre}")


def lignes_detail_lot(genre: str, contenu: dict) -> list[dict]:
    """Detail plafonne d'un lot pour la carte 0c (identifiants techniques seulement, jamais de nom ni texte libre)."""
    if genre not in GENRES_LOTS:
        return []
    lignes: list[dict] = []
    elements = contenu.get("elements") or []
    est_reforme = genre == MATERIEL_REFORME_LOT
    est_salarie = genre == SALARIES_SUPPRESSION_LOT
    prefixe = "Salarié à supprimer" if est_salarie else ("Matériel à réformer" if est_reforme else "Matériel à supprimer")
    suite_libelle = "Autres salariés à supprimer" if est_salarie else (
        "Autres matériels à réformer" if est_reforme else "Autres matériels à supprimer"
    )
    for rang, el in enumerate(elements[:LOT_APERCU_MAX]):
        morceaux = [f"#{el.get('id')}"]
        if el.get("identifiant_interne"):
            morceaux.append(str(el["identifiant_interne"]))
        if el.get("type"):
            morceaux.append(str(el["type"]))
        if el.get("statut"):
            morceaux.append(str(el["statut"]))
        if el.get("entite_code"):
            morceaux.append(str(el["entite_code"]))
        lignes.append({
            "champ": f"elements.{rang}",
            "libelle": f"{prefixe} {rang + 1}",
            "valeur": " - ".join(morceaux),
        })
    if len(elements) > LOT_APERCU_MAX:
        lignes.append({
            "champ": "elements.suite",
            "libelle": suite_libelle,
            "valeur": f"+ {len(elements) - LOT_APERCU_MAX} autres",
        })
    refus = contenu.get("refus_details") or []
    refus_prefixe = "Salarié refusé" if est_salarie else "Matériel refusé"
    refus_suite = "Autres salariés refusés" if est_salarie else "Autres matériels refusés"
    for rang, r in enumerate(refus[:LOT_APERCU_MAX]):
        ident = f"#{r.get('id')}"
        if r.get("identifiant"):
            ident = f"{ident} ({r['identifiant']})"
        raison = r.get("raison") or "refusé"
        lignes.append({
            "champ": f"refus.{rang}",
            "libelle": f"{refus_prefixe} {rang + 1}",
            "valeur": f"{ident} : {raison}",
        })
    if len(refus) > LOT_APERCU_MAX:
        lignes.append({
            "champ": "refus.suite",
            "libelle": refus_suite,
            "valeur": f"+ {len(refus) - LOT_APERCU_MAX} autres",
        })
    return lignes
