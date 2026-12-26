# Connexion Microsoft 365 (SSO) : procédure d'installation

La connexion Microsoft 365 est **facultative**. Tant qu'elle n'est pas activée, Kikan fonctionne en connexion locale.
Cette procédure s'adresse à la personne qui administre Entra ID (anciennement Azure AD) et à l'administrateur de Kikan.

Kikan utilise **OpenID Connect** (code d'autorisation avec PKCE), côté serveur, pour **un seul tenant**. Le rôle de
chaque personne vient de **rôles d'application** Entra (`Kikan.IT`, `Kikan.RH`, et facultativement `Kikan.Demandeur` pour le portail salarié). La MFA est celle de votre tenant.

## 1. Prérequis

- Un administrateur Entra pouvant créer une inscription d'application (rôle « Administrateur d'application » ou plus).
- L'**adresse publique HTTPS** de Kikan, par exemple `https://kikan.exemple.fr` (le nom d'hôte que les utilisateurs
  tapent dans leur navigateur). Entra n'accepte une adresse de retour HTTP que pour `localhost`.
- Le serveur Kikan doit pouvoir joindre **`login.microsoftonline.com` en HTTPS** (sortant). Si votre réseau passe par
  un proxy ou inspecte le trafic HTTPS, voir « Réseau » plus bas.
- L'horloge du serveur doit être à l'heure (NTP) : les jetons Microsoft ont une durée de validité courte (tolérance de 60 s).

## 2. Inscrire l'application dans Entra

1. Centre d'administration Entra, **Applications**, **Inscriptions d'applications**, **Nouvelle inscription**.
2. Nom : `Kikan`. Types de comptes pris en charge : **Comptes dans cet annuaire organisationnel uniquement** (locataire unique).
3. URI de redirection : plateforme **Web**, valeur `https://<votre-hôte>/api/auth/sso/callback`
   (la valeur exacte est affichée dans Kikan, Paramétrage, onglet Authentification).
4. Sur la page de présentation, notez l'**ID d'application (client)** et l'**ID de l'annuaire (locataire)**.

## 3. Créer le secret du client

1. **Certificats et secrets**, **Nouveau secret client** : choisissez une durée (24 mois au maximum).
2. **Copiez la valeur immédiatement** (elle n'est plus affichée ensuite) et notez la **date d'expiration**.
3. Aucune autorisation d'API supplémentaire n'est nécessaire (Kikan ne lit que l'identité de la personne : `openid`, `profile`, `email`).

## 4. Créer les rôles d'application

Dans l'inscription : **Rôles d'application**, **Créer un rôle d'application** (deux ou trois fois selon que vous activez le portail salarié) :

| Nom d'affichage | Types de membres autorisés | Valeur | Description |
|---|---|---|---|
| Kikan informatique | Utilisateurs/Groupes | `Kikan.IT` | Administration de Kikan (équipe informatique) |
| Kikan RH | Utilisateurs/Groupes | `Kikan.RH` | Gestion des salariés (équipe RH) |
| Kikan demandeur | Utilisateurs/Groupes | `Kikan.Demandeur` | Portail salarié (mes tickets et mon matériel, facultatif) |

Les valeurs doivent correspondre aux noms de rôles configurés dans Kikan (par défaut `Kikan.IT`, `Kikan.RH` et `Kikan.Demandeur`).
En cas de cumul, `Kikan.IT` puis `Kikan.RH` restent toujours prioritaires sur `Kikan.Demandeur`.
Le rôle **lecture seule** n'existe que pour les comptes locaux.

## 5. Réserver l'accès aux équipes (et au portail salarié)

1. **Applications d'entreprise**, **Kikan**, **Propriétés** : **Affectation requise ?** sur **Oui**.
   Seules les personnes affectées peuvent alors obtenir un jeton pour Kikan (deuxième verrou, en plus de Kikan).
2. **Utilisateurs et groupes**, **Ajouter** : affectez le groupe `Kikan-IT` au rôle *Kikan informatique*, le groupe
   `Kikan-RH` au rôle *Kikan RH* et, pour le portail salarié, le groupe des salariés (ex. `Kikan-Demandeurs`) au rôle
   *Kikan demandeur*. L'affectation par **groupe** demande en principe une licence Entra ID P1 ou supérieure
   (incluse dans plusieurs offres Microsoft 365) : à vérifier selon votre licence. Sans elle, affectez les personnes une par une.
3. **Option membre du tenant (portail salarié)** : dans *Paramétrage, Authentification*, une case **désactivée par défaut**
   permet d'autoriser tout membre du tenant (sans rôle d'application) dont l'adresse e-mail correspond à une fiche salarié active unique dans Kikan.
4. **Exclusion des invités B2B** : les comptes invités externes (`acct=1`, `userType=Guest`, `#EXT#` dans l'UPN/e-mail) et les jetons applicatifs (`idtyp=app`) sont **toujours refusés** pour le portail salarié, même avec le rôle `Kikan.Demandeur` ou l'option membre du tenant.

## 6. Exiger la MFA

Par **Accès conditionnel** (stratégie ciblant l'application Kikan et exigeant l'authentification multifacteur) ou par les
valeurs de sécurité par défaut du tenant. Kikan peut **refuser** toute connexion dont le jeton ne prouve pas la MFA
(réglage « Exiger que la MFA apparaisse dans le jeton », activé par défaut). Si votre accès conditionnel ne la fait pas
apparaître (certains cas d'appareil de confiance), désactivez ce réglage dans Kikan.

## 7. Configurer Kikan

Dans le fichier `.env` du serveur (jamais ailleurs : le secret n'est ni stocké en base ni affiché) :

```
KIKAN_PUBLIC_URL=https://kikan.exemple.fr
KIKAN_SSO_TENANT_ID=<ID de l'annuaire>
KIKAN_SSO_CLIENT_ID=<ID d'application (client)>
KIKAN_SSO_CLIENT_SECRET=<valeur du secret>
```

Puis `docker compose up -d` pour recharger. Dans Kikan (compte informatique), **Paramétrage, Authentification** :

1. Vérifiez que l'environnement est « configuré » et que l'**adresse de retour** affichée est bien celle déclarée dans Entra.
2. Renseignez la **date d'expiration du secret** (Kikan avertit 30 jours avant par défaut, réglable de 7 à 90 jours dans *Paramétrage > Connexion et annuaire > Authentification*).
3. **Tester la configuration** : vérifie que Microsoft est joignable et que ses clés de signature sont lues.
4. **Tester ma connexion Microsoft 365** : vous êtes renvoyé vers Microsoft, puis vers Kikan avec le résultat (identité et
   rôle reçus). Le test exige que **votre** identité Microsoft ait le rôle informatique.
5. Vérifiez qu'au moins un **compte local de secours** existe (page Comptes, case « Secours »).
6. **Activer le SSO**. La page de connexion propose alors le bouton « Se connecter avec Microsoft 365 », et la connexion
   par mot de passe est réservée aux comptes de secours (réglage modifiable).

## 8. Comptes

- Un membre autorisé obtient son **compte nominatif** à sa première connexion (nom et e-mail repris de Microsoft). Son rôle
  est **resynchronisé à chaque connexion** : retiré du groupe, il est déclassé (ou refusé s'il n'a plus aucun rôle).
- Un **compte local existant** n'est jamais rapproché automatiquement par e-mail. Pour le conserver, utilisez
  « Lier à Microsoft 365 » (page Comptes) en indiquant le nom d'utilisateur Microsoft : la première connexion SSO de cette
  personne est rattachée à ce compte.
- Un compte **désactivé dans Kikan** reste refusé même si Microsoft accepte la personne.
- **Portail salarié (`Kikan.Demandeur`)** : à la première connexion uniquement, Kikan cherche une fiche salarié **active unique** portant cette adresse e-mail (0 ou plusieurs fiches -> refus uniforme). Si un compte local `demandeur` existe déjà pour ce salarié, il est converti sans doublon (ancien mot de passe local et jetons de réinitialisation invalidés). Cette première connexion n'est possible que jusqu'à la date limite de la fiche, une seule fois ; ensuite, le salarié refusé voit le même message qu'un inconnu, et l'informatique l'autorise pour 7 jours par défaut (réglable de 1 à 30 jours) : page *Utilisateurs*, filtre **Première connexion à valider**, puis **Autoriser la première connexion…** sur la fiche ou en lot (règle commune avec LDAP : [AD-LDAP.md](AD-LDAP.md), section 1). La règle vaut aussi pour un compte `demandeur` préparé par « Lier à Microsoft 365 ». Dès la première connexion, l'identifiant stable Entra (`sso_oid`) fait foi même si l'e-mail change. Dans le journal d'audit, les connexions et refus d'un `demandeur` utilisent le pseudonyme `dem-<id>` sans jamais consigner l'e-mail ni l'UPN.
- **Passer de LDAP à Microsoft 365** : chaque salarié déjà lié par LDAP a besoin d'une nouvelle autorisation de première connexion. Elle se donne en lot (500 fiches au plus à la fois), au moment de la bascule : page *Utilisateurs*, filtre **Première connexion à valider**. Une fois lié à Microsoft 365, son compte n'entre plus par LDAP, même si vous revenez plus tard à LDAP seul : prévoyez-le avant la bascule. Si les deux annuaires restent ouverts : [AD-LDAP.md](AD-LDAP.md), section 1.

## 9. Dépannage

| Message à la connexion | Cause probable |
|---|---|
| « n'a pas de rôle Kikan » | La personne n'est pas dans un groupe affecté à `Kikan.IT`, `Kikan.RH` ou `Kikan.Demandeur`, ou il s'agit d'un compte invité B2B. |
| « authentification multifacteur requise » | Le jeton ne contient pas la MFA : accès conditionnel manquant, ou désactivez le réglage. |
| « réponse de Microsoft... vérifiée » | Mauvais tenant ou identifiant client, secret expiré ou erroné, horloge du serveur décalée. |
| « Microsoft est injoignable » | Pare-feu, proxy ou inspection TLS : voir ci-dessous. |
| « Accès non provisionné dans Kikan » | Compte désactivé, aucune fiche salarié active correspondante, plusieurs fiches actives portant le même e-mail, ou première connexion à valider (trace `premiere_liaison_a_valider` au journal d'audit). |

Le **journal d'audit** (informatique) contient chaque refus avec son motif (jamais de jeton ni de secret). Les journaux des conteneurs `api` et `web` ne gardent du retour de Microsoft que la méthode, le chemin et le statut : si l'API est arrêtée, cherchez un `502` sur `/api/auth/sso/callback` dans `docker compose logs web`.

## 10. Réseau

Variables facultatives du `.env` : `KIKAN_SSO_PROXY` (proxy HTTPS sortant) et `KIKAN_SSO_CA_BUNDLE` (autorité de
certification interne si votre réseau inspecte le trafic, comme pour WebDAV : déposer le PEM dans `./ca`).

## 11. Renouvellement du secret

Créez un nouveau secret dans Entra **avant** l'expiration de l'ancien, mettez à jour `KIKAN_SSO_CLIENT_SECRET`, redémarrez
l'API, puis testez la configuration. Mettez à jour la date d'expiration dans Kikan.

## 12. Retour arrière

**Paramétrage, Authentification, Désactiver le SSO** : la connexion par mot de passe est immédiatement rendue à tous les
comptes locaux. Si l'interface est inaccessible, connectez-vous avec un compte de secours.

## 13. Limites à connaître

- Retirer une personne d'Entra **n'interrompt pas** sa session Kikan déjà ouverte : elle dure jusqu'à son expiration
  (4 h par défaut, réglable de 30 minutes à 12 heures). Désactiver le compte dans Kikan coupe immédiatement.
- Les comptes créés par Microsoft 365 n'ont pas de mot de passe local ; ils ne peuvent pas être des comptes de secours.
- Tests : `tests/sso_check.py` joue tout le protocole contre un faux fournisseur d'identité (voir
  `tests/sso-test.override.yml`) ; il ne remplace pas la validation sur votre vrai tenant.
