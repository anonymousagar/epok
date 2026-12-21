from temporalio.contrib.pydantic import pydantic_data_converter
import hashlib
import hmac
import os
from fastapi import APIRouter, Header, HTTPException, Request, status
from temporalio.client import Client
from temporalio.common import WorkflowIDReusePolicy
from temporalio.exceptions import WorkflowAlreadyStartedError
from models.events import GitHubWorkflowRunPayload

router = APIRouter(prefix="/webhooks/github", tags=["GitHub Webhook"])


def verify_github_signature(
    raw_body: bytes, signature_header: str, secret: str
) -> bool:
    if not signature_header.startswith("sha256="):
        return False
    signature = signature_header.split("sha256=")[-1]
    computed = hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(computed, signature)


async def get_temporal_client() -> Client:
    temporal_host = os.getenv("TEMPORAL_HOST", "localhost:7233")
    temporal_namespace = os.getenv("TEMPORAL_NAMESPACE", "default")
    return await Client.connect(
        temporal_host,
        namespace=temporal_namespace,
        data_converter=pydantic_data_converter,
    )


@router.post("", status_code=status.HTTP_200_OK)
async def receive_github_webhook(
    request: Request,
    x_hub_signature_256: str = Header(None, alias="X-Hub-Signature-256"),
):
    raw_body = await request.body()
    webhook_secret = os.getenv("GITHUB_WEBHOOK_SECRET", "")

    if not x_hub_signature_256 or not verify_github_signature(
        raw_body, x_hub_signature_256, webhook_secret
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid GitHub signature header.",
        )

    try:
        payload_data = await request.json()
        payload = GitHubWorkflowRunPayload(**payload_data)
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Malformed GitHub payload: {exc}",
        )

    workflow_id = None
    repo = os.getenv("EPOK_GITHUB_REPO", "anonymousagar/epok")
    run = payload_data["workflow_run"]
    if (
        payload_data.get("repository", {}).get("full_name") != repo
        or (run.get("head_repository") or {}).get("full_name") != repo
        or not payload.workflow_run.head_branch.startswith("epok/")
        or (run.get("head_commit") or {})
        .get("message", "")
        .startswith("fix(epok): CI repair ")
    ):
        return {
            "status": "ignored",
            "workflow_id": None,
            "run_id": payload.workflow_run.id,
            "conclusion": payload.workflow_run.conclusion,
        }
    if payload.action == "completed" and payload.workflow_run.conclusion == "failure":
        branch_name = payload.workflow_run.head_branch.replace("/", "-")
        workflow_id = f"epok-ci-repair-{payload.workflow_run.id}-{branch_name}"
        try:
            client = await get_temporal_client()
            # Dispatches CI repair signal / workflow start
            await client.start_workflow(
                "CIRepairWorkflow",
                args=[payload.workflow_run.id, payload.workflow_run.head_branch, repo],
                id_reuse_policy=WorkflowIDReusePolicy.REJECT_DUPLICATE,
                id=workflow_id,
                task_queue=os.getenv("EPOK_TASK_QUEUE", "epok-task-queue"),
            )
        except WorkflowAlreadyStartedError:
            pass
        except Exception as exc:
            raise HTTPException(503, "Repair dispatch failed") from exc

    return {
        "status": "ok",
        "run_id": payload.workflow_run.id,
        "conclusion": payload.workflow_run.conclusion,
        "workflow_id": workflow_id,
    }
