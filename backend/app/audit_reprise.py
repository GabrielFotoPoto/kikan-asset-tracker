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

"""Reprise de la purge du journal d'audit apres une rupture, hors de l'application.

    docker compose exec api python -m app.audit_reprise --compte <identifiant> --motif "<texte>" [--cle-changee] [--oui]

Il faut un acces au serveur : il vaut autorisation, et le compte est seulement declare par l'operateur. Aucune route ni aucun
ecran ne lance une reprise. La commande ne repare rien : elle ecrit une entree signee qui garde l'etat constate, scelle les
lignes anterieures et ouvre un nouveau segment (voir `audit_chaine.py`). Tant que cette entree est en place, le controle ne rend plus `ok`.
"""
import argparse
from datetime import datetime
import json
import sys

from sqlalchemy import func
from sqlmodel import Session, col, select

from . import audit_chaine, depot_verrou, purge
from .db import engine
from .models import Account, AuditLog, Role

MOTIF_MIN, MOTIF_MAX = 10, 200
CONFIRMATION = "REPRENDRE"
ETAT_CONSTATE = ("motif_rupture", "premiere_rupture_id", "total", "chainees", "non_chainees_avant", "ancres_purge")


class RefusReprise(Exception):
    """Refus : rien n'est ecrit."""


def motif_valide(motif: str) -> str:
    motif = motif.strip()
    if not MOTIF_MIN <= len(motif) <= MOTIF_MAX or not motif.isprintable():
        raise RefusReprise(f"Motif refusé : {MOTIF_MIN} à {MOTIF_MAX} caractères, sur une ligne, sans caractère de contrôle.")
    return motif


def compte_declare(session: Session, identifiant: str) -> str:
    compte = session.exec(select(Account).where(func.lower(Account.username) == identifiant.strip().lower())).first()
    if compte is None or not compte.actif or compte.role != Role.informatique:
        raise RefusReprise("Compte refusé : il faut un compte informatique actif.")
    return compte.username


def constater(session: Session, cle_changee: bool) -> dict:
    """Etat du journal ; refuse un journal sain, deja repris, ou dont la cle semble seulement mal reglee."""
    rapport = audit_chaine.verifier_chaine(session)
    if rapport["motif_rupture"] in (None, audit_chaine.RUPTURE_RECONNUE):
        raise RefusReprise("Aucune rupture à reprendre : le journal est sain, ou sa rupture est déjà reconnue.")
    if rapport["motif_rupture"] == audit_chaine.LIGNE_ILLISIBLE:
        raise RefusReprise("Une ligne du journal ou une de ses ancres est illisible (date hors plage) : analyse manuelle requise avant une reprise.")
    if not cle_changee and audit_chaine.cle_semble_changee(session):
        raise RefusReprise("Les plus anciennes signatures ne sont pas vérifiables : la clé HMAC a sans doute changé. Remettez "
                           "l'ancienne clé et relancez le contrôle. Si elle est définitivement perdue, ajoutez --cle-changee.")
    return {champ: rapport[champ] for champ in ETAT_CONSTATE}


def _sceller(session: Session, apres_id: int = audit_chaine.AVANT_TOUTE_LIGNE) -> tuple[int, int, int]:
    """(dernier id, nombre, sceau) des lignes d'id superieur a `apres_id`, par lots."""
    nombre = sceau = 0
    while lignes := session.exec(select(AuditLog).where(col(AuditLog.id) > apres_id).order_by(col(AuditLog.id).asc()).limit(2000)
                                 .execution_options(populate_existing=True)).all():
        apres_id, nombre, sceau = int(lignes[-1].id), nombre + len(lignes), sceau + audit_chaine.sceau_lignes(lignes)
    return apres_id, nombre, sceau


def reprendre(session: Session, compte: str, motif: str, constat: dict, *, cle_changee: bool = False,
              ts: datetime | None = None) -> int:
    """Ecrit l'entree de reprise si l'etat est toujours celui qui a ete confirme. Une seule reprise ou purge a la fois."""
    motif, compte = motif_valide(motif), compte_declare(session, compte)
    with depot_verrou.verrou_unique(purge.VERROU_PURGE_AUDIT) as pris:
        if not pris:
            raise RefusReprise("Une purge ou une reprise du journal est déjà en cours : réessayez dans quelques instants.")
        actuel = constater(session, cle_changee)
        if any(actuel[champ] != constat[champ] for champ in ("motif_rupture", "premiere_rupture_id")):
            raise RefusReprise("L'état du journal a changé depuis la confirmation : relancez la commande.")
        id_max, nombre, sceau = _sceller(session)
        session.rollback()
        # Sous le verrou des ecritures d'audit, seules restent a lire les lignes arrivees pendant le controle.
        audit_chaine.verrouiller_chaine(session)
        id_max, nouvelles, sceau_nouvelles = _sceller(session, id_max)
        if audit_chaine.rang_max(session) >= audit_chaine.RANG_MAX_REPRISE:
            raise RefusReprise("Un rang du journal est anormalement grand : analyse manuelle requise avant une reprise.")
        segment = audit_chaine.segment_repris(session, audit_chaine.lire_ancres(session))
        detail = {
            "operateur_declare": compte, "motif": motif, "cle_changee_declaree": cle_changee, "constat": actuel,
            "reprises": (segment.reprises if segment else 0) + 1, "id_max": id_max, "lignes_anterieures": nombre + nouvelles,
            "sceau": audit_chaine.sceau_hex(sceau + sceau_nouvelles),
        }
        entree = audit_chaine.ecrire_entree(session, "systeme", audit_chaine.ACTION_REPRISE, target=f"compte_declare:{compte}",
                                            detail=json.dumps(detail, ensure_ascii=False, sort_keys=True), ts=ts, reprise=True)
        if entree.id <= id_max:
            session.rollback()
            raise RefusReprise("Numérotation des lignes du journal incohérente avec le compteur de la base : analyse manuelle requise.")
        entree_id = int(entree.id)
        session.commit()
        return entree_id


def _afficher(session: Session, constat: dict) -> None:
    perimees, limite = purge.candidats_audit_count(session)
    print("État constaté :")
    for champ, valeur in constat.items():
        print(f"  {champ} : {valeur}")
    if limite is None:
        print("Conservation du journal illimitée : aucune ligne ne sera purgée.")
    else:
        print(f"Lignes périmées (avant le {limite.isoformat()}) que les prochaines purges effaceront : {perimees}")
    print("Faites une sauvegarde AVANT de continuer : elle seule garde le détail des lignes rompues.\n"
          "Le motif est conservé plusieurs années : n'y mettez aucune donnée personnelle.\n"
          "Le compte est déclaré, pas vérifié. La rupture restera signalée par le contrôle.")


def _confirmer() -> bool:
    print(f"Tapez {CONFIRMATION} pour continuer : ", end="", flush=True)
    return sys.stdin.readline().strip() == CONFIRMATION


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.audit_reprise", description=__doc__.split("\n")[0])
    parser.add_argument("--compte", required=True, help="identifiant du compte informatique de l'opérateur (déclaré)")
    parser.add_argument("--motif", required=True, help="raison de la reprise, sans donnée personnelle")
    parser.add_argument("--cle-changee", action="store_true", help="l'ancienne clé HMAC est définitivement perdue")
    parser.add_argument("--oui", action="store_true", help="confirme sans question (exécution non interactive)")
    args = parser.parse_args(argv)
    try:
        with Session(engine) as session:
            motif_valide(args.motif)
            compte_declare(session, args.compte)
            constat = constater(session, args.cle_changee)
            _afficher(session, constat)
            session.rollback()
            if not args.oui and not _confirmer():
                raise RefusReprise("Reprise non confirmée : rien n'est écrit.")
            entree_id = reprendre(session, args.compte, args.motif, constat, cle_changee=args.cle_changee)
    except RefusReprise as exc:
        print(exc, file=sys.stderr)
        return 1
    print(f"Reprise enregistrée (entrée n° {entree_id}). La purge repart à son prochain passage.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
