const WORKFLOW = 'https://api.github.com/repos/amoore108/emotion-to-scss-migration/actions/workflows/update.yml';

export async function POST() {
  const response = await fetch(`${WORKFLOW}/dispatches`, {
    method: 'POST',
    headers: {
      accept: 'application/vnd.github+json',
      authorization: `Bearer ${process.env.GITHUB_TOKEN}`,
      'user-agent': 'emotion-to-scss-migration',
    },
    body: JSON.stringify({ref: 'main'}),
  });
  if (!response.ok) {
    throw new Error(`GitHub didn't start the workflow: ${response.status} ${await response.text()}`);
  }
  return new Response(null, {status: 204});
}
