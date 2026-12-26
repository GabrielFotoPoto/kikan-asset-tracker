# Kikan - suivi des actifs et remise de materiel signee
# Copyright (C) 2026 Gabriel Chollet
# Developpe avec l'assistance d'une IA (Gemini, Google DeepMind).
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

"""Adaptateur /v1 de la gestion des postes et de leurs demandes (lot 1a, partie 2).

Partage par les routes /v1 (routers/api_v1.py) et par le clic de confirmation (confirmations.py).
Aucune fonction n'appelle commit() : la transaction et le point de sauvegarde appartiennent a l'appelant.
Chaque resultat provient de app/resultats.py (verifie statiquement par backend/tests/test_resultats.py).
"""
from sqlmodel import Session, select

from . import appsettings, arrivees, confirmation_regles as cr, csv_io, parametrage_regles as regles, postes, postes_demandes
from .audit import ecrire_dans_session
from .confirmation_regles import empreinte_etat
from .models import Account, Poste, PosteDemande
from .resultats import CREE, INCHANGE, MODIFIE
from .scope import Scope

POSTE_INTROUVABLE = "Poste introuvable"
DEMANDE_INTROUVABLE = "Demande introuvable"
DEMANDE_PROPRE_INTERDITE = (
    "Vous ne pouvez pas traiter votre propre demande (y compris celle d'un jeton que vous avez créé "
    "ou délégué) : un autre compte informatique doit le faire"
)
IMPORT_SOURCE_UNIQUE = "Fournissez un fichier ou un texte CSV (pas les deux)"
CSV_CARACTERES_INTERDITS = "Caractères invisibles ou de contrôle refusés dans le CSV"


def _verifier_admin(profil: str, scope: Scope) -> None:
    refus = regles.refus_admin(profil, portee_globale=bool(scope.globale))
    if refus:
        if refus[1] == regles.ECRITURE_HUMAINE:
            raise arrivees.RefusDeRole(403, regles.ECRITURE_HUMAINE)
        raise arrivees.RefusDeRole(403, regles.PORTEE_GLOBALE_REQUISE)


def _traduire_erreur(exc: Exception) -> None:
    if isinstance(exc, postes_demandes.DemandeInterdite):
        raise arrivees.RefusDeRole(403, DEMANDE_PROPRE_INTERDITE) from exc
    if isinstance(exc, postes_demandes.DemandeIntrouvable):
        raise arrivees.Refus(404, DEMANDE_INTROUVABLE) from exc
    if isinstance(exc, postes.PosteConflit):
        raise arrivees.Refus(409, exc.motif) from exc
    if isinstance(exc, (postes.PosteInvalide, postes.RefusPrevu, ValueError)):
        motif = getattr(exc, "motif", str(exc))
        raise arrivees.Refus(422, motif) from exc
    raise exc


def _verrou_poste(session: Session, poste_id: int) -> Poste:
    p = session.exec(select(Poste).where(Poste.id == poste_id).with_for_update()
                     .execution_options(populate_existing=True)).first()
    if p is None:
        raise arrivees.Refus(404, POSTE_INTROUVABLE)
    return p


def _verrou_demande(session: Session, demande_id: int) -> PosteDemande:
    d = session.exec(select(PosteDemande).where(PosteDemande.id == demande_id).with_for_update()
                     .execution_options(populate_existing=True)).first()
    if d is None:
        raise arrivees.Refus(404, DEMANDE_INTROUVABLE)
    return d


def lister_demandes(session: Session, scope: Scope, *, profil: str, account: Account | None) -> dict:
    """Liste des demandes de poste (en attente et traitees), reservee a un compte informatique en portee globale."""
    _verifier_admin(profil, scope)
    if account is None:
        raise arrivees.RefusDeRole(403, "Compte informatique requis")
    att = session.exec(select(PosteDemande).where(PosteDemande.statut == "en_attente")
                       .order_by(PosteDemande.cree_le.asc(), PosteDemande.id.asc())).all()
    trt = session.exec(select(PosteDemande).where(PosteDemande.statut != "en_attente")
                       .order_by(PosteDemande.traite_le.desc(), PosteDemande.id.desc())).all()
    return {
        "en_attente": postes_demandes.vues_validateur(session, att, account),
        "traitees": postes_demandes.vues_validateur(session, trt, account),
    }


def accepter_demande(session: Session, scope: Scope, demande_id: int, item: dict, *,
                     profil: str, account: Account | None, acteur: str, ecrire_audit: bool = False) -> dict:
    """Accepte une demande de poste et cree le poste associe (interdit sur sa propre demande)."""
    _verifier_admin(profil, scope)
    if account is None:
        raise arrivees.RefusDeRole(403, "Compte informatique requis")
    d = _verrou_demande(session, demande_id)
    situation = {"demande_id": d.id, "statut": d.statut, "libelle_propose": d.libelle_propose,
                 "demande_par_account_id": d.demande_par_account_id}
    try:
        postes_demandes.accepter(session, d, account, libelle=item["libelle"],
                                 code=item.get("code"), alias=item.get("alias") or [],
                                 commentaire=item.get("commentaire"))
    except Exception as exc:  # noqa: BLE001
        _traduire_erreur(exc)
    poste = session.exec(select(Poste).where(Poste.code == d.code_poste_cree)).one()
    if ecrire_audit:
        ecrire_dans_session(session, acteur, "poste_demande_acceptee", target=f"poste_demandes/{d.id}",
                            detail=f"poste cree : {poste.code}")
    vue = postes_demandes.vues_validateur(session, [d], account)[0]
    return {"resultat": CREE, "id": poste.id, "demande_id": d.id, "code_poste": poste.code,
            "libelle": poste.libelle, "alias": list(poste.alias or []), "commentaire": d.commentaire,
            "demande": vue, "demande_mail_id": d.id, "etat": empreinte_etat(situation)}


def refuser_demande(session: Session, scope: Scope, demande_id: int, item: dict, *,
                    profil: str, account: Account | None, acteur: str, ecrire_audit: bool = False) -> dict:
    """Refuse une demande de poste (interdit sur sa propre demande)."""
    _verifier_admin(profil, scope)
    if account is None:
        raise arrivees.RefusDeRole(403, "Compte informatique requis")
    d = _verrou_demande(session, demande_id)
    situation = {"demande_id": d.id, "statut": d.statut, "libelle_propose": d.libelle_propose,
                 "demande_par_account_id": d.demande_par_account_id}
    try:
        postes_demandes.refuser(session, d, account, commentaire=item.get("commentaire"))
    except Exception as exc:  # noqa: BLE001
        _traduire_erreur(exc)
    if ecrire_audit:
        ecrire_dans_session(session, acteur, "poste_demande_refusee", target=f"poste_demandes/{d.id}", detail="demande refusee")
    vue = postes_demandes.vues_validateur(session, [d], account)[0]
    return {"resultat": MODIFIE, "id": d.id, "demande_id": d.id, "libelle_propose": d.libelle_propose,
            "commentaire": d.commentaire, "demande": vue, "demande_mail_id": d.id, "etat": empreinte_etat(situation)}


def creer_poste(session: Session, scope: Scope, item: dict, *,
                profil: str, acteur: str, ecrire_audit: bool = False) -> dict:
    """Cree un poste directement au referentiel (informatique sous confirmation 0c)."""
    _verifier_admin(profil, scope)
    try:
        p = postes.creer(session, item["libelle"], code=item.get("code"), alias=item.get("alias") or [])
    except Exception as exc:  # noqa: BLE001
        _traduire_erreur(exc)
    if ecrire_audit:
        ecrire_dans_session(session, acteur, "parametrage", target=f"postes/{p.id}", detail=f"ajout : {p.code}")
    return {"resultat": CREE, "id": p.id, "code": p.code, "libelle": p.libelle,
            "alias": list(p.alias or []), "actif": p.actif, "salaries": 0,
            "etat": empreinte_etat({"code": p.code})}


def modifier_poste(session: Session, scope: Scope, poste_id: int, item: dict, *,
                   profil: str, acteur: str, ecrire_audit: bool = False) -> dict:
    """Modifie le libelle, les alias ou l'activation d'un poste existant."""
    _verifier_admin(profil, scope)
    p = _verrou_poste(session, poste_id)
    situation = {"code": p.code, "libelle": p.libelle, "alias": list(p.alias or []), "actif": p.actif}
    ancien_actif, ancien_lib, ancien_alias = p.actif, p.libelle, list(p.alias or [])
    try:
        postes.modifier(session, p, libelle=item["libelle"], alias=item.get("alias") or [],
                        actif=bool(item.get("actif", True)))
    except Exception as exc:  # noqa: BLE001
        _traduire_erreur(exc)
    inchange = (p.libelle == ancien_lib and list(p.alias or []) == ancien_alias and p.actif == ancien_actif)
    if ecrire_audit and not inchange:
        if p.actif != ancien_actif:
            ecrire_dans_session(session, acteur, "parametrage", target=f"postes/{p.id}",
                                detail=f"{'reactivation' if p.actif else 'desactivation'} : {p.code}")
        autres = [c for c, a, b in (("libelle", ancien_lib, p.libelle), ("alias", ancien_alias, list(p.alias or []))) if a != b]
        if autres:
            ecrire_dans_session(session, acteur, "modification", target=f"postes/{p.id}", detail="champs : " + ", ".join(autres))
    return {"resultat": INCHANGE if inchange else MODIFIE, "id": p.id, "code": p.code,
            "libelle_precedent": ancien_lib, "libelle": p.libelle, "alias": list(p.alias or []),
            "actif_precedent": ancien_actif, "actif": p.actif,
            "salaries": postes.nombre_salaries(session, p.code), "etat": empreinte_etat(situation)}


def changer_code_poste(session: Session, scope: Scope, poste_id: int, item: dict, *,
                       profil: str, acteur: str, ecrire_audit: bool = False) -> dict:
    """Change le code d'un poste (cascade sur les salaries verrouilles, ancien code conserve en alias)."""
    _verifier_admin(profil, scope)
    p = session.get(Poste, poste_id, populate_existing=True)
    if p is None:
        raise arrivees.Refus(404, POSTE_INTROUVABLE)
    try:
        ids_salaries = postes.verrouiller_pour_changer_code(session, p)
    except postes.PosteConflit as exc:
        _traduire_erreur(exc)
    situation = {"code": p.code, "salaries": len(ids_salaries), "salaries_ids": ids_salaries}
    salaries_annonces = item.get("salaries")
    try:
        ch = postes.changer_code(session, p, item["code"], salaries_annonces)
    except Exception as exc:  # noqa: BLE001
        _traduire_erreur(exc)
    if ecrire_audit:
        ecrire_dans_session(session, acteur, "poste_code_change", target=f"postes/{p.id}",
                            detail=f"{ch.ancien} -> {ch.nouveau} ; {ch.salaries} salarie(s) mis a jour ; "
                                   "ancien code garde en alias")
    return {"resultat": MODIFIE, "id": p.id, "ancien": ch.ancien, "nouveau": ch.nouveau,
            "salaries": ch.salaries, "poste": postes.vue(p, ch.salaries), "etat": empreinte_etat(situation)}


def _verifier_csv_sans_invisibles(texte: str) -> None:
    """Rejette tout caractere invisible ou de controle (categories C*), hors BOM initial, fins de ligne et tabulations. Le
    message donne la ligne (numerotee comme le rapport d'import) et le code du premier caractere refuse : invisible a l'oeil,
    il serait introuvable dans un long fichier."""
    sans_bom = texte[1:] if texte.startswith("\ufeff") else texte
    for numero, ligne in enumerate(postes.decouper_lignes_csv(sans_bom), start=1):
        for caractere in ligne:
            if caractere != "\t" and cr.invisible(caractere):
                raise arrivees.Refus(422, f"Caractères invisibles ou de contrôle refusés dans le CSV : ligne {numero}, caractère U+{ord(caractere):04X}")


def preparer_csv_import(fichier: str | None, contenu: str | None) -> tuple[str, dict]:
    """Decode le CSV d'import (fichier base64 OU texte brut, jamais les deux) et rejette les caracteres invisibles."""
    if bool(fichier) == bool(contenu):
        raise arrivees.Refus(422, IMPORT_SOURCE_UNIQUE)
    meta: dict = {}
    if fichier:
        try:
            texte, enc = postes.texte_du_fichier(fichier)
        except Exception as exc:  # noqa: BLE001
            _traduire_erreur(exc)
        meta = {"encodage": enc, "mention_encodage": csv_io.mention_encodage(enc)}
    else:
        texte = contenu or ""
    _verifier_csv_sans_invisibles(texte)
    return texte, meta


def importer_postes(session: Session, scope: Scope, texte: str, *,
                    profil: str, acteur: str, simulation: bool, empreinte_attendue: str | None = None,
                    ecrire_audit: bool = False) -> dict:
    """Importe des postes depuis un CSV (creation seulement)."""
    _verifier_admin(profil, scope)
    _verifier_csv_sans_invisibles(texte)
    emp = postes.empreinte_import(texte)
    if empreinte_attendue is not None and emp != empreinte_attendue:
        raise arrivees.Refus(409, "Le fichier a changé depuis la simulation")
    try:
        rapport = postes.importer(session, texte, simulation=simulation)
    except Exception as exc:  # noqa: BLE001
        _traduire_erreur(exc)
    resume = rapport["resume"]
    nb_crees = resume.get("a_creer", 0) if simulation else resume.get("cree", 0)
    cle_creation = "a_creer" if simulation else "cree"
    creations = [{"code": r["code"], "libelle": r["libelle"]}
                 for r in rapport["lignes"] if r["resultat"] == cle_creation]
    refus_details = [{"ligne": r["ligne"], "code": r["code"], "libelle": r["libelle"],
                      "message": r.get("message") or ""}
                     for r in rapport["lignes"] if r["resultat"] == "refuse"]
    if ecrire_audit and not simulation and nb_crees > 0:
        ecrire_dans_session(session, acteur, "postes_import", target="postes",
                            detail=f"{resume.get('cree', 0)} cree(s), {resume.get('ignore', 0)} ignore(s), "
                                   f"{resume.get('refuse', 0)} refuse(s)")
    situation = {"empreinte": emp, "a_creer": nb_crees,
                 "creations": [(c["code"], c["libelle"]) for c in creations]}
    return {"resultat": CREE if nb_crees > 0 else INCHANGE, "id": 0, "empreinte": emp,
            "resume": resume, "lignes": rapport["lignes"],
            "creations": creations, "refus_details": refus_details,
            "a_creer": resume.get("a_creer", resume.get("cree", 0)),
            "ignores": resume.get("ignore", 0), "refuses": resume.get("refuse", 0),
            "etat": empreinte_etat(situation)}


def modifier_reglages(session: Session, scope: Scope, item: dict, *,
                      profil: str, acteur: str, ecrire_audit: bool = False) -> dict:
    """Modifie le plafond de demandes de poste en attente (1 a 50), sous verrou."""
    from sqlalchemy import text
    _verifier_admin(profil, scope)
    if session.get_bind().dialect.name == "postgresql":
        session.execute(text("SELECT pg_advisory_xact_lock(:cle)"), {"cle": postes_demandes.VERROU_POSTES_REGLAGES})
        appsettings.verrouiller(session, (postes_demandes.MAX_EN_ATTENTE_KEY,))
    avant = postes_demandes.max_en_attente(session)
    nouveau = item.get("max_demandes_en_attente")
    if nouveau is not None:
        if isinstance(nouveau, bool) or not isinstance(nouveau, int) or not (
            postes_demandes.MAX_EN_ATTENTE_MIN <= nouveau <= postes_demandes.MAX_EN_ATTENTE_MAX
        ):
            raise arrivees.Refus(422, "Paramètre hors bornes")
        appsettings.put(session, postes_demandes.MAX_EN_ATTENTE_KEY, str(nouveau))
        session.flush()
    apres = postes_demandes.max_en_attente(session)
    diff = f"max_demandes_en_attente {avant} -> {apres}" if apres != avant else None
    if ecrire_audit and diff:
        ecrire_dans_session(session, acteur, "postes_reglages", target="parametres/postes/reglages", detail=diff)
    return {"resultat": MODIFIE if diff else INCHANGE, "id": 0,
            "max_demandes_en_attente": apres, "diffs": diff,
            "etat": empreinte_etat({"max_demandes_en_attente": avant})}
