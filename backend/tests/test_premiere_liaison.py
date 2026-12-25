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

"""Regle de premiere connexion (app/premiere_liaison.py) : date posee a la creation, bornes de la permission, etat lu par l'ecran.
Les parcours complets sont dans tests/ldap_check.py et tests/sso_check.py. SQLite memoire, donnees fictives. ASCII strict."""
import os
import secrets
from datetime import date, datetime, timedelta

os.environ.setdefault("KIKAN_SECRET_KEY", secrets.token_urlsafe(48))

import pytest  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402
from sqlmodel import Session, SQLModel, create_engine, select  # noqa: E402

from app import depart_service, docname, ldap_auth, premiere_liaison, sso_policy  # noqa: E402
from app.models import Account, AuditLog, EmployeeStatus, Role, User  # noqa: E402

JOUR = timedelta(days=1)
# Un seul instant pour tout le fichier : a minuit, la date ecrite et la date comparee differeraient.
INSTANT = datetime.utcnow()


def jour_local() -> date:
    return docname.jour_local(INSTANT)


@pytest.fixture(autouse=True)
def jour_fige(monkeypatch):
    class Horloge(datetime):
        @classmethod
        def utcnow(cls):
            return INSTANT

    monkeypatch.setattr(docname, "datetime", Horloge)


@pytest.fixture
def session():
    moteur = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    SQLModel.metadata.create_all(moteur)
    with Session(moteur) as ses:
        yield ses


def fiche(session, **champs) -> User:
    user = User(nom="Fictif", prenom="Alex", **champs)
    session.add(user)
    session.commit()
    session.refresh(user)
    return user


@pytest.mark.parametrize("arrivee, depart_du_delai", [
    (None, 0), (-400, 0), (0, 0), (45, 45),
])
def test_date_posee_a_la_creation(session, arrivee, depart_du_delai):
    aujourd_hui = jour_local()
    user = fiche(session, date_arrivee=None if arrivee is None else aujourd_hui + arrivee * JOUR)
    assert user.premiere_liaison_jusqu_au == aujourd_hui + (depart_du_delai + 90) * JOUR


def test_arrivee_au_bout_du_calendrier_sans_erreur(session):
    assert fiche(session, date_arrivee=date.max).premiere_liaison_jusqu_au == date.max


@pytest.mark.parametrize("statut", [EmployeeStatus.en_depart, EmployeeStatus.sorti])
def test_fiche_creee_en_depart_ou_sortie_sans_date(session, statut):
    assert fiche(session, statut=statut).premiere_liaison_jusqu_au is None


def changer(session, user, **champs) -> date | None:
    """Ecriture d'une fiche, comme par l'ecran ou un connecteur ; rend sa date limite relue en base."""
    for champ, valeur in champs.items():
        setattr(user, champ, valeur)
    session.add(user)
    session.commit()
    session.refresh(user)
    return user.premiere_liaison_jusqu_au


def test_arrivee_repoussee_puis_avancee_la_date_suit(session):
    aujourd_hui = jour_local()
    user = fiche(session, statut=EmployeeStatus.prevu, date_arrivee=aujourd_hui + 10 * JOUR)
    assert changer(session, user, date_arrivee=aujourd_hui + 45 * JOUR) == aujourd_hui + 135 * JOUR
    assert changer(session, user, date_arrivee=aujourd_hui + 20 * JOUR) == aujourd_hui + 110 * JOUR
    assert changer(session, user, date_arrivee=aujourd_hui) == aujourd_hui + 90 * JOUR
    assert changer(session, user, date_arrivee=date.max) == date.max


@pytest.mark.parametrize("arrivee", [None, -5, 0])
def test_arrivee_passee_ou_retiree_ne_rallonge_jamais(session, arrivee):
    aujourd_hui = jour_local()
    nouvelle = None if arrivee is None else aujourd_hui + arrivee * JOUR
    longue = fiche(session, statut=EmployeeStatus.prevu, date_arrivee=aujourd_hui + 45 * JOUR)
    assert changer(session, longue, date_arrivee=nouvelle) == aujourd_hui + 90 * JOUR
    courte = fiche(session, statut=EmployeeStatus.prevu, date_arrivee=aujourd_hui + 45 * JOUR,
                   premiere_liaison_jusqu_au=aujourd_hui + 12 * JOUR)
    assert changer(session, courte, date_arrivee=nouvelle) == aujourd_hui + 12 * JOUR


def test_arrivee_atteinte_avec_passage_a_actif(session):
    aujourd_hui = jour_local()
    user = fiche(session, statut=EmployeeStatus.prevu, date_arrivee=aujourd_hui + 45 * JOUR)
    assert changer(session, user, date_arrivee=aujourd_hui, statut=EmployeeStatus.actif) == aujourd_hui + 90 * JOUR
    assert changer(session, user, date_arrivee=aujourd_hui + 45 * JOUR) == aujourd_hui + 90 * JOUR   # active : ne suit plus


@pytest.mark.parametrize("statut, limite", [
    (EmployeeStatus.prevu, -1), (EmployeeStatus.prevu, None), (EmployeeStatus.actif, -1), (EmployeeStatus.actif, None),
    (EmployeeStatus.en_depart, None), (EmployeeStatus.sorti, None),
])
def test_changement_d_arrivee_ne_rouvre_rien(session, statut, limite):
    aujourd_hui = jour_local()
    user = fiche(session, statut=statut, date_arrivee=aujourd_hui + 5 * JOUR)
    fermee = None if limite is None else aujourd_hui + limite * JOUR
    assert changer(session, user, premiere_liaison_jusqu_au=fermee) == fermee
    for arrivee in (aujourd_hui + 60 * JOUR, aujourd_hui, None):
        assert changer(session, user, date_arrivee=arrivee) == fermee


def test_depart_dans_la_meme_ecriture_efface_la_date(session):
    user = fiche(session, statut=EmployeeStatus.prevu, date_arrivee=jour_local() + 5 * JOUR)
    assert changer(session, user, date_arrivee=jour_local() + 60 * JOUR, statut=EmployeeStatus.en_depart,
                   premiere_liaison_jusqu_au=None) is None


def test_plusieurs_fiches_dans_une_meme_ecriture(session):
    aujourd_hui = jour_local()
    fiches = [User(nom="Fictif", prenom=str(n), date_arrivee=aujourd_hui + n * JOUR) for n in range(3)]
    session.add_all(fiches)
    session.commit()
    assert [u.premiere_liaison_jusqu_au for u in fiches] == [aujourd_hui + (90 + n) * JOUR for n in range(3)]


def test_date_absente_de_toute_serialisation(session):
    user = fiche(session)
    assert "premiere_liaison" not in user.model_dump_json() and "premiere_liaison_jusqu_au" not in user.model_dump()


def test_permission_valable_le_dernier_jour_puis_usee(session):
    user = fiche(session)
    user.premiere_liaison_jusqu_au = jour_local()
    premiere_liaison.consommer(session, user)
    assert user.premiere_liaison_jusqu_au is None
    with pytest.raises(premiere_liaison.LiaisonAValider) as refus:
        premiere_liaison.consommer(session, user)
    assert refus.value.cible == f"users/{user.id}"


def test_permission_depassee_refusee_et_gardee(session):
    user = fiche(session)
    user.premiere_liaison_jusqu_au = hier = jour_local() - JOUR
    with pytest.raises(premiere_liaison.LiaisonAValider):
        premiere_liaison.consommer(session, user)
    assert user.premiere_liaison_jusqu_au == hier


def test_autorisation_de_7_jours(session):
    user, autre = fiche(session), fiche(session)
    assert premiere_liaison.autoriser(session, [user.id]) == jour_local() + 7 * JOUR
    session.refresh(user)
    assert user.premiere_liaison_jusqu_au == jour_local() + 7 * JOUR
    assert autre.premiere_liaison_jusqu_au == jour_local() + 90 * JOUR


@pytest.fixture
def annuaires(monkeypatch):
    def regler(sso=False, ldap=False, attribut="mail", mode_local="secours"):
        monkeypatch.setattr(sso_policy, "is_active", lambda _s: sso)
        monkeypatch.setattr(sso_policy, "read", lambda _s: {"mode_local": mode_local})
        monkeypatch.setattr(ldap_auth, "is_active", lambda _s: ldap)
        monkeypatch.setattr(ldap_auth, "read_settings", lambda _s: {"attribut": attribut})
    return regler


@pytest.mark.parametrize("reglages, attendu", [
    ({}, False), ({"ldap": True}, True), ({"sso": True}, True), ({"sso": True, "ldap": True}, True),
])
def test_regle_active_avec_un_annuaire(session, annuaires, reglages, attendu):
    annuaires(**reglages)
    assert premiere_liaison.regle_active(session) is attendu


HIER, ADRESSE = jour_local() - JOUR, "alex.fictif@exemple.test"
DEMANDEUR, AUTRE_ROLE = {"role": Role.demandeur}, {"role": Role.rh}
LIE_LDAP = {**DEMANDEUR, "source_auth": "ldap", "external_uid": "zz-guid"}
LIE_SSO = {**DEMANDEUR, "source_auth": "sso", "sso_oid": "zz-oid", "sso_upn": ADRESSE}
LES_DEUX = {"sso": True, "ldap": True, "mode_local": "autorise"}


@pytest.mark.parametrize("champs, compte, reglages, motif", [
    ({"email": ADRESSE}, None, {"sso": True}, None),
    ({"email": ADRESSE}, DEMANDEUR, {"ldap": True}, None),
    ({"email": ADRESSE}, LIE_LDAP, {"ldap": True}, "deja_lie"),
    ({"email": ADRESSE}, LIE_SSO, {"sso": True}, "deja_lie"),
    # Bascule vers Microsoft 365 : la liaison LDAP ne compte que si LDAP sert encore
    ({"email": ADRESSE}, LIE_LDAP, {"sso": True, "ldap": True}, None),
    ({"email": ADRESSE}, LIE_SSO, {"sso": True, "ldap": True}, "deja_lie"),
    ({"email": ADRESSE}, LIE_SSO, {"ldap": True}, None),
    # Deux annuaires ouverts : liee aux deux, quel que soit le dernier utilise ; sinon a valider pour celui qui manque
    ({"email": ADRESSE}, LIE_LDAP, LES_DEUX, None),
    ({"email": ADRESSE}, LIE_SSO, LES_DEUX, None),
    ({"email": ADRESSE}, {**LIE_LDAP, "sso_oid": "zz-oid"}, LES_DEUX, "deja_lie"),
    ({"email": ADRESSE}, {**LIE_SSO, "external_uid": "zz-guid"}, LES_DEUX, "deja_lie"),
    ({"email": ADRESSE}, {**LIE_LDAP, "sso_oid": "zz-oid"}, {"sso": True}, "deja_lie"),
    ({"matricule": "ZZ-TEST-1"}, LIE_LDAP, {**LES_DEUX, "attribut": "sAMAccountName"}, "sans_email"),
    ({"matricule": "ZZ-TEST-1"}, LIE_SSO, {**LES_DEUX, "attribut": "sAMAccountName"}, None),
    ({"email": ADRESSE}, LIE_SSO, {**LES_DEUX, "attribut": "sAMAccountName"}, "sans_matricule"),
    ({"email": ADRESSE, "statut": EmployeeStatus.en_depart}, None, {"sso": True}, "parti"),
    ({"email": ADRESSE, "statut": EmployeeStatus.sorti}, None, {"ldap": True}, "parti"),
    ({"email": ADRESSE, "statut": EmployeeStatus.prevu}, None, {"ldap": True}, "pas_encore_actif"),
    ({"email": ADRESSE}, AUTRE_ROLE, {"sso": True}, "compte_ferme_ou_a_role"),
    ({"email": ADRESSE}, {**DEMANDEUR, "actif": False}, {"sso": True}, "compte_ferme_ou_a_role"),
    # Sans e-mail : ecartee seulement si rien d'autre ne permet le rapprochement
    ({"matricule": "ZZ-TEST-1"}, None, {"ldap": True}, "sans_email"),
    ({"matricule": "ZZ-TEST-1"}, None, {"ldap": True, "attribut": "sAMAccountName"}, None),
    ({"email": ADRESSE}, None, {"ldap": True, "attribut": "sAMAccountName"}, "sans_matricule"),
    ({"matricule": "ZZ-TEST-1"}, None, {"sso": True, "ldap": True, "attribut": "sAMAccountName"}, "sans_email"),
    ({}, {**DEMANDEUR, "sso_upn": ADRESSE}, {"sso": True}, None),
])
def test_motif_sans_autorisation(session, annuaires, champs, compte, reglages, motif):
    annuaires(**reglages)
    user = fiche(session, **champs)
    user.premiere_liaison_jusqu_au = HIER
    if compte:
        session.add(Account(username="zz-test", user_id=user.id, **compte))
    session.commit()
    assert premiere_liaison.motifs_sans_autorisation(session) == {user.id: (motif, HIER)}
    lu = premiere_liaison.etats(session)[user.id]
    assert (lu.liee, lu.jusqu_au, lu.a_valider) == (motif == "deja_lie", None, motif is None)


def test_etat_permission_en_cours(session, annuaires):
    annuaires(sso=True)
    user = fiche(session)
    lu = premiere_liaison.etats(session)[user.id]
    assert (lu.liee, lu.jusqu_au, lu.a_valider) == (False, jour_local() + 90 * JOUR, False)


CLES = {"email": ADRESSE, "matricule": "ZZ-TEST-1"}


def permission(session, user) -> tuple[date | None, bool]:
    session.refresh(user)
    return user.premiere_liaison_jusqu_au, user.premiere_liaison_autorisee


def annulations(session) -> list[tuple[str, str, str | None]]:
    lignes = session.exec(select(AuditLog).where(AuditLog.action == "premiere_liaison_annulee")).all()
    return [(a.actor, a.target, a.detail) for a in lignes]


@pytest.fixture
def autorisee(session) -> User:
    user = fiche(session, **CLES)
    premiere_liaison.autoriser(session, [user.id])
    session.commit()
    assert permission(session, user) == (jour_local() + 7 * JOUR, True)
    return user


@pytest.mark.parametrize("champs", [
    {"email": "autre@exemple.test"}, {"email": None}, {"matricule": "ZZ-TEST-2"}, {"matricule": None},
    {"email": "autre@exemple.test", "matricule": "ZZ-TEST-2"}, {"email": "autre@exemple.test", "date_arrivee": jour_local()},
])
def test_identifiant_change_annule_l_autorisation(session, autorisee, champs):
    changer(session, autorisee, **champs)
    assert permission(session, autorisee) == (None, False)
    assert annulations(session) == [("systeme", f"users/{autorisee.id}", "e-mail ou matricule modifie")]
    premiere_liaison.autoriser(session, [autorisee.id])
    assert permission(session, autorisee) == (jour_local() + 7 * JOUR, True)


@pytest.mark.parametrize("vide", ["email", "matricule"])
def test_identifiant_complete_annule_l_autorisation(session, vide):
    user = fiche(session, **{**CLES, vide: None})
    premiere_liaison.autoriser(session, [user.id])
    session.commit()
    changer(session, user, **{vide: CLES[vide]})
    assert permission(session, user) == (None, False) and len(annulations(session)) == 1


@pytest.mark.parametrize("champs", [
    dict(CLES), {"email": f" {ADRESSE.upper()} "}, {"matricule": " zz-test-1 "}, {"nom": "Autre"}, {"date_arrivee": jour_local() + 40 * JOUR},
    {"statut": EmployeeStatus.prevu, "date_arrivee": jour_local() + 40 * JOUR},
])
def test_autorisation_gardee_si_rien_ne_change_pour_le_rapprochement(session, autorisee, champs):
    changer(session, autorisee, **champs)
    changer(session, autorisee, date_arrivee=jour_local() + 60 * JOUR)
    assert permission(session, autorisee) == (jour_local() + 7 * JOUR, True) and annulations(session) == []


STATUTS_EN_DELAI = [EmployeeStatus.actif, EmployeeStatus.prevu]


def en_delai(session, statut=EmployeeStatus.actif, **champs) -> User:
    """Fiche jamais liee, dans son delai automatique."""
    arrivee = jour_local() + 10 * JOUR if statut == EmployeeStatus.prevu else None
    user = fiche(session, statut=statut, date_arrivee=arrivee, **{**CLES, **champs})
    assert user.premiere_liaison_jusqu_au is not None and not user.premiere_liaison_autorisee
    return user


@pytest.mark.parametrize("statut", STATUTS_EN_DELAI)
@pytest.mark.parametrize("champs", [
    {"email": "autre@exemple.test"}, {"email": None}, {"email": ""}, {"email": "   "}, {"matricule": "ZZ-TEST-2"},
    {"matricule": None},
])
def test_identifiant_rempli_change_ou_vide_arrete_le_delai(session, statut, champs):
    user = en_delai(session, statut)
    changer(session, user, **champs)
    assert permission(session, user) == (None, False)
    assert annulations(session) == [("systeme", f"users/{user.id}", "e-mail ou matricule modifie")]
    premiere_liaison.autoriser(session, [user.id])   # l'autorisation existante sert a valider
    assert permission(session, user) == (jour_local() + 7 * JOUR, True)


@pytest.mark.parametrize("statut", STATUTS_EN_DELAI)
@pytest.mark.parametrize("vide", ["email", "matricule"])
def test_champ_vide_rempli_pour_la_premiere_fois_garde_le_delai(session, statut, vide):
    user = en_delai(session, statut, **{vide: None})
    limite = user.premiere_liaison_jusqu_au
    assert changer(session, user, **{vide: CLES[vide]}) == limite
    assert annulations(session) == []


@pytest.mark.parametrize("champs", [
    dict(CLES), {"email": f" {ADRESSE.upper()} "}, {"email": "\t" + ADRESSE}, {"matricule": " zz-test-1 "}, {"nom": "Autre"},
])
def test_casse_ou_espaces_seulement_gardent_le_delai(session, champs):
    user = en_delai(session)
    limite = user.premiere_liaison_jusqu_au
    assert changer(session, user, **champs) == limite and annulations(session) == []


def test_vider_puis_remplir_ne_rouvre_rien(session):
    user = en_delai(session)
    assert changer(session, user, email=None) is None
    assert changer(session, user, email="autre@exemple.test") is None


def test_fiche_prevue_a_valider_la_date_d_arrivee_ne_rouvre_rien(session):
    user = en_delai(session, EmployeeStatus.prevu)
    assert changer(session, user, email="autre@exemple.test") is None
    assert changer(session, user, date_arrivee=jour_local() + 60 * JOUR) is None
    assert changer(session, user, date_arrivee=None, statut=EmployeeStatus.actif) is None


def test_identifiant_et_arrivee_dans_la_meme_ecriture(session):
    user = en_delai(session, EmployeeStatus.prevu)
    assert changer(session, user, matricule="ZZ-TEST-2", date_arrivee=jour_local() + 60 * JOUR) is None


def test_delai_arrete_connexion_refusee_comme_un_inconnu(session):
    user = en_delai(session)
    changer(session, user, email="autre@exemple.test")
    with pytest.raises(premiere_liaison.LiaisonAValider):
        premiere_liaison.consommer(session, user)


def test_delai_arrete_abandon_sans_trace(session):
    user = en_delai(session)
    limite = user.premiere_liaison_jusqu_au
    user.email = "autre@exemple.test"
    session.flush()
    session.rollback()
    assert permission(session, user) == (limite, False) and annulations(session) == []


def test_marque_effacee_par_l_utilisation_et_le_depart(session, autorisee):
    premiere_liaison.consommer(session, autorisee)
    session.commit()
    assert permission(session, autorisee) == (None, False)
    premiere_liaison.autoriser(session, [autorisee.id])
    session.commit()
    session.refresh(autorisee)
    depart_service.declarer(session, autorisee, jour_local(), "informatique")
    session.commit()
    assert permission(session, autorisee) == (None, False) and annulations(session) == []


def test_fiche_lue_avant_l_autorisation_ou_avant_son_utilisation(session):
    """L'ecriture part d'une fiche lue plus tot : seul compte l'etat en base."""
    user = fiche(session, premiere_liaison_jusqu_au=HIER, **CLES)
    changer(session, user, premiere_liaison_jusqu_au=None)
    with Session(session.get_bind()) as autre:
        premiere_liaison.autoriser(autre, [user.id])
        autre.commit()
    assert changer(session, user, email="autre@exemple.test") is None
    assert permission(session, user) == (None, False) and len(annulations(session)) == 1
    premiere_liaison.autoriser(session, [user.id])
    session.commit()
    session.refresh(user)
    with Session(session.get_bind()) as autre:
        premiere_liaison.consommer(autre, autre.get(User, user.id))
        autre.commit()
    changer(session, user, email=ADRESSE)
    assert permission(session, user) == (None, False) and len(annulations(session)) == 1


def test_ecriture_abandonnee_sans_annulation_ni_trace(session, autorisee):
    autorisee.email = "autre@exemple.test"
    session.flush()
    session.rollback()
    session.add(AuditLog(actor="zz", action="zz"))
    session.commit()
    assert permission(session, autorisee) == (jour_local() + 7 * JOUR, True) and annulations(session) == []


def compte_portail(session, user, role=Role.demandeur):
    session.add(Account(username=f"zz-{user.id}", role=role, hashed_password="x", user_id=user.id))


@pytest.mark.parametrize("statut", STATUTS_EN_DELAI)
@pytest.mark.parametrize("champ", ["email", "matricule"])
def test_champ_vide_rempli_sur_une_fiche_avec_compte_arrete_le_delai(session, statut, champ):
    user = en_delai(session, statut, **{champ: None})
    compte_portail(session, user)
    session.commit()
    assert changer(session, user, **{champ: CLES[champ]}) is None
    assert annulations(session) == [("systeme", f"users/{user.id}", "e-mail ou matricule modifie")]


def test_espaces_dans_un_champ_vide_d_une_fiche_avec_compte_gardent_le_delai(session):
    user = en_delai(session, email=None)
    compte_portail(session, user)
    session.commit()
    limite = user.premiere_liaison_jusqu_au
    assert changer(session, user, email="  ") == limite and annulations(session) == []


def test_compte_a_role_rattache_a_la_fiche_ne_compte_pas(session):
    user = en_delai(session, email=None)
    compte_portail(session, user, Role.rh)
    session.commit()
    assert changer(session, user, email=ADRESSE) is not None


def test_adresse_et_compte_crees_dans_la_meme_operation_gardent_le_delai(session):
    user = en_delai(session, email=None)
    limite = user.premiere_liaison_jusqu_au
    compte_portail(session, user)
    assert changer(session, user, email=ADRESSE) == limite and annulations(session) == []


def test_creer_puis_activer_le_compte_d_un_arrivant_garde_le_delai(session):
    user = en_delai(session, EmployeeStatus.prevu)
    limite = user.premiere_liaison_jusqu_au
    compte_portail(session, user)
    session.commit()
    compte = session.exec(select(Account).where(Account.user_id == user.id)).one()
    compte.hashed_password, compte.must_change_password = "y", False
    session.add(compte)
    session.commit()
    session.refresh(user)
    assert user.premiere_liaison_jusqu_au == limite and annulations(session) == []


@pytest.mark.parametrize("champ", ["email", "matricule"])
def test_compte_d_une_autre_personne_dans_la_meme_ecriture_ne_masque_pas_le_compte_existant(session, champ):
    autre = fiche(session)
    user = en_delai(session, **{champ: None})
    compte_portail(session, user)
    session.commit()
    session.refresh(autre)
    compte_portail(session, autre)
    assert changer(session, user, **{champ: CLES[champ]}) is None
    assert annulations(session) == [("systeme", f"users/{user.id}", "e-mail ou matricule modifie")]


def test_fiche_ecrite_seule_avec_un_compte_nouveau_en_attente(session):
    autre = fiche(session)
    user = en_delai(session, email=None)
    compte_portail(session, user)
    session.commit()
    session.refresh(autre)
    session.refresh(user)
    compte_portail(session, autre)
    user.email = ADRESSE
    session.flush([user])
    session.commit()
    assert permission(session, user) == (None, False)
    assert annulations(session) == [("systeme", f"users/{user.id}", "e-mail ou matricule modifie")]
