# Kikan - suivi des actifs et remise de materiel signee
# Copyright (C) 2026 Gabriel Chollet
# Developpe avec l'assistance d'une IA (Gemini, Google).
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

"""Mails de securite i18n (#539, lot L18) : parite fr octet pour octet, version en-GB,
liens identiques, echappement en texte brut et absence de secret dans les journaux."""
import logging
import os
import secrets
from types import SimpleNamespace

import pytest

os.environ.setdefault("KIKAN_SECRET_KEY", secrets.token_urlsafe(48))

from app import apitoken, confirmations, mailer, reminders
from app.langue import CLE_LANGUE
from app.routers import auth as auth_router, mail_admin, portail as portail_router


class FauxSession:
    def __init__(self, langue=None):
        self._langue = langue

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def get(self, modele, cle):
        if cle == CLE_LANGUE and self._langue is not None:
            return SimpleNamespace(value=self._langue)
        return None


def _fausse_cfg():
    return SimpleNamespace(
        actif=True,
        pret=True,
        hote="smtp.exemple.test",
        port=587,
        expediteur="kikan@exemple.test",
        liste="it@exemple.test",
    )


def _capturer_mails(monkeypatch, langue):
    envoyes = []
    cfg = _fausse_cfg()
    monkeypatch.setattr(mailer, "load_config", lambda session: cfg)
    monkeypatch.setattr(mailer, "send", lambda c, to, subject, body, attachments=None: envoyes.append((to, subject, body)))
    monkeypatch.setattr(reminders, "report_recipients", lambda session, c: ["it@exemple.test"])

    def fausse_session(_engine):
        return FauxSession(langue)

    monkeypatch.setattr(auth_router, "Session", fausse_session)
    monkeypatch.setattr(portail_router, "Session", fausse_session)
    monkeypatch.setattr(apitoken, "Session", fausse_session)
    monkeypatch.setattr(confirmations, "Session", fausse_session)
    return envoyes, cfg


# --- 1. Reinitialisation de mot de passe ---

def test_mail_reset_fr_identique_octet_pour_octet(monkeypatch):
    envoyes, _ = _capturer_mails(monkeypatch, "fr")
    lien = "https://kikan.exemple.test/reinitialisation?token=JETON-DEMO-123"
    auth_router._send_reset_mail("alice@exemple.test", lien)

    assert len(envoyes) == 1
    to, subject, body = envoyes[0]
    assert to == ["alice@exemple.test"]
    assert subject == "[Kikan] R\u00e9initialisation de votre mot de passe"
    assert body == (
        "Bonjour,\n\nUne r\u00e9initialisation du mot de passe de votre compte Kikan a \u00e9t\u00e9 demand\u00e9e.\n\n"
        f"Pour choisir un nouveau mot de passe (lien valable {auth_router.RESET_TTL_MIN} minutes, usage unique) :\n{lien}\n\n"
        "Si vous n'\u00eates pas \u00e0 l'origine de cette demande, ignorez ce message : votre mot de passe reste inchang\u00e9.\n"
    )


def test_mail_reset_en_lien_identique(monkeypatch):
    envoyes, _ = _capturer_mails(monkeypatch, "en")
    lien = "https://kikan.exemple.test/reinitialisation?token=JETON-DEMO-123"
    auth_router._send_reset_mail("alice@exemple.test", lien)

    assert len(envoyes) == 1
    to, subject, body = envoyes[0]
    assert to == ["alice@exemple.test"]
    assert subject == "[Kikan] Reset your password"
    assert lien in body
    assert f"{auth_router.RESET_TTL_MIN} minutes" in body
    assert "Bonjour" not in body
    assert "mails_securite." not in subject and "mails_securite." not in body


# --- 2. Activation du portail ---

def test_mail_activation_portail_fr_identique_octet_pour_octet(monkeypatch):
    envoyes, _ = _capturer_mails(monkeypatch, "fr")
    lien = "https://kikan.exemple.test/reinitialisation?token=ACT-DEMO-456"
    portail_router._envoyer_mail_activation("bob@exemple.test", lien, 72)

    assert len(envoyes) == 1
    to, subject, body = envoyes[0]
    assert to == ["bob@exemple.test"]
    assert subject == "[Kikan] Activation de votre espace salari\u00e9"
    assert body == (
        "Bonjour,\n\n"
        "Un compte d'acc\u00e8s \u00e0 votre espace salari\u00e9 Kikan (Mes tickets et Mon mat\u00e9riel) vient d'\u00eatre cr\u00e9\u00e9.\n"
        f"D\u00e9finissez votre mot de passe via ce lien (valable 72 heures) :\n{lien}\n\n"
        "Si vous n'attendiez pas ce message, ignorez-le."
    )


def test_mail_activation_portail_en_lien_identique(monkeypatch):
    envoyes, _ = _capturer_mails(monkeypatch, "en")
    lien = "https://kikan.exemple.test/reinitialisation?token=ACT-DEMO-456"
    portail_router._envoyer_mail_activation("bob@exemple.test", lien, 72)

    assert len(envoyes) == 1
    to, subject, body = envoyes[0]
    assert to == ["bob@exemple.test"]
    assert subject == "[Kikan] Activate your employee portal"
    assert lien in body
    assert "72 hours" in body
    assert "My tickets and My equipment" in body
    assert "Bonjour" not in body


# --- 3. Jeton d'API presente depuis une adresse non autorisee ---

def test_mail_jeton_adresse_refusee_fr_identique_octet_pour_octet(monkeypatch):
    envoyes, _ = _capturer_mails(monkeypatch, "fr")
    assert apitoken.alerter_refus_reseau(42, "Bot-Demo") is True

    assert len(envoyes) == 1
    to, subject, body = envoyes[0]
    assert to == ["it@exemple.test"]
    assert subject == "[Kikan] Jeton d'API pr\u00e9sent\u00e9 depuis une adresse non autoris\u00e9e"
    assert body == "\n".join([
        'Le jeton d\'API "Bot-Demo" (num\u00e9ro 42) a \u00e9t\u00e9 pr\u00e9sent\u00e9 depuis une adresse hors de sa liste. Il a \u00e9t\u00e9 refus\u00e9.',
        "Le secret pr\u00e9sent\u00e9 \u00e9tait le bon : le jeton a peut-\u00eatre \u00e9t\u00e9 copi\u00e9 ou vol\u00e9.",
        "V\u00e9rifier le journal d'audit (jeton_api_adresse_refusee) et, si ce n'est pas attendu, r\u00e9voquer le jeton dans "
        "Param\u00e9trage > Int\u00e9grations.",
        "",
        "Prochaine alerte pour ce jeton : pas avant 24 h. Cet e-mail ne contient aucune donn\u00e9e de salari\u00e9.",
    ])


def test_mail_jeton_adresse_refusee_en(monkeypatch):
    envoyes, _ = _capturer_mails(monkeypatch, "en")
    assert apitoken.alerter_refus_reseau(42, "Bot-Demo") is True

    assert len(envoyes) == 1
    _, subject, body = envoyes[0]
    assert subject == "[Kikan] API token presented from an unauthorised address"
    assert '"Bot-Demo"' in body
    assert "42" in body
    assert "jeton_api_adresse_refusee" in body
    assert "Settings > Integrations" in body
    assert "Param\u00e9trage" not in body


# --- 4. Action d'assistant signalee ---

def test_mail_assistant_signalement_fr_identique_octet_pour_octet(monkeypatch):
    envoyes, _ = _capturer_mails(monkeypatch, "fr")
    conf_id = "01234567-89ab-cdef-0123-456789abcdef"
    assert confirmations.alerter_signalement(conf_id, "jdupont", "Assistant-Demo", "ticket_creer") is True

    assert len(envoyes) == 1
    to, subject, body = envoyes[0]
    assert to == ["it@exemple.test"]
    assert subject == "[Kikan] Action d'assistant signal\u00e9e"
    assert body == "\n".join([
        'Le compte jdupont a refus\u00e9 une action propos\u00e9e par l\'assistant "Assistant-Demo" en indiquant ne pas l\'avoir demand\u00e9e.',
        f"Confirmation {confirmations.regles.numero(conf_id)}, op\u00e9ration ticket_creer. Rien n'a \u00e9t\u00e9 \u00e9crit.",
        "Signe possible d'une consigne inject\u00e9e dans l'assistant : v\u00e9rifier le journal d'audit (confirmation_signalee) "
        "et, si besoin, r\u00e9voquer le jeton dans Param\u00e9trage > Int\u00e9grations.",
        "",
        "Cet e-mail ne contient aucune donn\u00e9e de salari\u00e9.",
    ])


def test_mail_assistant_signalement_en(monkeypatch):
    envoyes, _ = _capturer_mails(monkeypatch, "en")
    conf_id = "01234567-89ab-cdef-0123-456789abcdef"
    assert confirmations.alerter_signalement(conf_id, "jdupont", "Assistant-Demo", "ticket_creer") is True

    assert len(envoyes) == 1
    _, subject, body = envoyes[0]
    assert subject == "[Kikan] Assistant action reported"
    assert "jdupont" in body
    assert '"Assistant-Demo"' in body
    assert "confirmation_signalee" in body
    assert "Settings > Integrations" in body
    assert "Le compte" not in body


# --- 5. Message de test ---

def test_mail_test_fr_identique_octet_pour_octet(monkeypatch):
    envoyes, cfg = _capturer_mails(monkeypatch, "fr")
    mail_admin.envoyer_test(cfg, "admin@exemple.test", langue="fr")

    assert len(envoyes) == 1
    to, subject, body = envoyes[0]
    assert to == ["admin@exemple.test"]
    assert subject == "[Kikan] Message de test"
    assert body == "Bonjour,\n\nCe message confirme que Kikan peut envoyer des e-mails via smtp.exemple.test:587.\n"


def test_mail_test_en(monkeypatch):
    envoyes, cfg = _capturer_mails(monkeypatch, "en")
    mail_admin.envoyer_test(cfg, "admin@exemple.test", langue="en")

    assert len(envoyes) == 1
    to, subject, body = envoyes[0]
    assert to == ["admin@exemple.test"]
    assert subject == "[Kikan] Test message"
    assert body == "Hello,\n\nThis message confirms that Kikan can send emails via smtp.exemple.test:587.\n"


def test_route_mail_test_lit_langue_instance(monkeypatch):
    envoyes, _ = _capturer_mails(monkeypatch, "en")
    monkeypatch.setattr(mail_admin, "audit", lambda *a, **kw: None)
    admin = SimpleNamespace(username="admin", email="admin@exemple.test")
    res = mail_admin.send_test(session=FauxSession("en"), admin=admin)
    assert res == {"ok": True, "destinataire": "admin@exemple.test"}
    assert envoyes[0][1] == "[Kikan] Test message"


# --- Cas d'erreur, repli, echappement et absence de secret dans les logs ---

@pytest.mark.parametrize("langue", [None, "de", "EN", ""])
def test_langue_invalide_retombe_sur_fr(monkeypatch, langue):
    envoyes, cfg = _capturer_mails(monkeypatch, langue)
    mail_admin.envoyer_test(cfg, "admin@exemple.test", langue=langue)
    assert envoyes[0][1] == "[Kikan] Message de test"


def test_parametres_echappes_en_texte_brut(monkeypatch):
    envoyes, _ = _capturer_mails(monkeypatch, "en")
    nom_malicieux = "Bot\r\nLigne injectee\x00{0.__class__}"
    assert apitoken.alerter_refus_reseau(7, nom_malicieux) is True

    _, _, body = envoyes[0]
    premiere_ligne = body.splitlines()[0]
    assert "Bot Ligne injectee {0.__class__}" in premiere_ligne
    assert "\r" not in body
    assert "\x00" not in body


def test_echec_envoi_aucun_secret_dans_audit_ni_logs(monkeypatch, caplog):
    _, _ = _capturer_mails(monkeypatch, "en")
    secret = "SECRET-JETON-NE-PAS-LOGGER"

    def boom(*_args, **_kwargs):
        raise RuntimeError(f"echec smtp {secret}")

    audits = []
    monkeypatch.setattr(mailer, "send", boom)
    monkeypatch.setattr(auth_router, "audit", lambda *a, **kw: audits.append((a, kw)))
    monkeypatch.setattr(portail_router, "audit", lambda *a, **kw: audits.append((a, kw)))

    with caplog.at_level(logging.WARNING):
        auth_router._send_reset_mail("alice@exemple.test", f"https://kikan.exemple.test/?token={secret}")
        portail_router._envoyer_mail_activation("bob@exemple.test", f"https://kikan.exemple.test/?token={secret}", 72)
        assert apitoken.alerter_refus_reseau(1, "Bot-Demo") is False
        assert confirmations.alerter_signalement("01234567-89ab-cdef-0123-456789abcdef", "u", "j", "op") is False

    assert len(audits) == 2
    for args, kwargs in audits:
        assert secret not in str(args) and secret not in str(kwargs)
        assert kwargs.get("detail") == "RuntimeError"
    assert secret not in caplog.text
