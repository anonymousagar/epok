# Checkout lab

[Baseline](https://github.com/anonymousagar/epok/actions/runs/50821329165) · [First patch](https://github.com/anonymousagar/epok/actions/runs/50821394803) · [Verified repair](https://github.com/anonymousagar/epok/actions/runs/50821461887) · [Draft PR](https://github.com/anonymousagar/epok/pull/1)

The sample branch has its own history. It does not target master. SHOP-42 asks for free standard shipping at exactly $50. The initial patch changed the comparison and left an independent express bug. The repair put express pricing first. Five tests passed after one repair. This is a single example, not an accuracy benchmark.

The demo worker uses the project's FeatureDeliveryLifecycleWorkflow and CIRepairWorkflow with local adapters. The ticket is a fixture. The terminal supplies the approval signal, which was entered by the assistant for this run. The model is Qwen2.5-Coder-1.5B-Instruct Q4_K_M via llama.cpp. The prompt includes the pricing requirements. Git pushes trigger real checks. A separate GitHub connector opened the PR. The demo checks GitHub conclusions by commit and reproduces assertions locally against the same commit. See result.json for the run record with local paths shortened. No Slack or Linear messages are sent.

## Reproduce without writing to GitHub

Use a fresh, isolated development environment with Python, Temporal CLI, Git, llama.cpp and the Qwen GGUF. Start the model in one terminal.

```sh
llama-server -m /path/to/qwen2.5-coder-1.5b-instruct-q4_k_m.gguf -c 4096 -np 1 --host 127.0.0.1 --port 18457
```

From the resolver root in another terminal, use the trusted fixture only. This script runs its unit tests and commits generated Python in the fixture checkout. Use a disposable directory and a configured Git author.

```sh
python -m pip install -e '.[dev]'
git clone --single-branch -b demo/checkout-baseline https://github.com/anonymousagar/epok.git ../checkout-lab
git -C ../checkout-lab branch -m main
PYTHONPATH=src python demo/run.py ../checkout-lab
```

Review the plan. Type `approve` to continue. The default run uses local Git and unittest without a remote PR. The generated patch may vary. Inspect run.json and git log in the fixture. Start with a new clone to rerun.

## Production configuration

Set EPOK_GITHUB_REPO to the exact owner/repo and EPOK_REPAIR_FILES to comma-separated permitted source paths. No repair writes occur without selected files. EPOK_INCLUDE_ANNOTATIONS=1 optionally sends short failed check annotations to the configured model. Keep it off if annotations can contain sensitive data. Test in an isolated repo. Drain existing repair workflows before deploying the changed workflow and worker together.

The normal GitHub adapter polls the same workflow on the repair SHA every ten seconds, for up to ten minutes per commit. A failed check supplies the next run ID. The cap is three repair commits. Unexpected conclusions, stale branches, out-of-scope changes and timeouts require review. Do not merge automatically.
