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

"""Export SIEM : seule la suite prouvee du journal part ; tout rang non envoye est annonce avant d'etre franchi."""
from datetime import timedelta
import os
import re

os.environ.setdefault("KIKAN_ENV", "development")

import pytest
from fastapi import HTTPException
from sqlalchemy import delete, update
from sqlmodel import select

from app import appsettings, audit_chaine, audit_reprise, purge, siem
from app.models import AuditLog, Setting
from tests.lignes_signees import ligne_signee
from tests.test_audit_reprise import (  # noqa: F401 (fixtures)
    MAINTENANT, RECENT, RECONNUE, VIEUX, _ecrire, _env_propre, _etat, _modifier, _reprendre, session,
)

DISCORDANT = ("rupture", "export_discordant")


@pytest.fixture(autouse=True)
def _identifiants_jamais_reutilises(monkeypatch):
    """SQLite reattribuerait les identifiants des lignes supprimees, ce que PostgreSQL ne fait pas."""
    monkeypatch.setitem(AuditLog.__table__.dialect_options["sqlite"], "autoincrement", True)


class Collecteur:
    def __init__(self):
        self.trames, self.panne = [], False

    def __call__(self, trame, _cfg):
        if self.panne:
            raise OSError("collecteur injoignable")
        self.trames.append(trame.decode())

    @property
    def rangs(self):
        return [int(m[1]) for t in self.trames if (m := re.search(r' seq="(\d+)"', t))]

    @property
    def annonces(self):
        return [dict(re.findall(r'(\w+)="(\w+)"', t)) for t in self.trames if " trou-export " in t]


@pytest.fixture
def collecteur(monkeypatch, session):
    recu = Collecteur()
    monkeypatch.setattr(siem, "_moteur_db", session.get_bind)
    monkeypatch.setattr(siem, "envoyer_trame", recu)
    return recu


def _exportateur():
    exp = siem.ExpediteurSiem(siem.ConfigSiem(actif=True, hote="127.0.0.1", port=514, protocole="udp", signal_vie_sec=0))
    exp._proprietaire = "zz-exportateur"
    assert exp._tenter_verrou()[0]
    return exp


def _exporter(session, tours=8):
    """Passages d'un exportateur neuf (comme apres un redemarrage), jusqu'a l'arret, la fin ou l'attente d'un trou."""
    session.commit()
    exp = _exportateur()
    for _ in range(tours):
        etat = exp._cycle()
        if etat in ("vide", "trou_attente"):
            break
    session.expire_all()
    return etat


def _arrete(session):
    with pytest.raises(siem._ChaineRompue) as exc:
        _exporter(session)
    session.expire_all()
    return siem.classer_erreur(exc.value) == "chaine_rompue"


def _reglage(session, cle):
    return session.exec(select(Setting.value).where(Setting.key == cle)).first()


def _regler(session, cle, valeur):
    appsettings.put(session, cle, valeur)
    session.commit()


@pytest.fixture
def exporte(session, collecteur):
    """Rangs 1 a 5 exportes, export initialise sous cette version."""
    audit_chaine.ecrire_entree(session, "systeme", "audit_chaine_activee", ts=VIEUX, activation=True)
    session.commit()
    _regler(session, siem.CLE_CURSEUR, "0")
    _regler(session, siem.CLE_INITIALISE, "1")
    _ecrire(session, VIEUX, VIEUX, RECENT, RECENT)
    assert _exporter(session) == "vide"
    assert (collecteur.rangs, collecteur.annonces, _etat(session)) == ([1, 2, 3, 4, 5], [], ("ok", None))
    collecteur.trames.clear()
    return session


def _vider_colonnes(session):
    session.execute(update(AuditLog).values(chaine_seq=None, chaine_precedent=None, chaine_empreinte=None))
    session.commit()


def _supprimer_lignes(session):
    session.execute(delete(AuditLog))
    session.commit()


def _supprimer_lignes_avec_ancre(session):
    """La purge a deja pose une ancre signee : la suite repart de cette ancre."""
    appsettings.put(session, purge.AUDIT_RETENTION_KEY, "6")
    assert purge.purger_audit(session, "zz-test", now_utc=MAINTENANT)["supprimees"] == 3
    _supprimer_lignes(session)


# Criteres 1 et 2
@pytest.mark.parametrize("effacer, motif", [
    (_vider_colonnes, "ligne_non_chainee"), (_supprimer_lignes, "origine_absente"), (_supprimer_lignes_avec_ancre, "export_discordant"),
])
def test_export_arrete_jusqu_a_la_reprise_puis_annonce_unique(exporte, collecteur, effacer, motif):
    effacer(exporte)
    for tour in range(3):
        _ecrire(exporte, *[RECENT + timedelta(hours=1 + tour)] * 4)
        assert _arrete(exporte)
        assert _etat(exporte)[0] == "rupture"
    assert _etat(exporte)[1] in (motif, "origine_absente")
    assert (collecteur.trames, _reglage(exporte, siem.CLE_CURSEUR)) == ([], "5")

    reprise = _reprendre(exporte)
    assert reprise.chaine_seq > 5
    _ecrire(exporte, MAINTENANT)
    assert _exporter(exporte) == "vide"
    assert collecteur.annonces == [{"cause": "reprise", "du": "6", "au": str(reprise.chaine_seq - 1), "lignes_non_envoyees": "12",
                                    "rang_suivant": str(reprise.chaine_seq)}]
    assert collecteur.rangs == [reprise.chaine_seq, reprise.chaine_seq + 1]
    assert " trou-export " in collecteur.trames[0]
    assert _exporter(exporte) == "vide" and len(collecteur.trames) == 3
    assert _etat(exporte) == RECONNUE


def test_reprise_n_utilise_aucun_rang_deja_exporte(exporte, collecteur):
    _supprimer_lignes(exporte)
    _ecrire(exporte, RECENT)
    assert _reprendre(exporte).chaine_seq == 6
    _exporter(exporte)
    assert [(a["du"], a["au"], a["lignes_non_envoyees"], a["rang_suivant"]) for a in collecteur.annonces] == [("inconnu", "inconnu", "1", "6")]


def test_annonce_sans_contenu_ni_donnee_personnelle(exporte, collecteur):
    _supprimer_lignes(exporte)
    _ecrire(exporte, RECENT)
    _reprendre(exporte)
    _exporter(exporte)
    assert "zz" not in collecteur.trames[0]
    assert re.search(r"^<84>1 \S+Z \S+ kikan \d+ trou-export \[kikan@32473 [^\]]+\] rangs du journal d'audit non envoyes$", collecteur.trames[0])


@pytest.mark.parametrize("valeur", ["0", str(2**62), "zz"])
def test_rang_de_reprise_malgre_un_curseur_modifie(exporte, valeur):
    _supprimer_lignes(exporte)
    _ecrire(exporte, RECENT)
    _regler(exporte, siem.CLE_CURSEUR, valeur)
    assert _reprendre(exporte).chaine_seq == 6


# Critere 2, purge
def test_purge_attend_l_annonce_puis_repart(monkeypatch, exporte, collecteur):
    monkeypatch.setenv("KIKAN_SIEM_ACTIF", "true")
    appsettings.put(exporte, purge.AUDIT_RETENTION_KEY, "6")
    _vider_colonnes(exporte)
    _ecrire(exporte, RECENT)
    _reprendre(exporte)
    collecteur.panne = True
    with pytest.raises(OSError):
        _exporter(exporte)
    with pytest.raises(HTTPException) as exc:
        purge.purger_audit(exporte, "zz-test", now_utc=MAINTENANT)
    assert (exc.value.status_code, exc.value.motif) == (409, "garde_syslog")
    exporte.rollback()
    collecteur.panne = False
    exp = _exportateur()
    assert exp._cycle() == "trou_franchi"  # annonce partie, entree de reprise pas encore
    assert purge.purger_audit(exporte, "zz-test", now_utc=MAINTENANT)["supprimees"] == 3
    assert _etat(exporte) == RECONNUE


# Critere 3
@pytest.mark.parametrize("champs", [{"detail": "{}"}, {"chaine_empreinte": "a" * 64}, {"chaine_empreinte": None}, {"chaine_seq": 500}])
def test_reprise_non_signee_sans_effet(exporte, collecteur, champs):
    _supprimer_lignes(exporte)
    _ecrire(exporte, RECENT)
    reprise = _reprendre(exporte)
    _modifier(exporte, AuditLog.id == reprise.id, **champs)
    _ecrire(exporte, RECENT)
    assert _arrete(exporte) and collecteur.trames == []


def test_point_non_signe_sans_effet(exporte, collecteur):
    """Un point modifie en base est ignore : le journal est alors controle en entier, et refuse."""
    _supprimer_lignes(exporte)
    _ecrire(exporte, *[RECENT] * 7)
    suite = exporte.exec(select(AuditLog).where(AuditLog.chaine_seq == 5)).one()
    _regler(exporte, siem.CLE_POINT, f"5|{suite.id}|{suite.chaine_empreinte}|" + "a" * 64)
    assert _arrete(exporte) and collecteur.trames == []


def test_ancienne_reprise_ne_vaut_pas_pour_une_nouvelle_rupture(exporte, collecteur):
    _supprimer_lignes(exporte)
    _ecrire(exporte, RECENT)
    ancienne = _reprendre(exporte)
    _ecrire(exporte, *[MAINTENANT] * 3)
    _exporter(exporte)
    collecteur.trames.clear()
    exporte.execute(delete(AuditLog).where(AuditLog.id > ancienne.id))
    exporte.commit()
    assert _etat(exporte) == DISCORDANT
    _ecrire(exporte, *[MAINTENANT + timedelta(hours=1)] * 6)
    assert _arrete(exporte) and collecteur.trames == [] and _etat(exporte) == DISCORDANT
    seconde = _reprendre(exporte)
    _exporter(exporte)
    assert (len(collecteur.annonces), collecteur.rangs, _etat(exporte)) == (1, [seconde.chaine_seq], RECONNUE)


# Critere 4
@pytest.mark.parametrize("champs", [{"detail": "zz modifie"}, {"actor": "zz-autre"}, {"chaine_precedent": "a" * 64}])
def test_ligne_modifiee_jamais_envoyee(exporte, collecteur, champs):
    _ecrire(exporte, *[RECENT] * 3)
    _modifier(exporte, AuditLog.chaine_seq == 7, **champs)
    assert _arrete(exporte) and collecteur.rangs == [6]
    reprise = _reprendre(exporte)
    _exporter(exporte)
    assert collecteur.rangs == [6, 9] and reprise.chaine_seq == 9
    assert [(a["du"], a["au"], a["lignes_non_envoyees"]) for a in collecteur.annonces] == [("7", "8", "2")]


def test_lignes_prouvees_avant_la_reprise_envoyees_normalement(exporte, collecteur):
    _modifier(exporte, AuditLog.chaine_seq == 2, detail="zz modifie")
    _ecrire(exporte, RECENT)
    _reprendre(exporte)
    assert _exporter(exporte) == "vide"
    assert collecteur.rangs == [6, 7]
    assert [a["lignes_non_envoyees"] for a in collecteur.annonces] == ["0"]


# Critere 5
def test_annonce_ni_perdue_ni_repetee_si_le_siem_est_injoignable(exporte, collecteur):
    _supprimer_lignes(exporte)
    _ecrire(exporte, RECENT)
    _reprendre(exporte)
    collecteur.panne = True
    for _ in range(3):
        with pytest.raises(OSError):
            _exporter(exporte)
        assert _reglage(exporte, siem.CLE_CURSEUR) == "5"
    collecteur.panne = False
    _exporter(exporte)
    _exporter(exporte)
    assert len(collecteur.annonces) == 1


def test_coupure_apres_l_envoi_repete_la_meme_annonce(monkeypatch, exporte, collecteur):
    _supprimer_lignes(exporte)
    _ecrire(exporte, RECENT)
    _reprendre(exporte)
    exp = _exportateur()
    monkeypatch.setattr(exp, "_avancer_curseur", lambda *a: (_ for _ in ()).throw(OSError("base coupee")))
    with pytest.raises(OSError):
        exp._cycle()
    _exporter(exporte)
    premiere, seconde = collecteur.annonces
    assert premiere == seconde


def test_annonce_non_repetee_si_la_reprise_est_doublee(exporte, collecteur):
    _supprimer_lignes(exporte)
    _ecrire(exporte, RECENT)
    reprise = _reprendre(exporte)
    assert _exportateur()._cycle() == "trou_franchi"
    exporte.add(AuditLog(id=-1, ts=RECENT, actor="zz-test", action="zz_double", chaine_seq=reprise.chaine_seq))
    exporte.commit()
    for _ in range(3):
        assert _arrete(exporte)
    assert len(collecteur.trames) == 1


# Critere 6
def test_un_passage_simultane_n_annonce_rien(exporte, collecteur):
    _supprimer_lignes(exporte)
    _ecrire(exporte, RECENT)
    _reprendre(exporte)
    _exportateur()
    autre = siem.ExpediteurSiem(siem.ConfigSiem(actif=True, hote="127.0.0.1", port=514, protocole="udp"))
    assert autre._tenter_verrou() == (False, "deja_pris")
    with pytest.raises(siem._VerrouPerdu):
        autre._cycle()
    assert collecteur.trames == []


# Critere 7
def _trou(session):
    _ecrire(session, *[RECENT] * 3)
    session.execute(delete(AuditLog).where(AuditLog.chaine_seq == 6))
    session.commit()


def test_trou_persistant_annonce_et_export_poursuivi(monkeypatch, exporte, collecteur):
    _trou(exporte)
    assert _exporter(exporte) == "trou_attente" and collecteur.trames == []
    monkeypatch.setattr(siem, "TROU_DELAI_SEC", 0)
    assert _exporter(exporte) == "vide"
    assert collecteur.annonces == [{"cause": "trou", "du": "6", "au": "6", "lignes_non_envoyees": "0", "rang_suivant": "7"}]
    assert collecteur.rangs == [7, 8]


def test_trou_non_franchi_si_la_ligne_exportee_a_disparu(monkeypatch, exporte, collecteur):
    monkeypatch.setattr(siem, "TROU_DELAI_SEC", 0)
    _trou(exporte)
    exporte.execute(delete(AuditLog).where(AuditLog.chaine_seq <= 5))
    exporte.commit()
    assert _arrete(exporte) and collecteur.trames == []


def test_trou_non_franchi_vers_une_ligne_modifiee(monkeypatch, exporte, collecteur):
    monkeypatch.setattr(siem, "TROU_DELAI_SEC", 0)
    _trou(exporte)
    _modifier(exporte, AuditLog.chaine_seq == 7, detail="zz modifie")
    assert _arrete(exporte) and collecteur.trames == []


def _ajouter_ligne(session, seq, precedent):
    session.add(ligne_signee(seq, precedent, action="zz_action", ts=RECENT))
    session.commit()


@pytest.mark.parametrize("seq, precedent", [(6, "b" * 64), (8, audit_chaine.ORIGINE_ABSENTE)])
def test_ligne_signee_d_une_autre_suite_jamais_envoyee(monkeypatch, exporte, collecteur, seq, precedent):
    monkeypatch.setattr(siem, "TROU_DELAI_SEC", 0)
    _ajouter_ligne(exporte, seq, precedent)
    assert _arrete(exporte) and collecteur.trames == []


def test_ancre_non_signee_sans_effet(exporte, collecteur):
    _supprimer_lignes(exporte)
    _ajouter_ligne(exporte, 8, "b" * 64)
    ancre = audit_chaine.enregistrer_ancre_purge(
        exporte, date_limite="2026-01-01", nb_supprimees=7, dernier_seq_purge=7, dernier_empreinte_purgee="b" * 64)
    ancre.ancre_empreinte = "a" * 64
    exporte.commit()
    assert _arrete(exporte) and collecteur.trames == []


# Critere 8
def test_purge_legitime_sans_arret_ni_annonce(monkeypatch, exporte, collecteur):
    monkeypatch.setenv("KIKAN_SIEM_ACTIF", "true")
    appsettings.put(exporte, purge.AUDIT_RETENTION_KEY, "6")
    for jours in (0, 400):
        purge.purger_audit(exporte, "zz-test", now_utc=MAINTENANT + timedelta(days=jours))
        assert _etat(exporte) == ("ok", None)
        assert _exporter(exporte) == "vide"
    assert collecteur.annonces == []


def test_premiere_activation_sur_un_journal_purge(exporte, collecteur):
    appsettings.put(exporte, purge.AUDIT_RETENTION_KEY, "6")
    purge.purger_audit(exporte, "zz-test", now_utc=MAINTENANT)
    exporte.execute(delete(Setting).where(Setting.key.like("siem_%")))
    exporte.commit()
    assert _exporter(exporte) == "vide" and collecteur.trames == []
    _ecrire(exporte, RECENT)
    assert _exporter(exporte) == "vide" and collecteur.rangs == [7] and collecteur.annonces == []


def test_mise_a_jour_quand_la_derniere_ligne_exportee_est_purgee(exporte, collecteur):
    appsettings.put(exporte, purge.AUDIT_RETENTION_KEY, "6")
    purge.purger_audit(exporte, "zz-test", now_utc=MAINTENANT + timedelta(days=250))
    exporte.execute(delete(Setting).where(Setting.key == siem.CLE_POINT))
    exporte.commit()
    assert _exporter(exporte) == "vide" and collecteur.rangs == [6] and collecteur.annonces == []


def test_purge_faite_export_eteint_annoncee_sans_attente(exporte, collecteur):
    """Les rangs purges avant d'etre envoyes manquent vraiment au SIEM : l'annonce est exacte."""
    appsettings.put(exporte, purge.AUDIT_RETENTION_KEY, "6")
    _ecrire(exporte, RECENT)
    purge.purger_audit(exporte, "zz-test", now_utc=MAINTENANT + timedelta(days=250))
    assert _exporter(exporte) == "vide"
    assert [(a["cause"], a["du"], a["au"]) for a in collecteur.annonces] == [("purge", "6", "6")]
    assert collecteur.rangs == [7]


# Critere 9
@pytest.mark.parametrize("rangs_apres", [2, 7])
def test_etat_anterieur_defectueux_arrete_a_la_mise_a_jour(exporte, collecteur, rangs_apres):
    """Point signe absent (ancienne version) et journal rompu : arret, puis annonce aux rangs inconnus apres la reprise."""
    _supprimer_lignes(exporte)
    _ecrire(exporte, *[RECENT] * rangs_apres)
    exporte.execute(delete(Setting).where(Setting.key == siem.CLE_POINT))
    exporte.commit()
    assert _arrete(exporte) and collecteur.trames == []
    reprise = _reprendre(exporte)
    _exporter(exporte)
    assert [(a["du"], a["lignes_non_envoyees"]) for a in collecteur.annonces] == [("inconnu", "inconnu")]
    assert collecteur.rangs == [reprise.chaine_seq]


def test_curseur_au_dela_du_journal_sans_point_reste_signale(exporte, collecteur):
    exporte.execute(delete(Setting).where(Setting.key == siem.CLE_POINT))
    exporte.commit()
    _regler(exporte, siem.CLE_CURSEUR, "8")
    assert _arrete(exporte)
    _ecrire(exporte, *[RECENT] * 6)
    assert _arrete(exporte) and collecteur.trames == [] and _etat(exporte) == DISCORDANT


def _effacer_position(session, *cles):
    session.execute(delete(Setting).where(Setting.key.in_(cles or [siem.CLE_POINT])))
    session.commit()


def test_position_effacee_et_curseur_a_zero_n_ouvrent_pas_l_export(monkeypatch, exporte, collecteur):
    monkeypatch.setattr(siem, "TROU_DELAI_SEC", 0)
    _supprimer_lignes(exporte)
    _ecrire(exporte, *[RECENT] * 3)
    _effacer_position(exporte)
    _regler(exporte, siem.CLE_CURSEUR, "0")
    exporte.execute(delete(AuditLog).where(AuditLog.chaine_seq == 1))
    exporte.commit()
    assert _arrete(exporte) and collecteur.trames == []


def test_ligne_exportee_imitee_n_ouvre_pas_l_export(monkeypatch, exporte, collecteur):
    monkeypatch.setattr(siem, "TROU_DELAI_SEC", 0)
    position = audit_chaine.lire_point_export(exporte)
    _trou(exporte)
    exporte.execute(delete(AuditLog).where(AuditLog.chaine_seq == 5))
    exporte.add(AuditLog(ts=RECENT, actor="zz-test", action="zz_imitee", chaine_seq=5, chaine_precedent="b" * 64,
                         chaine_empreinte=position.empreinte))
    exporte.commit()
    assert _arrete(exporte) and collecteur.trames == []


@pytest.mark.parametrize("valeur", [str(2**62), "-3"])
def test_curseur_hors_bornes_jamais_signe(exporte, valeur):
    _effacer_position(exporte)
    _regler(exporte, siem.CLE_CURSEUR, valeur)
    with pytest.raises(siem._ErreurCurseur):
        _exporter(exporte)
    exporte.expire_all()
    assert _reglage(exporte, siem.CLE_POINT) is None and _etat(exporte) == ("ok", None)


def test_purge_suit_la_position_signee_et_non_le_curseur(monkeypatch, exporte, collecteur):
    monkeypatch.setenv("KIKAN_SIEM_ACTIF", "true")
    appsettings.put(exporte, purge.AUDIT_RETENTION_KEY, "6")
    _ecrire(exporte, VIEUX)
    _regler(exporte, siem.CLE_CURSEUR, "6")
    assert purge.purger_audit(exporte, "zz-test", now_utc=MAINTENANT + timedelta(days=400))["supprimees"] == 5


def test_curseur_avance_ne_vaut_pas_annonce_de_la_reprise(monkeypatch, exporte):
    monkeypatch.setenv("KIKAN_SIEM_ACTIF", "true")
    appsettings.put(exporte, purge.AUDIT_RETENTION_KEY, "6")
    _supprimer_lignes(exporte)
    _ecrire(exporte, RECENT)
    reprise = _reprendre(exporte)
    _regler(exporte, siem.CLE_CURSEUR, str(reprise.chaine_seq))
    with pytest.raises(HTTPException) as exc:
        purge.purger_audit(exporte, "zz-test", now_utc=MAINTENANT + timedelta(days=400))
    assert exc.value.motif == "garde_syslog"


def test_controle_complet_non_repete_a_chaque_essai(monkeypatch, exporte):
    _supprimer_lignes(exporte)
    _ecrire(exporte, RECENT)
    _effacer_position(exporte)
    controles = []
    controler = audit_chaine.verifier_chaine
    monkeypatch.setattr(audit_chaine, "verifier_chaine", lambda s: controles.append(1) or controler(s))
    exp = _exportateur()
    for _ in range(3):
        with pytest.raises(siem._ChaineRompue):
            exp._cycle()
    assert len(controles) == 1
    exporte.expire_all()
    _reprendre(exporte)
    controles.clear()
    assert exp._cycle() == "position" and len(controles) == 1


def test_curseur_illisible_repris_de_la_position_signee(exporte, collecteur):
    _ecrire(exporte, RECENT)
    for valeur in ("zz", "-3"):
        _regler(exporte, siem.CLE_CURSEUR, valeur)
        assert _exporter(exporte) == "vide"
    assert collecteur.rangs == [6]


def test_categorie_effacee_quand_l_export_repart(monkeypatch, exporte):
    _supprimer_lignes(exporte)
    _ecrire(exporte, RECENT)
    exp = _exportateur()
    with pytest.raises(siem._ChaineRompue) as exc:
        exp._cycle()
    exp._noter_echec(exc.value)
    assert exp.etat()["categorie_erreur"] == "chaine_rompue"
    exporte.expire_all()
    _reprendre(exporte)
    exp._cycle()
    assert exp.etat()["categorie_erreur"] is None


def test_depart_ignore_une_ancre_non_signee(exporte, collecteur):
    _supprimer_lignes(exporte)
    _ecrire(exporte, RECENT)
    _reprendre(exporte)
    _ecrire(exporte, *[MAINTENANT] * 2)
    _exporter(exporte)
    collecteur.trames.clear()
    appsettings.put(exporte, purge.AUDIT_RETENTION_KEY, "6")
    purge.purger_audit(exporte, "zz-test", now_utc=MAINTENANT + timedelta(days=250))
    fausse = audit_chaine.enregistrer_ancre_purge(
        exporte, date_limite="2026-01-01", nb_supprimees=1, dernier_seq_purge=8, dernier_empreinte_purgee="b" * 64)
    fausse.ancre_empreinte, fausse.id = "a" * 64, -1
    exporte.commit()
    _effacer_position(exporte)
    assert _exporter(exporte) == "vide" and collecteur.annonces == []


def test_curseur_modifie_a_la_main_ramene_au_point_signe(exporte, collecteur):
    _ecrire(exporte, RECENT, RECENT)
    for valeur in ("7", "2"):
        _regler(exporte, siem.CLE_CURSEUR, valeur)
        assert _exporter(exporte) == "vide"
    assert collecteur.rangs == [6, 7] and collecteur.annonces == []


@pytest.mark.parametrize("point_present", [True, False])
def test_curseur_perdu(exporte, collecteur, point_present):
    _ecrire(exporte, RECENT)
    cles = [siem.CLE_CURSEUR] if point_present else [siem.CLE_CURSEUR, siem.CLE_POINT]
    exporte.execute(delete(Setting).where(Setting.key.in_(cles)))
    exporte.commit()
    assert _exporter(exporte) == "vide"
    _exporter(exporte)
    if point_present:
        assert (collecteur.rangs, collecteur.annonces) == ([6], [])
    else:
        assert collecteur.rangs == []
        assert [(a["cause"], a["du"], a["au"]) for a in collecteur.annonces] == [("curseur_absent", "inconnu", "6")]


def test_trace_gardee_si_le_nombre_restant_n_est_pas_nul(exporte):
    _modifier(exporte, AuditLog.chaine_seq == 2, detail="zz modifie")
    _reprendre(exporte)
    segment = audit_chaine.segment_repris(exporte, [])
    segment.passe_nb += 1
    limite = MAINTENANT + timedelta(days=4000)
    assert purge._purger_avant_reprise(exporte, segment, limite, limite, None)[::2] == (5, False)
