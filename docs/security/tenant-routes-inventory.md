# SEC-001 · Inventario e prove di autorizzazione

La colonna iniziale descrive la base `65b989e`. Una riga per metodo e percorso FastAPI, comprese le opzioni AI, piani, GS1 e retro. Sono inclusi tutti i POST, i GET parametrizzati e HEAD per i file. Le registrazioni duplicate contano una volta. La [matrice](../../tests/tenant_permissions.tsv) identifica la regola e i profili ammessi nella prova sul ramo della PR.

**272 rotte × 7 profili**. A possiede la cantina 11, B la 22. S è lo studio con lettura e creazione su 11. C è il collaboratore con lettura e modifica su 11. D è admin, U è business, – indica sessione anonima. Nelle 230 rotte protette ogni profilo omesso deve essere respinto o non produrre effetti secondo il [verbale](P0_TENANT_FIX.md). Per le 42 pubbliche tutti ricevono l’esito HTTP indicato con i dati sintetici della prova. Un 404 pubblico verifica che il contenuto richiesto sia indisponibile. Il test confronta le combinazioni con OpenAPI e controlla la rotta effettivamente selezionata.

Le regole `assigned-view` e `assigned-edit` aggiungono alla delega sulla cantina l’assegnazione di un’etichetta del vino. Per un vino ancora senza etichette vale la delega di creazione. Il rollback dello storico era un GET nella base ed è ora un POST con CSRF. I casi dello studio collegato ma non assegnato sono in [test_label_assignment_acl.py](../../tests/test_label_assignment_acl.py).

La copia dei lotti (`/app/bulk/clone`) è sospesa: le sue due righe descrivono il codice attuale, non la base. I profili indicati sono quelli che superano i controlli di accesso; anche per loro il POST risponde 409 senza creare etichette. Le prove sono in [test_g6_copia_sospesa.py](../../tests/test_g6_copia_sospesa.py).

Metodo | Percorso | Gestore | Controllo iniziale | SEC-001 · Ammessi o HTTP pubblico
---|---|---|---|---
GET | `/01/{gtin}/10/{lot}` | `resolve` | Pubblica o catalogo, nessun vincolo di proprietà cantina | Tutti · 404
GET | `/a/{slug}` | `resolve_event_qr` | Pubblica o catalogo, nessun vincolo di proprietà cantina | Tutti · 404
POST | `/a/{slug}/confirm` | `attend` | Pubblica o catalogo, nessun vincolo di proprietà cantina | Tutti · 404
GET | `/admin` | `admin_home` | Ruolo admin, nessuna delega cantina | D · role
GET | `/admin/abuse-reports` | `admin_reports` | Ruolo admin, nessuna delega cantina | D · role
POST | `/admin/abuse-reports/{report_id}/handled` | `admin_handle` | Ruolo admin, nessuna delega cantina | D · role
POST | `/admin/compliance/ai-review/{record_id}` | `review_ai_output` | Ruolo admin, nessuna delega cantina | D · role
POST | `/admin/compliance/ai-systems` | `save_ai_system` | Ruolo admin, nessuna delega cantina | D · role
GET | `/admin/credits` | `admin_credits_page` | Ruolo admin, nessuna delega cantina | D · role
POST | `/admin/credits/load` | `admin_credits_load` | Ruolo admin, nessuna delega cantina | D · role
GET | `/admin/customer/{winery_id}` | `admin_customer` | Ruolo admin, nessuna delega cantina | D · role
GET | `/admin/invoices` | `invoice_handoff_page` | Ruolo admin, nessuna delega cantina | D · role
GET | `/admin/invoices/{order_id}/easyfatt.DefXml` | `download_easyfatt` | Ruolo admin, nessuna delega cantina | D · role
POST | `/admin/invoices/{order_id}/reconcile` | `reconcile_delivery` | Ruolo admin, nessuna delega cantina | D · role
POST | `/admin/invoices/{order_id}/send` | `resend_invoice_handoff` | Ruolo admin, nessuna delega cantina | D · role
GET | `/admin/legacy` | `admin_legacy_pages` | Ruolo admin, nessuna delega cantina | D · role
GET | `/admin/modules` | `modules_page` | Ruolo admin, nessuna delega cantina | D · role
POST | `/admin/modules/{key}` | `toggle_module` | Ruolo admin, nessuna delega cantina | D · role
GET | `/admin/override-requests` | `override_requests_page` | Ruolo admin, nessuna delega cantina | D · role
POST | `/admin/override-requests/{request_id}/mark-reviewed` | `mark_reviewed` | Ruolo admin, nessuna delega cantina | D · role
POST | `/admin/override-requests/{request_id}/reject` | `reject_request` | Ruolo admin, nessuna delega cantina | D · role
GET | `/admin/payouts` | `admin_payouts` | Ruolo admin, nessuna delega cantina | D · payout
POST | `/admin/payouts/{payout_id}/mark-paid` | `admin_mark_paid` | Ruolo admin, nessuna delega cantina | D · payout
POST | `/admin/payouts/{payout_id}/reject` | `admin_reject` | Ruolo admin, nessuna delega cantina | D · payout
GET | `/admin/paypal-webhooks` | `paypal_webhooks_page` | Ruolo admin, nessuna delega cantina | D · role
POST | `/admin/paypal-webhooks/{event_id}/review` | `review_paypal_webhook` | Ruolo admin, nessuna delega cantina | D · role
POST | `/admin/set-winery` | `admin_set_winery` | Redirect legacy verso admin, senza selezione | Tutti · 303
GET | `/ai-demo/{key}` | `demo_ai_demo__key__get` | Pubblica o catalogo, nessun vincolo di proprietà cantina | Tutti · 200
POST | `/api/admin/compliance/ai-usage` | `register_ai_usage` | Ruoli admin, winery e studio | A B S C D · role
GET | `/api/admin/compliance/incidents` | `list_incidents` | Ruolo admin, nessuna delega cantina | D · role
POST | `/api/admin/compliance/incidents` | `create_incident` | Ruolo admin, nessuna delega cantina | D · role
POST | `/api/admin/compliance/incidents/{incident_id}/status` | `update_incident` | Ruolo admin, nessuna delega cantina | D · role
GET | `/api/admin/compliance/legal-acceptances` | `list_legal_acceptances` | Ruolo admin, nessuna delega cantina | D · role
GET | `/api/admin/privacy-requests` | `admin_privacy_requests` | Ruolo admin, nessuna delega cantina | D · role
POST | `/api/admin/privacy-requests/{request_id}/status` | `update_privacy_request` | Ruolo admin, nessuna delega cantina | D · role
GET | `/api/compliance-replays/compare/{left_replay_id}/{right_replay_id}` | `compliance_replay_compare` | ACL vino del replay, confronto su entrambi | A S C D · wine
GET | `/api/compliance-replays/{replay_id}` | `compliance_replay_detail` | ACL vino del replay, confronto su entrambi | A S C D · wine
GET | `/api/compliance-replays/{replay_id}/download` | `compliance_replay_download` | ACL vino del replay, confronto su entrambi | A S C D · wine
GET | `/api/compliance-replays/{replay_id}/verify` | `compliance_replay_verify` | ACL vino del replay, confronto su entrambi | A S C D · wine
GET | `/api/compliance/wine-knowledge` | `wine_knowledge_search` | Catalogo comune per ruoli autenticati | A B S C D · role
GET | `/api/compliance/wine-knowledge/{knowledge_id}` | `wine_knowledge_entry` | Catalogo comune per ruoli autenticati | A B S C D · role
POST | `/api/me/email-verification/resend` | `resend_verification` | Sessione o contesto account, filtro per utente | A B S C D U · session
POST | `/api/me/legal-acceptances` | `accept_legal_document` | Sessione o contesto account, filtro per utente | A B S C D · role
POST | `/api/me/privacy-requests` | `create_privacy_request` | Sessione o contesto account, filtro per utente | A B S C D · role
GET | `/api/wines/{wine_id}/access` | `wine_access` | Proprietario o ACL vino, azioni gestionali limitate per ruolo | A S C D · wine
GET | `/api/wines/{wine_id}/compliance-advice` | `compliance_advice` | Proprietario o ACL vino, azioni gestionali limitate per ruolo | A S C D · wine
GET | `/api/wines/{wine_id}/compliance-replays` | `compliance_replay_list` | ACL vino del replay, confronto su entrambi | A S C D · wine
POST | `/api/wines/{wine_id}/compliance-replays` | `create_compliance_replay` | ACL vino del replay, confronto su entrambi | A S C D · wine
GET | `/api/wines/{wine_id}/compliance-report` | `compliance_report` | Proprietario o ACL vino, azioni gestionali limitate per ruolo | A S C D · wine
GET | `/app/ai/media/{digest}` | `media` | Account del modulo, risorsa o delega per utente | A · asset
GET | `/app/ai/{key}` | `studio` | Account del modulo, risorsa o delega per utente | A B S C D U · role
POST | `/app/ai/{key}/generate` | `generate` | Account del modulo, risorsa o delega per utente | A B S C D U · role
POST | `/app/ai/{key}/grafica` | `bind` | Account del modulo, risorsa o delega per utente | A · binding
GET | `/app/ai/{key}/prova` | `wizard` | Account del modulo, risorsa o delega per utente | A B S C D U · role
POST | `/app/ai/{key}/prova` | `customize` | Account del modulo, risorsa o delega per utente | A B S C D U · role
POST | `/app/ai/{key}/prova/conferma` | `confirm` | Account del modulo, risorsa o delega per utente | A B S C D U · role
GET | `/app/ai/{key}/prova/qr` | `show` | Account del modulo, risorsa o delega per utente | A B S C D U · role
POST | `/app/ai/{key}/prova/stop` | `stop` | Account del modulo, risorsa o delega per utente | A B S C D U · role
POST | `/app/ai/{key}/review` | `review` | Account del modulo, risorsa o delega per utente | A · design
GET | `/app/billing` | `billing` | Sessione o contesto account, filtro per utente | A B S C D U · role
GET | `/app/billing-profile` | `billing_profile_get` | Sessione o contesto account, filtro per utente | A B S C D U · role
POST | `/app/billing-profile` | `billing_profile_post` | Sessione o contesto account, filtro per utente | A B S C D U · role
POST | `/app/billing/request-plan` | `request_plan` | Sessione o contesto account, filtro per utente | A B D · role
GET | `/app/bulk/clone` | `bulk_clone_form` | Copia sospesa: pagina informativa, non crea nulla. Con un’etichetta: proprietario o ACL, e create | A S D · clone
POST | `/app/bulk/clone` | `bulk_clone_post` | Copia sospesa: dopo CSRF, proprietario o ACL, e create risponde 409 e non crea nulla | A S D · clone
GET | `/app/business-cards` | `index` | Account del modulo, risorsa o delega per utente | A B S C D U · role
POST | `/app/business-cards/social/trial/start` | `start_trial` | Account del modulo, risorsa o delega per utente | A B S C D U · role
GET | `/app/business-cards/{slug}` | `edit` | Account del modulo, risorsa o delega per utente | A · card
POST | `/app/business-cards/{slug}` | `save` | Account del modulo, risorsa o delega per utente | A · card
GET | `/app/business-cards/{slug}/colleague` | `colleague` | Account del modulo, risorsa o delega per utente | A · card
POST | `/app/business-cards/{slug}/delegate` | `delegate` | Account del modulo, risorsa o delega per utente | A · card
GET | `/app/business-cards/{slug}/preview` | `preview` | Account del modulo, risorsa o delega per utente | A · card
GET | `/app/business-cards/{slug}/preview.vcf` | `preview_vcf` | Account del modulo, risorsa o delega per utente | A · card
GET | `/app/business-cards/{slug}/qr.{kind}` | `qr_export` | Account del modulo, risorsa o delega per utente | A · card
GET | `/app/business-cards/{slug}/social` | `dashboard` | Account del modulo, risorsa o delega per utente | A · card
GET | `/app/business-cards/{slug}/social/{style}/{file}` | `download` | Account del modulo, risorsa o delega per utente | A · card
GET | `/app/business-cards/{slug}/stampa.pdf` | `print_card` | Account del modulo, risorsa o delega per utente | A · card
POST | `/app/clear-winery` | `clear_winery` | Sessione o contesto account, filtro per utente | A B S C D · role
GET | `/app/compliance-replays/{replay_id}` | `compliance_replay_detail_page` | ACL vino del replay, confronto su entrambi | A S C D · wine
GET | `/app/dashboard` | `dashboard` | Sessione o contesto account, filtro per utente | A B S C D · role
POST | `/app/events/new` | `new_post` | Account del modulo, risorsa o delega per utente | A B S C D U · role
GET | `/app/events/{draft_id}` | `edit_get` | Account del modulo, risorsa o delega per utente | A · draft
POST | `/app/events/{draft_id}` | `edit_post` | Account del modulo, risorsa o delega per utente | A · draft
GET | `/app/events/{draft_id}/invites` | `invites` | Account del modulo, risorsa o delega per utente | A · draft
POST | `/app/events/{draft_id}/invites` | `issue` | Account del modulo, risorsa o delega per utente | A · draft
GET | `/app/events/{draft_id}/preview` | `preview_get` | Account del modulo, risorsa o delega per utente | A · draft
POST | `/app/events/{draft_id}/publish` | `publish_and_reopen` | Account del modulo, risorsa o delega per utente | A · draft
GET | `/app/events/{draft_id}/qr.{fmt}` | `event_qr_file` | Account del modulo, risorsa o delega per utente | A · draft
GET | `/app/export/{wine_id}` | `export_compat` | Solo ruolo winery, delega al download dopo redirect | A C D · export
GET | `/app/external/{qr_id}` | `external_detail` | qr_items.owner_user_id o admin | A D · external
GET | `/app/external/{qr_id}/qr.{fmt}` | `external_qr_file` | qr_items.owner_user_id o admin | A D · external
POST | `/app/external/{qr_id}/target` | `external_update_target` | qr_items.owner_user_id o admin | A D · external
GET | `/app/invitations` | `invitation_center` | Invito per token o soggetto collegato, gestione del mittente | A B S C D · role
POST | `/app/invitations` | `create` | Proprietario, vino ed etichetta vincolati alla cantina | A · invite
POST | `/app/invitations/{invite_id}/access/revoke` | `revoke_access` | invites.inviter_user_id confrontato con utente attivo | A · invite
POST | `/app/invitations/{invite_id}/resend` | `resend` | invites.inviter_user_id confrontato con utente attivo | A · invite
POST | `/app/invitations/{invite_id}/revoke` | `revoke` | invites.inviter_user_id confrontato con utente attivo | A · invite
POST | `/app/invite/decide` | `invitation_decide` | Invito per token o soggetto collegato, gestione del mittente | S · recipient
GET | `/app/invite/studio/accept/{token}` | `invitation_landing` | Token studio, precedenza al gestore tipizzato | Tutti · 200
POST | `/app/invite/studio/accept/{token}` | `invitation_accept` | Studio e indirizzo destinatario | S · recipient
GET | `/app/invite/{invite_type}/accept/{token}` | `typed_invitation_landing` | Token valido e tipo compatibile | Tutti · 200
GET | `/app/label/{label_id}` | `label_hub` | Proprietario o ACL etichetta, gestione riservata | A S C D · label
GET | `/app/label/{label_id}/acl` | `label_acl` | Proprietario o ACL etichetta, gestione riservata | A S C D · label
POST | `/app/label/{label_id}/acl/assign` | `safe_label_assign` | Proprietario o ACL etichetta, gestione riservata | A D · manage
POST | `/app/label/{label_id}/acl/clear` | `safe_label_clear` | Proprietario o ACL etichetta, gestione riservata | A D · manage
GET | `/app/label/{label_id}/compliance` | `label_compliance_page` | Proprietario o ACL etichetta, gestione riservata | A S C D · label
GET | `/app/label/{label_id}/history` | `label_history_page` | Proprietario o ACL etichetta, gestione riservata | A S C D · label
GET | `/app/label/{label_id}/image` | `label_image_page` | Proprietario o ACL etichetta, gestione riservata | A S C D · label
POST | `/app/label/{label_id}/image` | `label_image_upload` | Proprietario o ACL etichetta, gestione riservata | A C D · media
POST | `/app/label/{label_id}/management/set` | `safe_label_management_set` | Ruolo e proprietario, redirect invite prima del controllo | A D · manage
POST | `/app/label/{label_id}/rollback/{history_id}` | `label_rollback` | Proprietario o ACL etichetta, gestione riservata | A C D · rollback
GET | `/app/labels/export-zip` | `labels_export_zip` | Filtro cantine consentite e ACL etichette | A C D · search
GET | `/app/labels/printpack.pdf` | `printpack_pdf` | Filtro per cantine autorizzate, filtro estraneo ignorato | A C D · search
GET | `/app/labels/search` | `labels_search` | Filtro per cantine autorizzate, cantina estranea o non attiva rifiutata con 403 | A S C D · search
GET | `/app/link` | `link_list` | Account del modulo, risorsa o delega per utente | A B S C D U · role
POST | `/app/link/accept` | `link_accept_post` | Account del modulo, risorsa o delega per utente | A B S C D U · role
GET | `/app/link/new` | `link_new_get` | Account del modulo, risorsa o delega per utente | A B S C D U · role
POST | `/app/link/new` | `link_new_post` | Account del modulo, risorsa o delega per utente | A B S C D U · role
GET | `/app/link/{qr_id}` | `link_detail` | Account del modulo, risorsa o delega per utente | A D · link
POST | `/app/link/{qr_id}/content` | `link_content_post` | Account del modulo, risorsa o delega per utente | A D · link
GET | `/app/link/{qr_id}/preview` | `link_minipage_preview` | Account del modulo, risorsa o delega per utente | A D · link
GET | `/app/link/{qr_id}/preview.pdf` | `link_pdf_preview` | Account del modulo, risorsa o delega per utente | A D · link
GET | `/app/link/{qr_id}/preview/gallery` | `link_gallery_preview` | Account del modulo, risorsa o delega per utente | A D · link
GET | `/app/link/{qr_id}/preview/gallery/{name}` | `link_gallery_preview_image` | Account del modulo, risorsa o delega per utente | A D · link
GET | `/app/link/{qr_id}/preview/logo` | `link_minipage_preview_logo` | Account del modulo, risorsa o delega per utente | A D · link
GET | `/app/link/{qr_id}/qr.{fmt}` | `link_qr_file` | Account del modulo, risorsa o delega per utente | A D · link
POST | `/app/link/{qr_id}/stats` | `link_stats_post` | Account del modulo, risorsa o delega per utente | A D · link
POST | `/app/link/{qr_id}/status` | `link_status_post` | Account del modulo, risorsa o delega per utente | A D · link
GET | `/app/link/{qr_id}/wifi-qr.png` | `link_wifi_qr` | Account del modulo, risorsa o delega per utente | A D · link
GET | `/app/marketing/{slug}` | `edit` | Account del modulo, risorsa o delega per utente | A · campaign
POST | `/app/marketing/{slug}` | `save` | Account del modulo, risorsa o delega per utente | A · campaign
GET | `/app/marketing/{slug}/qr.{kind}` | `qr` | Account del modulo, risorsa o delega per utente | A · campaign
GET | `/app/marketing/{slug}/stats` | `stats` | Account del modulo, risorsa o delega per utente | A · campaign
POST | `/app/marketing/{slug}/status` | `toggle` | Account del modulo, risorsa o delega per utente | A · campaign
POST | `/app/menu/new` | `new_post` | Account del modulo, risorsa o delega per utente | A B S C D U · role
GET | `/app/menu/{draft_id}` | `edit_get` | Account del modulo, risorsa o delega per utente | A · draft
POST | `/app/menu/{draft_id}` | `edit_post` | Account del modulo, risorsa o delega per utente | A · draft
GET | `/app/menu/{draft_id}/preview` | `preview_get` | Account del modulo, risorsa o delega per utente | A · draft
POST | `/app/menu/{draft_id}/publish` | `_publish_and_reopen` | Account del modulo, risorsa o delega per utente | A · draft
GET | `/app/menu/{draft_id}/qr.{fmt}` | `menu_qr_file` | Account del modulo, risorsa o delega per utente | A · draft
GET | `/app/modules/wine/activate` | `wine_activate_get` | Proprietario o ACL vino, azioni gestionali limitate per ruolo | A B S C D U · role
POST | `/app/modules/wine/activate` | `wine_activate_post` | Proprietario o ACL vino, azioni gestionali limitate per ruolo | A B S C D U · role
GET | `/app/new-external` | `new_external_get` | Sessione o contesto account, filtro per utente | A B S C D · role
POST | `/app/new-external/create` | `new_external_create` | Sessione o contesto account, filtro per utente | A B S C D · role
GET | `/app/new-label` | `new_label_get` | Cantina del vino nella lista autorizzata; studio: assegnazione edit se il vino ha etichette | A C D · select
POST | `/app/new-label/create` | `new_label_create` | SEC-001 · create, proprietà assente; studio: assegnazione edit se il vino ha etichette | A S D · create
GET | `/app/new-wine` | `new_wine_get` | Lista cantine consentite, selezione master solo visiva | A S C D · view
POST | `/app/new-wine` | `new_wine_post` | SEC-001 · create, proprietà assente | A S D · create
GET | `/app/new-wine-master` | `new_wine_master_get` | Lista cantine consentite, selezione master solo visiva | A S C D · view
POST | `/app/new-wine-master` | `new_wine_master_post` | SEC-001 · create, proprietà assente | A S D · create
GET | `/app/piani` | `catalog` | Sessione o contesto account, filtro per utente | A B S C D U · role
POST | `/app/piani` | `activate` | Sessione o contesto account, filtro per utente | A B S C D U · role
GET | `/app/print/send` | `send_form` | Unpacking errato del gate, ACL slug solo POST | A D · mail
POST | `/app/print/send` | `send_post` | Unpacking errato del gate, ACL slug solo POST | A D · mail
POST | `/app/quiz/new` | `new_post` | Account del modulo, risorsa o delega per utente | A B S C D U · role
GET | `/app/quiz/{draft_id}` | `edit_get` | Account del modulo, risorsa o delega per utente | A · draft
POST | `/app/quiz/{draft_id}` | `edit_post` | Account del modulo, risorsa o delega per utente | A · draft
GET | `/app/quiz/{draft_id}/preview` | `preview_get` | Account del modulo, risorsa o delega per utente | A · draft
POST | `/app/quiz/{draft_id}/preview` | `score_preview` | Account del modulo, risorsa o delega per utente | A · draft
POST | `/app/quiz/{draft_id}/publish` | `publish_and_reopen` | Account del modulo, risorsa o delega per utente | A · draft
GET | `/app/quiz/{draft_id}/qr.{fmt}` | `quiz_qr_file` | Account del modulo, risorsa o delega per utente | A · draft
POST | `/app/set-winery` | `set_winery` | Sessione o contesto account, filtro per utente | A S C D · select
GET | `/app/settings/studios` | `studios_settings_redirect` | Redirect verso impostazioni | Tutti · 303
POST | `/app/settings/studios/invite` | `secure_create_studio_invite` | Invito per token o soggetto collegato, gestione del mittente | A B · account
POST | `/app/settings/studios/invites/{token_hash}/resend` | `secure_resend_studio_invite` | Invito per token o soggetto collegato, gestione del mittente | A · invite
POST | `/app/settings/studios/invites/{token_hash}/revoke` | `secure_revoke_studio_invite` | Invito per token o soggetto collegato, gestione del mittente | A · invite
POST | `/app/settings/studios/revoke` | `safe_studio_revoke` | Invito per token o soggetto collegato, gestione del mittente | A D · manage
POST | `/app/settings/studios/set` | `safe_studio_permissions` | Invito per token o soggetto collegato, gestione del mittente | A D · manage
GET | `/app/start` | `start` | Sessione o contesto account, filtro per utente | A B S C D U · role
POST | `/app/start/select` | `select_mode` | Sessione o contesto account, filtro per utente | A B S C D U · role
POST | `/app/warehouse/new` | `new_post` | Account del modulo, risorsa o delega per utente | A B S C D U · role
GET | `/app/warehouse/qr/{slug}` | `open_internal_qr` | Account del modulo, risorsa o delega per utente | A · draft
GET | `/app/warehouse/{draft_id}` | `edit_get` | Account del modulo, risorsa o delega per utente | A · draft
POST | `/app/warehouse/{draft_id}` | `edit_post` | Account del modulo, risorsa o delega per utente | A · draft
POST | `/app/warehouse/{draft_id}/prepare` | `prepare_internal_qr` | Account del modulo, risorsa o delega per utente | A · draft
GET | `/app/warehouse/{draft_id}/preview` | `preview_get` | Account del modulo, risorsa o delega per utente | A · draft
GET | `/app/warehouse/{draft_id}/qr.{fmt}` | `warehouse_qr_file` | Account del modulo, risorsa o delega per utente | A · draft
GET | `/app/warehouse/{draft_id}/stock` | `ledger` | Account del modulo, risorsa o delega per utente | A · draft
POST | `/app/warehouse/{draft_id}/stock` | `movement` | Account del modulo, risorsa o delega per utente | A · draft
GET | `/app/wine-formats` | `formats` | SEC-001 · create sul winery_id, proprietà assente (GS1) | A S D · create
POST | `/app/wine-formats` | `save` | SEC-001 · create sul winery_id, proprietà assente (GS1) | A S D · create
POST | `/app/wine-formats/import` | `import_preview` | SEC-001 · create sul winery_id, proprietà assente (GS1) | A S D · create
POST | `/app/wine-formats/import/confirm` | `import_confirm` | SEC-001 · create sul winery_id, proprietà assente (GS1) | A S D · create
GET | `/app/wine-formats/template` | `download_template` | SEC-001 · create sul winery_id, proprietà assente (GS1) | A S D · create
GET | `/app/wine/{wine_id}` | `wine_hub` | Proprietario o ACL vino, redirect tab prima del controllo | A S C D · hub
GET | `/app/wine/{wine_id}/access-center` | `wine_access_center` | Proprietario o ACL vino, azioni gestionali limitate per ruolo | A S C D · wine
GET | `/app/wine/{wine_id}/complete` | `complete` | Proprietario o ACL vino, azioni gestionali limitate per ruolo | A S C D · wine
GET | `/app/wine/{wine_id}/compliance` | `guided_compliance_get → compliance_get` | SEC-001 · view, proprietà assente | A S C D · assigned-view
GET | `/app/wine/{wine_id}/compliance-advisor` | `compliance_advisor_page` | Proprietario o ACL vino, azioni gestionali limitate per ruolo | A S C D · wine
GET | `/app/wine/{wine_id}/compliance-replays` | `compliance_replay_history` | ACL vino del replay, confronto su entrambi | A S C D · wine
POST | `/app/wine/{wine_id}/compliance-replays` | `create_compliance_replay_from_page` | ACL vino del replay, confronto su entrambi | A S C D · wine
GET | `/app/wine/{wine_id}/compliance-report` | `compliance_report` | Proprietario o ACL vino, azioni gestionali limitate per ruolo | A S C D · wine
POST | `/app/wine/{wine_id}/compliance/add-allergen` | `add_allergen` | SEC-001 · edit, proprietà assente | A C D · assigned-edit
POST | `/app/wine/{wine_id}/compliance/add-ingredient` | `add_ingredient` | SEC-001 · edit, proprietà assente | A C D · assigned-edit
POST | `/app/wine/{wine_id}/compliance/move-ingredient` | `move_ingredient` | Nuova dopo la base · edit | A C D · assigned-edit
POST | `/app/wine/{wine_id}/compliance/remove-allergen` | `remove_allergen` | Nuova dopo la base · edit | A C D · assigned-edit
POST | `/app/wine/{wine_id}/compliance/remove-ingredient` | `remove_ingredient` | Nuova dopo la base · edit | A C D · assigned-edit
POST | `/app/wine/{wine_id}/compliance/save` | `validated_compliance_save` | SEC-001 · edit, proprietà assente | A C D · assigned-edit
GET | `/app/wine/{wine_id}/export` | `export_page` | Accesso export o lettura del lotto, contesto amministrativo | A C D · export
GET | `/app/wine/{wine_id}/export/file` | `export_file` | Accesso export o lettura del lotto, contesto amministrativo | A C D · export
GET | `/app/wine/{wine_id}/export/preview.png` | `export_preview_png` | Accesso export o lettura del lotto, contesto amministrativo | A C D · export
POST | `/app/wine/{wine_id}/export/send` | `export_send` | Accesso export o lettura del lotto, contesto amministrativo | A D · send
GET | `/app/wine/{wine_id}/export/zip` | `export_zip` | Accesso export o lettura del lotto, contesto amministrativo | A C D · export
GET | `/app/wine/{wine_id}/images` | `images_page` | SEC-001 · view, proprietà assente | A S C D · assigned-view
POST | `/app/wine/{wine_id}/images/delete` | `images_delete` | SEC-001 · edit, proprietà assente | A C D · assigned-edit
POST | `/app/wine/{wine_id}/images/upload` | `images_upload` | SEC-001 · edit, proprietà assente | A C D · assigned-edit
POST | `/app/wine/{wine_id}/management/set` | `wine_management_set` | Proprietario o ACL vino, azioni gestionali limitate per ruolo | A D · manage
GET | `/app/wine/{wine_id}/preview` | `preview_wine` | Proprietario o permesso anteprima | A S C D · preview
POST | `/app/wine/{wine_id}/publish` | `secure_publish_wine` | Proprietario o ACL vino, azioni gestionali limitate per ruolo | A D · publish
POST | `/app/wine/{wine_id}/request-publish-override` | `secure_request_publish_override` | Proprietario o ACL vino, azioni gestionali limitate per ruolo | A · override
GET | `/app/wine/{wine_id}/retro` | `lot_preview` | Accesso export o lettura del lotto, contesto amministrativo | A C D · export
GET | `/app/wine/{wine_id}/retro/anteprima.svg` | `lot_artwork` | Accesso export o lettura del lotto, contesto amministrativo | A C D · export
GET | `/app/wine/{wine_id}/retro/bozza.pdf` | `lot_pdf` | Accesso export o lettura del lotto, contesto amministrativo | A C D · export
GET | `/app/wine/{wine_id}/review` | `review` | Proprietario o ACL vino, azioni gestionali limitate per ruolo | A S C D · wine
GET | `/app/wine/{wine_id}/stampa` | `print_setup` | Accesso export o lettura del lotto, contesto amministrativo | A C D · export
POST | `/app/wine/{wine_id}/stampa/controlla` | `check_proof` | Accesso export o lettura del lotto, contesto amministrativo | A C D · export
GET | `/app/wine/{wine_id}/stampa/file` | `print_file` | Accesso export o lettura del lotto, contesto amministrativo | A C D · export
POST | `/app/wine/{wine_id}/stampa/profilo` | `save_profile` | Accesso export o lettura del lotto, contesto amministrativo | A · profile
POST | `/app/wine/{wine_id}/unpublish` | `secure_unpublish_wine` | Proprietario o ACL vino, azioni gestionali limitate per ruolo | A D · manage
GET | `/app/winery/logo` | `winery_logo_page` | Sessione o contesto account, filtro per utente | A B D · account
POST | `/app/winery/logo` | `winery_logo_upload` | Sessione o contesto account, filtro per utente | A B D · account
GET | `/app/winery/settings` | `winery_settings_page` | Sessione o contesto account, filtro per utente | A B D · account
POST | `/app/winery/settings/fiscal` | `winery_fiscal_settings_save` | Sessione o contesto account, filtro per utente | A B · account
GET | `/c/{slug}` | `public_card` | Pubblica o catalogo, nessun vincolo di proprietà cantina | Tutti · 404
GET | `/c/{slug}/contact.vcf` | `public_vcf` | Pubblica o catalogo, nessun vincolo di proprietà cantina | Tutti · 404
GET | `/c/{slug}/social/{stamp}.png` | `og_image` | Pubblica o catalogo, nessun vincolo di proprietà cantina | Tutti · 404
GET | `/d/{slug}` | `link_public` | Pubblica o catalogo, nessun vincolo di proprietà cantina | Tutti · 404
GET | `/d/{slug}/a/{name}` | `link_asset` | Pubblica o catalogo, nessun vincolo di proprietà cantina | Tutti · 404
GET | `/d/{slug}/logo` | `link_logo` | Pubblica o catalogo, nessun vincolo di proprietà cantina | Tutti · 404
GET | `/e/{slug}` | `public_label` | Pubblica o catalogo, nessun vincolo di proprietà cantina | Tutti · 301
GET | `/forgot-password` | `forgot_password_get_forgot_password_get` | Flusso account o token monouso | Tutti · 200
POST | `/forgot-password` | `forgot_password_post_forgot_password_post` | Flusso account o token monouso | Tutti · 200
GET | `/guide/retroetichetta` | `guide_preview` | Accesso export o lettura del lotto, contesto amministrativo | Tutti · 200
GET | `/guide/retroetichetta/anteprima.svg` | `guide_artwork` | Accesso export o lettura del lotto, contesto amministrativo | Tutti · 200
GET | `/login` | `login_get` | Pubblica o catalogo, nessun vincolo di proprietà cantina | Tutti · 200
POST | `/login` | `login_post` | Pubblica o catalogo, nessun vincolo di proprietà cantina | Tutti · 200
POST | `/logout` | `logout` | Chiude solo la sessione di chi invia il modulo | Tutti · 303
GET | `/m/{slug}` | `public` | Pubblica o catalogo, nessun vincolo di proprietà cantina | Tutti · 404
GET | `/paypal/cancel` | `paypal_cancel` | Firma e filtro per utente dell’ordine | A · cancel
GET | `/paypal/return` | `paypal_return` | Ordine dell’utente | A · order
POST | `/paypal/start` | `paypal_start` | Firma webhook o checkout associato alla sessione | A B S C D U · role
POST | `/paypal/webhook` | `paypal_webhook` | Verifica webhook indipendente dalla sessione | Tutti · 400
GET | `/preview/{slug}` | `preview_label` | Proprietario o permesso anteprima | A S C D · preview
GET | `/prova-ai/{key}/{slug}` | `resolve_prova_ai__key___slug__get` | Prova privata del titolare del progetto | A · trial
GET | `/q/{slug}` | `resolve_quiz_qr` | Pubblica o catalogo, nessun vincolo di proprietà cantina | Tutti · 404
POST | `/q/{slug}` | `answer_quiz_qr` | Pubblica o catalogo, nessun vincolo di proprietà cantina | Tutti · 404
GET | `/r/{slug}` | `printed_path` | Pubblica o catalogo, nessun vincolo di proprietà cantina | Tutti · 404
GET | `/register-business` | `register_business_get_register_business_get` | Pubblica o catalogo, nessun vincolo di proprietà cantina | Tutti · 200
POST | `/register-business` | `register_business_post_register_business_post` | Pubblica o catalogo, nessun vincolo di proprietà cantina | Tutti · 303
GET | `/register-interest` | `register_interest_register_interest_get` | Pubblica o catalogo, nessun vincolo di proprietà cantina | Tutti · 200
GET | `/register-studio` | `register_studio_get_register_studio_get` | Pubblica o catalogo, nessun vincolo di proprietà cantina | Tutti · 200
POST | `/register-studio` | `register_studio_post_register_studio_post` | Pubblica o catalogo, nessun vincolo di proprietà cantina | Tutti · 303
GET | `/register-winery` | `register_winery_get_register_winery_get` | Pubblica o catalogo, nessun vincolo di proprietà cantina | Tutti · 200
POST | `/register-winery` | `register_winery_post_register_winery_post` | Pubblica o catalogo, nessun vincolo di proprietà cantina | Tutti · 303
GET | `/reset-password` | `reset_password_get_reset_password_get` | Flusso account o token monouso | Tutti · 200
POST | `/reset-password` | `reset_password_post_reset_password_post` | Flusso account o token monouso | Tutti · 200
GET | `/segnala/{slug}` | `report_get` | Pubblica o catalogo, nessun vincolo di proprietà cantina | Tutti · 200
POST | `/segnala/{slug}` | `report_post` | Pubblica o catalogo, nessun vincolo di proprietà cantina | Tutti · 200
GET | `/studio` | `studio_dashboard` | Contesto studio e collegamento cliente | S C D · role
GET | `/studio/commissions` | `studio_commissions` | Contesto studio e collegamento cliente | S C · role
POST | `/studio/invite` | `studio_invite` | Invito per token o soggetto collegato, gestione del mittente | S C D · role
POST | `/studio/request-payout` | `request_payout` | Contesto studio e collegamento cliente | S C · role
GET | `/studio/settings` | `studio_settings_profile` | Contesto studio e collegamento cliente | S C D · role
GET | `/studio/winery/{winery_id}` | `studio_winery` | Contesto studio e collegamento cliente | S C D · client
POST | `/studio/winery/{winery_id}/recommended-pack` | `studio_winery_recommended_pack` | Contesto studio e collegamento cliente | S C · recommend
GET | `/support` | `support` | Pubblica o catalogo, nessun vincolo di proprietà cantina | Tutti · 200
GET | `/uploads/{path}` | `uploads_get` | Accesso statico senza ACL anche alle bozze. Verifica SEC-001 su wine_assets e labels | A S C D · upload
HEAD | `/uploads/{path}` | `uploads_head` | Accesso statico senza ACL anche alle bozze. Verifica SEC-001 su wine_assets e labels | A S C D · upload
GET | `/verify-email-required` | `verification_required_page_verify_email_required_get` | Flusso account o token monouso | A B S C D U · session
GET | `/verify-email/{token}` | `verify_email_page_verify_email__token__get` | Flusso account o token monouso | Tutti · 404
GET | `/{legacy_slug}` | `legacy_page__legacy_slug__get` | Pubblica o catalogo, nessun vincolo di proprietà cantina | Tutti · 404
GET | `/{legacy_slug}/` | `legacy_page__legacy_slug___get` | Pubblica o catalogo, nessun vincolo di proprietà cantina | Tutti · 404
