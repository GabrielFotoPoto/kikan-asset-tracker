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
from datetime import date, datetime

os.environ.setdefault("KIKAN_SECRET_KEY", secrets.token_urlsafe(48))
os.environ.setdefault("KIKAN_ENV", "development")

import pytest  # noqa: E402
from fastapi import HTTPException  # noqa: E402
from sqlmodel import select  # noqa: E402

from app import confirmation_regles, correctifs, tickets as svc  # noqa: E402
from app.models import Ticket, TicketComment, TicketCorrectif  # noqa: E402
from tests.test_correctifs_nature_delais import session_db as base_correctifs  # noqa: E402,F401

OUVERTURE = datetime(2026, 12, 18, 10, 0, 0)
LIEN = "https://editeur.exemple.test/avis/ZZ-2026-1?lang=fr#details"


@pytest.fixture()
def fiche(base_correctifs, monkeypatch):  # noqa: F811
    s, acc, audits = base_correctifs
    monkeypatch.setattr(svc, "utcnow", lambda: OUVERTURE)
    monkeypatch.setattr(correctifs, "audit", svc.audit)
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


@pytest.mark.parametrize("lien", [
    "http://editeur.exemple.test/avis", "javascript:alert(1)", "//editeur.exemple.test/avis", "editeur.exemple.test",
    "https://", "https:///avis", "https://zz:zz@editeur.exemple.test/", "https://zz@editeur.exemple.test/",
    "https://editeur.exemple.test\\@autre.exemple.test/", "https://editeur.exemple.test/a b",
    "https://editeur.exemple.test/a\nb", "https://editeur.exemple.test/a\x00b", "https://editeur.exemple.test/\u202eb",
    "https://editeur.exemple.test:abc/", "https://editeur.exemple.test:99999/", "https://[::1/",
    "https://editeur.exemple.test/" + "a" * 480,
])
def test_lien_refuse_rien_n_est_ecrit(fiche, lien):
    s, _, audits, ticket, modifier = fiche
    assert _refus(modifier, lien=lien, titre="ZZ jamais ecrit") == 422
    assert correctifs.lire_fiche(s, ticket)["titre"] is None
    assert audits == []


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


def test_carte_de_confirmation_liste_les_champs_effaces():
    lignes = {ligne["champ"]: ligne["valeur"] for ligne in confirmation_regles.recapitulatif(
        "ticket_correctif.modifier",
        {"reference": "TKT-2026-0001", "champs_modifies": ["lien", "titre"], "lien": None, "titre": "ZZ Avis"})}
    assert lignes["champs_modifies"] == "lien, titre"
    assert lignes["lien"] is None and lignes["titre"] == "ZZ Avis"
