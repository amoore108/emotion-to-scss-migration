import {REPO, askGitHub, cached, failed} from './_github.mjs';

// See checked.mjs.
let lastKnown = null;

// data.json from main, so new numbers don't need a deployment.
export async function GET() {
  let text;
  try {
    text = await askGitHub(`${REPO}/contents/data.json?ref=main`, 'application/vnd.github.raw+json');
    JSON.parse(text);
  } catch (error) {
    console.error(error);
    return lastKnown
      ? new Response(lastKnown, {headers: {'content-type': 'application/json', ...cached(30)}})
      : failed();
  }
  lastKnown = text;
  return new Response(text, {headers: {'content-type': 'application/json', ...cached(300)}});
}
