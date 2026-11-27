# Setting up the timeline refresh

The **Refresh commit timeline** workflow (`.github/workflows/timeline.yml`) runs every Monday at 03:17 UTC. It rebuilds `timeline.json`, `assets/timeline-light.svg` and `assets/timeline-dark.svg`, and commits them if anything changed.

It needs two secrets, stored in a `timeline` environment that only the `main` branch can use:

- `TIMELINE_TOKEN`: a personal access token that can read every repo you commit to.
- `TIMELINE_GROUPS`: the JSON mapping that decides how private and org repos are labelled.

If either secret is missing or blank, the workflow logs a notice, skips the refresh and still succeeds. The existing timeline stays as it is.

## Why a classic token

The workflow counts your commits in private repos and in org repos you don't own. A fine-grained token can only reach repos owned by one account or organization, and each org has to approve it. So it can't cover all of them in one token. A classic token with the `repo` scope can.

Be aware of what that means: a classic token with `repo` has **full read and write access to every repo you can access**, public and private, including org repos. The workflow only reads with it, but anyone who gets the token could do much more. Keep it only in the repository secret, give it an expiry date, and revoke it if you think it leaked.

## 1. Create the token

1. On GitHub, click your profile picture, then **Settings**.
2. In the left sidebar, click **Developer settings** (at the bottom).
3. Click **Personal access tokens**, then **Tokens (classic)**.
4. Click **Generate new token**, then **Generate new token (classic)**.
5. In **Note**, enter something you'll recognise, such as `profile timeline refresh`.
6. Set **Expiration** to 1 year (a custom date one year from today).
7. Under **Select scopes**, tick:
   - `repo`
   - `read:org`

   Leave everything else unticked. `read:org` is needed so the repo list includes repos you can see only as a member of an organization.
8. Click **Generate token** and copy it now. GitHub won't show it again.
9. Add a calendar reminder for a week before the expiry date to create a new token and replace the secret (step 2). When the token expires, the weekly run fails until you do.

## 2. Create the `timeline` environment and add the secrets

The secrets go in an environment rather than in the repository's secrets, so only workflow runs on `main` can read them.

1. Open this repo on GitHub and click **Settings** (the repo's settings, not your account's).
2. In the left sidebar, click **Environments**, then **New environment**.
3. Name it `timeline` and click **Configure environment**.
4. Under **Deployment branches and tags**, choose **Selected branches and tags**, click **Add deployment branch or tag rule**, enter `main` and save.
5. Under **Environment secrets**, click **Add environment secret**.
   - **Name:** `TIMELINE_TOKEN`
   - **Value:** paste the token from step 1.
   - Click **Add secret**.
6. Click **Add environment secret** again.
   - **Name:** `TIMELINE_GROUPS`
   - **Value:** your mapping JSON, minified onto one line. Keep the mapping file outside this repo, because the repo is public. To minify it, run this where the file is and paste the output:

     ```sh
     python3 -c 'import json,sys;print(json.dumps(json.load(sys.stdin),separators=(",",":")))' < groups.json
     ```
   - Click **Add secret**.

If you added `TIMELINE_TOKEN` or `TIMELINE_GROUPS` as repository secrets earlier, delete them under **Secrets and variables > Actions** so only the environment copies remain.

The mapping is a JSON list of rules. Each rule needs a `pattern` (matched against `owner/name`, `*` wildcards allowed) and a `label`, and can have a `description` and `url`. The first matching rule wins. The shape looks like this, with made-up names:

```json
[
  {"pattern": "example-org/*", "label": "Example work", "description": "What it is"}
]
```

The tool rejects the mapping, or the run, rather than publish something wrong:

- Patterns and labels can't be blank, and labels and descriptions can't contain control characters.
- Rules that share a label must not give it two different descriptions or urls. One rule can give them and the others leave them out.
- A label can't be the name of one of your public repos, because the two would merge into one entry.
- A `url` must be `https://github.com/` followed by one of your public repos, your own profile, or an account that has public repos.
- A label or description can't contain the name of a private repo. A label that a rule assigns on purpose is allowed. If a private repo's name is an ordinary word you want to use in a description (for example `invoices`), list it in that rule's `allowNames`: `{"pattern": "...", "label": "...", "description": "Ticketing and invoices", "allowNames": ["invoices"]}`.

Secrets are never passed to workflows started from forks, and the workflow only runs on its schedule or by hand on `main`, never on pull requests.

To rotate the token later, create a new one (step 1), then open **Settings > Environments > timeline**, click the pencil next to `TIMELINE_TOKEN`, paste the new value and save. Then delete the old token under **Developer settings**.

## 3. Run it now

1. Open the repo's **Actions** tab.
2. In the left sidebar, click **Refresh commit timeline**.
3. Click **Run workflow**, keep the default branch and click the green **Run workflow** button.
4. Open the run when it appears. If it finishes green and the outputs changed, you'll see a new `chore: refresh commit timeline` commit from `github-actions[bot]`.

If the run fails, the log shows a short message from the timeline tool. It never prints repo names, so it stays safe in a public log. A failed run writes nothing and leaves the previous timeline in place. The run also fails if the token belongs to an account other than `rish-kun`, or if the new commit total is under half the previous one (for example after a token lost access to some repos). If such a drop is expected, run the tool locally with `--allow-drop` and commit the result.
