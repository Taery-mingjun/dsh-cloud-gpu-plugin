# Embedded Workbench runtime

Extracted from the private cloud-gpu-workbench mainline at source commit edd7d550fdf59104b91f31326f3059ca93016747.

This is the existing Python + WebUI implementation, not a rewrite:
- app.py serves the existing web/ UI and routes API calls into core/.
- core/ retains the current project, gallery/review, backup, permissions, Agent manifest, capability package, GPU matrix, data update, and flywheel implementations.
- run.py starts the service; runtime defaults to 127.0.0.1:8199.
- web/ contains the existing UI, lightbox, project views, onboarding, wizard, capability-package panel, and workspace layout UI.
- data/ contains only PRODUCT_DEFAULT methodology, public-default recipes/workflow templates, and public schemas.

## Sanitization applied

Excluded from this embedded runtime:
- data/experience.json and user-specific experience records;
- data/director_skills.json and private skill/prompt bodies;
- data/workflows.json and data/recipes.json, which may contain private production details;
- trusted publisher key stores, user credentials, local configuration, runtime backups and account-specific data;
- user-specific AMD invite referral query. The default referral URL was reduced to the generic registration page.

The app's default config is loopback-only. Cloud-provider actions remain optional adapter capabilities; loading DSH does not start a GPU production job. The user remains in control of account authorization, spending and final creative review.

Python >=3.10 is required. Install the bundled dependency with `python -m pip install -r requirements.txt`; the declared third-party runtime dependencies are cryptography and keyring. Keyring uses supported OS-native credential stores only; if no secure backend is available, credential storage fails closed without plaintext fallback.
