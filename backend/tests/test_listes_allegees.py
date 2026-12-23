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

"""Listes GET /assets et GET /users allegees : seules les colonnes renvoyees au role sont lues en base, selon une liste
explicite par role (refus par defaut), dans la portee du compte. Base SQLite en memoire, donnees fictives.
Les routes sont couvertes par tests/users_minimisation_check.py et tests/notes_materiel_check.py, le refus du
demandeur (404 neutre) par tests/portail_demandeur_check.py."""
from contextlib import contextmanager
from datetime import date, datetime
import os
import secrets

import pytest
from fastapi import HTTPException
from sqlalchemy import event
from sqlmodel import Session, SQLModel, create_engine

os.environ.setdefault("KIKAN_SECRET_KEY", secrets.token_urlsafe(48))

from app.models import Account, Asset, AssetStatus, Entite, Role, User  # noqa: E402
from app.notes_materiel import colonnes_liste_actif  # noqa: E402
from app.routers.assets import list_assets  # noqa: E402
from app.routers.users import get_user, list_users  # noqa: E402
from app.scope import Scope  # noqa: E402
from app.vue_salarie import CHAMPS_LECTURE, CHAMPS_LISTE, colonnes_liste_salarie  # noqa: E402

ROLES = [Role.informatique, Role.rh, Role.lecture]
HORS_LISTE_ACTIF = {"cree_le", "maj_le"}
HORS_LISTE_SALARIE = {"email", "acronyme", "compteur_documents", "cree_le", "maj_le"}
ACTIVITE = "derniere_activite"


@pytest.fixture
def session():
    engine = create_engine("sqlite:///:memory:")
    SQLModel.metadata.create_all(engine)
    with Session(engine) as session:
        yield session
    engine.dispose()


@pytest.fixture
def parc(session):
    """Deux filiales fictives, un salarie et un materiel annote dans chacune."""
    a, b = Entite(code="ZZ-A", nom="Filiale A"), Entite(code="ZZ-B", nom="Filiale B")
    session.add_all([a, b])
    session.flush()
    ids = {}
    for cle, entite in (("a", a), ("b", b)):
        salarie = User(matricule=f"ZZ-{cle}", nom="Fictif", prenom="Alex", entite_id=entite.id,
                       email=f"alex.{cle}@exemple.test", acronyme="ZZF", compteur_documents=2, service="Compta",
                       date_arrivee=date(2026, 1, 5), cree_le=datetime(2026, 1, 1), maj_le=datetime(2026, 1, 2))
        materiel = Asset(type="ZZ Ecran", numero_serie=f"ZZ-{cle}", entite_id=entite.id, notes="ZZ note fictive",
                         source="glpi", id_externe=f"ZZ-EXT-{cle}", cree_le=datetime(2026, 1, 1),
                         maj_le=datetime(2026, 1, 2))
        session.add_all([salarie, materiel])
        session.flush()
        ids[cle] = {"entite": entite.id, "salarie": salarie.id, "materiel": materiel.id}
    session.commit()
    session.expunge_all()
    return ids


@contextmanager
def requetes_sql(session):
    requetes = []

    def noter(_conn, _cursor, statement, _params, _ctx, _many):
        requetes.append(statement)

    engine = session.get_bind()
    event.listen(engine, "before_cursor_execute", noter)
    try:
        yield requetes
    finally:
        event.remove(engine, "before_cursor_execute", noter)


def vues(lignes):
    return {v.id: v.model_dump(mode="json", exclude_unset=True) for v in lignes}


def compte(role):
    return Account(username="zz_listes", role=role)


def lire_materiel(session, role, scope):
    return vues(list_assets(session=session, scope=scope, account=compte(role)))


def lire_salaries(session, role, scope):
    return vues(list_users(session=session, scope=scope, account=compte(role), q=None))


# Critere 1
def test_informatique_recoit_tout_le_materiel_sans_les_dates_techniques(session, parc):
    lus = lire_materiel(session, Role.informatique, Scope(True))
    assert set(lus) == {parc["a"]["materiel"], parc["b"]["materiel"]}
    attendus = set(Asset.model_fields) - HORS_LISTE_ACTIF
    assert all(set(ligne) == attendus for ligne in lus.values())
    ligne = lus[parc["a"]["materiel"]]
    assert ligne["notes"] == "ZZ note fictive" and ligne["statut"] == AssetStatus.stock.value


# Critere 2
@pytest.mark.parametrize("role", [Role.rh, Role.lecture, Role.demandeur, "", None])
def test_materiel_sans_notes_pour_les_autres_roles(role):
    assert "notes" not in colonnes_liste_actif(role)


@pytest.mark.parametrize("role", [Role.rh, Role.lecture])
def test_notes_absentes_et_jamais_lues_en_base(session, parc, role):
    with requetes_sql(session) as requetes:
        lus = lire_materiel(session, role, Scope(True))
    assert len(lus) == 2 and all("notes" not in ligne for ligne in lus.values())
    assert len(requetes) == 1
    for colonne in ("notes", *HORS_LISTE_ACTIF):
        assert f"assets.{colonne}" not in requetes[0]


# Critere 3
@pytest.mark.parametrize("role", ROLES)
def test_aucune_fiche_d_une_autre_filiale(session, parc, role):
    portee = Scope(False, frozenset({parc["a"]["entite"]}))
    assert list(lire_materiel(session, role, portee)) == [parc["a"]["materiel"]]
    assert list(lire_salaries(session, role, portee)) == [parc["a"]["salarie"]]


def test_portee_vide_ne_renvoie_rien(session, parc):
    assert lire_materiel(session, Role.lecture, Scope(False)) == {}
    assert lire_salaries(session, Role.lecture, Scope(False)) == {}


# Critere 4 : le refus (404 neutre) est pose par l'authentification, teste sur la pile. Ici, refus par defaut des colonnes.
@pytest.mark.parametrize("role", [Role.demandeur, "", None, "inconnu"])
def test_role_non_prevu_vue_la_plus_courte(role):
    assert colonnes_liste_salarie(role) == CHAMPS_LECTURE


# Critere 5
def test_informatique_recoit_la_liste_sans_contact_ni_champs_techniques(session, parc):
    with requetes_sql(session) as requetes:
        lus = lire_salaries(session, Role.informatique, Scope(True))
    assert all(set(ligne) == {*CHAMPS_LISTE, ACTIVITE} for ligne in lus.values())
    assert not (HORS_LISTE_SALARIE & set(lus[parc["a"]["salarie"]]))
    assert len(requetes) == 1
    for colonne in HORS_LISTE_SALARIE:
        assert f"users.{colonne}" not in requetes[0]


# Critere 6
@pytest.mark.parametrize("role,attendus", [(Role.rh, {*CHAMPS_LISTE, ACTIVITE}), (Role.lecture, set(CHAMPS_LECTURE))])
def test_rh_et_lecture_recoivent_les_memes_champs_qu_avant(session, parc, role, attendus):
    with requetes_sql(session) as requetes:
        lus = lire_salaries(session, role, Scope(True))
    assert all(set(ligne) == attendus for ligne in lus.values())
    ligne = lus[parc["a"]["salarie"]]
    assert ligne["matricule"] == "ZZ-a" and ligne["statut"] == "actif"
    for colonne in set(User.model_fields) - attendus:
        assert f"users.{colonne}" not in requetes[0]


# Critere 9
def test_fiche_hors_perimetre_404_comme_une_fiche_inexistante(session, parc):
    portee = Scope(False, frozenset({parc["a"]["entite"]}))
    erreurs = []
    for uid in (parc["b"]["salarie"], 2_000_000_000):
        with pytest.raises(HTTPException) as erreur:
            get_user(uid, session=session, scope=portee, account=compte(Role.rh))
        erreurs.append((erreur.value.status_code, erreur.value.detail))
    assert erreurs[0] == erreurs[1] and erreurs[0][0] == 404


# Critere 10 : le formulaire reprend la ligne de la liste ; toute colonne saisissable doit donc y figurer.
def test_la_liste_porte_toutes_les_colonnes_saisissables_du_materiel():
    assert set(colonnes_liste_actif(Role.informatique)) == set(Asset.model_fields) - HORS_LISTE_ACTIF


def test_origine_externe_et_notes_presentes_dans_la_ligne(session, parc):
    ligne = lire_materiel(session, Role.informatique, Scope(True))[parc["a"]["materiel"]]
    assert (ligne["source"], ligne["id_externe"], ligne["notes"]) == ("glpi", "ZZ-EXT-a", "ZZ note fictive")
