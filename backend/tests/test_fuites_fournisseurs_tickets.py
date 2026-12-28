# Kikan - suivi des actifs et remise de materiel signee
# Copyright (C) 2026 Gabriel Chollet
# Developpe avec l'assistance d'une IA (Gemini).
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
"""Essais unitaires TDD du lot FB.3 : creation de ticket depuis une proposition de fuite
et liste a cocher des 5 actions.

SQLite memoire, donnees fictives ZZ-TEST-*, aucun appel reseau. ASCII strict.
"""
from datetime import datetime, timedelta
import os
import secrets

os.environ.setdefault("KIKAN_SECRET_KEY", secrets.token_urlsafe(48))
os.environ.setdefault("KIKAN_ENV", "development")

from types import SimpleNamespace

from fastapi import BackgroundTasks, HTTPException, Response  # noqa: E402
from pydantic import ValidationError  # noqa: E402
import pytest  # noqa: E402
from sqlalchemy import event  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402
from sqlmodel import Session, SQLModel, create_engine, select  # noqa: E402

from app import (  # noqa: E402
    fuites_fournisseurs_service as veille_service,
    fuites_fournisseurs_tickets as ticket_service,
    tickets as tickets_svc,
)
from app.audit import JournalOccupe  # noqa: E402
from app.auth import hash_password  # noqa: E402
from app.routers import fuites_fournisseurs as fuites_router, tickets as tickets_router  # noqa: E402
from app.models import (  # noqa: E402
    Account,
    AuditLog,
    Entite,
    FuiteProposition,
    FuiteTicketAction,
    Role,
    Ticket,
    TicketNature,
    TicketSecurityDetail,
    User,
)


NOW = datetime(2026, 12, 28, 10, 0, 0)
CODES_ATTENDUS = (
    "contacter_fournisseur",
    "verifier_donnees",
    "renouveler_acces",
    "prevenir_hameconnage",
    "saisir_dpo",
)


@pytest.fixture()
def session_memoire():
    moteur = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)

    @event.listens_for(moteur, "connect")
    def _activer_fk(dbapi_conn, _record):
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA foreign_keys=ON")
        cur.close()

    SQLModel.metadata.create_all(moteur)
    with Session(moteur) as session:
        session.add(TicketNature(code="autre", libelle="Autre", signale_securite=False, suivi_correctif=False, actif=True, ordre=80))
        session.add(TicketNature(code="correctif_securite", libelle="Correctif", signale_securite=False, suivi_correctif=True, actif=True, ordre=90))
        session.commit()
        yield session


def _creer_compte(
    session: Session,
    username: str,
    role: Role = Role.informatique,
    *,
    email: str | None = None,
    nom_affiche: str | None = None,
    user_id: int | None = None,
) -> Account:
    compte = Account(
        username=username,
        hashed_password=hash_password("Sec-Test-Passw0rd-2026!"),
        role=role,
        actif=True,
        email=email,
        nom_affiche=nom_affiche,
        portee_globale=True,
        user_id=user_id,
    )
    session.add(compte)
    session.commit()
    session.refresh(compte)
    return compte


def _fausse_requete():
    return SimpleNamespace(headers={}, client=SimpleNamespace(host="127.0.0.1"))


def _creer_proposition(
    session: Session,
    empreinte: str = "emp-zz-test-1",
    *,
    titre: str = "LogiPaie ZZ-TEST - incident annonce",
    niveau: str = "credible",
    confirme: bool = False,
    publie_le: datetime = NOW,
    lu_le: datetime = NOW,
    fournisseur_touche: str = "LogiPaie ZZ-TEST",
    lien: str | None = "https://frenchbreaches.com/zz-test-logipaie",
    statut: str = "a_valider",
    traite_le: datetime | None = None,
) -> FuiteProposition:
    prop = FuiteProposition(
        empreinte=empreinte,
        titre=titre,
        niveau=niveau,
        confirme=confirme,
        publie_le=publie_le,
        lu_le=lu_le,
        fournisseur_touche=fournisseur_touche,
        lien=lien,
        statut=statut,
        traite_le=traite_le,
    )
    session.add(prop)
    session.commit()
    session.refresh(prop)
    return prop


# --- Creation de ticket depuis proposition ---

def test_creer_ticket_non_confirme_contenu_niveau_et_5_actions(session_memoire: Session):
    it = _creer_compte(session_memoire, "zz-test-it", email="it@exemple.test")
    prop = _creer_proposition(session_memoire, niveau="credible", confirme=False)

    ticket, deja_cree = ticket_service.creer_ticket_depuis_proposition(
        session_memoire,
        prop.id,
        it,
        titre="Titre personnalise ZZ-TEST",
        entite_id=None,
        criticite="moyenne",
        ip="127.0.0.1",
    )
    session_memoire.commit()
    session_memoire.refresh(ticket)
    session_memoire.refresh(prop)

    assert deja_cree is False
    assert ticket.id is not None
    assert ticket.niveau_securite == "signale"
    assert ticket.user_id is None
    assert ticket.entite_id is None
    assert ticket.canal == "it"
    assert ticket.criticite == "moyenne"
    assert ticket.titre == "Titre personnalise ZZ-TEST"
    desc = ticket.description or ""
    assert "LogiPaie ZZ-TEST - incident annonce" in desc
    assert "Revendication, non confirm" in desc
    assert "LogiPaie ZZ-TEST" in desc
    assert "28/12/2026" in desc
    assert "https://frenchbreaches.com/zz-test-logipaie" in desc

    sec = session_memoire.get(TicketSecurityDetail, ticket.id)
    assert sec is not None
    assert sec.signale_par == "informatique"

    assert prop.statut == "ticket_cree"
    assert prop.ticket_id == ticket.id
    assert prop.traite_par_account_id == it.id
    assert prop.traite_le is not None

    actions = ticket_service.lister_actions_ticket(session_memoire, ticket.id)
    assert [a["code"] for a in actions] == list(CODES_ATTENDUS)
    assert all(a["fait"] is False and a["fait_le"] is None and a["fait_par"] is None for a in actions)


def test_creer_ticket_confirme_entite_active_et_criticite(session_memoire: Session):
    it = _creer_compte(session_memoire, "zz-test-it-conf")
    ent = Entite(code="ZZ-TEST-ENT-ACT", nom="Entite Active ZZ-TEST", actif=True)
    session_memoire.add(ent)
    session_memoire.commit()
    session_memoire.refresh(ent)

    prop = _creer_proposition(
        session_memoire,
        empreinte="emp-zz-conf",
        titre="Alpha ZZ-TEST - fuite confirmee",
        niveau="confirmed",
        confirme=True,
        fournisseur_touche="Alpha ZZ-TEST",
    )

    ticket, deja_cree = ticket_service.creer_ticket_depuis_proposition(
        session_memoire,
        prop.id,
        it,
        titre="Suivi fuite Alpha ZZ-TEST",
        entite_id=ent.id,
        criticite="haute",
        ip="127.0.0.1",
    )
    session_memoire.commit()

    assert deja_cree is False
    assert ticket.niveau_securite == "signale"
    assert ticket.criticite == "haute"
    assert ticket.entite_id == ent.id
    assert ticket.titre == "Suivi fuite Alpha ZZ-TEST"
    assert "Alpha ZZ-TEST - fuite confirmee" in (ticket.description or "")
    assert "Alpha ZZ-TEST" in (ticket.description or "")


def test_creer_ticket_entite_inconnue_ou_inactive_404(session_memoire: Session):
    it = _creer_compte(session_memoire, "zz-test-it-ent")
    ent_inact = Entite(code="ZZ-TEST-ENT-INACT", nom="Entite Inactive ZZ-TEST", actif=False)
    session_memoire.add(ent_inact)
    session_memoire.commit()
    session_memoire.refresh(ent_inact)
    prop = _creer_proposition(session_memoire, empreinte="emp-zz-ent")

    with pytest.raises(HTTPException) as exc_inc:
        ticket_service.creer_ticket_depuis_proposition(
            session_memoire, prop.id, it, titre="Test ZZ-TEST", entite_id=999999, criticite="faible"
        )
    assert exc_inc.value.status_code == 404
    session_memoire.rollback()

    with pytest.raises(HTTPException) as exc_inact:
        ticket_service.creer_ticket_depuis_proposition(
            session_memoire, prop.id, it, titre="Test ZZ-TEST", entite_id=ent_inact.id, criticite="faible"
        )
    assert exc_inact.value.status_code == 404
    session_memoire.rollback()

    session_memoire.refresh(prop)
    assert prop.statut == "a_valider"
    assert prop.ticket_id is None


def test_validation_corps_post_ticket_extra_forbid_et_criticites():
    for crit in tickets_svc.CRITICITES:
        obj = fuites_router.TicketPropositionIn(titre="Incident ZZ-TEST", entite_id=None, criticite=crit)
        assert obj.criticite == crit

    with pytest.raises(ValidationError):
        fuites_router.TicketPropositionIn(titre="Incident ZZ-TEST", entite_id=None, criticite="basse")

    with pytest.raises(ValidationError):
        fuites_router.TicketPropositionIn(titre="", entite_id=None, criticite="moyenne")

    with pytest.raises(ValidationError):
        fuites_router.TicketPropositionIn(titre="x" * 201, entite_id=None, criticite="moyenne")

    with pytest.raises(ValidationError):
        fuites_router.TicketPropositionIn(titre="Incident ZZ-TEST", entite_id=None, criticite="moyenne", champ_inconnu=1)


def test_validation_titre_espaces_retours_ligne_et_vide_422():
    obj = fuites_router.TicketPropositionIn(
        titre="  Alerte\n\t  fournisseur   ZZ-TEST  ", entite_id=None, criticite="moyenne"
    )
    assert obj.titre == "Alerte fournisseur ZZ-TEST"

    with pytest.raises(ValidationError):
        fuites_router.TicketPropositionIn(titre=" \n\t ", entite_id=None, criticite="moyenne")


def test_second_appel_post_ticket_anonymise_409(session_memoire: Session):
    it = _creer_compte(session_memoire, "zz-test-it-anon-409")
    prop = _creer_proposition(session_memoire, empreinte="emp-zz-anon-409")
    ticket, _ = ticket_service.creer_ticket_depuis_proposition(
        session_memoire, prop.id, it, titre="Ticket anon ZZ-TEST", entite_id=None, criticite="haute"
    )
    session_memoire.commit()

    assert tickets_svc.anonymiser_ticket(session_memoire, ticket, now=NOW) is True
    session_memoire.commit()

    with pytest.raises(HTTPException) as exc:
        ticket_service.creer_ticket_depuis_proposition(
            session_memoire, prop.id, it, titre="Second clic ZZ-TEST", entite_id=None, criticite="moyenne"
        )
    assert exc.value.status_code == 409
    assert exc.value.detail == "Le ticket associ\u00e9 \u00e0 cette proposition n'existe plus"


def test_put_action_dun_autre_ticket_404_et_inchangee(session_memoire: Session):
    it = _creer_compte(session_memoire, "zz-test-it-cross")
    prop1 = _creer_proposition(session_memoire, empreinte="emp-zz-cross-1")
    prop2 = _creer_proposition(session_memoire, empreinte="emp-zz-cross-2")
    t1, _ = ticket_service.creer_ticket_depuis_proposition(
        session_memoire, prop1.id, it, titre="Ticket 1 ZZ-TEST", entite_id=None, criticite="moyenne"
    )
    t2, _ = ticket_service.creer_ticket_depuis_proposition(
        session_memoire, prop2.id, it, titre="Ticket 2 ZZ-TEST", entite_id=None, criticite="moyenne"
    )
    session_memoire.commit()

    actions_t2 = ticket_service.lister_actions_ticket(session_memoire, t2.id)
    a2_id = actions_t2[0]["id"]

    with pytest.raises(HTTPException) as exc:
        ticket_service.mettre_a_jour_action(session_memoire, t1.id, a2_id, True, it)
    assert exc.value.status_code == 404
    session_memoire.rollback()

    actions_t2_apres = ticket_service.lister_actions_ticket(session_memoire, t2.id)
    assert actions_t2_apres[0]["fait"] is False
    assert actions_t2_apres[0]["fait_le"] is None
    assert actions_t2_apres[0]["fait_par"] is None


def test_put_action_ticket_clos_ou_annule_refuse_409_et_get_autorise(session_memoire: Session):
    it = _creer_compte(session_memoire, "zz-test-it-clos")
    msg_attendu = "Un ticket ferm\u00e9 ou annul\u00e9 ne peut plus \u00eatre modifi\u00e9"

    for idx, statut_final in enumerate(("ferme", "annule"), start=1):
        prop = _creer_proposition(session_memoire, empreinte=f"emp-zz-clos-{idx}")
        ticket, _ = ticket_service.creer_ticket_depuis_proposition(
            session_memoire, prop.id, it, titre=f"Ticket {statut_final} ZZ-TEST", entite_id=None, criticite="moyenne"
        )
        session_memoire.commit()

        actions = ticket_service.lister_actions_ticket(session_memoire, ticket.id)
        a0_id = actions[0]["id"]
        a1_id = actions[1]["id"]
        ticket_service.mettre_a_jour_action(session_memoire, ticket.id, a0_id, True, it)
        ticket.statut = statut_final
        session_memoire.add(ticket)
        session_memoire.commit()

        # GET reste autorise sur un ticket clos ou annule
        actions_apres = ticket_service.lister_actions_ticket(session_memoire, ticket.id)
        assert len(actions_apres) == 5
        assert actions_apres[0]["fait"] is True
        assert actions_apres[1]["fait"] is False

        # Cocher ou decocher -> 409 avec le meme message que tickets.modifier_ticket
        for action_id, nouvelle_val in ((a1_id, True), (a0_id, False)):
            with pytest.raises(HTTPException) as exc:
                ticket_service.mettre_a_jour_action(session_memoire, ticket.id, action_id, nouvelle_val, it)
            assert exc.value.status_code == 409
            assert exc.value.detail == msg_attendu
            session_memoire.rollback()

        actions_verif = ticket_service.lister_actions_ticket(session_memoire, ticket.id)
        assert actions_verif[0]["fait"] is True
        assert actions_verif[1]["fait"] is False


def test_creer_ticket_idempotent_second_appel_ignore_le_corps_sans_doublon_ni_audit(session_memoire: Session):
    it = _creer_compte(session_memoire, "zz-test-it-idem")
    prop = _creer_proposition(session_memoire, empreinte="emp-zz-idem")

    t1, deja1 = ticket_service.creer_ticket_depuis_proposition(
        session_memoire, prop.id, it, titre="Premier titre ZZ-TEST", entite_id=None, criticite="haute"
    )
    session_memoire.commit()
    audits_apres_1 = session_memoire.exec(select(AuditLog)).all()

    t2, deja2 = ticket_service.creer_ticket_depuis_proposition(
        session_memoire, prop.id, it, titre="Second titre ignore ZZ-TEST", entite_id=999999, criticite="faible"
    )
    session_memoire.commit()
    audits_apres_2 = session_memoire.exec(select(AuditLog)).all()

    assert deja1 is False
    assert deja2 is True
    assert t2.id == t1.id
    assert t2.titre == "Premier titre ZZ-TEST"
    assert t2.criticite == "haute"
    assert t2.entite_id is None
    assert len(session_memoire.exec(select(Ticket)).all()) == 1
    assert len(session_memoire.exec(select(FuiteTicketAction)).all()) == 5
    assert len(audits_apres_2) == len(audits_apres_1)


def test_creer_ticket_proposition_ecartee_409_et_inconnue_404(session_memoire: Session):
    it = _creer_compte(session_memoire, "zz-test-it-err")
    prop = _creer_proposition(session_memoire, empreinte="emp-zz-ecart", statut="ecarte", traite_le=NOW)

    with pytest.raises(HTTPException) as exc409:
        ticket_service.creer_ticket_depuis_proposition(
            session_memoire, prop.id, it, titre="Test ecarte ZZ-TEST", criticite="moyenne"
        )
    assert exc409.value.status_code == 409

    with pytest.raises(HTTPException) as exc404:
        ticket_service.creer_ticket_depuis_proposition(
            session_memoire, 999999, it, titre="Test inconnu ZZ-TEST", criticite="moyenne"
        )
    assert exc404.value.status_code == 404


def test_audit_meme_transaction_sans_titre_ni_nom_et_rollback_si_journal_occupe(
    session_memoire: Session, monkeypatch
):
    it = _creer_compte(session_memoire, "zz-test-it-aud")
    prop = _creer_proposition(
        session_memoire,
        empreinte="emp-zz-aud",
        titre="SecretTitreZZ-TEST",
        fournisseur_touche="SecretFournisseurZZ-TEST",
    )

    ticket, _ = ticket_service.creer_ticket_depuis_proposition(
        session_memoire, prop.id, it, titre="Audit ZZ-TEST", criticite="moyenne", ip="10.0.0.1"
    )
    session_memoire.commit()

    logs = session_memoire.exec(select(AuditLog).where(AuditLog.action == "fuites_proposition_ticket_cree")).all()
    assert len(logs) == 1
    texte_log = f"{logs[0].target or ''} {logs[0].detail or ''}"
    assert "SecretTitreZZ-TEST" not in texte_log
    assert "SecretFournisseurZZ-TEST" not in texte_log
    assert str(ticket.id) in texte_log

    # Si audit_scelle echoue dans la meme transaction, rien ne doit etre valide
    prop2 = _creer_proposition(session_memoire, empreinte="emp-zz-aud-ko")

    def _boom(*_args, **_kwargs):
        raise JournalOccupe("occupe")

    monkeypatch.setattr(ticket_service, "audit_scelle", _boom)
    with pytest.raises(JournalOccupe):
        ticket_service.creer_ticket_depuis_proposition(
            session_memoire, prop2.id, it, titre="Audit rollback ZZ-TEST", criticite="moyenne"
        )
    session_memoire.rollback()
    session_memoire.refresh(prop2)
    assert prop2.statut == "a_valider"
    assert prop2.ticket_id is None


# --- Actions (GET / PUT / idempotence / anonymisation / cascade) ---

def test_put_action_cocher_decocher_et_idempotence_sans_audit(session_memoire: Session):
    it = _creer_compte(session_memoire, "zz-test-it-act", nom_affiche="Operateur ZZ-TEST")
    prop = _creer_proposition(session_memoire, empreinte="emp-zz-act")
    ticket, _ = ticket_service.creer_ticket_depuis_proposition(
        session_memoire, prop.id, it, titre="Actions ZZ-TEST", criticite="moyenne"
    )
    session_memoire.commit()

    actions = ticket_service.lister_actions_ticket(session_memoire, ticket.id)
    a0_id = actions[0]["id"]

    # Cocher True
    maj1 = ticket_service.mettre_a_jour_action(session_memoire, ticket.id, a0_id, True, it)
    session_memoire.commit()
    assert maj1["fait"] is True
    assert maj1["fait_le"] is not None
    assert maj1["fait_par"] == "Operateur ZZ-TEST"

    audits_1 = session_memoire.exec(select(AuditLog).where(AuditLog.action == "fuites_ticket_action_maj")).all()
    assert len(audits_1) == 1
    assert "Operateur ZZ-TEST" not in (audits_1[0].detail or "")

    # Renvoyer True -> idempotent, meme fait_le, aucune nouvelle trace d'audit
    fait_le_1 = maj1["fait_le"]
    maj2 = ticket_service.mettre_a_jour_action(session_memoire, ticket.id, a0_id, True, it)
    session_memoire.commit()
    assert maj2["fait"] is True
    assert maj2["fait_le"] == fait_le_1
    audits_2 = session_memoire.exec(select(AuditLog).where(AuditLog.action == "fuites_ticket_action_maj")).all()
    assert len(audits_2) == 1

    # Decocher False -> fait_le et fait_par effaces + 1 trace d'audit
    maj3 = ticket_service.mettre_a_jour_action(session_memoire, ticket.id, a0_id, False, it)
    session_memoire.commit()
    assert maj3["fait"] is False
    assert maj3["fait_le"] is None
    assert maj3["fait_par"] is None
    audits_3 = session_memoire.exec(select(AuditLog).where(AuditLog.action == "fuites_ticket_action_maj")).all()
    assert len(audits_3) == 2

    # Renvoyer False -> idempotent, aucune nouvelle trace
    maj4 = ticket_service.mettre_a_jour_action(session_memoire, ticket.id, a0_id, False, it)
    session_memoire.commit()
    assert maj4["fait"] is False
    audits_4 = session_memoire.exec(select(AuditLog).where(AuditLog.action == "fuites_ticket_action_maj")).all()
    assert len(audits_4) == 2


def test_ticket_sans_actions_renvoie_liste_vide(session_memoire: Session):
    it = _creer_compte(session_memoire, "zz-test-it-vide")
    ticket = tickets_svc.creer_ticket(session_memoire, it, nature_code="autre", titre="Ticket normal ZZ-TEST")
    assert ticket_service.lister_actions_ticket(session_memoire, ticket.id) == []


def test_anonymisation_ticket_et_suppression_compte_sur_fait_par(session_memoire: Session):
    it1 = _creer_compte(session_memoire, "zz-test-it-del", nom_affiche="Compte Supprime ZZ-TEST")
    it2 = _creer_compte(session_memoire, "zz-test-it-anon", nom_affiche="Compte Anon ZZ-TEST")
    prop = _creer_proposition(session_memoire, empreinte="emp-zz-rgpd")
    ticket, _ = ticket_service.creer_ticket_depuis_proposition(
        session_memoire, prop.id, it1, titre="RGPD ZZ-TEST", criticite="moyenne"
    )
    session_memoire.commit()

    actions = ticket_service.lister_actions_ticket(session_memoire, ticket.id)
    ticket_service.mettre_a_jour_action(session_memoire, ticket.id, actions[0]["id"], True, it1)
    ticket_service.mettre_a_jour_action(session_memoire, ticket.id, actions[1]["id"], True, it2)
    session_memoire.commit()

    # Suppression du compte it1 -> ON DELETE SET NULL sur fait_par_account_id
    session_memoire.delete(it1)
    session_memoire.commit()
    session_memoire.expire_all()
    actions_apres_del = ticket_service.lister_actions_ticket(session_memoire, ticket.id)
    assert actions_apres_del[0]["fait"] is True
    assert actions_apres_del[0]["fait_par"] is None
    assert actions_apres_del[1]["fait_par"] == "Compte Anon ZZ-TEST"

    # Anonymisation RGPD du ticket -> efface fait_par_account_id et arrondit fait_le
    assert tickets_svc.anonymiser_ticket(session_memoire, ticket, now=NOW) is True
    session_memoire.commit()
    rows = session_memoire.exec(select(FuiteTicketAction).where(FuiteTicketAction.ticket_id == ticket.id)).all()
    assert len(rows) == 5
    assert all(r.fait_par_account_id is None for r in rows)
    assert rows[1].fait_le is not None and rows[1].fait_le.day == 1

    # Ticket anonymise -> 404 sur GET actions
    with pytest.raises(HTTPException) as exc:
        ticket_service.lister_actions_ticket(session_memoire, ticket.id)
    assert exc.value.status_code == 404


def test_suppression_ticket_cascade_actions(session_memoire: Session):
    it = _creer_compte(session_memoire, "zz-test-it-casc")
    prop = _creer_proposition(session_memoire, empreinte="emp-zz-casc")
    ticket, _ = ticket_service.creer_ticket_depuis_proposition(
        session_memoire, prop.id, it, titre="Cascade ZZ-TEST", criticite="moyenne"
    )
    session_memoire.commit()
    tid = ticket.id

    assert len(session_memoire.exec(select(FuiteTicketAction).where(FuiteTicketAction.ticket_id == tid)).all()) == 5
    session_memoire.delete(ticket)
    session_memoire.commit()
    assert session_memoire.exec(select(FuiteTicketAction).where(FuiteTicketAction.ticket_id == tid)).all() == []


def test_purge_proposition_laisse_ticket_et_actions_intacts(session_memoire: Session):
    it = _creer_compte(session_memoire, "zz-test-it-purge")
    prop = _creer_proposition(session_memoire, empreinte="emp-zz-purge", publie_le=NOW - timedelta(days=120))
    ticket, _ = ticket_service.creer_ticket_depuis_proposition(
        session_memoire, prop.id, it, titre="Purge ZZ-TEST", criticite="moyenne"
    )
    session_memoire.commit()

    prop_id = prop.id
    ticket_id = ticket.id

    # Vieillir traite_le au-dela de 90 jours
    prop.traite_le = NOW - timedelta(days=95)
    session_memoire.add(prop)
    session_memoire.commit()

    purges = veille_service.purger_propositions(session_memoire, maintenant=NOW)
    assert purges == 1
    session_memoire.expire_all()
    assert session_memoire.get(FuiteProposition, prop_id) is None

    # Le ticket et ses 5 cases restent intacts
    assert session_memoire.get(Ticket, ticket_id) is not None
    actions = ticket_service.lister_actions_ticket(session_memoire, ticket_id)
    assert len(actions) == 5


# --- Routes, garde 404 et visibilite securite ---

def test_routes_droits_et_visibilite(session_memoire: Session):
    it = _creer_compte(session_memoire, "zz-test-http-it", Role.informatique, email="it-zz@exemple.test")
    rh = _creer_compte(session_memoire, "zz-test-http-rh", Role.rh, email="rh-zz@exemple.test")
    lec = _creer_compte(session_memoire, "zz-test-http-lec", Role.lecture, email="lec-zz@exemple.test")
    sal = User(nom="ZZ-TEST-SAL", prenom="Demo", matricule="ZZ-TEST-901", email="dem-zz@exemple.test")
    session_memoire.add(sal)
    session_memoire.commit()
    session_memoire.refresh(sal)
    dem = _creer_compte(session_memoire, "zz-test-http-dem", Role.demandeur, email="dem-zz@exemple.test", user_id=sal.id)

    prop = _creer_proposition(session_memoire, empreinte="emp-zz-http")

    # 1. Garde INFORMATIQUE du routeur : 404 uniforme pour rh, lecture, demandeur
    for compte in (rh, lec, dem):
        with pytest.raises(HTTPException) as exc:
            fuites_router.INFORMATIQUE(account=compte)
        assert exc.value.status_code == 404
    assert fuites_router.INFORMATIQUE(account=it) is it

    # 2. IT cree le ticket -> 201 deja_cree=False, puis 200 deja_cree=True (corps ignore)
    resp1 = Response(status_code=201)
    bg1 = BackgroundTasks()
    corps1 = fuites_router.TicketPropositionIn(titre="Ticket route ZZ-TEST", entite_id=None, criticite="haute")
    b1 = fuites_router.creer_ticket_proposition(
        id=prop.id, data=corps1, request=_fausse_requete(), response=resp1, background=bg1, account=it, session=session_memoire
    )
    assert resp1.status_code == 201
    assert b1["deja_cree"] is False
    tid = b1["ticket_id"]
    assert len(bg1.tasks) == 1

    resp2 = Response(status_code=201)
    bg2 = BackgroundTasks()
    corps2 = fuites_router.TicketPropositionIn(titre="Autre titre ignore ZZ-TEST", entite_id=999999, criticite="faible")
    b2 = fuites_router.creer_ticket_proposition(
        id=prop.id, data=corps2, request=_fausse_requete(), response=resp2, background=bg2, account=it, session=session_memoire
    )
    assert resp2.status_code == 200
    assert b2 == {"ticket_id": tid, "deja_cree": True}
    assert len(bg2.tasks) == 0

    # 3. GET et PUT actions par IT
    res_get = fuites_router.lister_actions_ticket(ticket_id=tid, account=it, session=session_memoire)
    actions = res_get["actions"]
    assert [a["code"] for a in actions] == list(CODES_ATTENDUS)
    aid = actions[0]["id"]

    res_put = fuites_router.modifier_action_ticket(
        ticket_id=tid,
        id=aid,
        request=_fausse_requete(),
        data=fuites_router.ActionTicketMajIn(fait=True),
        account=it,
        session=session_memoire,
    )
    assert res_put["fait"] is True
    assert res_put["fait_par"] == "zz-test-http-it"

    # 4. Ticket invisible pour demandeur (liste vide et 404 en detail)
    liste_dem = tickets_router._lister_tickets(tickets_router.RechercheTicketsIn(), (dem, sal), session_memoire)
    assert liste_dem["total"] == 0
    with pytest.raises(HTTPException) as exc_dem:
        tickets_router.get_ticket(ticket_id=tid, ctx=(dem, sal), session=session_memoire)
    assert exc_dem.value.status_code == 404

    # 5. Destinataires d'alertes securite = informatique seule
    dests = tickets_svc.destinataires_alerte_securite(session_memoire)
    assert dests == ["it-zz@exemple.test"]
