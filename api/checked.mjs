const RUNS = 'https://api.github.com/repos/amoore108/emotion-to-scss-migration/actions/workflows/update.yml/runs?status=success&per_page=1';

// Asks GitHub with the project's token, so visitors don't use up GitHub's
// limit for requests without one. Vercel's cache shares one answer between them.
export async function GET() {
  const response = await fetch(RUNS, {
    headers: {
      accept: 'application/vnd.github+json',
      authorization: `Bearer ${process.env.GITHUB_TOKEN}`,
      'user-agent': 'emotion-to-scss-migration',
    },
  });
  if (!response.ok) {
    console.error(`GitHub didn't list the workflow runs: ${response.status} ${await response.text()}`);
    return Response.json({error: 'GitHub did not answer'}, {status: 502, headers: {'cache-control': 'no-store'}});
  }
  const {workflow_runs: [run]} = await response.json();
  return Response.json({checked_at: run ? run.updated_at : null}, {
    headers: {'cache-control': 'public, max-age=60, s-maxage=300, stale-while-revalidate=600'},
  });
}
