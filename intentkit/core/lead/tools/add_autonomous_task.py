"""Tool to add an autonomous task to the team."""

from __future__ import annotations

from typing import Any, override

from langchain_core.tools import ArgsSchema
from pydantic import BaseModel, Field

from intentkit.core.autonomous import add_autonomous_task
from intentkit.core.lead.tools.base import LeadTool
from intentkit.models.autonomous import (
    AutonomousCreateRequest,
    AutonomousTask,
    AutonomousTaskTriggerType,
    XianEventTrigger,
)


class AddAutonomousTaskInput(BaseModel):
    """Input model for add_autonomous_task tool."""

    cron: str | None = Field(default=None, description="Cron expression for scheduling")
    trigger_type: AutonomousTaskTriggerType | None = Field(
        default=None,
        description="Trigger mode: schedule or xian_event.",
    )
    xian_event: XianEventTrigger | None = Field(
        default=None,
        description="Xian indexed-event trigger configuration.",
    )
    prompt: str = Field(description="Special prompt for autonomous operation")
    name: str | None = Field(default=None, description="Display name of the task")
    description: str | None = Field(default=None, description="Description of the task")
    enabled: bool = Field(default=True, description="Whether the task is enabled")
    has_memory: bool = Field(default=False, description="Whether to retain memory between runs")
    target_agent_id: str | None = Field(
        default=None,
        description=(
            "Optional team agent to run the task on directly. Leave empty to let "
            "the team lead read the prompt and decide which agent to delegate to."
        ),
    )


class AddAutonomousTaskOutput(BaseModel):
    """Output model for add_autonomous_task tool."""

    task: AutonomousTask = Field(description="The created autonomous task configuration")


class LeadAddAutonomousTask(LeadTool):
    """Tool to add a new autonomous task to the team."""

    name: str = "lead_add_autonomous_task"
    description: str = (
        "Add a new autonomous task to the team. Tasks can run on a cron "
        "schedule or on a Xian indexed event. Provide a cron expression for "
        "scheduled tasks. For Xian event tasks, set trigger_type='xian_event', "
        "provide xian_event, and set target_agent_id to a Xian agent. "
        "Set target_agent_id to pin a scheduled task to a "
        "specific agent; otherwise the team lead decides delegation from the "
        "prompt. "
        "If the user wants a condition task, add a 5 minute task (using cron) to "
        "check the condition. If the user does not explicitly state that the "
        "condition task should run continuously, instruct the task to delete "
        "itself after successful execution. "
    )
    args_schema: ArgsSchema | None = AddAutonomousTaskInput

    @override
    async def _arun(
        self,
        prompt: str,
        cron: str | None = None,
        trigger_type: AutonomousTaskTriggerType | None = None,
        xian_event: XianEventTrigger | None = None,
        name: str | None = None,
        description: str | None = None,
        enabled: bool = True,
        has_memory: bool = False,
        target_agent_id: str | None = None,
        **kwargs: Any,
    ) -> AddAutonomousTaskOutput:
        context = self.get_context()
        assert context.team_id is not None

        task_request = AutonomousCreateRequest(
            name=name,
            description=description,
            cron=cron,
            trigger_type=trigger_type,
            xian_event=xian_event,
            prompt=prompt,
            enabled=enabled,
            has_memory=has_memory,
            target_agent_id=target_agent_id,
        )
        created_task = await add_autonomous_task(
            context.team_id, task_request, created_by=context.user_id
        )
        return AddAutonomousTaskOutput(task=created_task)


lead_add_autonomous_task_tool = LeadAddAutonomousTask()
