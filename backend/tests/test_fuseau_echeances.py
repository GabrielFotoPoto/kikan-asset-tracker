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

from app import (
    appsettings, attachments, docname, filestore, integration, mailer, purge, reminders, revue_acces, revue_periode,
    sso_policy, tickets,
)
from app.accueil_service import compter_retard, compteurs_accueil
from app.models import (
    Account, Application, Asset, AssetStatus, Assignment, AssignmentAsset, Attachment, EmployeeStatus, Entite,
    PurgeDocument, RevueAcces, Role, Setting, Signature, Ticket, TicketSecurityDetail, User, UserApplication,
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
from sqlmodel import select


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


def test_purge_candidats_et_purger_limite_conservation_00h30_paris(engine_memoire, monkeypatch):
    monkeypatch.setattr(purge, "audit", lambda *a, **kw: None)
    monkeypatch.setattr(purge, "mettre_en_quarantaine", lambda ref: ("local:A_PURGER/sig.pdf", "f" * 64))
    with Session(engine_memoire) as session:
        # Sorti le 2025-01-16 + conservation par defaut 12 mois -> eligible a partir du 2026-01-16.
        u = User(
            nom="Limite", prenom="Diane", matricule="PG-1",
            statut=EmployeeStatus.sorti, date_sortie=date(2025, 1, 16),
        )
        session.add(u)
        session.flush()
        asg = Assignment(user_id=u.id)
        session.add(asg)
        session.flush()
        session.add(Signature(assignment_id=asg.id, ged_reference="local:2025/sig.pdf", empreinte_doc="a" * 64))
        session.commit()

        # 2026-01-15 23h30 UTC : en UTC (15 janv.), pas encore candidat ; purger ne touche rien.
        _simuler_horloge(monkeypatch, datetime(2026, 1, 15, 23, 30), "UTC")
        assert purge.candidats(session) == []
        res_utc = purge.purger(session, "admin")
        assert res_utc["count"] == 0
        assert session.get(User, u.id) is not None

        # Meme instant en Europe/Paris (16 janv. 00h30) : candidat puis purge avec echeance = 16 janv. + 30 j.
        _simuler_horloge(monkeypatch, datetime(2026, 1, 15, 23, 30), "Europe/Paris")
        assert [c.matricule for c in purge.candidats(session)] == ["PG-1"]
        res_paris = purge.purger(session, "admin")
        assert res_paris["count"] == 1
        assert res_paris["documents"] == 1
        assert session.get(User, u.id) is None
        doc = session.exec(select(PurgeDocument)).one()
        assert doc.echeance == date(2026, 1, 16) + timedelta(days=30)


def test_purge_supprimer_echus_00h30_paris(engine_memoire, monkeypatch):
    monkeypatch.setattr(purge, "audit", lambda *a, **kw: None)
    supprimes_refs = []

    def _faux_delete(ref):
        supprimes_refs.append(ref)
        return True

    monkeypatch.setattr(purge, "delete_document", _faux_delete)
    with Session(engine_memoire) as session:
        session.add(PurgeDocument(
            reference="local:2025/a.pdf", reference_quarantaine="local:A_PURGER/a.pdf",
            moteur="local", statut="quarantaine", type_doc="remise",
            empreinte="e" * 64, echeance=date(2026, 1, 16),
        ))
        session.commit()

        # 2026-01-15 23h30 UTC : en UTC (15 janv.) -> non echu.
        _simuler_horloge(monkeypatch, datetime(2026, 1, 15, 23, 30), "UTC")
        res_utc = purge.supprimer_echus(session, "admin")
        assert res_utc["supprimes"] == 0
        assert res_utc["non_echus"] == 1
        assert supprimes_refs == []

        # Meme instant en Europe/Paris (16 janv.) -> echu et supprime.
        _simuler_horloge(monkeypatch, datetime(2026, 1, 15, 23, 30), "Europe/Paris")
        res_paris = purge.supprimer_echus(session, "admin")
        assert res_paris["supprimes"] == 1
        assert res_paris["non_echus"] == 0
        assert supprimes_refs == ["local:A_PURGER/a.pdf"]
        assert session.exec(select(PurgeDocument)).all() == []


def test_attachments_fallback_purge_00h30_paris(engine_memoire, monkeypatch):
    monkeypatch.setattr(filestore, "delete_attachment", lambda _ref: False)
    with Session(engine_memoire) as session:
        _simuler_horloge(monkeypatch, datetime(2026, 1, 15, 23, 30), "Europe/Paris")
        attachments.supprimer_fichier_piece_jointe_apres_commit(session, "local:pieces-jointes/2026/a.png", "1" * 64)

        _simuler_horloge(monkeypatch, datetime(2026, 1, 15, 23, 30), "UTC")
        attachments.supprimer_fichier_piece_jointe_apres_commit(session, "local:pieces-jointes/2026/b.png", "2" * 64)

        docs = {d.reference: d.echeance for d in session.exec(select(PurgeDocument)).all()}
        assert docs["local:pieces-jointes/2026/a.png"] == date(2026, 1, 16)
        assert docs["local:pieces-jointes/2026/b.png"] == date(2026, 1, 15)


def test_tickets_anonymiser_ticket_echeance_pj_00h30_paris(engine_memoire, monkeypatch):
    with Session(engine_memoire) as session:
        t_paris = Ticket(
            reference="TKT-2026-0010", titre="PJ Paris", statut="ferme", nature_code="incident",
            cree_le=datetime(2026, 1, 10, 9, 0), ferme_le=datetime(2026, 1, 11, 9, 0),
        )
        t_utc = Ticket(
            reference="TKT-2026-0011", titre="PJ UTC", statut="ferme", nature_code="incident",
            cree_le=datetime(2026, 1, 10, 9, 0), ferme_le=datetime(2026, 1, 11, 9, 0),
        )
        session.add_all([t_paris, t_utc])
        session.flush()
        session.add_all([
            Attachment(
                entity_type="ticket", entity_id=t_paris.id, storage_ref="local:pieces-jointes/2026/p1.png",
                sha256="a" * 64, mime_type="image/png", size_bytes=10, display_name="p1.png",
            ),
            Attachment(
                entity_type="ticket", entity_id=t_utc.id, storage_ref="local:pieces-jointes/2026/p2.png",
                sha256="b" * 64, mime_type="image/png", size_bytes=10, display_name="p2.png",
            ),
        ])
        session.commit()

        _simuler_horloge(monkeypatch, datetime(2026, 1, 15, 23, 30), "Europe/Paris")
        assert tickets.anonymiser_ticket(session, t_paris) is True
        session.commit()

        _simuler_horloge(monkeypatch, datetime(2026, 1, 15, 23, 30), "UTC")
        assert tickets.anonymiser_ticket(session, t_utc) is True
        session.commit()

        docs = {d.reference: d.echeance for d in session.exec(select(PurgeDocument)).all()}
        assert docs["local:pieces-jointes/2026/p1.png"] == date(2026, 1, 16) + timedelta(days=30)
        assert docs["local:pieces-jointes/2026/p2.png"] == date(2026, 1, 15) + timedelta(days=30)


def test_integration_upsert_user_statut_arrivee_00h30_paris(engine_memoire, monkeypatch):
    with Session(engine_memoire) as session:
        # 2026-01-15 23h30 UTC = 2026-01-16 00h30 Paris : date_arrivee=2026-01-16 -> actif a Paris, prevu en UTC.
        _simuler_horloge(monkeypatch, datetime(2026, 1, 15, 23, 30), "Europe/Paris")
        res_p = integration.upsert_user(
            session, "glpi", GLOBAL,
            {"id_externe": "EXT-P", "nom": "Paris", "prenom": "Eva", "date_arrivee": date(2026, 1, 16)},
        )
        assert res_p["resultat"] == integration.CREE
        assert session.get(User, res_p["id"]).statut == EmployeeStatus.actif

        _simuler_horloge(monkeypatch, datetime(2026, 1, 15, 23, 30), "UTC")
        res_u = integration.upsert_user(
            session, "glpi", GLOBAL,
            {"id_externe": "EXT-U", "nom": "Utc", "prenom": "Marc", "date_arrivee": date(2026, 1, 16)},
        )
        assert res_u["resultat"] == integration.CREE
        assert session.get(User, res_u["id"]).statut == EmployeeStatus.prevu


def test_tickets_ferme_et_violation_23h30_utc_meme_fuseau(engine_memoire, monkeypatch):
    monkeypatch.setattr(tickets, "audit", lambda *a, **kw: None)
    with Session(engine_memoire) as session:
        # Ticket ferme a 2024-01-15 23h30 UTC = 2024-01-16 00h30 Paris (conservation 24 mois -> 2026-01-16 Paris).
        t_clos = Ticket(
            reference="TKT-2024-2330", titre="Minuit", statut="ferme", nature_code="incident",
            cree_le=datetime(2024, 1, 10, 9, 0), ferme_le=datetime(2024, 1, 15, 23, 30),
        )
        # Ticket deja anonymise avec violation decouverte a 2021-01-15 23h30 UTC = 2021-01-16 00h30 Paris (60 mois -> 2026-01-16).
        t_viol = Ticket(
            reference="ANON-99", statut="ferme", nature_code="securite",
            cree_le=datetime(2021, 1, 1, 0, 0), anonymise_le=datetime(2023, 2, 1, 10, 0),
        )
        session.add_all([t_clos, t_viol])
        session.flush()
        session.add(TicketSecurityDetail(
            ticket_id=t_viol.id, signale_par="informatique",
            signale_le=datetime(2021, 1, 15, 23, 30),
            violation_donnees_potentielle=True,
            date_decouverte_violation=datetime(2021, 1, 15, 23, 30),
            cause_racine="Test", actions_correctives="Fix",
        ))
        session.commit()

        # 2026-01-15 22h30 UTC = 2026-01-15 23h30 Paris : jour local = 15 janv. -> rien n'est encore echu a Paris.
        _simuler_horloge(monkeypatch, datetime(2026, 1, 15, 22, 30), "Europe/Paris")
        assert tickets.candidats_tickets_clos(session) == []
        assert tickets.candidats_stats_tickets(session) == []
        assert tickets.purger_violations_echues(session, "admin") == 0

        # 2026-01-15 23h30 UTC = 2026-01-16 00h30 Paris : jour local = 16 janv. -> les deux basculent ensemble.
        _simuler_horloge(monkeypatch, datetime(2026, 1, 15, 23, 30), "Europe/Paris")
        assert [t.reference for t in tickets.candidats_tickets_clos(session)] == ["TKT-2024-2330"]
        apercu = rgpd_router.apercu_purge(session)
        assert apercu["tickets_clos"][0]["ferme_le"] == "2024-01-16"
        assert apercu["tickets_clos"][0]["suppression_prevue"] == "2026-01-16"
        stats_cand = tickets.candidats_stats_tickets(session)
        assert len(stats_cand) == 1 and stats_cand[0][1] == date(2026, 1, 16)
        assert tickets.purger_violations_echues(session, "admin") == 1


def test_revue_acces_cloture_23h30_utc_meme_fuseau(engine_memoire, monkeypatch):
    with Session(engine_memoire) as session:
        app_prop = Application(nom="App-2330", actif=True, revue_periode_mois=12)
        session.add(app_prop)
        session.flush()
        # Revue complete cloturee a 2025-01-15 23h30 UTC = 2025-01-16 00h30 Paris (periode 12 mois -> 2026-01-16 Paris).
        session.add(RevueAcces(
            titre="Revue 2025", statut="cloturee",
            perimetre={"entites": [], "applications": []},
            cloture_le=datetime(2025, 1, 15, 23, 30),
            rapport_ref="2025/revue-2025.pdf", rapport_empreinte="x" * 64,
        ))
        session.commit()

        _simuler_horloge(monkeypatch, datetime(2026, 1, 15, 22, 30), "Europe/Paris")
        assert revue_acces.prochaine_echeance(session, 12) == date(2026, 1, 16)
        assert revue_acces.situation_periodique(session)["echeance"] == date(2026, 1, 16)
        assert revue_acces.echeances_applications(session)[0]["echeance"] == date(2026, 1, 16)
        assert revue_periode_router.vue_reglage(session)["apercu"]["12"]["echeance"] == date(2026, 1, 16)
        assert revue_periode_router.vue_application(session, app_prop.id)["apercu"]["12"]["echeance"] == date(2026, 1, 16)

        _simuler_horloge(monkeypatch, datetime(2026, 1, 15, 22, 30), "UTC")
        assert revue_acces.prochaine_echeance(session, 12) == date(2026, 1, 15)
        assert revue_acces.situation_periodique(session)["echeance"] == date(2026, 1, 15)
        assert revue_acces.echeances_applications(session)[0]["echeance"] == date(2026, 1, 15)
        assert revue_periode_router.vue_reglage(session)["apercu"]["12"]["echeance"] == date(2026, 1, 15)


def test_reminders_digests_report_et_allongement_23h30_utc(engine_memoire, monkeypatch):
    with Session(engine_memoire) as session:
        ent = Entite(code="ENT-RM", nom="Filiale Mail")
        session.add(ent)
        session.flush()
        acc = Account(username="it.tz", role=Role.informatique, actif=True, email="it@exemple.test")
        app_rm = Application(nom="App-RM", actif=True, revue_periode_mois=12)
        u = User(
            nom="Sortant", prenom="Luc", matricule="RM-1", entite_id=ent.id,
            statut=EmployeeStatus.en_depart, date_sortie=date(2026, 1, 15),
        )
        a_ret = Asset(
            identifiant_interne="RM-A", marque="M", statut=AssetStatus.affecte,
            entite_id=ent.id, echeance_renouvellement=date(2026, 1, 15),
        )
        session.add_all([acc, app_rm, u, a_ret])
        session.flush()
        asg = Assignment(user_id=u.id)
        session.add(asg)
        session.flush()
        session.add(AssignmentAsset(assignment_id=asg.id, asset_id=a_ret.id))
        # Allongements enregistres le 2025-12-16 23h30 UTC = 2025-12-17 00h30 Paris.
        # Pour today=2026-01-16 : 30 jours en Paris (signale, date 17/12/2025), 31 jours si compare en UTC (>30, ignore).
        le_allong = datetime(2025, 12, 16, 23, 30)
        appsettings.put(session, revue_periode.CLE_ALLONGEMENT, revue_periode.valeur_allongement(le_allong, "autre.it", 3, 12))
        appsettings.put(
            session, revue_periode.CLE_ALLONGEMENT_APPLICATION,
            revue_periode.valeur_allongement_application(le_allong, "autre.it", app_rm.id, 3, 12),
        )
        session.commit()

        cfg = mailer.MailConfig(
            actif=True, hote="smtp.exemple.test", port=25, securite="aucune", utilisateur="",
            expediteur="kikan@exemple.test", verifier_cert=True, liste="", heure=7,
            renouv=True, renouv_jours=30, depart=False, depart_jours=14,
            nonrestit=True, nonrestit_sem=2, purge=False, purge_sem=1,
            revue=True, besoins=False, besoins_jours=14,
            rapport=True, rapport_jour=1, rapport_pj="xlsx",
        )
        now = datetime(2026, 1, 15, 23, 30)

        # Europe/Paris : now = 2026-01-16 00h30 -> nonrestit=1, allongements 17/12/2025 inclus, PJ datee 2026-01-16.
        _simuler_horloge(monkeypatch, now, "Europe/Paris")
        dig_paris = reminders.digests(session, cfg, now)
        assert len(dig_paris) == 1
        assert dig_paris[0].counts.get("nonrestit") == 1
        assert "17/12/2025" in dig_paris[0].body
        assert "RM-A" in dig_paris[0].body and "(d\u00e9pass\u00e9e)" in dig_paris[0].body
        _, body_p, pjs_p = reminders.build_report(session, cfg, now)
        assert "non restitu\u00e9 apr\u00e8s la date de sortie : 1" in body_p
        assert pjs_p[0][0] == "kikan-detentions-2026-01-16.xlsx"

        # UTC : now = 2026-01-15 23h30 -> date_sortie=2026-01-15 pas encore passee (nonrestit absent), PJ 2026-01-15.
        _simuler_horloge(monkeypatch, now, "UTC")
        dig_utc = reminders.digests(session, cfg, now)
        assert len(dig_utc) == 1
        assert "nonrestit" not in dig_utc[0].counts
        assert "16/12/2025" in dig_utc[0].body
        assert "(d\u00e9pass\u00e9e)" not in dig_utc[0].body
        _, body_u, pjs_u = reminders.build_report(session, cfg, now)
        assert "non restitu\u00e9 apr\u00e8s la date de sortie : 0" in body_u
        assert pjs_u[0][0] == "kikan-detentions-2026-01-15.xlsx"

