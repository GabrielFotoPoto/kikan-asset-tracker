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

"""Journal d'audit : 12 mois de conservation pour une installation neuve.

Migration de donnees : le reglage retention_audit_mois est enregistre a 12 seulement sur une base jamais utilisee et sans
reglage : ni compte (le premier est cree apres les migrations) ni entree de journal autre que l'origine de la chaine, ecrite par
la migration 0040. Une base existante garde ce qu'elle a ;
sans reglage elle reste illimitee (0). Retour arriere : le 12 n'est retire que d'une base restee jamais utilisee ; ailleurs il
est devenu le reglage de l'instance, que la version precedente sait lire.
"""
from typing import Sequence, Union

from alembic import op


revision: str = "0057"
down_revision: Union[str, None] = "0056"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_JAMAIS_UTILISEE = (
    "NOT EXISTS (SELECT 1 FROM accounts) "
    "AND NOT EXISTS (SELECT 1 FROM audit_log WHERE action <> 'audit_chaine_activee')"
)


def upgrade() -> None:
    op.execute(
        "INSERT INTO settings (key, value) SELECT 'retention_audit_mois', '12' "
        f"WHERE {_JAMAIS_UTILISEE} AND NOT EXISTS (SELECT 1 FROM settings WHERE key = 'retention_audit_mois')"
    )


def downgrade() -> None:
    op.execute(f"DELETE FROM settings WHERE key = 'retention_audit_mois' AND value = '12' AND {_JAMAIS_UTILISEE}")
