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

"""Anti-inondation des notifications (lot 3 phishing de masse) : quotas par categorie, accuses, regroupement, audit horaire."""
import os
import secrets

os.environ.setdefault("KIKAN_SECRET_KEY", secrets.token_urlsafe(48))

import pytest  # noqa: E402

from app import anti_flood as af  # noqa: E402
from app import tickets  # noqa: E402


class Horloge:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


@pytest.fixture(autouse=True)
def etat_propre(monkeypatch):
    for variable, *_ in af.REGLAGES.values():
        monkeypatch.delenv(variable, raising=False)
    horloge = Horloge()
    monkeypatch.setattr(af.time, "monotonic", horloge)
    traces = []
    monkeypatch.setattr(af, "audit", lambda acteur, action, **kw: traces.append((acteur, action, kw)))
    af.reinitialiser()
    yield horloge, traces
    af.reinitialiser()


def test_reglages_defaut_bornes_et_valeur_invalide(monkeypatch):
    assert af.reglage("tickets_email") == 20
    assert af.reglage(af.INCIDENT) == 30
    monkeypatch.setenv("KIKAN_TICKETS_EMAIL_MAX_PAR_HEURE", "5")
    assert af.reglage("tickets_email") == 5
    monkeypatch.setenv("KIKAN_TICKETS_EMAIL_MAX_PAR_HEURE", "999999")
    assert af.reglage("tickets_email") == 1000
    monkeypatch.setenv("KIKAN_TICKETS_EMAIL_MAX_PAR_HEURE", "abc")
    assert af.reglage("tickets_email") == 20
    monkeypatch.setenv("KIKAN_TICKETS_EMAIL_MAX_PAR_HEURE", "0")
    assert af.reglage("tickets_email") == 0   # 0 = pas de plafond par expediteur
    monkeypatch.setenv("KIKAN_ALERTES_BRUIT_MAX_PAR_HEURE", "0")
    assert af.reglage(af.BRUIT_IT) == 1   # un seau ne peut pas etre ferme : minimum 1


def test_un_email_par_ticket_destinataire_et_categorie_puis_de_nouveau_apres_10_min(etat_propre):
    horloge, _ = etat_propre
    assert af.autoriser_notification(1, "A@exemple.test", af.SALARIE)
    assert not af.autoriser_notification(1, "a@exemple.test ", af.SALARIE)   # casse et espaces ignores
    assert af.autoriser_notification(2, "a@exemple.test", af.SALARIE)         # autre ticket
    assert af.autoriser_notification(1, "b@exemple.test", af.SALARIE)         # autre destinataire
    horloge.t += af.COOLDOWN_TICKET_SEC + 1
    assert af.autoriser_notification(1, "a@exemple.test", af.SALARIE)


def test_un_accuse_par_salarie_et_par_fenetre_sans_toucher_un_autre_salarie(etat_propre, monkeypatch):
    horloge, _ = etat_propre
    assert af.autoriser_notification(1, "alice@exemple.test", af.ACCUSE)
    for ticket in range(2, 30):   # rafale de tickets du meme salarie : aucun accuse de plus
        assert not af.autoriser_notification(ticket, "alice@exemple.test", af.ACCUSE)
    assert af.autoriser_notification(40, "bob@exemple.test", af.ACCUSE)       # autre salarie non impacte
    horloge.t += 59 * 60
    assert not af.autoriser_notification(41, "alice@exemple.test", af.ACCUSE)
    horloge.t += 2 * 60
    assert af.autoriser_notification(42, "alice@exemple.test", af.ACCUSE)     # fenetre de 60 min ecoulee
    monkeypatch.setenv("KIKAN_ACCUSE_FENETRE_MIN", "5")
    assert af.autoriser_notification(50, "carol@exemple.test", af.ACCUSE)
    horloge.t += 6 * 60
    assert af.autoriser_notification(51, "carol@exemple.test", af.ACCUSE)     # fenetre reglable


def test_un_accuse_n_ecrase_pas_un_message_de_resolution_du_meme_ticket(etat_propre):
    assert af.autoriser_notification(1, "alice@exemple.test", af.ACCUSE)
    assert af.autoriser_notification(1, "alice@exemple.test", af.SALARIE)


def test_plafond_global_des_accuses_ne_prive_pas_les_autres_mails_aux_salaries(etat_propre, monkeypatch):
    _, traces = etat_propre
    monkeypatch.setenv("KIKAN_ACCUSES_MAX_PAR_HEURE", "3")
    envoyes = sum(af.autoriser_notification(i, f"u{i}@exemple.test", af.ACCUSE) for i in range(10))
    assert envoyes == 3
    assert af.autoriser_notification(99, "u99@exemple.test", af.SALARIE)      # reponse de l'informatique : autre seau
    assert ("systeme", "notifications_plafond") in [(a, b) for a, b, _ in traces]


def test_accuse_refuse_pour_plafond_global_ne_consomme_pas_la_fenetre_du_salarie(etat_propre, monkeypatch):
    horloge, _ = etat_propre
    monkeypatch.setenv("KIKAN_ACCUSES_MAX_PAR_HEURE", "1")
    assert af.autoriser_notification(1, "u1@exemple.test", af.ACCUSE)
    assert not af.autoriser_notification(2, "u2@exemple.test", af.ACCUSE)     # seau plein
    horloge.t += af.HEURE_SEC + 1
    assert af.autoriser_notification(3, "u2@exemple.test", af.ACCUSE)         # u2 n'a pas ete penalise


def test_incident_toujours_alerte_sous_rafale_de_bruit_et_de_signalements(etat_propre, monkeypatch):
    monkeypatch.setenv("KIKAN_ALERTES_BRUIT_MAX_PAR_HEURE", "5")
    monkeypatch.setenv("KIKAN_ALERTES_SIGNALE_MAX_PAR_HEURE", "5")
    bruit = sum(af.autoriser_notification(i, "it@exemple.test", af.BRUIT_IT) for i in range(500))
    signales = sum(af.autoriser_notification(1000 + i, "it@exemple.test", af.SIGNALE) for i in range(500))
    assert (bruit, signales) == (5, 5)
    assert af.autoriser_notification(5000, "it@exemple.test", af.INCIDENT)    # vrai incident : quota reserve intact
    assert af.autoriser_notification(5001, "autre-it@exemple.test", af.INCIDENT)


def test_incident_apres_signalement_du_meme_ticket_dans_les_10_minutes(etat_propre):
    assert af.autoriser_notification(7, "it@exemple.test", af.SIGNALE)
    assert af.autoriser_notification(7, "it@exemple.test", af.INCIDENT)       # le delai de 10 min est par categorie
    assert not af.autoriser_notification(7, "it@exemple.test", af.INCIDENT)


def test_le_quota_se_libere_apres_une_heure(etat_propre, monkeypatch):
    horloge, _ = etat_propre
    monkeypatch.setenv("KIKAN_ALERTES_BRUIT_MAX_PAR_HEURE", "2")
    assert [af.autoriser_notification(i, "it@exemple.test", af.BRUIT_IT) for i in range(3)] == [True, True, False]
    horloge.t += af.HEURE_SEC + 1
    assert af.autoriser_notification(10, "it@exemple.test", af.BRUIT_IT)


def test_une_alerte_par_campagne_destinataire_et_categorie(etat_propre):
    horloge, _ = etat_propre
    assert af.autoriser_notification(1, "it@exemple.test", af.SIGNALE, regroupement="campagne-9")
    for ticket in range(2, 25):   # 23 autres tickets de la meme campagne : aucune alerte de plus
        assert not af.autoriser_notification(ticket, "it@exemple.test", af.SIGNALE, regroupement="campagne-9")
    assert af.autoriser_notification(60, "it@exemple.test", af.SIGNALE, regroupement="campagne-10")   # autre campagne
    assert af.autoriser_notification(61, "it@exemple.test", af.INCIDENT, regroupement="campagne-9")   # escalade : alerte
    assert af.autoriser_notification(62, "autre-it@exemple.test", af.SIGNALE, regroupement="campagne-9")
    horloge.t += af.CAMPAGNE_FENETRE_SEC + 1
    assert af.autoriser_notification(63, "it@exemple.test", af.SIGNALE, regroupement="campagne-9")


def test_audit_du_plafond_au_plus_une_fois_par_heure_sans_adresse(etat_propre, monkeypatch):
    horloge, traces = etat_propre
    monkeypatch.setenv("KIKAN_ALERTES_BRUIT_MAX_PAR_HEURE", "1")
    for i in range(50):
        af.autoriser_notification(i, "it@exemple.test", af.BRUIT_IT)
    assert len(traces) == 1
    acteur, action, kw = traces[0]
    assert (acteur, action, kw["target"]) == ("systeme", "notifications_plafond", af.BRUIT_IT)
    assert "@" not in repr(traces) and "exemple.test" not in repr(traces)
    horloge.t += af.HEURE_SEC + 1
    for i in range(100, 120):
        af.autoriser_notification(i, "it@exemple.test", af.BRUIT_IT)
    assert len(traces) == 2
    assert "refus_non_traces=48" in traces[1][2]["detail"]   # les refus non traces restent comptes


def test_tracer_plafond_une_cible_ne_masque_pas_une_autre(etat_propre):
    _, traces = etat_propre
    assert af.tracer_plafond("ticket_plafond_email", "salarie#1", "plafond=20/h")
    assert not af.tracer_plafond("ticket_plafond_email", "salarie#1", "plafond=20/h")
    assert af.tracer_plafond("ticket_plafond_email", "salarie#2", "plafond=20/h")
    assert len(traces) == 2


def test_categorie_alerte_securite():
    assert tickets.categorie_alerte_securite(tickets.EVT_INCIDENT) == af.INCIDENT
    assert tickets.categorie_alerte_securite(tickets.EVT_SIGNALE) == af.SIGNALE
    assert tickets.categorie_alerte_securite("Signalement s\u00e9curit\u00e9 (API)") == af.SIGNALE


def test_alerte_securite_reelle_partie_sous_rafale_de_bruit_informatique(etat_propre, monkeypatch):
    """De bout en bout cote service : le seau du bruit est plein, l'alerte d'incident part quand meme."""
    envoyes = []

    class FauxMailer:
        @staticmethod
        def load_config(_session):
            return type("Cfg", (), {"actif": True, "pret": True})()

        @staticmethod
        def send(_cfg, destinataires, sujet, corps):
            envoyes.append((tuple(destinataires), sujet))

        @staticmethod
        def public_url():
            return ""

    class FausseSession:
        def __init__(self, *_a, **_k):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *_a):
            return False

    monkeypatch.setattr(tickets, "mailer", FauxMailer)
    monkeypatch.setattr(tickets, "Session", FausseSession)
    for i in range(100):
        tickets.notifier_it_en_fond(i, f"TKT-{i}", "moyenne", "Nouvelle r\u00e9ponse du salari\u00e9", ["it@exemple.test"])
    assert len(envoyes) == 30   # plafond historique de 30 par heure conserve pour le bruit
    tickets.alerter_securite_en_fond(500, "TKT-500", "haute", tickets.EVT_INCIDENT, ["it@exemple.test"])
    assert len(envoyes) == 31 and "TKT-500" in envoyes[-1][1]


def test_une_alerte_envoyee_a_plusieurs_comptes_informatique_use_un_seul_emplacement(etat_propre, monkeypatch):
    monkeypatch.setenv("KIKAN_ALERTES_INCIDENT_MAX_PAR_HEURE", "3")
    comptes = [f"it{i}@exemple.test" for i in range(10)]
    for ticket in (1, 2, 3):   # trois incidents, chacun adresse aux dix comptes : trois emplacements, pas trente
        assert all(af.autoriser_notification(ticket, c, af.INCIDENT) for c in comptes)
    assert not any(af.autoriser_notification(4, c, af.INCIDENT) for c in comptes)   # le quatrieme est refuse pour tous


def test_la_categorie_d_un_incident_confirme_vient_de_la_regle_de_montee():
    evenement = tickets.evenement_montee_securite("signale", "incident")
    assert tickets.categorie_alerte_securite(evenement) == af.INCIDENT
    assert tickets.categorie_alerte_securite(tickets.evenement_montee_securite("aucun", "signale")) == af.SIGNALE


def test_la_purge_ne_balaie_pas_a_chaque_appel(etat_propre, monkeypatch):
    horloge, _ = etat_propre
    monkeypatch.setattr(af, "PURGE_SEUIL", 5)
    for i in range(20):
        af.autoriser_notification(i, f"u{i}@exemple.test", af.SALARIE)
    horloge.t += af.COOLDOWN_TICKET_SEC + 1
    af.autoriser_notification(100, "x@exemple.test", af.SALARIE)   # purge : les entrees expirees disparaissent
    assert len(af._ECHEANCES) <= 3
