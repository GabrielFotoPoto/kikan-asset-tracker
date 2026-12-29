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

"""Chainage cryptographique du journal d'audit (HMAC-SHA-256) et verification d'integrite (issue #164).

Conception :
- Chaque entree ecrite apres la migration 0040 porte un numero de sequence contigu (`chaine_seq`),
  l'empreinte de l'entree precedente (`chaine_precedent`, ou 64 zeros pour la premiere entree) et
  un code d'authentification HMAC-SHA-256 (`chaine_empreinte`) calcule sur la representation JSON
  canonique de tous les champs metier de la ligne.
- La cle HMAC est derivee par separation de domaine depuis KIKAN_AUDIT_HMAC_KEY (facultative) ou
  depuis KIKAN_SECRET_KEY (auth.SECRET), jamais stockee dans PostgreSQL : un acces en ecriture a la
  base seule ne permet pas de forger une empreinte ni de recalculer la suite de la chaine.
- Serialisation sans interblocage : verrou consultatif transactionnel `pg_advisory_xact_lock(4_100_841)`,
  place au rang 8 (feuille stricte) de `ordre_verrous.py`. Les ecritures metier en attente sont
  poussees (`session.flush()`) AVANT la prise de ce verrou afin que les crochets de rang 1 a 7
  s'executent toujours avant lui ; aucun verrou de rang 1 a 7 n'est jamais pris apres lui.
- Purge RGPD (`POST /rgpd/purge-audit`) : sous le meme verrou `4_100_841`, la purge consigne un point
  d'ancrage signe dans `audit_ancres` (dernier rang et derniere empreinte purges), ce qui permet au
  verificateur de reprendre la verification sur la premiere ligne restante sans faux positif tout en
  detectant toute suppression non autorisee en tete de journal.
- Export SIEM : les entrees validees ne sont deposees dans `siem.enfiler` qu'au `after_commit` de la
  session SQLAlchemy (jamais pour une transaction ou un point de sauvegarde annule).
- Origine : la ligne de rang 1, reliee a GENESIS_HASH, n'est ecrite que par `activer_chaine`, appelee dans la
  transaction de la migration 0040 (migrations/env.py). Une ecriture ordinaire qui ne trouve ni chaine ni ancre se relie a
  ORIGINE_ABSENTE : la chaine continue, mais le controle reste en rupture.
- Reprise apres rupture (`audit_reprise.py`) : une entree signee, reliee a REPRISE, ouvre un nouveau segment et signe le nombre de
  lignes anterieures et le sceau de leur contenu. Le controle reste en rupture, motif RUPTURE_RECONNUE, et la purge repart. Chaque
  purge de lignes anterieures signe le sceau de celles qui restent. Une chaine jamais reprise n'a pas ce sceau.

Commande autonome (administration / supervision) :
  docker exec kikan-api python -m app.audit_chaine
  (code 0 si integre, code 2 si rupture detectee, code 3 si la seule rupture est reconnue par une reprise)
"""
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
import hashlib
import hmac
import json
import os
import sys

from sqlalchemy import event, func, inspect as sa_inspect, text
from sqlalchemy.orm import Session as SASession
from sqlmodel import Session, col, select

from . import siem
from .models import AuditAncre, AuditLog, Setting, utcnow

VERROU_CHAINE = 4_100_841  # Rang 8 (feuille stricte) dans ordre_verrous.py et SECURITY.md
GENESIS_HASH = "0" * 64
ORIGINE_ABSENTE = "f" * 64  # Precedent d'une chaine reprise sans origine : jamais accepte par le controle
AVANT_TOUTE_LIGNE = -(2**63)  # le controle lit toutes les lignes, quel que soit leur id
REPRISE = "e" * 64  # Precedent d'une entree de reprise : jamais accepte pour une ecriture ordinaire
DEBUTS_DE_CHAINE = (GENESIS_HASH, ORIGINE_ABSENTE, REPRISE)  # Precedents qui ne suivent aucune ligne
LIGNE_ILLISIBLE = "ligne_illisible"
RANG_MAX_REPRISE = 2**62  # au-dela, le rang falsifie d'une ligne bloquerait les ecritures suivantes
ACTION_REPRISE = "audit_chaine_reprise"
RUPTURE_RECONNUE = "rupture_reconnue"
ANCRE_PASSE = "purge_passe"  # `dernier_empreinte_purgee` = sceau des lignes anterieures restantes
ANCRE_REPRISE_EFFACEE = "reprise_effacee"  # Trace echue : `nb_supprimees` = nombre de reprises connues
VERSION_CHAINE = 1
_DOMAINE_ENTREE = b"kikan-audit-chaine-v1"
_DOMAINE_ANCRE = b"kikan-audit-ancre-v1"
_DOMAINE_PASSE = b"kikan-audit-passe-v1"
_DOMAINE_EXPORT = b"kikan-siem-point-v1"
_DOMAINE_ATTENTE = b"kikan-audit-attente-v1"
_TAILLE_LOT_VERIF = 2000
# Liste figee : un champ ajoute au modele ne doit pas changer les sceaux deja signes.
_CHAMPS_SCELLES = ("id", "actor", "action", "target", "status", "ip", "detail", "confirme_par", "chaine_seq", "chaine_precedent",
                   "chaine_empreinte")


def _secret_base() -> bytes:
    """Cle racine du chainage : KIKAN_AUDIT_HMAC_KEY si definie, sinon auth.SECRET (KIKAN_SECRET_KEY)."""
    dediee = (os.environ.get("KIKAN_AUDIT_HMAC_KEY") or "").strip()
    if dediee:
        from . import auth
        if auth.IS_PROD and len(dediee) < 32:
            raise RuntimeError("KIKAN_AUDIT_HMAC_KEY doit contenir au moins 32 caracteres en production.")
        return dediee.encode("utf-8")
    from . import auth
    return auth.SECRET.encode("utf-8")


def _cle_hmac(domaine: bytes) -> bytes:
    return hmac.new(_secret_base(), domaine, hashlib.sha256).digest()


def _horodatage_canonique(ts: datetime) -> str:
    return ts.replace(tzinfo=None).isoformat(timespec="microseconds")


def calculer_empreinte(
    *,
    chaine_seq: int,
    chaine_precedent: str,
    ts: datetime,
    actor: str,
    action: str,
    target: str | None,
    status: int | None,
    ip: str | None,
    detail: str | None,
    confirme_par: str | None,
) -> str:
    """HMAC-SHA-256 (64 hex minuscules) du contenu canonique d'une ligne d'audit."""
    charge = json.dumps(
        {
            "v": VERSION_CHAINE,
            "seq": chaine_seq,
            "prev": chaine_precedent,
            "ts": _horodatage_canonique(ts),
            "actor": actor,
            "action": action,
            "target": target,
            "status": status,
            "ip": ip,
            "detail": detail,
            "confirme_par": confirme_par,
        },
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    ).encode("utf-8")
    return hmac.new(_cle_hmac(_DOMAINE_ENTREE), charge, hashlib.sha256).hexdigest()


def signer_attente(entree: dict) -> str:
    """Signature d'une entree en file d'attente (`audit_attente`), sans rang ni lien : ce n'est pas un maillon de la chaine."""
    charge = json.dumps(entree | {"ts": _horodatage_canonique(entree["ts"])}, sort_keys=True, separators=(",", ":"),
                        ensure_ascii=False).encode("utf-8")
    return hmac.new(_cle_hmac(_DOMAINE_ATTENTE), charge, hashlib.sha256).hexdigest()


def signature_attente_conforme(entree: dict, signature: str) -> bool:
    return _identiques(signature, signer_attente(entree))


def calculer_empreinte_ancre(
    *,
    ts: datetime,
    motif: str,
    date_limite: str | None,
    nb_supprimees: int,
    dernier_seq_purge: int,
    dernier_empreinte_purgee: str,
    prochain_seq: int,
    ancre_precedente: str,
) -> str:
    """HMAC-SHA-256 (64 hex minuscules) d'un point d'ancrage de purge RGPD."""
    charge = json.dumps(
        {
            "v": VERSION_CHAINE,
            "ts": _horodatage_canonique(ts),
            "motif": motif,
            "date_limite": date_limite,
            "nb_supprimees": nb_supprimees,
            "dernier_seq_purge": dernier_seq_purge,
            "dernier_empreinte_purgee": dernier_empreinte_purgee,
            "prochain_seq": prochain_seq,
            "ancre_precedente": ancre_precedente,
        },
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    ).encode("utf-8")
    return hmac.new(_cle_hmac(_DOMAINE_ANCRE), charge, hashlib.sha256).hexdigest()


def _est_postgresql(session: Session) -> bool:
    if not hasattr(session, "get_bind"):
        return hasattr(session, "execute")
    try:
        bind = session.get_bind()
    except Exception:  # noqa: BLE001
        return False
    return bind is not None and bind.dialect.name == "postgresql"


def _table_ancres_presente(session: Session) -> bool:
    if _est_postgresql(session):
        return True
    if not hasattr(session, "connection"):
        return False
    try:
        return sa_inspect(session.connection()).has_table("audit_ancres")
    except Exception:  # noqa: BLE001
        return False


def verrouiller_chaine(session: Session) -> None:
    """Rang 8 (feuille stricte) : serialise les ecritures et purges du journal d'audit sur PostgreSQL."""
    if _est_postgresql(session):
        session.execute(text("SELECT pg_advisory_xact_lock(:cle)"), {"cle": VERROU_CHAINE})


def tenter_verrou_chaine(session: Session) -> bool:
    """Prend le meme verrou transactionnel de rang 8 seulement s'il est disponible."""
    if not _est_postgresql(session):
        return True
    return bool(session.execute(text("SELECT pg_try_advisory_xact_lock(:cle)"), {"cle": VERROU_CHAINE}).scalar_one())


def lire_ancres(session: Session) -> list[AuditAncre]:
    if not _table_ancres_presente(session):
        return []
    return list(session.exec(select(AuditAncre).order_by(col(AuditAncre.id).asc())).all())


def _derniere_ancre(session: Session) -> AuditAncre | None:
    """Derniere ancre qui porte une position dans la chaine (celle des lignes anterieures a une reprise n'en porte pas)."""
    if not hasattr(session, "exec") or not _table_ancres_presente(session):
        return None
    return session.exec(select(AuditAncre).where(AuditAncre.motif != ANCRE_PASSE).order_by(col(AuditAncre.id).desc()).limit(1)).first()


def _tete_chaine(session: Session) -> tuple[int, str]:
    """Retourne (prochain_seq, empreinte_precedente) sous verrou VERROU_CHAINE."""
    if not hasattr(session, "exec"):
        return 1, GENESIS_HASH
    dernier = session.exec(
        select(AuditLog.chaine_seq, AuditLog.chaine_empreinte, AuditLog.action)
        .where(col(AuditLog.chaine_empreinte).is_not(None), col(AuditLog.chaine_seq).is_not(None))
        .order_by(col(AuditLog.id).desc())
        .limit(1)
    ).first()
    if dernier is not None:
        if dernier.action == ACTION_REPRISE:
            # L'entree de reprise survit a la purge de ses suivantes : leur ancre signee porte alors la position la plus recente.
            try:
                segment = segment_repris(session, lire_ancres(session))
            except (ValueError, OverflowError):
                segment = None  # une date illisible en base ne bloque pas les ecritures : le controle la signale
            if segment is not None and segment.reprise is not None and segment.reprise.chaine_seq == dernier.chaine_seq:
                return segment.prochain_seq, segment.precedent
        return int(dernier.chaine_seq) + 1, str(dernier.chaine_empreinte)
    ancre = _derniere_ancre(session)
    if ancre is not None:
        return int(ancre.prochain_seq), str(ancre.dernier_empreinte_purgee)
    return 1, ORIGINE_ABSENTE


def _identiques(lue: str | None, attendue: str) -> bool:
    # En octets : compare_digest refuse une chaine non ASCII, qu'une valeur alteree en base peut contenir.
    return hmac.compare_digest((lue or "").encode(), attendue.encode())


def _ancre_conforme(ancre: AuditAncre) -> bool:
    return _identiques(ancre.ancre_empreinte, calculer_empreinte_ancre(
        ts=ancre.ts,
        motif=ancre.motif,
        date_limite=ancre.date_limite,
        nb_supprimees=ancre.nb_supprimees,
        dernier_seq_purge=ancre.dernier_seq_purge,
        dernier_empreinte_purgee=ancre.dernier_empreinte_purgee,
        prochain_seq=ancre.prochain_seq,
        ancre_precedente=ancre.ancre_precedente,
    ))


def ancres_authentiques(ancres: list[AuditAncre]) -> bool:
    """Vrai si chaque ancre de purge, dans l'ordre, est signee et reliee a la precedente (vrai aussi sans ancre)."""
    precedente = GENESIS_HASH
    for ancre in ancres:
        if not _identiques(ancre.ancre_precedente, precedente) or not _ancre_conforme(ancre):
            return False
        precedente = ancre.ancre_empreinte
    return True


def _empreinte_conforme(row: AuditLog) -> bool:
    return _identiques(row.chaine_empreinte, calculer_empreinte(
        chaine_seq=int(row.chaine_seq),
        chaine_precedent=row.chaine_precedent,
        ts=row.ts,
        actor=row.actor,
        action=row.action,
        target=row.target,
        status=row.status,
        ip=row.ip,
        detail=row.detail,
        confirme_par=row.confirme_par,
    ))


def ligne_authentique(row: AuditLog) -> bool:
    """Vrai si la ligne est chainee et que son empreinte correspond a son contenu."""
    return row.chaine_seq is not None and bool(row.chaine_empreinte) and _empreinte_conforme(row)


def ligne_suit(row: AuditLog, lien: str | None) -> bool:
    """Vrai si la ligne est authentique et suit l'empreinte `lien`."""
    return bool(lien) and _identiques(row.chaine_precedent, lien) and _empreinte_conforme(row)


def empreintes_purgees(ancres: list[AuditAncre], seq: int) -> list[str]:
    """Empreintes du rang `seq` selon les ancres signees qui arretent la purge a ce rang, de la plus ancienne a la derniere."""
    return [ancre.dernier_empreinte_purgee for ancre in ancres if ancre.dernier_seq_purge == seq and _ancre_conforme(ancre)]


def origine_valide(session: Session) -> AuditLog | None:
    """Ligne d'origine de la chaine si elle est presente et authentique, sinon None (absente, alteree ou deja purgee)."""
    origine = session.exec(
        select(AuditLog).where(AuditLog.chaine_seq == 1).order_by(col(AuditLog.id).asc()).limit(1)
    ).first()
    if origine is None or origine.chaine_precedent != GENESIS_HASH or not _empreinte_conforme(origine):
        return None
    return origine


def sceau_lignes(lignes: Iterable[AuditLog]) -> int:
    """Somme, modulo 2**256, des HMAC de tous les champs (`id` compris) : retrancher les lignes purgees suffit a sceller le reste."""
    cle = _cle_hmac(_DOMAINE_PASSE)
    total = 0
    for ligne in lignes:
        champs = {champ: getattr(ligne, champ) for champ in _CHAMPS_SCELLES} | {"ts": _horodatage_canonique(ligne.ts)}
        charge = json.dumps(champs, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8", "surrogatepass")
        total += int.from_bytes(hmac.new(cle, charge, hashlib.sha256).digest(), "big")
    return total % 2**256


def sceau_hex(sceau: int) -> str:
    return f"{sceau % 2**256:064x}"


@dataclass
class Segment:
    """Segment ouvert par une reprise. Etat courant : l'entree de reprise, puis les ancres signees qui la suivent."""
    reprise: AuditLog | None  # None : trace effacee a l'echeance
    reprises: int
    id_max: int  # derniere ligne anterieure a la reprise
    passe_nb: int
    passe_sceau: str
    prochain_seq: int
    precedent: str
    lien_ancre: str  # empreinte que la prochaine ancre doit suivre


def segment_repris(session: Session, ancres: list[AuditAncre]) -> Segment | None:
    """Dernier segment ouvert par une reprise authentique, ou None. Rien n'y vient d'une valeur non signee."""
    lignes = session.exec(
        select(AuditLog).where(AuditLog.action == ACTION_REPRISE, AuditLog.chaine_precedent == REPRISE)
        .order_by(col(AuditLog.chaine_seq).desc())
    )
    reprise = next((ligne for ligne in lignes if ligne.chaine_seq is not None and _empreinte_conforme(ligne)), None)
    signees = [ancre for ancre in ancres if _ancre_conforme(ancre)]
    effacee = max((a for a in signees if a.motif == ANCRE_REPRISE_EFFACEE), key=lambda a: a.dernier_seq_purge, default=None)
    if effacee is not None and (reprise is None or effacee.dernier_seq_purge >= reprise.chaine_seq):
        segment = Segment(None, effacee.nb_supprimees, 0, 0, sceau_hex(0), effacee.prochain_seq, effacee.dernier_empreinte_purgee,
                          effacee.ancre_empreinte)
    elif reprise is not None:
        etat = json.loads(reprise.detail or "{}")
        segment = Segment(reprise, etat["reprises"], etat["id_max"], etat["lignes_anterieures"], etat["sceau"],
                          reprise.chaine_seq + 1, reprise.chaine_empreinte, reprise.chaine_empreinte)
    else:
        return None
    suivantes = {ancre.ancre_precedente: ancre for ancre in signees}
    while (ancre := suivantes.get(segment.lien_ancre)) is not None:
        segment.lien_ancre = ancre.ancre_empreinte
        if ancre.motif == ANCRE_PASSE:
            segment.passe_nb -= ancre.nb_supprimees
            segment.passe_sceau = ancre.dernier_empreinte_purgee
        else:
            segment.prochain_seq, segment.precedent = ancre.prochain_seq, ancre.dernier_empreinte_purgee
    return segment


@dataclass(frozen=True)
class PointExport:
    """Position de l'export SIEM. Signee : la base seule ne permet pas de faire accepter une autre suite."""
    seq: int  # dernier rang envoye ou annonce
    id: int  # derniere ligne envoyee ou annoncee ; 0 : inconnue
    empreinte: str  # precedent attendu de la ligne suivante ; "" : aucun, il faut une reprise ou une purge ancree


def _signature_point(point: PointExport) -> str:
    charge = f"{point.seq}|{point.id}|{point.empreinte}".encode()
    return hmac.new(_cle_hmac(_DOMAINE_EXPORT), charge, hashlib.sha256).hexdigest()


def encoder_point_export(point: PointExport) -> str:
    return f"{point.seq}|{point.id}|{point.empreinte}|{_signature_point(point)}"


def lire_point_export(session: Session) -> PointExport | None:
    """Point signe de l'export, ou None (jamais pose, ou signature fausse)."""
    valeur = session.exec(select(Setting.value).where(Setting.key == siem.CLE_POINT)).first()
    try:
        seq, ligne_id, empreinte, signature = (valeur or "").split("|")
        point = PointExport(int(seq), int(ligne_id), empreinte)
    except ValueError:
        return None
    return point if _identiques(signature, _signature_point(point)) else None


def export_en_place(session: Session, point: PointExport) -> bool:
    """Vrai si la derniere ligne exportee est toujours dans le journal, ou purgee selon une ancre signee."""
    if point.seq == 0:
        return True
    lignes = select(AuditLog).where(AuditLog.chaine_seq == point.seq, AuditLog.chaine_empreinte == point.empreinte)
    if any(_empreinte_conforme(ligne) for ligne in session.exec(lignes)):
        return True
    return any(ancre.dernier_seq_purge >= point.seq for ancre in lire_ancres(session) if _ancre_conforme(ancre))


def _export_discordant(session: Session, segment: Segment | None) -> bool:
    point = lire_point_export(session)
    if point is None or (segment is not None and segment.reprise is not None and segment.reprise.chaine_seq > point.seq):
        return False
    return not export_en_place(session, point)


def cle_semble_changee(session: Session) -> bool:
    """Vrai si les deux plus anciennes signatures sont fausses sans qu'aucune reprise soit lisible avec la cle actuelle."""
    ancres = lire_ancres(session)
    if segment_repris(session, ancres) is not None:
        return False
    lignes = session.exec(
        select(AuditLog).where(col(AuditLog.chaine_seq).is_not(None), col(AuditLog.chaine_empreinte).is_not(None))
        .order_by(col(AuditLog.id).asc()).limit(2)
    ).all()
    conformes = [_ancre_conforme(ancre) for ancre in ancres[:2]] + [_empreinte_conforme(ligne) for ligne in lignes]
    return bool(conformes) and not any(conformes[:2])


def _enregistrer_pour_siem(session: Session, row: AuditLog) -> None:
    if not hasattr(session, "get_nested_transaction"):
        return
    # Chaque entree porte le point de sauvegarde ou elle a ete ecrite (None : transaction racine).
    session.info.setdefault("_siem_en_attente", []).append(
        (session.get_nested_transaction(), siem.EntreeSiem(
            id=row.id,
            ts=row.ts,
            actor=row.actor,
            action=row.action,
            target=row.target,
            status=row.status,
            ip=row.ip,
            confirme_par=row.confirme_par,
            chaine_seq=row.chaine_seq,
            chaine_empreinte=row.chaine_empreinte,
        ))
    )


@event.listens_for(SASession, "after_commit")
def _apres_commit_siem(session) -> None:
    point = session.get_nested_transaction()
    if point is not None:
        # Point de sauvegarde libere : ses entrees remontent au point englobant (None : transaction racine).
        englobant = point.parent
        while englobant is not None and not englobant.nested:
            englobant = englobant.parent
        session.info["_siem_en_attente"] = [
            (englobant if p is point else p, entree) for p, entree in session.info.get("_siem_en_attente", [])
        ]
        return
    # Seules partent les entrees remontees jusqu'a la racine : un point annule, ferme ou en erreur n'est jamais libere.
    for p, entree in session.info.pop("_siem_en_attente", []):
        if p is None:
            siem.enfiler(entree)


@event.listens_for(SASession, "after_transaction_end")
def _fin_transaction_siem(session, transaction) -> None:
    # Fin de la transaction racine (commit deja depose, rollback ou close) : rien ne passe a la suivante.
    if transaction.parent is None:
        session.info.pop("_siem_en_attente", None)


def _precedent_ordinaire(prochain_seq: int, precedent: str) -> str:
    # La tete lue en base n'est pas verifiee : une valeur falsifiee ne doit pas faire signer une nouvelle origine.
    return ORIGINE_ABSENTE if prochain_seq <= 1 or precedent in (GENESIS_HASH, REPRISE) else precedent


def _ligne_signee(chaine_seq: int, chaine_precedent: str, *, ts: datetime | None = None, **contenu) -> AuditLog:
    champs = {"chaine_seq": chaine_seq, "chaine_precedent": chaine_precedent, "ts": (ts or utcnow()).replace(tzinfo=None), **contenu}
    return AuditLog(**champs, chaine_empreinte=calculer_empreinte(**champs))


def ecrire_lot(session: Session, actor: str, action: str, details: list[str], *, target: str | None = None,
               confirme_par: str | None = None) -> None:
    """Memes entrees que `ecrire_entree` appelee pour chaque detail, dans l'ordre : le verrou et la tete de chaine ne sont lus
    qu'une fois et les lignes partent ensemble, pour tenir le verrou du journal moins longtemps."""
    if not details:
        return
    session.flush()
    verrouiller_chaine(session)
    prochain_seq, precedent = _tete_chaine(session)
    precedent = _precedent_ordinaire(prochain_seq, precedent)
    lignes = []
    for seq, detail in enumerate(details, start=prochain_seq):
        ligne = _ligne_signee(seq, precedent, actor=actor, action=action, target=target, status=None, ip=None, detail=detail,
                              confirme_par=confirme_par)
        lignes.append(ligne)
        precedent = ligne.chaine_empreinte
    session.add_all(lignes)
    session.flush()   # insertion dans l'ordre du lot : les identifiants suivent les rangs
    for ligne in lignes:
        _enregistrer_pour_siem(session, ligne)


def ecrire_entree(
    session: Session,
    actor: str,
    action: str,
    *,
    target: str | None = None,
    status: int | None = None,
    ip: str | None = None,
    detail: str | None = None,
    confirme_par: str | None = None,
    ts: datetime | None = None,
    activation: bool = False,
    reprise: bool = False,
) -> AuditLog:
    """Point d'ecriture unique d'une entree chainee dans une session SQLModel.

    `activation` cree l'origine de la chaine : reserve a `activer_chaine`. `reprise` ouvre un nouveau segment apres une rupture :
    reserve a `audit_reprise`.

    1. Pousse les modifications metier en attente (`flush`) AVANT de prendre le verrou de rang 8, afin que
       tous les crochets metier (rangs 1 a 7) s'executent avant `VERROU_CHAINE`.
    2. Prend `pg_advisory_xact_lock(4_100_841)` (rang 8), lit la tete de chaine, calcule le HMAC-SHA-256
       et insere la ligne.
    3. Place un instantane minimise dans `session.info` pour envoi SIEM uniquement apres `commit`.
    """
    if hasattr(session, "flush"):
        session.flush()
    verrouiller_chaine(session)
    prochain_seq, precedent = _tete_chaine(session)
    if activation:
        if precedent != ORIGINE_ABSENTE:
            raise RuntimeError("La chaine du journal d'audit est deja active.")
        precedent = GENESIS_HASH
    elif reprise:
        prochain_seq, precedent = rang_max(session) + 1, REPRISE
    else:
        precedent = _precedent_ordinaire(prochain_seq, precedent)
    row = _ligne_signee(prochain_seq, precedent, ts=ts, actor=actor, action=action, target=target, status=status, ip=ip,
                        detail=detail, confirme_par=confirme_par)
    session.add(row)
    if hasattr(session, "flush"):
        session.flush()
    _enregistrer_pour_siem(session, row)
    return row


def rang_max(session: Session) -> int:
    """Plus grand rang en place, purge selon une ancre signee ou deja exporte : une reprise ne reutilise pas un rang."""
    en_place = session.exec(select(func.max(AuditLog.chaine_seq))).one() or 0
    purges = [ancre.dernier_seq_purge for ancre in lire_ancres(session) if _ancre_conforme(ancre)]
    return max([int(en_place), siem.rang_exporte(session, RANG_MAX_REPRISE), *purges])


def activer_chaine(session: Session) -> AuditLog:
    """Ecrit l'origine signee de la chaine (a appeler une seule fois, dans la transaction de la migration 0040)."""
    return ecrire_entree(session, "systeme", "audit_chaine_activee", activation=True)


def enregistrer_ancre_purge(
    session: Session,
    *,
    date_limite: str,
    nb_supprimees: int,
    dernier_seq_purge: int,
    dernier_empreinte_purgee: str,
    ts: datetime | None = None,
    motif: str = "purge_rgpd",
    ancre_prec: str | None = None,
) -> AuditAncre:
    """Consigne un point d'ancrage signe dans `audit_ancres` (a appeler sous VERROU_CHAINE).

    `ancre_prec` : empreinte a suivre dans un segment repris ; par defaut, celle de la derniere ancre."""
    if ancre_prec is None:
        precedente = _derniere_ancre(session)
        ancre_prec = precedente.ancre_empreinte if precedente is not None else GENESIS_HASH
    horodatage = (ts or utcnow()).replace(tzinfo=None)
    prochain_seq = int(dernier_seq_purge) + 1
    empreinte = calculer_empreinte_ancre(
        ts=horodatage,
        motif=motif,
        date_limite=date_limite,
        nb_supprimees=nb_supprimees,
        dernier_seq_purge=dernier_seq_purge,
        dernier_empreinte_purgee=dernier_empreinte_purgee,
        prochain_seq=prochain_seq,
        ancre_precedente=ancre_prec,
    )
    ancre = AuditAncre(
        ts=horodatage,
        motif=motif,
        date_limite=date_limite,
        nb_supprimees=nb_supprimees,
        dernier_seq_purge=dernier_seq_purge,
        dernier_empreinte_purgee=dernier_empreinte_purgee,
        prochain_seq=prochain_seq,
        ancre_precedente=ancre_prec,
        ancre_empreinte=empreinte,
    )
    session.add(ancre)
    if hasattr(session, "flush"):
        session.flush()
    return ancre


def _rupture_sans_lecture(session: Session, motif: str, ancres_purge: int) -> dict:
    return {
        "statut": "rupture",
        "total": 0,
        "chainees": 0,
        "non_chainees_avant": 0,
        "premier_id_chaine": None,
        "dernier_id_chaine": None,
        "dernier_seq": None,
        "ancres_purge": ancres_purge,
        "premiere_rupture_id": None,
        "motif_rupture": motif,
        "reprises": 0,
        "derniere_reprise_id": None,
        "siem": siem.etat(session),
    }


def verifier_chaine(session: Session) -> dict:
    """Controle du journal ; une ligne que Python ne sait pas lire (date hors plage) est une rupture, pas une erreur."""
    try:
        return _controler(session)
    except (ValueError, OverflowError):
        return _rupture_sans_lecture(session, LIGNE_ILLISIBLE, 0)


def _controler(session: Session) -> dict:
    """Controle l'integrite des ancres de purge et de toute la chaine `audit_log` (par lots).

    Ne renvoie aucune donnee personnelle (aucun nom de compte, detail, cible ou IP) : seulement
    l'etat global, les compteurs, et le cas echeant l'identifiant technique de la premiere rupture.
    Apres une reprise, les lignes anterieures sont comparees a leur sceau et les suivantes controlees normalement : si tout
    concorde, le statut reste `rupture` avec le motif `rupture_reconnue`, jamais `ok`.
    Une chaine sans defaut mais dont la derniere ligne exportee vers le SIEM a disparu est une rupture (`export_discordant`).
    """
    ancres = lire_ancres(session)
    segment = segment_repris(session, ancres)

    if segment is None and not ancres_authentiques(ancres):
        return _rupture_sans_lecture(session, "ancre_alteree", len(ancres))
    derniere_ancre = ancres[-1] if ancres else None

    total = 0
    non_chainees_avant = 0
    chainees = 0
    premier_id_chaine: int | None = None
    dernier_id_chaine: int | None = None
    dernier_seq: int | None = None
    chaine_demarree = derniere_ancre is not None
    attendu_seq = int(derniere_ancre.prochain_seq) if derniere_ancre is not None else 1
    attendu_prev = str(derniere_ancre.dernier_empreinte_purgee) if derniere_ancre is not None else GENESIS_HASH
    premiere_rupture_id: int | None = None
    motif_rupture: str | None = None
    reprise = None
    passe_nb = passe_sceau = 0
    if segment is not None:
        reprise = segment.reprise
        chaine_demarree, attendu_seq, attendu_prev = True, segment.prochain_seq, segment.precedent

    dernier_id_lu = AVANT_TOUTE_LIGNE
    while True:
        lot = session.exec(
            select(AuditLog)
            .where(col(AuditLog.id) > dernier_id_lu)
            .order_by(col(AuditLog.id).asc())
            .limit(_TAILLE_LOT_VERIF)
        ).all()
        if not lot:
            break
        for row in lot:
            dernier_id_lu = int(row.id)
            total += 1
            if segment is not None and dernier_id_lu <= segment.id_max:
                non_chainees_avant += 1
                passe_nb += 1
                passe_sceau += sceau_lignes([row])
                continue
            if premiere_rupture_id is not None:
                continue
            if reprise is not None and row.chaine_empreinte == reprise.chaine_empreinte:
                # Deja verifiee par segment_repris ; une copie sera refusee par le controle du rang.
                chainees += 1
                premier_id_chaine = premier_id_chaine or dernier_id_lu
                dernier_id_chaine, dernier_seq = dernier_id_lu, int(row.chaine_seq)
                reprise = None
                continue

            vide = row.chaine_seq is None and row.chaine_precedent is None and row.chaine_empreinte is None
            if vide:
                if not chaine_demarree:
                    non_chainees_avant += 1
                else:
                    premiere_rupture_id = int(row.id)
                    motif_rupture = "ligne_non_chainee"
                continue

            if row.chaine_seq is None or not row.chaine_precedent or not row.chaine_empreinte:
                premiere_rupture_id = int(row.id)
                motif_rupture = "colonnes_incompletes"
                continue

            chaine_demarree = True
            if premier_id_chaine is None:
                premier_id_chaine = int(row.id)

            if int(row.chaine_seq) != attendu_seq:
                premiere_rupture_id = int(row.id)
                motif_rupture = "sequence_rompue"
                continue

            if not _identiques(row.chaine_precedent, attendu_prev):
                premiere_rupture_id = int(row.id)
                motif_rupture = "origine_absente" if row.chaine_precedent == ORIGINE_ABSENTE else "lien_rompu"
                continue

            if not _empreinte_conforme(row):
                premiere_rupture_id = int(row.id)
                motif_rupture = "empreinte_invalide"
                continue

            chainees += 1
            dernier_id_chaine = int(row.id)
            dernier_seq = int(row.chaine_seq)
            attendu_seq = dernier_seq + 1
            attendu_prev = row.chaine_empreinte

    if premiere_rupture_id is not None:
        statut = "rupture"
    elif segment is not None and (passe_nb, sceau_hex(passe_sceau)) != (segment.passe_nb, segment.passe_sceau):
        statut, motif_rupture = "rupture", "passe_altere"
    elif chainees > 0 and _export_discordant(session, segment):
        statut, motif_rupture = "rupture", "export_discordant"
    elif segment is not None and chainees > 0:
        statut, motif_rupture = "rupture", RUPTURE_RECONNUE
    elif chainees == 0:
        statut = "rupture"
        motif_rupture = "journal_vide_apres_ancre" if derniere_ancre is not None else "origine_absente"
    else:
        statut = "ok"

    return {
        "statut": statut,
        "total": total,
        "chainees": chainees,
        "non_chainees_avant": non_chainees_avant,
        "premier_id_chaine": premier_id_chaine,
        "dernier_id_chaine": dernier_id_chaine,
        "dernier_seq": dernier_seq,
        "ancres_purge": len(ancres),
        "premiere_rupture_id": premiere_rupture_id,
        "motif_rupture": motif_rupture,
        "reprises": segment.reprises if segment is not None else 0,
        "derniere_reprise_id": segment.reprise.id if segment is not None and segment.reprise is not None else None,
        "siem": siem.etat(session),
    }


def main() -> int:
    """Verification en ligne de commande (code 0 si integre, 2 si rupture, 3 si la seule rupture est reconnue par une reprise)."""
    from .db import engine
    with Session(engine) as session:
        rapport = verifier_chaine(session)
    print(json.dumps(rapport, ensure_ascii=False, indent=2))
    if rapport["motif_rupture"] == RUPTURE_RECONNUE:
        return 3
    return 2 if rapport["statut"] == "rupture" else 0


if __name__ == "__main__":
    sys.exit(main())
