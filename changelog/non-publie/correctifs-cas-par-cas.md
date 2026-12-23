### Ajouté

- **Tickets de correctif de sécurité - Étape 5 : cas par cas et clôture (T2, migration `0054`, contrat `/v1` 1.62.0)** :
  - File des appareils à traiter : cause constatée, « Je m'en occupe », une seule relance ciblée, régression, action faite à la main, exception (motif et date de revue), non concerné (motif).
  - Un ticket ne se résout plus tant qu'un appareil reste à traiter (`409`) ; un ticket résolu doit être rouvert avant d'en ajouter un.
  - « Non concerné » sur la fiche (avec son motif) résout directement le ticket, à l'écran et sur `/v1` (droit `tickets_ecriture` requis, jeton assistant refusé) ; `409` s'il reste des appareils à traiter.
  - La mémoire d'un échec ou d'une régression survit à « Remettre à faire » ; un appareil pris en charge ne reçoit de résultat que de son technicien, et se libère par « Remettre à faire » ; corriger un champ d'un appareil soldé ne touche pas aux autres.
  - Un appareil pris par un autre compte, ou déjà en échec une fois, ne se retire pas (`409`) ; le déploiement général dit combien d'appareils il a laissés de côté et pourquoi.
  - « À la main » désigne désormais une prise en charge en cours, et non plus un appareil corrigé. Le déploiement général ne change plus un appareil déjà dans la file.
  - **RGPD (5 questions)** : 1. *Quelle donnée* : date de relance, cause, action, motif, date de revue, mémoire d'un échec ou d'une régression, compte du technicien ; aucun nom de salarié. 2. *Pourquoi* : corriger et le prouver. 3. *Qui la voit* : rôle `informatique` et jetons `correctifs_lecture` (sans le technicien). 4. *Combien de temps* : durée du ticket. 5. *Effacement* : remise « à faire » ou retrait de la ligne ; à l'anonymisation les lignes sont supprimées, seuls des nombres restent.
