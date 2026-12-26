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

"""Regle de premiere connexion : une fiche salarie n'est rattachee a une identite de l'annuaire (LDAP ou Microsoft 365) que
jusqu'a sa date `users.premiere_liaison_jusqu_au`, une seule fois. Date absente ou depassee : refus, l'informatique autorise.

La regle ne concerne que ce rattachement : un compte deja lie, un compte local et un compte de secours n'y passent jamais.
"""
from datetime import date, timedelta

from pydantic import BaseModel
from sqlalchemy import true, update
from sqlmodel import Session, select

from . import durees_connexion, ordre_verrous
from .docname import jour_local
from .models import Account, EmployeeStatus, Role, User

JOURS_AUTORISATION = durees_connexion.BORNES["premiere_liaison_autorisation_jours"][0]


class LiaisonAValider(Exception):
    """La fiche existe mais sa premiere connexion n'est pas (ou plus) permise. L'appelant repond comme pour un inconnu."""

    def __init__(self, user_id: int):
        super().__init__("premiere connexion a valider")
        self.cible = f"users/{user_id}"

    def tracer(self, *, ip: str, status: int | None = None) -> None:
        """Au journal sous le plafond des echecs de connexion : au-dela, le refus est compte dans le total."""
        from .audit import audit
        from .echecs_connexion import plafond

        if plafond.a_detailler("anonyme", "premiere_liaison_a_valider", ip=ip, status=status):
            audit("anonyme", "premiere_liaison_a_valider", target=self.cible, ip=ip, status=status)


def fiche_a_lier(session: Session, filtre) -> User | None:
    """Fiche active unique qui repond au filtre, verrouillee avec son compte (rangs 3 et 4) puis relue. Les verrous durent
    jusqu'a la fin de la transaction : en cas de refus, l'appelant l'annule avant toute autre ecriture ou attente."""
    requete = select(User).where(filtre, User.statut == EmployeeStatus.actif)
    fiches = session.exec(requete).all()
    if len(fiches) != 1:
        return None
    ordre_verrous.verrouiller_salaries_et_comptes(session, [fiches[0].id])
    relues = session.exec(requete.execution_options(populate_existing=True)).all()
    return relues[0] if relues == fiches else None


def consommer(session: Session, user: User) -> None:
    """Use la permission de la fiche (tenue par fiche_a_lier), ou refuse."""
    if user.premiere_liaison_jusqu_au is None or user.premiere_liaison_jusqu_au < jour_local():
        raise LiaisonAValider(user.id)
    user.premiere_liaison_jusqu_au, user.premiere_liaison_autorisee = None, False
    session.add(user)


class PremiereLiaisonLue(BaseModel):
    """Etat d'une fiche pour l'informatique. `liee` : a tous les annuaires utilisables. `jusqu_au` : permission en cours ; vide si
    la fiche est liee, partie ou a valider."""

    liee: bool
    jusqu_au: date | None
    a_valider: bool


def regle_active(session: Session) -> bool:
    """Sans LDAP ni Microsoft 365, la regle ne concerne personne."""
    from . import ldap_auth, sso_policy

    return sso_policy.is_active(session) or ldap_auth.is_active(session)


def motifs_sans_autorisation(session: Session, condition=true()) -> dict[int, tuple[str | None, date | None]]:
    """Pour chaque fiche : pourquoi une autorisation serait sans objet (None : la fiche est a valider), et sa date.

    Seuls comptent les annuaires utilisables, et chacun a sa liaison : une fiche liee par LDAP est a valider pour Microsoft 365.
    Aucun annuaire actif : les deux comptent, l'autorisation peut preceder l'activation."""
    from . import ldap_auth, sso_policy

    sso = sso_policy.is_active(session)
    ldap = ldap_auth.is_active(session) and (not sso or sso_policy.read(session)["mode_local"] == "autorise")
    if not sso and not ldap:
        sso = ldap = True
    matricule_ldap = ldap and ldap_auth.read_settings(session)["attribut"] == "sAMAccountName"
    aujourd_hui = jour_local()

    def motif(fiche) -> str | None:
        reste_sso, reste_ldap = sso and not fiche.sso_oid, ldap and not fiche.external_uid
        if not reste_sso and not reste_ldap:
            return "deja_lie"
        if fiche.statut in (EmployeeStatus.en_depart, EmployeeStatus.sorti):
            return "parti"
        if fiche.role is not None and (fiche.role != Role.demandeur or not fiche.actif):
            return "compte_ferme_ou_a_role"
        if fiche.premiere_liaison_jusqu_au is not None and fiche.premiere_liaison_jusqu_au >= aujourd_hui:
            return "delai_en_cours"
        if fiche.statut != EmployeeStatus.actif:
            return "pas_encore_actif"
        par_matricule = reste_ldap and matricule_ldap
        par_email = reste_sso or not par_matricule
        if (par_email and fiche.email) or (par_matricule and fiche.matricule) or (reste_sso and fiche.sso_upn):
            return None
        return "sans_email" if par_email else "sans_matricule"

    requete = select(User.id, User.statut, User.email, User.matricule, User.premiere_liaison_jusqu_au, Account.role, Account.actif,
                     Account.external_uid, Account.sso_oid, Account.sso_upn).join(
                         Account, Account.user_id == User.id, isouter=True).where(condition)
    return {fiche.id: (motif(fiche), fiche.premiere_liaison_jusqu_au) for fiche in session.exec(requete).all()}


def etats(session: Session) -> dict[int, PremiereLiaisonLue]:
    return {user_id: PremiereLiaisonLue(liee=motif == "deja_lie", jusqu_au=jour if motif == "delai_en_cours" else None,
                                        a_valider=motif is None)
            for user_id, (motif, jour) in motifs_sans_autorisation(session).items()}


def autoriser(session: Session, ids: list[int]) -> date:
    """Permet la premiere connexion de ces fiches pendant la duree reglee (7 jours par defaut). Fiches verrouillees par l'appelant."""
    jours = durees_connexion.premiere_liaison_autorisation_jours(session)
    fin = jour_local() + timedelta(days=jours)
    session.exec(update(User).where(User.id.in_(ids)).values(
        premiere_liaison_jusqu_au=fin, premiere_liaison_autorisee=True))
    return fin
