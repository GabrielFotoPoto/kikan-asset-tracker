### Ajouté
- **Essai de montée et de retour de version** : la CI part de la dernière version publiée, monte vers le code de la PR puis revient à l'ancienne version en vérifiant la santé, la tête de migration et les comptes des tables fictives ; l'essai signale que le retour 0056 supprime la file `audit_attente` (migration non modifiée).
