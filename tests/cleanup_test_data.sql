-- Kikan - suivi des actifs et remise de materiel signee
-- Copyright (C) 2026 Gabriel Chollet - GPLv3
-- Developpe avec l'assistance d'une IA (Claude, Anthropic).
--
-- Supprime les donnees creees par tests/security_check.py et tests/functional_smoke.py
-- (marquees ZZ...). A lancer sur la PILE DE TEST uniquement (tests/run_all.sh la cree : projet kiktest), JAMAIS sur votre instance :
-- ce script efface aussi des reglages (e-mails, GLPI, SSO...), les liens et actifs GLPI, les lots d'import et les suivis de purge.
--   docker exec -i kiktest-db psql -U kikan -d kikan -v ON_ERROR_STOP=1 < tests/cleanup_test_data.sql
--
-- Les PDF scelles orphelins restent dans le volume /archive (a supprimer a la main si besoin).
-- Le journal d'audit n'est volontairement PAS vide (il est append-only).

BEGIN;
CREATE TEMP TABLE tu AS SELECT id FROM users WHERE matricule LIKE 'ZZ%' OR prenom LIKE 'ZZ%' OR nom LIKE '%ZZ';
CREATE TEMP TABLE ta AS SELECT id FROM assignments WHERE user_id IN (SELECT id FROM tu);
DELETE FROM attachments WHERE entity_type = 'ticket' AND entity_id IN (SELECT id FROM tickets WHERE titre LIKE 'ZZ%' OR user_id IN (SELECT id FROM tu) OR reference LIKE 'ANON-%');
DELETE FROM ticket_comments WHERE ticket_id IN (SELECT id FROM tickets WHERE titre LIKE 'ZZ%' OR user_id IN (SELECT id FROM tu) OR reference LIKE 'ANON-%');
DELETE FROM tickets WHERE titre LIKE 'ZZ%' OR user_id IN (SELECT id FROM tu) OR reference LIKE 'ANON-%';
DELETE FROM ticket_natures WHERE code LIKE 'zz%';
DELETE FROM besoins WHERE user_id IN (SELECT id FROM tu) OR assignment_id IN (SELECT id FROM ta);
CREATE TEMP TABLE tp AS
  SELECT id FROM preparations_mouvement
  WHERE user_id IN (SELECT id FROM tu)
     OR assignment_id IN (SELECT id FROM ta)
     OR id IN (
       SELECT preparation_id FROM preparation_actifs
       WHERE asset_id IN (SELECT id FROM assets WHERE numero_serie LIKE 'ZZ%' OR marque LIKE 'ZZ%' OR source = 'glpi' OR source LIKE 'zz%')
     );
DELETE FROM preparation_actifs WHERE preparation_id IN (SELECT id FROM tp)
   OR asset_id IN (SELECT id FROM assets WHERE numero_serie LIKE 'ZZ%' OR marque LIKE 'ZZ%' OR source = 'glpi' OR source LIKE 'zz%');
DELETE FROM preparations_mouvement WHERE id IN (SELECT id FROM tp);
DELETE FROM signatures WHERE assignment_id IN (SELECT id FROM ta);
DELETE FROM echange_retours WHERE assignment_id IN (SELECT id FROM ta);
DELETE FROM assignment_assets WHERE assignment_id IN (SELECT id FROM ta);
DELETE FROM assignments WHERE id IN (SELECT id FROM ta);
DELETE FROM user_applications WHERE user_id IN (SELECT id FROM tu);
UPDATE users SET code_poste = NULL WHERE code_poste LIKE 'ZZ%';
DELETE FROM users WHERE id IN (SELECT id FROM tu);
DELETE FROM postes WHERE code LIKE 'ZZ%';
DELETE FROM poste_demandes WHERE libelle_propose LIKE 'ZZ%';
DELETE FROM echeance_reports WHERE asset_id IN (SELECT id FROM assets WHERE numero_serie LIKE 'ZZ%' OR marque LIKE 'ZZ%' OR source = 'glpi' OR source LIKE 'zz%');
DELETE FROM echange_retours WHERE asset_id IN (SELECT id FROM assets WHERE numero_serie LIKE 'ZZ%' OR marque LIKE 'ZZ%' OR source = 'glpi' OR source LIKE 'zz%');
DELETE FROM assignment_assets WHERE asset_id IN (SELECT id FROM assets WHERE numero_serie LIKE 'ZZ%' OR marque LIKE 'ZZ%' OR source = 'glpi' OR source LIKE 'zz%');
DELETE FROM assets WHERE numero_serie LIKE 'ZZ%' OR marque LIKE 'ZZ%' OR source = 'glpi' OR source LIKE 'zz%';
DELETE FROM user_applications WHERE application_id IN (SELECT id FROM applications WHERE nom LIKE 'ZZ%');
DELETE FROM applications WHERE nom LIKE 'ZZ%';
DELETE FROM password_reset_tokens WHERE account_id IN (SELECT id FROM accounts WHERE username LIKE 'sec\_%' OR username LIKE 'zz%' OR username LIKE '%@exemple.test' OR sso_upn LIKE '%@exemple.test');
DELETE FROM account_scopes WHERE account_id IN (SELECT id FROM accounts WHERE username LIKE 'sec\_%' OR username LIKE 'zz%' OR username LIKE '%@exemple.test' OR sso_upn LIKE '%@exemple.test')
  OR entite_id IN (SELECT id FROM entite WHERE code LIKE 'ZZ%');
DELETE FROM api_token_scopes WHERE token_id IN (SELECT id FROM api_tokens WHERE nom LIKE 'ZZ%')
  OR entite_id IN (SELECT id FROM entite WHERE code LIKE 'ZZ%');
DELETE FROM api_tokens WHERE nom LIKE 'ZZ%';
DELETE FROM external_links WHERE systeme LIKE 'zz%' OR systeme = 'glpi';
DELETE FROM integration_runs;
UPDATE assignments SET policy_id = NULL WHERE policy_id IN (SELECT id FROM policies WHERE titre LIKE 'ZZ%');
DELETE FROM policies WHERE titre LIKE 'ZZ%' OR entite_id IN (SELECT id FROM entite WHERE code LIKE 'ZZ%');
DELETE FROM machines_virtuelles WHERE source_id IN (SELECT id FROM vm_sources WHERE nom LIKE 'ZZ%');
DELETE FROM vm_sources WHERE nom LIKE 'ZZ%';
DELETE FROM entite WHERE code LIKE 'ZZ%';
DELETE FROM accounts WHERE username LIKE 'sec\_%' OR username LIKE 'zz%' OR username LIKE 'ldap-%' OR username LIKE '%@exemple.test' OR sso_upn LIKE '%@exemple.test';
DELETE FROM settings WHERE key LIKE 'sso\_%' OR key LIKE 'ldap\_%' OR key = 'session_ttl_min';
-- Les types d'actifs et services s'enrichissent seuls (liste souple) : on retire ceux qui ne servent plus.
-- (Instance de developpement uniquement : cela retire aussi un type ou service cree a la main et inutilise.)
DELETE FROM besoin_categories WHERE nom LIKE 'ZZ%';
DELETE FROM couts_remplacement WHERE type LIKE 'ZZ%';
DELETE FROM asset_types t WHERE NOT EXISTS (SELECT 1 FROM assets a WHERE lower(a.type) = lower(t.nom));
DELETE FROM services s WHERE NOT EXISTS (SELECT 1 FROM users u WHERE lower(u.service) = lower(s.nom));
DELETE FROM settings WHERE key LIKE 'pdf\_%';
DELETE FROM settings WHERE key LIKE 'glpi\_%';
DELETE FROM settings WHERE key LIKE 'mail\_%' OR key LIKE 'rappel\_%' OR key LIKE 'rapport\_%';
DELETE FROM reminder_sent WHERE destinataire LIKE '%@exemple.test';
DELETE FROM purge_documents;
DELETE FROM import_lots;
DELETE FROM revue_lignes;
DELETE FROM revues_acces;
DELETE FROM settings WHERE key LIKE 'revue\_acces\_%';
DELETE FROM settings WHERE key IN ('retention_apres_sortie_mois', 'purge_delai_grace_jours', 'retention_tickets_clos_mois', 'retention_violations_mois', 'retention_stats_tickets_mois');
DELETE FROM settings WHERE key LIKE 'tickets\_%' OR key LIKE 'pj\_%';
DELETE FROM settings WHERE key = 'remise_inclure_acces';
DELETE FROM settings WHERE key = 'app_icone';
DELETE FROM fuites_propositions WHERE empreinte LIKE 'zz-test-%' OR titre LIKE '%ZZ-TEST%' OR fournisseur_touche LIKE '%ZZ-TEST%';
DELETE FROM fuites_fournisseurs_suivis WHERE nom LIKE '%ZZ-TEST%';
DELETE FROM settings WHERE key LIKE 'fuites\_fournisseurs\_%';
DELETE FROM login_attempts;
COMMIT;
