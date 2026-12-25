### Sécurité

- **Compte de secours et Microsoft 365 (T2)** : un compte marqué « secours » n'est plus modifié par le rôle annoncé par Microsoft. Si ce rôle diffère de celui du compte dans Kikan, la connexion est refusée et tracée ; rôle, portée et option restent inchangés, et la connexion par mot de passe marche toujours. Les autres comptes continuent de suivre Microsoft. Aucune donnée nouvelle.
  - **À contrôler avant la mise à jour** : au moins un compte « secours » actif a bien le rôle informatique.
  - Un compte de secours déjà passé RH avant la mise à jour ne se rétablit plus en corrigeant Entra ID : un autre compte informatique doit le délier de Microsoft 365 puis changer son rôle. Sans un tel compte, il ne reste que la base de données (`reset_admin.py` ne rend pas le rôle).
