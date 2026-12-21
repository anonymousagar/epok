"""Run the actual Temporal workflows with a local model and an isolated checkout."""

import asyncio
import ast
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from uuid import uuid4

import httpx
from temporalio import activity
from temporalio.contrib.pydantic import pydantic_data_converter
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import Worker
from workflows.feature_delivery import FeatureDeliveryLifecycleWorkflow
from workflows.ci_repair import CIRepairWorkflow
from models.dtos import SpecArchitectureOutput, CodePatchResult

ROOT = Path(sys.argv[1]).resolve()
REPO = os.getenv("DEMO_REPO", "local/checkout")
BRANCH = "epok/shop-42"
LOG = {}
EVENT = None
RUNS = {}
REMOTE = os.getenv("DEMO_PUBLISH") == "yes"


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT, text=True).strip()


async def ask(prompt):
    async with httpx.AsyncClient(timeout=85, trust_env=False) as client:
        response = await client.post(
            "http://127.0.0.1:18457/v1/chat/completions",
            json={
                "messages": [{"role": "user", "content": prompt}],
                "temperature": 0,
                "max_tokens": 350,
            },
        )
        response.raise_for_status()
        return response.json()["choices"][0]["message"]["content"].strip()


def validate(code):
    # The fixture permits only a tiny family of side-effect-free pricing functions.
    code = re.sub(r"^```(?:python|py)?\s*|\s*```$", "", code).strip()
    match = re.search(r"(?m)^def shipping\([^\n]+\):\n(?:[ \t]+[^\n]*\n?)+", code)
    if match:
        code = match.group().rstrip()
    tree = ast.parse(code)
    assert len(tree.body) == 1 and isinstance(tree.body[0], ast.FunctionDef)
    fn = tree.body[0]
    assert fn.name == "shipping" and not fn.decorator_list and not fn.returns
    assert [a.arg for a in fn.args.args] == ["total", "express"]
    for node in ast.walk(tree):
        if not isinstance(
            node,
            (
                ast.Module,
                ast.FunctionDef,
                ast.arguments,
                ast.arg,
                ast.Return,
                ast.Compare,
                ast.Constant,
                ast.Name,
                ast.Load,
                ast.If,
                ast.IfExp,
                ast.Gt,
                ast.GtE,
                ast.Lt,
                ast.LtE,
                ast.Eq,
                ast.NotEq,
                ast.BoolOp,
                ast.And,
                ast.Or,
                ast.UnaryOp,
                ast.Not,
            ),
        ):
            raise ValueError("Unexpected construct: " + type(node).__name__)
    return code + "\n"


@activity.defn(name="fetch_linear_issue_details")
async def ticket(issue):
    return {
        "id": issue,
        "title": "Standard shipping should be free starting at $50",
        "description": "Fix only the standard shipping comparison at the threshold. Keep existing pricing otherwise.",
    }


@activity.defn(name="inspect_repo_context")
async def inspect(repo, branch):
    return {
        "sha": git("rev-parse", branch),
        "sources": {"shipping.py": git("show", branch + ":shipping.py") + "\n"},
    }


@activity.defn(name="generate_technical_spec")
async def plan(issue: dict, context: dict) -> SpecArchitectureOutput:
    summary = await ask(
        issue["title"]
        + "\n"
        + issue["description"]
        + "\n"
        + context["sources"]["shipping.py"]
        + "\nIn one short sentence describe the required operator change. No code block."
    )
    print("PLAN", summary, flush=True)
    LOG["plan"] = summary
    return SpecArchitectureOutput(
        summary=summary,
        impacted_files=["shipping.py"],
        implementation_steps=[issue["description"]],
        test_strategy="Run all five checkout tests",
    )


@activity.defn(name="dispatch_slack_spec_approval")
async def review(spec, url):
    EVENT.set()
    return {}


@activity.defn(name="generate_code_patches")
async def draft(spec: SpecArchitectureOutput, ctx: dict, sources: dict) -> dict:
    code = await ask(
        "Apply this narrow ticket to shipping.py. "
        + spec.summary
        + " "
        + spec.implementation_steps[0]
        + "\n"
        + sources["shipping.py"]
        + "\nReturn only the complete Python function. Preserve the signature, indentation and order of conditions. No prose."
    )
    print("DRAFT", code, flush=True)
    return {"shipping.py": validate(code)}


@activity.defn(name="generate_ci_repair_patches")
async def repair(repo, branch, trace, sources):
    code = await ask(
        "Fix this Python function based on the test failure. Express always costs 12 regardless of order total. Standard shipping costs 5 below 50 and 0 otherwise. Keep signature. Return only the complete function, no explanation.\n"
        + trace[-800:]
        + "\n"
        + sources["shipping.py"]
        + "\nReorder the checks to give express priority. Use a Python code block."
    )
    print("REPAIR", code, flush=True)
    return {"shipping.py": validate(code)}


@activity.defn(name="commit_code_patches")
async def commit(repo, branch, patches, msg, expected=""):
    if not expected:
        git("switch", "-c", branch, "main")
    assert branch == BRANCH and git("branch", "--show-current") == BRANCH
    if expected and git("rev-parse", "HEAD") != expected:
        raise ValueError("Stale branch")
    (ROOT / "shipping.py").write_text(validate(patches["shipping.py"]))
    git("add", "shipping.py")
    git("commit", "-m", msg)
    sha = git("rev-parse", "HEAD")
    if REMOTE:
        git("push", "origin", branch)
    return sha


@activity.defn(name="create_github_pr")
async def pr(repo, branch, base, title, body, sha) -> CodePatchResult:
    if REMOTE:
        print("Open the demo PR now, then supply its URL.", flush=True)
        url = await asyncio.to_thread(input)
    else:
        url = ""
    return CodePatchResult(
        branch_name=branch,
        pr_url=url,
        pr_number=int(url.split("/")[-1]) if url else 0,
        commit_sha=sha,
    )


@activity.defn(name="update_linear_issue_status")
async def update(issue, state, comment):
    return {"state": state}


def tests(sha):
    assert git("rev-parse", "HEAD") == sha
    result = subprocess.run(
        [
            sys.executable,
            "-I",
            "-c",
            "import sys;sys.path.insert(0,'.'); import unittest; unittest.main(module='test_shipping', verbosity=2)",
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=10,
    )
    return result.stderr.replace(str(ROOT), "checkout")


@activity.defn(name="check_repair_run")
async def check(repo, branch, sha, wid):
    trace = tests(sha)
    if REMOTE:
        async with httpx.AsyncClient() as c:
            r = await c.get(
                f"https://api.github.com/repos/{repo}/actions/runs",
                params={"head_sha": sha},
            )
            r.raise_for_status()
            for run in r.json()["workflow_runs"]:
                if (
                    run["head_sha"] == sha
                    and run["name"] == "Checkout tests"
                    and run["head_branch"] == branch
                    and run["status"] == "completed"
                ):
                    run_id = run["id"]
                    conclusion = run["conclusion"]
                    break
            else:
                return {}
    else:
        run_id = len(RUNS) + 1
        conclusion = "success" if trace.strip().endswith("OK") else "failure"
    result = {
        "head_sha": sha,
        "head_branch": branch,
        "id": run_id,
        "workflow_id": wid,
        "conclusion": conclusion,
        "error_trace": trace,
    }
    RUNS[run_id] = result
    print(sha, run_id, conclusion, trace[-290:], flush=True)
    return result


@activity.defn(name="fetch_ci_failure_logs")
async def logs(repo, run_id):
    return RUNS[run_id]


async def main():
    global EVENT
    EVENT = asyncio.Event()
    if git("status", "--porcelain") or git("branch", "--show-current") != "main":
        raise ValueError("Start in a clean fresh checkout of the fixture")
    LOG["baseline"] = tests(git("rev-parse", "main"))
    async with await WorkflowEnvironment.start_local(
        dev_server_existing_path=shutil.which("temporal"),
        data_converter=pydantic_data_converter,
    ) as env:
        queue = "demo-" + uuid4().hex
        async with Worker(
            env.client,
            task_queue=queue,
            workflows=[FeatureDeliveryLifecycleWorkflow, CIRepairWorkflow],
            activities=[
                ticket,
                inspect,
                plan,
                review,
                draft,
                commit,
                pr,
                update,
                logs,
                repair,
                check,
            ],
        ):
            h = await env.client.start_workflow(
                FeatureDeliveryLifecycleWorkflow.run,
                args=["SHOP-42", REPO, "main"],
                id=queue,
                task_queue=queue,
            )
            await asyncio.wait_for(EVENT.wait(), 100)
            print("Type approve to proceed", flush=True)
            decision = await asyncio.to_thread(input)
            await h.signal(
                "spec_approval_signal",
                "approved" if decision == "approve" else "rejected",
            )
            result = await h.result()
            if not result.commit_sha:
                return
            LOG["pr"] = result.pr_url
            for _ in range(60):
                first = await check(REPO, BRANCH, result.commit_sha, 1)
                if first:
                    break
                await asyncio.sleep(5)
            if not first:
                raise TimeoutError("Initial CI missing")
            if first["conclusion"] == "failure":
                outcome = await env.client.execute_workflow(
                    CIRepairWorkflow.run,
                    args=[first["id"], BRANCH, REPO, 3],
                    id=queue + "-repair",
                    task_queue=queue,
                )
                LOG["result"] = outcome.model_dump()
            LOG["runs"] = list(RUNS.values())
            Path("run.json").write_text(json.dumps(LOG, indent=2))
            print("Recorded run.json", flush=True)


asyncio.run(main())
