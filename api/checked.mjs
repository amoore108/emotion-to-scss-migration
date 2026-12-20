const RUNS = 'https://api.github.com/repos/amoore108/emotion-to-scss-migration/actions/workflows/update.yml/runs?status=success&per_page=1';

// The last answer this instance got from GitHub. Instances are reused between
// requests, so this usually covers a GitHub outage, but it starts empty.
let lastKnown = null;

async function askGitHub() {
  const response = await fetch(RUNS, {
    headers: {
      accept: 'application/vnd.github+json',
      authorization: `Bearer ${process.env.GITHUB_TOKEN}`,
      'user-agent': 'emotion-to-scss-migration',
    },
    signal: AbortSignal.timeout(4000),
  });
  if (!response.ok) {
    const error = new Error(`GitHub didn't list the workflow runs: ${response.status} ${await response.text()}`);
    // A 401 or 403 is the token, which trying again won't fix. A 429 or 5xx may pass.
    error.retry = response.status === 429 || response.status >= 500;
    throw error;
  }
  const {workflow_runs: [run]} = await response.json();
  return run ? run.updated_at : null;
}

// Vercel's cache holds the answer, so visitors share one request to GitHub.
// The browser keeps it for a minute. While Vercel fetches a new answer in the
// background, it serves the old one rather than making the visitor wait.
const cached = (seconds) => ({
  'cache-control': 'public, max-age=60',
  'vercel-cdn-cache-control': `max-age=${seconds}, stale-while-revalidate=600`,
});

// Asks GitHub with the project's token, so visitors don't use up GitHub's
// limit for requests without one.
export async function GET() {
  let checkedAt;
  try {
    try {
      checkedAt = await askGitHub();
    } catch (error) {
      // Timeouts and network failures throw without `retry`, and are worth one more try.
      if (error.retry === false) throw error;
      console.warn(`Trying GitHub again: ${error.message}`);
      checkedAt = await askGitHub();
    }
  } catch (error) {
    console.error(error);
    if (lastKnown) {
      // Keep the old answer only briefly, so the real one comes back soon.
      return Response.json({checked_at: lastKnown, stale: true}, {headers: cached(30)});
    }
    // A short cache stops every visitor going to GitHub while it is failing.
    return Response.json({error: 'GitHub did not answer'}, {
      status: 502,
      headers: {'cache-control': 'no-store', 'vercel-cdn-cache-control': 'max-age=30'},
    });
  }
  if (checkedAt) lastKnown = checkedAt;
  return Response.json({checked_at: checkedAt}, {headers: cached(300)});
}
