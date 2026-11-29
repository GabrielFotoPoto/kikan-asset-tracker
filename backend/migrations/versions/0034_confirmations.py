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

"""Confirmation prouvee cote serveur (lot 0c-1) : jetons "assistant", delegations, confirmations, audit a deux identites.

- api_tokens.confirmation_requise (faux pour les jetons existants : usage "outil", aucune rupture) et roles_delegants ;
- api_delegations : conversation confiee par une personne connectee a un jeton assistant (empreinte du secret seulement) ;
- confirmations : ecriture proposee par l'assistant, executee par Kikan au clic de la personne ; contenu efface des qu'elle
  n'est plus en attente, ligne purgee sous 24 h ;
- audit_log.confirme_par : compte qui a clique (rempli par Kikan seulement).
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0034"
down_revision: Union[str, None] = "0033"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("api_tokens", sa.Column("confirmation_requise", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column("api_tokens", sa.Column("roles_delegants", sa.String(length=50), nullable=True))
    op.add_column("audit_log", sa.Column("confirme_par", sa.String(), nullable=True))
    op.create_index("ix_audit_log_confirme_par", "audit_log", ["confirme_par"])

    op.create_table(
        "api_delegations",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("secret_hash", sa.String(length=64), nullable=False),
        sa.Column("token_id", sa.Integer(), nullable=False),
        sa.Column("account_id", sa.Integer(), nullable=False),
        sa.Column("jti", sa.String(length=64), nullable=False),
        sa.Column("token_epoch", sa.Integer(), nullable=False),
        sa.Column("cree_le", sa.DateTime(), nullable=False),
        sa.Column("expire_le", sa.DateTime(), nullable=False),
        sa.Column("terminee_le", sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(["token_id"], ["api_tokens.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["account_id"], ["accounts.id"], ondelete="CASCADE"),
    )
    op.create_index("ix_api_delegations_secret_hash", "api_delegations", ["secret_hash"], unique=True)
    op.create_index("ix_api_delegations_token_id", "api_delegations", ["token_id"])
    op.create_index("ix_api_delegations_account_id", "api_delegations", ["account_id"])
    op.create_index("ix_api_delegations_expire_le", "api_delegations", ["expire_le"])

    op.create_table(
        "confirmations",
        sa.Column("id", sa.String(length=32), primary_key=True),
        sa.Column("token_id", sa.Integer(), nullable=False),
        sa.Column("delegation_id", sa.Integer(), nullable=False),
        sa.Column("account_id", sa.Integer(), nullable=False),
        sa.Column("jti", sa.String(length=64), nullable=False),
        sa.Column("operation", sa.String(length=40), nullable=False),
        sa.Column("cible", sa.String(length=100), nullable=False),
        sa.Column("entite_id", sa.Integer(), nullable=True),
        sa.Column("contenu", sa.JSON(), nullable=True),
        sa.Column("empreinte", sa.String(length=64), nullable=False),
        sa.Column("version_contrat", sa.String(length=20), nullable=False),
        sa.Column("statut", sa.String(length=16), nullable=False),
        sa.Column("motif", sa.String(length=30), nullable=True),
        sa.Column("resultat", sa.String(length=16), nullable=True),
        sa.Column("objet_id", sa.Integer(), nullable=True),
        sa.Column("reference", sa.String(length=50), nullable=True),
        sa.Column("cree_le", sa.DateTime(), nullable=False),
        sa.Column("expire_le", sa.DateTime(), nullable=False),
        sa.Column("termine_le", sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(["token_id"], ["api_tokens.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["delegation_id"], ["api_delegations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["account_id"], ["accounts.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["entite_id"], ["entite.id"], ondelete="SET NULL"),
    )
    op.create_index("ix_confirmations_token_id", "confirmations", ["token_id"])
    op.create_index("ix_confirmations_delegation_id", "confirmations", ["delegation_id"])
    op.create_index("ix_confirmations_account_id", "confirmations", ["account_id"])
    op.create_index("ix_confirmations_entite_id", "confirmations", ["entite_id"])
    op.create_index("ix_confirmations_statut", "confirmations", ["statut"])
    op.create_index("ix_confirmations_cree_le", "confirmations", ["cree_le"])


def downgrade() -> None:
    op.drop_table("confirmations")
    op.drop_table("api_delegations")
    op.drop_index("ix_audit_log_confirme_par", table_name="audit_log")
    op.drop_column("audit_log", "confirme_par")
    op.drop_column("api_tokens", "roles_delegants")
    op.drop_column("api_tokens", "confirmation_requise")
