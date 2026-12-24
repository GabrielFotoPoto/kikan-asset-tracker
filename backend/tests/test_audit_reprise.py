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

"""Reprise de la purge du journal d'audit apres une rupture : refus, trace signee, sceau des lignes anterieures, conservation."""
from contextlib import contextmanager
from datetime import datetime, timedelta
import io
import json
import os

os.environ.setdefault("KIKAN_ENV", "development")

import pytest
from pydantic import ValidationError
from sqlalchemy import delete, func, update
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, create_engine, select

from app import appsettings, audit_chaine, audit_reprise, auth, depot_verrou, purge, siem
from app.models import Account, AuditAncre, AuditAttente, AuditLog, Role, Setting

MAINTENANT = datetime(2026, 12, 2, 12, 0, 0)
VIEUX = MAINTENANT - timedelta(days=300)
RECENT = MAINTENANT - timedelta(days=10)
MOTIF = "Rupture constatee pendant un essai fictif"
COMPTE = "zz-info"
RECONNUE = ("rupture", "rupture_reconnue")
AN = 366


@pytest.fixture(autouse=True)
def _env_propre(monkeypatch):
    monkeypatch.delenv("KIKAN_AUDIT_HMAC_KEY", raising=False)
    monkeypatch.delenv("KIKAN_SIEM_ACTIF", raising=False)
    siem.recharger(siem.ConfigSiem(actif=False))
    monkeypatch.setattr(depot_verrou, "verrou_unique", _verrou(True))


def _verrou(pris):
    @contextmanager
    def verrou(cle):
        assert cle == purge.VERROU_PURGE_AUDIT
        yield pris
    return verrou


@pytest.fixture
def session(monkeypatch):
    moteur = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    for modele in (AuditLog, AuditAncre, AuditAttente, Setting, Account):
        modele.__table__.create(moteur)
    monkeypatch.setattr(audit_reprise, "engine", moteur)
    with Session(moteur) as s:
        appsettings.put(s, purge.AUDIT_RETENTION_KEY, "6")
        for nom, role, actif in ((COMPTE, Role.informatique, True), ("zz-inactif", Role.informatique, False),
                                 ("zz-rh", Role.rh, True), ("zz-lecture", Role.lecture, True), ("zz-demandeur", Role.demandeur, True)):
            s.add(Account(username=nom, password_hash="x", role=role, actif=actif))
        s.commit()
        yield s


def _ecrire(session, *horodatages):
    for ts in horodatages:
        audit_chaine.ecrire_entree(session, "zz-test", "zz_action", ts=ts)
    session.commit()


def _etat(session):
    session.expire_all()
    rapport = audit_chaine.verifier_chaine(session)
    return rapport["statut"], rapport["motif_rupture"]


def _nombre(session):
    return session.exec(select(func.count()).select_from(AuditLog)).one()


def _modifier(session, condition, **valeurs):
    session.execute(update(AuditLog).where(condition).values(**valeurs))
    session.commit()


def _purger(session, jours=0):
    return purge.purger_audit(session, "zz-test", now_utc=MAINTENANT + timedelta(days=jours))


def _reprendre(session, **options):
    constat = audit_reprise.constater(session, options.get("cle_changee", False))
    numero = audit_reprise.reprendre(session, COMPTE, MOTIF, constat, ts=options.pop("ts", MAINTENANT), **options)
    return session.get(AuditLog, numero)


@pytest.fixture
def rompue(session):
    """Journal suspendu : ids 1 a 3 perimes (l'entree 2 modifiee), ids 4 et 5 recents."""
    audit_chaine.ecrire_entree(session, "systeme", "audit_chaine_activee", ts=VIEUX, activation=True)
    _ecrire(session, VIEUX, VIEUX, RECENT, RECENT)
    _modifier(session, AuditLog.id == 2, detail="zz modifie")
    assert _etat(session) == ("rupture", "empreinte_invalide")
    return session


@pytest.fixture
def reprise(rompue):
    _reprendre(rompue)
    _ecrire(rompue, MAINTENANT, MAINTENANT)
    assert _etat(rompue) == RECONNUE
    return rompue


def _commande(monkeypatch, *arguments, saisie="", compte=COMPTE, motif=MOTIF):
    monkeypatch.setattr("sys.stdin", io.StringIO(saisie))
    return audit_reprise.main(["--compte", compte, "--motif", motif, *arguments])


# Critere 1

def test_une_purge_n_efface_pas_une_entree_modifiee(rompue):
    avant = _nombre(rompue)
    resultat = _purger(rompue)
    assert purge._resultat_execution(resultat) == (0, "suspendue", "chaine_rompue")
    assert _nombre(rompue) == avant + 1  # la seule trace de la purge suspendue
    assert _etat(rompue) == ("rupture", "empreinte_invalide")


def test_reprise_signe_l_etat_constate_et_la_purge_repart(rompue):
    entree = _reprendre(rompue)
    detail = json.loads(entree.detail)
    assert (entree.actor, entree.action, entree.target, entree.ts) == (
        "systeme", "audit_chaine_reprise", f"compte_declare:{COMPTE}", MAINTENANT)
    assert (detail["operateur_declare"], detail["motif"], detail["reprises"], detail["cle_changee_declaree"]) == (COMPTE, MOTIF, 1, False)
    assert detail["constat"] == {"motif_rupture": "empreinte_invalide", "premiere_rupture_id": 2, "total": 5, "chainees": 1,
                                 "non_chainees_avant": 0, "ancres_purge": 0}
    assert (detail["id_max"], detail["lignes_anterieures"], len(detail["sceau"])) == (5, 5, 64)
    resultat = _purger(rompue)
    assert (resultat["supprimees"], resultat["purge_chaine_suspendue"]) == (3, False)
    assert _etat(rompue) == RECONNUE


def _vider_chaine(session):
    session.execute(update(AuditLog).values(chaine_seq=None, chaine_precedent=None, chaine_empreinte=None))


@pytest.mark.parametrize("rompre, motif", [
    (_vider_chaine, "origine_absente"),
    (lambda s: s.execute(delete(AuditLog)), "origine_absente"),
    (lambda s: s.execute(delete(AuditLog).where(AuditLog.id == 2)), "sequence_rompue"),
    (lambda s: s.add(AuditAncre(motif="purge_rgpd", nb_supprimees=1, dernier_seq_purge=1, dernier_empreinte_purgee="a" * 64,
                                prochain_seq=2, ancre_precedente="0" * 64, ancre_empreinte="b" * 64)), "ancre_alteree"),
])
def test_reprise_apres_chaque_forme_de_rupture(rompue, rompre, motif):
    rompre(rompue)
    rompue.commit()
    assert _etat(rompue) == ("rupture", motif)
    _reprendre(rompue)
    for jours in (0, 200, 400):
        _ecrire(rompue, MAINTENANT + timedelta(days=jours))
        assert _purger(rompue, jours)["purge_chaine_suspendue"] is False
        assert _etat(rompue) == RECONNUE
    assert _trace_presente(rompue) and not rompue.exec(select(AuditLog).where(AuditLog.ts <= RECENT)).all()


# Critere 2

def test_rupture_toujours_annoncee_apres_la_reprise(monkeypatch, reprise, capsys):
    from app import db
    monkeypatch.setattr(db, "engine", reprise.get_bind())
    for jours in (0, 200, 400, 800):
        _ecrire(reprise, MAINTENANT + timedelta(days=jours))
        _purger(reprise, jours)
        assert _etat(reprise) == RECONNUE
        assert audit_chaine.main() == 3
    rapport = json.loads(capsys.readouterr().out.split("\n}\n")[-2] + "}")
    assert rapport["reprises"] == 1 and rapport["derniere_reprise_id"] is not None


# Criteres 3 et 4, confirmation

@pytest.mark.parametrize("motif", ["", "   ", "court", "x" * 201, "motif sur\ndeux lignes", "motif avec nul\x00 dedans", "motif avec \x1b echappement"])
def test_motif_refuse(monkeypatch, rompue, motif):
    avant = _nombre(rompue)
    assert _commande(monkeypatch, "--oui", motif=motif) == 1
    assert _nombre(rompue) == avant


def test_comptes_refuses_de_la_meme_facon(monkeypatch, rompue, capsys):
    avant, messages = _nombre(rompue), set()
    for compte in ("zz-absent", "", "zz-inactif", "zz-rh", "zz-lecture", "zz-demandeur"):
        assert _commande(monkeypatch, "--oui", compte=compte) == 1
        messages.add(capsys.readouterr().err)
    assert len(messages) == 1 and _nombre(rompue) == avant


def test_compte_reverifie_au_moment_d_ecrire(rompue):
    constat = audit_reprise.constater(rompue, False)
    with pytest.raises(audit_reprise.RefusReprise):
        audit_reprise.reprendre(rompue, "zz-rh", MOTIF, constat)


@pytest.mark.parametrize("saisie", ["", "\n", "oui\n", "reprendre\n"])
def test_sans_confirmation_explicite_rien_n_est_ecrit(monkeypatch, rompue, saisie):
    avant = _nombre(rompue)
    assert _commande(monkeypatch, saisie=saisie) == 1
    assert _nombre(rompue) == avant


@pytest.mark.parametrize("arguments, saisie", [([], "REPRENDRE\n"), (["--oui"], "")])
def test_commande_confirmee(monkeypatch, rompue, capsys, arguments, saisie):
    assert _commande(monkeypatch, *arguments, saisie=saisie) == 0
    sortie = capsys.readouterr().out
    assert "effaceront : 3" in sortie and "sauvegarde AVANT" in sortie and "aucune donn" in sortie and "pas v" in sortie
    assert _etat(rompue) == RECONNUE


def test_aucune_route_ne_lance_une_reprise():
    from app.main import app
    from app.openapi_v1 import texte_v1
    chemins = app.openapi()["paths"]
    assert len(chemins) > 100 and not [c for c in chemins if "reprise" in c and "audit" in c]
    # Seule la duree de conservation de la trace est connue du contrat ; elle ne lance rien.
    assert "audit_reprise" not in texte_v1().replace("retention_reprise_audit_mois", "")
    dossier = os.path.dirname(audit_reprise.__file__)
    for racine, _, fichiers in os.walk(dossier):
        for nom in fichiers:
            if nom.endswith(".py") and nom != "audit_reprise.py":
                with open(os.path.join(racine, nom), encoding="utf-8") as source:
                    texte = source.read()
                assert "import audit_reprise" not in texte and "reprise=True" not in texte, nom


# Critere 5

def test_journal_sain_ou_deja_repris_refuse(monkeypatch, session):
    audit_chaine.ecrire_entree(session, "systeme", "audit_chaine_activee", activation=True)
    _ecrire(session, RECENT)
    assert _commande(monkeypatch, "--oui") == 1
    assert _nombre(session) == 2
    _modifier(session, AuditLog.id == 2, detail="zz")
    assert _commande(monkeypatch, "--oui") == 0
    assert _commande(monkeypatch, "--oui") == 1
    assert _nombre(session) == 3


# Critere 6

def _dupliquer_reprise(session):
    copie = session.exec(select(AuditLog).where(AuditLog.action == "audit_chaine_reprise")).one().model_dump(exclude={"id"})
    session.add(AuditLog(**copie))


ALTERATIONS = [
    ("passe : contenu", lambda s: s.execute(update(AuditLog).where(AuditLog.id == 4).values(detail="zz"))),
    ("passe : date", lambda s: s.execute(update(AuditLog).where(AuditLog.id == 4).values(ts=VIEUX))),
    ("passe : suppression", lambda s: s.execute(delete(AuditLog).where(AuditLog.id == 4))),
    ("passe : ajout", lambda s: s.add(AuditLog(id=-1, ts=RECENT, actor="zz", action="zz"))),
    ("passe : echange", lambda s: (s.execute(delete(AuditLog).where(AuditLog.id == 4)),
                                   s.execute(update(AuditLog).where(AuditLog.id == 7).values(id=4)))),
    ("suite : contenu", lambda s: s.execute(update(AuditLog).where(AuditLog.id == 7).values(detail="zz"))),
    ("suite : suppression", lambda s: s.execute(delete(AuditLog).where(AuditLog.id == 7))),
    ("suite : colonnes videes", lambda s: s.execute(update(AuditLog).where(AuditLog.id == 7).values(
        chaine_seq=None, chaine_precedent=None, chaine_empreinte=None))),
    ("reprise : modifiee", lambda s: s.execute(update(AuditLog).where(AuditLog.id == 6).values(detail="{}"))),
    ("reprise : supprimee", lambda s: s.execute(delete(AuditLog).where(AuditLog.id == 6))),
    ("reprise : copiee", _dupliquer_reprise),
]


@pytest.mark.parametrize("purge_avant", [False, True])
@pytest.mark.parametrize("alterer", [a for _, a in ALTERATIONS], ids=[nom for nom, _ in ALTERATIONS])
def test_nouvelle_alteration_detectee_et_purge_suspendue(reprise, alterer, purge_avant):
    if purge_avant:
        assert _purger(reprise)["supprimees"] == 3
    alterer(reprise)
    reprise.commit()
    for jours in (0, 400, 6 * AN):
        statut, motif = _etat(reprise)
        assert statut == "rupture" and motif != "rupture_reconnue"
        resultat = _purger(reprise, jours)
        assert (resultat["supprimees"], resultat["purge_chaine_suspendue"]) == (0, True)


def test_ancres_posterieures_supprimees_detectees(reprise):
    _purger(reprise)
    reprise.execute(delete(AuditAncre))
    reprise.commit()
    assert _etat(reprise) == ("rupture", "passe_altere")


def test_seconde_reprise_compte_la_premiere(reprise):
    _modifier(reprise, AuditLog.id == 7, detail="zz")
    detail = json.loads(_reprendre(reprise).detail)
    assert (detail["reprises"], detail["constat"]["premiere_rupture_id"]) == (2, 7)
    assert _etat(reprise) == RECONNUE
    _purger(reprise, 400)
    assert len(reprise.exec(select(AuditLog).where(AuditLog.action == "audit_chaine_reprise")).all()) == 2
    assert _etat(reprise) == RECONNUE
    reprise.execute(delete(AuditLog).where(AuditLog.chaine_seq == json.loads(_derniere(reprise).detail)["id_max"] + 1))
    reprise.commit()
    assert _etat(reprise)[1] != "rupture_reconnue"


def _derniere(session):
    return session.exec(select(AuditLog).where(AuditLog.action == "audit_chaine_reprise").order_by(AuditLog.id.desc())).first()


def test_une_ecriture_ordinaire_ne_signe_pas_de_reprise(rompue):
    """La tete de chaine lue en base n'est pas prouvee : une ecriture ordinaire n'ouvre jamais de segment."""
    _modifier(rompue, AuditLog.id == 5, chaine_empreinte=audit_chaine.REPRISE)
    audit_chaine.ecrire_entree(rompue, "zz-test", audit_chaine.ACTION_REPRISE, detail=json.dumps(
        {"reprises": 1, "id_max": 5, "lignes_anterieures": 5, "sceau": "0" * 64}))
    rompue.commit()
    assert audit_chaine.segment_repris(rompue, []) is None
    assert _etat(rompue)[1] != "rupture_reconnue"


# Critere 7

def test_une_seule_operation_a_la_fois(monkeypatch, rompue):
    constat, avant = audit_reprise.constater(rompue, False), _nombre(rompue)
    monkeypatch.setattr(depot_verrou, "verrou_unique", _verrou(False))
    with pytest.raises(audit_reprise.RefusReprise):
        audit_reprise.reprendre(rompue, COMPTE, MOTIF, constat)
    assert _nombre(rompue) == avant


@pytest.mark.parametrize("changer", [_reprendre, lambda s: _modifier(s, AuditLog.id == 1, detail="zz")])
def test_etat_change_depuis_la_confirmation(rompue, changer):
    constat = audit_reprise.constater(rompue, False)
    _modifier(rompue, AuditLog.id == 1, chaine_empreinte=rompue.get(AuditLog, 1).chaine_empreinte)
    changer(rompue)
    avant = _nombre(rompue)
    with pytest.raises(audit_reprise.RefusReprise):
        audit_reprise.reprendre(rompue, COMPTE, MOTIF, constat, cle_changee=True)
    assert _nombre(rompue) == avant


def test_entrees_ecrites_pendant_le_calcul_du_sceau(monkeypatch, rompue):
    """Une ecriture arrivee entre la lecture et le verrou fait partie des lignes scellees."""
    verrouiller, faits = audit_chaine.verrouiller_chaine, []

    def avec_ecriture(session):
        if not faits:
            faits.append(1)
            _ecrire(session, MAINTENANT)
        verrouiller(session)

    constat = audit_reprise.constater(rompue, False)
    monkeypatch.setattr(audit_chaine, "verrouiller_chaine", avec_ecriture)
    numero = audit_reprise.reprendre(rompue, COMPTE, MOTIF, constat, ts=MAINTENANT)
    assert json.loads(rompue.get(AuditLog, numero).detail)["lignes_anterieures"] == 6
    assert _etat(rompue) == RECONNUE


def test_numerotation_incoherente_refusee(monkeypatch, rompue):
    ecrire = audit_chaine.ecrire_entree

    def id_trop_petit(*args, **kwargs):
        entree = ecrire(*args, **kwargs)
        entree.id = -5
        return entree

    constat, avant = audit_reprise.constater(rompue, False), _nombre(rompue)
    monkeypatch.setattr(audit_chaine, "ecrire_entree", id_trop_petit)
    with pytest.raises(audit_reprise.RefusReprise):
        audit_reprise.reprendre(rompue, COMPTE, MOTIF, constat)
    assert _nombre(rompue) == avant


# Critere 8 et conservation

def _trace_presente(session):
    return _derniere(session) is not None


@pytest.mark.parametrize("duree, journal, garde, effacee", [
    (None, 6, 59, 61),      # 5 ans par defaut
    (24, 6, 23, 25),        # duree reglee
    (12, 36, 35, 37),       # plancher : duree du journal
    (None, 120, 119, 121),  # journal garde plus longtemps que le defaut
])
def test_duree_de_la_trace(reprise, duree, journal, garde, effacee):
    if duree is not None:
        appsettings.put(reprise, purge.REPRISE_RETENTION_KEY, str(duree))
    appsettings.put(reprise, purge.AUDIT_RETENTION_KEY, str(journal))
    reprise.commit()
    _purger(reprise, garde * 30.4)
    assert _trace_presente(reprise) and _etat(reprise) == RECONNUE
    resultat = _purger(reprise, effacee * 30.6)
    assert not _trace_presente(reprise)
    rapport = audit_chaine.verifier_chaine(reprise)
    assert (rapport["motif_rupture"], rapport["reprises"], rapport["derniere_reprise_id"]) == ("rupture_reconnue", 1, None)
    assert "trace de reprise echue effacee" in reprise.exec(
        select(AuditLog.detail).where(AuditLog.action == "audit_purge").order_by(AuditLog.id.desc())).first()
    assert resultat["purge_chaine_suspendue"] is False


def test_plancher_suit_un_journal_allonge_apres_la_reprise(rompue):
    """La duree du journal s'applique au moment de la purge, meme quand il ne reste aucune ligne anterieure."""
    rompue.execute(delete(AuditLog))
    appsettings.put(rompue, purge.REPRISE_RETENTION_KEY, "12")
    rompue.commit()
    _reprendre(rompue)
    appsettings.put(rompue, purge.AUDIT_RETENTION_KEY, "24")
    rompue.commit()
    _purger(rompue, 23 * 30.4)
    assert _trace_presente(rompue)
    _purger(rompue, 25 * 30.6)
    assert not _trace_presente(rompue) and _etat(rompue) == RECONNUE


def test_journal_sans_purge_garde_la_trace(reprise):
    appsettings.put(reprise, purge.AUDIT_RETENTION_KEY, "0")
    reprise.commit()
    avant = _nombre(reprise)
    with pytest.raises(purge.RefusPurgeAudit):
        _purger(reprise, 20 * AN)
    assert _nombre(reprise) == avant and _trace_presente(reprise)


def test_trace_effacee_puis_purges_et_alteration(reprise):
    _purger(reprise, 6 * AN)
    for annees in (7, 8):
        _ecrire(reprise, MAINTENANT + timedelta(days=annees * AN))
        assert _purger(reprise, annees * AN)["purge_chaine_suspendue"] is False
        assert _etat(reprise) == RECONNUE
    reprise.execute(delete(AuditAncre).where(AuditAncre.motif == audit_chaine.ANCRE_REPRISE_EFFACEE))
    reprise.commit()
    assert _etat(reprise)[1] != "rupture_reconnue"


def test_trace_jamais_effacee_avant_les_lignes_anterieures(reprise):
    """Une trace echue reste tant qu'il reste une ligne anterieure a la reprise, sans fausse alerte."""
    segment = audit_chaine.segment_repris(reprise, [])
    supprimees, _, effacee = purge._purger_avant_reprise(
        reprise, segment, MAINTENANT - timedelta(days=20), MAINTENANT + timedelta(days=1), None)
    assert (supprimees, effacee, _trace_presente(reprise)) == (3, False, True)
    assert _etat(reprise) == RECONNUE


def test_trace_non_exportee_conservee(reprise):
    """Une trace que le curseur d'export n'a pas atteinte n'est pas effacee, meme echue."""
    segment = audit_chaine.segment_repris(reprise, [])
    limite = MAINTENANT + timedelta(days=5 * AN)
    assert purge._purger_avant_reprise(reprise, segment, limite, limite, 5)[::2] == (5, False)
    assert _trace_presente(reprise) and _etat(reprise) == RECONNUE


def test_reprise_ne_reutilise_aucun_rang(rompue):
    _modifier(rompue, AuditLog.id == 5, chaine_seq=2)
    assert _reprendre(rompue).chaine_seq == 5
    rompue.execute(delete(AuditLog))
    audit_chaine.enregistrer_ancre_purge(rompue, date_limite="2026-01-01", nb_supprimees=1, dernier_seq_purge=40,
                                         dernier_empreinte_purgee="a" * 64)
    rompue.commit()
    assert _reprendre(rompue, cle_changee=True).chaine_seq == 41


def _ancre_factice(session, rang):
    session.add(AuditAncre(motif="purge_rgpd", nb_supprimees=1, dernier_seq_purge=rang - 1, dernier_empreinte_purgee="a" * 64,
                           prochain_seq=rang, ancre_precedente="0" * 64, ancre_empreinte="b" * 64))
    session.commit()


@pytest.mark.parametrize("rang", [1000, 2**63 - 1])
@pytest.mark.parametrize("avant_reprise", [True, False])
def test_ancre_non_signee_sans_effet_sur_la_reprise(rompue, rang, avant_reprise):
    if avant_reprise:
        _ancre_factice(rompue, rang)
    assert _reprendre(rompue, cle_changee=True).chaine_seq == 6
    if not avant_reprise:
        _ancre_factice(rompue, rang)
    _ecrire(rompue, MAINTENANT, MAINTENANT)
    assert _etat(rompue) == RECONNUE
    assert _purger(rompue)["purge_chaine_suspendue"] is False


def test_rangs_negatifs_sans_effet_apres_la_reprise(rompue):
    _modifier(rompue, AuditLog.id > 0, chaine_seq=AuditLog.chaine_seq - 10**9)
    assert _reprendre(rompue, cle_changee=True).chaine_seq == 1
    _ecrire(rompue, MAINTENANT, MAINTENANT)
    assert _etat(rompue) == RECONNUE


def test_rang_demesure_refuse(rompue):
    _modifier(rompue, AuditLog.id == 5, chaine_seq=2**63 - 1)
    avant = _nombre(rompue)
    with pytest.raises(audit_reprise.RefusReprise):
        _reprendre(rompue)
    rompue.rollback()
    assert _nombre(rompue) == avant


def test_ligne_illisible_suspend_la_purge_et_refuse_la_reprise(monkeypatch, rompue):
    def illisible(*args):
        raise ValueError("year 20000 is out of range")

    avant = _nombre(rompue)
    monkeypatch.setattr(audit_chaine, "_controler", illisible)
    assert _etat(rompue) == ("rupture", "ligne_illisible")
    assert purge._resultat_execution(_purger(rompue)) == (0, "suspendue", "chaine_rompue")
    assert _commande(monkeypatch, "--oui", "--cle-changee") == 1
    assert _nombre(rompue) == avant + 1


def test_trace_gardee_si_le_sceau_restant_n_est_pas_nul(reprise):
    """Une ligne anterieure modifiee entre le controle et la suppression : la trace reste et la rupture est signalee."""
    segment = audit_chaine.segment_repris(reprise, [])
    _modifier(reprise, AuditLog.id == 4, detail="zz")
    limite = MAINTENANT + timedelta(days=5 * AN)
    assert purge._purger_avant_reprise(reprise, segment, limite, limite, None)[2] is False
    assert _trace_presente(reprise) and _etat(reprise) == ("rupture", "passe_altere")


@pytest.mark.parametrize("valeur, attendue", [("999999", 120), ("0", 12), ("-5", 60)])
def test_duree_lue_en_base_bornee(session, valeur, attendue):
    appsettings.put(session, purge.REPRISE_RETENTION_KEY, valeur)
    assert purge.retention_reprise_audit_mois(session) == attendue


def test_date_d_une_ligne_anterieure_ne_la_garde_pas_indefiniment(rompue):
    """La date des lignes d'un journal rompu n'est pas prouvee : elles partent au plus tard avec l'echeance de la reprise."""
    _modifier(rompue, AuditLog.id == 4, ts=MAINTENANT + timedelta(days=50 * AN))
    _reprendre(rompue)
    _purger(rompue, 200)
    assert rompue.get(AuditLog, 4) is None and _etat(rompue) == RECONNUE


def test_purge_du_passe_par_lots(monkeypatch, reprise):
    monkeypatch.setattr(purge, "LOT_PURGE_AUDIT", 1)
    assert _purger(reprise)["supprimees"] == 3
    assert _etat(reprise) == RECONNUE
    _purger(reprise, 200)
    assert _etat(reprise) == RECONNUE


def test_purge_interrompue_sans_fausse_alerte(monkeypatch, reprise):
    monkeypatch.setattr(purge, "LOT_PURGE_AUDIT", 1)
    enregistrer, appels = audit_chaine.enregistrer_ancre_purge, []

    def interrompre(*args, **kwargs):
        appels.append(1)
        if len(appels) == 2:
            raise RuntimeError("arret simule")
        return enregistrer(*args, **kwargs)

    monkeypatch.setattr(audit_chaine, "enregistrer_ancre_purge", interrompre)
    with pytest.raises(RuntimeError):
        _purger(reprise)
    assert _etat(reprise) == RECONNUE and len(appels) == 2
    monkeypatch.setattr(audit_chaine, "enregistrer_ancre_purge", enregistrer)
    assert _purger(reprise)["supprimees"] == 2
    assert _etat(reprise) == RECONNUE


def test_reprise_non_comptee_parmi_les_entrees_perimees(reprise):
    assert purge.candidats_audit_count(reprise, MAINTENANT + timedelta(days=200))[0] == 7


# Changement de cle

def test_cle_changee_refusee_sans_declaration(monkeypatch, session):
    audit_chaine.ecrire_entree(session, "systeme", "audit_chaine_activee", ts=VIEUX, activation=True)
    _ecrire(session, VIEUX, RECENT)
    monkeypatch.setattr(auth, "SECRET", "zz-autre-secret-fictif-pour-essai-0000")
    _ecrire(session, RECENT)
    avant = _nombre(session)
    assert _commande(monkeypatch, "--oui") == 1
    assert _nombre(session) == avant
    assert _commande(monkeypatch, "--oui", "--cle-changee") == 0
    assert json.loads(_derniere(session).detail)["cle_changee_declaree"] is True
    assert _etat(session) == RECONNUE


# Reglage de la duree

@pytest.mark.parametrize("valeur", [0, -1, 11, 121, "texte"])
def test_duree_invalide_refusee(valeur):
    from app.routers.api_v1 import ConservationIn
    from app.routers.rgpd import RetentionSetting
    with pytest.raises(ValidationError):
        RetentionSetting(mois=12, retention_reprise_audit_mois=valeur)
    with pytest.raises(ValidationError):
        ConservationIn(retention_reprise_audit_mois=valeur)


@pytest.mark.parametrize("journal, trace, appliquee", [
    (None, None, 0), (0, 60, 0), (84, 60, 84), (84, None, 84), (12, 60, 60), (12, None, 60), (60, 60, 60)])
def test_duree_appliquee_de_la_trace(session, journal, trace, appliquee):
    """La plus longue des deux durees ; 0 : journal illimite, la trace n'est pas purgee."""
    from app.audit_revues_api import ConservationOut
    from app.routers.rgpd import RetentionSetting, appliquer_retention, reglages
    appsettings.put(session, purge.AUDIT_RETENTION_KEY, "")   # aucun reglage : valeur par defaut
    _, apres = appliquer_retention(session, RetentionSetting(
        mois=12, retention_audit_mois=journal, retention_reprise_audit_mois=trace))
    assert purge.retention_reprise_appliquee_mois(session) == appliquee
    assert apres == reglages(session)
    assert apres["retention_reprise_audit_appliquee_mois"] == appliquee
    assert apres["retention_reprise_audit_mois"] == (trace or 60)
    assert ConservationOut(**apres).retention_reprise_audit_appliquee_mois == appliquee


def test_purge_et_reglages_partagent_la_duree_appliquee(monkeypatch, reprise):
    """La trace part a l'echeance rendue par la fonction que lisent aussi l'ecran et /v1."""
    monkeypatch.setattr(purge, "retention_reprise_appliquee_mois", lambda _session: 12)
    _purger(reprise, 2 * AN)
    assert not _trace_presente(reprise)


def test_changement_de_duree_trace(session):
    from app.routers.rgpd import RetentionSetting, appliquer_retention, detail_retention
    avant, apres = appliquer_retention(session, RetentionSetting(mois=12, retention_reprise_audit_mois=24))
    assert (avant["retention_reprise_audit_mois"], apres["retention_reprise_audit_mois"]) == (60, 24)
    assert "trace de reprise 60 -> 24 mois" in detail_retention(avant, apres)
    assert "trace de reprise" not in detail_retention(apres, apres)
