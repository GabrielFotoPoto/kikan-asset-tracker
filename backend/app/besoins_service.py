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

"""Besoins de materiel : regles d'ecriture communes a l'interface (routers/besoins.py) et a l'API /v1 (arrivees.py,
besoins_api.py).

Les categories et leurs gammes sont une liste du Parametrage, geree par l'informatique : un besoin ne cree jamais de valeur.
Aucun commit ici : l'appelant decide (ecriture, ou simulation annulee).
"""
from datetime import date, datetime

from sqlalchemy import func
from sqlmodel import Session, select

from .models import Besoin, BesoinCategorie, User

CATEGORIE_INCONNUE = "Catégorie de besoin inconnue : choisissez une catégorie de la liste"
GAMME_INCONNUE = "Gamme inconnue pour cette catégorie : choisissez une gamme de la liste"


class BesoinInvalide(ValueError):
    """Valeur hors de la liste du Parametrage (message neutre, sans donnee personnelle)."""


def categorie_active(session: Session, nom: str | None) -> str:
    """Nom canonique d'une categorie de besoin active (casse et espaces en bordure ignores) ; vide ou absente : refusee."""
    nom = (nom or "").strip()
    if not nom:
        raise BesoinInvalide(CATEGORIE_INCONNUE)
    trouvee = session.exec(select(BesoinCategorie).where(func.lower(BesoinCategorie.nom) == nom.lower(),
                                                         BesoinCategorie.actif == True)).first()  # noqa: E712
    if trouvee is None:
        raise BesoinInvalide(CATEGORIE_INCONNUE)
    return trouvee.nom


def gamme_de(session: Session, categorie: str, gamme: str | None) -> str | None:
    """Gamme canonique parmi celles proposees pour la categorie ; None si aucune n'est choisie (vide ou faite d'espaces)."""
    gamme = (gamme or "").strip()
    if not gamme:
        return None
    cat = session.exec(select(BesoinCategorie).where(func.lower(BesoinCategorie.nom) == categorie.lower())).first()
    for proposee in (cat.gammes if cat and cat.gammes else []):
        if proposee.lower() == gamme.lower():
            return proposee
    raise BesoinInvalide(GAMME_INCONNUE)


def creer(session: Session, user: User, *, categorie: str, gamme: str | None, quantite: int, commentaire: str | None,
          date_souhaitee: date | None, cree_par: str) -> Besoin:
    """Besoin en demande pour ce salarie ; categorie et gamme controlees, date souhaitee = date d'arrivee par defaut."""
    nom = categorie_active(session, categorie)
    besoin = Besoin(user_id=user.id, type=nom, gamme=gamme_de(session, nom, gamme), quantite=quantite, commentaire=commentaire,
                    date_souhaitee=date_souhaitee or user.date_arrivee, cree_par=cree_par)
    session.add(besoin)
    session.flush()
    return besoin


def changer_statut(session: Session, besoin: Besoin, statut: str, acteur: str) -> None:
    """Nouveau statut, deja controle par besoins_regles.refus_statut ; acteur = qui l'a traite."""
    besoin.statut, besoin.traite_par, besoin.maj_le = statut, acteur, datetime.utcnow()
    session.add(besoin)


def modifier(session: Session, besoin: Besoin, *, champs: set[str], categorie: str | None = None,
             gamme: str | None = None, quantite: int | None = None, commentaire: str | None = None,
             date_souhaitee: date | None = None) -> list[str]:
    """Correction des champs d'un besoin ouvert ; renvoie la liste des noms de champs modifies (sans valeur)."""
    changed: list[str] = []
    if "categorie" in champs:
        nouvelle = categorie_active(session, categorie)
        if nouvelle != besoin.type:
            besoin.type = nouvelle
            changed.append("categorie")
            if "gamme" not in champs and besoin.gamme:
                try:
                    besoin.gamme = gamme_de(session, besoin.type, besoin.gamme)
                except BesoinInvalide:
                    besoin.gamme = None
                    changed.append("gamme")
    if "gamme" in champs:
        nouvelle_gamme = gamme_de(session, besoin.type, gamme)
        if nouvelle_gamme != besoin.gamme:
            besoin.gamme = nouvelle_gamme
            changed.append("gamme")
    if "quantite" in champs and quantite is not None and quantite != besoin.quantite:
        besoin.quantite = quantite
        changed.append("quantite")
    if "commentaire" in champs and commentaire != besoin.commentaire:
        besoin.commentaire = commentaire
        changed.append("commentaire")
    if "date_souhaitee" in champs and date_souhaitee != besoin.date_souhaitee:
        besoin.date_souhaitee = date_souhaitee
        changed.append("date_souhaitee")
    besoin.maj_le = datetime.utcnow()
    session.add(besoin)
    return changed
