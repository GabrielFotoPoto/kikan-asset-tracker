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

"""Regroupement de campagne : empreinte (HMAC, jamais l'objet ni l'adresse), normalisation de l'objet, fenetre reglable (0 par
defaut, refus d'une valeur hors bornes) et notes plafonnees. Sans base de donnees : la session est un objet factice. La
concurrence, les droits et l'anonymisation reels sont dans tests/campagne_check.py. Donnees fictives uniquement. ASCII strict :
les caracteres accentues sont ecrits en echappements unicode."""
import os
import secrets
from datetime import datetime
from types import SimpleNamespace

os.environ.setdefault("KIKAN_SECRET_KEY", secrets.token_urlsafe(48))

import pytest  # noqa: E402

from app import campagnes  # noqa: E402
from app.models import TicketComment, TicketMailRegroupe  # noqa: E402

DOMAINE = "exemple.test"


@pytest.mark.parametrize("brut, attendu", [
    ("Facture impayee", "facture impayee"),
    ("RE : TR: Facture   IMPAYEE !!", "facture impayee"),
    ("Fwd: re: Facture impayee", "facture impayee"),
    ("Facture impay\u00e9e", "facture impayee"),
    ("  FACTURE-impayee... ", "facture impayee"),
    ("", ""),
    (None, ""),
])
def test_normaliser_objet(brut, attendu):
    assert campagnes.normaliser_objet(brut) == attendu


def test_un_numero_dans_l_objet_distingue_deux_demandes():
    assert campagnes.normaliser_objet("Ecran du poste 12 eteint") != campagnes.normaliser_objet("Ecran du poste 15 eteint")


@pytest.mark.parametrize("objet, ok", [
    ("facture impayee regularisez", True),
    ("panne pc", False),
    ("demande par e mail", False),
    ("", False),
])
def test_objet_regroupable(objet, ok):
    assert campagnes.objet_regroupable(objet) is ok


@pytest.mark.parametrize("adresse, domaine", [
    ("alice@Exemple.TEST", "exemple.test"), ("a@b@exemple.test", "exemple.test"), ("sans-arobase", None), ("", None),
    (None, None), ("alice@", None),
])
def test_domaine_expediteur(adresse, domaine):
    assert campagnes.domaine_expediteur(adresse) == domaine


def test_empreinte_stable_hexadecimale_et_sans_texte_en_clair():
    e = campagnes.calculer_empreinte(3, DOMAINE, "facture impayee regularisez")
    assert e == campagnes.calculer_empreinte(3, DOMAINE, "facture impayee regularisez")
    assert len(e) == 64 and all(c in "0123456789abcdef" for c in e)
    assert "facture" not in e and DOMAINE not in e


def test_empreinte_depend_de_l_entite_du_domaine_et_de_l_objet():
    base = campagnes.calculer_empreinte(3, DOMAINE, "facture impayee regularisez")
    assert base != campagnes.calculer_empreinte(4, DOMAINE, "facture impayee regularisez")
    assert base != campagnes.calculer_empreinte(None, DOMAINE, "facture impayee regularisez")
    assert base != campagnes.calculer_empreinte(3, "autre.test", "facture impayee regularisez")
    assert base != campagnes.calculer_empreinte(3, DOMAINE, "facture impayee regularisez bis")


def test_empreinte_sans_ambiguite_entre_champs():
    # Le separateur interdit qu'un objet "b c" derriere un domaine "a" egale un objet "c" derriere un domaine "a b".
    assert campagnes.calculer_empreinte(1, "a", "b c") != campagnes.calculer_empreinte(1, "a b", "c")


def test_empreinte_depend_de_la_cle_du_serveur(monkeypatch):
    from app import auth
    avant = campagnes.calculer_empreinte(1, DOMAINE, "facture impayee regularisez")
    monkeypatch.setattr(auth, "SECRET", auth.SECRET + "-autre")
    assert campagnes.calculer_empreinte(1, DOMAINE, "facture impayee regularisez") != avant


def reglage(monkeypatch, valeur):
    monkeypatch.setattr(campagnes.appsettings, "get", lambda _session, _cle: valeur)


@pytest.mark.parametrize("brut, attendu", [
    (None, 48), ("0", 0), ("24", 24), ("48", 48), ("72", 72), ("23", 0), ("73", 0), ("abc", 0), ("-5", 0), ("", 0),
])
def test_fenetre_48_h_si_jamais_ecrite_et_hors_bornes_vaut_desactive(monkeypatch, brut, attendu):
    reglage(monkeypatch, brut)
    assert campagnes.fenetre_heures(None) == attendu


@pytest.mark.parametrize("brut, attendu", [
    (None, 5), ("1", 1), ("5", 5), ("50", 50), ("0", 5), ("51", 5), ("abc", 5), ("-2", 5), ("", 5),
])
def test_seuil_5_par_defaut_et_valeur_illisible_vaut_le_defaut(monkeypatch, brut, attendu):
    reglage(monkeypatch, brut)
    assert campagnes.seuil_mails(None) == attendu


class SessionFactice:
    def __init__(self, nature=None):
        self.ajouts = []
        self.nature = nature

    def add(self, objet):
        self.ajouts.append(objet)

    def flush(self):
        pass

    def exec(self, _requete):
        return SimpleNamespace(first=lambda: self.nature)


def appel(session, **surcharge):
    args = dict(canal="email", signaler_securite=False, nature_code="autre", criticite="moyenne",
                titre="Facture impayee regularisez", adresse_demandeur=f"alice@{DOMAINE}", entite_id=1)
    args.update(surcharge)
    return campagnes.empreinte_du_mail(session, **args)


def nature(signale=False, actif=True):
    return SimpleNamespace(code="autre", signale_securite=signale, actif=actif)


def test_aucune_empreinte_quand_le_regroupement_est_desactive(monkeypatch):
    reglage(monkeypatch, "0")
    assert appel(SessionFactice(nature())) is None


def test_empreinte_d_un_mail_ordinaire(monkeypatch):
    reglage(monkeypatch, "48")
    assert appel(SessionFactice(nature())) == campagnes.calculer_empreinte(1, DOMAINE, "facture impayee regularisez")


@pytest.mark.parametrize("surcharge", [
    {"canal": "api"}, {"canal": "portail"}, {"signaler_securite": True}, {"adresse_demandeur": None},
    {"adresse_demandeur": "sans-arobase"}, {"titre": "Panne PC"}, {"titre": "Demande par e-mail"}, {"criticite": "extreme"},
])
def test_mails_jamais_regroupes(monkeypatch, surcharge):
    reglage(monkeypatch, "48")
    assert appel(SessionFactice(nature()), **surcharge) is None


@pytest.mark.parametrize("nat", [None, nature(signale=True), nature(actif=False)])
def test_nature_de_securite_inconnue_ou_inactive_jamais_regroupee(monkeypatch, nat):
    reglage(monkeypatch, "48")
    assert appel(SessionFactice(nat)) is None


def parent_factice(nb):
    return SimpleNamespace(id=7, nb_mails=nb, maj_le=None)


def test_regrouper_compte_un_mail_ajoute_une_note_interne_sans_adresse_ni_objet():
    session, parent = SessionFactice(), parent_factice(1)
    n = campagnes.regrouper(session, parent, systeme="zz", externe_id="ZZ-1", nature_code="autre", criticite="haute",
                            now=datetime(2026, 12, 9, 10, 30))
    assert n == 2 and parent.nb_mails == 2
    mails = [o for o in session.ajouts if isinstance(o, TicketMailRegroupe)]
    notes = [o for o in session.ajouts if isinstance(o, TicketComment)]
    assert len(mails) == 1 and mails[0].externe_id == "ZZ-1" and mails[0].ticket_id == 7
    assert len(notes) == 1 and notes[0].interne is True and notes[0].auteur_account_id is None
    assert "n\u00b02" in notes[0].contenu and "2026-12-09 10:30 UTC" in notes[0].contenu
    assert DOMAINE not in notes[0].contenu and "alice" not in notes[0].contenu


def test_notes_plafonnees_le_compteur_continue():
    session, parent = SessionFactice(), parent_factice(campagnes.NOTES_MAX - 1)
    campagnes.regrouper(session, parent, systeme="zz", externe_id="A", nature_code="autre", criticite="moyenne")
    assert parent.nb_mails == campagnes.NOTES_MAX
    assert len([o for o in session.ajouts if isinstance(o, TicketComment)]) == 1
    campagnes.regrouper(session, parent, systeme="zz", externe_id="B", nature_code="autre", criticite="moyenne")
    notes = [o for o in session.ajouts if isinstance(o, TicketComment)]
    assert parent.nb_mails == campagnes.NOTES_MAX + 1 and len(notes) == 2 and "compteur" in notes[1].contenu
    campagnes.regrouper(session, parent, systeme="zz", externe_id="C", nature_code="autre", criticite="moyenne")
    assert parent.nb_mails == campagnes.NOTES_MAX + 2
    assert len([o for o in session.ajouts if isinstance(o, TicketComment)]) == 2
    assert len([o for o in session.ajouts if isinstance(o, TicketMailRegroupe)]) == 3


def test_regrouper_ne_touche_ni_nature_ni_criticite_ni_niveau_de_securite():
    parent = SimpleNamespace(id=1, nb_mails=1, maj_le=None, nature_code="autre", criticite="moyenne", niveau_securite="aucun")
    campagnes.regrouper(SessionFactice(), parent, systeme="zz", externe_id="A", nature_code="perte_vol_materiel", criticite="critique")
    assert (parent.nature_code, parent.criticite, parent.niveau_securite) == ("autre", "moyenne", "aucun")
