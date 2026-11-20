# MASH Garage theme

A Home Assistant theme that matches the M.A.S.H. panel: charcoal surfaces, safety-orange accent,
Barlow / Barlow Condensed type and JetBrains Mono numbers.

## Install

1. Copy `mash-garage.yaml` to `/config/themes/` on Home Assistant. From the
   **Advanced SSH & Web Terminal** add-on:

   ```bash
   mkdir -p /config/themes
   wget -O /config/themes/mash-garage.yaml \
     https://raw.githubusercontent.com/Hnners/M.A.S.H./main/themes/mash-garage.yaml
   ```

2. Make sure `configuration.yaml` loads the themes folder (skip this if it's already there):

   ```yaml
   frontend:
     themes: !include_dir_merge_named themes
   ```

3. Restart Home Assistant (or run the `frontend.reload_themes` action if `frontend:` was already
   set up), then pick **MASH Garage** under your profile → Theme.

## Fonts

The theme names the fonts, but the browser has to load them. Add this as a dashboard resource
(Settings → Dashboards → ⋮ → Resources → Add, type **Stylesheet**):

```
https://fonts.googleapis.com/css2?family=Barlow+Condensed:wght@600;700&family=Barlow:wght@400;500;600&family=JetBrains+Mono:wght@500;700&display=swap
```

Without it, Home Assistant falls back to system fonts.
