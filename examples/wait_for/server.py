import asyncio
from http import HTTPStatus
from typing import Annotated, Literal

from fastapi import FastAPI, HTTPException, Path, Query
from pydantic import BaseModel

app = FastAPI()


class Task(BaseModel):
    """Model representing a fake task to be processed asynchronously."""

    id: int
    status: Literal["in_progress", "finished"] = "in_progress"
    outcome: str | None = None


tasks: dict[int, Task] = {}


async def simulate_work(task: Task, who: str) -> None:
    """Simulate a long-running task by sleeping for 5 seconds."""

    await asyncio.sleep(5)  # Simulate a long-running task
    task.status = "finished"
    task.outcome = f"Hello, {who}!"


@app.post("/task", status_code=HTTPStatus.ACCEPTED)
async def create_task(who: Annotated[str, Query()]) -> Task:
    """Create a new task and start processing it asynchronously."""

    task = Task(id=len(tasks) + 1)
    tasks[task.id] = task
    asyncio.create_task(simulate_work(task, who))  # noqa: RUF006
    return task


@app.get("/task/{taskId}")
async def get_task_status(task_id: Annotated[int, Path(alias="taskId")]) -> Task:
    """Get the status of a task by its ID."""

    task = tasks.get(task_id)
    if not task:
        raise HTTPException(status_code=HTTPStatus.NOT_FOUND, detail=f"Task {task_id} not found.")

    return task
