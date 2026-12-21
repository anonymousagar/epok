from temporalio.contrib.pydantic import pydantic_data_converter
import asyncio
import logging
import os
from temporalio.client import Client
from temporalio.worker import Worker

from workflows.spec_architecture import SpecArchitectureWorkflow
from workflows.code_generation import CodeGenerationWorkflow
from workflows.ci_repair import CIRepairWorkflow
from workflows.feature_delivery import FeatureDeliveryLifecycleWorkflow
from activities.linear_activities import fetch_linear_issue_details, update_linear_issue_status
from activities.github_activities import inspect_repo_context, commit_code_patches, create_github_pr
from activities.gemini_activities import generate_technical_spec
from activities.slack_activities import dispatch_slack_spec_approval, update_slack_spec_status
from activities.code_activities import generate_code_patches
from activities.ci_activities import fetch_ci_failure_logs, generate_ci_repair_patches, check_repair_run

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("epok.worker")


async def run_worker() -> None:
    temporal_host = os.getenv("TEMPORAL_HOST", "localhost:7233")
    temporal_namespace = os.getenv("TEMPORAL_NAMESPACE", "default")
    task_queue = os.getenv("EPOK_TASK_QUEUE", "epok-task-queue")

    logger.info(f"Connecting to Temporal server at {temporal_host} (namespace: {temporal_namespace})...")
    client = await Client.connect(temporal_host, namespace=temporal_namespace, data_converter=pydantic_data_converter)

    worker = Worker(
        client,
        task_queue=task_queue,
        workflows=[
            SpecArchitectureWorkflow,
            CodeGenerationWorkflow,
            CIRepairWorkflow,
            FeatureDeliveryLifecycleWorkflow,
        ],
        activities=[
            fetch_linear_issue_details,
            update_linear_issue_status,
            inspect_repo_context,
            commit_code_patches,
            create_github_pr,
            generate_technical_spec,
            dispatch_slack_spec_approval,
            update_slack_spec_status,
            generate_code_patches,
            fetch_ci_failure_logs,
            generate_ci_repair_patches, check_repair_run,
        ],
    )

    logger.info(f"Starting Epok Temporal Worker listening on task queue '{task_queue}'...")
    await worker.run()


if __name__ == "__main__":
    asyncio.run(run_worker())

