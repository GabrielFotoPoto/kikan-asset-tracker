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

"""Retrait direct d'un acces en anomalie depuis l'onglet Anomalies (issue #558) : reserve a informatique, reutilise
RevueLigne.retrait / GET,POST /revues/retraits* sans les dupliquer."""
import os
import secrets

os.environ.setdefault("KIKAN_SECRET_KEY", secrets.token_urlsafe(48))

import pytest
from fastapi import HTTPException
from sqlmodel import Session, SQLModel, create_engine, select

from app import revue_acces
from app.models import Account, Application, Entite, EmployeeStatus, RevueAcces, RevueLigne, Role, User, UserApplication
from app.scope import GLOBAL, Scope


@pytest.fixture
def engine_memoire():
    eng = create_engine("sqlite:///:memory:")
    SQLModel.metadata.create_all(eng)
    return eng


def _peupler(session: Session) -> dict:
    ent = Entite(code="ENT-X", nom="Filiale X")
    ent_y = Entite(code="ENT-Y", nom="Filiale Y")
    session.add_all([ent, ent_y])
    session.flush()
    app_erp = Application(nom="ERP")
    app_rh = Application(nom="Suite RH")
    u_sorti = User(matricule="DEMO-0231", nom="Lenoir", prenom="Camille", entite_id=ent.id, statut=EmployeeStatus.sorti)
    u_actif = User(matricule="DEMO-0097", nom="Castex", prenom="Julien", entite_id=ent.id, statut=EmployeeStatus.actif)
    u_sorti_y = User(matricule="DEMO-0310", nom="Petit", prenom="Alix", entite_id=ent_y.id, statut=EmployeeStatus.sorti)
    session.add_all([app_erp, app_rh, u_sorti, u_actif, u_sorti_y])
    session.flush()
    ua_anomalie = UserApplication(user_id=u_sorti.id, application_id=app_erp.id, acces=True)
    ua_deja_retire = UserApplication(user_id=u_sorti.id, application_id=app_rh.id, acces=False)
    ua_sans_anomalie = UserApplication(user_id=u_actif.id, application_id=app_erp.id, acces=True)
    ua_anomalie_y = UserApplication(user_id=u_sorti_y.id, application_id=app_erp.id, acces=True)
    session.add_all([ua_anomalie, ua_deja_retire, ua_sans_anomalie, ua_anomalie_y])
    session.commit()
    return {"ua_anomalie": ua_anomalie.id, "ua_deja_retire": ua_deja_retire.id, "user_sorti": u_sorti.id,
            "ua_sans_anomalie": ua_sans_anomalie.id, "ua_anomalie_y": ua_anomalie_y.id,
            "entite_x": ent.id, "entite_y": ent_y.id}


def test_retrait_unitaire_passe_acces_a_non_et_cree_une_tache_de_retrait(engine_memoire):
    with Session(engine_memoire) as session:
        ids = _peupler(session)
        account = Account(username="it_test", hashed_password="x", role=Role.informatique, actif=True)
        rapport = revue_acces.retirer_anomalies(session, account, [ids["ua_anomalie"]])
        assert rapport == {"retires": [ids["ua_anomalie"]], "refuses": []}
        ua = session.get(UserApplication, ids["ua_anomalie"])
        assert ua.acces is False
        retraits = revue_acces.retraits(session)
        assert len(retraits) == 1 and retraits[0]["matricule"] == "DEMO-0231" and retraits[0]["application"] == "ERP"


RAISON_DEJA_RETIRE = "acc" + chr(0xe8) + "s d" + chr(0xe9) + "j" + chr(0xe0) + " retir" + chr(0xe9)
RAISON_SANS_ANOMALIE = "acc" + chr(0xe8) + "s actif sans anomalie"


def test_lot_mixte_rapport_par_ligne_sans_tout_ou_rien(engine_memoire):
    with Session(engine_memoire) as session:
        ids = _peupler(session)
        account = Account(username="it_test", hashed_password="x", role=Role.informatique, actif=True)
        rapport = revue_acces.retirer_anomalies(session, account, [ids["ua_anomalie"], ids["ua_deja_retire"]])
        assert rapport["retires"] == [ids["ua_anomalie"]]
        assert rapport["refuses"] == [{"acces_id": ids["ua_deja_retire"], "raison": RAISON_DEJA_RETIRE}]
        # L'acces deja retire n'est pas touche une seconde fois (pas de nouvelle ligne de retrait pour lui).
        lignes = session.exec(select(RevueLigne).where(RevueLigne.user_application_id == ids["ua_deja_retire"])).all()
        assert lignes == []


def test_identifiant_inconnu_refuse_tout_le_lot_404(engine_memoire):
    with Session(engine_memoire) as session:
        ids = _peupler(session)
        account = Account(username="it_test", hashed_password="x", role=Role.informatique, actif=True)
        with pytest.raises(HTTPException) as exc:
            revue_acces.retirer_anomalies(session, account, [ids["ua_anomalie"], 999_999])
        assert exc.value.status_code == 404
        # Rien n'a ete ecrit : le lot entier est refuse, y compris la ligne valide.
        assert session.get(UserApplication, ids["ua_anomalie"]).acces is True
        assert session.exec(select(RevueAcces)).all() == []


def test_audit_sans_matricule_ni_nom(engine_memoire, monkeypatch):
    traces = []
    monkeypatch.setattr(revue_acces, "sceller", lambda _s, entrees, **_k: traces.extend(entrees))
    with Session(engine_memoire) as session:
        ids = _peupler(session)
        account = Account(username="it_test", hashed_password="x", role=Role.informatique, actif=True)
        revue_acces.retirer_anomalies(session, account, [ids["ua_anomalie"]])
    assert [t["action"] for t in traces].count("revue_retrait_anomalie") == 1
    texte = " ".join(str(v) for t in traces for v in t.values())
    assert "DEMO-0231" not in texte and "Lenoir" not in texte and "Camille" not in texte


def test_audit_ecrit_dans_la_meme_transaction_que_le_retrait(engine_memoire, monkeypatch):
    """La trace et l'ecriture reussissent ou echouent ensemble (BLOQUANT revue : audit atomique avec le retrait)."""
    appels = []
    vrai_commit = Session.commit

    def _commit_qui_echoue_la_premiere_fois(self):
        appels.append(1)
        if len(appels) == 1:
            raise RuntimeError("panne simulee avant la validation")
        return vrai_commit(self)

    with Session(engine_memoire) as session:
        ids = _peupler(session)
        account = Account(username="it_test", hashed_password="x", role=Role.informatique, actif=True)
        monkeypatch.setattr(Session, "commit", _commit_qui_echoue_la_premiere_fois)
        with pytest.raises(RuntimeError):
            revue_acces.retirer_anomalies(session, account, [ids["ua_anomalie"]])
        session.rollback()
    with Session(engine_memoire) as session:
        # Rien n'a ete ecrit (ni l'acces, ni la revue support, ni la trace) : le commit a bien echoue avant validation.
        assert session.get(UserApplication, ids["ua_anomalie"]).acces is True
        assert session.exec(select(RevueAcces)).all() == []


def test_retrait_reutilise_le_mecanisme_retraits_existant(engine_memoire):
    """Les lignes creees sont lues par GET /revues/retraits et confirmables par POST /revues/retraits/confirmer,
    sans aucune modification de ces fonctions existantes."""
    with Session(engine_memoire) as session:
        ids = _peupler(session)
        account = Account(username="it_test", hashed_password="x", role=Role.informatique, actif=True)
        revue_acces.retirer_anomalies(session, account, [ids["ua_anomalie"]])
        ligne_id = revue_acces.retraits(session)[0]["id"]
        confirmes = revue_acces.confirmer_retraits(session, account, [ligne_id])
        assert confirmes == 1
        assert revue_acces.retraits(session) == []


def test_retrait_unitaire_hors_perimetre_refuse_en_404(engine_memoire):
    """Un jeton/compte limite a l'entite Y ne peut pas retirer un acces de l'entite X (BLOQUANT 1)."""
    with Session(engine_memoire) as session:
        ids = _peupler(session)
        account = Account(username="it_test", hashed_password="x", role=Role.informatique, actif=True)
        portee_y = Scope(False, frozenset({ids["entite_y"]}))
        with pytest.raises(HTTPException) as exc:
            revue_acces.retirer_anomalies(session, account, [ids["ua_anomalie"]], portee_y)
        assert exc.value.status_code == 404
        assert session.get(UserApplication, ids["ua_anomalie"]).acces is True


def test_lot_inter_entites_hors_perimetre_refuse_tout_le_lot(engine_memoire):
    """Un lot melangeant un acces dans la portee (X) et un acces hors portee (Y) est refuse en entier, comme un
    identifiant inconnu (meme 404 neutre, convention suppression-lot) : aucune fuite de l'existence hors perimetre."""
    with Session(engine_memoire) as session:
        ids = _peupler(session)
        account = Account(username="it_test", hashed_password="x", role=Role.informatique, actif=True)
        portee_x = Scope(False, frozenset({ids["entite_x"]}))
        with pytest.raises(HTTPException) as exc:
            revue_acces.retirer_anomalies(session, account, [ids["ua_anomalie"], ids["ua_anomalie_y"]], portee_x)
        assert exc.value.status_code == 404
        assert session.get(UserApplication, ids["ua_anomalie"]).acces is True
        assert session.get(UserApplication, ids["ua_anomalie_y"]).acces is True
        assert session.exec(select(RevueAcces)).all() == []


def test_retrait_dans_le_perimetre_autorise(engine_memoire):
    """Une portee limitee a la bonne entite retire normalement (pas de regression pour l'usage habituel)."""
    with Session(engine_memoire) as session:
        ids = _peupler(session)
        account = Account(username="it_test", hashed_password="x", role=Role.informatique, actif=True)
        portee_x = Scope(False, frozenset({ids["entite_x"]}))
        rapport = revue_acces.retirer_anomalies(session, account, [ids["ua_anomalie"]], portee_x)
        assert rapport == {"retires": [ids["ua_anomalie"]], "refuses": []}


def test_acces_actif_sans_anomalie_est_refuse(engine_memoire):
    """BLOQUANT 2 (integrite) : un acces actif qui n'est pas en anomalie n'est jamais retire, meme demande explicitement."""
    with Session(engine_memoire) as session:
        ids = _peupler(session)
        account = Account(username="it_test", hashed_password="x", role=Role.informatique, actif=True)
        rapport = revue_acces.retirer_anomalies(session, account, [ids["ua_sans_anomalie"]])
        assert rapport["retires"] == []
        assert rapport["refuses"] == [{"acces_id": ids["ua_sans_anomalie"], "raison": RAISON_SANS_ANOMALIE}]
        assert session.get(UserApplication, ids["ua_sans_anomalie"]).acces is True
        assert session.exec(select(RevueAcces)).all() == []


def test_double_retrait_simultane_ne_cree_pas_deux_taches(engine_memoire):
    """BLOQUANT 2 (integrite) : deux retraits concurrents du meme acces ne creent jamais deux taches 'a_faire' (rejeu
    apres le premier commit : le second trouve l'acces deja retire et le refuse, sans nouvelle RevueLigne)."""
    with Session(engine_memoire) as session:
        ids = _peupler(session)
        account = Account(username="it_test", hashed_password="x", role=Role.informatique, actif=True)
        rapport1 = revue_acces.retirer_anomalies(session, account, [ids["ua_anomalie"]])
        assert rapport1["retires"] == [ids["ua_anomalie"]]
    with Session(engine_memoire) as session:
        account = Account(username="it_test", hashed_password="x", role=Role.informatique, actif=True)
        rapport2 = revue_acces.retirer_anomalies(session, account, [ids["ua_anomalie"]])
        assert rapport2["retires"] == []
        assert rapport2["refuses"] == [{"acces_id": ids["ua_anomalie"], "raison": RAISON_DEJA_RETIRE}]
        lignes = session.exec(select(RevueLigne).where(RevueLigne.user_application_id == ids["ua_anomalie"])).all()
        assert len(lignes) == 1


def test_revue_support_sans_entite_ne_repousse_pas_lecheance_periodique(engine_memoire):
    """Pour un salarie sans entite, le perimetre de la revue "support" du retrait direct n'est jamais une liste
    d'entites vide (sinon pris pour "toutes les entites" par revue_periode.est_complete) : elle ne doit jamais etre
    comptee comme une campagne complete qui repousserait l'echeance periodique a tort."""
    with Session(engine_memoire) as session:
        app_erp = Application(nom="ERP sans entite")
        u_sans_entite = User(matricule="DEMO-0450", nom="Sans", prenom="Entite", entite_id=None,
                             statut=EmployeeStatus.sorti)
        session.add_all([app_erp, u_sans_entite])
        session.flush()
        ua = UserApplication(user_id=u_sans_entite.id, application_id=app_erp.id, acces=True)
        session.add(ua)
        session.commit()
        account = Account(username="it_test", hashed_password="x", role=Role.informatique, actif=True)
        revue_acces.retirer_anomalies(session, account, [ua.id])
        assert revue_acces.derniere_complete(session) is None
        revue = revue_acces.cloturees(session)[0]
        assert revue.perimetre["entites"] == [revue_acces.ENTITE_HORS_PERIMETRE_SUPPORT]


def test_perimetre_public_retire_la_sentinelle_hors_perimetre_support():
    """Revue PR #571 : la sentinelle technique ne doit jamais s'afficher a l'ecran ni dans l'API (jamais "#-1" comme
    entite). revue_periode.est_complete, lui, continue de lire le perimetre BRUT (non filtre)."""
    sentinelle = revue_acces.ENTITE_HORS_PERIMETRE_SUPPORT
    perimetre = {"entites": [sentinelle], "applications": [7]}
    # Liste vide = "toutes les entites" pour un lecteur : le drapeau sans_entite dit que ce n'est pas le cas.
    assert revue_acces.perimetre_public(perimetre) == {"entites": [], "applications": [7], "sans_entite": True}
    perimetre_normal = {"entites": [3, 5], "applications": []}
    assert revue_acces.perimetre_public(perimetre_normal) == {"entites": [3, 5], "applications": [], "sans_entite": False}
    assert revue_acces.perimetre_public(None) is None
    assert revue_acces.perimetre_public({}) == {}


def test_perimetre_libelle_n_affiche_jamais_la_sentinelle():
    """Revue PR #571 : la carte d'une revue "support" (retrait direct depuis Anomalies, salaries sans entite) ne montre
    jamais "#-1" comme entite, ni "toutes entites" (REGRESSION, revue PR #571) : elle ne touche aucune entite."""
    from app.routers.revues import _perimetre_libelle

    sentinelle = revue_acces.ENTITE_HORS_PERIMETRE_SUPPORT
    perimetre = {"entites": [sentinelle], "applications": []}
    libelle = _perimetre_libelle(perimetre, complete=False, entites={}, applications={})
    assert f"#{sentinelle}" not in libelle
    assert libelle == "toutes applications, salari" + chr(0xe9) + "s sans entit" + chr(0xe9)
    assert _perimetre_libelle({"entites": [], "applications": []}, complete=False, entites={}, applications={}) == (
        "toutes applications, toutes entit" + chr(0xe9) + "s")


def test_perimetre_revue_out_expose_sans_entite():
    """/v1 : le drapeau est un champ additif du schema (defaut False), pas une entite fictive."""
    from app.audit_revues_api import PerimetreRevueOut

    lu = PerimetreRevueOut(**revue_acces.perimetre_public({"entites": [revue_acces.ENTITE_HORS_PERIMETRE_SUPPORT],
                                                              "applications": [7]}))
    assert lu.entites == [] and lu.sans_entite is True
    assert PerimetreRevueOut().sans_entite is False
