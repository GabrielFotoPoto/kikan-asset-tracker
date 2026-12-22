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

"""Mail d'expediteur inconnu : adresse normalisee, plafonds propres (global et par expediteur), campagne, note interne."""
from datetime import timedelta
import os
import secrets
from types import SimpleNamespace

os.environ.setdefault("KIKAN_SECRET_KEY", secrets.token_urlsafe(48))

import pytest
from fastapi import HTTPException
from sqlmodel import Session, SQLModel, create_engine, select

from app import anti_flood, campagnes, expediteur_inconnu, plafond_tickets
from app.models import EcheanceNotification, ExternalLink, Ticket, TicketComment, utcnow

INCONNUS = "KIKAN_TICKETS_PLAFOND_INCONNUS_PAR_HEURE"
ADRESSE = "personne@exemple.test"


@pytest.fixture
def session():
    moteur = create_engine("sqlite:///:memory:")
    SQLModel.metadata.create_all(moteur)
    with Session(moteur) as s:
        yield s


@pytest.fixture(autouse=True)
def traces(monkeypatch):
    for nom in (INCONNUS, "KIKAN_TICKETS_PLAFOND_EMAIL_PAR_HEURE", "KIKAN_TICKETS_EMAIL_MAX_PAR_HEURE"):
        monkeypatch.delenv(nom, raising=False)
    plafond_tickets._lire.cache_clear()
    plafond_tickets._dernieres_traces.clear()
    anti_flood._TRACES.clear()
    lignes = []
    monkeypatch.setattr(anti_flood, "audit", lambda *a, **k: lignes.append((a, k)))
    return lignes


def auth(systeme="mail_bridge"):
    return SimpleNamespace(token=SimpleNamespace(id=1), systeme=systeme, actor="api:jeton1")


def creer(session, n, *, user_id=None, systeme="mail_bridge", prefixe="Z"):
    for i in range(n):
        t = Ticket(reference=f"{prefixe}{systeme}{user_id}{i}", nature_code="autre", canal="email", user_id=user_id,
                   cree_le=utcnow() - timedelta(minutes=1))
        session.add(t)
        session.flush()
        session.add(ExternalLink(systeme=systeme, objet="ticket", kikan_id=t.id, externe_id=f"{prefixe}{user_id}{i}"))
    session.commit()


@pytest.mark.parametrize("brut, attendu", [
    ("  Camille.Martin@Exemple.TEST ", "camille.martin@exemple.test"),
    ("\u212aim@exemple.test", "\u212aim@exemple.test"),   # signe Kelvin : ne devient pas la lettre k
])
def test_adresse_normalisee_sans_transformer_un_caractere_ressemblant_en_lettre(brut, attendu):
    assert expediteur_inconnu.normaliser_adresse(brut) == attendu


@pytest.mark.parametrize("brut", ["", "sans-arobase", "a@b@c", "Camille <c@exemple.test>", "a b@exemple.test", "a\x00@exemple.test"])
def test_valeur_qui_nest_pas_une_adresse(brut):
    assert not expediteur_inconnu.est_une_adresse(expediteur_inconnu.normaliser_adresse(brut))


def test_note_signale_les_caracteres_ressemblants(session):
    expediteur_inconnu.noter(session, 7, "c\u0430mille@exemple.test")
    note = session.exec(select(TicketComment)).one()
    assert note.interne and note.auteur_account_id is None
    assert "Exp\u00e9diteur inconnu" in note.contenu and "c\\u0430mille@exemple.test" in note.contenu
    assert "non ASCII" in note.contenu


def test_les_inconnus_ne_consomment_pas_le_plafond_des_salaries(session, monkeypatch):
    creer(session, 60)
    plafond_tickets.controler(session, auth(), "email")   # 60 tickets sans demandeur : le canal salarie reste libre
    with pytest.raises(plafond_tickets.PlafondCreationsAtteint):
        plafond_tickets.controler(session, auth(), "email", inconnu=True)


def test_les_salaries_ne_consomment_pas_le_plafond_des_inconnus(session):
    creer(session, 60, user_id=1)
    plafond_tickets.controler(session, auth(), "email", inconnu=True)
    with pytest.raises(plafond_tickets.PlafondCreationsAtteint):
        plafond_tickets.controler(session, auth(), "email")


def test_plafond_des_inconnus_global_a_toutes_les_sources_et_reglable(session, monkeypatch):
    monkeypatch.setenv(INCONNUS, "4")
    creer(session, 2)
    creer(session, 2, systeme="autre_source", prefixe="Y")
    with pytest.raises(plafond_tickets.PlafondCreationsAtteint) as refus:
        plafond_tickets.controler(session, auth("troisieme"), "email", inconnu=True)
    assert refus.value.canal == "email_inconnu" and int(refus.value.headers["Retry-After"]) > 0


def test_plafond_par_expediteur_inconnu_sans_adresse_en_clair(session, monkeypatch, traces):
    monkeypatch.setenv("KIKAN_TICKETS_EMAIL_MAX_PAR_HEURE", "3")
    for _ in range(3):
        anti_flood.reserver_place_expediteur_inconnu(session, ADRESSE, "api:x")
    session.commit()
    for _ in range(3):
        with pytest.raises(HTTPException) as refus:
            anti_flood.reserver_place_expediteur_inconnu(session, ADRESSE, "api:x")
        assert refus.value.status_code == 429 and 0 < int(refus.value.headers["Retry-After"]) <= 3600
    anti_flood.reserver_place_expediteur_inconnu(session, "autre@exemple.test", "api:x")   # un autre n'est pas touche
    cles = [e.cle for e in session.exec(select(EcheanceNotification)).all()]
    assert len(traces) == 1
    assert "exemple" not in str(traces) + str(cles)


def test_place_rendue_si_la_creation_est_abandonnee_puis_apres_une_heure(session, monkeypatch):
    monkeypatch.setenv("KIKAN_TICKETS_EMAIL_MAX_PAR_HEURE", "1")
    anti_flood.reserver_place_expediteur_inconnu(session, ADRESSE, "api:x")
    session.rollback()
    anti_flood.reserver_place_expediteur_inconnu(session, ADRESSE, "api:x")
    session.commit()
    plus_tard = utcnow() + timedelta(hours=1, seconds=1)
    monkeypatch.setattr(anti_flood, "utcnow", lambda: plus_tard)
    anti_flood.reserver_place_expediteur_inconnu(session, ADRESSE, "api:x")


def test_campagne_inconnue_jamais_fondue_avec_une_campagne_de_salaries(session):
    args = dict(canal="email", signaler_securite=False, nature_code="autre", criticite="moyenne",
                titre="Votre colis est bloque", entite_id=1)
    from app.models import TicketNature
    session.add(TicketNature(code="autre", libelle="Autre"))
    session.commit()
    connu = campagnes.empreinte_du_mail(session, adresse_demandeur="a@exemple.test", **args)
    inconnu = campagnes.empreinte_du_mail(session, adresse_demandeur="b@exemple.test", expediteur_inconnu=True, **args)
    meme = campagnes.empreinte_du_mail(session, adresse_demandeur="c@exemple.test", expediteur_inconnu=True, **args)
    assert connu and inconnu and connu != inconnu and inconnu == meme


def test_une_adresse_inconnue_est_limitee_a_5_par_heure_sans_bloquer_les_autres(session):
    for _ in range(5):
        anti_flood.reserver_place_expediteur_inconnu(session, ADRESSE, "api:x")
    session.commit()
    with pytest.raises(HTTPException) as refus:
        anti_flood.reserver_place_expediteur_inconnu(session, ADRESSE, "api:x")
    assert refus.value.status_code == 429
    anti_flood.reserver_place_expediteur_inconnu(session, "autre@exemple.test", "api:x")


@pytest.mark.parametrize("canal", ["email", "api"])
@pytest.mark.parametrize("adresse", ["a\x00b@exemple.test", "a\ud800@exemple.test"])
def test_adresse_impossible_a_chercher_refusee_avant_toute_requete(canal, adresse):
    from app.routers import api_v1

    class SansBase:
        def exec(self, *_):
            raise AssertionError("requete SQL envoyee")

    data = SimpleNamespace(demandeur_email=adresse, demandeur_matricule=None, demandeur_id_externe=None, canal=canal)
    acces = SimpleNamespace(scope=SimpleNamespace(users=lambda stmt: stmt))
    with pytest.raises(HTTPException) as refus:
        api_v1._resolve_v1_demandeur(SansBase(), acces, data)
    assert refus.value.status_code == 422 and "exemple" not in str(refus.value.detail)
