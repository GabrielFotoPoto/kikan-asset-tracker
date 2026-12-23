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
"""Traitement cas par cas d'un appareil d'un ticket de correctif (etape 5) : etats, passages permis et pieces exigees.

La file des appareils a traiter reunit les echecs, les regressions, les relances et les prises en charge. Un appareil en sort
corrige, non concerne ou en exception. Le ticket ne se resout pas tant qu'un appareil n'est pas solde.
"""
from datetime import date

from fastapi import HTTPException
from sqlmodel import Session

from . import tickets as svc
from .models import Account, TicketCorrectifAppareil

FILE = ("en_echec", "regression", "relance", "a_la_main")
SOLDES = ("corrige", "non_concerne", "exception")
ETATS = ("a_faire", *FILE, *SOLDES)
CAUSES = ("agent_hors_ligne", "poste_eteint", "erreur_installation", "non_pris_en_charge", "autre")
CAUSES_RELANCABLES = ("agent_hors_ligne", "poste_eteint")
REGRESSION = "regression"   # posee par Kikan : un appareil casse par le correctif le reste, meme pris en charge
TEXTE_MAX = 1000
CHAMPS = ("cause", "action", "motif", "date_revue", "date_resultat", "technicien_id")
# Etat demande -> etats d'ou il est permis. « A faire » est toujours permis : il corrige une erreur de saisie.
DEPUIS = {
    "a_faire": ETATS,
    "en_echec": ("a_faire", "corrige", "en_echec", "relance", "a_la_main"),
    "regression": ("a_faire", "corrige", *FILE),
    "relance": ("en_echec", "a_la_main"),
    "a_la_main": FILE,
    "corrige": ("a_faire", "corrige", *FILE),
    "non_concerne": ("a_faire", "non_concerne", *FILE),
    "exception": ("a_faire", "exception", *FILE),
}
RESULTAT_BLOQUE = "Ce résultat ne se change pas ici : remettez d'abord l'appareil « à faire »"
DEJA_PRIS = "Cet appareil est déjà pris en charge"
DEJA_RELANCE = "Cet appareil a déjà été relancé"
RELANCE_REFUSEE = "Seul un appareil éteint ou hors ligne se relance"


def _texte(valeur: str | None, champ: str) -> str | None:
    if valeur is None:
        return None
    if "\x00" in valeur:
        raise HTTPException(422, "Caractère nul refusé")
    return svc.nettoyer_texte(valeur, TEXTE_MAX, champ=champ) or None


def _detenteur_autre(ligne: TicketCorrectifAppareil, acteur: int | None) -> bool:
    return ligne.etat == "a_la_main" and ligne.technicien_account_id not in (None, acteur)


def pris_par_un_autre(ligne: TicketCorrectifAppareil, account: Account | None) -> bool:
    return _detenteur_autre(ligne, account.id if account else None)


def _en_regression(ligne: TicketCorrectifAppareil) -> bool:
    return REGRESSION in (ligne.etat, ligne.cause, ligne.antecedent)


def _controler_passage(ligne: TicketCorrectifAppareil, etat: str, demande: dict) -> None:
    en_regression = _en_regression(ligne)
    if etat == "relance":
        if ligne.relance_le is not None:
            raise HTTPException(409, DEJA_RELANCE)
        if en_regression or (ligne.etat in DEPUIS[etat] and (demande["cause"] or ligne.cause) not in CAUSES_RELANCABLES):
            raise HTTPException(422, RELANCE_REFUSEE)
    if ligne.etat not in DEPUIS[etat] or (en_regression and etat in ("en_echec", "non_concerne")):
        raise HTTPException(409, RESULTAT_BLOQUE)


def _exiger_pieces(etat: str, depuis_la_file: bool, a_echoue: bool, cause: str | None, action: str | None, motif: str | None,
                   date_revue: date | None, aujourd_hui: date) -> None:
    # Un appareil qui a connu un echec ou une regression ne se note pas corrige sans dire pourquoi ni comment, meme remis a faire.
    a_justifier = etat == "corrige" and a_echoue
    if (a_justifier or depuis_la_file and etat in ("corrige", "en_echec", "exception", "non_concerne")) and not cause:
        raise HTTPException(422, "Choisissez la cause constatée")
    if (a_justifier or depuis_la_file and etat in ("corrige", "en_echec")) and not action:
        raise HTTPException(422, "Indiquez l'action faite")
    if etat == "non_concerne" and not motif:
        raise HTTPException(422, "Non concerné : le motif est obligatoire")
    if etat == "exception":
        if not motif or date_revue is None:
            raise HTTPException(422, "Exception : motif et date de revue obligatoires")
        if date_revue < aujourd_hui:
            raise HTTPException(422, "La date de revue ne peut pas être passée")


def appliquer(session: Session, account: Account | None, ligne: TicketCorrectifAppareil, etat: str, demande: dict,
              *, jour_min: date, aujourd_hui: date) -> bool:
    """Modifie la ligne sans l'enregistrer ; rend False quand il n'y a rien a changer."""
    demande = {champ: demande.get(champ) for champ in CHAMPS}
    if demande["cause"] is not None and demande["cause"] not in CAUSES:
        raise HTTPException(422, "Cause inconnue")
    technicien = demande["technicien_id"] or (account.id if account else None)
    # Pris par quelqu'un : lui seul note un resultat. « A faire » libere l'appareil (technicien absent).
    if etat != "a_faire" and _detenteur_autre(ligne, account.id if account else demande["technicien_id"]):
        raise HTTPException(409, DEJA_PRIS)
    if etat == "a_la_main" and _detenteur_autre(ligne, technicien):
        raise HTTPException(409, DEJA_PRIS)
    if etat == ligne.etat and etat != "relance" and not any(v is not None for v in demande.values()):
        return False
    _controler_passage(ligne, etat, demande)
    if etat == "a_faire":
        ligne.etat = etat
        ligne.cause = ligne.action = ligne.motif = ligne.date_revue = None
        ligne.resultat_le = ligne.technicien_account_id = None
        return True
    # Meme etat solde renvoye : on corrige la saisie, ce qui n'est pas renvoye reste (date et technicien compris).
    correction = etat == ligne.etat and etat in SOLDES
    garde = ligne if correction else None
    jour = demande["date_resultat"] or (garde.resultat_le if garde else aujourd_hui)
    if demande["date_resultat"] and not jour_min <= jour <= aujourd_hui:
        raise HTTPException(422, "La date du résultat doit aller de l'ouverture du ticket à aujourd'hui")
    if demande["technicien_id"]:
        svc._valider_assigne(session, demande["technicien_id"])
    elif garde:
        technicien = garde.technicien_account_id
    if etat == "a_la_main" and technicien is None:
        raise HTTPException(422, "Indiquez le technicien")
    en_regression = etat == REGRESSION or _en_regression(ligne)
    cause = REGRESSION if en_regression else demande["cause"] or ligne.cause
    saisie_action, motif = _texte(demande["action"], "action"), _texte(demande["motif"], "motif")
    action, date_revue = saisie_action, demande["date_revue"]
    if garde:
        action, motif = action or garde.action, motif or garde.motif
    _exiger_pieces(etat, ligne.etat in FILE and not correction, ligne.antecedent is not None and not correction, cause, action,
                   motif, date_revue or (garde.date_revue if garde else None),
                   aujourd_hui if date_revue or not garde else date.min)
    if garde:
        date_revue = date_revue or garde.date_revue
    elif etat in ("relance", "a_la_main"):   # pas encore de resultat : l'action precedente reste
        action = action or ligne.action
    nouveau = {
        "etat": etat, "cause": cause, "action": action,
        "motif": motif if etat in ("non_concerne", "exception") else None,
        "date_revue": date_revue if etat == "exception" else None,
        "resultat_le": jour, "technicien_account_id": technicien,
    }
    if correction and all(getattr(ligne, champ) == valeur for champ, valeur in nouveau.items()):
        return False
    for champ, valeur in nouveau.items():
        setattr(ligne, champ, valeur)
    noter_echec(ligne)
    if etat == "relance":
        ligne.relance_le = jour
    return True


def noter_echec(ligne: TicketCorrectifAppareil) -> None:
    """Memoire d'un echec ou d'une regression : la remise « a faire » ne l'efface pas."""
    if ligne.etat == REGRESSION or ligne.cause == REGRESSION:
        ligne.antecedent = REGRESSION
    elif ligne.etat == "en_echec":
        ligne.antecedent = ligne.antecedent or "en_echec"
