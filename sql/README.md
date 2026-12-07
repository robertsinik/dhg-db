# DHG database — SQL history

Supabase project `dhg` (znmmbbofwrwzemcdmyhe), Postgres 17 + PostGIS.

Run in order in the Supabase SQL Editor to rebuild the schema from nothing.
Data is restored separately with the loaders in `C:\HuntingProject\Claude Code\`:
`load_master.py` → `sync_from_sheet.py` → `enrich_db.py` → `load_predictions.py`.

| File | What it does |
|---|---|
| 001_schema.sql | states, species, units, ecoregions, sightings, enrichment_log, views |
| 002_species_cleanup.sql | extra sighting columns, subspecies, merge_species(), name merges |
| 003_date_fixes.sql | future-dated rows corrected, logged |
| 004_unit_card_view.sql | v_unit_card (app-readable aggregates) |
| 005_tile_functions.sql | tile_env, tile_sightings, tile_predictions (Worker-only) |
| 006_hit_near.sql | tap hit-test (Worker-only) |
| 007_profiles_entitlement.sql | profiles, sign-up trigger, entitlement() |

Rule: every new SQL block gets the next number and a file here before it is run.
