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

"""Compte du portail et Mot de passe oublie : le lien ne part qu'a l'adresse de la fiche confirmee par l'informatique
(accounts.email). Une adresse changee attend la confirmation. Donnees fictives."""
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest
from fastapi import BackgroundTasks, HTTPException
from sqlalchemy import event, inspect
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine, select

from app import ldap_auth, sso_policy
from app.models import Account, AuditAttente, EmployeeStatus, PasswordResetToken, Role, User
from app.routers import auth as comptes
from app.routers import portail as portail_routes
from app.routers import sso as sso_routes

pytestmark = pytest.mark.usefixtures("origine_implicite")

ANCIENNE = "zz.ancienne@exemple.test"
NOUVELLE = "zz.nouvelle@exemple.test"
INCONNU = "zz.inconnu@exemple.test"
NOUVEAU = "Zz-autre-Passw0rd-2030"
JETON = "j" * 40


class SansLimite:
    def retry_after(self, *a):
        return 0

    def fail(self, *a):
        pass


@pytest.fixture
def session(monkeypatch):
    moteur = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    SQLModel.metadata.create_all(moteur)
    monkeypatch.setattr(comptes, "reset_limiter", SansLimite())
    monkeypatch.setattr(comptes, "_reset_disponible", lambda session: True)
    monkeypatch.setattr(comptes, "client_ip", lambda request: "192.0.2.1")
    for nom in ("audit", "audit_en_file", "audit_scelle"):
        monkeypatch.setattr(comptes, nom, lambda *a, **k: None)
    monkeypatch.setattr(comptes.mailer, "public_url", lambda: "https://kikan.exemple.test")
    monkeypatch.setattr(comptes.time, "sleep", lambda duree: None)
    monkeypatch.setattr(sso_policy, "is_active", lambda session: False)
    with Session(moteur) as s:
        yield s


def ajouter(session, objet):
    session.add(objet)
    session.commit()
    session.refresh(objet)
    return objet


def salarie(session, adresse, matricule="ZZ-TEST-1"):
    return ajouter(session, User(nom="Essai", prenom="Portail", matricule=matricule, email=adresse,
                                 statut=EmployeeStatus.actif))


def compte(session, fiche, identifiant="zz-portail", copie=ANCIENNE, **champs):
    champs.setdefault("hashed_password", "x")
    return ajouter(session, Account(username=identifiant, role=Role.demandeur, email=copie, user_id=fiche.id, **champs))


def portail(session, adresse=ANCIENNE, identifiant="zz-portail"):
    """Compte cree quand la fiche portait ANCIENNE, puis fiche a `adresse`."""
    return compte(session, salarie(session, adresse), identifiant)


def changer(session, a, adresse):
    fiche = session.get(User, a.user_id)
    fiche.email = adresse
    ajouter(session, fiche)


def requete():
    return SimpleNamespace(scope={})


def demander(session, identifiant):
    """Reponse, et destinataires des mails programmes."""
    envois = BackgroundTasks()
    connus = [o for o in session.identity_map.values() if isinstance(o, (Account, User))]
    reponse = comptes.forgot_password(comptes.ForgotRequest(identifiant=identifiant), requete(), envois, session)
    session.add_all(connus)   # la route ferme la session : les objets que l'essai tient y sont raccroches
    return reponse, [t.args[0] for t in envois.tasks]


def lien(session, a, jeton=JETON):
    ajouter(session, PasswordResetToken(account_id=a.id, token_hash=comptes._empreinte(jeton),
                                        expire_le=datetime.utcnow() + timedelta(hours=1)))


def utiliser(session, jeton=JETON):
    return comptes.reset_password_with_token(comptes.ResetRequest(token=jeton, new_password=NOUVEAU), requete(), session)


def refuse(session, jeton=JETON):
    with pytest.raises(HTTPException) as refus:
        utiliser(session, jeton)
    assert refus.value.status_code == 400 and refus.value.detail.startswith("Lien invalide")


def relire(session, a):
    return session.get(Account, inspect(a).identity[0], populate_existing=True)   # la demande ferme la session


# --- Demande de lien ---

def rien(session, a, saisie, copie):
    """Aucun mail, reponse d'un inconnu, ni jeton ni ecriture de l'adresse."""
    reponse, envois = demander(session, saisie)
    assert envois == [] and reponse == demander(session, INCONNU)[0]
    assert session.exec(select(PasswordResetToken)).all() == []
    assert relire(session, a).email == copie


@pytest.mark.parametrize("saisie", [ANCIENNE, NOUVELLE, "zz-portail"])
@pytest.mark.parametrize("fiche,copie", [
    (NOUVELLE, ANCIENNE), (None, ANCIENNE), ("", ""), ("   ", None), (NOUVELLE, None), (NOUVELLE, ""),
])
def test_adresse_non_confirmee_ou_vide_aucun_lien(session, fiche, copie, saisie):
    a = compte(session, salarie(session, fiche), copie=copie)
    rien(session, a, saisie, copie)


@pytest.mark.parametrize("saisie", [ANCIENNE.upper(), "zz-portail"])
def test_adresse_confirmee_le_lien_part(session, saisie):
    portail(session)
    assert demander(session, saisie)[1] == [ANCIENNE]


@pytest.mark.parametrize("fiche", ["\t" + ANCIENNE, ANCIENNE + "\t", " " + ANCIENNE.upper() + "\r\n"])
def test_espaces_et_tabulations_de_la_fiche_ignores(session, fiche):
    portail(session, fiche)
    assert [d.lower() for d in demander(session, ANCIENNE)[1]] == [ANCIENNE]


def test_l_adresse_d_une_fiche_passe_avant_l_identifiant(session):
    """A : identifiant ANCIENNE, adresse NOUVELLE confirmee. B : adresse ANCIENNE."""
    compte(session, salarie(session, NOUVELLE), ANCIENNE, copie=NOUVELLE)
    b = compte(session, salarie(session, ANCIENNE, "ZZ-TEST-2"), "zz-second")
    assert demander(session, ANCIENNE)[1] == [ANCIENNE]
    assert [t.account_id for t in session.exec(select(PasswordResetToken)).all()] == [b.id]


def test_adresse_d_une_fiche_sans_compte_l_identifiant_sert(session):
    compte(session, salarie(session, NOUVELLE), ANCIENNE, copie=NOUVELLE)
    salarie(session, ANCIENNE, "ZZ-TEST-2")
    reponse, envois = demander(session, ANCIENNE)
    assert envois == [NOUVELLE] and reponse == demander(session, INCONNU)[0]


@pytest.mark.parametrize("champs", [{"actif": False}, {"source_auth": "sso"}, {"source_auth": "ldap"}])
def test_compte_inactif_ou_d_annuaire_aucun_lien(session, champs):
    a = compte(session, salarie(session, ANCIENNE), **champs)
    rien(session, a, "zz-portail", ANCIENNE)


def test_adresse_invalide_aucun_lien(session):
    a = compte(session, salarie(session, "pas-une-adresse"), copie="pas-une-adresse")
    rien(session, a, "zz-portail", "pas-une-adresse")


@pytest.mark.parametrize("cible,nom", [(sso_policy, "local_login_allowed"), (comptes, "_reset_disponible")])
def test_reglage_qui_interdit_aucun_lien(session, monkeypatch, cible, nom):
    a = portail(session)
    monkeypatch.setattr(cible, nom, lambda *args: False)
    rien(session, a, "zz-portail", ANCIENNE)


def verrous_pris(session, action):
    pris = []

    def noter(etat_orm):
        if etat_orm.is_select and etat_orm.statement._for_update_arg is not None:
            pris.append(etat_orm.statement.column_descriptions[0]["entity"])

    event.listen(session, "do_orm_execute", noter)
    try:
        action()
    finally:
        event.remove(session, "do_orm_execute", noter)
    return pris


def test_le_compte_est_verrouille_avant_le_lien(session):
    portail(session)
    assert Account in verrous_pris(session, lambda: demander(session, "zz-portail"))


@pytest.mark.parametrize("saisie", ["zz-portail", "zz-inconnu"])
def test_aucune_transaction_ouverte_pendant_l_attente(session, monkeypatch, saisie):
    portail(session)
    pendant = []
    monkeypatch.setattr(comptes.time, "sleep", lambda duree: pendant.append(session.in_transaction()))
    demander(session, saisie)
    assert pendant == [False]


# --- Liens deja emis ---

@pytest.mark.parametrize("adresse", [NOUVELLE, None])
def test_lien_emis_avant_le_changement_refuse(session, adresse):
    a = portail(session)
    lien(session, a)
    changer(session, a, adresse)
    refuse(session)
    assert relire(session, a).hashed_password == "x"


def test_lien_accepte_adresse_inchangee_casse_et_espaces_ignores(session):
    a = portail(session, "\t" + ANCIENNE.upper() + " ")
    lien(session, a)
    utiliser(session)
    assert relire(session, a).hashed_password != "x"


@pytest.mark.parametrize("fiche,copie", [(NOUVELLE, ANCIENNE), ("", ""), (None, None), (ANCIENNE, None)])
def test_lien_refuse_si_adresse_non_confirmee_ou_vide(session, fiche, copie):
    a = compte(session, salarie(session, fiche), copie=copie)
    lien(session, a)
    refuse(session)


@pytest.mark.parametrize("cas", ["compte inactif", "salarie sorti", "expire", "utilise", "connexion locale fermee"])
def test_lien_refuse(session, monkeypatch, cas):
    a = portail(session)
    lien(session, a)
    jeton = session.exec(select(PasswordResetToken)).one()
    if cas == "compte inactif":
        a.actif = False
        ajouter(session, a)
    elif cas == "salarie sorti":
        fiche = session.get(User, a.user_id)
        fiche.statut = EmployeeStatus.sorti
        ajouter(session, fiche)
    elif cas == "expire":
        jeton.expire_le = datetime.utcnow() - timedelta(minutes=1)
        ajouter(session, jeton)
    elif cas == "utilise":
        jeton.utilise_le = datetime.utcnow()
        ajouter(session, jeton)
    else:
        monkeypatch.setattr(sso_policy, "local_login_allowed", lambda *args: False)
    refuse(session)


def test_lien_d_activation_suit_la_fiche(session, monkeypatch):
    fiche = salarie(session, ANCIENNE)
    admin = ajouter(session, Account(username="zz-admin", role=Role.informatique, hashed_password="x"))

    class Cfg:
        actif = pret = True

    monkeypatch.setattr(portail_routes.mailer, "load_config", lambda s: Cfg())
    monkeypatch.setattr(portail_routes.mailer, "public_url", lambda: "https://kikan.exemple.test")
    for nom in ("audit", "audit_scelle"):
        monkeypatch.setattr(portail_routes, nom, lambda *a, **k: None)
    monkeypatch.setattr(portail_routes, "_activation_heures", lambda s: 24)
    envois = BackgroundTasks()
    portail_routes._creer_compte_demandeur(session, admin, fiche, "lien", envois)
    destinataire, url = envois.tasks[0].args[:2]
    jeton = url.split("token=")[1]
    assert destinataire == ANCIENNE
    fiche.email = NOUVELLE
    ajouter(session, fiche)
    refuse(session, jeton)
    fiche.email = ANCIENNE
    ajouter(session, fiche)
    utiliser(session, jeton)


# --- Ecran Comptes ---

def modifier(session, a, admin, **champs):
    return comptes.update_account(a.id, comptes.AccountUpdate(**champs), session, admin)


@pytest.fixture
def admin(session):
    return ajouter(session, Account(username="zz-admin", role=Role.informatique, hashed_password="x",
                                    email="zz.admin@exemple.test", portee_globale=True))


def test_liste_adresse_de_la_fiche_et_adresses_a_confirmer(session, admin):
    portail(session, NOUVELLE)
    compte(session, salarie(session, None, "ZZ-TEST-2"), "zz-sans")
    compte(session, salarie(session, NOUVELLE, "ZZ-TEST-3"), "zz-annuaire", source_auth="ldap")
    compte(session, salarie(session, "\t" + ANCIENNE, "ZZ-TEST-4"), "zz-confirme")
    for numero in range(5, 9):
        compte(session, salarie(session, f"zz.{numero}@exemple.test", f"ZZ-TEST-{numero}"), f"zz-{numero}")
    requetes = []
    ecoute = lambda *a: requetes.append(a[2])
    event.listen(session.get_bind(), "before_cursor_execute", ecoute)
    try:
        liste = {c.username: (c.email, c.adresse_a_confirmer) for c in comptes.lister_comptes(session)}
    finally:
        event.remove(session.get_bind(), "before_cursor_execute", ecoute)
    assert liste["zz-portail"] == (NOUVELLE, True) and liste["zz-sans"] == (None, False)
    assert liste["zz-annuaire"] == (NOUVELLE, False) and liste["zz-confirme"] == (ANCIENNE, False)
    assert liste["zz-admin"] == (admin.email, False)
    assert len(requetes) <= 3, "comptes, entites, fiches : pas de requete par ligne"


def test_confirmation(session, admin, monkeypatch):
    a = portail(session, NOUVELLE)
    lien(session, a)
    traces = []
    monkeypatch.setattr(comptes, "audit_scelle", lambda session, *args, **k: traces.append((args, k)))
    pris = verrous_pris(session, lambda: modifier(session, a, admin, adresse_confirmee=" " + NOUVELLE.upper()))
    assert Account in pris
    assert relire(session, a).email == NOUVELLE, "valeur de la fiche, pas celle envoyee"
    assert session.exec(select(PasswordResetToken)).all() == []
    assert "adresse_confirmee" in str(traces) and "@" not in str(traces)
    assert comptes.account_out(session, relire(session, a)).adresse_a_confirmer is False
    assert demander(session, NOUVELLE)[1] == [NOUVELLE]


@pytest.mark.parametrize("fiche,vue", [(NOUVELLE, ANCIENNE), (None, ""), ("", NOUVELLE)])
def test_confirmation_refusee_si_la_fiche_a_change_ou_est_vide(session, admin, fiche, vue):
    a = portail(session, fiche)
    lien(session, a)
    with pytest.raises(HTTPException) as refus:
        modifier(session, a, admin, adresse_confirmee=vue, nom_affiche="Autre")
    assert refus.value.status_code == 422
    session.rollback()
    assert relire(session, a).email == ANCIENNE and relire(session, a).nom_affiche is None
    assert len(session.exec(select(PasswordResetToken)).all()) == 1


def test_confirmation_refusee_hors_compte_du_portail(session, admin):
    cible = ajouter(session, Account(username="zz-rh", role=Role.rh, hashed_password="x", email=ANCIENNE))
    with pytest.raises(HTTPException) as refus:
        modifier(session, cible, admin, adresse_confirmee=ANCIENNE)
    assert refus.value.status_code == 422


@pytest.mark.parametrize("champs", [{}, {"email": NOUVELLE}, {"email": " " + NOUVELLE.upper()},
                                    {"adresse_confirmee": None}, {"password": NOUVEAU}])
def test_aucune_autre_modification_ne_confirme(session, admin, champs):
    a = portail(session, NOUVELLE)
    assert modifier(session, a, admin, nom_affiche="Zz", **champs).adresse_a_confirmer is True
    assert relire(session, a).email == ANCIENNE


def test_adresse_differente_refusee(session, admin):
    a = portail(session, NOUVELLE)
    with pytest.raises(HTTPException) as refus:
        modifier(session, a, admin, email=ANCIENNE, nom_affiche="Autre")
    assert refus.value.status_code == 422
    session.rollback()
    assert relire(session, a).nom_affiche is None


def test_fiche_sans_adresse_valeur_vide_acceptee(session, admin):
    a = portail(session, None)
    assert modifier(session, a, admin, email=None).email is None
    assert relire(session, a).email == ANCIENNE


def test_compte_a_role_adresse_toujours_modifiable(session, admin):
    cible = ajouter(session, Account(username="zz-rh", role=Role.rh, hashed_password="x", email=ANCIENNE))
    assert modifier(session, cible, admin, email=NOUVELLE).email == NOUVELLE


# --- Aucune connexion ne confirme ---

def identite(**champs):
    valeurs = dict(external_uid="zz-guid", email=NOUVELLE, upn=None, sam="zz-test-1", display_name=None,
                   attribut="sAMAccountName")
    return ldap_auth.LdapIdentity(**{**valeurs, **champs})


def en_file(session):
    return [(ligne.action, ligne.target) for ligne in session.exec(select(AuditAttente).order_by(AuditAttente.id))]


def designe(session, fiche):
    return f"dem-{session.exec(select(Account.id).where(Account.user_id == fiche.id)).one()}"


@pytest.mark.parametrize("existant, action", [(True, "ldap_compte_lie"), (False, "ldap_compte_cree")])
def test_compte_lie_ou_cree_par_l_annuaire_trace_dans_sa_transaction(session, existant, action):
    fiche = salarie(session, NOUVELLE)
    if existant:
        compte(session, fiche)
    ldap_auth.resolve_ldap_account(session, identite())
    session.rollback()
    assert en_file(session) == [(action, designe(session, fiche))]


@pytest.mark.parametrize("existant, action", [(True, "sso_compte_lie"), (False, "sso_compte_cree")])
def test_compte_lie_ou_cree_par_microsoft_trace_dans_sa_transaction(session, existant, action):
    fiche = salarie(session, NOUVELLE)
    if existant:
        compte(session, fiche)
    sso_routes._resolve_demandeur_account(session, {"oid": "zz-oid", "preferred_username": NOUVELLE, "email": NOUVELLE})
    session.rollback()
    assert en_file(session) == [(action, designe(session, fiche))]


def test_oubli_aucun_mail_programme_avant_la_validation(session, monkeypatch):
    portail(session)
    envois = BackgroundTasks()

    def refuser():
        raise RuntimeError("validation refusee")

    monkeypatch.setattr(session, "commit", refuser)
    with pytest.raises(RuntimeError):
        comptes.forgot_password(comptes.ForgotRequest(identifiant="zz-portail"), requete(), envois, session)
    assert envois.tasks == []


@pytest.mark.parametrize("champs", [{}, {"source_auth": "ldap", "external_uid": "zz-guid"}])
def test_connexion_annuaire_ne_confirme_pas(session, champs):
    """Conversion d'un compte local, puis connexion d'un compte deja lie."""
    a = compte(session, salarie(session, NOUVELLE), **champs)
    assert ldap_auth.resolve_ldap_account(session, identite()).id == a.id
    assert relire(session, a).email == ANCIENNE


@pytest.mark.parametrize("fiche", [None, NOUVELLE])
def test_compte_cree_par_l_annuaire_adresse_de_la_fiche_seulement(session, fiche):
    salarie(session, fiche)
    assert ldap_auth.resolve_ldap_account(session, identite(email=INCONNU)).email == fiche


@pytest.mark.parametrize("champs", [{"source_auth": "sso", "sso_oid": "zz-oid"}, {"sso_upn": "zz.upn@exemple.test"}, {}])
def test_connexion_microsoft_ne_confirme_pas(session, monkeypatch, champs):
    """Compte deja lie, liaison preparee, puis premiere connexion par l'adresse de la fiche."""
    monkeypatch.setattr(sso_routes, "audit", lambda *a, **k: None)
    a = compte(session, salarie(session, NOUVELLE), **champs)
    upn = champs.get("sso_upn", NOUVELLE)
    claims = {"oid": "zz-oid", "preferred_username": upn, "email": upn}
    assert sso_routes._resolve_demandeur_account(session, claims).id == a.id
    assert relire(session, a).email == ANCIENNE


@pytest.mark.parametrize("role", [Role.informatique, Role.rh, Role.lecture])
def test_compte_a_role_meme_rattache_a_une_fiche(session, admin, role):
    """Ne devrait pas exister ; le role suffit a refuser le lien, son usage et la confirmation."""
    fiche = salarie(session, ANCIENNE)
    a = ajouter(session, Account(username="zz-role", role=role, hashed_password="x", email=ANCIENNE, user_id=fiche.id))
    rien(session, a, "zz-role", ANCIENNE)
    lien(session, a)
    refuse(session)
    a, admin = relire(session, a), relire(session, admin)   # la demande a ferme la session
    with pytest.raises(HTTPException) as refus:
        modifier(session, a, admin, adresse_confirmee=ANCIENNE)
    assert refus.value.status_code == 422
