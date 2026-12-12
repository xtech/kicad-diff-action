const fs = require('node:fs/promises');
const path = require('node:path');

module.exports = async function publishDiff({github, context, core}) {
  const repo = context.repo;
  const run = context.payload.workflow_run;
  // GitHub omits pull_requests on some fork runs. Match the head repository and commit there too.
  const candidates = await github.paginate(github.rest.pulls.list, {
    ...repo, state: 'open', head: `${run.head_repository.owner.login}:${run.head_branch}`,
  });
  const matches = candidates.filter(pr => pr.head.sha === run.head_sha && pr.head.repo?.id === run.head_repository.id &&
    (!run.pull_requests.length || run.pull_requests.some(p => p.number === pr.number)));
  if (matches.length !== 1) {
    core.info('Skipping comment because the run no longer identifies a single open PR.');
    return;
  }
  const [pr] = matches;

  const marker = '<!-- kibot-diff-comment -->';
  const lines = [marker, `## KiBot Diff · \`${pr.head.sha.slice(0, 12)}\``];
  const {data: {artifacts}} = await github.rest.actions.listWorkflowRunArtifacts({...repo, run_id: run.id});
  for (const [name, title] of [
    ['pcb-diff.html', 'View PCB and schematic diff'],
    ['kibot-diffs', 'Download all diff files (ZIP)'],
    ['kibot-outputs', 'Download build outputs'],
  ]) {
    const artifact = artifacts.find(a => a.name === name && !a.expired);
    if (artifact) lines.push(`[${title}](${run.html_url}/artifacts/${artifact.id})`);
  }

  const file = path.join(await fs.realpath(process.env.DIFF_DIR), 'bom_diff.txt');
  if (await fs.realpath(file) !== file) throw new Error('Unexpected link in BOM artifact');
  const bom = (await fs.readFile(file, 'utf8')).trimEnd();
  // Escape component values before placing them in markup. The artifact contains the full diff.
  const excerpt = bom.slice(0, 8000).replaceAll('&', '&amp;').replaceAll('<', '&lt;').replaceAll('>', '&gt;');
  lines.push(bom ? `<details><summary>BOM changes</summary>\n\n<pre>${excerpt}${bom.length > 8000 ? '\n…' : ''}</pre>\n\n</details>` : 'BOM unchanged.');

  const issue = {...repo, issue_number: pr.number};
  const comments = await github.paginate(github.rest.issues.listComments, {...issue, per_page: 100});
  const existing = comments.find(c => c.user.login === 'github-actions[bot]' && c.body?.startsWith(marker));
  const body = lines.join('\n\n');
  if (existing) await github.rest.issues.updateComment({...repo, comment_id: existing.id, body});
  else await github.rest.issues.createComment({...issue, body});
};
