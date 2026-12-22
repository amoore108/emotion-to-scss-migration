# Emotion to SCSS migration

A dashboard showing how much of [bbc/simorgh](https://github.com/bbc/simorgh) has moved from Emotion to SCSS Modules: https://emotion-to-scss-migration.vercel.app

- `measure.py` counts every styled component and page, by area, and writes `data.json`. It also checks simorgh's open pull requests for migrations that are in review, and its drafts for ones being worked on, and whether simorgh still installs Emotion, which is the last thing to go. If GitHub can't give it a pull request, it keeps what it last knew about that one and carries on. Each week is recorded even if simorgh didn't change, so a quiet week counts as no progress, and `data.json` changes at least once a day.
- `.github/workflows/update.yml` runs it against simorgh's `latest` branch and commits `data.json` if it changed.
- `api/update.mjs` starts that workflow. Vercel Schedules calls it every 15 minutes, as set in `vercel.json`. That's the most often the Hobby plan allows, and it starts each one up to 15 minutes late, so the workflow waits for the next quarter hour before counting. Runs started by hand don't wait.
- `api/checked.mjs` tells the page when the workflow last succeeded, so visitors don't hit GitHub's limit for requests without a token. Vercel caches its answer for a minute. It tries GitHub twice, and if GitHub is down it gives its last answer. The page also remembers the last time it heard, and says updates may have stopped if that's over an hour ago.
- `api/data.mjs` gives the page `data.json` from this repo's `main` branch, so new numbers don't need a deployment. `vercel.json`'s `ignoreCommand` skips deploying commits that only change `data.json`. Like `api/checked.mjs`, it uses the token, is cached for a minute and falls back to its last answer. Both share `api/_github.mjs`.
- `index.html` is the page. If `api/data` fails, it reads `data.json` straight from GitHub.
- `fonts/` holds Geist and Geist Mono. `vercel.json` lets browsers keep them for a year without checking again, so they show straight away on later visits. To change a font, give the file a new name.
- `tests/` checks the counting and the page. `.github/workflows/test.yml` runs it on every pull request.

The definition of done and the blocked and deferred notes come from simorgh's [migration plan](https://github.com/bbc/simorgh/blob/latest/docs/SCSS-Modules-Migration.mdx).

To update the numbers by hand, run the "Update numbers" workflow, or run `python3 measure.py <path to a simorgh checkout>` with `latest` checked out.

To run the tests: `python3 -m unittest discover tests` for the counting, and `cd tests && npm ci && npx playwright install chromium && npm test` for the page.

The update needs a `GITHUB_TOKEN` environment variable in the Vercel project: a fine-grained token for this repo only, with read and write access to Actions. `api/checked.mjs` and `api/data.mjs` use it too. If the token expires, updates stop and "Last checked" on the page stops moving. Redeploy after changing it.
