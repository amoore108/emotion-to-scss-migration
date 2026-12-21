const WORKFLOW = 'https://api.github.com/repos/amoore108/emotion-to-scss-migration/actions/workflows/update.yml';

// On Hobby, Vercel starts a schedule up to 15 minutes after its time, so it can't run at :00 or :30.
// vercel.json schedules this at :17 and :47 so that it starts shortly before the half hour. Wait for
// it, as long as it's under 4.5 minutes away (the function may run for 5); otherwise start now.
const MAX_WAIT = 270_000;

export async function POST() {
  const half = 1_800_000;
  const wait = half - (Date.now() % half);
  if (wait <= MAX_WAIT) await new Promise((done) => setTimeout(done, wait));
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
