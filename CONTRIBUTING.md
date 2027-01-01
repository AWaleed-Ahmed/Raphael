# Contributing to Raphael

Thanks for helping. You do not need a Kubernetes cluster, an API key or any
production access for most issues.

Found a security problem? Please don't open an issue. Report it
[privately](SECURITY.md).

## Pick an issue

1. Look for [`good first issue`](https://github.com/AWaleed-Ahmed/Raphael/labels/good%20first%20issue)
   or [`help wanted`](https://github.com/AWaleed-Ahmed/Raphael/labels/help%20wanted).
2. Comment on it to say you'd like to take it, and how you plan to solve it.
   A maintainer will assign it to you. Please wait for that before you start.
3. Take one issue at a time. If you get stuck, ask in the issue. If an issue has
   been quiet for 7 days, we may offer it to someone else.

Want to work on something that has no issue yet? Open one first, so nobody
spends time on a change that doesn't fit.

## Set up

You need Git and Python 3.12. For the console you also need Node.js 24.22.1 or a
newer 24.x. Commands are for Bash on Linux or WSL. macOS should be close, but we
have not tested it.

Fork the repository on GitHub, then:

```bash
git clone https://github.com/YOUR-USERNAME/Raphael.git
cd Raphael
git remote add upstream https://github.com/AWaleed-Ahmed/Raphael.git
git checkout -b fix/short-name
```

### Python: `agent/` and `dispatch/`

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install --require-hashes -r requirements-bootstrap.txt
python -m pip install 'setuptools>=68' wheel
python -m pip install -e 'agent[local-inference]' -e dispatch 'cryptography>=43.0'
```

Run the tests from the root of the repository:

```bash
export RAPHAEL_ALLOW_INSECURE_LOCAL=1
(cd agent && python -m pytest -q)
(cd dispatch && python -m pytest -q)
python -m unittest evals.test_run_evals tools.tests.test_ci_workflows
```

`RAPHAEL_ALLOW_INSECURE_LOCAL=1` lets the tests call local endpoints without
credentials. Never set it on a server. Some tests are skipped because they need
Postgres, a cluster or a live token. That is expected, and CI runs the ones that
need Postgres.

### Console: `frontend/`

```bash
cd frontend
nvm install && nvm use   # or install the version in .nvmrc yourself
npm ci
npm test
npm run build
```

To see the console with sample data and no backend:

```bash
VITE_RAPHAEL_DEMO=1 npm run dev -- --hostname 127.0.0.1 --port 5173
```

Then open <http://127.0.0.1:5173/console/>.

## Make the change

- Keep it to one issue, and leave unrelated code alone.
- Add a test that fails without your change. For safety checks, test the refusal
  as well as the success.
- Read [CODING_RULE.md](CODING_RULE.md) before you change diagnosis, patching or
  publishing. In short: no guessing, no writes to production, no secrets in logs.
- Files in `contracts/sandbox/` are copied from
  [Ignis](https://github.com/AWaleed-Ahmed/Ignis). Changes to them start there.
- In the console, use the colours already in `frontend/src/styles.css`, and never
  show sample data outside demo mode.
- You may use AI tools, but you need to understand and be able to explain what
  you submit.

## Open a pull request
before opening the pull request make sure to star the repository :)
Push your branch to your fork and open a pull request into `main`. Write
`Closes #123` with your issue number, say how you tested it, and add screenshots
for visual changes.

A maintainer reviews and merges it. A Vercel check may fail on pull requests from
forks until a maintainer authorizes it. You can ignore that one.

## Social Winter of Code

Raphael is getting ready for [Social Winter of Code 2027](https://www.swoc.in)
and is not a listed project yet. We'll update this page if that changes. You are
welcome to contribute either way.

Issues prepared for it have the
[`SWoC27`](https://github.com/AWaleed-Ahmed/Raphael/labels/SWoC27) label and one
difficulty label:

| Label | Points | What to expect |
| --- | --- | --- |
| `Easy` | 20 | Small and well scoped |
| `Medium` | 30 | Some reading and design |
| `Hard` | 40 | Several parts or tricky states. Agree on an approach first |

Under the SWoC rules, points come from the labels on a **merged pull request**,
not on the issue, and you must be registered with SWoC. Maintainers add the
labels, so you don't need to. Splitting one change into several pull requests
won't earn more.

## Be kind

Everyone here follows the [code of conduct](CODE_OF_CONDUCT.md). Maintainers can
find release and contract rules in [docs/maintaining.md](docs/maintaining.md).
