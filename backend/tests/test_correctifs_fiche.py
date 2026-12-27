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
"""Etape 2 du lot T2 : fiche du correctif saisie a la main (service, lien, motif, attente, traces, anonymisation).
SQLite memoire, donnees fictives uniquement. ASCII strict.
"""
import os
import secrets
from datetime import date, datetime, timedelta

os.environ.setdefault("KIKAN_SECRET_KEY", secrets.token_urlsafe(48))
os.environ.setdefault("KIKAN_ENV", "development")

import pytest  # noqa: E402
from fastapi import BackgroundTasks, HTTPException  # noqa: E402
from sqlmodel import select  # noqa: E402

from app import confirmation_regles, correctifs, tickets as svc  # noqa: E402
from app.apitoken import ApiAuth  # noqa: E402
from app.models import Account, ApiToken, AuditAttente, Confirmation, Ticket, TicketComment, TicketCorrectif  # noqa: E402
from app.routers import api_v1, tickets as routeur_tickets  # noqa: E402
from app.scope import GLOBAL  # noqa: E402
from tests.test_correctifs_nature_delais import doubler_file_du_correctif, session_db as base_correctifs  # noqa: E402,F401

OUVERTURE = datetime(2026, 12, 18, 10, 0, 0)
LIEN = "https://editeur.exemple.test/avis/ZZ-2026-1?lang=fr#details"


@pytest.fixture()
def fiche(base_correctifs, monkeypatch):  # noqa: F811
    s, acc, audits = base_correctifs
    monkeypatch.setattr(svc, "utcnow", lambda: OUVERTURE)
    monkeypatch.setattr(correctifs, "audit", svc.audit)
    doubler_file_du_correctif(monkeypatch, correctifs, svc.audit)
    ticket = svc.creer_ticket(s, acc, nature_code="correctif_securite", titre="ZZ Faille")
    audits.clear()

    def modifier(**champs):
        return correctifs.modifier_fiche(s, acc, ticket.id, champs)

    return s, acc, audits, ticket, modifier


def _refus(appel, *args, **kwargs):
    with pytest.raises(HTTPException) as exc:
        appel(*args, **kwargs)
    return exc.value.status_code


def test_fiche_vide_a_l_ouverture_puis_saisie_partielle(fiche):
    s, _, audits, ticket, modifier = fiche
    vide = correctifs.lire_fiche(s, ticket)
    assert vide["applicabilite"] == "a_analyser"
    assert all(vide[c] is None for c in ("lien", "titre", "analyse", "contournement", "correctif_disponible"))
    assert vide["en_attente_correctif"] is False

    modifier(lien=f"  {LIEN} ", titre="ZZ Avis editeur", applicabilite="concerne")
    lue = modifier(contournement="ZZ filtrage en place")
    assert (lue["lien"], lue["titre"], lue["applicabilite"]) == (LIEN, "ZZ Avis editeur", "concerne")
    assert lue["contournement"] == "ZZ filtrage en place"
    assert [a["action"] for a in audits] == ["ticket_correctif_fiche"] * 2
    assert audits[0]["target"] == ticket.reference
    assert audits[0]["detail"] == "champs=applicabilite,lien,titre"
    assert "ZZ filtrage" not in str(audits) and "exemple.test" not in str(audits)


# Memes exemples que frontend/src/support.test.js : l'ecran applique la meme regle avant de rendre le lien cliquable.
@pytest.mark.parametrize("lien", [
    "http://editeur.exemple.test/avis", "javascript:alert(1)", "//editeur.exemple.test/avis", "editeur.exemple.test",
    "https://", "https:///avis", "https:editeur.exemple.test/", "https:/editeur.exemple.test/", "https://:443/",
    "https://zz:zz@editeur.exemple.test/", "https://zz@editeur.exemple.test/", "https://@editeur.exemple.test/",
    "https://editeur.exemple.test\\@autre.exemple.test/", "https://editeur.exemple.test/a\\b", "https:\\\\editeur.exemple.test/",
    "https://editeur.exemple.test/a b", "https://editeur.exemple.test/a\u00a0b", "https://editeur.exemple.test/a\u2028b",
    "https://editeur.exemple.test/a\nb", "https://editeur.exemple.test/a\tb", "https://editeur.exemple.test/a\u0000b",
    "https://editeur.exemple.test/\u202eb", "https://editeur.exemple.test/\u200bb", "https://editeur.exemple.test/\ufeffb",
    "https://editeur.exemple.test:abc/", "https://editeur.exemple.test:99999/", "https://[::1/",
    "\thttps://editeur.exemple.test/", "https://editeur.exemple.test/\n", "\u00a0https://editeur.exemple.test/",
    "https://editeur.exemple.test/\u200b", "https://editeur.exemple.test/\u3000",
    "https://editeur.exemple.test/" + "a" * 472, "https://editeur.exemple.test/" + "a" * 471 + " ",
])
def test_lien_refuse_rien_n_est_ecrit(fiche, lien):
    s, _, audits, ticket, modifier = fiche
    assert _refus(modifier, lien=lien, titre="ZZ jamais ecrit") == 422
    assert correctifs.lire_fiche(s, ticket)["titre"] is None
    assert audits == []


@pytest.mark.parametrize("lien", [
    "https://editeur.exemple.test/a\u115Fb",
    "https://editeur.exemple.test/a\u2800b",
    "https://editeur.exemple.test/a\U000E0100b",
])
def test_lien_refuse_nouveaux_invisibles(fiche, lien):
    s, _, audits, ticket, modifier = fiche
    assert _refus(modifier, lien=lien, titre="ZZ jamais ecrit") == 422
    assert correctifs.lire_fiche(s, ticket)["titre"] is None
    assert audits == []


@pytest.mark.parametrize("lien", [
    "https://editeur.exemple.test/avis?a=1#b", "HTTPS://editeur.exemple.test", "https://editeur.exemple.test:8443/a@b",
    "https://editeur.exemple.test/\u00e9", "https://editeur.exemple.test/" + "a" * 471,
])
def test_lien_accepte_tel_quel(fiche, lien):
    assert fiche[4](lien=lien)["lien"] == lien


@pytest.mark.parametrize("lien", ["  https://editeur.exemple.test/ ", "https://editeur.exemple.test/" + " " * 471])
def test_lien_espaces_ordinaires_retires_aux_extremites(fiche, lien):
    assert fiche[4](lien=lien)["lien"] == "https://editeur.exemple.test/"


def test_lien_efface_par_null_ou_vide(fiche):
    _, _, _, _, modifier = fiche
    modifier(lien=LIEN)
    assert modifier(lien=None)["lien"] is None
    modifier(lien=LIEN)
    assert modifier(lien="  ")["lien"] is None


@pytest.mark.parametrize("motif", [None, "", "   ", "\u200b"])
def test_non_concerne_sans_motif_422(fiche, motif):
    s, _, _, ticket, modifier = fiche
    assert _refus(modifier, applicabilite="non_concerne") == 422
    assert _refus(modifier, applicabilite="non_concerne", analyse=motif) == 422
    assert correctifs.lire_fiche(s, ticket)["applicabilite"] == "a_analyser"


def test_non_concerne_avec_motif_puis_motif_ineffacable(fiche):
    _, _, _, _, modifier = fiche
    assert modifier(applicabilite="non_concerne", analyse="ZZ version non deployee")["applicabilite"] == "non_concerne"
    assert _refus(modifier, analyse=None) == 422
    assert modifier(applicabilite="concerne", analyse=None)["analyse"] is None


def test_aucun_correctif_et_contournement_en_attente_echeance_inchangee(fiche):
    _, _, _, _, modifier = fiche
    assert modifier(correctif_disponible=False)["en_attente_correctif"] is False
    lue = modifier(contournement="ZZ service coupe")
    assert lue["en_attente_correctif"] is True
    assert lue["echeance_le"] == "2027-01-01"
    assert modifier(correctif_disponible=True)["en_attente_correctif"] is False


def test_importance_suit_la_regle_existante_et_n_est_tracee_qu_une_fois(fiche):
    s, _, audits, ticket, modifier = fiche
    lue = modifier(importance_choisie="moyenne")
    assert (lue["importance_choisie"], lue["echeance_le"]) == ("moyenne", "2027-01-17")
    assert ticket.criticite == "moyenne"
    modifier(importance_choisie="moyenne")
    assert [a["action"] for a in audits] == ["ticket_correctif_importance"]
    notes = s.exec(select(TicketComment).where(TicketComment.ticket_id == ticket.id)).all()
    assert len(notes) == 1 and notes[0].interne is True
    assert modifier(importance_choisie=None)["echeance_le"] == "2027-01-01"


def test_memes_valeurs_aucune_trace_en_double(fiche):
    _, _, audits, _, modifier = fiche
    modifier(titre="ZZ Avis")
    modifier(titre="ZZ Avis")
    assert len(audits) == 1


@pytest.mark.parametrize("champ,taille", [("titre", 200), ("analyse", 3000), ("contournement", 3000)])
def test_textes_bornes_et_nul_refuse(fiche, champ, taille):
    _, _, _, _, modifier = fiche
    assert modifier(**{champ: "z" * taille})[champ] == "z" * taille
    assert _refus(modifier, **{champ: "z" * (taille + 1)}) == 422
    assert _refus(modifier, **{champ: "zz\x00zz"}) == 422
    assert modifier(**{champ: "<b>zz</b>"})[champ] == "<b>zz</b>"


def test_changement_de_nature_masque_puis_rend_la_fiche(fiche):
    s, acc, _, ticket, modifier = fiche
    modifier(lien=LIEN, titre="ZZ Avis", analyse="ZZ analyse")
    svc.modifier_ticket(s, acc, ticket.id, nature_code="incident_logiciel")
    assert _refus(correctifs.lire_fiche, s, ticket) == 404
    assert _refus(modifier, titre="ZZ autre") == 404
    assert s.get(TicketCorrectif, ticket.id).titre == "ZZ Avis"
    svc.modifier_ticket(s, acc, ticket.id, nature_code="correctif_securite")
    lue = correctifs.lire_fiche(s, ticket)
    assert (lue["lien"], lue["titre"], lue["analyse"]) == (LIEN, "ZZ Avis", "ZZ analyse")


def test_ticket_ordinaire_absent_ou_clos(fiche):
    s, acc, _, ticket, modifier = fiche
    ordinaire = svc.creer_ticket(s, acc, nature_code="panne_materiel", titre="ZZ Panne")
    assert _refus(correctifs.lire_fiche, s, ordinaire) == 404
    assert _refus(correctifs.modifier_fiche, s, acc, ordinaire.id, {"titre": "ZZ"}) == 404
    assert _refus(correctifs.modifier_fiche, s, acc, 999999, {"titre": "ZZ"}) == 404
    ticket.statut = "ferme"
    s.add(ticket)
    s.commit()
    assert _refus(modifier, titre="ZZ") == 409


@pytest.mark.parametrize("hors_suivi", [False, True])
def test_anonymisation_efface_la_fiche_meme_sortie_du_suivi(fiche, monkeypatch, hors_suivi):
    from app import attachments, integration, purge
    s, acc, _, ticket, modifier = fiche
    monkeypatch.setattr(attachments, "planifier_purge_attachments", lambda *a, **k: None)
    monkeypatch.setattr(integration, "retirer_liens", lambda *a, **k: None)
    monkeypatch.setattr(purge, "delai_grace", lambda _s: 0)
    modifier(lien=LIEN, titre="ZZ Avis", applicabilite="non_concerne", analyse="ZZ analyse", contournement="ZZ c",
             correctif_disponible=False)
    if hors_suivi:
        svc.modifier_ticket(s, acc, ticket.id, nature_code="incident_logiciel")
    assert svc.anonymiser_ticket(s, s.get(Ticket, ticket.id)) is True
    s.commit()
    cor = s.get(TicketCorrectif, ticket.id)
    assert (cor.lien, cor.titre, cor.analyse, cor.contournement, cor.correctif_disponible) == (None,) * 5
    assert cor.applicabilite == "a_analyser"
    assert cor.echeance_le == date(2027, 1, 1)   # premier du mois : ne redonne pas le jour d'ouverture
    assert _refus(modifier, titre="ZZ") == 404


def _tout_supprimer_apres_commit(monkeypatch, session, *modeles):
    """Des que la transaction est validee, une autre requete supprime les lignes : tout objet relu ensuite serait introuvable."""
    commit = session.commit

    def valider_puis_supprimer():
        commit()
        with session.get_bind().begin() as c:
            for modele in modeles:
                c.execute(modele.__table__.delete())

    monkeypatch.setattr(session, "commit", valider_puis_supprimer)


def test_ecran_ticket_et_compte_supprimes_juste_apres_le_commit(fiche, monkeypatch):
    s, acc, audits, ticket, _ = fiche
    ticket_id = ticket.id
    _tout_supprimer_apres_commit(monkeypatch, s, TicketComment, TicketCorrectif, Ticket, Account)
    corps = routeur_tickets.CorrectifFicheUpdate(titre="ZZ Avis", importance_choisie="faible")
    lue = routeur_tickets.put_ticket_correctif(ticket_id, corps, BackgroundTasks(), session=s, admin=acc, scope=GLOBAL)
    assert (lue["titre"], lue["importance_choisie"], lue["echeance_le"]) == ("ZZ Avis", "faible", "2027-01-17")
    assert [(a["actor"], a["action"]) for a in audits] == [
        ("tech.test", "ticket_correctif_importance"), ("tech.test", "ticket_correctif_fiche")]


def test_v1_ticket_et_jeton_supprimes_juste_apres_le_commit(fiche, monkeypatch):
    s, _, audits, ticket, _ = fiche
    reference, ticket_id = ticket.reference, ticket.id
    jeton = ApiToken(nom="ZZ Outil", token_hash="zz", prefixe="zz", source="zz", droits="correctifs_ecriture", portee_globale=True,
                     expire_le=date.today() + timedelta(days=30), cree_par="tech.test", confirmation_requise=False)
    s.add(jeton)
    s.commit()
    s.refresh(jeton)
    monkeypatch.setattr(api_v1, "audit", svc.audit)
    monkeypatch.setattr(api_v1, "client_ip", lambda _r: None)
    _tout_supprimer_apres_commit(monkeypatch, s, TicketComment, TicketCorrectif, Ticket, ApiToken)
    auth = ApiAuth(token=jeton, scope=GLOBAL, droits=frozenset({"correctifs_ecriture"}))
    corps = routeur_tickets.CorrectifFicheUpdate(titre="ZZ Avis")
    rendu = api_v1.put_ticket_correctif_v1(None, corps, BackgroundTasks(), reference=reference, dry_run=False, auth=auth, session=s)
    assert rendu == {"simulation": False, "resultat": "modifie", "id": ticket_id, "reference": reference}
    assert [(a["actor"], a["action"]) for a in audits] == [
        ("api:ZZ Outil", "ticket_correctif_fiche"), ("api:ZZ Outil", "api_ticket_correctif_maj")]


def test_commit_en_echec_aucune_trace(fiche, monkeypatch):
    s, _, audits, _, modifier = fiche

    def echec():
        raise RuntimeError("ZZ base indisponible")

    monkeypatch.setattr(s, "commit", echec)
    with pytest.raises(RuntimeError):
        modifier(titre="ZZ Avis", importance_choisie="faible")
    assert audits == []


def _confirmation(cible, statut="en_attente", operation="ticket_correctif.modifier"):
    n = datetime(2026, 12, 22, 10, 0)
    return Confirmation(id=secrets.token_hex(16), token_id=1, delegation_id=1, account_id=1, jti="zz", operation=operation, cible=cible,
                        contenu={"lien": LIEN}, empreinte="0" * 64, version_contrat="1", statut=statut, cree_le=n,
                        expire_le=n + timedelta(minutes=5))


@pytest.fixture()
def anonymisable(fiche, monkeypatch):
    from app import attachments, integration, purge
    monkeypatch.setattr(attachments, "planifier_purge_attachments", lambda *a, **k: None)
    monkeypatch.setattr(integration, "retirer_liens", lambda *a, **k: None)
    monkeypatch.setattr(purge, "delai_grace", lambda _s: 0)
    monkeypatch.setattr(purge, "deplacer_en_attente", lambda *_a: None)
    return fiche


def test_anonymisation_annule_toutes_les_confirmations_en_attente_du_ticket(anonymisable):
    s, _, audits, ticket, _ = anonymisable
    ref = ticket.reference
    visees = [_confirmation(f"tickets/{ref}/correctif"), _confirmation(f"tickets/{ref}/securite", operation="ticket_securite_dossier.modifier"),
              _confirmation(f"tickets/{ref}/securite/niveau", operation="ticket_securite_niveau.qualifier"),
              _confirmation(f"tickets/{ref}/pieces-jointes/7", operation="piece_jointe_suppression.supprimer")]
    autres = [_confirmation(f"tickets/{ref}0/correctif"), _confirmation("users/zz")]
    s.add_all(visees + autres)
    s.commit()
    assert svc.anonymiser_ticket(s, ticket) is True
    s.commit()
    audits = [{"action": t.action, "target": t.target, "detail": t.detail} for t in s.exec(select(AuditAttente)).all()]
    assert {(c.statut, c.motif, c.contenu, c.cible) for c in visees} == {("annulee", "situation_modifiee", None, "")}
    assert all(c.statut == "en_attente" and c.contenu for c in autres)
    assert sorted(a["target"] for a in audits) == sorted(f"confirmations/{c.id}" for c in visees)
    assert {a["action"] for a in audits} == {"confirmation_annulee"} and "exemple.test" not in str(audits)


@pytest.mark.parametrize("chemin", ["salarie", "tickets_clos"])
def test_chaque_purge_annule_les_confirmations_de_tous_ses_tickets(anonymisable, chemin):
    s, acc, _, ticket, _ = anonymisable
    second = svc.creer_ticket(s, acc, nature_code="correctif_securite", titre="ZZ Second")
    confs = [_confirmation(f"tickets/{t.reference}/correctif") for t in (ticket, second)]
    for t in (ticket, second):
        t.user_id, t.statut, t.ferme_le = 77, "ferme", datetime(2020, 1, 1)
        s.add(t)
    s.add_all(confs)
    s.commit()
    faits = svc.purger_tickets_salarie(s, 77) if chemin == "salarie" else svc.purger_tickets_clos(s, "zz")
    s.commit()
    assert faits == 2 and all(c.statut == "annulee" and c.contenu is None for c in confs)


def test_carte_de_confirmation_liste_les_champs_effaces():
    lignes = {ligne["champ"]: ligne["valeur"] for ligne in confirmation_regles.recapitulatif(
        "ticket_correctif.modifier",
        {"reference": "TKT-2026-0001", "champs_modifies": ["lien", "titre"], "lien": None, "titre": "ZZ Avis"})}
    assert lignes["champs_modifies"] == "lien, titre"
    assert lignes["lien"] is None and lignes["titre"] == "ZZ Avis"
