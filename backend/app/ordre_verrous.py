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

"""Ordre unique d'acquisition des verrous de lignes (PostgreSQL) : la regle qui interdit les interblocages (SQLSTATE 40P01).

Deux transactions qui prennent les memes verrous dans des ordres differents peuvent s'attendre mutuellement : PostgreSQL en annule
une, qui repond alors par une erreur 500 ou par un refus trompeur. Tout verrou de ligne est donc pris dans cet ordre, du haut vers
le bas, jamais en sens inverse :

  1. verrou consultatif de brique (pg_advisory_xact_lock) : 4_100_831 pour comptes, jetons et entites ; les autres briques
     (connecteurs, exploitation, revues et RGPD, parametrage, lots d'integration) ont leur propre cle et ne se croisent pas ;
     le regroupement de campagne (campagnes.py) prend `pg_advisory_xact_lock(4_100_851, hashtext(empreinte))`, forme a deux entiers
     distincte de la forme a un seul : un verrou par campagne, pris avant la ligne du ticket parent (rang 7) ;
     l'import de machines virtuelles (vm_import.py) prend `pg_advisory_xact_lock(4_100_871)`, puis la ligne de la source
     (rang 7) avant celles de ses machines, comme la suppression d'une source ;
     l'import CSV et la suppression d'une source EDR (`edr_import.py`) prennent `pg_advisory_xact_lock(4_100_881)`,
     puis verrouillent d'abord `edr_machines` par identifiant croissant via `verrouiller_edr_machines` (rang 7)
     avant la ligne `edr_sources` et les tables filles, puis `audit_scelle` (rang 8) ; une source EDR ne s'efface
     que par `edr_import.supprimer_source` (protegee par `4_100_881`, jamais par DELETE direct sur `edr_sources`) ;
     la purge des sources non lues (`edr_import.purger_sources_non_lues`) suit le meme ordre : `4_100_881`,
     `verrouiller_edr_machines` (SKIP LOCKED), tables filles, puis `edr_suivi` et `edr_decisions` (SKIP LOCKED), puis `audit_scelle` ;
     les gestes sur les changements EDR (`edr_changements.accepter_changements`, `enregistrer_decisions`) prennent `4_100_881`
     puis `verrouiller_edr_machines` (rang 7), puis `verrouiller_materiels_vises` (rang 7) pour les fiches existantes modifiees ou rattachees, avant `sceller` / `audit_scelle` (rang 8) ; `edr_socle.purger_suivi_et_decisions`
     prend `4_100_881` puis verrouille en SQL les seules lignes `edr_suivi` et `edr_decisions` a effacer par identifiant croissant
     (SKIP LOCKED, lot borne, rang 7) avant `audit_scelle` (rang 8) ; `retablir_decisions` prend `4_100_881` puis verrouille `edr_decisions` par
     identifiant croissant (rang 7) avant `audit_scelle` (rang 8) ;
     le clic d'un assistant sur une carte Revues ou RGPD (`revues_rgpd_actions.py`) prend `pg_advisory_xact_lock(4_100_821)` (`revues_rgpd_actions.VERROU`), puis (pour les durees de conservation) `pg_advisory_xact_lock(4_100_891)` (`appsettings.VERROU_REGLAGES`), puis les lignes `Setting` par cle croissante via `appsettings.verrouiller` (rang 7) avant `audit_scelle` (rang 8) ;
     l'ecran et les autres ecritures de reglages (EDR, durees de connexion, durees jetons et assistant, accueil, previsions, renouvellements, RGPD, postes) et des reglages des tickets
     (apres leur verrou `pg_advisory_xact_lock(4_100_731)`) prennent le verrou consultatif `pg_advisory_xact_lock(4_100_891)` (`appsettings.VERROU_REGLAGES`) puis verrouillent les lignes `Setting` par cle croissante via `appsettings.verrouiller` (rang 7) avant `audit_scelle` (rang 8) ;
  2. ligne ApiToken (revocation d'un jeton, ouverture d'une delegation) ;
  3. lignes User (le salarie vise : depart, cloture, remise, suppression), par identifiant croissant ;
     au meme rang, les places d'un expediteur inconnu (lignes echeance_notification, anti_flood.py), par rang croissant ;
  4. lignes Account, TOUJOURS en une seule requete ORDER BY accounts.id : le compte de la personne, le compte de connexion du
     salarie vise, les comptes informatique actifs que l'on retire ;
  5. lignes PasswordResetToken d'un compte (apres son compte : desactivation, reinitialisation par lien, demande de lien) ;
  6. lignes Confirmation, par identifiant croissant : le crochet de session _fin_automatique_des_delegations les prend apres
     le compte, comme tout le reste. Seule exception, l'anonymisation d'un ticket (rang 7 deja tenu) vide les confirmations qui le
     visent par `FOR UPDATE SKIP LOCKED` (confirmations.annuler_pour_ticket) : elle n'attend jamais, donc aucun interblocage ;
  7. lignes metier (Asset, Signature, Besoin, Ticket, Attachment, Revue, Application, Policy, Setting...), chacune par identifiant croissant quand
     il y en a plusieurs. La proposition de l'IA d'un ticket (propositions_ia) n'est lue et ecrite que sous le verrou de ce ticket. Les chemins qui prennent des actifs avant le compte d'un salarie (restitution, constat de non-restitution) tiennent
     d'abord la ligne User de ce salarie : le verrou User sert de portail pour tout ce qui concerne ce salarie ;
     l'export SIEM (`siem.py`) pose `FOR UPDATE SKIP LOCKED` sur la ligne Setting `siem_exportateur` (rang 7) dans une
     transaction courte, jamais pendant l'envoi reseau, et avance `siem_derniere_seq` par UPDATE CAS sans verrou tenu ;
     la purge des machines EDR disparues (`edr_socle.purger_disparues`) prend `4_100_881`, puis verrouille d'abord
     les lignes `edr_machines` (rang 7) par identifiant croissant via `ordre_verrous.verrouiller_edr_machines`
     (comme toute ecriture sur `edr_machines` ou ses tables filles `edr_machine_cves`, `edr_machine_logiciels`,
     interdit les interblocages 40P01) ; la purge utilise `sans_attente=True` (`FOR UPDATE SKIP LOCKED`) et borne
     chaque lot (`PURGE_LOT_MAX`), avec la condition `disparue_le` dans la meme requete, avant `audit_scelle` (rang 8) ;
  8. verrou consultatif du journal d'audit chaine (`pg_advisory_xact_lock(4_100_841)`, `audit_chaine.VERROU_CHAINE`) : feuille
     stricte en fin de transaction (apres `session.flush()` des ecritures metier), utilise par le point d'ecriture unique
     `audit_chaine.ecrire_entree` (ou `ecrire_lot`, meme regle pour un changement en masse), par le versement de la file
     `audit_attente` (`audit_attente.verser`, qui ne lit et n'efface ses lignes que sous ce verrou) et par `purge.purger_audit` (apres la suppression des lignes, pour ne pas bloquer le journal) et `audit_reprise`. Aucun verrou de rang 1 a 7 n'est jamais pris apres lui. L'ecriture par `audit()` ne
     l'attend qu'une seconde puis range l'entree dans `audit_attente`, sans verrou. Les traces des comptes et des jetons
     (`audit_scelle`) le prennent en dernier dans la transaction de l'action et l'attendent 2 s au plus, puis 503. Aucun
     appel `audit()` sur `engine_annexe` n'a lieu avant le `commit` d'une transaction qui le tient.

Les verrous de rang 1 a 4 sont pris AVANT la ligne Confirmation (confirmations.valider) pour tout genre dont l'action peut
desactiver ou supprimer un compte, ou revoquer un jeton : comptes et entites (comptes_entites_actions.verrouiller_avant_clic),
departs, clotures, remises, constats de non-restitution, suppressions de salaries et annulation d'un import
(confirmations._verrouiller_avant_confirmation). Le retrait direct depuis Anomalies (retrait_anomalies) ne touche a aucun
compte mais verrouille de la meme maniere les lignes User des acces vises (rang 3), car son ecriture (revue_acces.retirer_anomalies)
relit ces memes lignes sous verrou : les prendre apres la ligne Confirmation inverserait l'ordre pour une transaction concurrente
qui, elle, verrouille d'abord ce User (par exemple un depart). Le retrait a l'ecran suit la meme sequence
(revue_acces.lire_acces_vises : User, comptes, puis les seules lignes UserApplication par identifiant croissant). La fiche correctif (ticket_correctif),
le niveau de securite d'un ticket (ticket_securite_niveau) et la decision sur une demande de poste (poste_demande_acceptation,
poste_demande_refus) prennent le compte de la personne en FOR KEY SHARE avant la confirmation et la ligne ecrite : elle la signe.
Le statut et le commentaire public d'un ticket proposes par un assistant (ticket_statut, ticket_commentaire) font de meme ;
un passage en ticket de securite vide leurs confirmations en SKIP LOCKED, comme l'anonymisation.
La mise a jour d'un appareil de correctif proposee par un assistant (ticket_correctif_appareil_maj) prend aussi le compte avant la
confirmation ; l'ajout d'appareils (ticket_correctif_appareils_ajout) n'en prend aucun : confirmation, materiels (FOR KEY SHARE, par
identifiant), ticket, puis journal. Le meme passage en securite vide leurs confirmations.
A l'ecran, le niveau de securite, la piece jointe, le changement de statut et le commentaire d'un ticket prennent le compte avant
le ticket, puis rejouent authentification et droits ; le resultat et le deploiement d'appareils d'un correctif le prennent de meme
avant le ticket. Les autres genres ne prennent pas le compte avant la confirmation. Reste a aligner, car le compte y est cite apres
une autre ligne : l'attribution et le retrait d'un acces par /v1 prennent le salarie (rang 3) apres la confirmation.

L'ajout d'appareils a un ticket de correctif (correctifs_appareils) prend les actifs en FOR KEY SHARE, par identifiant, avant la
ligne du ticket. La creation d'un ticket avec un materiel et le choix d'un materiel sur un ticket (tickets.retenir_materiel,
ecran et /v1) le prennent de meme en FOR KEY SHARE avant la ligne du ticket : supprime entre-temps, refus (404, 422 sur /v1).
La creation prend d'abord le salarie (rang 3). Creation, modification, fiche correctif et decision sur une proposition de l'IA
locale, comme le changement de statut et l'ajout d'un commentaire (ecran, portail), prennent les comptes qu'elles vont citer (auteur,
assigne : tickets.retenir_comptes, rang 4, par identifiant, FOR KEY SHARE) avant le materiel et le ticket : un clic de confirmation tient le compte de la personne puis demande ces lignes. La modification
n'ecrit le ticket qu'une fois (no_autoflush) : au second UPDATE d'une transaction, PostgreSQL reverrouille toutes les cles
etrangeres apres le ticket.
La suppression de materiels (unitaire, en lot, annulation d'un import) prend, dans le meme sens et chacun par
identifiant : les materiels, puis tous les tickets qui les citent (par leurs lignes d'appareils ou par tickets.asset_id), puis
leurs lignes (correctifs_appareils.verrouiller_avant_suppression) : deploiement, anonymisation et purge tiennent le ticket avant
ses lignes. L'annulation d'un import prend les tickets de ses salaries dans la meme requete (verrouiller_tickets). Essai :
tests/correctifs_appareils_check.py. La resolution d'un ticket compte les appareils restants sous le verrou du ticket, que toute
ecriture d'une ligne prend aussi : aucun verrou de ligne d'appareil.

Une ecriture en masse sur des materiels (renommage d'un type, fusion de marques ou de modeles, lot /v1) les prend d'abord par
identifiant (verrouiller_materiels_vises), comme une reforme, une suppression ou une remise. La correction d'un materiel par
assistant (materiel_correction_api.corriger_materiel, PATCH /v1/materiel/{asset_id}) prend au clic la ligne Confirmation (rang 6),
puis la ligne Asset (rang 7, FOR UPDATE, apres controle de portee sans verrou), puis le journal 4_100_841 (rang 8) ; aucun compte
ni salarie n'est verrouille. La duplication de materiel par un
assistant (materiel_duplication) suit strictement l'ordre : Confirmation (rang 6, FOR UPDATE) -> Asset modele (rang 7,
FOR KEY SHARE) -> insertion des nouveaux Asset -> journal 4_100_841 (rang 8, sceller). L'import d'affectations prend les
salaries puis les materiels du fichier, par identifiant et avant de les lire (au clic, sans attendre : 409). L'annulation d'un import
verrouille ses salaries (crees ou porteurs de ses affectations) et ses materiels (crees ou remis) avant d'analyser ce qui la bloque. Une fiche a l'ecran dont le service a change pendant l'attente repond 409.
La creation d'un compte du portail a l'ecran (routers/portail.py, unitaire et lot) prend la fiche (rang 3) puis la relit avant
d'inserer le compte ; en lot, une fiche a la fois, chacune dans sa transaction.
La premiere connexion par l'annuaire (premiere_liaison.fiche_a_lier, LDAP et Microsoft 365) prend la fiche puis son compte, apres
toute reponse de l'annuaire, et relit la date limite sous ces verrous ; un refus annule la transaction avant d'ecrire au journal.
Le retour de connexion Microsoft 365 d'un compte IT ou RH verrouille ce compte (rang 4) avant de lire son role et sa case secours.

Le lancement d'une revue (revue_acces._creer_dans_session) verrouille les salaries vises (rang 3) puis relit leurs acces avant
d'ecrire les lignes, qui n'ont pas de cle etrangere vers eux ; au clic /v1, la ligne Confirmation etant deja tenue,
revues_rgpd_actions les prend en une seule fois, sans attendre (SKIP LOCKED, refus 409), et n'ecrit que les acces lus alors. Une decision verrouille la revue puis ses lignes
par identifiant (rang 7).
La revue des droits d'acces (RevueAcces, rang 7) vient apres les comptes. Sa cloture (revue_acces.cloturer) scelle et depose le PDF
sans aucun verrou, puis prend tous les salaries de la revue (rang 3 ; acces maintenus compris, car une purge efface leur ligne), leurs
comptes et celui de l'auteur (rang 4), la ligne RevueAcces et les lignes UserApplication par identifiant croissant ; elle recontrole
l'auteur, relit tout et refuse (409) si le contenu a change depuis la lecture.
Les etapes de lecture sans verrou (appartenance, perimetre, 404 neutres) precedent toujours les verrous : elles ne retiennent rien.
L'annulation d'un import prend ses acces par identifiant, juste avant l'ecriture (acces_service.verrouiller_lignes), apres les
salaries et leurs tickets. L'import d'acces verrouille d'abord les salaries du fichier par identifiant (rang 3, FOR NO KEY
UPDATE : une suppression ou une modification d'acces attend, une creation de ticket non) ; au clic /v1, la ligne Confirmation etant deja tenue, il n'attend jamais (NOWAIT, refus 409).
Une ecriture sur plusieurs salaries (renommage d'un service, code d'un poste, lot /v1, import GLPI) les prend d'abord par identifiant
(verrouiller_salaries) : sinon elle croise un import d'acces. Autour d'elles :
- le poste se prend APRES les fiches (rang 7), comme toute ligne citee par une cle etrangere (application, entite) : une fiche creee ou
  dont le poste change retient son poste (FOR KEY SHARE) apres elle-meme, et de nouveau a son second UPDATE dans la transaction. Le
  changement de code prend donc les fiches, puis le poste (FOR UPDATE), puis verifie que personne ne l'a rejoint (postes.py) ;
- le nom d'un service est unique : l'ecrire attend celui qui l'ecrit deja. Il s'ecrit APRES les fiches (lot, import GLPI, correction,
  modification d'une fiche, renommage). Le renommage prend d'abord la ligne Service, que personne d'autre ne prend avec des fiches ;
- une fiche arrivee pendant l'attente n'est ni oubliee ni prise hors de l'ordre : renommage et changement de code repondent 409.
La purge de plusieurs salaries (suppression en lot, purge RGPD, annulation d'un import) prend tous leurs tickets en une fois, par
identifiant (verrouiller_tickets_salaries), comme les traitements de tickets ; salarie par salarie, les deux ordres se croisent.
La purge et les suppressions prennent ensuite de meme toutes leurs lignes de revue des acces
(verrouiller_lignes_revue_salaries), comme la confirmation des retraits, qui les prend par identifiant sans verrouiller aucun
salarie ; au clic /v1, sans attendre (SKIP LOCKED, refus 409).

Test : backend/tests/test_ordre_verrous_confirmations.py (ordre des requetes), backend/tests/test_audit_chaine_siem.py,
tests/multi_instances_check.py, tests/verrous_departs_check.py, tests/verrous_tickets_salaries_check.py,
tests/verrous_purge_retraits_check.py, tests/verrou_compte_portail_check.py,
tests/revue_lignes_suppression_check.py,
tests/revue_cloture_concurrence_check.py, tests/acces_traces_check.py, tests/verrous_croises_check.py (ecritures en masse deux a deux) et tests/audit_chaine_check.py (concurrence reelle).
Hors table des verrous de lignes : la purge du journal d'audit (manuelle et planifiee) prend le verrou consultatif de session
`pg_try_advisory_lock(4_100_842)` sur une connexion dediee hors pool avant de commencer (une seule purge ou reprise a la fois) ; le verrou
de chaine `4_100_841` reste pris par lot court, dans l'ordre de l'ecrivain. La veille CERT-FR prend de meme
`pg_try_advisory_lock(4_100_861)` (une seule instance lit les flux) ; ecarter et retablir verrouillent les lignes
CertfrAvisPropose par identifiant croissant (rang 7) ;
toute creation d'un ticket de correctif depuis un avis verrouille la ligne CertfrAvisPropose avant le compteur des tickets. La
lecture prend le verrou consultatif des reglages des tickets `pg_advisory_xact_lock(4_100_731)` (il vaut meme quand les lignes
n'existent pas encore), puis les reglages `certfr_veille_etat`, import et veille (rang 7, cles croissantes), comme les ecrivains
de ces reglages, avant de recontroler la veille ; jamais pendant l'appel reseau.
La veille fuites fournisseurs (`fuites_fournisseurs_service.py`) prend le verrou consultatif de session
`pg_try_advisory_lock(4_100_901)` (`VERROU_VEILLE`, cle libre dediee car `4_100_881` est deja prise par `edr_import.py`)
sur une connexion dediee hors pool (une seule instance lit le flux, aucune session ouverte pendant l'appel reseau) ;
la synchronisation API EDR (`edr_sync.py`) prend le verrou consultatif de session `pg_try_advisory_lock(4_100_882)`
(`VERROU_SYNC_API`) sur connexion dediee hors pool (aucune session SQL ouverte pendant le reseau ; "en cours" deduit
par lecture de `pg_locks` sans prendre de verrou ; 409 si concurrence, 503 si panne/delai), puis sous verrous
(`4_100_881`, `appsettings.verrouiller` `4_100_891` et lignes `Setting`) recontrole actif, mode, adresse et parties lues
avant d'ecrire atomiquement via `edr_import.enregistrer_cliche_api`
(rang 3 `users` `FOR KEY SHARE` par identifiant croissant pour les seuls salaries reconnus si le suivi du dernier
utilisateur est actif, pris apres les lignes `Setting` de `appsettings.verrouiller` : sans risque d'interblocage
car aucun chemin de suppression de salarie n'appelle `appsettings.verrouiller` -> rang 7 `verrouiller_edr_machines`
-> `edr_suivi` -> rang 8 `audit_scelle` `4_100_841`, meme ordre que la suppression d'un salarie qui prend `users`
rang 3 puis `edr_suivi` rang 7) ;
lors de l'enregistrement d'une lecture, elle prend ses reglages via `appsettings.verrouiller` (`4_100_891`, rang 7),
puis verrouille les lignes `FuiteFournisseurSuivi` concernees par identifiant croissant (`FOR KEY SHARE`, rang 7) AVANT
les lignes `FuiteProposition` par identifiant croissant (`FOR UPDATE`, rang 7 ; meme ordre que `supprimer_fournisseur`
qui prend `FuiteFournisseurSuivi` avant les `FuiteProposition` liees par cle etrangere), puis `audit_scelle`
(`4_100_841`, rang 8) en fin de transaction (reouverture sur confirmation). Ecarter/retablir verrouillent
`FuiteProposition` par identifiant croissant (`FOR UPDATE`, rang 7) et la purge utilise `FOR UPDATE SKIP LOCKED` borne
(rang 7), toujours avant `audit_scelle` (`4_100_841`, rang 8).
La creation d'un ticket de securite depuis une proposition (`fuites_fournisseurs_tickets.py`) verrouille le compte createur
(rang 4, `FOR KEY SHARE` via `tickets.retenir_comptes`), puis la ligne `FuiteProposition` (`FOR UPDATE`, rang 7), puis cree le
ticket (`TicketCompteur`, `Ticket`, `TicketSecurityDetail`) et ses 5 lignes `FuiteTicketAction`, avant `audit_scelle` (rang 8) ;
la coche d'une action verrouille le compte (rang 4), la ligne `Ticket` (`FOR UPDATE`, rang 7) puis `FuiteTicketAction` (`FOR UPDATE`),
avant `audit_scelle` (rang 8).

Documentation : SECURITY.md, section « Ordre des verrous ».
"""
from collections.abc import Iterable

from sqlalchemy import func, or_
from sqlmodel import Session, select

from .models import Account, Asset, EdrMachine, RevueLigne, Ticket, User


def verrouiller_salaries(session: Session, filtre, *, sans_attente: bool = False) -> set[int]:
    """Rang 3, avant d'ecrire sur plusieurs salaries dans une transaction : toutes leurs lignes en une requete, par identifiant.
    Une mise a jour en masse les prend dans l'ordre physique, un lot dans celui du fichier : les deux croisent un import d'acces.
    FOR NO KEY UPDATE, le verrou que prend leur mise a jour : une creation de ticket n'attend pas. Rend les salaries tenus ;
    sans_attente (ligne Confirmation deja tenue) : ceux qu'un autre tient sont laisses, a l'appelant de refuser."""
    requete = select(User.id).where(filtre).order_by(User.id).with_for_update(key_share=True, skip_locked=sans_attente)
    return set(session.exec(requete).all())


def salaries_si_ajout(session: Session, filtre, tenus: set[int]) -> int:
    """Nombre de salaries vises si l'un d'eux a rejoint le filtre pendant l'attente de verrouiller_salaries, sinon 0 : le prendre
    maintenant romprait l'ordre, l'oublier laisserait l'ancienne valeur sur sa fiche. L'appelant refuse (409), on recommence."""
    actuels = set(session.exec(select(User.id).where(filtre)).all())
    return 0 if actuels <= tenus else len(actuels)


def verrouiller_service(session: Session, nom: str) -> int:
    """Les salaries d'un service avant son renommage, et avant d'ecrire le nouveau nom (un lot qui cree ce nom tient deja ses
    salaries). Meme resultat que salaries_si_ajout."""
    filtre = func.lower(User.service) == nom.lower()
    return salaries_si_ajout(session, filtre, verrouiller_salaries(session, filtre))


def verrouiller_materiels_vises(session: Session, filtre) -> list[int]:
    """Rang 7, avant d'ecrire en masse sur des materiels : par identifiant, comme une reforme ou une remise. Sans cela la mise a
    jour les prend dans l'ordre physique. FOR NO KEY UPDATE, le verrou que prend cette mise a jour."""
    return list(session.exec(select(Asset.id).where(filtre).order_by(Asset.id).with_for_update(key_share=True)).all())


def verrouiller_edr_machines(
    session: Session,
    filtre,
    *,
    limite: int | None = None,
    sans_attente: bool = False,
) -> list[int]:
    """Rang 7, avant toute ecriture ou suppression sur edr_machines et ses tables filles
    (edr_machine_cves, edr_machine_logiciels) : verrouille les lignes edr_machines par
    identifiant croissant (FOR UPDATE).

    Toute ecriture (import CSV/API, mise a jour, purge) passe par cette fonction avant de
    toucher aux tables filles pour interdire les interblocages (40P01). Avec
    sans_attente=True (SKIP LOCKED, utilise par edr_socle.purger_disparues), une ligne
    tenue ailleurs est ignoree sans attente."""
    requete = select(EdrMachine.id).where(filtre).order_by(EdrMachine.id)
    if limite is not None:
        requete = requete.limit(limite)
    return list(session.exec(requete.with_for_update(skip_locked=sans_attente)).all())


def verrouiller_tickets_salaries(session: Session, salaries_ids: Iterable[int]) -> None:
    """Rang 7, avant de purger plusieurs salaries : tous leurs tickets en une requete ORDER BY id, comme les autres traitements de
    plusieurs tickets. Pris salarie par salarie, leurs identifiants se croisent. Les salaries doivent deja etre verrouilles (rang 3) :
    aucun ticket ne peut alors leur etre rattache entre cette requete et la purge."""
    session.exec(select(Ticket.id).where(Ticket.user_id.in_(list(salaries_ids)), Ticket.anonymise_le.is_(None))
                 .order_by(Ticket.id).with_for_update()).all()


def verrouiller_lignes_revue_salaries(session: Session, salaries_ids: Iterable[int], *, orphelines: bool = False,
                                      sans_attente: bool = False) -> list[tuple[int, int]] | None:
    """Rang 7, apres leurs tickets, avant de supprimer des salaries : toutes leurs lignes de revue (et, avec `orphelines`, celles
    dont le salarie n'existe plus) en une requete ORDER BY id, comme la confirmation des retraits. Prises salarie par salarie,
    leurs identifiants se croisent. Rend les couples (ligne, salarie). sans_attente (ligne Confirmation deja tenue) : None si une
    ligne est tenue ailleurs, a l'appelant de refuser."""
    vises = RevueLigne.user_id.in_(list(salaries_ids))
    if orphelines:
        vises = or_(vises, ~select(User.id).where(User.id == RevueLigne.user_id).exists())
    requete = select(RevueLigne.id, RevueLigne.user_id).where(vises).order_by(RevueLigne.id)
    tenues = session.exec(requete.with_for_update(skip_locked=sans_attente, of=RevueLigne)).all()
    if sans_attente and len(tenues) < len(session.exec(requete).all()):
        return None
    return tenues


def verrouiller_salaries_et_comptes(session: Session, salaries_ids: Iterable[int], comptes_ids: Iterable[int] = ()) -> None:
    """Rang 3 puis 4 : les salaries (par identifiant), puis en une requete tous les comptes concernes (celui des salaries
    vises, ceux que l'appelant a deja determines, par exemple le delegant). Les comptes de connexion sont relus apres le verrou
    des salaries : un compte lie entre-temps est verrouille a son tour, et l'etat de chaque ligne est relu (populate_existing)."""
    ids = sorted({int(i) for i in salaries_ids if i})
    if ids:
        session.exec(select(User.id).where(User.id.in_(ids)).order_by(User.id).with_for_update()).all()
    voulus = {int(i) for i in comptes_ids if i}
    if ids:
        voulus |= set(session.exec(select(Account.id).where(Account.user_id.in_(ids))).all())
    if not voulus:
        return
    session.exec(select(Account).where(Account.id.in_(sorted(voulus))).order_by(Account.id).with_for_update()
                 .execution_options(populate_existing=True)).all()
    if ids:   # un compte rattache a un de ces salaries pendant l'attente : verrouille a son tour (cas rare, seule entorse a l'ordre)
        tardifs = set(session.exec(select(Account.id).where(Account.user_id.in_(ids))).all()) - voulus
        if tardifs:
            session.exec(select(Account).where(Account.id.in_(sorted(voulus | tardifs))).order_by(Account.id)
                         .with_for_update().execution_options(populate_existing=True)).all()
