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

"""Plafond des echecs de connexion au journal (app/echecs_connexion.py) : volume borne, total toujours ecrit, premier echec
d'un compte existant toujours detaille. Les routes et le journal reel sont couverts par tests/echecs_connexion_check.py."""
import os
import secrets
import sys
from collections import Counter

os.environ.setdefault("KIKAN_SECRET_KEY", secrets.token_urlsafe(48))

import pytest  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402
from sqlmodel import Session, SQLModel, create_engine, select  # noqa: E402

from app import audit_attente, audit_chaine, echecs_connexion as ec, ldap_auth, siem  # noqa: E402
from app.models import Account, AuditAncre, AuditAttente, AuditLog, EmployeeStatus, Role, User  # noqa: E402


@pytest.fixture
def banc(monkeypatch):
    moteur = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    SQLModel.metadata.create_all(moteur, tables=[AuditLog.__table__, AuditAncre.__table__, AuditAttente.__table__])
    monkeypatch.setattr(ec, "engine_annexe", moteur)
    horloge = [1000.0]
    monkeypatch.setattr(ec.time, "monotonic", lambda: horloge[0])
    return ec.PlafondEchecs(), moteur, horloge


def lire(moteur):
    with Session(moteur) as session:
        return [(e.actor, e.action, e.target, e.status, e.ip, e.detail) for e in session.exec(select(AuditLog).order_by(AuditLog.id))]


def echouer(plafond, n, *, ip="192.0.2.1", compte=None, action="login_echec"):
    """Nombre d'echecs que la requete doit detailler elle-meme."""
    return sum(plafond.a_detailler(f"inconnu:{i}", action, ip=ip, status=401, compte_id=compte) for i in range(n))


def test_une_adresse_est_plafonnee_et_le_total_est_exact(banc):
    plafond, moteur, horloge = banc
    assert echouer(plafond, 100) == ec.PLAFOND_PAR_IP == 60
    horloge[0] += 30
    assert echouer(plafond, 100, action="login_bloque") == 0
    plafond.ecrire_en_attente()
    assert lire(moteur) == []   # fenetre en cours
    horloge[0] += 30
    plafond.ecrire_en_attente()   # aucune nouvelle requete : l'attaque s'est arretee
    plafond.ecrire_en_attente()
    assert lire(moteur) == [("systeme", ec.ACTION_TOTAL, "nombre=140 fenetre_s=60", 429, None, "login_bloque=100 login_echec=40")]


def test_attaque_repartie_plafond_toutes_adresses(banc):
    plafond, _, _ = banc
    assert sum(echouer(plafond, 1, ip=f"2001:db8::{i:x}") for i in range(5000)) == ec.PLAFOND_TOTAL == 120
    assert len(plafond._limite._fails) <= 3 * ec.PLAFOND_TOTAL   # memoire bornee par le plafond, pas par les adresses


def test_une_adresse_ne_prend_pas_tout_le_plafond(banc):
    plafond, _, _ = banc
    echouer(plafond, 500)
    assert echouer(plafond, 1, ip="192.0.2.2") == 1


def test_premier_echec_d_un_compte_existant_detaille_au_plafond(banc):
    plafond, moteur, horloge = banc
    echouer(plafond, 60)
    for _ in range(3):   # jamais dans la requete : elle ferait la meme chose que pour un inconnu
        assert not plafond.a_detailler("zz-test", "login_echec", ip="192.0.2.1", status=401, compte_id=7)
    plafond.ecrire_en_attente()
    assert lire(moteur) == [("zz-test", "login_echec", None, 401, "192.0.2.1", None)]
    horloge[0] += 60
    plafond.ecrire_en_attente()
    assert lire(moteur)[1][2] == "nombre=2 fenetre_s=60"


def test_compte_deja_detaille_sous_le_plafond_non_repete(banc):
    plafond, moteur, _ = banc
    assert plafond.a_detailler("zz-test", "login_echec", ip="192.0.2.1", status=401, compte_id=7)
    echouer(plafond, 59)
    assert not plafond.a_detailler("zz-test", "login_echec", ip="192.0.2.1", status=401, compte_id=7)
    plafond.ecrire_en_attente()
    assert lire(moteur) == []


def test_nouvelle_fenetre_nouveau_detail_et_total_precedent_garde(banc):
    plafond, moteur, horloge = banc
    echouer(plafond, 70)
    horloge[0] += 60
    assert echouer(plafond, 70) == 60   # avant tout passage du fil
    plafond.ecrire_en_attente(fin=True)
    assert sum(int(e[2].split()[0].split("=")[1]) for e in lire(moteur)) == 20


def test_attaque_continue_un_total_par_fenetre(banc):
    plafond, moteur, horloge = banc
    for _ in range(301):   # chaque seconde, les echecs arrivent avant le passage du fil
        echouer(plafond, 100)
        plafond.ecrire_en_attente()
        horloge[0] += 1
    plafond.ecrire_en_attente(fin=True)
    totaux = [int(e[2].split()[0].split("=")[1]) for e in lire(moteur)]
    assert sum(totaux) == 301 * 100 - 6 * 60 and 5 <= len(totaux) <= 7


def test_panne_longue_un_detail_par_compte_et_le_reste_compte(banc, monkeypatch):
    plafond, moteur, horloge = banc
    monkeypatch.setattr(ec, "engine_annexe", create_engine("sqlite://"))
    for _ in range(3):   # trois fenetres : 60 inconnus detailles par la requete, puis un echec du compte 7
        echouer(plafond, 60)
        plafond.a_detailler("zz-test", "login_echec", ip="192.0.2.1", status=401, compte_id=7)
        assert not plafond.ecrire_en_attente()
        horloge[0] += 60
    monkeypatch.setattr(ec, "engine_annexe", moteur)
    assert plafond.ecrire_en_attente(fin=True)
    assert [e[1] for e in lire(moteur)] == ["login_echec", ec.ACTION_TOTAL]
    assert lire(moteur)[1][2].startswith("nombre=2 ")


def test_journal_en_erreur_rien_n_est_perdu(banc, monkeypatch):
    plafond, moteur, horloge = banc
    echouer(plafond, 65)
    plafond.a_detailler("zz-test", "login_echec", ip="192.0.2.1", status=401, compte_id=7)
    horloge[0] += 60
    monkeypatch.setattr(ec, "engine_annexe", create_engine("sqlite://"))   # sans table : l'ecriture echoue vraiment
    plafond.ecrire_en_attente()
    echouer(plafond, 63)
    monkeypatch.setattr(ec, "engine_annexe", moteur)
    plafond.ecrire_en_attente(fin=True)
    lignes = lire(moteur)
    assert Counter(e[1] for e in lignes) == {"login_echec": 1, ec.ACTION_TOTAL: 1}
    assert lignes[-1][2] == "nombre=8 fenetre_s=60" and "inconnu" not in str(lignes[-1])


def test_arret_propre_ecrit_le_total(banc):
    plafond, moteur, _ = banc
    plafond.demarrer()
    echouer(plafond, 61)
    plafond.arreter()
    assert [e[1:3] for e in lire(moteur)] == [(ec.ACTION_TOTAL, "nombre=1 fenetre_s=1")]


def test_fil_mort_relance_au_prochain_echec_mais_pas_apres_l_arret(banc, monkeypatch):
    plafond, moteur, _ = banc
    monkeypatch.setattr(ec, "_RYTHME_SEC", 0)
    ecrire = plafond.ecrire_en_attente
    monkeypatch.setattr(plafond, "ecrire_en_attente", lambda **k: sys.exit())   # SystemExit termine le fil sans bruit
    plafond.demarrer()
    mort = plafond._fil
    mort.join(5)
    monkeypatch.setattr(plafond, "ecrire_en_attente", ecrire)
    echouer(plafond, 61)
    assert not mort.is_alive() and plafond._fil is not mort
    plafond.arreter()
    assert [e[1:3] for e in lire(moteur)] == [(ec.ACTION_TOTAL, "nombre=1 fenetre_s=1")]
    arrete = plafond._fil
    echouer(plafond, 1)
    assert plafond._fil is arrete


@pytest.mark.parametrize("attribut, saisi, attendu", [
    ("sAMAccountName", "zz-test-01", 1),
    ("sAMAccountName", "actif@exemple.test", None),       # l'annuaire ne chercherait que le sAMAccountName
    ("sAMAccountName", "zz-test-02", 2),                  # compte desactive
    ("sAMAccountName", "zz-test-03", None),               # compte d'administration : jamais un compte d'annuaire
    ("mail", "actif@exemple.test", 1),
    ("userPrincipalName", "actif@exemple.test", 1),
    ("mail", "double@exemple.test", None),                # deux comptes possibles
    ("mail", "absent@exemple.test", None),
])
def test_compte_vise_par_un_identifiant_d_annuaire(monkeypatch, attribut, saisi, attendu):
    moteur = create_engine("sqlite://", poolclass=StaticPool)
    SQLModel.metadata.create_all(moteur, tables=[Account.__table__, User.__table__])
    monkeypatch.setattr(ldap_auth, "read_settings", lambda _s: {"attribut": attribut})
    with Session(moteur) as session:
        for i, email, actif, role in ((1, "Actif@Exemple.test", True, Role.demandeur), (2, None, False, Role.demandeur),
                                      (3, None, True, Role.rh), (4, "double@exemple.test", True, Role.demandeur),
                                      (5, "double@exemple.test", True, Role.demandeur)):
            session.add(User(id=i, matricule=f"ZZ-TEST-0{i}", nom="ZZ", prenom="Test", email=email))
            session.add(Account(id=i, username=f"zz-autre-nom-{i}", role=role, actif=actif, user_id=i))
        session.commit()
        assert ldap_auth.compte_vise(session, saisi) == attendu


ACTIF, PARTI = EmployeeStatus.actif, EmployeeStatus.sorti


@pytest.mark.parametrize("fiches, saisi, attendu", [
    # Fiches (statut, e-mail, a un compte), numerotees a partir de 1 comme leur compte.
    ([(PARTI, "zz@exemple.test", True), (ACTIF, "zz@exemple.test", False)], "zz@exemple.test", None),   # une fiche sortie, une presente sans compte
    ([(PARTI, "zz@exemple.test", True), (ACTIF, "zz@exemple.test", True)], "zz@exemple.test", 2),
    ([(PARTI, "zz@exemple.test", True)], "zz@exemple.test", None),     # fiche sortie seule
    ([(ACTIF, "zz@exemple.test", True), (ACTIF, "zz@exemple.test", False)], "zz@exemple.test", None),
    ([(ACTIF, "zz@exemple.test", True), (EmployeeStatus.prevu, "zz@exemple.test", False)], "zz@exemple.test", None),
    ([(EmployeeStatus.en_depart, "zz@exemple.test", True)], "zz@exemple.test", 1),
    ([(ACTIF, "", True)], "", None),
])
def test_compte_vise_jamais_celui_d_une_autre_personne(monkeypatch, fiches, saisi, attendu):
    moteur = create_engine("sqlite://", poolclass=StaticPool)
    SQLModel.metadata.create_all(moteur, tables=[Account.__table__, User.__table__])
    monkeypatch.setattr(ldap_auth, "read_settings", lambda _s: {"attribut": "mail"})
    with Session(moteur) as session:
        for i, (statut, email, compte) in enumerate(fiches, 1):
            session.add(User(id=i, matricule=f"ZZ-TEST-0{i}", nom="ZZ", prenom="Test", email=email, statut=statut))
            if compte:
                session.add(Account(id=i, username=f"zz-autre-nom-{i}", role=Role.demandeur, user_id=i))
        session.commit()
        assert ldap_auth.compte_vise(session, saisi) == attendu


def test_total_transmis_au_siem_en_alerte_avec_nombre_et_fenetre(banc):
    plafond, moteur, _ = banc
    echouer(plafond, 75)
    plafond.ecrire_en_attente(fin=True)
    with Session(moteur) as session:
        trame = siem.formater_rfc5424(session.exec(select(AuditLog)).one(), siem.ConfigSiem(actif=True, hote="siem.exemple.test")).decode()
    assert trame.startswith("<84>1 ")   # avertissement, comme chaque login_echec
    assert f" {ec.ACTION_TOTAL} [" in trame and 'target="nombre=15 fenetre_s=1"' in trame   # MSGID non tronque


def test_journal_refuse_tout_le_lot_part_en_file(banc, monkeypatch):
    plafond, moteur, horloge = banc
    echouer(plafond, 65)
    for compte_id in (7, 8, 9):   # plusieurs details : un seul lot, qui doit partir en entier
        plafond.a_detailler(f"zz-test-{compte_id}", "login_echec", ip="192.0.2.1", status=401, compte_id=compte_id)
    horloge[0] += 60

    def refus(*args, **kwargs):
        raise RuntimeError("journal occupe")

    with monkeypatch.context() as blocage:
        blocage.setattr(audit_chaine, "ecrire_entree", refus)
        assert plafond.ecrire_en_attente()
    assert not plafond._details and not plafond._total and lire(moteur) == []
    audit_attente.verser(moteur)
    assert [(e[0], e[1]) for e in lire(moteur)] == [("zz-test-7", "login_echec"), ("zz-test-8", "login_echec"),
                                                   ("zz-test-9", "login_echec"), ("systeme", ec.ACTION_TOTAL)]
    assert lire(moteur)[3][2] == "nombre=5 fenetre_s=60"


def test_coupure_a_la_validation_le_total_n_est_au_journal_qu_une_fois(banc, monkeypatch):
    plafond, moteur, _ = banc
    echouer(plafond, 61)
    valider, appels = Session.commit, []

    def valider_puis_couper(session):
        valider(session)
        appels.append(1)
        if len(appels) == 1:
            raise RuntimeError("connexion coupee")

    with monkeypatch.context() as coupure:
        coupure.setattr(Session, "commit", valider_puis_couper)
        assert plafond.ecrire_en_attente(fin=True)
    audit_attente.verser(moteur)
    assert [e[1] for e in lire(moteur)] == [ec.ACTION_TOTAL, audit_attente.ACTION_DEJA_AU_JOURNAL]
