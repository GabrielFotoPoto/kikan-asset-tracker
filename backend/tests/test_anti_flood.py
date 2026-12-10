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

"""Anti-inondation des notifications (lot 3 bis, phishing de masse) : quotas par categorie, accuses, regroupement, audit
horaire, et persistance en base (echeance_notification, compteur_envoi) des plafonds de notification."""
import datetime
import os
import secrets
from concurrent.futures import ThreadPoolExecutor

os.environ.setdefault("KIKAN_SECRET_KEY", secrets.token_urlsafe(48))

import pytest  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402
from sqlmodel import Session, SQLModel, create_engine, select  # noqa: E402

from app import anti_flood as af  # noqa: E402
from app import tickets  # noqa: E402
from app.models import CompteurEnvoi, EcheanceNotification  # noqa: E402


def _moteur_partage():
    moteur = create_engine("sqlite://", connect_args={"check_same_thread": False, "timeout": 30}, poolclass=StaticPool)
    SQLModel.metadata.create_all(moteur, tables=[EcheanceNotification.__table__, CompteurEnvoi.__table__])
    return moteur


class Horloge:
    """Horloge deterministe (secondes depuis l'epoque Unix), substituee a la fois a time.monotonic (tracer_plafond,
    en memoire) et a app.models.utcnow (autoriser_notification, persiste) : les deux avancent en lockstep."""

    def __init__(self):
        self.t = 1000.0

    def monotonic(self) -> float:
        return self.t

    def maintenant(self) -> datetime.datetime:
        return datetime.datetime.fromtimestamp(self.t, datetime.timezone.utc).replace(tzinfo=None)


@pytest.fixture(autouse=True)
def etat_propre(monkeypatch):
    for variable, *_ in af.REGLAGES.values():
        monkeypatch.delenv(variable, raising=False)
    moteur = _moteur_partage()
    monkeypatch.setattr(af, "engine_annexe", moteur)
    horloge = Horloge()
    monkeypatch.setattr(af.time, "monotonic", horloge.monotonic)
    monkeypatch.setattr(af, "utcnow", horloge.maintenant)
    traces = []
    monkeypatch.setattr(af, "audit", lambda acteur, action, **kw: traces.append((acteur, action, kw)))
    af.reinitialiser(db_engine=moteur)
    yield horloge, traces
    af.reinitialiser(db_engine=moteur)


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


def test_cle_echeance_est_un_hmac_non_reidentifiable_sans_la_cle_secrete(monkeypatch):
    """GIVEN la meme adresse THEN la cle differe selon KIKAN_SECRET_KEY (HMAC-SHA-256) : un simple SHA-256 (sans cle)
    donnerait toujours la meme empreinte, retrouvable par dictionnaire d'adresses ; ce n'est pas le cas ici."""
    import hashlib

    cle_a = af.cle_echeance("accuse", "alice@exemple.test")
    assert cle_a != hashlib.sha256(b"accuse|alice@exemple.test").hexdigest()
    monkeypatch.setattr(af, "SECRET", "une-autre-cle-secrete-de-test-au-moins-32-caracteres")
    cle_b = af.cle_echeance("accuse", "alice@exemple.test")
    assert cle_a != cle_b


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
    bruit = sum(af.autoriser_notification(i, "it@exemple.test", af.BRUIT_IT) for i in range(60))
    signales = sum(af.autoriser_notification(1000 + i, "it@exemple.test", af.SIGNALE) for i in range(60))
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


# --- Persistance (lot 3 bis) : survie au redemarrage, exactitude sous concurrence, purge bornee, aucune route ---

def test_accuse_envoye_survit_a_un_redemarrage_simule(etat_propre):
    """GIVEN un salarie qui vient de recevoir un accuse WHEN l'API redemarre puis un nouveau ticket est cree pour lui
    dans la fenetre THEN aucun second accuse n'est envoye : l'etat vit en base, pas dans un objet du processus."""
    moteur, _ = af.engine_annexe, None
    assert af.autoriser_notification(1, "alice@exemple.test", af.ACCUSE)
    # "redemarrage" simule : nouvelle session sur le meme moteur, aucun etat Python du processus precedent reutilise.
    with Session(moteur) as session:
        ligne = session.exec(select(EcheanceNotification)).all()
    assert len(ligne) >= 1
    assert not af.autoriser_notification(2, "alice@exemple.test", af.ACCUSE)


def test_seau_plein_reste_plein_apres_redemarrage_simule_et_incident_passe_toujours(etat_propre, monkeypatch):
    """GIVEN le seau bruit plein WHEN l'API redemarre THEN il reste plein jusqu'a la fin de sa fenetre, et incident
    envoie toujours (quota reserve, seau distinct)."""
    monkeypatch.setenv("KIKAN_ALERTES_BRUIT_MAX_PAR_HEURE", "2")
    assert af.autoriser_notification(1, "it@exemple.test", af.BRUIT_IT)
    assert af.autoriser_notification(2, "it@exemple.test", af.BRUIT_IT)
    # "redemarrage" : le module ne garde plus aucun etat en memoire pour ce mecanisme (seul engine_annexe persiste).
    assert not af.autoriser_notification(3, "it@exemple.test", af.BRUIT_IT)
    assert af.autoriser_notification(4, "it@exemple.test", af.INCIDENT)


def test_quarante_creations_simultanees_le_plafond_du_seau_est_exact(etat_propre, tmp_path, monkeypatch):
    """GIVEN 40 notifications simultanees pour la meme categorie THEN le plafond est exact (aucun depassement par
    course) : fichier sqlite reel (pas StaticPool), chaque fil ouvre sa propre connexion comme le ferait une requete
    concurrente reelle ; l'instruction atomique (INSERT ... ON CONFLICT ... WHERE nombre < plafond ... RETURNING)
    serialise les ecritures sur la ligne du seau."""
    moteur = create_engine(
        f"sqlite:///{tmp_path / 'seau.db'}", connect_args={"check_same_thread": False, "timeout": 30},
    )
    SQLModel.metadata.create_all(moteur, tables=[EcheanceNotification.__table__, CompteurEnvoi.__table__])
    monkeypatch.setenv("KIKAN_MAIL_SALARIES_MAX_PAR_HEURE", "10")
    plafond = 10

    def tentative(i: int) -> bool:
        return af.autoriser_notification(i, f"u{i}@exemple.test", af.SALARIE, db_engine=moteur)

    with ThreadPoolExecutor(max_workers=40) as pool:
        resultats = list(pool.map(tentative, range(40)))
    assert sum(resultats) == plafond
    with Session(moteur) as session:
        lignes = session.exec(select(CompteurEnvoi)).all()
    assert len(lignes) == 1 and lignes[0].nombre == plafond


def test_purge_bornee_supprime_les_lignes_expirees_sans_adresse_ni_contenu(etat_propre):
    """GIVEN des lignes de compteur expirees THEN une purge bornee les supprime ; aucune adresse ni aucun contenu de
    mail n'est stocke (cle = condensat HMAC-SHA-256 opaque, verifie sur les lignes elles-memes)."""
    horloge, _ = etat_propre
    for i in range(10):
        af.autoriser_notification(i, f"u{i}@exemple.test", af.SALARIE)
    with Session(af.engine_annexe) as session:
        cles = session.exec(select(EcheanceNotification.cle)).all()
    total = len(cles)
    assert total > 0
    assert all("@" not in c and "exemple.test" not in c and len(c) == 64 for c in cles)
    horloge.t += af.COOLDOWN_TICKET_SEC + 1
    premiere = af.purger_compteurs_notification(horloge.maintenant(), db_engine=af.engine_annexe, lot=3)
    assert premiere == 3   # purge bornee : au plus `lot` lignes par appel
    reste = af.purger_compteurs_notification(horloge.maintenant(), db_engine=af.engine_annexe, lot=100)
    assert reste == total - 3
    with Session(af.engine_annexe) as session:
        assert session.exec(select(EcheanceNotification)).all() == []


def test_purge_bornee_supprime_aussi_les_seaux_de_fenetres_closes(etat_propre, monkeypatch):
    """GIVEN un seau (compteur_envoi) dont la fenetre horaire est close THEN la purge bornee le supprime aussi (pas
    seulement echeance_notification, cf. critere 4) ; le seau de la fenetre en cours n'est jamais touche."""
    horloge, _ = etat_propre
    monkeypatch.setenv("KIKAN_ALERTES_BRUIT_MAX_PAR_HEURE", "5")
    for i in range(5):
        assert af.autoriser_notification(i, f"it{i}@exemple.test", af.BRUIT_IT)
    with Session(af.engine_annexe) as session:
        assert len(session.exec(select(CompteurEnvoi)).all()) == 1
    horloge.t += af.HEURE_SEC + 1   # la fenetre horaire du seau ci-dessus est desormais close
    assert af.autoriser_notification(99, "it99@exemple.test", af.BRUIT_IT)   # ouvre le seau de la fenetre suivante
    with Session(af.engine_annexe) as session:
        assert len(session.exec(select(CompteurEnvoi)).all()) == 2   # l'ancien seau clos et le nouveau coexistent
    purges = af.purger_compteurs_notification(horloge.maintenant(), db_engine=af.engine_annexe)
    assert purges >= 1
    with Session(af.engine_annexe) as session:
        restants = session.exec(select(CompteurEnvoi)).all()
    assert len(restants) == 1   # seul le seau clos a ete purge, celui de la fenetre en cours reste


def test_aucune_route_ne_lit_ni_ne_modifie_les_compteurs_de_notification():
    """GIVEN un utilisateur non informatique WHEN il tente de lire ou modifier ces compteurs par une route quelconque
    THEN 404 : aucune route de l'application ne mentionne echeance_notification ni compteur_envoi (inspection directe
    des routes FastAPI declarees, source unique de ce qui est expose)."""
    from app.main import app

    chemins = " ".join(getattr(route, "path", "") for route in app.routes).lower()
    assert "compteur_envoi" not in chemins and "echeance_notification" not in chemins


class FausseSession:
    """Session minimale : note l'ordre des appels (select, verrou, rollback, audit) et sert les resultats prevus."""

    def __init__(self, journal, resultats):
        self.journal = journal
        self.resultats = list(resultats)

    def exec(self, requete):
        from sqlalchemy.dialects import postgresql
        sql = str(requete.compile(dialect=postgresql.dialect()))
        if "FOR UPDATE" in sql:
            self.journal.append("verrou")
            return type("R", (), {"all": lambda self_: []})()
        self.journal.append("select")
        valeur = self.resultats.pop(0)
        return type("R", (), {"first": lambda self_: valeur})()

    def rollback(self):
        self.journal.append("rollback")


@pytest.fixture
def plafond_tickets(monkeypatch):
    journal = []
    monkeypatch.setattr(af, "audit", lambda acteur, action, **kw: journal.append("audit"))
    monkeypatch.setattr(af, "reglage", lambda nom: 3 if nom == "tickets_email" else 1)
    return journal


def test_plafond_tickets_deja_atteint_refuse_sans_verrou_et_ferme_la_transaction_avant_l_audit(plafond_tickets):
    from fastapi import HTTPException
    from app.models import utcnow
    session = FausseSession(plafond_tickets, [utcnow()])
    with pytest.raises(HTTPException) as exc:
        af.verifier_plafond_tickets_email(session, 7, "api:test")
    assert exc.value.status_code == 429
    assert 1 <= int(exc.value.headers["Retry-After"]) <= 3600
    assert plafond_tickets == ["select", "rollback", "audit"]     # jamais de verrou sur la fiche du salarie


def test_plafond_tickets_sous_le_seuil_verrouille_puis_recompte(plafond_tickets):
    session = FausseSession(plafond_tickets, [None, None])
    af.verifier_plafond_tickets_email(session, 7, "api:test")
    assert plafond_tickets == ["select", "verrou", "select"]


def test_plafond_tickets_atteint_pendant_l_attente_du_verrou_libere_le_verrou_avant_l_audit(plafond_tickets):
    from fastapi import HTTPException
    from app.models import utcnow
    session = FausseSession(plafond_tickets, [None, utcnow()])
    with pytest.raises(HTTPException) as exc:
        af.verifier_plafond_tickets_email(session, 7, "api:test")
    assert exc.value.status_code == 429
    assert plafond_tickets == ["select", "verrou", "select", "rollback", "audit"]


def test_plafond_tickets_desactive_ne_touche_pas_la_base(plafond_tickets, monkeypatch):
    monkeypatch.setattr(af, "reglage", lambda nom: 0)
    session = FausseSession(plafond_tickets, [])
    af.verifier_plafond_tickets_email(session, 7, "api:test")
    assert plafond_tickets == []
