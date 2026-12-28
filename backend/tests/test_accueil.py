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

"""Tests unitaires de GET /accueil : agregats SQL, parite multi-portees, minimisation par role et borne 50 lignes."""
from contextlib import contextmanager
from datetime import date, datetime, timedelta
import os
import secrets

os.environ.setdefault("KIKAN_SECRET_KEY", secrets.token_urlsafe(48))

import pytest
from fastapi import HTTPException
from sqlalchemy import event
from sqlmodel import Session, SQLModel, create_engine, select

from app.accueil_service import (
    JOURS_SORTIS_RECENTS,
    LIMITE_DEPARTS_ACCUEIL,
    lister_departs_accueil,
    tableau_de_bord_accueil,
)
from app.auth import require_roles_or_404
from app.docname import jour_local
from app.models import (
    Account,
    Application,
    Asset,
    AssetStatus,
    Besoin,
    EmployeeStatus,
    Entite,
    Role,
    User,
    UserApplication,
)
from app.revue_acces import anomalies as lister_anomalies, compter_anomalies
from app.routers import accueil as accueil_router, renouvellements as renouvellements_router, stats as stats_router
from app.scope import GLOBAL, Scope, expand_scope
from app.vue_salarie import (
    CHAMPS_ACCUEIL_DETAIL,
    CHAMPS_ACCUEIL_LECTURE,
    CHAMPS_LECTURE,
    CHAMPS_LISTE,
    salarie_depart_accueil,
)


@pytest.fixture
def engine_memoire():
    eng = create_engine("sqlite:///:memory:")

    @event.listens_for(eng, "connect")
    def _sqlite_translate(dbapi_conn, _rec):
        dbapi_conn.create_function(
            "translate",
            3,
            lambda s, src, dst: None if s is None else s.translate(str.maketrans(src, dst)),
        )

    SQLModel.metadata.create_all(eng)
    return eng


@contextmanager
def capturer_sql(eng):
    requetes = []

    def avant(_conn, _cursor, statement, _params, _ctx, _many):
        requetes.append(" ".join(statement.split()))

    event.listen(eng, "before_cursor_execute", avant)
    try:
        yield requetes
    finally:
        event.remove(eng, "before_cursor_execute", avant)


def _peupler(session: Session, aujourd_hui: date) -> dict[str, int]:
    ea = Entite(code="ENT-A", nom="Filiale A")
    ea1 = Entite(code="ENT-A1", nom="Site A1", code_parent="ENT-A")
    eb = Entite(code="ENT-B", nom="Filiale B")
    session.add_all([ea, ea1, eb])
    session.flush()

    hier = aujourd_hui - timedelta(days=1)
    demain = aujourd_hui + timedelta(days=1)
    dans_10j = aujourd_hui + timedelta(days=10)
    il_y_a_90j = aujourd_hui - timedelta(days=JOURS_SORTIS_RECENTS)
    il_y_a_91j = aujourd_hui - timedelta(days=JOURS_SORTIS_RECENTS + 1)

    # Salaries repartis sur A, A1, B et sans entite, avec dates inversees par rapport aux noms.
    u_a_act = User(
        nom="Alpha", prenom="Alice", matricule="M-A-ACT", email="a@test.invalid",
        service="SI", code_poste="DEV", entite_id=ea.id, statut=EmployeeStatus.actif,
        date_arrivee=aujourd_hui - timedelta(days=200),
    )
    u_a_dep_tard = User(
        nom="AaaPremier", prenom="Anne", matricule="M-A-DEP1", email="dep1@test.invalid",
        service="RH", code_poste="RH1", entite_id=ea.id, statut=EmployeeStatus.en_depart,
        date_sortie=dans_10j,
    )
    u_a_dep_tot = User(
        nom="ZzzDernier", prenom="Zoe", matricule="M-A-DEP2", email="dep2@test.invalid",
        service="RH", code_poste="RH2", entite_id=ea.id, statut=EmployeeStatus.en_depart,
        date_sortie=hier,
    )
    u_a_dep_sans_date = User(
        nom="BbbSansDate", prenom="Bruno", matricule="M-A-DEP3", entite_id=ea.id,
        statut=EmployeeStatus.en_depart, date_sortie=None,
    )
    u_a1_dep_jour = User(
        nom="MiddJour", prenom="Marc", matricule="M-A1-DEP", entite_id=ea1.id,
        statut=EmployeeStatus.en_depart, date_sortie=aujourd_hui,
    )
    u_a_sorti_90 = User(
        nom="SortiLimite", prenom="Sami", matricule="M-A-S90", entite_id=ea.id,
        statut=EmployeeStatus.sorti, date_sortie=il_y_a_90j,
    )
    u_a_sorti_91 = User(
        nom="SortiVieux", prenom="Solene", matricule="M-A-S91", entite_id=ea.id,
        statut=EmployeeStatus.sorti, date_sortie=il_y_a_91j,
    )
    u_a_sorti_none = User(
        nom="SortiSansDate", prenom="Sonia", matricule="M-A-SN", entite_id=ea.id,
        statut=EmployeeStatus.sorti, date_sortie=None,
    )
    u_a1_sorti_hier = User(
        nom="SortiHier", prenom="Simon", matricule="M-A1-SH", entite_id=ea1.id,
        statut=EmployeeStatus.sorti, date_sortie=hier,
    )
    u_b_dep = User(
        nom="BetaDep", prenom="Beatrice", matricule="M-B-DEP", entite_id=eb.id,
        statut=EmployeeStatus.en_depart, date_sortie=demain,
    )
    u_b_sorti = User(
        nom="BetaSorti", prenom="Bastien", matricule="M-B-S", entite_id=eb.id,
        statut=EmployeeStatus.sorti, date_sortie=hier,
    )
    u_a_prevu = User(
        nom="PrevuAlpha", prenom="Aline", matricule="M-A-PREV", entite_id=ea.id,
        statut=EmployeeStatus.prevu, date_arrivee=dans_10j,
    )
    u_b_prevu = User(
        nom="PrevuBeta", prenom="Boris", matricule="M-B-PREV", entite_id=eb.id,
        statut=EmployeeStatus.prevu, date_arrivee=dans_10j,
    )
    u_n_dep = User(
        nom="NeutreDep", prenom="Nadia", matricule="M-N-DEP", entite_id=None,
        statut=EmployeeStatus.en_depart, date_sortie=demain,
    )
    session.add_all([
        u_a_act, u_a_prevu, u_a_dep_tard, u_a_dep_tot, u_a_dep_sans_date, u_a1_dep_jour,
        u_a_sorti_90, u_a_sorti_91, u_a_sorti_none, u_a1_sorti_hier,
        u_b_dep, u_b_sorti, u_b_prevu, u_n_dep,
    ])
    session.flush()

    app_active = Application(nom="ERP", actif=True)
    app_inactive = Application(nom="AncienCRM", actif=False)
    session.add_all([app_active, app_inactive])
    session.flush()

    # Acces et anomalies :
    # - A : u_a_act sur app_inactive (anomalie), u_a_dep_tot date < today sur app_active (anomalie),
    #       u_a_sorti_90 sur app_inactive (1 seule anomalie meme avec 2 raisons),
    #       u_a_dep_tard date > today sur app_active (OK), u_a_dep_sans_date sur app_active (OK),
    #       u_a_sorti_91 avec acces=False (non actif -> pas anomalie).
    # - A1 : u_a1_dep_jour date == today sur app_active (OK), u_a1_sorti_hier sur app_active (anomalie).
    # - B : u_b_sorti sur app_active (anomalie).
    # - N : u_n_dep sur app_inactive (anomalie).
    session.add_all([
        UserApplication(user_id=u_a_act.id, application_id=app_inactive.id, acces=True),
        UserApplication(user_id=u_a_dep_tot.id, application_id=app_active.id, acces=True),
        UserApplication(user_id=u_a_sorti_90.id, application_id=app_inactive.id, acces=True),
        UserApplication(user_id=u_a_dep_tard.id, application_id=app_active.id, acces=True),
        UserApplication(user_id=u_a_dep_sans_date.id, application_id=app_active.id, acces=True),
        UserApplication(user_id=u_a_sorti_91.id, application_id=app_active.id, acces=False),
        UserApplication(user_id=u_a1_dep_jour.id, application_id=app_active.id, acces=True),
        UserApplication(user_id=u_a1_sorti_hier.id, application_id=app_active.id, acces=True),
        UserApplication(user_id=u_b_sorti.id, application_id=app_active.id, acces=True),
        UserApplication(user_id=u_n_dep.id, application_id=app_inactive.id, acces=True),
    ])

    session.add_all([
        Besoin(user_id=u_a_act.id, type="PC", statut="demande"),
        Besoin(user_id=u_a_act.id, type="Ecran", statut="satisfait"),
        Besoin(user_id=u_a1_dep_jour.id, type="PC", statut="en_preparation"),
        Besoin(user_id=u_b_dep.id, type="PC", statut="demande"),
        Besoin(user_id=u_n_dep.id, type="PC", statut="demande"),
    ])

    session.add_all([
        Asset(marque="M", statut=AssetStatus.stock, entite_id=ea.id, echeance_renouvellement=hier),
        Asset(marque="M", statut=AssetStatus.affecte, entite_id=ea.id, echeance_renouvellement=aujourd_hui),
        Asset(marque="M", statut=AssetStatus.rendu, entite_id=ea.id, echeance_renouvellement=hier),
        Asset(marque="M", statut=AssetStatus.affecte, entite_id=ea1.id, echeance_renouvellement=hier),
        Asset(marque="M", statut=AssetStatus.stock, entite_id=eb.id, echeance_renouvellement=hier),
        Asset(marque="M", statut=AssetStatus.reforme, entite_id=eb.id, echeance_renouvellement=hier),
        Asset(marque="M", statut=AssetStatus.non_restitue, entite_id=None, echeance_renouvellement=hier),
        Asset(marque="M", statut=AssetStatus.stock, entite_id=None, echeance_renouvellement=hier),
    ])
    session.commit()
    return {"ea": ea.id, "ea1": ea1.id, "eb": eb.id}


def _ancien_calcul(session: Session, scope: Scope, aujourd_hui: date) -> dict:
    """Reference des agregats, filtres de dates et perimetres sur noms ASCII (l'ordre alphabetique avec accents
    est verifie separement contre un ordre attendu ecrit en dur dans test_tri_noms_accentues_ordre_alphabetique_francais
    et sur PostgreSQL dans tests/perf_accueil_check.py)."""
    users = session.exec(scope.users(select(User))).all()
    assets = session.exec(scope.where(select(Asset), Asset.entite_id)).all()
    seuil = aujourd_hui - timedelta(days=JOURS_SORTIS_RECENTS)
    en_dep = [u for u in users if u.statut == EmployeeStatus.en_depart]
    en_dep.sort(key=lambda u: (u.date_sortie is None, u.date_sortie or date.max, u.nom.lower(), u.prenom.lower(), u.id))
    sortis = [u for u in users if u.statut == EmployeeStatus.sorti and u.date_sortie and u.date_sortie >= seuil]
    sortis.sort(key=lambda u: (-u.date_sortie.toordinal(), u.nom.lower(), u.prenom.lower(), u.id))
    return {
        "utilisateurs": {"total": len(users), "en_depart": len(en_dep)},
        "actifs": {
            "total": len(assets),
            "affecte": sum(1 for a in assets if a.statut == AssetStatus.affecte),
            "stock": sum(1 for a in assets if a.statut == AssetStatus.stock),
        },
        "besoins": stats_router.calculer(session, scope)["besoins_a_traiter"],
        "retard": renouvellements_router.lire_renouvellements(
            session, scope, horizon_mois=0, entite_id=None, avec_historique=False
        )["totaux"]["en_retard"],
        "arrivees": sum(1 for u in users if u.statut == EmployeeStatus.prevu),
        "departs": len(en_dep),
        "anomalies": len(lister_anomalies(session, scope, today=aujourd_hui)),
        "en_depart_ids": [u.id for u in en_dep],
        "sortis_ids": [u.id for u in sortis],
    }


def test_compter_anomalies_parite_multi_portees(engine_memoire):
    aujourd_hui = jour_local()
    with Session(engine_memoire) as session:
        ids = _peupler(session, aujourd_hui)
        portees = {
            "global": (GLOBAL, 6),
            "entite_a": (expand_scope(session, {ids["ea"]}), 4),
            "entite_b": (expand_scope(session, {ids["eb"]}), 1),
            "vide": (Scope(False), 0),
        }
        for nom, (scope, attendu) in portees.items():
            nb_sql = compter_anomalies(session, scope, today=aujourd_hui)
            nb_ref = len(lister_anomalies(session, scope, today=aujourd_hui))
            assert nb_sql == attendu, nom
            assert nb_sql == nb_ref, nom


def test_parite_multi_portees_et_limites_90_jours(engine_memoire):
    aujourd_hui = jour_local()
    with Session(engine_memoire) as session:
        ids = _peupler(session, aujourd_hui)
        portees = {
            "global": GLOBAL,
            "entite_a": expand_scope(session, {ids["ea"]}),
            "entite_b": expand_scope(session, {ids["eb"]}),
            "vide": Scope(False),
        }
        for nom, scope in portees.items():
            ref = _ancien_calcul(session, scope, aujourd_hui)
            res = tableau_de_bord_accueil(session, scope, Role.informatique.value, aujourd_hui=aujourd_hui)
            assert res["utilisateurs"] == ref["utilisateurs"], nom
            assert res["actifs"] == ref["actifs"], nom
            assert res["compteurs"] == {
                "besoins": ref["besoins"],
                "retard": ref["retard"],
                "arrivees": ref["arrivees"],
                "departs": ref["departs"],
                "anomalies": ref["anomalies"],
            }, nom
            assert res["departs"]["limite"] == LIMITE_DEPARTS_ACCUEIL
            assert res["departs"]["en_depart_total"] == len(ref["en_depart_ids"]), nom
            assert [u["id"] for u in res["departs"]["en_depart"]] == ref["en_depart_ids"], nom
            assert res["departs"]["sortis_recents_total"] == len(ref["sortis_ids"]), nom
            assert [u["id"] for u in res["departs"]["sortis_recents"]] == ref["sortis_ids"], nom

        # Verifie la borne exacte 90j inclus / 91j exclu / sans date exclu dans entite A + A1.
        res_a = tableau_de_bord_accueil(session, portees["entite_a"], Role.informatique.value, aujourd_hui=aujourd_hui)
        mats_sortis = [u["matricule"] for u in res_a["departs"]["sortis_recents"]]
        assert mats_sortis == ["M-A1-SH", "M-A-S90"]
        # En depart trie par date croissante avec sans date en fin.
        mats_dep = [u["matricule"] for u in res_a["departs"]["en_depart"]]
        assert mats_dep == ["M-A-DEP2", "M-A1-DEP", "M-A-DEP1", "M-A-DEP3"]


def test_minimisation_stricte_par_role_et_tri_lecture(engine_memoire):
    aujourd_hui = jour_local()
    with Session(engine_memoire) as session:
        ids = _peupler(session, aujourd_hui)
        scope_a = expand_scope(session, {ids["ea"]})

        res_it = tableau_de_bord_accueil(session, scope_a, Role.informatique.value, aujourd_hui=aujourd_hui)
        assert set(res_it.keys()) == {"utilisateurs", "actifs", "compteurs", "departs"}
        assert set(res_it["compteurs"].keys()) == {"besoins", "retard", "arrivees", "departs", "anomalies"}
        assert res_it["compteurs"]["arrivees"] == 1
        assert res_it["compteurs"]["departs"] == 4
        assert set(res_it["departs"].keys()) == {
            "limite", "en_depart", "en_depart_total", "sortis_recents", "sortis_recents_total", "jours_sortis_recents"
        }
        for item in res_it["departs"]["en_depart"] + res_it["departs"]["sortis_recents"]:
            assert set(item.keys()) == set(CHAMPS_ACCUEIL_DETAIL)

        res_rh = tableau_de_bord_accueil(session, scope_a, Role.rh.value, aujourd_hui=aujourd_hui)
        assert set(res_rh["compteurs"].keys()) == {"arrivees", "departs", "anomalies"}
        assert res_rh["compteurs"]["arrivees"] == 1
        assert res_rh["compteurs"]["departs"] == 4
        assert "besoins" not in res_rh["compteurs"]
        assert "retard" not in res_rh["compteurs"]
        assert set(res_rh["departs"].keys()) == {
            "limite", "en_depart", "en_depart_total", "sortis_recents", "sortis_recents_total", "jours_sortis_recents"
        }
        for item in res_rh["departs"]["en_depart"] + res_rh["departs"]["sortis_recents"]:
            assert set(item.keys()) == set(CHAMPS_ACCUEIL_DETAIL)

        res_lec = tableau_de_bord_accueil(session, scope_a, Role.lecture.value, aujourd_hui=aujourd_hui)
        assert set(res_lec["compteurs"].keys()) == {"besoins", "anomalies"}
        assert "retard" not in res_lec["compteurs"]
        assert "arrivees" not in res_lec["compteurs"]
        assert "departs" not in res_lec["compteurs"]
        assert set(res_lec["departs"].keys()) == {"limite", "en_depart", "en_depart_total"}
        assert "sortis_recents" not in res_lec["departs"]
        assert "sortis_recents_total" not in res_lec["departs"]
        for item in res_lec["departs"]["en_depart"]:
            assert set(item.keys()) == set(CHAMPS_ACCUEIL_LECTURE)
            assert "date_sortie" not in item
        # Tri lecture strictement alphabetique par nom (AaaPremier avant BbbSansDate avant MiddJour avant ZzzDernier).
        assert [u["nom"] for u in res_lec["departs"]["en_depart"]] == [
            "AaaPremier", "BbbSansDate", "MiddJour", "ZzzDernier"
        ]

        # Refus par defaut sur la projection vue_salarie.py.
        u = session.exec(select(User).where(User.matricule == "M-A-DEP1")).one()
        proj_inconnu = salarie_depart_accueil(u, "autre_role")
        assert set(proj_inconnu.keys()) == set(CHAMPS_ACCUEIL_LECTURE)
        assert "date_sortie" not in proj_inconnu


def test_borne_50_lignes_et_totaux_exacts(engine_memoire):
    aujourd_hui = jour_local()
    with Session(engine_memoire) as session:
        ent = Entite(code="ENT-VOL", nom="Volume")
        session.add(ent)
        session.flush()
        # 55 en_depart avec dates croissantes + 55 sortis dans les 90 jours.
        for i in range(55):
            session.add(User(
                nom=f"Dep{55 - i:02d}",
                prenom="Test",
                matricule=f"M-DEP-{i:02d}",
                entite_id=ent.id,
                statut=EmployeeStatus.en_depart,
                date_sortie=aujourd_hui + timedelta(days=i),
            ))
            session.add(User(
                nom=f"Sor{i:02d}",
                prenom="Test",
                matricule=f"M-SOR-{i:02d}",
                entite_id=ent.id,
                statut=EmployeeStatus.sorti,
                date_sortie=aujourd_hui - timedelta(days=i),
            ))
        session.commit()

        res_it = tableau_de_bord_accueil(session, GLOBAL, Role.informatique.value, aujourd_hui=aujourd_hui)
        assert res_it["utilisateurs"] == {"total": 110, "en_depart": 55}
        assert res_it["departs"]["limite"] == 50
        assert len(res_it["departs"]["en_depart"]) == 50
        assert res_it["departs"]["en_depart_total"] == 55
        assert res_it["departs"]["en_depart"][0]["matricule"] == "M-DEP-00"
        assert res_it["departs"]["en_depart"][-1]["matricule"] == "M-DEP-49"
        assert len(res_it["departs"]["sortis_recents"]) == 50
        assert res_it["departs"]["sortis_recents_total"] == 55
        assert res_it["departs"]["sortis_recents"][0]["matricule"] == "M-SOR-00"
        assert res_it["departs"]["sortis_recents"][-1]["matricule"] == "M-SOR-49"

        # Pour lecture, les 50 premiers par ordre alphabetique (Dep01..Dep50).
        res_lec = tableau_de_bord_accueil(session, GLOBAL, Role.lecture.value, aujourd_hui=aujourd_hui)
        assert len(res_lec["departs"]["en_depart"]) == 50
        assert res_lec["departs"]["en_depart_total"] == 55
        assert res_lec["departs"]["en_depart"][0]["nom"] == "Dep01"
        assert res_lec["departs"]["en_depart"][-1]["nom"] == "Dep50"


def test_sql_agregats_et_limites_sans_scan_complet(engine_memoire):
    aujourd_hui = jour_local()
    with Session(engine_memoire) as session:
        ids = _peupler(session, aujourd_hui)
        scope_a = expand_scope(session, {ids["ea"]})

        with capturer_sql(engine_memoire) as sql_it:
            tableau_de_bord_accueil(session, GLOBAL, Role.informatique.value, aujourd_hui=aujourd_hui)
        with capturer_sql(engine_memoire) as sql_rh:
            tableau_de_bord_accueil(session, scope_a, Role.rh.value, aujourd_hui=aujourd_hui)
        with capturer_sql(engine_memoire) as sql_lec:
            tableau_de_bord_accueil(session, scope_a, Role.lecture.value, aujourd_hui=aujourd_hui)

        # IT : 2 GROUP BY (users, assets) + 3 COUNT (besoins, retard, anomalies) + 2 SELECT LIMIT (< 50 -> pas de COUNT sortis)
        # + veille CERT-FR : 1 COUNT des avis a valider et 1 lecture du reglage par sa cle
        # + 1 lecture du reglage des sortis recents + 1 COUNT des fuites fournisseurs a valider.
        assert len(sql_it) == 11, sql_it
        assert sum("group by" in q.lower() for q in sql_it) == 2
        assert sum("limit" in q.lower() for q in sql_it) == 2
        assert all(("count(" in q.lower() or "limit" in q.lower() or 'where settings."key" = ?' in q.lower()) for q in sql_it), sql_it
        # RH : saute besoins et retard -> 5 requetes, plus le reglage des sortis recents.
        assert len(sql_rh) == 6, sql_rh
        # Lecture : saute retard et sortis_recents -> 5 requetes, aucun tri sur date_sortie.
        assert len(sql_lec) == 5, sql_lec
        assert not any("order by" in q.lower() and "date_sortie" in q.lower().split("order by", 1)[1] for q in sql_lec), sql_lec


def test_fuseau_utilise_jour_local_sans_parametre(engine_memoire, monkeypatch):
    """Sans aujourd_hui/today explicite, tableau_de_bord_accueil, lister_departs_accueil et compter_anomalies utilisent jour_local()."""
    from app import accueil_service, revue_acces

    # Simule 23h30 UTC le 2026-06-15 avec KIKAN_TIMEZONE=Europe/Paris (= 01h30 le 2026-06-16 en heure locale).
    monkeypatch.setenv("KIKAN_TIMEZONE", "Europe/Paris")
    instant_utc = datetime(2026, 6, 15, 23, 30, 0)
    jour_utc = instant_utc.date()
    jour_paris = jour_local(instant_utc)
    assert jour_paris == date(2026, 6, 16)
    monkeypatch.setattr(accueil_service, "jour_local", lambda: jour_local(instant_utc))
    monkeypatch.setattr(revue_acces, "jour_local", lambda: jour_local(instant_utc))

    with Session(engine_memoire) as session:
        ent = Entite(code="ENT-TZ", nom="Fuseau")
        session.add(ent)
        session.flush()
        app_on = Application(nom="AppTZ", actif=True)
        session.add(app_on)
        session.flush()
        # Date de sortie == jour_utc : pas depassee en UTC, mais strictement < jour_paris -> anomalie en heure locale.
        u_dep = User(
            nom="FuseauDep", prenom="Alice", matricule="M-TZ-1", entite_id=ent.id,
            statut=EmployeeStatus.en_depart, date_sortie=jour_utc,
        )
        # Sorti il y a 90 jours par rapport a jour_utc (= 91 jours par rapport a jour_paris -> hors fenetre 90j locale).
        u_sorti_91_local = User(
            nom="FuseauVieux", prenom="Bob", matricule="M-TZ-2", entite_id=ent.id,
            statut=EmployeeStatus.sorti, date_sortie=jour_utc - timedelta(days=JOURS_SORTIS_RECENTS),
        )
        # Sorti il y a 90 jours par rapport a jour_paris -> inclus.
        u_sorti_90_local = User(
            nom="FuseauRecent", prenom="Claire", matricule="M-TZ-3", entite_id=ent.id,
            statut=EmployeeStatus.sorti, date_sortie=jour_paris - timedelta(days=JOURS_SORTIS_RECENTS),
        )
        session.add_all([u_dep, u_sorti_91_local, u_sorti_90_local])
        session.flush()
        session.add(UserApplication(user_id=u_dep.id, application_id=app_on.id, acces=True))
        # Materiel a echeance == jour_utc : en retard a jour_paris (jour_utc < jour_paris), pas en UTC.
        session.add(Asset(marque="TZ", statut=AssetStatus.affecte, entite_id=ent.id, echeance_renouvellement=jour_utc))
        session.commit()

        assert compter_anomalies(session, GLOBAL) == 1
        dep_direct = lister_departs_accueil(session, GLOBAL, Role.informatique.value, total_en_depart=1)
        assert [u["matricule"] for u in dep_direct["sortis_recents"]] == ["M-TZ-3"]
        assert dep_direct["sortis_recents_total"] == 1
        res = tableau_de_bord_accueil(session, GLOBAL, Role.informatique.value)
        assert res["compteurs"]["anomalies"] == 1
        assert res["compteurs"]["retard"] == 1
        assert [u["matricule"] for u in res["departs"]["sortis_recents"]] == ["M-TZ-3"]
        assert res["departs"]["sortis_recents_total"] == 1


def test_sortis_recents_inclut_date_sortie_future_sans_borne_haute(engine_memoire):
    """Parite volontaire avec l'ancien filtre JS : date_sortie >= seuil sans borne haute.
    Un salarie deja passe au statut 'sorti' avec une date_sortie future reste affiche dans sortis_recents."""
    aujourd_hui = date(2026, 6, 15)
    with Session(engine_memoire) as session:
        ent = Entite(code="ENT-FUT", nom="Futur")
        session.add(ent)
        session.flush()
        session.add_all([
            User(nom="Futur", prenom="Alice", matricule="M-FUT-1", entite_id=ent.id,
                 statut=EmployeeStatus.sorti, date_sortie=aujourd_hui + timedelta(days=10)),
            User(nom="Hier", prenom="Bob", matricule="M-FUT-2", entite_id=ent.id,
                 statut=EmployeeStatus.sorti, date_sortie=aujourd_hui - timedelta(days=1)),
        ])
        session.commit()
        res = tableau_de_bord_accueil(session, GLOBAL, Role.informatique.value, aujourd_hui=aujourd_hui)
        assert [u["matricule"] for u in res["departs"]["sortis_recents"]] == ["M-FUT-1", "M-FUT-2"]
        assert res["departs"]["sortis_recents_total"] == 2


def test_tri_noms_accentues_ordre_alphabetique_francais(engine_memoire):
    """Ordre attendu ecrit en dur (sans reference circulaire) : Eloise < Emile < Eve < Zachary < Zoe."""
    with Session(engine_memoire) as session:
        ent = Entite(code="ENT-ACC", nom="Accents")
        session.add(ent)
        session.flush()
        demain = jour_local() + timedelta(days=1)
        session.add_all([
            User(nom="\u00c9mile", prenom="Paul", matricule="M-ACC-1", entite_id=ent.id,
                 statut=EmployeeStatus.en_depart, date_sortie=demain),
            User(nom="Zo\u00e9", prenom="Alice", matricule="M-ACC-2", entite_id=ent.id,
                 statut=EmployeeStatus.en_depart, date_sortie=demain),
            User(nom="\u00c9lo\u00efse", prenom="Claire", matricule="M-ACC-3", entite_id=ent.id,
                 statut=EmployeeStatus.en_depart, date_sortie=demain),
            User(nom="Zachary", prenom="Leo", matricule="M-ACC-4", entite_id=ent.id,
                 statut=EmployeeStatus.en_depart, date_sortie=demain),
            User(nom="Eve", prenom="Nora", matricule="M-ACC-5", entite_id=ent.id,
                 statut=EmployeeStatus.en_depart, date_sortie=demain),
        ])
        session.commit()
        attendu = ["\u00c9lo\u00efse", "\u00c9mile", "Eve", "Zachary", "Zo\u00e9"]
        res_lec = tableau_de_bord_accueil(session, GLOBAL, Role.lecture.value)
        assert [u["nom"] for u in res_lec["departs"]["en_depart"]] == attendu
        res_it = tableau_de_bord_accueil(session, GLOBAL, Role.informatique.value)
        assert [u["nom"] for u in res_it["departs"]["en_depart"]] == attendu


def test_parite_multi_portees_a_23h30_utc(engine_memoire, monkeypatch):
    """Non-regression issue #489 : entre 23h et minuit UTC, jour UTC != jour Europe/Paris."""
    import sys
    from app import docname

    instant_utc = datetime(2026, 12, 7, 23, 30, 0)
    monkeypatch.setenv("KIKAN_TIMEZONE", "Europe/Paris")

    class _HorlogeUtc(datetime):
        @classmethod
        def utcnow(cls):
            return instant_utc

    class _DateUtc(date):
        @classmethod
        def today(cls):
            return instant_utc.date()

    monkeypatch.setattr(docname, "datetime", _HorlogeUtc)
    monkeypatch.setattr(sys.modules[__name__], "date", _DateUtc)
    assert date.today() == date(2026, 12, 7)
    assert jour_local() == date(2026, 12, 8)
    test_parite_multi_portees_et_limites_90_jours(engine_memoire)


def test_champs_accueil_inclus_dans_projections_vue_salarie():
    """Garde-fou : les projections de GET /accueil restent des sous-ensembles des vues /users."""
    assert set(CHAMPS_ACCUEIL_LECTURE) <= set(CHAMPS_LECTURE)
    assert set(CHAMPS_ACCUEIL_DETAIL) <= set(CHAMPS_LISTE)
    assert "date_sortie" not in CHAMPS_ACCUEIL_LECTURE
    assert set(CHAMPS_ACCUEIL_DETAIL) - set(CHAMPS_ACCUEIL_LECTURE) == {"date_sortie"}


def test_garde_role_refuse_role_hors_liste_en_404():
    """require_roles_or_404 refuse en 404 tout role hors ROLES_ACCUEIL (le demandeur recoit 404 en amont via ALLOWED_FOR_DEMANDEUR, journalise)."""
    garde = require_roles_or_404(*accueil_router.ROLES_ACCUEIL)
    for role_ok in (Role.informatique, Role.rh, Role.lecture):
        acc = Account(username="u_" + role_ok.value, role=role_ok, hashed_password="x")
        assert garde(acc) is acc
    acc_hors_liste = Account(username="u_hors_liste", role=Role.demandeur, hashed_password="x")
    with pytest.raises(HTTPException) as exc:
        garde(acc_hors_liste)
    assert exc.value.status_code == 404
