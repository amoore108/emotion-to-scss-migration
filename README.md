# Emotion to SCSS migration

A dashboard showing how much of [bbc/simorgh](https://github.com/bbc/simorgh) has moved from Emotion to SCSS Modules: https://emotion-to-scss-migration.vercel.app

- `measure.py` counts every styled component and page, by area, and writes `data.json`.
- `.github/workflows/update.yml` runs it against simorgh's `latest` branch every hour and commits `data.json` if it changed.
- `index.html` is the page. It reads `data.json` from this repo's `main` branch, so new numbers don't need a deployment.

The definition of done and the blocked and deferred notes come from simorgh's [migration plan](https://github.com/bbc/simorgh/blob/latest/docs/SCSS-Modules-Migration.mdx).

To update the numbers by hand, run the "Update numbers" workflow, or run `python3 measure.py <path to a simorgh checkout>` with `latest` checked out.
