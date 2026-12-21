import asyncio
from datetime import timedelta
from temporalio import workflow
from temporalio.common import RetryPolicy

with workflow.unsafe.imports_passed_through():
    from activities.ci_activities import (
        fetch_ci_failure_logs,
        generate_ci_repair_patches,
        check_repair_run,
    )
    from activities.github_activities import inspect_repo_context, commit_code_patches
    from models.dtos import CIExecutionResult


@workflow.defn
class CIRepairWorkflow:
    @workflow.run
    async def run(
        self, run_id: int, head_branch: str, repo_name: str, max_iterations: int = 3
    ) -> CIExecutionResult:
        history = []
        attempts = 0

        def finish(reason):
            return CIExecutionResult(
                success=reason == "success",
                iteration=attempts,
                logs="\n".join(history),
                error_trace=None if reason == "success" else reason,
            )

        async def call(fn, *args):
            return await workflow.execute_activity(
                fn,
                args=list(args),
                start_to_close_timeout=timedelta(seconds=120),
                retry_policy=RetryPolicy(
                    maximum_attempts=1 if fn == commit_code_patches else 3
                ),
            )

        if not head_branch.startswith("epok/"):
            return finish("outside resolver branch")
        while attempts < min(max_iterations, 3):
            failure = await call(fetch_ci_failure_logs, repo_name, run_id)
            if (
                failure["head_branch"] != head_branch
                or failure["conclusion"] != "failure"
            ):
                return finish("unexpected run")
            trace = failure["error_trace"]
            history.append(f"Run {run_id}: {trace}")
            context = await call(inspect_repo_context, repo_name, head_branch)
            if context["sha"] != failure["head_sha"]:
                return finish("branch moved")
            sources = context["sources"]
            if not sources:
                return finish("configure EPOK_REPAIR_FILES")
            patches = await call(
                generate_ci_repair_patches, repo_name, head_branch, trace, sources
            )
            if not patches or not set(patches).issubset(sources):
                return finish("empty or out-of-scope patch")
            if all(sources[k] == v for k, v in patches.items()):
                return finish("no change")
            attempts += 1
            message = f"fix(epok): CI repair {attempts} for run {run_id}"
            sha = await call(
                commit_code_patches,
                repo_name,
                head_branch,
                patches,
                message,
                context["sha"],
            )
            history.append(f"Committed {sha}")
            # Poll only the originating workflow. A separate push or unrelated green
            # check must never satisfy the gate. Temporal timers survive restarts.
            deadline = workflow.now() + timedelta(minutes=10)
            while workflow.now() < deadline:
                check = await call(
                    check_repair_run,
                    repo_name,
                    head_branch,
                    sha,
                    failure["workflow_id"],
                )
                if check and check.get("id") != run_id and check.get("head_sha") == sha:
                    result = check.get("conclusion")
                    if result:
                        run_id = check["id"]
                        history.append(f"Run {run_id}: {result}")
                        if result != "failure":
                            return finish(result)
                        break
                await asyncio.sleep(10)
            else:
                return finish("CI timed out")
        return finish("repair limit reached")
