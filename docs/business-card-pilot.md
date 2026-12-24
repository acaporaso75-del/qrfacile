# QRFACILE — business-card pilot

Admin-only, initially disabled. No personal data in this public repository.
Separate records and published snapshots; no Wine regulatory changes, no billing/credits or payments.
A draft cannot be viewed via the public URL; unpublishing immediately disables it.
A card keeps the same random slug through profile edits and republishing.

## Staging-only activation after review
1. Inspect deployment/migration tooling and existing users schema; take backup and apply
   sql/2026_business_cards_pilot.sql to an isolated staging database.
2. Set QRFACILE_VCARD_PILOT=1 only in staging. Configure app_base_url to the external
   HTTPS staging domain. Do not print that staging QR on permanent stationery.
3. Sign in as administrator, open Centro Moduli > Biglietti da visita digitali, create
   a synthetic profile, save draft, preview, publish, export QR SVG and PNG. Verify both
   Android and iOS camera, contact import, call, WhatsApp, mail, navigation, pages.
4. Save changes without publishing: old public data remains. Publish: original QR
   opens the revised profile. Try route from second administrator: owner guard must
   reject. Confirm non-admin cannot open editor, direct POST requires CSRF and rejects
   stale revision. Unpublish: both card and VCF return 404. Test restart persistence.
5. Check full regression suite; scan existing legal Wine labels; verify no billing
   changes or credit consumption. Verify backups, production retention and rollback
   policy and stable hostname BEFORE production activation.
6. Only after explicit production approval create real employee cards in authenticated
   editor. Confirm consent/authorization and approved fields. Never commit contact data.

## Follow-on / release gates
- Each administrator can manage multiple cards. Records are owner-scoped.
  Company-managed shared accounts and delegated per-card permissions remain a follow-on.
- Print proof, scan verification and optional exchange of contacts with explicit opt-in.
  Share, SVG/PNG and VCF are already available.
- Define commercial generic-credit plan, limits and retention; enforce atomic
  idempotent billing only after approved. Keep Wine QR separate.
- Optional privacy-preserving aggregate scan statistics; never attach trackers to
  wine regulatory pages. No analytics or lead capture in this pilot.
- Production URL must be stable, owned by QRFACILE, not staging. Link company website,
  shop and specific division pages only after verifying destinations. Use the actual
  printed-card QR and test it before sending print files to the printer.

Set QRFACILE_VCARD_BASE_URL to an HTTPS staging origin for synthetic exports. Production exports fail closed unless the origin is https://qrfacile.it. Suspension preserves the published snapshot. Disable the flag to hide routes while preserving records.

Provision a random CSRF_SECRET or use the existing SESSION_SECRET via protected environment configuration before enabling editors. The business card editor refuses the generic development fallback.
