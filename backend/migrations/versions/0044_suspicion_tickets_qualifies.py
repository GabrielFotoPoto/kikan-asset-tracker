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

"""Rattrapage : un ticket deja qualifie (signale, incident, sans suite) ne garde plus de suspicion active (phishing, vol).

Avant #530, passer un ticket en « signale » par une modification (nature de securite) laissait la suspicion en place : le ticket etait
a la fois qualifie et suspect. Le code corrige le cas pour l'avenir ; cette migration applique la meme regle aux tickets existants :
la suspicion passe a « aucune ». L'etat « ecartee » (decision de l'informatique) est laisse tel quel, ainsi que les tickets non
qualifies (niveau « aucun ») : leur suspicion attend toujours une decision.

Trace : une entree d'audit « ticket_suspicion_effacee » par ticket (acteur « systeme », cible = reference du ticket, detail
« suspicion=phishing->aucune », aucune adresse ni objet), ecrite par le code d'audit chaine (audit_chaine.ecrire_entree) dans la meme
transaction que la modification : la chaine d'empreintes HMAC reste continue et verifiable ; tout est annule ensemble si la migration
echoue. Elle exige donc la meme cle secrete que l'application (KIKAN_SECRET_KEY ou KIKAN_AUDIT_HMAC_KEY), comme au demarrage de l'API.
Ces entrees ne partent pas vers le SIEM (la migration ne passe pas par le commit de session qui l'alimente).
Ni maj_le ni maj_publique_le ne bougent : ce n'est pas un evenement de la vie du ticket, seulement une mise en coherence.

Limite de conception : la migration utilise le modele d'audit courant (AuditLog). Une migration future qui ajouterait une colonne
obligatoire a audit_log devra tenir compte de ce rattrapage.

Retour arriere : sans effet. L'effacement n'est pas reversible (les valeurs precedentes sont dans les entrees d'audit, qui ne sont pas
supprimees) ; pour retrouver l'etat d'avant la mise a jour, restaurer la sauvegarde faite avant la mise a jour.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0044"
down_revision: Union[str, None] = "0043"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

ACTEUR = "systeme"
ACTION_AUDIT = "ticket_suspicion_effacee"
SUSPICIONS_ACTIVES = ("phishing", "vol")
NOUVELLE = "aucune"

_TICKETS = sa.table(
    "tickets",
    sa.column("id", sa.Integer),
    sa.column("reference", sa.String),
    sa.column("niveau_securite", sa.String),
    sa.column("suspicion_securite", sa.String),
)


def rattraper(connexion) -> list[tuple[str, str]]:
    """Efface la suspicion active des tickets qualifies et trace chaque effacement. Renvoie (reference, ancienne suspicion) par ticket."""
    from sqlmodel import Session

    from app import audit_chaine
    from app.tickets import detail_suspicion_effacee

    cibles = connexion.execute(
        sa.select(_TICKETS.c.id, _TICKETS.c.reference, _TICKETS.c.suspicion_securite)
        .where(_TICKETS.c.niveau_securite != "aucun", _TICKETS.c.suspicion_securite.in_(SUSPICIONS_ACTIVES))
        .order_by(_TICKETS.c.id)
        .with_for_update()
    ).all()
    if not cibles:
        return []
    with Session(bind=connexion) as session:
        for ident, reference, ancienne in cibles:
            connexion.execute(sa.update(_TICKETS).where(_TICKETS.c.id == ident).values(suspicion_securite=NOUVELLE))
            audit_chaine.ecrire_entree(session, ACTEUR, ACTION_AUDIT, target=reference, detail=detail_suspicion_effacee(ancienne, NOUVELLE))
    return [(reference, ancienne) for _, reference, ancienne in cibles]


def upgrade() -> None:
    rattraper(op.get_bind())


def downgrade() -> None:
    """Sans effet : l'effacement n'est pas reversible (voir la description de la migration)."""
