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

"""Tests discriminants du fuseau horaire (jour_local) sur les echeances.

Verifie qu'entre 23h00 et 00h00 UTC (00h00 a 01h00/02h00 heure de Paris), ou le jour local de l'organisation
differe du jour UTC du conteneur, une seule source de verite (docname.jour_local) alimente :
- GET /accueil/compteurs (accueil_service.compter_retard / compteurs_accueil),
- GET /renouvellements (routers/renouvellements.lire_renouvellements),
- GET /stats (routers/stats.calculer),
- et les autres calculs d'echeance (previsions, purge/RGPD, revue d'acces, parcours depart, tickets, SSO).
"""
from datetime import date, datetime, timedelta
import os
import secrets

os.environ.setdefault("KIKAN_SECRET_KEY", secrets.token_urlsafe(48))

import pytest
from sqlmodel import Session, SQLModel, create_engine

from app import docname, purge, revue_acces, sso_policy, tickets
from app.accueil_service import compter_retard, compteurs_accueil
from app.models import (
    Application, Asset, AssetStatus, EmployeeStatus, Entite, PurgeDocument, Role, Setting, Ticket, User,
    UserApplication,
)
from app.routers import (
    parcours as parcours_router,
    previsions as previsions_router,
    renouvellements as renouvellements_router,
    revue_periode as revue_periode_router,
    rgpd as rgpd_router,
    stats as stats_router,
)
from app.scope import GLOBAL


@pytest.fixture
def engine_memoire():
    eng = create_engine("sqlite:///:memory:")
    SQLModel.metadata.create_all(eng)
    return eng


def _simuler_horloge(monkeypatch, instant_utc: datetime, fuseau_nom: str | None = "Europe/Paris") -> None:
    """Fixe l'horloge UTC vue par docname.jour_local() et le fuseau KIKAN_TIMEZONE."""
    if fuseau_nom is None:
        monkeypatch.delenv("KIKAN_TIMEZONE", raising=False)
    else:
        monkeypatch.setenv("KIKAN_TIMEZONE", fuseau_nom)

    class _Horloge(datetime):
        @classmethod
        def utcnow(cls):
            return instant_utc

    monkeypatch.setattr(docname, "datetime", _Horloge)


def _peupler_actifs(session: Session, date_veille: date, date_jour: date) -> None:
    ent = Entite(code="ENT-TZ", nom="Filiale Fuseau")
    session.add(ent)
    session.flush()
    session.add_all([
        Asset(
            identifiant_interne="TZ-A", marque="M", statut=AssetStatus.affecte,
            entite_id=ent.id, echeance_renouvellement=date_veille,
        ),
        Asset(
            identifiant_interne="TZ-B", marque="M", statut=AssetStatus.stock,
            entite_id=ent.id, echeance_renouvellement=date_jour,
        ),
    ])
    session.commit()


@pytest.mark.parametrize("instant_utc, fuseau_nom, jour_attendu, retard_attendu, renouv_12m_attendu", [
    # 2026-01-15 23h30 UTC = 2026-01-16 00h30 heure de Paris (hiver, UTC+1) :
    # jour local = 16 janv. -> TZ-A (15 janv.) est en retard, TZ-B (16 janv.) est du jour.
    (datetime(2026, 1, 15, 23, 30), "Europe/Paris", date(2026, 1, 16), 1, 1),
    # Defaut sans KIKAN_TIMEZONE = Europe/Paris : meme comportement.
    (datetime(2026, 1, 15, 23, 30), None, date(2026, 1, 16), 1, 1),
    # Meme instant 23h30 UTC mais fuseau UTC : jour = 15 janv. -> aucun retard, les 2 actifs sont dans les 12 mois.
    (datetime(2026, 1, 15, 23, 30), "UTC", date(2026, 1, 15), 0, 2),
    # 2026-01-15 22h30 UTC = 2026-01-15 23h30 heure de Paris (avant minuit Paris) : aucun retard.
    (datetime(2026, 1, 15, 22, 30), "Europe/Paris", date(2026, 1, 15), 0, 2),
])
def test_parite_renouvellements_accueil_stats_23h30_utc_00h30_paris(
    engine_memoire, monkeypatch, instant_utc, fuseau_nom, jour_attendu, retard_attendu, renouv_12m_attendu
):
    _simuler_horloge(monkeypatch, instant_utc, fuseau_nom)
    with Session(engine_memoire) as session:
        _peupler_actifs(session, date(2026, 1, 15), date(2026, 1, 16))

        assert docname.jour_local() == jour_attendu

        nb_retard = compter_retard(session, GLOBAL)
        compteurs = compteurs_accueil(session, GLOBAL, Role.informatique.value)
        renouv_0 = renouvellements_router.lire_renouvellements(
            session, GLOBAL, horizon_mois=0, entite_id=None, avec_historique=False
        )
        renouv_3 = renouvellements_router.lire_renouvellements(
            session, GLOBAL, horizon_mois=3, entite_id=None, avec_historique=False
        )
        stats = stats_router.calculer(session, GLOBAL)

        assert nb_retard == retard_attendu
        assert compteurs["retard"] == retard_attendu
        assert renouv_0["date"] == jour_attendu.isoformat()
        assert renouv_0["totaux"]["en_retard"] == retard_attendu
        assert renouv_3["date"] == jour_attendu.isoformat()
        assert renouv_3["totaux"]["en_retard"] == retard_attendu
        assert stats["renouvellements"]["du"] == jour_attendu.isoformat()
        assert stats["renouvellements_12m"]["count"] == renouv_12m_attendu
        # Parite globale sans trou ni doublon : en_retard + dans la fenetre 12m == 2 actifs.
        assert nb_retard == renouv_0["totaux"]["en_retard"]
        assert nb_retard + stats["renouvellements_12m"]["count"] == 2


def test_parite_heure_d_ete_22h30_utc_00h30_paris(engine_memoire, monkeypatch):
    # Heure d'ete (UTC+2) : 2026-07-01 22h30 UTC = 2026-07-02 00h30 a Paris.
    _simuler_horloge(monkeypatch, datetime(2026, 7, 1, 22, 30), "Europe/Paris")
    with Session(engine_memoire) as session:
        _peupler_actifs(session, date(2026, 7, 1), date(2026, 7, 2))
        assert compter_retard(session, GLOBAL) == 1
        renouv = renouvellements_router.lire_renouvellements(
            session, GLOBAL, horizon_mois=0, entite_id=None, avec_historique=False
        )
        stats = stats_router.calculer(session, GLOBAL)
        assert renouv["date"] == "2026-07-02"
        assert renouv["totaux"]["en_retard"] == 1
        assert stats["renouvellements"]["du"] == "2026-07-02"
        assert stats["renouvellements_12m"]["count"] == 1


def test_previsions_changement_mois_00h30_paris(monkeypatch):
    # 2026-01-31 23h30 UTC = 2026-02-01 00h30 a Paris : le mois courant a deja bascule en fevrier.
    _simuler_horloge(monkeypatch, datetime(2026, 1, 31, 23, 30), "Europe/Paris")
    assert previsions_router._periode(None, None) == (date(2026, 2, 1), date(2027, 1, 31))

    _simuler_horloge(monkeypatch, datetime(2026, 1, 31, 23, 30), "UTC")
    assert previsions_router._periode(None, None) == (date(2026, 1, 1), date(2026, 12, 31))


def test_purge_et_rgpd_documents_00h30_paris(engine_memoire, monkeypatch):
    with Session(engine_memoire) as session:
        session.add_all([
            PurgeDocument(
                reference="local:A_PURGER/a.pdf", moteur="local", statut="quarantaine",
                type_doc="remise", empreinte="a" * 64, echeance=date(2026, 1, 16),
            ),
            PurgeDocument(
                reference="local:A_PURGER/b.pdf", moteur="local", statut="quarantaine",
                type_doc="remise", empreinte="b" * 64, echeance=date(2026, 1, 17),
            ),
        ])
        session.commit()

        # 2026-01-15 23h30 UTC = 2026-01-16 00h30 Paris -> a.pdf (echeance 16) est echu, b.pdf (17) ne l'est pas.
        _simuler_horloge(monkeypatch, datetime(2026, 1, 15, 23, 30), "Europe/Paris")
        etat_paris = purge.etat(session)
        vue_paris = rgpd_router.lister_documents(session)
        assert etat_paris["quarantaine_echus"] == 1
        assert vue_paris["aujourdhui"] == "2026-01-16"
        assert [d["echu"] for d in vue_paris["documents"]] == [True, False]

        # Meme instant en UTC -> aucun document echu.
        _simuler_horloge(monkeypatch, datetime(2026, 1, 15, 23, 30), "UTC")
        etat_utc = purge.etat(session)
        vue_utc = rgpd_router.lister_documents(session)
        assert etat_utc["quarantaine_echus"] == 0
        assert vue_utc["aujourdhui"] == "2026-01-15"
        assert [d["echu"] for d in vue_utc["documents"]] == [False, False]


def test_revue_acces_et_periode_00h30_paris(engine_memoire, monkeypatch):
    with Session(engine_memoire) as session:
        ent = Entite(code="ENT-RV", nom="Filiale Revue")
        session.add(ent)
        session.flush()
        app_erp = Application(nom="ERP-TZ", actif=True)
        u_veille = User(
            nom="SortiVeille", prenom="Alice", matricule="RV-1", entite_id=ent.id,
            statut=EmployeeStatus.en_depart, date_sortie=date(2026, 1, 15),
        )
        u_jour = User(
            nom="SortiJour", prenom="Bruno", matricule="RV-2", entite_id=ent.id,
            statut=EmployeeStatus.en_depart, date_sortie=date(2026, 1, 16),
        )
        session.add_all([app_erp, u_veille, u_jour])
        session.flush()
        session.add_all([
            UserApplication(user_id=u_veille.id, application_id=app_erp.id),
            UserApplication(user_id=u_jour.id, application_id=app_erp.id),
        ])
        session.commit()

        # 2026-01-15 23h30 UTC = 2026-01-16 00h30 Paris : u_veille (sortie 15) depasse, u_jour (16) pas encore.
        _simuler_horloge(monkeypatch, datetime(2026, 1, 15, 23, 30), "Europe/Paris")
        anoms_paris = revue_acces.anomalies(session, GLOBAL)
        assert len(anoms_paris) == 1
        assert anoms_paris[0]["matricule"] == "RV-1"
        reglage_paris = revue_periode_router.vue_reglage(session)
        assert reglage_paris["situation"]["date_limite_proposee"] == date(2026, 1, 16) + timedelta(days=30)

        # Meme instant en UTC : aucun n'est depasse.
        _simuler_horloge(monkeypatch, datetime(2026, 1, 15, 23, 30), "UTC")
        assert revue_acces.anomalies(session, GLOBAL) == []
        reglage_utc = revue_periode_router.vue_reglage(session)
        assert reglage_utc["situation"]["date_limite_proposee"] == date(2026, 1, 15) + timedelta(days=30)


def test_parcours_depart_tickets_et_sso_00h30_paris(engine_memoire, monkeypatch):
    with Session(engine_memoire) as session:
        user = User(
            nom="Depart", prenom="Claire", matricule="PR-1",
            statut=EmployeeStatus.en_depart, date_sortie=date(2026, 1, 15),
        )
        session.add(user)
        # Ticket clos le 2024-01-16 (conservation par defaut 24 mois -> echeance 2026-01-16).
        t_echu = Ticket(
            reference="TKT-2024-0001", titre="T1", statut="ferme", nature_code="incident",
            cree_le=datetime(2024, 1, 10, 9, 0), ferme_le=datetime(2024, 1, 16, 10, 0),
        )
        t_demain = Ticket(
            reference="TKT-2024-0002", titre="T2", statut="ferme", nature_code="incident",
            cree_le=datetime(2024, 1, 10, 9, 0), ferme_le=datetime(2024, 1, 17, 10, 0),
        )
        session.add_all([t_echu, t_demain])
        session.add(Setting(key="sso_secret_expire", value="2026-01-15"))
        session.commit()

        # 2026-01-15 23h30 UTC = 2026-01-16 00h30 Paris.
        _simuler_horloge(monkeypatch, datetime(2026, 1, 15, 23, 30), "Europe/Paris")
        etat_p = parcours_router._construire_etat_depart(user, nb_restants=1, a_eu_restitution=False, a_eu_non_restitue=False, nb_acces=0)
        assert etat_p.today == date(2026, 1, 16)
        assert [t.reference for t in tickets.candidats_tickets_clos(session)] == ["TKT-2024-0001"]
        warn_paris = sso_policy.secret_expiry_warning(session)
        assert warn_paris is not None and "a expir" in warn_paris

        # Meme instant en UTC.
        _simuler_horloge(monkeypatch, datetime(2026, 1, 15, 23, 30), "UTC")
        etat_u = parcours_router._construire_etat_depart(user, nb_restants=1, a_eu_restitution=False, a_eu_non_restitue=False, nb_acces=0)
        assert etat_u.today == date(2026, 1, 15)
        assert tickets.candidats_tickets_clos(session) == []
        warn_utc = sso_policy.secret_expiry_warning(session)
        assert warn_utc is not None and "expire dans 0 jour(s)" in warn_utc
