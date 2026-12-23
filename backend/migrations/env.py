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

"""Environnement Alembic : modele = SQLModel.metadata, URL = DATABASE_URL."""
from alembic import context
from sqlalchemy import engine_from_config, pool
from sqlmodel import Session, SQLModel

# models enregistre les tables dans SQLModel.metadata ; db retire les valeurs des messages d'erreur de PostgreSQL.
from app import audit_chaine, db, models  # noqa: F401
from app.config import settings

config = context.config
# '%' doit etre double dans les valeurs de configparser.
config.set_main_option("sqlalchemy.url", settings.database_url.replace("%", "%%"))
target_metadata = SQLModel.metadata


def run_migrations_offline() -> None:
    context.configure(
        url=settings.database_url,
        target_metadata=target_metadata,
        literal_binds=True,
        compare_type=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def activer_chaine_audit(*, ctx, step, **_) -> None:
    """Origine signee du journal, dans la transaction qui cree les colonnes de chainage : elle ne peut pas manquer ensuite."""
    if step.is_upgrade and not step.is_stamp and step.up_revision_id == "0040":
        with Session(ctx.connection) as session:
            audit_chaine.activer_chaine(session)


def run_migrations_online() -> None:
    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
        hide_parameters=True,
    )
    with connectable.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata, compare_type=True,
                          on_version_apply=activer_chaine_audit)
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
