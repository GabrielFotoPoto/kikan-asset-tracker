# Kikan - suivi des actifs et remise de materiel signee
# Copyright (C) 2026 Gabriel Chollet
# Developpe avec l'assistance d'une IA (Gemini, Google DeepMind).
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

"""Tests TDD de l'etape 1 du lot T2 : nature avec suivi de correctif, deux delais, echeance et hors delai.
Donnees fictives uniquement. ASCII strict.
"""
import os
import secrets
from datetime import date, datetime, timedelta

os.environ.setdefault("KIKAN_SECRET_KEY", secrets.token_urlsafe(48))
os.environ.setdefault("KIKAN_ENV", "development")

import pytest  # noqa: E402
from fastapi import HTTPException  # noqa: E402
from sqlalchemy import event
from sqlalchemy.pool import StaticPool  # noqa: E402
from sqlmodel import Session, SQLModel, create_engine, select  # noqa: E402

from app import tickets as svc  # noqa: E402
from app.models import Account, Role, Ticket, TicketComment, TicketCorrectif, TicketNature  # noqa: E402


def doubler_file_du_correctif(monkeypatch, correctifs, audit):
    """Double de la mise en file des traces du correctif : elles ne comptent que si la transaction est validee."""
    def ranger(session, traces):
        entrees = list(traces)
        event.listen(session, "after_commit", lambda _s: [audit(**e) for e in entrees], once=True)

    monkeypatch.setattr(correctifs, "ranger_dans_la_transaction", ranger)


@pytest.fixture()
def session_db(monkeypatch):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    SQLModel.metadata.create_all(engine)
    audits: list[dict] = []

    def fake_audit(actor, action, target=None, ip=None, detail=None):
        audits.append({"actor": actor, "action": action, "target": target, "detail": detail})

    monkeypatch.setattr(svc, "audit", fake_audit)
    monkeypatch.setattr(svc, "audit_scelle", lambda _session, *a, **k: fake_audit(*a, **k))
    monkeypatch.setattr(svc, "sceller", lambda _session, traces, **_k: [fake_audit(**t) for t in traces])
    monkeypatch.setattr(svc, "ecrire_dans_session", lambda _session, *a, **k: fake_audit(*a, **k))
    seq = {"n": 0}

    def fake_ref(_session, annee):
        seq["n"] += 1
        return f"TKT-{annee}-{seq['n']:04d}"

    monkeypatch.setattr(svc, "prochaine_reference", fake_ref)

    with Session(engine) as s:
        s.add(TicketNature(code="panne_materiel", libelle="Panne materiel", signale_securite=False, suivi_correctif=False, actif=True, ordre=10))
        s.add(TicketNature(code="incident_logiciel", libelle="Incident logiciel", signale_securite=False, suivi_correctif=False, actif=True, ordre=30))
        s.add(TicketNature(code="message_suspect", libelle="Message suspect", signale_securite=True, suivi_correctif=False, actif=True, ordre=60))
        s.add(TicketNature(code="correctif_securite", libelle="Correctif de securite", signale_securite=False, suivi_correctif=True, actif=True, ordre=65))
        acc = Account(username="tech.test", nom_affiche="Tech Test", password_hash="x", role=Role.informatique, actif=True)
        s.add(acc)
        s.commit()
        s.refresh(acc)
        yield s, acc, audits


def test_nature_non_cumulable_securite_et_correctif(session_db):
    s, acc, _ = session_db
    with pytest.raises(HTTPException) as exc:
        svc.creer_nature(s, acc.username, code="cumul_test", libelle="Cumul", signale_securite=True, suivi_correctif=True)
    assert exc.value.status_code == 422

    nat_sec = s.exec(select(TicketNature).where(TicketNature.code == "message_suspect")).one()
    with pytest.raises(HTTPException) as exc2:
        svc.modifier_nature(s, acc.username, nat_sec.id, suivi_correctif=True)
    assert exc2.value.status_code == 422

    nat_cor = s.exec(select(TicketNature).where(TicketNature.code == "correctif_securite")).one()
    with pytest.raises(HTTPException) as exc3:
        svc.modifier_nature(s, acc.username, nat_cor.id, signale_securite=True)
    assert exc3.value.status_code == 422


def test_critere_1_panne_materiel_sans_correctif_hors_delai_inchange(session_db):
    s, acc, _ = session_db
    t = svc.creer_ticket(s, acc, nature_code="panne_materiel", titre="Ecran HS", criticite="critique")
    assert s.get(TicketCorrectif, t.id) is None
    assert svc.serialiser_correctif(None) is None
    t.cree_le = datetime(2026, 12, 18, 9, 0, 0)
    delais = svc.delais_cibles(s)
    assert svc.est_hors_delai(t, delais, now=datetime(2026, 12, 18, 14, 1, 0), est_correctif_actif=False) is True


def test_critere_6_portail_refuse_nature_correctif_en_422_comme_inconnue(session_db):
    s, acc, _ = session_db
    with pytest.raises(HTTPException) as exc_inconnu:
        svc.creer_ticket(s, acc, nature_code="inexistante", titre="Test", canal="portail")
    with pytest.raises(HTTPException) as exc_correctif:
        svc.creer_ticket(s, acc, nature_code="correctif_securite", titre="Test", canal="portail")
    assert exc_correctif.value.status_code == 422
    assert exc_correctif.value.detail == exc_inconnu.value.detail


def test_critere_5_nature_renommee_garde_suivi(session_db):
    s, acc, _ = session_db
    nat = s.exec(select(TicketNature).where(TicketNature.code == "correctif_securite")).one()
    svc.modifier_nature(s, acc.username, nat.id, libelle="Correctif applicatif")
    t = svc.creer_ticket(s, acc, nature_code="correctif_securite", titre="Mise a jour")
    cor = s.get(TicketCorrectif, t.id)
    assert cor is not None and cor.actif is True


def test_decocher_case_nature_ne_touche_pas_tickets_ouverts(session_db):
    s, acc, _ = session_db
    t = svc.creer_ticket(s, acc, nature_code="correctif_securite", titre="Correctif ouvert")
    nat = s.exec(select(TicketNature).where(TicketNature.code == "correctif_securite")).one()
    svc.modifier_nature(s, acc.username, nat.id, suivi_correctif=False)
    cor = s.get(TicketCorrectif, t.id)
    assert cor is not None and cor.actif is True
    t2 = svc.creer_ticket(s, acc, nature_code="correctif_securite", titre="Ticket suivant")
    assert s.get(TicketCorrectif, t2.id) is None


def test_criteres_16_et_17_echeance_sans_importance_puis_changement_trace(session_db, monkeypatch):
    s, acc, audits = session_db
    ouverture = datetime(2026, 12, 18, 10, 0, 0)
    monkeypatch.setattr(svc, "utcnow", lambda: ouverture)
    t = svc.creer_ticket(s, acc, nature_code="correctif_securite", titre="Faille PHP")
    cor = s.get(TicketCorrectif, t.id)
    assert t.criticite == "moyenne"
    assert cor.importance_choisie is None
    assert cor.echeance_le == date(2027, 1, 1)

    svc.modifier_ticket(s, acc, t.id, criticite="moyenne")
    s.refresh(cor)
    assert cor.importance_choisie == "moyenne"
    assert cor.echeance_le == date(2027, 1, 17)
    notes = s.exec(select(TicketComment).where(TicketComment.ticket_id == t.id, TicketComment.interne == True)).all()  # noqa: E712
    assert len(notes) == 1
    assert "01/01/2027" in notes[0].contenu and "17/01/2027" in notes[0].contenu
    assert any(a["action"] == "ticket_correctif_importance" and "2027-01-01" in (a["detail"] or "") and "2027-01-17" in (a["detail"] or "") for a in audits)

    svc.modifier_ticket(s, acc, t.id, criticite="haute")
    s.refresh(cor)
    assert cor.importance_choisie == "haute"
    assert cor.echeance_le == date(2027, 1, 1)
    notes = s.exec(select(TicketComment).where(TicketComment.ticket_id == t.id, TicketComment.interne == True)).all()  # noqa: E712
    assert len(notes) == 2


def test_criteres_2_3_4_changement_nature_aller_retour(session_db, monkeypatch):
    s, acc, _ = session_db
    ouverture = datetime(2026, 12, 18, 10, 0, 0)
    monkeypatch.setattr(svc, "utcnow", lambda: ouverture)
    t = svc.creer_ticket(s, acc, nature_code="incident_logiciel", titre="Incident")
    assert s.get(TicketCorrectif, t.id) is None

    # Entre dans le suivi : echeance calculee depuis le 18/12
    monkeypatch.setattr(svc, "utcnow", lambda: datetime(2026, 12, 22, 10, 0, 0))
    svc.modifier_ticket(s, acc, t.id, nature_code="correctif_securite")
    cor = s.get(TicketCorrectif, t.id)
    assert cor is not None and cor.actif is True
    assert cor.echeance_le == date(2027, 1, 1)

    # Sort du suivi : actif=False, donnees conservees en base, serialisation None
    svc.modifier_ticket(s, acc, t.id, nature_code="incident_logiciel")
    s.refresh(cor)
    assert cor.actif is False
    assert cor.echeance_le == date(2027, 1, 1)
    assert svc.serialiser_correctif(cor) is None

    # Revient dans le suivi : meme echeance reapparait
    svc.sauver_parametres(s, acc.username, correctif_delai_court_jours=7, correctif_delai_long_jours=21, correctif_alerte_avant_jours=2)
    svc.modifier_ticket(s, acc, t.id, nature_code="correctif_securite")
    s.refresh(cor)
    assert cor.actif is True
    assert cor.echeance_le == date(2027, 1, 1)
    assert cor.delai_court_jours == 14


def test_criteres_18_20_21_reglages_separes_validation_audit_et_figeage(session_db, monkeypatch):
    s, acc, audits = session_db
    monkeypatch.setattr(svc, "utcnow", lambda: datetime(2026, 12, 18, 10, 0, 0))
    t1 = svc.creer_ticket(s, acc, nature_code="correctif_securite", titre="Avant changement")
    cor1 = s.get(TicketCorrectif, t1.id)
    assert (cor1.delai_court_jours, cor1.delai_long_jours, cor1.alerte_avant_jours) == (14, 30, 4)

    # Cas invalides -> 422 et rien ne change
    for kwargs in (
        {"correctif_delai_court_jours": 0},
        {"correctif_delai_court_jours": 91},
        {"correctif_delai_long_jours": 10},  # < court (14)
        {"correctif_delai_long_jours": 181},
        {"correctif_alerte_avant_jours": 14},  # >= court (14)
        {"correctif_alerte_avant_jours": -1},
        {"correctif_delai_court_jours": 10, "correctif_delai_long_jours": 9},
        {"correctif_delai_court_jours": 10, "correctif_alerte_avant_jours": 10},
    ):
        with pytest.raises(HTTPException) as exc:
            svc.sauver_parametres(s, acc.username, **kwargs)
        assert exc.value.status_code == 422

    cfg = svc.charger_parametres(s)
    assert (cfg["correctif_delai_court_jours"], cfg["correctif_delai_long_jours"], cfg["correctif_alerte_avant_jours"]) == (14, 30, 4)

    # Modification valide separee (sans envoyer cloture_auto_jours ni delais_cibles_heures)
    cfg2 = svc.sauver_parametres(
        s, acc.username,
        correctif_delai_court_jours=10,
        correctif_delai_long_jours=20,
        correctif_alerte_avant_jours=3,
    )
    assert (cfg2["correctif_delai_court_jours"], cfg2["correctif_delai_long_jours"], cfg2["correctif_alerte_avant_jours"]) == (10, 20, 3)
    assert cfg2["cloture_auto_jours"] == svc.CLOTURE_AUTO_DEFAUT
    maj_audits = [a for a in audits if a["action"] == "tickets_parametres_maj"]
    assert maj_audits
    detail = maj_audits[-1]["detail"] or ""
    assert "correctif_delai_court_jours=14->10" in detail
    assert "correctif_delai_long_jours=30->20" in detail
    assert "correctif_alerte_avant_jours=4->3" in detail

    # Le ticket deja ouvert garde ses dates et delais figes ; le suivant prend les nouveaux
    s.refresh(cor1)
    assert cor1.echeance_le == date(2027, 1, 1)
    assert cor1.delai_court_jours == 14
    t2 = svc.creer_ticket(s, acc, nature_code="correctif_securite", titre="Apres changement")
    cor2 = s.get(TicketCorrectif, t2.id)
    assert cor2.delai_court_jours == 10
    assert cor2.delai_long_jours == 20
    assert cor2.alerte_avant_jours == 3
    assert cor2.echeance_le == date(2026, 12, 28)


def test_criteres_23_et_24_depassement_et_sortie_hors_delai_heures(session_db, monkeypatch):
    s, acc, _ = session_db
    ouverture = datetime(2026, 12, 18, 10, 0, 0)
    monkeypatch.setattr(svc, "utcnow", lambda: ouverture)
    t = svc.creer_ticket(s, acc, nature_code="correctif_securite", titre="Critique", criticite="critique")
    cor = s.get(TicketCorrectif, t.id)

    # Critere 24 : ouvert depuis 5 h en critique -> pas hors delai en heures
    delais = svc.delais_cibles(s)
    assert svc.est_hors_delai(t, delais, now=ouverture + timedelta(hours=5), est_correctif_actif=True) is False

    # Critere 23 : echeance passee -> jours_restants negatif et depasse=True
    ser = svc.serialiser_correctif(cor, now=datetime(2027, 1, 4, 12, 0, 0))
    assert ser["depasse"] is True
    assert ser["jours_restants"] == -3
    assert ser["echeance_le"] == "2027-01-01"
    assert ser["alerte_le"] == "2026-12-28"


def test_point_1_portail_masque_nature_suivi_correctif_comme_autre(session_db):
    from app.routers.tickets import _serialize_ticket_portail
    s, acc, _ = session_db
    s.add(TicketNature(code="autre", libelle="Autre", signale_securite=False, suivi_correctif=False, actif=True, ordre=99))
    s.commit()
    t = svc.creer_ticket(s, acc, nature_code="correctif_securite", titre="Requalifie")
    natures_map = {n.code: n for n in s.exec(select(TicketNature)).all()}
    vue = _serialize_ticket_portail(t, natures_map=natures_map)
    assert vue["nature_code"] == "autre"
    assert vue["nature_libelle"] == "Autre"


def test_point_3_nature_decochee_meme_nature_renvoyee_garde_suivi(session_db):
    s, acc, _ = session_db
    t = svc.creer_ticket(s, acc, nature_code="correctif_securite", titre="Deja suivi")
    nat = s.exec(select(TicketNature).where(TicketNature.code == "correctif_securite")).one()
    svc.modifier_nature(s, acc.username, nat.id, suivi_correctif=False)
    # Renvoyer la meme nature ne doit pas desactiver le suivi
    svc.modifier_ticket(s, acc, t.id, nature_code="correctif_securite")
    cor = s.get(TicketCorrectif, t.id)
    assert cor is not None and cor.actif is True


def test_regle_critique_hors_suivi_recalcule_au_retour(session_db, monkeypatch):
    s, acc, audits = session_db
    ouverture = datetime(2026, 12, 18, 10, 0, 0)
    monkeypatch.setattr(svc, "utcnow", lambda: ouverture)
    t = svc.creer_ticket(s, acc, nature_code="correctif_securite", titre="Aller retour critique")
    svc.modifier_ticket(s, acc, t.id, criticite="moyenne")
    cor = s.get(TicketCorrectif, t.id)
    assert cor.echeance_le == date(2027, 1, 17)

    # Sort du suivi puis passe critique hors suivi
    svc.modifier_ticket(s, acc, t.id, nature_code="incident_logiciel")
    svc.modifier_ticket(s, acc, t.id, criticite="critique")
    nb_notes_avant = len(s.exec(select(TicketComment).where(TicketComment.ticket_id == t.id, TicketComment.interne == True)).all())  # noqa: E712
    nb_audits_avant = len([a for a in audits if a["action"] == "ticket_correctif_importance"])
    # Revient dans le suivi : recalcule avec la criticite critique -> 14j + note interne + audit
    svc.modifier_ticket(s, acc, t.id, nature_code="correctif_securite")
    s.refresh(cor)
    assert cor.actif is True
    assert cor.importance_choisie == "critique"
    assert cor.echeance_le == date(2027, 1, 1)
    nb_notes_apres = len(s.exec(select(TicketComment).where(TicketComment.ticket_id == t.id, TicketComment.interne == True)).all())  # noqa: E712
    nb_audits_apres = len([a for a in audits if a["action"] == "ticket_correctif_importance"])
    assert nb_notes_apres == nb_notes_avant + 1
    assert nb_audits_apres == nb_audits_avant + 1


def test_regle_3_retour_suivi_importance_vide_ne_recalcule_pas(session_db, monkeypatch):
    s, acc, audits = session_db
    ouverture = datetime(2026, 12, 18, 10, 0, 0)
    monkeypatch.setattr(svc, "utcnow", lambda: ouverture)
    t = svc.creer_ticket(s, acc, nature_code="correctif_securite", titre="Importance effacee")
    svc.modifier_ticket(s, acc, t.id, criticite="moyenne")
    svc.modifier_ticket(s, acc, t.id, importance_choisie_effacer=True)
    cor = s.get(TicketCorrectif, t.id)
    assert cor.importance_choisie is None
    assert cor.echeance_le == date(2027, 1, 1)

    # Sort du suivi, change la criticite en faible hors suivi, puis revient dans le suivi
    svc.modifier_ticket(s, acc, t.id, nature_code="incident_logiciel")
    svc.modifier_ticket(s, acc, t.id, criticite="faible")
    nb_audits_avant = len([a for a in audits if a["action"] == "ticket_correctif_importance"])
    svc.modifier_ticket(s, acc, t.id, nature_code="correctif_securite")
    s.refresh(cor)
    assert cor.actif is True
    assert cor.importance_choisie is None
    assert cor.echeance_le == date(2027, 1, 1)
    assert len([a for a in audits if a["action"] == "ticket_correctif_importance"]) == nb_audits_avant


def test_regle_2_faible_requalification_technicien_vs_salarie(session_db, monkeypatch):
    s, acc, _ = session_db
    ouverture = datetime(2026, 12, 18, 10, 0, 0)
    monkeypatch.setattr(svc, "utcnow", lambda: ouverture)

    # Ticket cree par un technicien (canal it) en faible puis requalifie -> 30j
    t_it = svc.creer_ticket(s, acc, nature_code="incident_logiciel", titre="IT faible", criticite="faible", canal="it")
    svc.modifier_ticket(s, acc, t_it.id, nature_code="correctif_securite")
    cor_it = s.get(TicketCorrectif, t_it.id)
    assert cor_it.importance_choisie == "faible"
    assert cor_it.echeance_le == date(2027, 1, 17)

    # Ticket cree par un salarie (canal portail) en faible puis requalifie -> 14j (importance vide)
    t_sal = svc.creer_ticket(s, acc, nature_code="panne_materiel", titre="Salarie faible", criticite="faible", canal="portail")
    svc.modifier_ticket(s, acc, t_sal.id, nature_code="correctif_securite")
    cor_sal = s.get(TicketCorrectif, t_sal.id)
    assert cor_sal.importance_choisie is None
    assert cor_sal.echeance_le == date(2027, 1, 1)

    # Puis le technicien choisit faible -> 30j
    svc.modifier_ticket(s, acc, t_sal.id, criticite="faible")
    s.refresh(cor_sal)
    assert cor_sal.importance_choisie == "faible"
    assert cor_sal.echeance_le == date(2027, 1, 17)


def test_regle_4_etat_fige_si_ticket_annule(session_db, monkeypatch):
    s, acc, _ = session_db
    ouverture = datetime(2026, 12, 18, 10, 0, 0)
    monkeypatch.setattr(svc, "utcnow", lambda: ouverture)
    t = svc.creer_ticket(s, acc, nature_code="correctif_securite", titre="Annule a temps")
    cor = s.get(TicketCorrectif, t.id)
    assert cor.echeance_le == date(2027, 1, 1)

    t.statut = "annule"
    t.resolu_le = None
    t.ferme_le = datetime(2026, 12, 23, 12, 0, 0)
    ser = svc.serialiser_correctif(cor, now=datetime(2027, 2, 16, 12, 0, 0), ticket=t)
    assert ser["depasse"] is False
    assert ser["jours_restants"] == 9


def test_regle_11_fuseau_jour_courant_dans_serialiser_correctif(session_db, monkeypatch):
    s, acc, _ = session_db
    ouverture = datetime(2026, 12, 18, 10, 0, 0)
    monkeypatch.setattr(svc, "utcnow", lambda: ouverture)
    t = svc.creer_ticket(s, acc, nature_code="correctif_securite", titre="Fuseau jour courant")
    cor = s.get(TicketCorrectif, t.id)
    assert cor.echeance_le == date(2027, 1, 1)
    # 2026-12-31 23:30 UTC = 2027-01-01 00:30 Europe/Paris -> 0 jour restant (en UTC ce serait 1)
    ser = svc.serialiser_correctif(cor, now=datetime(2026, 12, 31, 23, 30, 0), ticket=t)
    assert ser["jours_restants"] == 0


def test_regle_13_audit_creation_nature_suivi_correctif(session_db):
    s, acc, audits = session_db
    svc.creer_nature(s, acc.username, code="patch_serveur", libelle="Patch serveur", suivi_correctif=True)
    assert any(
        a["action"] == "ticket_nature_creation"
        and a["target"] == "patch_serveur"
        and "suivi_correctif=True" in (a["detail"] or "")
        for a in audits
    )


def test_point_5_correctif_securite_decoche_reste_cache_au_portail(session_db):
    from app.routers.tickets import _serialize_ticket_portail
    s, acc, _ = session_db
    s.add(TicketNature(code="autre", libelle="Autre", signale_securite=False, suivi_correctif=False, actif=True, ordre=99))
    s.commit()
    nat = s.exec(select(TicketNature).where(TicketNature.code == "correctif_securite")).one()
    svc.modifier_nature(s, acc.username, nat.id, suivi_correctif=False)
    with pytest.raises(HTTPException) as exc:
        svc.creer_ticket(s, acc, nature_code="correctif_securite", titre="Refus portail", canal="portail")
    assert exc.value.status_code == 422
    t = svc.creer_ticket(s, acc, nature_code="correctif_securite", titre="Cree IT")
    natures_map = {n.code: n for n in s.exec(select(TicketNature)).all()}
    vue = _serialize_ticket_portail(t, natures_map=natures_map)
    assert vue["nature_code"] == "autre"
    assert vue["nature_libelle"] == "Autre"


def test_point_5_code_metier_cumul_nature():
    from app.codes_erreurs import code_pour_message
    assert code_pour_message(
        "Une nature ne peut pas cumuler signalement de s\u00e9curit\u00e9 et suivi de correctif"
    ) == "ticket_nature_cumul_interdit"


def test_regle_faible_a_la_creation_et_en_modification_delai_long(session_db, monkeypatch):
    s, acc, _ = session_db
    ouverture = datetime(2026, 12, 18, 10, 0, 0)
    monkeypatch.setattr(svc, "utcnow", lambda: ouverture)
    t = svc.creer_ticket(s, acc, nature_code="correctif_securite", titre="Faible crea", criticite="faible")
    cor = s.get(TicketCorrectif, t.id)
    assert cor.importance_choisie == "faible"
    assert cor.echeance_le == date(2027, 1, 17)

    t2 = svc.creer_ticket(s, acc, nature_code="correctif_securite", titre="Faible modif")
    svc.modifier_ticket(s, acc, t2.id, criticite="faible")
    cor2 = s.get(TicketCorrectif, t2.id)
    assert cor2.importance_choisie == "faible"
    assert cor2.echeance_le == date(2027, 1, 17)


def test_point_4_ticket_resolu_ou_ferme_fige_etat_a_la_resolution(session_db, monkeypatch):
    s, acc, _ = session_db
    ouverture = datetime(2026, 12, 18, 10, 0, 0)
    monkeypatch.setattr(svc, "utcnow", lambda: ouverture)
    t = svc.creer_ticket(s, acc, nature_code="correctif_securite", titre="Ferme a temps")
    cor = s.get(TicketCorrectif, t.id)
    assert cor.echeance_le == date(2027, 1, 1)

    t.statut = "ferme"
    t.resolu_le = datetime(2026, 12, 28, 15, 0, 0)
    t.ferme_le = datetime(2027, 1, 4, 15, 0, 0)
    # 46 jours apres l'echeance : reste fige a resolu_le (4 jours restants, non depasse)
    ser = svc.serialiser_correctif(cor, now=datetime(2027, 2, 16, 12, 0, 0), ticket=t)
    assert ser["depasse"] is False
    assert ser["jours_restants"] == 4


def test_point_6_fuseau_horaire_paris_minuit(session_db, monkeypatch):
    s, acc, _ = session_db
    # 23h30 UTC le 18/12 en hiver (CET = UTC+1) -> 19/12 00h30 heure locale Paris
    monkeypatch.setattr(svc, "utcnow", lambda: datetime(2026, 12, 18, 23, 30, 0))
    t = svc.creer_ticket(s, acc, nature_code="correctif_securite", titre="Fuseau")
    cor = s.get(TicketCorrectif, t.id)
    assert cor.echeance_le == date(2027, 1, 2)


def test_point_6_effacement_importance_et_audit_nature(session_db, monkeypatch):
    s, acc, audits = session_db
    ouverture = datetime(2026, 12, 18, 10, 0, 0)
    monkeypatch.setattr(svc, "utcnow", lambda: ouverture)
    t = svc.creer_ticket(s, acc, nature_code="correctif_securite", titre="Effacement")
    svc.modifier_ticket(s, acc, t.id, criticite="moyenne")
    cor = s.get(TicketCorrectif, t.id)
    assert cor.echeance_le == date(2027, 1, 17)

    svc.modifier_ticket(s, acc, t.id, importance_choisie_effacer=True)
    s.refresh(cor)
    assert cor.importance_choisie is None
    assert cor.echeance_le == date(2027, 1, 1)
    assert any(
        a["action"] == "ticket_correctif_importance"
        and "moyenne->non_renseignee" in (a["detail"] or "")
        and "2027-01-17->2027-01-01" in (a["detail"] or "")
        for a in audits
    )

    nat = s.exec(select(TicketNature).where(TicketNature.code == "panne_materiel")).one()
    svc.modifier_nature(s, acc.username, nat.id, suivi_correctif=True)
    svc.modifier_nature(s, acc.username, nat.id, suivi_correctif=False)
    assert any(a["action"] == "ticket_nature_maj" and "suivi_correctif=False->True" in (a["detail"] or "") for a in audits)
    assert any(a["action"] == "ticket_nature_maj" and "suivi_correctif=True->False" in (a["detail"] or "") for a in audits)


def test_point_7_note_interne_porte_auteur_api_v1(session_db, monkeypatch):
    s, _, _ = session_db
    ouverture = datetime(2026, 12, 18, 10, 0, 0)
    monkeypatch.setattr(svc, "utcnow", lambda: ouverture)
    t = svc.creer_ticket(s, None, nature_code="correctif_securite", titre="Via API", actor_name="api:bot-secu")
    svc.modifier_ticket(s, None, t.id, criticite="moyenne", actor_name="api:bot-secu")
    notes = s.exec(select(TicketComment).where(TicketComment.ticket_id == t.id, TicketComment.interne == True)).all()  # noqa: E712
    assert len(notes) == 1
    assert "api:bot-secu" in notes[0].contenu


def test_point_8_refus_booleen_json_dans_schemas_parametres():
    from pydantic import ValidationError
    from app.routers.tickets import TicketsParametresUpdate
    from app.routers.api_v1 import ParametresTicketsIn

    for cls in (TicketsParametresUpdate, ParametresTicketsIn):
        for champ in ("correctif_delai_court_jours", "correctif_delai_long_jours", "correctif_alerte_avant_jours"):
            with pytest.raises(ValidationError):
                cls.model_validate({champ: True})


def test_point_7_audit_clic_nature_modification_suivi_correctif():
    from types import SimpleNamespace
    from app.confirmations import _audit_clic

    conf = SimpleNamespace(id="8f2c1234", reference="7", resultat="modifie", operation="nature_modification.modifier", delegation_id=3)
    action, cible, detail = _audit_clic(
        "nature_modification",
        conf,
        {"code": "panne_materiel", "suivi_correctif_precedent": False},
        {"suivi_correctif": True, "suivi_correctif_precedent": False},
        "abc123",
    )
    assert action == "api_nature_ticket_modification"
    assert cible == "natures_ticket/7"
    assert "suivi_correctif=False->True" in detail


def test_t2_point1_portail_masque_ticket_suivi_nature_custom_decochee(session_db):
    from app.models import EmployeeStatus, User
    from app.routers.tickets import RechercheTicketsIn, _lister_tickets, get_ticket

    s, acc, _ = session_db
    s.add(TicketNature(code="autre", libelle="Autre", signale_securite=False, suivi_correctif=False, actif=True, ordre=99))
    u_dem = User(nom="ZZDemT2", prenom="Test", email="zzdem.t2@exemple.test", matricule="ZZ-TEST-T2P1", statut=EmployeeStatus.actif)
    s.add(u_dem)
    s.flush()
    acc_dem = Account(username="zzdem.t2", nom_affiche="Dem T2", password_hash="x", role=Role.demandeur, actif=True, user_id=u_dem.id)
    s.add(acc_dem)
    s.commit()
    s.refresh(acc_dem)

    nat_custom = svc.creer_nature(s, acc.username, code="patch_custom", libelle="Correctif specifique", suivi_correctif=True)
    # Ticket suivi cree alors que suivi_correctif=True
    t_suivi = svc.creer_ticket(s, acc, nature_code="patch_custom", titre="Ticket suivi", user_id=u_dem.id)
    assert s.get(TicketCorrectif, t_suivi.id) is not None

    # L'administrateur decoche suivi_correctif sur cette nature
    svc.modifier_nature(s, acc.username, nat_custom.id, suivi_correctif=False)

    # Ticket ordinaire cree apres decochage (sans ligne ticket_correctifs)
    t_ordinaire = svc.creer_ticket(s, acc, nature_code="patch_custom", titre="Ticket ordinaire", user_id=u_dem.id)
    assert s.get(TicketCorrectif, t_ordinaire.id) is None

    ctx_dem = (acc_dem, u_dem)

    # 1. Liste portail : ticket suivi masque en autre, ticket ordinaire garde sa nature
    res_liste = _lister_tickets(RechercheTicketsIn.model_construct(limit=50, offset=0), ctx_dem, s)
    par_id = {it["id"]: it for it in res_liste["items"]}
    assert par_id[t_suivi.id]["nature_code"] == "autre"
    assert par_id[t_suivi.id]["nature_libelle"] == "Autre"
    assert par_id[t_ordinaire.id]["nature_code"] == "patch_custom"
    assert par_id[t_ordinaire.id]["nature_libelle"] == "Correctif specifique"

    # 2. Fiche detail portail : ticket suivi masque en autre, ticket ordinaire inchange
    fiche_suivi = get_ticket(t_suivi.id, ctx=ctx_dem, session=s)
    assert fiche_suivi["nature_code"] == "autre"
    assert fiche_suivi["nature_libelle"] == "Autre"
    fiche_ord = get_ticket(t_ordinaire.id, ctx=ctx_dem, session=s)
    assert fiche_ord["nature_code"] == "patch_custom"
    assert fiche_ord["nature_libelle"] == "Correctif specifique"

    # 3. Filtre ?nature=patch_custom : exclut le ticket suivi, retourne uniquement le ticket ordinaire
    res_filtre_custom = _lister_tickets(RechercheTicketsIn.model_construct(nature="patch_custom", limit=50, offset=0), ctx_dem, s)
    ids_custom = [it["id"] for it in res_filtre_custom["items"]]
    assert t_suivi.id not in ids_custom
    assert ids_custom == [t_ordinaire.id]

    # 4. Filtre ?nature=autre : inclut le ticket suivi, exclut le ticket ordinaire
    res_filtre_autre = _lister_tickets(RechercheTicketsIn.model_construct(nature="autre", limit=50, offset=0), ctx_dem, s)
    ids_autre = [it["id"] for it in res_filtre_autre["items"]]
    assert t_suivi.id in ids_autre
    assert t_ordinaire.id not in ids_autre


def test_filtre_autre_ne_revele_pas_les_natures_cachees(session_db):
    from app.models import EmployeeStatus, User
    from app.routers.tickets import RechercheTicketsIn, _lister_tickets

    s, acc, _ = session_db
    s.add(TicketNature(code="autre", libelle="Autre", signale_securite=False, suivi_correctif=False, actif=True, ordre=99))
    u_dem = User(nom="ZZDemFiltre", prenom="Test", email="zzdem.filtre@exemple.test", matricule="ZZ-TEST-FILTRE", statut=EmployeeStatus.actif)
    s.add(u_dem)
    s.flush()
    acc_dem = Account(username="zzdem.filtre", nom_affiche="Dem Filtre", password_hash="x", role=Role.demandeur, actif=True, user_id=u_dem.id)
    s.add(acc_dem)
    s.commit()

    t_suivi = svc.creer_ticket(s, acc, nature_code="correctif_securite", titre="Ouvert avant", user_id=u_dem.id)
    nat = s.exec(select(TicketNature).where(TicketNature.code == "correctif_securite")).one()
    svc.modifier_nature(s, acc.username, nat.id, suivi_correctif=False)
    t_sans_suivi = svc.creer_ticket(s, acc, nature_code="correctif_securite", titre="Ouvert apres", user_id=u_dem.id)
    assert s.get(TicketCorrectif, t_sans_suivi.id) is None
    nat_tardive = svc.creer_nature(s, acc.username, code="zz_suivie_tard", libelle="Suivie tard")
    t_avant_suivi = svc.creer_ticket(s, acc, nature_code="zz_suivie_tard", titre="Ouvert avant le suivi", user_id=u_dem.id)
    svc.modifier_nature(s, acc.username, nat_tardive.id, suivi_correctif=True)
    t_autre = svc.creer_ticket(s, acc, nature_code="autre", titre="Vrai autre", user_id=u_dem.id)
    svc.creer_ticket(s, acc, nature_code="panne_materiel", titre="Panne", user_id=u_dem.id)

    def lister(nature=None):
        return _lister_tickets(RechercheTicketsIn.model_construct(nature=nature, limit=50, offset=0), (acc_dem, u_dem), s)

    filtre_autre = lister("autre")
    # Un ticket affiche "autre" dans la liste mais absent du filtre "autre" trahirait sa nature cachee.
    assert filtre_autre["items"] == [it for it in lister()["items"] if it["nature_code"] == "autre"]
    assert {it["id"] for it in filtre_autre["items"]} == {t_suivi.id, t_sans_suivi.id, t_avant_suivi.id, t_autre.id}
    assert filtre_autre["total"] == 4
    assert {it["nature_libelle"] for it in filtre_autre["items"]} == {"Autre"}
    assert lister("correctif_securite") == lister("zz_inconnue") == {"items": [], "total": 0}


def test_t2_point2_canal_email_faible_delai_court_puis_technicien_30j(session_db, monkeypatch):
    s, acc, _ = session_db
    ouverture = datetime(2026, 12, 18, 10, 0, 0)
    monkeypatch.setattr(svc, "utcnow", lambda: ouverture)

    # Creation directe par canal email en faible -> delai court (14j), importance_choisie=None
    t_crea = svc.creer_ticket(s, acc, nature_code="correctif_securite", titre="Email direct faible", criticite="faible", canal="email")
    cor_crea = s.get(TicketCorrectif, t_crea.id)
    assert cor_crea is not None
    assert cor_crea.importance_choisie is None
    assert cor_crea.echeance_le == date(2027, 1, 1)

    # Creation par canal email en nature normale faible, puis requalification -> delai court (14j)
    t_req = svc.creer_ticket(s, acc, nature_code="panne_materiel", titre="Email requalif faible", criticite="faible", canal="email")
    svc.modifier_ticket(s, acc, t_req.id, nature_code="correctif_securite")
    cor_req = s.get(TicketCorrectif, t_req.id)
    assert cor_req is not None
    assert cor_req.importance_choisie is None
    assert cor_req.echeance_le == date(2027, 1, 1)

    # Un technicien choisit ensuite faible -> 30j
    for tk, cor in ((t_crea, cor_crea), (t_req, cor_req)):
        svc.modifier_ticket(s, acc, tk.id, criticite="faible")
        s.refresh(cor)
        assert cor.importance_choisie == "faible"
        assert cor.echeance_le == date(2027, 1, 17)


def test_t2_point3_v1_premiere_entree_suivi_avec_changement_criticite_audite(session_db, monkeypatch):
    from fastapi import BackgroundTasks
    from app.models import ExternalLink
    from app.routers import api_v1
    from app.scope import GLOBAL

    s, acc, audits = session_db
    ouverture = datetime(2026, 12, 18, 10, 0, 0)
    monkeypatch.setattr(svc, "utcnow", lambda: ouverture)
    monkeypatch.setattr(api_v1, "audit", lambda actor, action, target=None, ip=None, detail=None: audits.append(
        {"actor": actor, "action": action, "target": target, "detail": detail}
    ))

    # Ticket cree hors suivi (incident_logiciel, moyenne), lie a un id_externe /v1
    t = svc.creer_ticket(s, None, nature_code="incident_logiciel", titre="Ticket V1", criticite="moyenne", canal="api", actor_name="api:bot-t2")
    s.add(ExternalLink(systeme="bot-t2", objet="ticket", externe_id="EXT-T2-P3", kikan_id=t.id))
    s.commit()
    assert s.get(TicketCorrectif, t.id) is None

    class FakeAuth:
        systeme = "bot-t2"
        actor = "api:bot-t2"
        scope = GLOBAL

        def need(self, *_args, **_kwargs):
            return None

        def need_un(self, *_args, **_kwargs):
            return None

    # Premiere entree dans le suivi combinee a un changement de criticite (moyenne -> faible) via PUT /v1/tickets/{id}
    data = api_v1.TicketPut(nature_code="correctif_securite", titre="Ticket V1", criticite="faible")
    res = api_v1.put_ticket_v1("EXT-T2-P3", data, BackgroundTasks(), dry_run=False, auth=FakeAuth(), session=s)
    assert res["resultat"] == "modifie"

    cor = s.get(TicketCorrectif, t.id)
    assert cor is not None and cor.actif is True
    assert cor.importance_choisie == "faible"
    assert cor.echeance_le == date(2027, 1, 17)

    imp_audits = [a for a in audits if a["action"] == "ticket_correctif_importance" and a["target"] == t.reference]
    assert len(imp_audits) == 1
    assert "non_renseignee->faible" in (imp_audits[0]["detail"] or "")
    assert "2027-01-01->2027-01-17" in (imp_audits[0]["detail"] or "")
