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

"""Purge RGPD : salaries sortis depuis plus longtemps que la duree de conservation.

Deroulement (bouton reserve a l'informatique, rappel par e-mail si la purge n'est pas faite) :
1. la base est purgee (salarie, remises, signatures, besoins) ; les PDF scelles du salarie sont suivis dans `purge_documents` ;
2. partage SMB, WebDAV ou volume local : le PDF est deplace dans le dossier A_PURGER du meme moteur (quarantaine), puis supprime
   definitivement par Kikan une fois le delai de grace ecoule ;
3. SharePoint et DocuWare : Kikan ne supprime rien, il liste les documents que l'equipe de la GED doit supprimer ; l'informatique confirme ensuite.
Duree de conservation et delai de grace sont des reglages (jamais codes en dur). Le journal ne contient jamais de nom ni de matricule :
seulement des nombres et l'empreinte SHA-256 des PDF supprimes.
"""
import calendar
import json
import logging
import time
from datetime import date, datetime, timedelta, timezone

from fastapi import HTTPException
from sqlalchemy import and_, delete, func, or_
from sqlmodel import Session, col, select

from . import appsettings, audit_attente, audit_chaine, depot_verrou, ordre_verrous, revue_acces, siem, tickets as tickets_svc
from .audit import ATTENTE_LOT_SEC, JournalOccupe, audit, audit_en_file, ecrire_dans_session, sceller, trace
from .docname import fuseau, heure_locale, jour_local
from .filestore import (
    DOCUMENT_ONLY, StorageError, delete_attachment, delete_document, lister_documents,
    mettre_en_quarantaine, mettre_en_quarantaine_attachment, nettoyer_dossiers_vides, parse_reference, sortir_de_quarantaine,
)
from .models import (
    Assignment, AssignmentAsset, AuditAncre, AuditLog, Besoin, EchangeRetour, EmployeeStatus, ExternalLink, Policy, PurgeDocument, Signature, User, UserApplication, utcnow,
)
from .revues_rgpd_actions_regles import AUDIT_RETENTION_BORNES, REPRISE_RETENTION_BORNES

log = logging.getLogger("kikan.purge")


class RefusPurgeAudit(HTTPException):
    """Refus de purge (409) avec motif explicite : retention_illimitee ou garde_syslog."""

    def __init__(self, detail: str, motif: str):
        super().__init__(status_code=409, detail=detail)
        self.motif = motif


RETENTION_KEY = "retention_apres_sortie_mois"
GRACE_KEY = "purge_delai_grace_jours"
AUDIT_RETENTION_KEY = "retention_audit_mois"
REPRISE_RETENTION_KEY = "retention_reprise_audit_mois"
RETENTION_DEFAUT = 12      # valeurs proposees a l'installation ; modifiables dans la page RGPD
GRACE_DEFAUT = 30
# Reglage absent : illimitee (installation existante). Une installation neuve recoit 12 mois a la migration 0057.
AUDIT_RETENTION_DEFAUT = 0
REPRISE_RETENTION_DEFAUT = 60  # trace d'une reprise du journal d'audit : 5 ans
REPRISE_RETENTION_MIN, REPRISE_RETENTION_MAX = REPRISE_RETENTION_BORNES
RETENTION_MAX = 240
GRACE_MAX = 365
AUDIT_RETENTION_MIN, AUDIT_RETENTION_MAX = AUDIT_RETENTION_BORNES
LOT_PURGE_AUDIT = 1000
PLANIFICATION_KEY = "purge_audit_planifiee"
CLE_DERNIER_JOUR = "purge_audit_dernier_jour"
HEURE_PURGE_KEY = "purge_audit_heure"
HEURE_PURGE_AUDIT = 3
HEURE_PURGE_MIN = 0
HEURE_PURGE_MAX = 23
VERROU_PURGE_AUDIT = 4_100_842
CLE_DERNIERE_EXECUTION = "purge_audit_derniere_execution"
ISSUES_PURGE = frozenset({"ok", "limitee", "suspendue", "refusee", "illimitee"})
MOTIFS_PURGE = frozenset({"garde_syslog", "ligne_sans_rang", "origine_absente", "chaine_rompue", "retention_illimitee", "refusee"})


def retention_mois(session: Session) -> int:
    return appsettings.lire_entier(appsettings.get(session, RETENTION_KEY), RETENTION_DEFAUT, 0, RETENTION_MAX,
                                   illisible=RETENTION_MAX)


def delai_grace(session: Session) -> int:
    return appsettings.lire_entier(appsettings.get(session, GRACE_KEY), GRACE_DEFAUT, 0, GRACE_MAX,
                                   illisible=GRACE_MAX)


def retention_audit_mois(session: Session) -> int:
    return appsettings.lire_entier(appsettings.get(session, AUDIT_RETENTION_KEY), AUDIT_RETENTION_DEFAUT,
                                   AUDIT_RETENTION_MIN, AUDIT_RETENTION_MAX, illisible=0)


def retention_reprise_audit_mois(session: Session) -> int:
    """Duree reglee pour la trace d'une reprise du journal (voir retention_reprise_appliquee_mois)."""
    return appsettings.lire_entier(appsettings.get(session, REPRISE_RETENTION_KEY), REPRISE_RETENTION_DEFAUT,
                                   REPRISE_RETENTION_MIN, REPRISE_RETENTION_MAX)


def duree_reprise_appliquee_mois(audit_mois: int, reprise_mois: int) -> int:
    """Duree appliquee a la trace de reprise (en mois ; 0 = illimitee), jamais plus courte que celle du journal."""
    return max(audit_mois, reprise_mois) if audit_mois > 0 else 0


def durees_purge_audit_appliquees(planifiee: bool, audit_mois: int, reprise_mois: int) -> tuple[int | None, int | None]:
    """Durees reellement appliquees par la purge planifiee (journal, trace de reprise) ; None = illimitee ou inactive."""
    if not planifiee or audit_mois <= 0:
        return None, None
    return audit_mois, duree_reprise_appliquee_mois(audit_mois, reprise_mois)


def est_baisse_duree_appliquee(avant: int | None, apres: int | None) -> bool:
    """Vrai ssi la duree reellement appliquee devient plus courte (None = illimitee ou purge inactive)."""
    return apres is not None and (avant is None or apres < avant)


def retention_reprise_appliquee_mois(session: Session) -> int:
    """Duree appliquee a cette trace : jamais plus courte que celle du journal ; 0 = illimitee, comme le journal."""
    return duree_reprise_appliquee_mois(retention_audit_mois(session), retention_reprise_audit_mois(session))


def _date_limite(mois: int, now_utc: datetime | None) -> datetime:
    limite = add_months((now_utc or utcnow()).date(), -mois)
    return datetime(limite.year, limite.month, limite.day)


def audit_date_limite(session: Session, now_utc: datetime | None = None) -> datetime | None:
    """Date limite UTC (00:00:00 naive) avant laquelle les entrees d'audit sont purgeables, ou None si illimitee."""
    mois = retention_audit_mois(session)
    return _date_limite(mois, now_utc) if mois > 0 else None


def candidats_audit_count(session: Session, now_utc: datetime | None = None) -> tuple[int, date | None]:
    """Nombre d'entrees du journal d'audit anterieures a la date limite UTC, et cette date (None si illimitee)."""
    cutoff = audit_date_limite(session, now_utc)
    if cutoff is None:
        return 0, None
    count = session.exec(select(func.count()).select_from(AuditLog)
                         .where(AuditLog.ts < cutoff, AuditLog.action != audit_chaine.ACTION_REPRISE)).one()
    return int(count or 0), cutoff.date()


def _curseur_siem(session: Session) -> int:
    """Curseur syslog (dernier rang exporte) ; absent, illisible ou incoherent = refus par defaut."""
    brut = appsettings.get(session, siem.CLE_CURSEUR)
    if brut is None or not str(brut).strip():
        raise RefusPurgeAudit(
            "Purge du journal d'audit refusée : l'export SIEM syslog est actif mais son curseur est absent (refus par défaut)",
            "garde_syslog",
        )
    try:
        curseur = int(str(brut).strip())
    except ValueError as exc:
        raise RefusPurgeAudit(
            "Purge du journal d'audit refusée : le curseur de l'export SIEM syslog est illisible (refus par défaut)",
            "garde_syslog",
        ) from exc
    if curseur < 0:
        raise RefusPurgeAudit(
            "Purge du journal d'audit refusée : le curseur de l'export SIEM syslog est incohérent (refus par défaut)",
            "garde_syslog",
        )
    tete = int(session.exec(select(func.max(AuditLog.chaine_seq))).one() or 0)
    if curseur > tete:
        raise RefusPurgeAudit(
            "Purge du journal d'audit refusée : le curseur de l'export SIEM syslog est incohérent (refus par défaut)",
            "garde_syslog",
        )
    return curseur


def planification_active(session: Session) -> bool:
    """Purge planifiee active ? Desactivee par defaut (absente ou 0)."""
    return (appsettings.get(session, PLANIFICATION_KEY) or "0").strip().lower() in ("1", "true", "oui", "on")


def heure_purge_audit(session: Session) -> int:
    """Heure locale (0 a 23, defaut 3) de la purge planifiee du journal d'audit ; illisible -> 3."""
    return appsettings.lire_entier(
        appsettings.get(session, HEURE_PURGE_KEY),
        HEURE_PURGE_AUDIT, HEURE_PURGE_MIN, HEURE_PURGE_MAX,
        illisible=HEURE_PURGE_AUDIT,
    )


def regler_planification(session: Session, actif: bool) -> None:
    appsettings.put(session, PLANIFICATION_KEY, "1" if actif else "0")


def _resultat_execution(res: dict) -> tuple[int, str, str | None]:
    lignes = int(res.get("supprimees") or 0)
    if res.get("purge_chaine_suspendue"):
        return lignes, "suspendue", res["raison_suspension_chaine"]
    if res.get("limitee_par_siem"):
        return lignes, "limitee", "garde_syslog"
    return lignes, "ok", None


def _enregistrer_execution(session: Session, *, mode: str, date: datetime, lignes: int, issue: str, motif: str | None) -> None:
    appsettings.put(session, CLE_DERNIERE_EXECUTION, json.dumps({
        "date": date.replace(microsecond=0).isoformat(timespec="seconds"),
        "mode": mode,
        "lignes_purgees": int(lignes),
        "issue": issue,
        "motif": motif,
    }, sort_keys=True))


def _motif_refus_audit(exc: HTTPException) -> str:
    return exc.motif if isinstance(exc, RefusPurgeAudit) else "refusee"


def _lire_derniere_execution(session: Session) -> dict | None:
    brut = appsettings.get(session, CLE_DERNIERE_EXECUTION)
    if not brut:
        return None
    try:
        valeur = json.loads(brut)
    except (ValueError, TypeError):
        return None
    if not isinstance(valeur, dict):
        return None
    date, mode = valeur.get("date"), valeur.get("mode")
    lignes, issue, motif = valeur.get("lignes_purgees"), valeur.get("issue"), valeur.get("motif")
    if not isinstance(date, str):
        return None
    try:
        date_valide = datetime.fromisoformat(date)
    except ValueError:
        return None
    if date_valide.tzinfo is not None:
        return None
    if (not isinstance(mode, str) or mode not in ("manuelle", "planifiee") or not isinstance(lignes, int)
            or isinstance(lignes, bool) or lignes < 0 or not isinstance(issue, str) or issue not in ISSUES_PURGE):
        return None
    if not isinstance(motif, str) or motif not in MOTIFS_PURGE:
        motif = None
    return {"date": date_valide.isoformat(timespec="seconds"), "mode": mode, "lignes_purgees": lignes,
            "issue": issue, "motif": motif}


def prochaine_purge_audit(session: Session, now: datetime | None = None) -> str | None:
    """Prochaine echeance locale convertie en UTC naive ISO, ou None si desactivee/illimitee."""
    if not planification_active(session) or retention_audit_mois(session) <= 0:
        return None
    local = heure_locale(now or utcnow())
    jour = local.date().isoformat()
    # Aujourd'hui reste annonce tant que le marqueur du jour est absent (la purge du jour n'a pas encore tourne),
    # meme apres l'heure reglee ; une fois le jour marque traite, l'echeance passe au lendemain.
    # fold=0 : au passage a l'heure d'hiver, on vise la premiere occurrence de l'heure locale ;
    # au passage a l'heure d'ete (ex. 02:00 inexistant a Paris), fold=0 convertit a l'instant exact ou l'heure saute.
    jour_cible = local.date() + (timedelta(days=1) if appsettings.get(session, CLE_DERNIER_JOUR) == jour else timedelta(days=0))
    heure = heure_purge_audit(session)
    cible = datetime(jour_cible.year, jour_cible.month, jour_cible.day, heure, 0, 0, tzinfo=fuseau(), fold=0)
    return cible.astimezone(timezone.utc).replace(tzinfo=None).isoformat(timespec="seconds")


def etat_purge_audit(session: Session, now: datetime | None = None) -> dict:
    """Derniere execution et prochaine echeance de la purge du journal, sans aucune donnee personnelle."""
    return {
        "planification_active": planification_active(session),
        "retention_audit_mois": retention_audit_mois(session),
        "purge_audit_heure": heure_purge_audit(session),
        "derniere_execution": _lire_derniere_execution(session),
        "prochaine_execution": prochaine_purge_audit(session, now),
    }


def lancer_purge_audit(session: Session, actor: str, now_utc: datetime | None = None) -> dict:
    """Purge manuelle : une seule purge (manuelle ou planifiee) a la fois, 409 si une autre est en cours."""
    with depot_verrou.verrou_unique(VERROU_PURGE_AUDIT) as pris:
        if not pris:
            raise HTTPException(409, "Une purge du journal d'audit est déjà en cours : réessayez dans quelques instants")
        try:
            res = purger_audit(session, actor, now_utc=now_utc)
        except HTTPException as exc:
            session.rollback()
            _enregistrer_execution(session, mode="manuelle", date=now_utc or utcnow(), lignes=0,
                                   issue="refusee", motif=_motif_refus_audit(exc))
            session.commit()
            raise
        lignes, issue, motif = _resultat_execution(res)
        _enregistrer_execution(session, mode="manuelle", date=now_utc or utcnow(), lignes=lignes,
                               issue=issue, motif=motif)
        session.commit()
        return res


def purger_audit(session: Session, actor: str, now_utc: datetime | None = None, *, marqueur_jour: str | None = None) -> dict:
    """Supprime par lots les entrees d'audit anterieures a la date limite UTC (1000 lignes au plus par lot).

    Chaque lot est une transaction qui prend d'abord le verrou de chaine (rang 8), comme l'ecrivain, avant toute
    lecture ou suppression. Les lignes sans rang purgeables sont traitees d'abord (verifier_chaine les exige avant
    la chaine et refuse toute ligne sans rang des qu'une ancre existe) ; les lots chanes ne sont traites que s'il
    n'en reste aucune et suivent un prefixe continu de `chaine_seq` : un rang non purgeable (date ou curseur SIEM)
    ou discontinu arrete la purge au lieu de laisser un trou. Chaque lot chane consigne l'ancre signee de son
    dernier `chaine_seq` supprime dans la meme transaction. Toute la chaine est controlee avant la premiere suppression : une
    rupture non reconnue par une reprise suspend la purge, qui sinon en effacerait la trace. Le verrou n'est jamais tenu entre
    deux lots, donc les ecritures d'audit concurrentes aboutissent entre les lots ; une interruption entre deux lots laisse la chaine
    verifiable. La duree d'attente du verrou et sa duree de detention sont mesurees par lot. L'entree finale
    `audit_purge` (sans donnee personnelle) resume le total, la limite et les ancres.
    """
    mois = retention_audit_mois(session)
    if mois <= 0:
        raise RefusPurgeAudit(
            "La conservation du journal d'audit est illimitée (0) : aucune purge possible",
            "retention_illimitee",
        )
    cutoff = audit_date_limite(session, now_utc)
    limite_iso = cutoff.date().isoformat()
    siem_actif = siem.demande_actif()
    curseur_siem = _curseur_siem(session) if siem_actif else None
    point = audit_chaine.lire_point_export(session) if siem_actif else None
    if point is not None:
        curseur_siem = min(curseur_siem, point.seq)  # le curseur n'est pas signe
    cond_date = col(AuditLog.ts) < cutoff
    if siem_actif:
        cond_suppression = and_(
            cond_date,
            or_(col(AuditLog.chaine_seq).is_(None), col(AuditLog.chaine_seq) <= curseur_siem),
        )
        entrees_conservees_siem = int(session.exec(
            select(func.count()).select_from(AuditLog)
            .where(cond_date, col(AuditLog.chaine_seq) > curseur_siem)
        ).one() or 0)
    else:
        cond_suppression = cond_date
        entrees_conservees_siem = 0
    limitee_par_siem = bool(siem_actif and entrees_conservees_siem > 0)
    motif_rupture = audit_chaine.verifier_chaine(session)["motif_rupture"]
    purge_chaine_suspendue = motif_rupture not in (None, audit_chaine.RUPTURE_RECONNUE)
    raison_suspension_chaine = _raison_suspension(session, motif_rupture) if purge_chaine_suspendue else None
    ancres = [] if purge_chaine_suspendue else audit_chaine.lire_ancres(session)
    segment = None if purge_chaine_suspendue else audit_chaine.segment_repris(session, ancres)
    if siem_actif and segment is not None and segment.reprise is not None and not siem.reprise_annoncee(session, segment):
        raise RefusPurgeAudit(
            "Purge du journal d'audit refusée : l'export SIEM syslog n'a pas encore annoncé au SIEM les entrées antérieures à la reprise",
            "garde_syslog",
        )
    origine = None if purge_chaine_suspendue or ancres or segment else audit_chaine.origine_valide(session)
    debut_chaine_id = int(origine.id) if origine is not None else 0
    seq_attendu = segment.prochain_seq if segment else int(ancres[-1].prochain_seq) if ancres else 1
    id_max_passe = segment.id_max if segment else 0
    session.commit()  # ferme la transaction de lecture : chaque lot commence par le verrou de chaine
    audit_attente.purger(session, cutoff, siem_actif=siem_actif)
    session.commit()
    supprimees = 0
    ancres_ids: list[int] = []
    trace_effacee = False
    if segment is not None and segment.reprise is not None:
        supprimees, ancres_ids, trace_effacee = _purger_avant_reprise(
            session, segment, cutoff, _date_limite(retention_reprise_appliquee_mois(session), now_utc), curseur_siem)
    lots = 0
    attente_max_verrou = 0.0
    duree_max_verrou = 0.0
    # Phase 1 : lignes sans rang purgeables, avant toute ancre de purge. Une ligne sans rang apres l'origine est une rupture :
    # la purge la laisse en place.
    cond_anterieure = and_(col(AuditLog.chaine_seq).is_(None), col(AuditLog.id) < debut_chaine_id)
    while origine is not None:
        try:
            debut_attente = time.perf_counter()
            audit_chaine.verrouiller_chaine(session)
            debut_detention = time.perf_counter()
            ids = [int(ligne) for ligne in session.exec(
                select(AuditLog.id)
                .where(cond_suppression, cond_anterieure)
                .order_by(col(AuditLog.id).asc())
                .limit(LOT_PURGE_AUDIT)
            ).all()]
            if not ids:
                session.rollback()
                break
            res = session.exec(
                delete(AuditLog).where(
                    cond_suppression,
                    cond_anterieure,
                    col(AuditLog.id) >= ids[0],
                    col(AuditLog.id) <= ids[-1],
                )
            )
            supprimees_lot = int(res.rowcount or 0)
            if supprimees_lot != len(ids):
                raise RuntimeError(
                    f"Purge du journal d'audit : lot de {len(ids)} entrees sans rang selectionnees "
                    f"mais {supprimees_lot} supprimee(s)"
                )
            session.commit()
        except Exception:
            session.rollback()
            raise
        attente_max_verrou = max(attente_max_verrou, debut_detention - debut_attente)
        duree_max_verrou = max(duree_max_verrou, time.perf_counter() - debut_detention)
        supprimees += supprimees_lot
        lots += 1
    # Phase 2 : prefixe continu de chaine_seq, uniquement sans ligne sans rang restante.
    while not purge_chaine_suspendue:
        try:
            debut_attente = time.perf_counter()
            audit_chaine.verrouiller_chaine(session)
            debut_detention = time.perf_counter()
            reste_sans_rang = int(session.exec(
                select(func.count()).select_from(AuditLog)
                .where(col(AuditLog.chaine_seq).is_(None), col(AuditLog.id) > id_max_passe)
            ).one() or 0)
            if reste_sans_rang > 0:
                purge_chaine_suspendue = True
                raison_suspension_chaine = "ligne_sans_rang"
                session.rollback()
                break
            lignes = session.exec(
                select(AuditLog.chaine_seq, AuditLog.chaine_precedent, AuditLog.chaine_empreinte, AuditLog.ts)
                .where(col(AuditLog.chaine_seq) >= seq_attendu)
                .order_by(col(AuditLog.chaine_seq).asc())
                .limit(LOT_PURGE_AUDIT)
            ).all()
            retenues: list[tuple[int, str]] = []
            attendu = seq_attendu
            for seq, precedent, emp, ts in lignes:
                seq_i = int(seq)
                if seq_i != attendu or ts is None or ts >= cutoff:
                    break
                if siem_actif and seq_i > curseur_siem:
                    break
                if not precedent or not emp:
                    purge_chaine_suspendue = True
                    raison_suspension_chaine = "ligne_sans_rang"
                    break
                retenues.append((seq_i, str(emp)))
                attendu += 1
            if not retenues:
                session.rollback()
                break
            seq_min = retenues[0][0]
            seq_max = retenues[-1][0]
            res = session.exec(
                delete(AuditLog).where(
                    col(AuditLog.chaine_seq) >= seq_min,
                    col(AuditLog.chaine_seq) <= seq_max,
                )
            )
            supprimees_lot = int(res.rowcount or 0)
            if supprimees_lot != len(retenues):
                raise RuntimeError(
                    f"Purge du journal d'audit : lot de {len(retenues)} entrees chainees selectionnees "
                    f"mais {supprimees_lot} supprimee(s)"
                )
            ancre = audit_chaine.enregistrer_ancre_purge(
                session,
                date_limite=limite_iso,
                nb_supprimees=supprimees_lot,
                dernier_seq_purge=seq_max,
                dernier_empreinte_purgee=retenues[-1][1],
                ancre_prec=segment.lien_ancre if segment else None,
            )
            if segment:
                segment.lien_ancre = ancre.ancre_empreinte
            ancres_ids.append(int(ancre.id))
            session.commit()
        except Exception:
            session.rollback()
            raise
        attente_max_verrou = max(attente_max_verrou, debut_detention - debut_attente)
        duree_max_verrou = max(duree_max_verrou, time.perf_counter() - debut_detention)
        supprimees += supprimees_lot
        lots += 1
        seq_attendu = seq_max + 1
    detail = f"{supprimees} entree(s) anterieure(s) au {limite_iso} (conservation {mois} mois)"
    if len(ancres_ids) == 1:
        detail += f" ; ancre #{ancres_ids[0]}"
    elif ancres_ids:
        detail += " ; ancres #" + ", #".join(str(i) for i in ancres_ids)
    if trace_effacee:
        detail += " ; trace de reprise echue effacee"
    if purge_chaine_suspendue:
        detail += f" ; suspendue ({raison_suspension_chaine})"
    if limitee_par_siem:
        detail += (
            f" ; limitee par l'export syslog (curseur {curseur_siem}, "
            f"{entrees_conservees_siem} entree(s) ancienne(s) conservee(s))"
        )
    if marqueur_jour is not None:
        # Ecrit avant l'entree chainee : le flush de ecrire_dans_session prend la ligne Setting (rang 7) avant le verrou de chaine (rang 8),
        # et la trace audit_purge + le marqueur du jour sont valides par le meme commit.
        appsettings.put(session, CLE_DERNIER_JOUR, marqueur_jour)
    ecrire_dans_session(session, actor, "audit_purge", detail=detail)
    session.commit()
    log.info(
        "Purge du journal d'audit : %d lot(s), %d entree(s) supprimee(s), "
        "attente max verrou par lot %.1f ms, duree max verrou par lot %.1f ms",
        lots, supprimees, attente_max_verrou * 1000, duree_max_verrou * 1000,
    )
    return {
        "supprimees": supprimees,
        "date_limite": limite_iso,
        "retention_audit_mois": mois,
        "limitee_par_siem": limitee_par_siem,
        "raison_limite_siem": "curseur_syslog" if limitee_par_siem else None,
        "entrees_conservees_siem": entrees_conservees_siem,
        "purge_chaine_suspendue": purge_chaine_suspendue,
        "raison_suspension_chaine": raison_suspension_chaine,
    }


def _raison_suspension(session: Session, motif_rupture: str) -> str:
    if motif_rupture == audit_chaine.LIGNE_ILLISIBLE:
        return "chaine_rompue"
    ancres = audit_chaine.lire_ancres(session)
    if audit_chaine.segment_repris(session, ancres) is None:
        depart_authentique = audit_chaine.ancres_authentiques(ancres) if ancres else audit_chaine.origine_valide(session)
        if not depart_authentique:
            return "origine_absente"
    return "ligne_sans_rang" if motif_rupture in ("ligne_non_chainee", "colonnes_incompletes") else "chaine_rompue"


def _purger_avant_reprise(session: Session, segment: audit_chaine.Segment, limite: datetime, limite_trace: datetime,
                          curseur_siem: int | None) -> tuple[int, list[int], bool]:
    """Lignes anterieures a la reprise : leur date n'est pas prouvee, elles partent au plus tard avec l'echeance de la reprise.
    Les entrees de reprise suivent leur propre duree. La derniere part seulement quand il ne reste aucune ligne anterieure, et
    une ancre signee en garde le nombre. Rend le nombre de lignes supprimees, les ancres posees et si la trace a ete effacee."""
    reprise = segment.reprise
    reprise_id, reprise_ts, reprise_seq = int(reprise.id), reprise.ts, int(reprise.chaine_seq)
    est_reprise = col(AuditLog.action) == audit_chaine.ACTION_REPRISE
    conditions = [col(AuditLog.id) <= segment.id_max]
    if reprise_ts >= limite:
        conditions.append(or_(est_reprise, col(AuditLog.ts) < limite))
    if reprise_ts >= limite_trace:
        conditions.append(or_(~est_reprise, col(AuditLog.ts) < limite_trace))
    if curseur_siem is not None:
        conditions.append(or_(col(AuditLog.chaine_seq).is_(None), col(AuditLog.chaine_seq) <= curseur_siem))
    ancres_ids: list[int] = []

    def ancrer(motif: str, nb: int, dernier_seq: int, empreinte: str) -> None:
        ancre = audit_chaine.enregistrer_ancre_purge(
            session, date_limite=limite.date().isoformat(), nb_supprimees=nb, dernier_seq_purge=dernier_seq,
            dernier_empreinte_purgee=empreinte, motif=motif, ancre_prec=segment.lien_ancre)
        ancres_ids.append(int(ancre.id))
        segment.lien_ancre = ancre.ancre_empreinte
        session.commit()

    supprimees = 0
    trace_effacee = False
    try:
        while True:
            audit_chaine.verrouiller_chaine(session)
            lignes = session.exec(select(AuditLog).where(*conditions).order_by(col(AuditLog.id).asc()).limit(LOT_PURGE_AUDIT)
                                  .execution_options(populate_existing=True)).all()
            if not lignes:
                break
            segment.passe_sceau = audit_chaine.sceau_hex(int(segment.passe_sceau, 16) - audit_chaine.sceau_lignes(lignes))
            segment.passe_nb -= len(lignes)
            supprimees += len(lignes)
            session.exec(delete(AuditLog).where(col(AuditLog.id).in_([ligne.id for ligne in lignes])))
            ancrer(audit_chaine.ANCRE_PASSE, len(lignes), 0, segment.passe_sceau)
        exportee = curseur_siem is None or reprise_seq <= curseur_siem
        passe_vide = (segment.passe_nb, segment.passe_sceau) == (0, audit_chaine.sceau_hex(0))
        if passe_vide and reprise_ts < limite_trace and exportee:
            trace_effacee = True
            supprimees += 1
            session.exec(delete(AuditLog).where(col(AuditLog.id) == reprise_id))
            ancrer(audit_chaine.ANCRE_REPRISE_EFFACEE, segment.reprises, segment.prochain_seq - 1, segment.precedent)
        session.rollback()
    except Exception:
        session.rollback()
        raise
    return supprimees, ancres_ids, trace_effacee


def purger_audit_planifie(session: Session, now: datetime | None = None) -> dict | None:
    """Purge planifiee nocturne (une fois par jour local a partir de l'heure reglee), acteur systeme."""
    now = now or utcnow()
    if not planification_active(session):
        return None
    local = heure_locale(now)
    if local.hour < heure_purge_audit(session):
        return None
    jour = local.date().isoformat()
    if appsettings.get(session, CLE_DERNIER_JOUR) == jour:
        return None
    with depot_verrou.verrou_unique(VERROU_PURGE_AUDIT) as pris:
        if not pris:
            return None
        if not planification_active(session) or local.hour < heure_purge_audit(session) or appsettings.get(session, CLE_DERNIER_JOUR) == jour:
            return None
        if retention_audit_mois(session) <= 0:
            resultat = {"executee": False, "motif": "retention_illimitee"}
            appsettings.put(session, CLE_DERNIER_JOUR, jour)
            _enregistrer_execution(session, mode="planifiee", date=now, lignes=0, issue="illimitee",
                                   motif="retention_illimitee")
            session.commit()
            return resultat
        else:
            try:
                res = purger_audit(session, "systeme", now_utc=now, marqueur_jour=jour)
                lignes, issue, motif = _resultat_execution(res)
                _enregistrer_execution(session, mode="planifiee", date=now, lignes=lignes, issue=issue, motif=motif)
                session.commit()
                return {"executee": True, "motif": None, "purge": res}
            except HTTPException as exc:
                session.rollback()
                motif = exc.motif if isinstance(exc, RefusPurgeAudit) else "refusee"
                log.warning("Purge planifiee du journal d'audit non executee (motif=%s) : %s", motif, exc.detail)
                # Le jour reste marque traite (pas de nouvelle tentative le meme jour) ; la trace audit_purge_refusee
                # et le marqueur partagent le meme commit.
                appsettings.put(session, CLE_DERNIER_JOUR, jour)
                _enregistrer_execution(session, mode="planifiee", date=now, lignes=0, issue="refusee", motif=motif)
                ecrire_dans_session(session, "systeme", "audit_purge_refusee", detail=motif)
                session.commit()
                return {"executee": False, "motif": motif}


def add_months(d: date, months: int) -> date:
    m = d.month - 1 + months
    y = d.year + m // 12
    m = m % 12 + 1
    return date(y, m, min(d.day, calendar.monthrange(y, m)[1]))


def candidats(session: Session, today: date | None = None) -> list[User]:
    """Salaries sortis dont la date de sortie + duree de conservation est atteinte."""
    retention, today = retention_mois(session), today or jour_local()
    users = session.exec(select(User).where(User.statut == EmployeeStatus.sorti)).all()
    return [u for u in users if u.date_sortie and add_months(u.date_sortie, retention) <= today]


def _moteur(reference: str) -> str:
    try:
        return parse_reference(reference)[0]
    except StorageError:
        return "inconnu"


def purger(session: Session, actor: str, ids: list[int] | None = None, today: date | None = None) -> dict:
    """Purge la base (ids=None : tous les salaries eligibles ; ids=[] : aucun) puis range les PDF en quarantaine."""
    today = today or jour_local()
    selection = candidats(session, today)
    if ids is not None:
        wanted = set(ids)
        selection = [u for u in selection if u.id in wanted]
    echeance = today + timedelta(days=delai_grace(session))
    nb_documents = 0
    nb_tickets = 0
    # Ordre unique des verrous (app/ordre_verrous.py) : les salaries puis leurs comptes, en une seule requete ordonnee, AVANT les
    # tickets et les autres lignes metier. Sans cela, les comptes etaient pris un a un, dans l'ordre des salaries, a l'inverse
    # d'une suppression en lot simultanee (/v1) qui les prend par identifiant croissant.
    ordre_verrous.verrouiller_salaries_et_comptes(session, [u.id for u in selection])
    ordre_verrous.verrouiller_tickets_salaries(session, [u.id for u in selection])
    # ids=[] ne purge rien ; sinon les lignes de revue restees sans salarie partent avec celles des purges.
    orphelines = revue_acces.effacer_lignes_salaries(session, [u.id for u in selection], orphelines=ids != [])
    from . import edr_socle
    edr_socle.effacer_dernier_utilisateur_salaries(session, [u.id for u in selection])
    for user in selection:
        from .auth import supprimer_compte_salarie
        from . import preparations_service
        preparations_service.supprimer_preparations_salarie(session, user.id)
        nb_tickets += tickets_svc.purger_tickets_salarie(session, user.id)
        supprimer_compte_salarie(session, user.id)
        for besoin in session.exec(select(Besoin).where(Besoin.user_id == user.id)).all():
            for lien in session.exec(select(ExternalLink).where(ExternalLink.objet == "besoin", ExternalLink.kikan_id == besoin.id)).all():
                session.delete(lien)  # identifiant externe donne par l'API /v1 : ne survit pas au besoin
            session.delete(besoin)  # references une remise : supprimes avant elles
        session.flush()
        for assignment in session.exec(select(Assignment).where(Assignment.user_id == user.id)).all():
            # Verrou de ligne : une reprise du stockage ne change pas la reference entre cette lecture et la suppression.
            for sig in session.exec(select(Signature).where(Signature.assignment_id == assignment.id)
                                    .order_by(Signature.id).with_for_update()).all():
                if sig.ged_reference:  # suivi dans la meme transaction : jamais de PDF orphelin sans trace
                    moteur = _moteur(sig.ged_reference)
                    session.add(PurgeDocument(reference=sig.ged_reference, moteur=moteur, empreinte=sig.empreinte_doc, echeance=echeance,
                                              statut="ged_a_supprimer" if moteur in DOCUMENT_ONLY else "a_deplacer"))
                    nb_documents += 1
                session.delete(sig)
            for link in session.exec(select(AssignmentAsset).where(AssignmentAsset.assignment_id == assignment.id)).all():
                session.delete(link)
            for retour in session.exec(select(EchangeRetour).where(EchangeRetour.assignment_id == assignment.id)).all():
                session.delete(retour)
            for lien in session.exec(select(ExternalLink).where(ExternalLink.objet == "remise",
                                                                ExternalLink.kikan_id == assignment.id)).all():
                session.delete(lien)  # identifiant externe donne par l'API /v1 (remise_api.OBJET) : ne survit pas a la remise
            # Sans relation declaree entre les modeles, l'ordre des suppressions n'est pas garanti : enfants d'abord.
            session.flush()
            session.delete(assignment)
        session.flush()
        for ua in session.exec(select(UserApplication).where(UserApplication.user_id == user.id)).all():
            session.delete(ua)
        for lien in session.exec(select(ExternalLink).where(ExternalLink.objet == "user", ExternalLink.kikan_id == user.id)).all():
            session.delete(lien)  # correspondance avec un systeme externe (GLPI...) : ne survit pas au salarie
        session.flush()
        session.delete(user)
    detail = f"{len(selection)} salarie(s), {nb_documents} document(s) suivis, {nb_tickets} ticket(s) anonymise(s)"
    if orphelines:
        detail += f", {orphelines} ligne(s) de revue orpheline(s)"
    sceller(session, [trace(actor, "rgpd_purge", detail=detail)])
    session.commit()
    moved = deplacer_en_attente(session, actor)
    return {"count": len(selection), "documents": nb_documents, "tickets_anonymises": nb_tickets, "deplaces": moved["deplaces"], "en_attente": moved["en_attente"]}


def _reprendre(session: Session, doc_id: int, statut: str) -> PurgeDocument | None:
    """Reprend et verrouille la ligne juste avant l'effet externe ; None si un geste simultane l'a deja traitee."""
    return session.exec(select(PurgeDocument).where(PurgeDocument.id == doc_id, PurgeDocument.statut == statut)
                        .with_for_update().execution_options(populate_existing=True)).first()


def _sceller_intention(session: Session, actor: str, action: str, empreinte: str | None, moteur: str,
                       faits: int, libelle: str) -> None:
    """Scelle l'intention avant l'effet externe ; en cours de lot, indique combien ont deja abouti."""
    try:
        sceller(session, [trace(actor, action, target=empreinte, detail=moteur)])
    except JournalOccupe:
        if faits:
            raise JournalOccupe(f"Journal d'audit occupé : {faits} document(s) déjà {libelle}, relancez pour la suite") from None
        raise


def deplacer_en_attente(session: Session, actor: str) -> dict:
    """Range en quarantaine les PDF de la purge (reessaye a chaque purge tant que le partage est indisponible).
    Aussi appele apres un clic ou une annulation d'import deja valides : ne leve jamais (intention via audit, resultat en file)."""
    deplaces = en_attente = 0
    for doc_id in session.exec(select(PurgeDocument.id).where(PurgeDocument.statut == "a_deplacer").order_by(PurgeDocument.id)).all():
        doc = _reprendre(session, doc_id, "a_deplacer")
        if doc is None:
            session.rollback()
            continue
        audit(actor, "rgpd_document_quarantaine_demande", target=doc.empreinte, detail=doc.moteur)
        try:
            mover = mettre_en_quarantaine_attachment if doc.type_doc == "piece_jointe" else mettre_en_quarantaine
            doc.reference_quarantaine, digest = mover(doc.reference)
            doc.empreinte = doc.empreinte or digest
            doc.statut = "quarantaine"
            session.add(doc)
            deplaces += 1
        except StorageError as exc:
            if "introuvable" in str(exc).lower():  # deja absent : rien a purger
                audit_en_file(session, actor, "rgpd_document_absent", target=doc.empreinte)
                session.delete(doc)
            else:
                en_attente += 1
                audit_en_file(session, actor, "rgpd_document_non_deplace", detail=type(exc).__name__)
        session.commit()
    return {"deplaces": deplaces, "en_attente": en_attente}


def supprimer_echus(session: Session, actor: str, ids: list[int] | None = None, today: date | None = None) -> dict:
    """Suppression definitive des PDF en quarantaine dont l'echeance est atteinte.
    Intention scellee avant chaque effacement (503 si journal bloque) ; resultat en file dans la transaction qui met a jour la ligne."""
    today = today or jour_local()
    wanted = set(ids) if ids is not None else None
    supprimes = echecs = non_echus = 0
    for doc_id in session.exec(select(PurgeDocument.id).where(PurgeDocument.statut == "quarantaine").order_by(PurgeDocument.id)).all():
        doc = session.get(PurgeDocument, doc_id, populate_existing=True)
        if doc is None:
            continue
        if wanted is not None and doc.id not in wanted:
            continue
        if doc.echeance > today:
            non_echus += 1
            continue
        ref_q, empreinte, moteur, type_doc = doc.reference_quarantaine, doc.empreinte, doc.moteur, doc.type_doc
        _sceller_intention(session, actor, "rgpd_document_suppression_demande", empreinte, moteur, supprimes, "supprimé(s)")
        session.commit()
        doc = _reprendre(session, doc_id, "quarantaine")
        if doc is None or doc.echeance > today:
            session.rollback()
            continue
        deleter = delete_attachment if type_doc == "piece_jointe" else delete_document
        if deleter(ref_q):
            audit_en_file(session, actor, "rgpd_document_supprime", target=empreinte, detail=moteur)
            session.delete(doc)
            supprimes += 1
        else:
            echecs += 1
            audit_en_file(session, actor, "rgpd_document_non_supprime", detail=moteur)
        session.commit()
    return {"supprimes": supprimes, "echecs": echecs, "non_echus": non_echus}


def restaurer(session: Session, actor: str, ids: list[int]) -> dict:
    """Remet des PDF de la quarantaine a leur emplacement d'origine (reserve aux PDF scelles, refuse pour les PJ).
    Intention scellee avant chaque deplacement ; resultat en file dans la transaction."""
    rows = session.exec(select(PurgeDocument).where(PurgeDocument.statut == "quarantaine", PurgeDocument.id.in_(ids or [0]))).all()
    if any(doc.type_doc != "pdf_scelle" for doc in rows):
        raise HTTPException(409, "Les pièces jointes en quarantaine ne peuvent pas être restaurées")
    restaures = echecs = 0
    for doc_id in [d.id for d in rows]:
        doc = session.get(PurgeDocument, doc_id, populate_existing=True)
        if doc is None:
            continue
        ref_q, empreinte, moteur = doc.reference_quarantaine, doc.empreinte, doc.moteur
        _sceller_intention(session, actor, "rgpd_document_restauration_demande", empreinte, moteur, restaures, "restauré(s)")
        session.commit()
        doc = _reprendre(session, doc_id, "quarantaine")
        if doc is None or doc.type_doc != "pdf_scelle":
            session.rollback()
            continue
        try:
            sortir_de_quarantaine(ref_q)
        except StorageError as exc:
            echecs += 1
            audit_en_file(session, actor, "rgpd_document_non_restaure", detail=type(exc).__name__)
            session.commit()
            continue
        audit_en_file(session, actor, "rgpd_document_restaure", target=empreinte, detail=moteur)
        session.delete(doc)
        restaures += 1
        session.commit()
    return {"restaures": restaures, "echecs": echecs}


def confirmer_ged(session: Session, actor: str, ids: list[int]) -> dict:
    """L'equipe de la GED a supprime les documents : Kikan n'en garde que l'empreinte, dans le journal (scellee en lot)."""
    traces = []
    for doc in session.exec(select(PurgeDocument).where(PurgeDocument.statut == "ged_a_supprimer", PurgeDocument.id.in_(ids or [0]))).all():
        traces.append(trace(actor, "rgpd_ged_confirme", target=doc.empreinte, detail=doc.moteur))
        session.delete(doc)
    if traces:
        sceller(session, traces, attente_sec=ATTENTE_LOT_SEC)
    session.commit()
    return {"confirmes": len(traces)}


def etat(session: Session, today: date | None = None) -> dict:
    """Compteurs de la purge (page RGPD et rappels par e-mail)."""
    today = today or jour_local()
    docs = session.exec(select(PurgeDocument)).all()

    def n(statut, echus=False):
        return sum(1 for d in docs if d.statut == statut and (not echus or d.echeance <= today))

    audit_count, _ = candidats_audit_count(session)
    return {"candidats": len(candidats(session, today)), "a_deplacer": n("a_deplacer"), "quarantaine": n("quarantaine"),
            "quarantaine_echus": n("quarantaine", True), "ged": n("ged_a_supprimer"), "ged_echus": n("ged_a_supprimer", True),
            "tickets_clos": len(tickets_svc.candidats_tickets_clos(session, today)),
            "tickets_stats": len(tickets_svc.candidats_stats_tickets(session, today)),
            "audit": audit_count}


CHARTE_ORPHELINE_AGE_HEURES = 24
CHARTES_PREFIXE = "chartes/"


def purger_chartes_orphelines(
    session: Session,
    actor: str = "systeme",
    now: datetime | None = None,
    age_min_heures: int = CHARTE_ORPHELINE_AGE_HEURES,
) -> dict:
    """Supprime les fichiers de chartes restes sur le stockage sans aucune ligne Policy en base (ni fichier_ref ni source_ref)
    et modifies depuis plus de 24 h (par defaut). Les fichiers references (chartes actives ou archivees) et les fichiers
    recents (<= 24 h, marge pour un depot en cours) sont conserves."""
    limite = (now or utcnow()) - timedelta(hours=age_min_heures)
    connues: set[tuple[str, str]] = set()
    for fichier_ref, source_ref in session.exec(select(Policy.fichier_ref, Policy.source_ref)).all():
        for ref in (fichier_ref, source_ref):
            if not ref:
                continue
            try:
                connues.add(parse_reference(ref))
            except StorageError:
                pass

    supprimes = conserves = recents = echecs = 0
    a_supprimer: list[str] = []
    for ref, modifie_le in lister_documents(CHARTES_PREFIXE):
        try:
            cle = parse_reference(ref)
        except StorageError:
            continue
        if not cle[1].startswith(CHARTES_PREFIXE):   # defense en profondeur : jamais de suppression hors de chartes/
            continue
        if cle in connues:
            conserves += 1
            continue
        if modifie_le >= limite:
            recents += 1
            continue
        a_supprimer.append(ref)

    if not a_supprimer:
        return {"supprimes": 0, "conserves": conserves, "recents": recents, "echecs": 0}

    sceller(session, [trace(actor, "purge_chartes_orphelines_demande", detail=f"{len(a_supprimer)} fichier(s)")])
    session.commit()
    for ref in a_supprimer:
        if delete_document(ref):
            supprimes += 1
        else:
            echecs += 1

    if supprimes:
        nettoyer_dossiers_vides(CHARTES_PREFIXE)
    detail = f"{supprimes} fichier(s)" + (f", {echecs} echec(s)" if echecs else "")
    audit(actor, "purge_chartes_orphelines", detail=detail)
    return {"supprimes": supprimes, "conserves": conserves, "recents": recents, "echecs": echecs}
