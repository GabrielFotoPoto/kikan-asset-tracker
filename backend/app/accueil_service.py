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

"""Agregats SQL legers pour l'accueil et les badges du menu (audit UX E9)."""
from datetime import date, datetime, timedelta

from sqlalchemy import func
from sqlmodel import Session, select

from . import appsettings, certfr_veille_service, fuites_fournisseurs_service
from .accents import sql_replier
from .docname import jour_local
from .echeance_regles import A_RENOUVELER
from .lecture_minimisee import voit_service_et_dates
from .models import Asset, AssetStatus, Besoin, EmployeeStatus, Role, User
from .revue_acces import compter_anomalies
from .scope import Scope
from .vue_salarie import salarie_depart_accueil

BESOINS_A_TRAITER = ("demande", "en_preparation")
STATUTS_A_RENOUVELER = tuple(AssetStatus(s) for s in A_RENOUVELER)
LIMITE_DEPARTS_ACCUEIL = 50
JOURS_SORTIS_RECENTS = 90
JOURS_SORTIS_RECENTS_KEY = "accueil_jours_sortis_recents"
JOURS_SORTIS_RECENTS_MIN = 7
JOURS_SORTIS_RECENTS_MAX = 365


def lire_jours_sortis_recents(session: Session) -> int:
    """Duree reglable des sortis recents ; valeur absente, illisible ou hors bornes : 90 (jamais d'erreur 500)."""
    return appsettings.lire_entier(
        appsettings.get(session, JOURS_SORTIS_RECENTS_KEY),
        JOURS_SORTIS_RECENTS, JOURS_SORTIS_RECENTS_MIN, JOURS_SORTIS_RECENTS_MAX,
        illisible=JOURS_SORTIS_RECENTS,
    )


def compter_besoins(session: Session, scope: Scope) -> int:
    """Nombre de besoins a traiter (demande ou en_preparation) dans la portee du compte."""
    return int(session.exec(
        scope.users(
            select(func.count())
            .select_from(Besoin)
            .join(User, User.id == Besoin.user_id)
            .where(Besoin.statut.in_(BESOINS_A_TRAITER))
        )
    ).one())


def compter_retard(session: Session, scope: Scope, aujourd_hui: date | None = None) -> int:
    """Nombre de materiels a renouveler dont l'echeance est strictement depassee, dans la portee du compte."""
    jour = aujourd_hui or jour_local()
    return int(session.exec(
        scope.where(
            select(func.count())
            .select_from(Asset)
            .where(
                Asset.echeance_renouvellement.is_not(None),
                Asset.echeance_renouvellement < jour,
                Asset.statut.in_(STATUTS_A_RENOUVELER),
            ),
            Asset.entite_id,
        )
    ).one())


def _compter_utilisateurs_par_statut(session: Session, scope: Scope) -> dict[str, int]:
    """Agrege les salaries de la portee par statut en un seul GROUP BY SQL."""
    lignes = session.exec(
        scope.users(select(User.statut, func.count()).group_by(User.statut))
    ).all()
    return {getattr(statut, "value", statut): int(nb) for statut, nb in lignes}


def compter_mouvements(session: Session, scope: Scope) -> tuple[int, int]:
    """Nombre d'arrivees a preparer (`prevu`) et de departs a suivre (`en_depart`) en un seul GROUP BY SQL."""
    lignes = session.exec(
        scope.users(
            select(User.statut, func.count())
            .where(User.statut.in_((EmployeeStatus.prevu, EmployeeStatus.en_depart)))
            .group_by(User.statut)
        )
    ).all()
    par_statut = {getattr(statut, "value", statut): int(nb) for statut, nb in lignes}
    return (
        par_statut.get(EmployeeStatus.prevu.value, 0),
        par_statut.get(EmployeeStatus.en_depart.value, 0),
    )


def _compteurs_veille(session: Session, maintenant: datetime | None) -> dict[str, int]:
    """Cartes des veilles CERT-FR et fuites fournisseurs : avis publics, donc sans portee d'entite."""
    valeurs = {
        "avis_a_valider": certfr_veille_service.compter_a_valider(session),
        "fuites_a_valider": fuites_fournisseurs_service.compter_a_valider(session),
        "veille_jours_sans_lecture": certfr_veille_service.jours_sans_lecture(session, maintenant),
    }
    return {cle: valeur for cle, valeur in valeurs.items() if valeur}


def compteurs_accueil(
    session: Session,
    scope: Scope,
    role: str,
    *,
    aujourd_hui: date | None = None,
    mouvements: tuple[int, int] | None = None,
    maintenant: datetime | None = None,
) -> dict[str, int]:
    """Compteurs des badges du menu, calcules par count/group by SQL dans la portee effective du compte.

    - `besoins` : renvoye aux roles `informatique` et `lecture` (absent pour `rh`).
    - `retard` : renvoye uniquement au role `informatique` (absent pour `rh` et `lecture`,
      comme `GET /renouvellements`, pour eviter un COUNT inutile et minimiser les donnees).
    - `arrivees` (`prevu`) et `departs` (`en_depart`) : renvoyes aux roles `informatique` et `rh`
      (absents pour `lecture`, qui n'a ni action ni acces aux dates d'arrivee et de sortie).
    - `avis_a_valider` et `veille_jours_sans_lecture` (veille CERT-FR) : role `informatique` seul, presents seulement
      s'il y a quelque chose a signaler.
    """
    resultat: dict[str, int] = {}
    if role != Role.rh.value:
        resultat["besoins"] = compter_besoins(session, scope)
    if role == Role.informatique.value:
        resultat["retard"] = compter_retard(session, scope, aujourd_hui)
        resultat.update(_compteurs_veille(session, maintenant))
    if voit_service_et_dates(role):
        arrivees, departs = mouvements if mouvements is not None else compter_mouvements(session, scope)
        resultat["arrivees"] = arrivees
        resultat["departs"] = departs
    return resultat


def compter_utilisateurs(session: Session, scope: Scope) -> dict[str, int]:
    """Agrege les salaries de la portee (tous statuts pour `total`, et `en_depart`) par un seul GROUP BY SQL."""
    par_statut = _compter_utilisateurs_par_statut(session, scope)
    return {
        "total": sum(par_statut.values()),
        "en_depart": par_statut.get(EmployeeStatus.en_depart.value, 0),
    }


def compter_actifs(session: Session, scope: Scope) -> dict[str, int]:
    """Agrege le parc de la portee (`total`, `affecte`, `stock`) par un seul GROUP BY SQL."""
    lignes = session.exec(
        scope.where(select(Asset.statut, func.count()).group_by(Asset.statut), Asset.entite_id)
    ).all()
    par_statut = {getattr(statut, "value", statut): int(nb) for statut, nb in lignes}
    return {
        "total": sum(par_statut.values()),
        "affecte": par_statut.get(AssetStatus.affecte.value, 0),
        "stock": par_statut.get(AssetStatus.stock.value, 0),
    }


def lister_departs_accueil(
    session: Session,
    scope: Scope,
    role: str,
    *,
    total_en_depart: int,
    aujourd_hui: date | None = None,
    limite: int = LIMITE_DEPARTS_ACCUEIL,
) -> dict:
    """Listes filtrees, triees et bornees des departs du tableau de bord, projetees via vue_salarie.py.

    - `en_depart` : trie par `date_sortie` croissante (sans date en fin) puis nom/prenom pour `informatique` et `rh` ;
      strictement par nom/prenom pour `lecture` (sans jamais trier ni renvoyer `date_sortie`).
    - `sortis_recents` (duree reglable, 90 jours par defaut, `date_sortie` decroissante) : calcule et renvoye uniquement
      pour `informatique` et `rh` ; cles `sortis_recents`, `sortis_recents_total` et `jours_sortis_recents` absentes pour
      `lecture`.
    """
    avec_date = voit_service_et_dates(role)
    # Repli des accents via accents.sql_replier : tri francais independant de la collation PostgreSQL du conteneur
    # (les diacritiques sont ramenes a leur lettre de base puis departages par prenom/id, sans dependance ICU locale).
    ordre_nom = (sql_replier(User.nom).asc(), sql_replier(User.prenom).asc(), User.id.asc())
    stmt_en_depart = scope.users(select(User).where(User.statut == EmployeeStatus.en_depart))
    if avec_date:
        stmt_en_depart = stmt_en_depart.order_by(User.date_sortie.asc().nulls_last(), *ordre_nom)
    else:
        stmt_en_depart = stmt_en_depart.order_by(*ordre_nom)
    rows_en_depart = session.exec(stmt_en_depart.limit(limite)).all()

    resultat: dict = {
        "limite": limite,
        "en_depart": [salarie_depart_accueil(u, role) for u in rows_en_depart],
        "en_depart_total": total_en_depart,
    }
    if not avec_date:
        return resultat

    jour = aujourd_hui or jour_local()
    jours_sortis = lire_jours_sortis_recents(session)
    seuil = jour - timedelta(days=jours_sortis)
    # Parite volontaire avec l'ancien filtre navigateur : pas de borne haute sur date_sortie (un salarie deja passe
    # en statut 'sorti' avec une date_sortie future reste visible dans la liste).
    filtre_sortis = (
        User.statut == EmployeeStatus.sorti,
        User.date_sortie.is_not(None),
        User.date_sortie >= seuil,
    )
    rows_sortis = session.exec(
        scope.users(select(User).where(*filtre_sortis))
        .order_by(User.date_sortie.desc(), *ordre_nom)
        .limit(limite)
    ).all()
    if len(rows_sortis) < limite:
        total_sortis = len(rows_sortis)
    else:
        total_sortis = int(session.exec(
            scope.users(select(func.count()).select_from(User).where(*filtre_sortis))
        ).one())
    resultat["sortis_recents"] = [salarie_depart_accueil(u, role) for u in rows_sortis]
    resultat["sortis_recents_total"] = total_sortis
    resultat["jours_sortis_recents"] = jours_sortis
    return resultat


def tableau_de_bord_accueil(
    session: Session,
    scope: Scope,
    role: str,
    *,
    aujourd_hui: date | None = None,
    limite: int = LIMITE_DEPARTS_ACCUEIL,
) -> dict:
    """Donnees agregees de la page Aujourd'hui (audit UX E9, lot 1) : chiffres cles, compteurs et departs bornes."""
    jour = aujourd_hui or jour_local()
    par_statut = _compter_utilisateurs_par_statut(session, scope)
    utilisateurs = {
        "total": sum(par_statut.values()),
        "en_depart": par_statut.get(EmployeeStatus.en_depart.value, 0),
    }
    mouvements = (
        par_statut.get(EmployeeStatus.prevu.value, 0),
        utilisateurs["en_depart"],
    )
    actifs = compter_actifs(session, scope)
    compteurs = {
        **compteurs_accueil(session, scope, role, aujourd_hui=jour, mouvements=mouvements),
        "anomalies": compter_anomalies(session, scope, today=jour),
    }
    departs = lister_departs_accueil(
        session,
        scope,
        role,
        total_en_depart=utilisateurs["en_depart"],
        aujourd_hui=jour,
        limite=limite,
    )
    return {
        "utilisateurs": utilisateurs,
        "actifs": actifs,
        "compteurs": compteurs,
        "departs": departs,
    }
