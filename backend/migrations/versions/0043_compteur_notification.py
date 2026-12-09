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

"""Tables echeance_notification et compteur_envoi (lot 3 bis, anti-inondation persistee des notifications).

Remplace les compteurs en memoire (par processus, vides au redemarrage) decrits dans anti_flood.py : les
plafonds de notification (accuse par salarie, ticket/campagne par destinataire et categorie, seaux horaires
par categorie) survivent desormais a un redemarrage et valent pour toutes les instances. Aucune adresse ni
contenu de mail en clair : la cle est un condensat HMAC-SHA-256 (cle secrete applicative), non re-identifiable
sans la cle secrete de l'installation. Les deux tables sont purgees par lots bornes
(anti_flood.purger_compteurs_notification).
Retour arriere : les deux tables sont supprimees (les compteurs en cours sont remis a zero, sans impact sur
les tickets ni les comptes).
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0043"
# A repointer sur "0042" quand la PR #519 (suspicion de securite, revision 0042_ticket_suspicion) sera fusionnee sur
# main : pour l'instant 0042 n'existe sur aucune branche fusionnee, donc la chaine doit repartir de 0041.
down_revision: Union[str, None] = "0041"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "echeance_notification",
        sa.Column("cle", sa.String(length=64), primary_key=True),
        sa.Column("expire_le", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_echeance_notification_expire_le", "echeance_notification", ["expire_le"])
    op.create_table(
        "compteur_envoi",
        sa.Column("categorie", sa.String(length=40), primary_key=True),
        sa.Column("fenetre_debut", sa.DateTime(), primary_key=True),
        sa.Column("nombre", sa.Integer(), nullable=False, server_default="0"),
    )
    op.create_index("ix_compteur_envoi_fenetre_debut", "compteur_envoi", ["fenetre_debut"])


def downgrade() -> None:
    op.drop_index("ix_compteur_envoi_fenetre_debut", table_name="compteur_envoi")
    op.drop_table("compteur_envoi")
    op.drop_index("ix_echeance_notification_expire_le", table_name="echeance_notification")
    op.drop_table("echeance_notification")
