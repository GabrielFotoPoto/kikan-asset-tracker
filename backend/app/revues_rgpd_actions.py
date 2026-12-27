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

"""Ecritures /v1 des revues d'acces et du RGPD sous confirmation prouvee (lot 1f, partie 3) : lancer une revue, regler la
periode de revue (globale ou d'une application), allonger des durees de conservation.

preparer() : simulation sans aucune ecriture, qui decrit la situation et en calcule l'empreinte. executer() : au clic,
sous verrou, relit la situation et la compare AVANT toute ecriture (409 sinon) ; puis ecrit par les fonctions de l'ecran
(revue_acces.creer, revue_periode.appliquer_periode*, rgpd.appliquer_retention) et trace dans le MEME point de sauvegarde
(la trace disparait si la confirmation est annulee). Pour le lancement de revue, verrou_du_clic() fournit a
confirmations.valider le verrou non bloquant partage avec l'ecran (depot_verrou.revue_lancement_unique), tenu jusqu'apres
le commit de la transaction.
Jamais de nom, d'e-mail ni de texte libre de l'assistant : le titre d'une revue est fixe, la reference SMSI d'un
changement de periode n'est pas acceptee par l'API.
"""
from contextlib import nullcontext
from datetime import date
import re

from fastapi import HTTPException
from sqlalchemy import text
from sqlmodel import Session, select

from . import appsettings, arrivees, depot_verrou, revue_acces, revue_periode
from . import revues_rgpd_actions_regles as regles
from .confirmation_regles import empreinte_etat
from .audit import ecrire_dans_session
from .docname import jour_local
from .models import Account, Application, Entite, Setting
from .parametrage_regles import refus_admin
from .resultats import CREE, INCHANGE, MODIFIE
from .routers import revue_periode as periode_ui, rgpd as rgpd_ui

VERROU = 4_100_821


def _verifier(profil: str, scope, *, exige_globale: bool = True) -> None:
    """Reserve au profil informatique ; une portee globale est exigee sauf pour le retrait direct depuis Anomalies, ou
    un jeton assistant delegue par l'informatique mais limite a une entite agit dans son perimetre (comme l'ecran)."""
    refus = refus_admin(profil, portee_globale=not exige_globale or bool(scope.globale))
    if refus:
        raise arrivees.RefusDeRole(*refus)


def _verrouiller(session: Session, genre: str) -> None:
    """Verrou des ecritures /v1, puis, pour les durees de conservation, leurs lignes de reglage dans l'ordre ou l'ecran les
    ecrit (cle croissante, ordre des mises a jour de SQLAlchemy) : un enregistrement simultane a l'ecran attend la fin du
    clic au lieu d'etre ecrase par les durees relues. La periode de revue verrouille deja sa ligne (appliquer_periode*)."""
    session.execute(text("SELECT pg_advisory_xact_lock(:cle)"), {"cle": VERROU})
    if genre == regles.RGPD_CONSERVATION:
        appsettings.verrouiller(session, regles.CLES_CONSERVATION)


_REFUS_REVUE_EN_COURS = "Une revue est déjà en cours : clôturez-la avant d'en lancer une autre."
_REFUS_AUCUN_ACCES_ACTIF = "Aucun accès actif à revoir pour ce périmètre."
_REFUS_LANCEMENT_EN_COURS = "Un lancement de revue est déjà en cours : réessayez dans quelques instants"
_REFUS_ACCES_INTROUVABLE = "Accès introuvable"
_REFUS_APPLICATION_INTROUVABLE = "Application introuvable"
_REFUS_PERIODE_APP_GLOBALE = (
    "La période de cette application a été modifiée entre-temps "
    "(valeur actuelle : période globale) : rechargez la page."
)
_RE_PERIODE_MODIFIEE = re.compile(
    r"^La période a été modifiée entre-temps \(valeur actuelle : (\d+) mois\) : rechargez la page\.$"
)
_RE_PERIODE_APP_MODIFIEE = re.compile(
    r"^La période de cette application a été modifiée entre-temps \(valeur actuelle : (\d+) mois\) : rechargez la page\.$"
)
_REFUS_STATS_INFERIEURE = (
    "La durée de conservation des statistiques de tickets ne peut pas être inférieure à celle des tickets clos"
)
_REFUS_DUREE = "Durée refusée"


def _refus(exc: HTTPException) -> arrivees.Refus:
    """Convertit un HTTPException connu de revue_acces/revue_periode en Refus tracable par l'AST (ferme par defaut)."""
    code = 409 if exc.status_code in (400, 409) else exc.status_code
    detail = str(exc.detail)
    if detail == _REFUS_REVUE_EN_COURS:
        return arrivees.Refus(code, _REFUS_REVUE_EN_COURS)
    if detail == _REFUS_AUCUN_ACCES_ACTIF:
        return arrivees.Refus(code, _REFUS_AUCUN_ACCES_ACTIF)
    if detail == _REFUS_LANCEMENT_EN_COURS:
        return arrivees.Refus(code, _REFUS_LANCEMENT_EN_COURS)
    if detail == _REFUS_ACCES_INTROUVABLE:
        return arrivees.Refus(code, _REFUS_ACCES_INTROUVABLE)
    if detail == _REFUS_APPLICATION_INTROUVABLE:
        return arrivees.Refus(code, _REFUS_APPLICATION_INTROUVABLE)
    if detail == _REFUS_PERIODE_APP_GLOBALE:
        return arrivees.Refus(code, _REFUS_PERIODE_APP_GLOBALE)
    m = _RE_PERIODE_MODIFIEE.match(detail)
    if m:
        return arrivees.Refus(
            code,
            f"La période a été modifiée entre-temps (valeur actuelle : {m.group(1)} mois) : rechargez la page.",
        )
    m = _RE_PERIODE_APP_MODIFIEE.match(detail)
    if m:
        return arrivees.Refus(
            code,
            f"La période de cette application a été modifiée entre-temps (valeur actuelle : {m.group(1)} mois) : rechargez la page.",
        )
    return arrivees.Refus(code, "situation modifiee")


def _tracer(session: Session, acteur: str, action: str, *, target: str | None, detail: str | None, confirme_par: str) -> None:
    """Trace chainee ecrite dans la transaction du clic : annulee avec elle si la confirmation est refusee."""
    ecrire_dans_session(session, acteur, action, target=target, detail=detail, confirme_par=confirme_par)


# --- Lancer une revue ---

def _noms(session: Session, modele, ids: list[int]) -> str:
    lignes = session.exec(select(modele).where(modele.id.in_(ids))).all() if ids else []
    if len(lignes) != len(set(ids)):
        raise arrivees.Refus(404, "Entité ou application introuvable")
    return ", ".join(sorted(getattr(l, "nom") for l in lignes))


def _situation_revue(session: Session, item: dict, lus: list | None = None) -> tuple[dict, dict]:
    if revue_acces.revue_ouverte(session):
        raise arrivees.Refus(409, "Une revue est déjà en cours : clôturez-la avant d'en lancer une autre.")
    entites = sorted(set(item.get("entite_ids") or []))
    applications = sorted(set(item.get("application_ids") or []))
    lignes = revue_acces.acces_a_revoir(session, entites, applications) if lus is None else lus
    if not lignes:
        raise arrivees.Refus(409, "Aucun accès actif à revoir pour ce périmètre.")
    today = jour_local()
    anomalies = sum(1 for ua, u, a in lignes if revue_acces._anomalie(u, a, today))
    contenu = {"titre": regles.titre_revue(today), "echeance": item.get("echeance"),
               "entites": _noms(session, Entite, entites) or "toutes", "applications": _noms(session, Application, applications)
               or "toutes", "acces": len(lignes), "anomalies": anomalies, "entite_ids": entites, "application_ids": applications}
    situation = {"acces": [ua.id for ua, _, _ in lignes], "anomalies": anomalies, "titre": contenu["titre"]}
    return situation, contenu


def _executer_revue(session, contenu, account, acteur, etat_attendu) -> dict:
    # La ligne Confirmation est deja tenue : jamais d'attente (app/ordre_verrous.py). Cette seule lecture sert au controle,
    # aux lignes ecrites et a la trace.
    lus = revue_acces.acces_a_revoir_sous_verrou(session, contenu["entite_ids"], contenu["application_ids"], sans_attente=True)
    if lus is None:
        raise arrivees.Refus(409, "situation modifiee")
    situation, _ = _situation_revue(session, contenu, lus)
    etat = empreinte_etat(situation)
    if etat != etat_attendu:
        raise arrivees.Refus(409, "situation modifiee")
    echeance = date.fromisoformat(contenu["echeance"]) if contenu.get("echeance") else None
    try:
        revue = revue_acces.creer(session, account, contenu["titre"], echeance, contenu["entite_ids"],
                                  contenu["application_ids"], commit=False, lus=lus)
    except HTTPException as exc:
        raise _refus(exc) from exc
    _tracer(session, acteur, "revue_lancee", target=f"revue/{revue.id}", detail=f"{len(lus)} acces a revoir",
            confirme_par=account.username)
    return {"resultat": CREE, "id": revue.id, "etat": etat}


# --- Retrait direct depuis Anomalies ---

def _situation_retrait(session: Session, item: dict, scope, *, verrouiller: bool = False) -> tuple[dict, dict]:
    """Rejoue la verification de revue_acces._retirer_dans_session sans ecrire : identifiant inconnu ou hors de `scope`
    = 404 (tout le lot, meme reponse uniforme) ; acces deja retire ou sans anomalie = refuse (raison), sans bloquer le
    reste. Situation comparable (ids a retirer, ids refuses).

    verrouiller=True (clic de confirmation) : verrouille d'abord les lignes visees (SELECT FOR UPDATE), puis calcule la
    situation sur cette lecture verrouillee, pour que l'empreinte comparee par _executer_retrait soit celle que le verrou
    protege jusqu'a l'ecriture ; un retrait concurrent sur les memes lignes attend la fin de cette transaction au lieu de
    s'intercaler entre la comparaison et l'ecriture (BLOQUANT, revue PR #571). verrouiller=False (simulation /v1) : aucune
    ecriture, donc aucun verrou."""
    ids = list(dict.fromkeys(item.get("acces_ids") or []))
    if not ids:
        raise arrivees.Refus(422, "Aucun accès à retirer")
    if len(ids) > regles.MAX_LOT_RETRAIT:
        raise arrivees.Refus(422, f"Au plus {regles.MAX_LOT_RETRAIT} accès par lot")
    rows = revue_acces.lire_acces_vises(session, ids, verrouiller=verrouiller)
    if len(rows) != len(ids) or any(not scope.allows(u.entite_id) for _, u, _ in rows):
        raise arrivees.Refus(404, "Accès introuvable")
    today = jour_local()
    a_retirer = sorted(ua.id for ua, u, a in rows if ua.acces and revue_acces._anomalie(u, a, today))
    refuses = sorted(ua.id for ua, u, a in rows if ua.id not in a_retirer)
    situation = {"a_retirer": a_retirer, "refuses": refuses}
    # Rapport par ligne (ids), pas seulement des compteurs : la simulation et la confirmation montrent la meme liste.
    # Chaine (et non liste) : l'apercu /v1 (EcritureRevueRgpdOut) ne porte que des valeurs scalaires, sans elargir le
    # contrat ni exiger une montee de version majeure.
    contenu = {"acces_ids": ids, "nb_retires": len(a_retirer), "nb_refuses": len(refuses),
               "retires": ",".join(map(str, a_retirer)), "refuses": ",".join(map(str, refuses))}
    return situation, contenu


def _executer_retrait(session, contenu, scope, account, acteur, etat_attendu) -> dict:
    situation, _ = _situation_retrait(session, contenu, scope, verrouiller=True)
    if empreinte_etat(situation) != etat_attendu:
        raise arrivees.Refus(409, "situation modifiee")
    try:
        rapport = revue_acces.retirer_anomalies(session, account, contenu["acces_ids"], scope, commit=False,
                                                 acteur=acteur, confirme_par=account.username)
    except HTTPException as exc:
        raise _refus(exc) from exc
    if rapport["retires"]:
        _tracer(session, acteur, "revue_retrait_anomalie", target="revues/anomalies",
               detail=f"{len(rapport['retires'])} acces retiré(s), {len(rapport['refuses'])} refusé(s)",
               confirme_par=account.username)
    return {"resultat": MODIFIE if rapport["retires"] else INCHANGE, "id": 0, "etat": etat_attendu,
            "retires": rapport["retires"], "refuses": rapport["refuses"]}


# --- Periode de la revue ---

def _application(session: Session, application_id) -> Application:
    app = session.get(Application, int(application_id or 0))
    if app is None:
        raise arrivees.Refus(404, "Application introuvable")
    return app


def _situation_periode(session: Session, genre: str, item: dict) -> tuple[dict, dict]:
    globale = revue_acces.periode_mois(session)
    if genre == regles.REVUE_PERIODE:
        actuels = revue_acces.delais_regles(session)
        periode_cible = item["periode_mois"] if item.get("periode_mois") is not None else globale
        effectifs = {c: item[c] if item.get(c) is not None else actuels[c] for c in revue_periode.CLES_DELAIS}
        try:
            revue_periode.valider_coherence_delais(
                preavis_jours=effectifs["preavis_jours"],
                delai_date_limite_jours=effectifs["delai_date_limite_jours"],
                preavis_actuel=actuels["preavis_jours"],
                delai_date_limite_actuel=actuels["delai_date_limite_jours"],
            )
        except ValueError as exc:
            raise arrivees.Refus(422, revue_periode.ERREUR_PREAVIS_LIMITE) from exc
        contenu = {
            "periode_actuelle": globale,
            "periode_mois": periode_cible,
            "allongement": periode_cible > globale,
            **effectifs,
        }
        situation = {**contenu, "delais_actuels": actuels}
        return situation, contenu
    app = _application(session, item.get("application_id"))
    actuelle = revue_periode.lire_periode_application(app.revue_periode_mois)
    contenu = {"application_id": app.id, "application": app.nom, "periode_actuelle": actuelle,
               "periode_mois": item["periode_mois"], "allongement": regles.allongement(actuelle, item["periode_mois"], globale)}
    return contenu, contenu


def _executer_periode(session, genre, contenu, account, acteur, etat_attendu) -> dict:
    situation, _ = _situation_periode(session, genre, contenu)
    if empreinte_etat(situation) != etat_attendu:   # valeur actuelle, periode globale (allongement) ou application
        raise arrivees.Refus(409, "situation modifiee")
    try:
        if genre == regles.REVUE_PERIODE:
            periode_changee = contenu["periode_mois"] != contenu["periode_actuelle"]
            demandes_delais = {c: contenu[c] for c in revue_periode.CLES_DELAIS if c in contenu}
            changements_delais = periode_ui.appliquer_delais(
                session, demandes_delais, delais_actuels=situation["delais_actuels"]
            )
            if periode_changee:
                avant = periode_ui.appliquer_periode(session, account.username, contenu["periode_mois"], contenu["periode_actuelle"])
                if avant == contenu["periode_mois"]:
                    raise arrivees.Refus(409, "situation modifiee")
                _tracer(session, acteur, revue_periode.ACTION_AUDIT, target=revue_periode.CIBLE_AUDIT,
                        detail=revue_periode.detail_audit(avant, contenu["periode_mois"], None), confirme_par=account.username)
            if changements_delais:
                _tracer(session, acteur, revue_periode.ACTION_AUDIT_DELAIS, target=revue_periode.CIBLE_AUDIT,
                        detail=revue_periode.detail_audit_delais(changements_delais), confirme_par=account.username)
            if not periode_changee and not changements_delais:
                raise arrivees.Refus(409, "situation modifiee")
        else:
            app, avant = periode_ui.appliquer_periode_application(session, account.username, contenu["application_id"],
                                                                  contenu["periode_mois"], contenu["periode_actuelle"])
            if avant == contenu["periode_mois"]:
                raise arrivees.Refus(409, "situation modifiee")
            _tracer(session, acteur, revue_periode.ACTION_AUDIT_APPLICATION, target=f"applications/{app.id}",
                    detail=revue_periode.detail_audit_application(avant, contenu["periode_mois"], None),
                    confirme_par=account.username)
    except HTTPException as exc:   # valeur changee depuis la simulation : verifiee par l'ecran sous verrou, avant ecriture
        raise _refus(exc) from exc
    return {"resultat": MODIFIE, "id": 0, "etat": etat_attendu}


# --- Durees de conservation (allongement seulement) ---

def _situation_conservation(session: Session, item: dict) -> tuple[dict, dict, list[str]]:
    actuelles = rgpd_ui.reglages(session)
    try:
        nouvelles, champs = regles.conservation_demandee(
            {c: actuelles[c] for c in regles.CHAMPS_REGLAGES_RGPD if c in actuelles}, item
        )
    except ValueError as exc:
        msg = str(exc)
        if msg == regles.AUDIT_ILLIMITE_A_L_ECRAN:
            raise arrivees.Refus(
                422,
                "L'API ne peut jamais régler la rétention du journal d'audit sur illimitée (0) : "
                f"indiquez une durée bornée entre {regles.AUDIT_RETENTION_MIN} et {regles.AUDIT_RETENTION_MAX} mois, "
                "ou utilisez l'écran RGPD",
            ) from exc
        if msg == regles.AUDIT_BORNES_API:
            raise arrivees.Refus(
                422,
                f"La rétention du journal d'audit par l'API doit être comprise entre {regles.AUDIT_RETENTION_MIN} "
                f"et {regles.AUDIT_RETENTION_MAX} mois (jamais illimitée)",
            ) from exc
        if msg == regles.BAISSE_A_L_ECRAN:
            raise arrivees.Refus(422, regles.BAISSE_A_L_ECRAN) from exc
        inconnus = sorted(set(item) - set(regles.CHAMPS_REGLAGES_RGPD))
        if inconnus:
            noms_inconnus = ", ".join(inconnus)
            if msg == f"Champ inconnu : {noms_inconnus}":
                raise arrivees.Refus(422, f"Champ inconnu : {noms_inconnus}") from exc
        raise arrivees.Refus(422, _REFUS_DUREE) from exc
    return actuelles, nouvelles, champs


def _appliquer_conservation(session: Session, nouvelles: dict) -> tuple[dict, dict]:
    try:
        return rgpd_ui.appliquer_retention(session, rgpd_ui.RetentionSetting(**nouvelles))
    except HTTPException as exc:
        if exc.detail == _REFUS_STATS_INFERIEURE:
            raise arrivees.Refus(422, _REFUS_STATS_INFERIEURE) from exc
        if exc.status_code == 409:
            raise arrivees.Refus(409, "situation modifiee") from exc
        raise arrivees.Refus(422, _REFUS_DUREE) from exc
    except ValueError as exc:
        raise arrivees.Refus(422, _REFUS_DUREE) from exc


def _executer_conservation(session, contenu, account, acteur, etat_attendu) -> dict:
    modifies = [c for c in (contenu.get("champs_modifies") or "").split(", ") if c]
    actuelles, nouvelles, _ = _situation_conservation(session, {c: contenu[c] for c in modifies})
    if empreinte_etat(actuelles) != etat_attendu:
        raise arrivees.Refus(409, "situation modifiee")
    avant, apres = _appliquer_conservation(session, {"mois": nouvelles["mois"], **{c: nouvelles[c] for c in modifies}})
    _tracer(session, acteur, "rgpd_retention", target=None, detail=rgpd_ui.detail_retention(avant, apres),
            confirme_par=account.username)
    return {"resultat": MODIFIE, "id": 0, "etat": etat_attendu}


# --- Entrees de la brique ---

def preparer(session: Session, genre: str, item: dict, scope, *, profil: str) -> dict:
    """Simulation : aucune ecriture. Resultat, contenu de la carte (avec l'empreinte de la situation) et apercu."""
    _verifier(profil, scope, exige_globale=genre != regles.RETRAIT_ANOMALIES)
    if genre == regles.REVUE_CREATION:
        situation, contenu = _situation_revue(session, item)
        etat, resultat = empreinte_etat(situation), CREE
    elif genre == regles.RETRAIT_ANOMALIES:
        situation, contenu = _situation_retrait(session, item, scope)
        etat = empreinte_etat(situation)
        resultat = MODIFIE if situation["a_retirer"] else INCHANGE
    elif genre == regles.RGPD_CONSERVATION:
        actuelles, nouvelles, champs = _situation_conservation(session, item)
        appliquees = actuelles
        if champs:
            _, appliquees = _appliquer_conservation(session, {"mois": nouvelles["mois"], **{c: nouvelles[c] for c in champs}})
        contenu = {"champs_modifies": ", ".join(champs) or None, **nouvelles}
        etat, resultat = empreinte_etat(actuelles), (MODIFIE if champs else INCHANGE)
    else:
        situation, contenu = _situation_periode(session, genre, item)
        etat = empreinte_etat(situation)
        if genre == regles.REVUE_PERIODE:
            actuels = situation["delais_actuels"]
            delais_modifies = any(contenu[c] != actuels[c] for c in revue_periode.CLES_DELAIS)
            resultat = MODIFIE if (contenu["periode_mois"] != contenu["periode_actuelle"] or delais_modifies) else INCHANGE
        else:
            resultat = MODIFIE if contenu["periode_mois"] != contenu["periode_actuelle"] else INCHANGE
    apercu = {c: v for c, v in contenu.items() if c not in ("entite_ids", "application_ids", "acces_ids")}
    if genre == regles.RGPD_CONSERVATION:
        champ = "retention_reprise_audit_appliquee_mois"   # calculee, donc absente du contenu a confirmer
        apercu[champ] = appliquees[champ]
    return {"resultat": resultat, "id": None if resultat == CREE else 0, "etat": etat, "apercu": apercu,
            "contenu": contenu}


def verrou_du_clic(genre: str):
    """Verrou que confirmations.valider tient jusqu'apres le commit : le lancement partage celui de l'ecran, pour qu'un
    second lancement simultane n'attende pas et ne lise pas la table avant la validation du premier. Autres genres : aucun
    (leur verrou transactionnel _verrouiller suffit)."""
    if genre == regles.REVUE_CREATION:
        return depot_verrou.revue_lancement_unique()
    return nullcontext(True)


def executer(session: Session, genre: str, contenu: dict, scope, *, profil: str, account: Account, acteur: str,
             etat_attendu: str | None) -> dict:
    """Au clic : verrou, situation relue et comparee avant toute ecriture, ecriture par l'ecran, trace dans la meme
    transaction."""
    _verifier(profil, scope, exige_globale=genre != regles.RETRAIT_ANOMALIES)
    _verrouiller(session, genre)
    if genre == regles.REVUE_CREATION:
        return _executer_revue(session, contenu, account, acteur, etat_attendu)
    if genre == regles.RETRAIT_ANOMALIES:
        return _executer_retrait(session, contenu, scope, account, acteur, etat_attendu)
    if genre == regles.RGPD_CONSERVATION:
        return _executer_conservation(session, contenu, account, acteur, etat_attendu)
    return _executer_periode(session, genre, contenu, account, acteur, etat_attendu)
