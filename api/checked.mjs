import {REPO, askGitHub, cached, failed} from './_github.mjs';

// The last answer this instance got from GitHub. Instances are reused between
// requests, so this usually covers a GitHub outage, but it starts empty.
let lastKnown = null;

// When the "Update numbers" workflow last succeeded.
export async function GET() {
  let checkedAt;
  try {
    const {workflow_runs: [run]} = JSON.parse(await askGitHub(`${REPO}/actions/workflows/update.yml/runs?status=success&per_page=1`));
    checkedAt = run ? run.updated_at : null;
  } catch (error) {
    console.error(error);
    // Keep the old answer only briefly, so the real one comes back soon.
    return lastKnown ? Response.json({checked_at: lastKnown, stale: true}, {headers: cached(30)}) : failed();
  }
  if (checkedAt) lastKnown = checkedAt;
  return Response.json({checked_at: checkedAt}, {headers: cached(300)});
}
