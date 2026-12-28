# SEC-001 · Inventario prima della correzione

Base 65b989e. Una riga per metodo e percorso FastAPI, comprese le opzioni AI, piani, GS1 e retro. Inclusi per prudenza tutti i POST e i GET parametrizzati, anche filtri e moduli senza ID. I form letti a runtime sono identificati dal gestore. Le registrazioni duplicate sono accorpate. La classificazione descrive il controllo previsto o osservato nel codice, non certifica il collaudo. Le risorse pubbliche, i token e i ruoli riservati hanno regole proprie.

La colonna test indica la copertura mirata della PR. **5 ruoli** verifica il controllo di accesso per A, B, studio, collaboratore e admin. Le richieste autorizzate si fermano dopo il controllo, eccetto la cancellazione immagine provata anche su file e DB. **B** verifica il rifiuto per un secondo account o una firma non valida. **—** indica assenza di prova mirata in questa matrice. I percorsi pubblici e amministrativi non seguono la stessa matrice di autorizzazione.

Metodo | Percorso | Gestore | Controllo iniziale | Test SEC-001
---|---|---|---|---
GET | `/01/{gtin}/10/{lot}` | `resolve` | Pubblica o catalogo, nessun vincolo di proprietà cantina | —
GET | `/a/{slug}` | `resolve_event_qr` | Pubblica o catalogo, nessun vincolo di proprietà cantina | —
POST | `/a/{slug}/confirm` | `attend` | Pubblica o catalogo, nessun vincolo di proprietà cantina | —
GET | `/admin` | `admin_home` | Ruolo admin, nessuna delega cantina | —
GET | `/admin/abuse-reports` | `admin_reports` | Ruolo admin, nessuna delega cantina | —
POST | `/admin/abuse-reports/{report_id}/handled` | `admin_handle` | Ruolo admin, nessuna delega cantina | —
POST | `/admin/compliance/ai-review/{record_id}` | `review_ai_output` | Ruolo admin, nessuna delega cantina | —
POST | `/admin/compliance/ai-systems` | `save_ai_system` | Ruolo admin, nessuna delega cantina | —
GET | `/admin/credits` | `admin_credits_page` | Ruolo admin, nessuna delega cantina | —
POST | `/admin/credits/load` | `admin_credits_load` | Ruolo admin, nessuna delega cantina | —
GET | `/admin/customer/{winery_id}` | `admin_customer` | Ruolo admin, nessuna delega cantina | —
GET | `/admin/invoices` | `invoice_handoff_page` | Ruolo admin, nessuna delega cantina | —
GET | `/admin/invoices/{order_id}/easyfatt.DefXml` | `download_easyfatt` | Ruolo admin, nessuna delega cantina | —
POST | `/admin/invoices/{order_id}/reconcile` | `reconcile_delivery` | Ruolo admin, nessuna delega cantina | —
POST | `/admin/invoices/{order_id}/send` | `resend_invoice_handoff` | Ruolo admin, nessuna delega cantina | —
GET | `/admin/legacy` | `admin_legacy_pages` | Ruolo admin, nessuna delega cantina | —
GET | `/admin/modules` | `modules_page` | Ruolo admin, nessuna delega cantina | —
POST | `/admin/modules/{key}` | `toggle_module` | Ruolo admin, nessuna delega cantina | —
GET | `/admin/override-requests` | `override_requests_page` | Ruolo admin, nessuna delega cantina | —
POST | `/admin/override-requests/{request_id}/mark-reviewed` | `mark_reviewed` | Ruolo admin, nessuna delega cantina | —
POST | `/admin/override-requests/{request_id}/reject` | `reject_request` | Ruolo admin, nessuna delega cantina | —
GET | `/admin/payouts` | `admin_payouts` | Ruolo admin, nessuna delega cantina | —
POST | `/admin/payouts/{payout_id}/mark-paid` | `admin_mark_paid` | Ruolo admin, nessuna delega cantina | —
POST | `/admin/payouts/{payout_id}/reject` | `admin_reject` | Ruolo admin, nessuna delega cantina | —
GET | `/admin/paypal-webhooks` | `paypal_webhooks_page` | Ruolo admin, nessuna delega cantina | —
POST | `/admin/paypal-webhooks/{event_id}/review` | `review_paypal_webhook` | Ruolo admin, nessuna delega cantina | —
POST | `/admin/set-winery` | `admin_set_winery` | Ruolo admin, nessuna delega cantina | —
GET | `/ai-demo/{key}` | `demo_ai_demo__key__get` | Pubblica o catalogo, nessun vincolo di proprietà cantina | —
POST | `/api/admin/compliance/ai-usage` | `register_ai_usage` | Ruolo admin, nessuna delega cantina | —
GET | `/api/admin/compliance/incidents` | `list_incidents` | Ruolo admin, nessuna delega cantina | —
POST | `/api/admin/compliance/incidents` | `create_incident` | Ruolo admin, nessuna delega cantina | —
POST | `/api/admin/compliance/incidents/{incident_id}/status` | `update_incident` | Ruolo admin, nessuna delega cantina | —
GET | `/api/admin/compliance/legal-acceptances` | `list_legal_acceptances` | Ruolo admin, nessuna delega cantina | —
GET | `/api/admin/privacy-requests` | `admin_privacy_requests` | Ruolo admin, nessuna delega cantina | —
POST | `/api/admin/privacy-requests/{request_id}/status` | `update_privacy_request` | Ruolo admin, nessuna delega cantina | —
GET | `/api/compliance-replays/compare/{left_replay_id}/{right_replay_id}` | `compliance_replay_compare` | ACL vino del replay, confronto su entrambi | B
GET | `/api/compliance-replays/{replay_id}` | `compliance_replay_detail` | ACL vino del replay, confronto su entrambi | B
GET | `/api/compliance-replays/{replay_id}/download` | `compliance_replay_download` | ACL vino del replay, confronto su entrambi | B
GET | `/api/compliance-replays/{replay_id}/verify` | `compliance_replay_verify` | ACL vino del replay, confronto su entrambi | B
GET | `/api/compliance/wine-knowledge` | `wine_knowledge_search` | Catalogo comune per ruoli autenticati | —
GET | `/api/compliance/wine-knowledge/{knowledge_id}` | `wine_knowledge_entry` | Catalogo comune per ruoli autenticati | —
POST | `/api/me/email-verification/resend` | `resend_verification` | Sessione o contesto account, filtro per utente | —
POST | `/api/me/legal-acceptances` | `accept_legal_document` | Sessione o contesto account, filtro per utente | —
POST | `/api/me/privacy-requests` | `create_privacy_request` | Sessione o contesto account, filtro per utente | —
GET | `/api/wines/{wine_id}/access` | `wine_access` | Proprietario o ACL vino, azioni gestionali limitate per ruolo | B
GET | `/api/wines/{wine_id}/compliance-advice` | `compliance_advice` | Proprietario o ACL vino, azioni gestionali limitate per ruolo | B
GET | `/api/wines/{wine_id}/compliance-replays` | `compliance_replay_list` | ACL vino del replay, confronto su entrambi | B
POST | `/api/wines/{wine_id}/compliance-replays` | `create_compliance_replay` | ACL vino del replay, confronto su entrambi | B
GET | `/api/wines/{wine_id}/compliance-report` | `compliance_report` | Proprietario o ACL vino, azioni gestionali limitate per ruolo | B
GET | `/app/ai/media/{digest}` | `media` | Account del modulo, risorsa o delega per utente | B
GET | `/app/ai/{key}` | `studio` | Account del modulo, risorsa o delega per utente | —
POST | `/app/ai/{key}/generate` | `generate` | Account del modulo, risorsa o delega per utente | —
POST | `/app/ai/{key}/grafica` | `bind` | Account del modulo, risorsa o delega per utente | —
GET | `/app/ai/{key}/prova` | `wizard` | Account del modulo, risorsa o delega per utente | —
POST | `/app/ai/{key}/prova` | `customize` | Account del modulo, risorsa o delega per utente | —
POST | `/app/ai/{key}/prova/conferma` | `confirm` | Account del modulo, risorsa o delega per utente | —
GET | `/app/ai/{key}/prova/qr` | `show` | Account del modulo, risorsa o delega per utente | —
POST | `/app/ai/{key}/prova/stop` | `stop` | Account del modulo, risorsa o delega per utente | —
POST | `/app/ai/{key}/review` | `review` | Account del modulo, risorsa o delega per utente | —
GET | `/app/billing` | `billing` | Sessione o contesto account, filtro per utente | —
GET | `/app/billing-profile` | `billing_profile_get` | Sessione o contesto account, filtro per utente | —
POST | `/app/billing-profile` | `billing_profile_post` | Sessione o contesto account, filtro per utente | —
POST | `/app/billing/request-plan` | `request_plan` | Sessione o contesto account, filtro per utente | —
GET | `/app/bulk/clone` | `bulk_clone_form` | GET precompila senza verifica, POST proprietario o ACL e create | B
POST | `/app/bulk/clone` | `bulk_clone_post` | GET precompila senza verifica, POST proprietario o ACL e create | B
POST | `/app/business-cards/social/trial/start` | `start_trial` | Account del modulo, risorsa o delega per utente | —
GET | `/app/business-cards/{slug}` | `edit` | Account del modulo, risorsa o delega per utente | B
POST | `/app/business-cards/{slug}` | `save` | Account del modulo, risorsa o delega per utente | B
GET | `/app/business-cards/{slug}/colleague` | `colleague` | Account del modulo, risorsa o delega per utente | B
POST | `/app/business-cards/{slug}/delegate` | `delegate` | Account del modulo, risorsa o delega per utente | B
GET | `/app/business-cards/{slug}/preview` | `preview` | Account del modulo, risorsa o delega per utente | B
GET | `/app/business-cards/{slug}/preview.vcf` | `preview_vcf` | Account del modulo, risorsa o delega per utente | B
GET | `/app/business-cards/{slug}/qr.{kind}` | `qr_export` | Account del modulo, risorsa o delega per utente | B
GET | `/app/business-cards/{slug}/social` | `dashboard` | Account del modulo, risorsa o delega per utente | B
GET | `/app/business-cards/{slug}/social/{style}/{file}` | `download` | Account del modulo, risorsa o delega per utente | B
GET | `/app/business-cards/{slug}/stampa.pdf` | `print_card` | Account del modulo, risorsa o delega per utente | B
POST | `/app/clear-winery` | `clear_winery` | Sessione o contesto account, filtro per utente | —
GET | `/app/compliance-replays/{replay_id}` | `compliance_replay_detail_page` | ACL vino del replay, confronto su entrambi | B
GET | `/app/dashboard` | `dashboard` | Sessione o contesto account, filtro per utente | —
POST | `/app/events/new` | `new_post` | Account del modulo, risorsa o delega per utente | —
GET | `/app/events/{draft_id}` | `edit_get` | Account del modulo, risorsa o delega per utente | B
POST | `/app/events/{draft_id}` | `edit_post` | Account del modulo, risorsa o delega per utente | B
GET | `/app/events/{draft_id}/invites` | `invites` | Account del modulo, risorsa o delega per utente | B
POST | `/app/events/{draft_id}/invites` | `issue` | Account del modulo, risorsa o delega per utente | B
GET | `/app/events/{draft_id}/preview` | `preview_get` | Account del modulo, risorsa o delega per utente | B
POST | `/app/events/{draft_id}/publish` | `publish_and_reopen` | Account del modulo, risorsa o delega per utente | B
GET | `/app/events/{draft_id}/qr.{fmt}` | `event_qr_file` | Account del modulo, risorsa o delega per utente | B
GET | `/app/export/{wine_id}` | `export_compat` | Solo ruolo winery, delega al download dopo redirect | B
GET | `/app/external/{qr_id}` | `external_detail` | qr_items.owner_user_id o admin | B
GET | `/app/external/{qr_id}/qr.{fmt}` | `external_qr_file` | qr_items.owner_user_id o admin | B
POST | `/app/external/{qr_id}/target` | `external_update_target` | qr_items.owner_user_id o admin | B
GET | `/app/invitations` | `invitation_center` | Invito per token o soggetto collegato, gestione del mittente | —
POST | `/app/invitations` | `create` | Proprietario, vino ed etichetta vincolati alla cantina | B
POST | `/app/invitations/{invite_id}/access/revoke` | `revoke_access` | invites.inviter_user_id confrontato con utente attivo | B
POST | `/app/invitations/{invite_id}/resend` | `resend` | invites.inviter_user_id confrontato con utente attivo | B
POST | `/app/invitations/{invite_id}/revoke` | `revoke` | invites.inviter_user_id confrontato con utente attivo | B
POST | `/app/invite/decide` | `invitation_decide` | Invito per token o soggetto collegato, gestione del mittente | —
GET | `/app/invite/studio/accept/{token}` | `invitation_landing` | Invito per token o soggetto collegato, gestione del mittente | —
POST | `/app/invite/studio/accept/{token}` | `invitation_accept` | Invito per token o soggetto collegato, gestione del mittente | —
GET | `/app/invite/{invite_type}/accept/{token}` | `typed_invitation_landing` | Invito per token o soggetto collegato, gestione del mittente | —
GET | `/app/label/{label_id}` | `label_hub` | Proprietario o ACL etichetta, gestione riservata | B
GET | `/app/label/{label_id}/acl` | `label_acl` | Proprietario o ACL etichetta, gestione riservata | B
POST | `/app/label/{label_id}/acl/assign` | `safe_label_assign` | Proprietario o ACL etichetta, gestione riservata | B
POST | `/app/label/{label_id}/acl/clear` | `safe_label_clear` | Proprietario o ACL etichetta, gestione riservata | B
GET | `/app/label/{label_id}/compliance` | `label_compliance_page` | Proprietario o ACL etichetta, gestione riservata | B
GET | `/app/label/{label_id}/history` | `label_history_page` | Proprietario o ACL etichetta, gestione riservata | B
GET | `/app/label/{label_id}/image` | `label_image_page` | Proprietario o ACL etichetta, gestione riservata | B
POST | `/app/label/{label_id}/image` | `label_image_upload` | Proprietario o ACL etichetta, gestione riservata | B
POST | `/app/label/{label_id}/management/set` | `safe_label_management_set` | Ruolo e proprietario, redirect invite prima del controllo | B
GET | `/app/label/{label_id}/rollback/{history_id}` | `label_rollback` | Proprietario o ACL etichetta, gestione riservata | B
GET | `/app/labels/export-zip` | `labels_export_zip` | Filtro cantine consentite e ACL etichette | B
GET | `/app/labels/printpack.pdf` | `printpack_pdf` | Filtro per cantine autorizzate, filtro estraneo ignorato | B
GET | `/app/labels/search` | `labels_search` | Filtro per cantine autorizzate, filtro estraneo ignorato | B
GET | `/app/link` | `link_list` | Account del modulo, risorsa o delega per utente | —
POST | `/app/link/accept` | `link_accept_post` | Account del modulo, risorsa o delega per utente | —
GET | `/app/link/new` | `link_new_get` | Account del modulo, risorsa o delega per utente | —
POST | `/app/link/new` | `link_new_post` | Account del modulo, risorsa o delega per utente | —
GET | `/app/link/{qr_id}` | `link_detail` | Account del modulo, risorsa o delega per utente | B
POST | `/app/link/{qr_id}/content` | `link_content_post` | Account del modulo, risorsa o delega per utente | B
GET | `/app/link/{qr_id}/preview` | `link_minipage_preview` | Account del modulo, risorsa o delega per utente | B
GET | `/app/link/{qr_id}/preview.pdf` | `link_pdf_preview` | Account del modulo, risorsa o delega per utente | B
GET | `/app/link/{qr_id}/preview/gallery` | `link_gallery_preview` | Account del modulo, risorsa o delega per utente | B
GET | `/app/link/{qr_id}/preview/gallery/{name}` | `link_gallery_preview_image` | Account del modulo, risorsa o delega per utente | B
GET | `/app/link/{qr_id}/preview/logo` | `link_minipage_preview_logo` | Account del modulo, risorsa o delega per utente | B
GET | `/app/link/{qr_id}/qr.{fmt}` | `link_qr_file` | Account del modulo, risorsa o delega per utente | B
POST | `/app/link/{qr_id}/stats` | `link_stats_post` | Account del modulo, risorsa o delega per utente | B
POST | `/app/link/{qr_id}/status` | `link_status_post` | Account del modulo, risorsa o delega per utente | B
GET | `/app/link/{qr_id}/wifi-qr.png` | `link_wifi_qr` | Account del modulo, risorsa o delega per utente | B
GET | `/app/marketing/{slug}` | `edit` | Account del modulo, risorsa o delega per utente | B
POST | `/app/marketing/{slug}` | `save` | Account del modulo, risorsa o delega per utente | B
GET | `/app/marketing/{slug}/qr.{kind}` | `qr` | Account del modulo, risorsa o delega per utente | B
GET | `/app/marketing/{slug}/stats` | `stats` | Account del modulo, risorsa o delega per utente | B
POST | `/app/marketing/{slug}/status` | `toggle` | Account del modulo, risorsa o delega per utente | B
POST | `/app/menu/new` | `new_post` | Account del modulo, risorsa o delega per utente | —
GET | `/app/menu/{draft_id}` | `edit_get` | Account del modulo, risorsa o delega per utente | B
POST | `/app/menu/{draft_id}` | `edit_post` | Account del modulo, risorsa o delega per utente | B
GET | `/app/menu/{draft_id}/preview` | `preview_get` | Account del modulo, risorsa o delega per utente | B
POST | `/app/menu/{draft_id}/publish` | `_publish_and_reopen` | Account del modulo, risorsa o delega per utente | B
GET | `/app/menu/{draft_id}/qr.{fmt}` | `menu_qr_file` | Account del modulo, risorsa o delega per utente | B
GET | `/app/modules/wine/activate` | `wine_activate_get` | Proprietario o ACL vino, azioni gestionali limitate per ruolo | —
POST | `/app/modules/wine/activate` | `wine_activate_post` | Proprietario o ACL vino, azioni gestionali limitate per ruolo | —
GET | `/app/new-external` | `new_external_get` | Sessione o contesto account, filtro per utente | —
POST | `/app/new-external/create` | `new_external_create` | Sessione o contesto account, filtro per utente | —
GET | `/app/new-label` | `new_label_get` | Cantina del vino nella lista autorizzata | B
POST | `/app/new-label/create` | `new_label_create` | SEC-001 · create, proprietà assente | 5 ruoli
GET | `/app/new-wine` | `new_wine_get` | Lista cantine consentite, selezione master solo visiva | 5 ruoli
POST | `/app/new-wine` | `new_wine_post` | SEC-001 · create, proprietà assente | 5 ruoli
GET | `/app/new-wine-master` | `new_wine_master_get` | Lista cantine consentite, selezione master solo visiva | 5 ruoli
POST | `/app/new-wine-master` | `new_wine_master_post` | SEC-001 · create, proprietà assente | 5 ruoli
GET | `/app/piani` | `catalog` | Sessione o contesto account, filtro per utente | —
POST | `/app/piani` | `activate` | Sessione o contesto account, filtro per utente | —
GET | `/app/print/send` | `send_form` | Unpacking errato del gate, ACL slug solo POST | B
POST | `/app/print/send` | `send_post` | Unpacking errato del gate, ACL slug solo POST | B
POST | `/app/quiz/new` | `new_post` | Account del modulo, risorsa o delega per utente | —
GET | `/app/quiz/{draft_id}` | `edit_get` | Account del modulo, risorsa o delega per utente | B
POST | `/app/quiz/{draft_id}` | `edit_post` | Account del modulo, risorsa o delega per utente | B
GET | `/app/quiz/{draft_id}/preview` | `preview_get` | Account del modulo, risorsa o delega per utente | B
POST | `/app/quiz/{draft_id}/preview` | `score_preview` | Account del modulo, risorsa o delega per utente | B
POST | `/app/quiz/{draft_id}/publish` | `publish_and_reopen` | Account del modulo, risorsa o delega per utente | B
GET | `/app/quiz/{draft_id}/qr.{fmt}` | `quiz_qr_file` | Account del modulo, risorsa o delega per utente | B
POST | `/app/set-winery` | `set_winery` | Sessione o contesto account, filtro per utente | B
GET | `/app/settings/studios` | `studios_settings_redirect` | Sessione o contesto account, filtro per utente | —
POST | `/app/settings/studios/invite` | `secure_create_studio_invite` | Invito per token o soggetto collegato, gestione del mittente | —
POST | `/app/settings/studios/invites/{token_hash}/resend` | `secure_resend_studio_invite` | Invito per token o soggetto collegato, gestione del mittente | B
POST | `/app/settings/studios/invites/{token_hash}/revoke` | `secure_revoke_studio_invite` | Invito per token o soggetto collegato, gestione del mittente | B
POST | `/app/settings/studios/revoke` | `safe_studio_revoke` | Invito per token o soggetto collegato, gestione del mittente | B
POST | `/app/settings/studios/set` | `safe_studio_permissions` | Invito per token o soggetto collegato, gestione del mittente | B
GET | `/app/start` | `start` | Sessione o contesto account, filtro per utente | —
POST | `/app/start/select` | `select_mode` | Sessione o contesto account, filtro per utente | —
POST | `/app/warehouse/new` | `new_post` | Account del modulo, risorsa o delega per utente | —
GET | `/app/warehouse/qr/{slug}` | `open_internal_qr` | Account del modulo, risorsa o delega per utente | B
GET | `/app/warehouse/{draft_id}` | `edit_get` | Account del modulo, risorsa o delega per utente | B
POST | `/app/warehouse/{draft_id}` | `edit_post` | Account del modulo, risorsa o delega per utente | B
POST | `/app/warehouse/{draft_id}/prepare` | `prepare_internal_qr` | Account del modulo, risorsa o delega per utente | B
GET | `/app/warehouse/{draft_id}/preview` | `preview_get` | Account del modulo, risorsa o delega per utente | B
GET | `/app/warehouse/{draft_id}/qr.{fmt}` | `warehouse_qr_file` | Account del modulo, risorsa o delega per utente | B
GET | `/app/warehouse/{draft_id}/stock` | `ledger` | Account del modulo, risorsa o delega per utente | B
POST | `/app/warehouse/{draft_id}/stock` | `movement` | Account del modulo, risorsa o delega per utente | B
GET | `/app/wine-formats` | `formats` | SEC-001 · create sul winery_id, proprietà assente (GS1) | 5 ruoli
POST | `/app/wine-formats` | `save` | SEC-001 · create sul winery_id, proprietà assente (GS1) | 5 ruoli
POST | `/app/wine-formats/import` | `import_preview` | SEC-001 · create sul winery_id, proprietà assente (GS1) | 5 ruoli
POST | `/app/wine-formats/import/confirm` | `import_confirm` | SEC-001 · create sul winery_id, proprietà assente (GS1) | 5 ruoli
GET | `/app/wine-formats/template` | `download_template` | SEC-001 · create sul winery_id, proprietà assente (GS1) | 5 ruoli
GET | `/app/wine/{wine_id}` | `wine_hub` | Proprietario o ACL vino, redirect tab prima del controllo | B
GET | `/app/wine/{wine_id}/access-center` | `wine_access_center` | Proprietario o ACL vino, azioni gestionali limitate per ruolo | B
GET | `/app/wine/{wine_id}/complete` | `complete` | Proprietario o ACL vino, azioni gestionali limitate per ruolo | B
GET | `/app/wine/{wine_id}/compliance` | `guided_compliance_get → compliance_get` | SEC-001 · view, proprietà assente | 5 ruoli
GET | `/app/wine/{wine_id}/compliance-advisor` | `compliance_advisor_page` | Proprietario o ACL vino, azioni gestionali limitate per ruolo | B
GET | `/app/wine/{wine_id}/compliance-replays` | `compliance_replay_history` | ACL vino del replay, confronto su entrambi | B
POST | `/app/wine/{wine_id}/compliance-replays` | `create_compliance_replay_from_page` | ACL vino del replay, confronto su entrambi | B
GET | `/app/wine/{wine_id}/compliance-report` | `compliance_report` | Proprietario o ACL vino, azioni gestionali limitate per ruolo | B
POST | `/app/wine/{wine_id}/compliance/add-allergen` | `add_allergen` | SEC-001 · edit, proprietà assente | 5 ruoli
POST | `/app/wine/{wine_id}/compliance/add-ingredient` | `add_ingredient` | SEC-001 · edit, proprietà assente | 5 ruoli
POST | `/app/wine/{wine_id}/compliance/save` | `validated_compliance_save` | SEC-001 · edit, proprietà assente | 5 ruoli
GET | `/app/wine/{wine_id}/export` | `export_page` | Accesso export o lettura del lotto, contesto amministrativo | B
GET | `/app/wine/{wine_id}/export/file` | `export_file` | Accesso export o lettura del lotto, contesto amministrativo | B
GET | `/app/wine/{wine_id}/export/preview.png` | `export_preview_png` | Accesso export o lettura del lotto, contesto amministrativo | B
POST | `/app/wine/{wine_id}/export/send` | `export_send` | Accesso export o lettura del lotto, contesto amministrativo | B
GET | `/app/wine/{wine_id}/export/zip` | `export_zip` | Accesso export o lettura del lotto, contesto amministrativo | B
GET | `/app/wine/{wine_id}/images` | `images_page` | SEC-001 · view, proprietà assente | 5 ruoli
POST | `/app/wine/{wine_id}/images/delete` | `images_delete` | SEC-001 · edit, proprietà assente | 5 ruoli
POST | `/app/wine/{wine_id}/images/upload` | `images_upload` | SEC-001 · edit, proprietà assente | 5 ruoli
POST | `/app/wine/{wine_id}/management/set` | `wine_management_set` | Proprietario o ACL vino, azioni gestionali limitate per ruolo | B
GET | `/app/wine/{wine_id}/preview` | `preview_wine` | Proprietario o permesso anteprima | B
POST | `/app/wine/{wine_id}/publish` | `secure_publish_wine` | Proprietario o ACL vino, azioni gestionali limitate per ruolo | B
POST | `/app/wine/{wine_id}/request-publish-override` | `secure_request_publish_override` | Proprietario o ACL vino, azioni gestionali limitate per ruolo | B
GET | `/app/wine/{wine_id}/retro` | `lot_preview` | Accesso export o lettura del lotto, contesto amministrativo | B
GET | `/app/wine/{wine_id}/retro/anteprima.svg` | `lot_artwork` | Accesso export o lettura del lotto, contesto amministrativo | B
GET | `/app/wine/{wine_id}/retro/bozza.pdf` | `lot_pdf` | Accesso export o lettura del lotto, contesto amministrativo | B
GET | `/app/wine/{wine_id}/review` | `review` | Proprietario o ACL vino, azioni gestionali limitate per ruolo | B
GET | `/app/wine/{wine_id}/stampa` | `print_setup` | Accesso export o lettura del lotto, contesto amministrativo | B
POST | `/app/wine/{wine_id}/stampa/controlla` | `check_proof` | Accesso export o lettura del lotto, contesto amministrativo | B
GET | `/app/wine/{wine_id}/stampa/file` | `print_file` | Accesso export o lettura del lotto, contesto amministrativo | B
POST | `/app/wine/{wine_id}/stampa/profilo` | `save_profile` | Accesso export o lettura del lotto, contesto amministrativo | B
POST | `/app/wine/{wine_id}/unpublish` | `secure_unpublish_wine` | Proprietario o ACL vino, azioni gestionali limitate per ruolo | B
GET | `/app/winery/logo` | `winery_logo_page` | Sessione o contesto account, filtro per utente | —
POST | `/app/winery/logo` | `winery_logo_upload` | Sessione o contesto account, filtro per utente | —
GET | `/app/winery/settings` | `winery_settings_page` | Sessione o contesto account, filtro per utente | —
POST | `/app/winery/settings/fiscal` | `winery_fiscal_settings_save` | Sessione o contesto account, filtro per utente | —
GET | `/c/{slug}` | `public_card` | Pubblica o catalogo, nessun vincolo di proprietà cantina | —
GET | `/c/{slug}/contact.vcf` | `public_vcf` | Pubblica o catalogo, nessun vincolo di proprietà cantina | —
GET | `/c/{slug}/social/{stamp}.png` | `og_image` | Pubblica o catalogo, nessun vincolo di proprietà cantina | —
GET | `/d/{slug}` | `link_public` | Pubblica o catalogo, nessun vincolo di proprietà cantina | —
GET | `/d/{slug}/a/{name}` | `link_asset` | Pubblica o catalogo, nessun vincolo di proprietà cantina | —
GET | `/d/{slug}/logo` | `link_logo` | Pubblica o catalogo, nessun vincolo di proprietà cantina | —
GET | `/e/{slug}` | `public_label` | Pubblica o catalogo, nessun vincolo di proprietà cantina | —
GET | `/forgot-password` | `forgot_password_get_forgot_password_get` | Flusso account o token monouso | —
POST | `/forgot-password` | `forgot_password_post_forgot_password_post` | Flusso account o token monouso | —
GET | `/guide/retroetichetta` | `guide_preview` | Accesso export o lettura del lotto, contesto amministrativo | —
GET | `/guide/retroetichetta/anteprima.svg` | `guide_artwork` | Accesso export o lettura del lotto, contesto amministrativo | —
GET | `/login` | `login_get` | Pubblica o catalogo, nessun vincolo di proprietà cantina | —
POST | `/login` | `login_post` | Pubblica o catalogo, nessun vincolo di proprietà cantina | —
GET | `/m/{slug}` | `public` | Pubblica o catalogo, nessun vincolo di proprietà cantina | —
GET | `/paypal/cancel` | `paypal_cancel` | Firma di sessione e UPDATE per id e user_id | B
GET | `/paypal/return` | `paypal_return` | Ordine per id o token e user_id | B
POST | `/paypal/start` | `paypal_start` | Firma webhook o checkout associato alla sessione | —
POST | `/paypal/webhook` | `paypal_webhook` | Firma webhook o checkout associato alla sessione | —
GET | `/preview/{slug}` | `preview_label` | Proprietario o permesso anteprima | B
GET | `/prova-ai/{key}/{slug}` | `resolve_prova_ai__key___slug__get` | Pubblica o catalogo, nessun vincolo di proprietà cantina | —
GET | `/q/{slug}` | `resolve_quiz_qr` | Pubblica o catalogo, nessun vincolo di proprietà cantina | —
POST | `/q/{slug}` | `answer_quiz_qr` | Pubblica o catalogo, nessun vincolo di proprietà cantina | —
GET | `/r/{slug}` | `printed_path` | Pubblica o catalogo, nessun vincolo di proprietà cantina | —
GET | `/register-business` | `register_business_get_register_business_get` | Pubblica o catalogo, nessun vincolo di proprietà cantina | —
POST | `/register-business` | `register_business_post_register_business_post` | Pubblica o catalogo, nessun vincolo di proprietà cantina | —
GET | `/register-interest` | `register_interest_register_interest_get` | Pubblica o catalogo, nessun vincolo di proprietà cantina | —
GET | `/register-studio` | `register_studio_get_register_studio_get` | Pubblica o catalogo, nessun vincolo di proprietà cantina | —
POST | `/register-studio` | `register_studio_post_register_studio_post` | Pubblica o catalogo, nessun vincolo di proprietà cantina | —
GET | `/register-winery` | `register_winery_get_register_winery_get` | Pubblica o catalogo, nessun vincolo di proprietà cantina | —
POST | `/register-winery` | `register_winery_post_register_winery_post` | Pubblica o catalogo, nessun vincolo di proprietà cantina | —
GET | `/reset-password` | `reset_password_get_reset_password_get` | Flusso account o token monouso | —
POST | `/reset-password` | `reset_password_post_reset_password_post` | Flusso account o token monouso | —
GET | `/segnala/{slug}` | `report_get` | Pubblica o catalogo, nessun vincolo di proprietà cantina | —
POST | `/segnala/{slug}` | `report_post` | Pubblica o catalogo, nessun vincolo di proprietà cantina | —
GET | `/studio` | `studio_dashboard` | Contesto studio e collegamento cliente | —
GET | `/studio/commissions` | `studio_commissions` | Contesto studio e collegamento cliente | —
POST | `/studio/invite` | `studio_invite` | Invito per token o soggetto collegato, gestione del mittente | —
POST | `/studio/request-payout` | `request_payout` | Contesto studio e collegamento cliente | —
GET | `/studio/settings` | `studio_settings_profile` | Contesto studio e collegamento cliente | —
GET | `/studio/winery/{winery_id}` | `studio_winery` | Contesto studio e collegamento cliente | B
POST | `/studio/winery/{winery_id}/recommended-pack` | `studio_winery_recommended_pack` | Contesto studio e collegamento cliente | B
GET | `/uploads/{path}` | `uploads_get` | Accesso statico senza ACL anche alle bozze. Verifica SEC-001 su wine_assets e labels | 5 ruoli
HEAD | `/uploads/{path}` | `uploads_head` | Accesso statico senza ACL anche alle bozze. Verifica SEC-001 su wine_assets e labels | 5 ruoli
GET | `/verify-email-required` | `verification_required_page_verify_email_required_get` | Flusso account o token monouso | —
GET | `/verify-email/{token}` | `verify_email_page_verify_email__token__get` | Flusso account o token monouso | —
GET | `/{legacy_slug}` | `legacy_page__legacy_slug__get` | Pubblica o catalogo, nessun vincolo di proprietà cantina | —
GET | `/{legacy_slug}/` | `legacy_page__legacy_slug___get` | Pubblica o catalogo, nessun vincolo di proprietà cantina | —
