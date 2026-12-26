# Connecteur Active Directory local (LDAP / LDAPS)

Le connecteur Active Directory local est **facultatif** et strictement **reserve au role `demandeur`** (portail salarie *Mes tickets* et *Mon materiel*). Il est concu pour les structures qui disposent d'un Active Directory sur site sans Microsoft 365 / Entra ID.

> **Statut de verification** : ce connecteur a ete valide automatiquement contre un annuaire LDAP simule (`tests/ldap_check.py`), mais **n'a pas ete teste contre un controleur de domaine Active Directory reel**. Testez-le en recette avant toute mise en production.

## 1. Principes de securite

- **Role `demandeur` uniquement** : aucun groupe Active Directory ne permet d'obtenir les roles `informatique`, `rh` ou `lecture`.
- **Variables d'environnement uniquement** : les adresses de serveurs, le port, le mode TLS, le certificat CA, le DN de base, le compte de service (`KIKAN_LDAP_BIND_DN`) et son mot de passe (`KIKAN_LDAP_BIND_PASSWORD`) sont configures uniquement dans `.env` (jamais modifiables depuis l'interface, jamais affiches ni stockes en base).
- **Chiffrement obligatoire en production** : seul `ldaps` (port 636) ou `starttls` (port 389) est accepte. Le certificat serveur est toujours verifie (`ssl.CERT_REQUIRED`).
- **`KIKAN_LDAP_TLS` fait foi** : un schema `ldap://` ou `ldaps://` ecrit dans `KIKAN_LDAP_HOSTS` est tolere puis ignore (`ldap://dc1` avec `ldaps` se connecte en LDAPS, `ldaps://dc1` avec `starttls` en StartTLS). Un port ecrit dans l'adresse (`dc1:10636`) prime sur `KIKAN_LDAP_PORT`. Sont refuses avant toute connexion : le port `389` ou `3268` avec `ldaps`, le port `636` ou `3269` avec `starttls`, un autre schema (`ldapi://`, `http://`), un chemin ou un identifiant dans l'adresse. Deux écritures sont refusées plus tôt, par le contrôle réseau des hôtes (netguard) : `ldap://dc1/` (`/` final) et `[IPv6]:port` sans schéma (écrivez `ldap://[IPv6]:port`). Juste avant chaque envoi d'identifiant (compte de service et salarie), Kikan verifie que la liaison est chiffree et refuse sinon.
- **Nom et certificat** : ecrivez dans `KIKAN_LDAP_HOSTS` le nom DNS porte par le certificat du controleur de domaine. Une adresse IP est refusee par la bibliotheque LDAP, meme si le certificat la mentionne.
- **Seule exception** : l'option d'essai `KIKAN_LDAP_TLS=none` avec `KIKAN_LDAP_ALLOW_INSECURE=true`, ignoree en production.
- **Bind en deux temps** : compte de service en lecture seule -> recherche du DN exact (avec echappement strict RFC 4515) -> bind simple avec le DN utilisateur et le mot de passe saisi -> fermeture immediate. Les mots de passe vides sont systematiquement refuses.
- **Aiguillage strict dans `/auth/login`** : un compte Kikan `local` (y compris les comptes `informatique`, `rh` et secours) est verifie uniquement en local par `bcrypt` ; son mot de passe n'est **jamais** envoye a l'annuaire AD. Un compte du portail lie a Microsoft 365 seul n'a pas de mot de passe dans Kikan : si LDAP est ouvert, la saisie est verifiee par l'annuaire.
- **Liaison stable par `external_uid`** : a la premiere connexion uniquement, Kikan rattache l'utilisateur a sa fiche salarie active unique selon l'attribut de correspondance configure (`mail` ou `userPrincipalName` rapproches de `users.email`, ou `sAMAccountName` rapproche de `users.matricule`), avec conversion sans doublon si un compte local `demandeur` existait deja. Aux connexions suivantes, seul `objectGUID` (`accounts.external_uid`) fait foi.
  - **Attention (`sAMAccountName`)** : ne choisissez `sAMAccountName` que si votre organisation garantit l'egalite stricte et l'unicite `sAMAccountName = matricule` dans Kikan. Si un identifiant AD (par exemple `1234`) coincide avec le matricule d'un autre salarie, le compte AD serait lie a la mauvaise fiche (acces aux tickets et au materiel de cette personne). En cas de doute, utilisez `mail` ou `userPrincipalName`.

- **Regle de premiere connexion** : une fiche salarie ne se rattache a l'annuaire que jusqu'a une date limite, une seule fois. La regle est la meme pour Microsoft 365.
  - Nouvelle fiche (ecran, import, connecteurs, `/v1`) : 90 jours par defaut (reglable de 7 a 180 jours dans *Parametrage > Connexion et annuaire > Authentification*), comptes depuis l'arrivee si elle est plus tardive. Fiches deja presentes a la mise a jour et jamais liees : 30 jours, ou 90 jours a partir de l'arrivee pour une fiche *prevu* dont l'arrivee est a venir. Tant qu'une fiche est *prevu* et son delai en cours, la date suit un changement d'arrivee ; un delai depasse n'est jamais rouvert ainsi. La date est effacee quand le depart est declare.
  - Une autorisation de l'informatique porte sur l'e-mail et le matricule verifies : si l'un des deux change (ecran, `/v1`, connecteur, assistant), elle est annulee, tracee (`premiere_liaison_annulee`, sans valeur) et la fiche redevient *a valider*. Une difference de casse ou d'espaces au bord ne compte pas. Pendant le delai normal, la meme chose s'applique a un e-mail ou un matricule **deja rempli** que l'on change ou que l'on vide, quel que soit l'auteur, informatique comprise : le delai s'arrete et la fiche est *a valider*. Remplir pour la premiere fois un champ vide ne change rien, sauf si la fiche a deja un compte du portail : le delai s'arrete de la meme facon.
  - Date depassee ou absente : refus identique a celui d'un inconnu, et trace `premiere_liaison_a_valider` (cible : la fiche, sans e-mail) dans le journal d'audit. Le salarie refuse voit le meme message qu'un inconnu : quand quelqu'un signale qu'il n'entre pas, cherchez d'abord sa fiche avec le filtre ci-dessous.
  - **Autoriser (role `informatique`)** : page *Utilisateurs*, **Filtres**, case **Premiere connexion a valider**. Ouvrez la fiche, verifiez que la personne travaille toujours ici et que l'e-mail (ou le matricule, avec `sAMAccountName`) est bien le sien, puis **Autoriser la premiere connexion...** : 7 jours par defaut (reglable de 1 a 30 jours dans *Parametrage > Connexion et annuaire > Authentification*), une seule connexion. En lot : cochez les fiches, meme bouton (500 au plus). Rien ne s'affiche si ni LDAP ni Microsoft 365 n'est actif.
  - Par l'API de l'interface : `GET /users?premiere_liaison_a_valider=true` liste les fiches, `POST /users/premiere-liaison` avec `{"ids": [12, 15]}` les autorise et rend le nombre de fiches autorisees et ignorees, avec le motif (`deja_lie`, `parti`, `delai_en_cours`, `sans_email`, `sans_matricule` avec `sAMAccountName` seul, `compte_ferme_ou_a_role`, `pas_encore_actif`, `introuvable`).
  - Un compte deja lie, un compte local et un compte de secours ne sont pas concernes. Si l'annuaire est injoignable, un compte local de secours se connecte sans aucun appel a l'annuaire. Gardez au moins deux comptes informatique locaux, dont un compte de secours : l'un peut toujours reinitialiser l'autre.
  - Passage de LDAP a Microsoft 365 (ou l'inverse) : chaque salarie deja lie a besoin d'une nouvelle autorisation de premiere connexion. Elle se donne en lot (500 fiches au plus a la fois), au moment de la bascule.
  - LDAP et Microsoft 365 ouverts ensemble (connexion locale autorisee) : une premiere connexion par annuaire. Une fiche liee a un seul des deux est *a valider* pour l'autre, et le filtre la montre ; inutile de l'autoriser si la personne n'utilise qu'un annuaire. Le salarie garde un seul compte. Lie a LDAP puis a Microsoft 365, il n'entre plus que par Microsoft 365 ; lie a Microsoft 365 puis a LDAP, il entre par les deux.
  - **Revenir a LDAP seul** apres un passage a Microsoft 365 : un compte qui a ete lie aux deux, Microsoft 365 en dernier, ne peut plus entrer par LDAP, meme avec une nouvelle autorisation. Gardez Microsoft 365 ouvert pour ces personnes, et essayez avec quelques comptes avant toute bascule.
- **Compte du portail ferme** : a la connexion, un compte local `demandeur` desactive, ou dont le salarie n'est plus actif, est ignore ; la saisie est alors verifiee par l'annuaire. Un compte `informatique`, `rh` ou `lecture` n'est jamais ignore.

## 2. Configuration dans `.env`

Deposez le certificat de l'autorite interne de votre domaine (format PEM) dans `./ca/ad-ca.pem`, puis renseignez `.env` :

```env
KIKAN_LDAP_HOSTS=dc1.exemple.local,dc2.exemple.local
KIKAN_LDAP_PORT=636
KIKAN_LDAP_TLS=ldaps
KIKAN_LDAP_CA_BUNDLE=/ca/ad-ca.pem
KIKAN_LDAP_BASE_DN=DC=exemple,DC=local
KIKAN_LDAP_BIND_DN=CN=svc-kikan-ro,OU=ServiceAccounts,DC=exemple,DC=local
KIKAN_LDAP_BIND_PASSWORD=<mot de passe fort du compte lecture seule>
KIKAN_LDAP_TIMEOUT_SEC=5
```

Puis rechargez : `docker compose up -d`.

## 3. Activation dans Kikan

Connectez-vous avec un compte `informatique`, puis ouvrez **Parametrage > Authentification > Annuaire Active Directory (LDAP / LDAPS)** :

1. Verifiez que la configuration d'environnement est complete.
2. Cliquez sur **Tester la connexion LDAP** (verifie le bind du compte de service et l'acces a `KIKAN_LDAP_BASE_DN`).
3. Choisissez l'**attribut de correspondance** (`mail` par defaut, `userPrincipalName` ou `sAMAccountName`) et, si souhaite, le **DN du groupe AD autorise** (ex. `CN=Kikan-Demandeurs,OU=Groupes,DC=exemple,DC=local`).
4. Cochez **Activer l'authentification AD/LDAP** et enregistrez.

## 4. Seuil de verrouillage Active Directory

Kikan limite les tentatives de connexion a **5 echecs** par couple (adresse IP, identifiant) avant de bloquer temporairement la saisie (`429`). Verifiez que votre strategie de verrouillage de compte Active Directory (GPO *Account Lockout Threshold*) est **strictement superieure** a 5 (par exemple 10 tentatives), afin qu'une erreur de frappe repetee sur Kikan ne verrouille pas la session Windows du salarie.

## 5. Depannage

| Symptôme | Cause probable |
|---|---|
| `401 Identifiants invalides` | Mot de passe incorrect, utilisateur hors `KIKAN_LDAP_BASE_DN`, absent du groupe AD autorise, compte LDAP desactive, aucune fiche salarie active correspondante, plusieurs fiches actives avec le meme attribut, salarie passe `sorti`, ou premiere connexion a valider (voir la trace `premiere_liaison_a_valider` ; refus uniforme pour ne jamais confirmer un mot de passe AD valide). |
| `502 Annuaire LDAP injoignable` au test | Pare-feu, port `636`/`389`, certificat CA manquant dans `./ca`, ou identifiants du compte de service invalides. |
| `502 ... (Port LDAP 636 incompatible avec KIKAN_LDAP_TLS=starttls : utilisez 389)` ou `(Adresse LDAP refusée ...)` | Utilisez dans `.env` le port indique par le message (catalogue global : `3269` avec `ldaps`, `3268` avec `starttls`), et n'ecrivez que `serveur` ou `serveur:port` dans `KIKAN_LDAP_HOSTS`. |

> **Encodage** : le futur script PowerShell de création des comptes (lot 0e) devra être servi en UTF-8 avec BOM et testé sous Windows PowerShell 5.1 ; voir [ENCODAGE.md](ENCODAGE.md).
