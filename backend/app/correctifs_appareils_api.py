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

"""Appareils d'un ticket de correctif proposes par un assistant (#756) : simulation, ecriture au clic et lignes de la carte.
La personne qui valide est le technicien, comme a l'ecran. Ni la cible de la confirmation ni le journal ne nomment un materiel."""
from datetime import date

from fastapi import HTTPException
from sqlmodel import Session, select

from . import arrivees, confirmation_regles as regles, correctifs_appareils as appareils, correctifs_traitement as traitement
from . import resultats, tickets
from .docname import jour_local
from .models import Account, Asset, Entite, Ticket, TicketCorrectif, TicketCorrectifAppareil
from .scope import Scope

AJOUT, MAJ, DEPLOIEMENT = regles.GENRES_CORRECTIF_APPAREILS
APERCU_MAX = 25
RESOLUTION_POSSIBLE = "La résolution du ticket devient possible (le ticket n'est pas résolu automatiquement)"
RESTE_HORS_VUE = "Des appareils restent à traiter : le ticket ne peut pas être résolu"
INTROUVABLE = "Matériel introuvable"
SITUATION = "situation modifiee"


def _ticket(session: Session, condition, portee: Scope | None = None) -> Ticket:
    ticket = session.exec(select(Ticket).where(condition, Ticket.anonymise_le.is_(None)).with_for_update()
                          .execution_options(populate_existing=True)).first()
    if ticket is None or (portee is not None and not portee.allows(ticket.entite_id)):
        raise arrivees.Refus(404, "Ticket introuvable")
    return ticket


def _suivi(session: Session, ticket_id: int) -> TicketCorrectif | None:
    return session.get(TicketCorrectif, ticket_id, populate_existing=True)


def _situation(session: Session, ticket: Ticket, **propre) -> str:
    """Ce que la carte a montre : revu au clic sous verrou, tout ecart annule la demande."""
    cor = _suivi(session, ticket.id)
    return regles.empreinte_etat({"statut": ticket.statut, "niveau_securite": ticket.niveau_securite,
                                  "entite_id": ticket.entite_id, "actif": bool(cor and cor.actif),
                                  "echeance_le": cor.echeance_le if cor else None, **propre})


def _situation_ajout(session: Session, ticket: Ticket, ids: list[int], libelle: str | None) -> str:
    existantes = session.exec(select(TicketCorrectifAppareil.asset_id, TicketCorrectifAppareil.libelle)
                              .where(TicketCorrectifAppareil.ticket_id == ticket.id)).all()
    return _situation(session, ticket, presents=sorted({a for a, _ in existantes} & set(ids)),
                      libelle_present=bool(libelle) and libelle.lower() in {l.lower() for _, l in existantes if l},
                      total=len(existantes))


def _situation_ligne(session: Session, ticket: Ticket, ligne: TicketCorrectifAppareil) -> str:
    actif = session.get(Asset, ligne.asset_id, populate_existing=True) if ligne.asset_id else None
    champs = ("asset_id", "etat", "pilote", "technicien_account_id", "resultat_le", "relance_le", "cause", "action", "motif",
              "date_revue", "antecedent")
    return _situation(session, ticket, actif_entite_id=actif.entite_id if actif else None,
                      **{c: getattr(ligne, c) for c in champs})


def _demande(contenu: dict) -> dict:
    """Champs de la ligne tels que le service les attend (les dates du contenu stocke sont en ISO)."""
    demande = {c: contenu.get(c) for c in ("cause", "action", "motif")}
    for champ in ("date_revue", "date_resultat"):
        demande[champ] = date.fromisoformat(contenu[champ]) if contenu.get(champ) else None
    return demande


def _avec_technicien(ligne: TicketCorrectifAppareil, account: Account, etat: str | None, demande: dict) -> dict:
    """La personne qui valide est le technicien, meme en corrigeant un resultat note par un autre. Rien n'est ajoute quand
    l'etat ne change pas et qu'aucun champ n'est saisi : la demande reste sans effet."""
    change = etat not in (None, "a_faire") and (etat != ligne.etat or any(v is not None for v in demande.values()))
    return {**demande, "technicien_id": account.id} if change else demande


def _modifier(session: Session, account: Account, ticket: Ticket, ligne: TicketCorrectifAppareil, contenu: dict,
              portee: Scope) -> tuple[dict, list[tuple]]:
    etat = contenu.get("etat")
    return appareils.modifier_ligne(session, account, ticket.id, ligne.id, scope=portee, etat=etat,
                                    pilote=contenu.get("pilote"),
                                    **_avec_technicien(ligne, account, etat, _demande(contenu)))


def simuler_ajout(session: Session, ticket_id: int, item: dict, portee: Scope) -> tuple[dict, str, bool]:
    """(contenu de la confirmation, situation vue, quelque chose a ajouter). L'appelant annule la transaction."""
    try:
        ids = sorted(appareils.resoudre(session, item["asset_ids"], item["identifiants"], portee))
        appareils.retenir_materiels(session, ids, portee)
    except appareils.MaterielInconnu as exc:
        raise arrivees.Refus(404, INTROUVABLE) from exc
    ticket = _ticket(session, Ticket.id == ticket_id)
    libelle = appareils._libelle_propre(item["libelle"])
    contenu = {"reference": ticket.reference, "asset_ids": ids, "libelle": libelle, "pilote": item["pilote"]}
    etat = _situation_ajout(session, ticket, ids, libelle)
    resultat, _ = appareils.ajouter(session, None, ticket.id, scope=portee, asset_ids=ids, libelle=libelle,
                                    pilote=item["pilote"])
    return contenu, etat, bool(resultat["ajoutes"])


def simuler_ligne(session: Session, ticket_id: int, contenu: dict, portee: Scope, account: Account) -> tuple[dict, str, bool]:
    tickets.retenir_comptes(session, account.id)   # rang des comptes, avant le ticket
    ticket = _ticket(session, Ticket.id == ticket_id)
    ligne = appareils._ligne(session, ticket.id, contenu["ligne_id"], portee)
    etat = _situation_ligne(session, ticket, ligne)
    _, traces = _modifier(session, account, ticket, ligne, contenu, portee)
    return contenu, etat, bool(traces)


def _resultat(ticket: Ticket, etat: str, traces: list[tuple]) -> dict:
    """Les traces du service sont scellees avec le clic : journal occupe, rien n'est ecrit."""
    return {"resultat": resultats.MODIFIE, "id": ticket.id, "etat": etat, "traces": traces}


def _ecrire_ajout(session: Session, contenu: dict, portee: Scope, account: Account) -> dict:
    ids = contenu["asset_ids"]
    try:
        appareils.retenir_materiels(session, ids, portee)
    except appareils.MaterielInconnu as exc:
        if exc.hors_perimetre:
            raise arrivees.Refus(404, "hors perimetre") from exc
        raise arrivees.Refus(409, SITUATION) from exc
    ticket = _ticket(session, Ticket.reference == contenu["reference"], portee)
    etat = _situation_ajout(session, ticket, ids, contenu["libelle"])
    _, traces = appareils.ajouter(session, account, ticket.id, scope=portee, asset_ids=ids, libelle=contenu["libelle"],
                                  pilote=contenu["pilote"])
    return _resultat(ticket, etat, traces)


def _ecrire_ligne(session: Session, contenu: dict, portee: Scope, account: Account) -> dict:
    ticket = _ticket(session, Ticket.reference == contenu["reference"], portee)
    ligne = session.get(TicketCorrectifAppareil, contenu["ligne_id"], populate_existing=True)
    if ligne is None or ligne.ticket_id != ticket.id:
        raise arrivees.Refus(409, SITUATION)
    actif = session.get(Asset, ligne.asset_id) if ligne.asset_id else None
    if actif is not None and not portee.allows(actif.entite_id):
        raise arrivees.Refus(404, "hors perimetre")
    etat = _situation_ligne(session, ticket, ligne)
    _, traces = _modifier(session, account, ticket, ligne, contenu, portee)
    return _resultat(ticket, etat, traces)


def _situation_deploiement(session: Session, ticket: Ticket, portee: Scope) -> str:
    cor = _suivi(session, ticket.id)
    visibles = appareils._lignes_visibles(session, ticket.id, portee)
    etat_lignes = [(l.id, l.etat, l.antecedent, a.entite_id if a else None) for l, a in visibles]
    return _situation(session, ticket, outil=cor.outil if cor else None, lignes=etat_lignes)


def _demande_deploiement(contenu: dict) -> dict:
    return {
        "echecs": contenu.get("echecs") or [],
        "echecs_identifiants": contenu.get("echecs_identifiants"),
        "date_deploiement": date.fromisoformat(contenu["date_deploiement"]),
        "outil": contenu["outil"],
        "corriges_attendus": contenu["corriges_attendus"],
    }


def simuler_deploiement(session: Session, ticket_id: int, contenu: dict, portee: Scope,
                        account: Account) -> tuple[dict, str, bool]:
    tickets.retenir_comptes(session, account.id)
    ticket = _ticket(session, Ticket.id == ticket_id)
    visibles = appareils._lignes_visibles(session, ticket.id, portee)
    rates = set(contenu.get("echecs") or []) | appareils._echecs_colles(visibles, contenu.get("echecs_identifiants") or "")
    contenu = {**contenu, "echecs": sorted(rates), "echecs_identifiants": None}
    etat = _situation_deploiement(session, ticket, portee)
    appareils.deployer(session, account, ticket.id, scope=portee, **_demande_deploiement(contenu))
    return contenu, etat, True


def _ecrire_deploiement(session: Session, contenu: dict, portee: Scope, account: Account) -> dict:
    ticket = _ticket(session, Ticket.reference == contenu["reference"], portee)
    etat = _situation_deploiement(session, ticket, portee)
    _, traces = appareils.deployer(session, account, ticket.id, scope=portee, **_demande_deploiement(contenu))
    return _resultat(ticket, etat, traces)


def ecrire(session: Session, genre: str, contenu: dict, portee: Scope, account: Account) -> dict:
    if genre == AJOUT:
        return _ecrire_ajout(session, contenu, portee, account)
    if genre == MAJ:
        return _ecrire_ligne(session, contenu, portee, account)
    return _ecrire_deploiement(session, contenu, portee, account)


# --- Carte ---

def _materiel(actif: Asset) -> str:
    return " - ".join(v for v in (actif.identifiant_interne or actif.numero_serie, actif.type,
                                  " ".join(v for v in (actif.marque, actif.modele) if v)) if v)


def _apercu(session: Session, ids: list[int], portee: Scope) -> list[dict]:
    lignes = []
    for rang, asset_id in enumerate(ids[:APERCU_MAX]):
        actif = session.get(Asset, asset_id)
        if actif is None or not portee.allows(actif.entite_id):
            valeur = f"#{asset_id} - introuvable"
        else:
            entite = session.get(Entite, actif.entite_id) if actif.entite_id else None
            valeur = " - ".join(v for v in (f"#{asset_id}", _materiel(actif), entite.code if entite else None) if v)
        lignes.append({"champ": f"appareils.{rang}", "libelle": f"Appareil à ajouter {rang + 1}", "valeur": valeur})
    if len(ids) > APERCU_MAX:
        lignes.append({"champ": "appareils.suite", "libelle": "Autres appareils à ajouter",
                       "valeur": f"+ {len(ids) - APERCU_MAX} autres"})
    return lignes


def _restants(visibles: list) -> int:
    return sum(ligne.etat not in traitement.SOLDES for ligne, _ in visibles)


def _contexte_ajout(session: Session, ticket: Ticket, contenu: dict, portee: Scope, visibles: list) -> dict:
    ids, libelle = contenu.get("asset_ids") or [], contenu.get("libelle")
    existantes = session.exec(select(TicketCorrectifAppareil.asset_id, TicketCorrectifAppareil.libelle)
                              .where(TicketCorrectifAppareil.ticket_id == ticket.id)).all()
    presents = {a for a, _ in existantes}
    nouveaux = [i for i in ids if i not in presents]
    libre_present = bool(libelle) and libelle.lower() in {l.lower() for _, l in existantes if l}
    ajouts = len(nouveaux) + (bool(libelle) and not libre_present)
    avant = _restants(visibles)
    return {"ajouts": str(ajouts), "deja_presents": str(len(ids) - len(nouveaux) + libre_present),
            "restants": f"{avant} -> {avant + ajouts}", "apercu": _apercu(session, nouveaux, portee)}


def _ligne_apres(session: Session, account: Account, ticket: Ticket, ligne: TicketCorrectifAppareil,
                 contenu: dict) -> TicketCorrectifAppareil:
    """La ligne telle que le clic l'ecrira, calculee sur une copie par la meme regle que l'ecriture."""
    copie = TicketCorrectifAppareil(**ligne.model_dump())
    etat = contenu.get("etat")
    if etat is not None:
        try:
            traitement.appliquer(session, account, copie, etat,
                                 _avec_technicien(ligne, account, etat, _demande(contenu)),
                                 jour_min=jour_local(ticket.cree_le), aujourd_hui=jour_local())
        except HTTPException:   # la ligne a change depuis la simulation : le clic sera refuse
            pass
    if contenu.get("pilote") is not None:
        copie.pilote = contenu["pilote"]
    return copie


def _nom_technicien(technicien: int | None, account: Account, noms: dict) -> str | None:
    """Nom d'affichage, comme la liste des appareils ; jamais l'identifiant de connexion."""
    return noms.get(technicien) or ("la personne qui valide" if technicien == account.id else None)


def _contexte_ligne(session: Session, ticket: Ticket, contenu: dict, account: Account, visibles: list) -> dict:
    trouvee = next(((l, a) for l, a in visibles if l.id == contenu.get("ligne_id")), None)
    if trouvee is None:
        return {}
    ligne, actif = trouvee
    cor = _suivi(session, ticket.id)
    apres = _ligne_apres(session, account, ticket, ligne, contenu)
    noms = dict(session.exec(select(Account.id, Account.nom_affiche).where(
        Account.id.in_([i for i in (ligne.technicien_account_id, apres.technicien_account_id) if i]))).all())
    avant = _restants(visibles)
    ouverte = ligne.etat not in traitement.SOLDES
    restants = avant - ouverte + (apres.etat not in traitement.SOLDES)
    lignes = {
        "appareil": _materiel(actif) if actif is not None else ligne.libelle,
        "antecedent": ligne.antecedent, "etat_avant": ligne.etat, "pilote_avant": "oui" if ligne.pilote else "non",
        "technicien": _nom_technicien(apres.technicien_account_id, account, noms), "restants": f"{avant} -> {restants}",
        "apres": {"etat": apres.etat, "pilote": apres.pilote, "cause": apres.cause, "action": apres.action,
                  "motif": apres.motif, "date_revue": apres.date_revue, "date_resultat": apres.resultat_le},
    }
    if apres.etat == "corrige" and cor is not None:
        lignes["dans_delais"] = "oui" if apres.resultat_le <= cor.echeance_le else "non"
    if ouverte and restants == 0:
        autres = [l for l, _ in appareils._restantes(session, ticket.id) if l.id != ligne.id]
        lignes["resolution"] = RESTE_HORS_VUE if autres else RESOLUTION_POSSIBLE
    if contenu.get("etat") == "a_faire" and traitement.pris_par_un_autre(ligne, account):
        nom = noms.get(ligne.technicien_account_id) or "quelqu'un d'autre"
        lignes["liberation"] = f"Appareil pris en charge par {nom} : la validation le libère"
    return lignes


_ETATS_LISIBLES = {"a_faire": "à faire", "corrige": "corrigé", "en_echec": "en échec", "regression": "régression"}


def _apercu_echecs(echoues_visibles: list, etats_apres: dict) -> list[dict]:
    lignes = []
    for rang, (ligne, actif) in enumerate(echoues_visibles[:APERCU_MAX]):
        nom = _materiel(actif) if actif is not None else ligne.libelle
        avant = _ETATS_LISIBLES.get(ligne.etat, ligne.etat)
        apres = _ETATS_LISIBLES.get(etats_apres[ligne.id], etats_apres[ligne.id])
        lignes.append({"champ": f"echecs.{rang}", "libelle": f"Appareil en échec {rang + 1}",
                       "valeur": f"{nom} ({avant} -> {apres})"})
    if len(echoues_visibles) > APERCU_MAX:
        lignes.append({"champ": "echecs.suite", "libelle": "Autres appareils en échec",
                       "valeur": f"+ {len(echoues_visibles) - APERCU_MAX} autres"})
    return lignes


def _contexte_deploiement(session: Session, ticket: Ticket, contenu: dict, portee: Scope, visibles: list) -> dict:
    cor = _suivi(session, ticket.id)
    lignes = [ligne for ligne, _ in visibles]
    rates = set(contenu.get("echecs") or []) | appareils._echecs_colles(visibles, contenu.get("echecs_identifiants") or "")
    corriges = [l for l in lignes if l.etat == "a_faire" and l.antecedent is None and l.id not in rates]
    echoues_visibles = [(l, a) for l, a in visibles if l.id in rates and l.etat in ("a_faire", "corrige", "en_echec")]
    echoues = [l for l, _ in echoues_visibles]
    etats_apres = {l.id: ("corrige" if l.id not in rates else "regression" if l.antecedent == "regression" else "en_echec")
                   for l in corriges + echoues}
    laisses = appareils._laisses_de_cote(lignes, rates)
    total_laisses = sum(laisses.values())
    avant = _restants(visibles)
    apres = sum((etats_apres.get(l.id, l.etat) not in traitement.SOLDES) for l in lignes)
    outil_actuel = cor.outil if cor is not None and cor.outil and cor.outil != (contenu.get("outil") or "").strip() else None
    return {
        "corriges": str(len(corriges)),
        "en_echec": str(len(echoues)),
        "laisses": (f"{total_laisses} (pris en charge : {laisses['pris_en_charge']}, relancés : {laisses['relance']}, "
                    f"régression : {laisses['regression']}, déjà échoué : {laisses['deja_echoue']})"
                    if total_laisses else "0"),
        "restants": f"{avant} -> {apres}",
        "ancien_outil": outil_actuel,
        "apercu": _apercu_echecs(echoues_visibles, etats_apres),
    }


def contexte(session: Session, genre: str, contenu: dict, portee: Scope, account: Account) -> dict:
    """Lignes de la carte relues dans le perimetre de la personne, jamais rendues a l'assistant."""
    ticket = session.exec(select(Ticket).where(Ticket.reference == contenu.get("reference"),
                                               Ticket.anonymise_le.is_(None))).first()
    if ticket is None or not portee.allows(ticket.entite_id):
        return {}
    cor = _suivi(session, ticket.id)
    visibles = appareils._lignes_visibles(session, ticket.id, portee)
    communes = {"ticket": ticket.titre, "statut_ticket": ticket.statut,
                "echeance": f"inchangée ({cor.echeance_le})" if cor else None}
    if genre == AJOUT:
        return {**communes, **_contexte_ajout(session, ticket, contenu, portee, visibles)}
    if genre == DEPLOIEMENT:
        return {**communes, **_contexte_deploiement(session, ticket, contenu, portee, visibles)}
    return {**communes, **_contexte_ligne(session, ticket, contenu, account, visibles)}
