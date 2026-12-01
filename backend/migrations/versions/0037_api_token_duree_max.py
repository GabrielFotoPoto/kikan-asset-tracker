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
"""Duree maximale des jetons d'API : 365 jours apres la creation (au lieu de 730).

Un jeton existant dont l'echeance depasse creation + 365 jours est ramene a max(creation + 365 jours, aujourd'hui + 30
jours), jamais plus tard que son echeance actuelle : une integration en production garde au moins 30 jours pour qu'on lui
cree un nouveau jeton, et un jeton deja expire (ou proche de son terme) n'est jamais prolonge. Chaque ajustement est trace
dans le journal d'audit (identifiant du jeton et dates seulement : ni nom, ni createur). Meme regle que
app.jetons_duree.echeance_migree ; la migration ne depend pas du code de l'application, qui evoluera.
Le retour arriere ne rend pas les anciennes echeances : elles restent visibles dans le journal d'audit.
"""
from datetime import datetime, timezone
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0037"
down_revision: Union[str, None] = "0036"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

DUREE_MAX_JOURS = 365
DELAI_GRACE_JOURS = 30
ACTION_AUDIT = "jeton_api_echeance_raccourcie"

RACCOURCIR = sa.text(
    "WITH cibles AS ("
    " SELECT id, expire_le AS ancienne,"
    " LEAST(expire_le, GREATEST(CAST(cree_le AS date) + CAST(:duree AS integer), CAST(:aujourdhui AS date) + CAST(:grace AS integer))) AS nouvelle"
    " FROM api_tokens WHERE expire_le > CAST(cree_le AS date) + CAST(:duree AS integer)"
    ") "
    "UPDATE api_tokens AS t SET expire_le = c.nouvelle FROM cibles AS c "
    "WHERE t.id = c.id AND c.nouvelle < c.ancienne "
    "RETURNING t.id, c.ancienne, c.nouvelle"
)
TRACER = sa.text(
    "INSERT INTO audit_log (ts, actor, action, target, detail) VALUES (:ts, 'systeme', :action, :cible, :detail)"
)


def raccourcir(connexion, maintenant: datetime) -> list[tuple[int, object, object]]:
    """Applique la borne aux jetons existants et trace chaque ajustement. maintenant : UTC naif.
    Renvoie (identifiant, ancienne echeance, nouvelle echeance) par jeton modifie."""
    lignes = connexion.execute(RACCOURCIR, {"duree": DUREE_MAX_JOURS, "grace": DELAI_GRACE_JOURS,
                                            "aujourdhui": maintenant.date()}).all()
    for id_jeton, ancienne, nouvelle in sorted(lignes):
        connexion.execute(TRACER, {"ts": maintenant, "action": ACTION_AUDIT, "cible": str(id_jeton),
                                   "detail": f"migration 0037 : echeance {ancienne} -> {nouvelle} (duree max {DUREE_MAX_JOURS} j)"})
    return [tuple(ligne) for ligne in sorted(lignes)]


def upgrade() -> None:
    raccourcir(op.get_bind(), datetime.now(timezone.utc).replace(tzinfo=None))


def downgrade() -> None:
    pass
